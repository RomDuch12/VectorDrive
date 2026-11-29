"""Profil d'un outil lu dans un dessin (demande du 29/11 : fraise à congé et fraise en T « dxf-step ») : le
demi-profil de révolution — le rayon selon la hauteur au-dessus de la pointe — lu dans un DXF (l'outil debout,
pointe en bas : silhouette entière ou demi-profil, comme le dessin de `cam.tooldraw`) ou dans un STEP (le solide de
l'outil, maillé par le lecteur 3D du cœur, axe selon X, Y ou Z).

Le profil est l'enveloppe de l'outil : en chaque hauteur, son plus grand rayon. Les hauteurs examinées sont celles
des sommets du dessin, juste en dessous et juste au-dessus : à un épaulement, deux points à la même hauteur, dans
l'ordre de la pointe vers la queue. Rend [[rayon, hauteur], …] en mm, comme `CamTool.profile`.
"""
from __future__ import annotations

import pathlib

import numpy as np

#: deux hauteurs plus proches que cela n'en font qu'une (mm)
EPS = 1e-4
#: au plus tant de hauteurs examinées (un maillage très fin est échantillonné)
MAX_LEVELS = 400
#: écart de rayon négligé (mm) : points confondus, points alignés
TOL = 1e-3
#: calques du dessin d'un outil (`cam.tooldraw`) qui ne sont pas sa forme
SKIP_LAYERS = ('AXE', 'COTES', 'TEXTE', 'COUPE')
#: calques de la ligne d'axe
AXIS_LAYERS = ('AXE', 'AXIS')
#: extensions lues
SUFFIXES = {'.dxf': 'dxf', '.step': 'step', '.stp': 'step'}


class ProfileError(ValueError):
    """Dessin sans profil d'outil lisible."""


def _levels(values) -> list:
    v = np.unique(np.round(np.asarray(values, dtype=float) / EPS) * EPS)
    if len(v) > MAX_LEVELS:                              # les extrêmes gardés, le reste échantillonné
        idx = np.unique(np.linspace(0, len(v) - 1, MAX_LEVELS).round().astype(int))
        v = v[idx]
    return [float(x) for x in v]


def _clean(pts: list) -> list:
    """Ni points confondus, ni point au milieu d'un segment droit ; arrondis au micron."""
    out: list = []
    for r, h in pts:
        if out and abs(out[-1][0] - r) < TOL and abs(out[-1][1] - h) < TOL:
            continue
        out.append([r, h])
    k = 1
    while k < len(out) - 1:
        (ra, ha), (rb, hb), (rc, hc) = out[k - 1], out[k], out[k + 1]
        length = max(abs(rc - ra), abs(hc - ha), 1e-12)
        if abs((rb - ra) * (hc - ha) - (hb - ha) * (rc - ra)) / length < TOL:
            out.pop(k)
            continue
        k += 1
    return [[round(r, 4), round(h, 4)] for r, h in out]


def _envelope(levels: list, section) -> list:
    """Le profil : en chaque hauteur, le rayon juste en dessous puis juste au-dessus."""
    if len(levels) < 2:
        raise ProfileError('dessin plat : aucune hauteur')
    h0, span = levels[0], levels[-1] - levels[0]
    eps = max(EPS / 4, span * 1e-7)
    pts = []
    for i, z in enumerate(levels):
        for zz in ((z - eps,) if i else ()) + ((z + eps,) if i < len(levels) - 1 else ()):
            r = section(zz)
            if pts and abs(pts[-1][0] - r) < TOL and abs(pts[-1][1] - (z - h0)) < TOL:
                continue
            pts.append([max(0.0, r), z - h0])
    out = _clean(pts)
    if len(out) < 2 or max(r for r, _h in out) <= TOL:
        raise ProfileError('aucun rayon lisible')
    return out


def _section2d(A, B, axis: float, z: float) -> float:
    ya, yb = A[:, 1], B[:, 1]
    m = ((ya - z) * (yb - z) <= 0) & (np.abs(yb - ya) > 1e-12)
    if not m.any():
        return 0.0
    t = (z - ya[m]) / (yb[m] - ya[m])
    x = A[m, 0] + t * (B[m, 0] - A[m, 0])
    return float(np.max(np.abs(x - axis)))


def from_polylines(polys, axis: float | None = None) -> list:
    """Le profil d'un dessin 2D (polylignes [(x, y), …]) : l'outil debout, la pointe en bas (y le plus petit). L'axe :
    `axis` s'il est donné (la ligne d'axe du dessin) ; sinon x = 0 quand le dessin y commence ou y finit (demi-profil
    contre l'axe des Y, même à rayon constant) ; sinon le milieu d'une silhouette symétrique ; sinon un demi-profil,
    l'axe sur le bord le plus proche de x = 0."""
    A, B = [], []
    for p in polys:
        for a, b in zip(p, p[1:]):
            A.append((float(a[0]), float(a[1])))
            B.append((float(b[0]), float(b[1])))
    if not A:
        raise ProfileError('aucun trait dans le dessin')
    A, B = np.array(A), np.array(B)
    xs = np.concatenate([A[:, 0], B[:, 0]])
    xmin, xmax = float(xs.min()), float(xs.max())
    if xmax - xmin <= TOL:
        raise ProfileError('dessin sans largeur')
    c = (xmin + xmax) / 2
    levels = _levels(np.concatenate([A[:, 1], B[:, 1]]))
    mids = [(a + b) / 2 for a, b in zip(levels, levels[1:])]
    tol = 2e-3 * (xmax - xmin) + TOL

    def side(z, sign) -> float:
        ya, yb = A[:, 1], B[:, 1]
        m = ((ya - z) * (yb - z) <= 0) & (np.abs(yb - ya) > 1e-12)
        if not m.any():
            return 0.0
        t = (z - ya[m]) / (yb[m] - ya[m])
        x = A[m, 0] + t * (B[m, 0] - A[m, 0])
        return float(np.max(sign * (x - c)))
    if axis is None and (abs(xmin) <= TOL or abs(xmax) <= TOL):
        axis = 0.0                                       # demi-profil dessiné contre l'axe des Y
    if axis is None:
        symmetric = all(abs(side(z, 1.0) - side(z, -1.0)) <= tol for z in mids)
        axis = c if symmetric else (xmin if abs(xmin) <= abs(xmax) else xmax)
    return _envelope(levels, lambda z: _section2d(A, B, float(axis), z))


def _axis_x(polys) -> float | None:
    """L'abscisse de la ligne d'axe (traits verticaux d'un calque d'axe) ; None : aucune."""
    xs = []
    for p in polys:
        x, y = [q[0] for q in p], [q[1] for q in p]
        if max(x) - min(x) <= TOL < max(y) - min(y):
            xs.append(p[0][0])
    return float(np.median(xs)) if xs else None


def from_dxf(path) -> list:
    """Le profil d'un DXF (lecteur DXF du cœur) : le calque PROFIL ou CONTOUR s'il y en a un (dessin d'outil de
    VectorDrive), sinon tous les traits hors axe, cotes et textes ; l'axe : la ligne du calque AXE (ou AXIS) s'il y en
    a une."""
    from ..core.document import Shape
    from ..core.shape_index import leaves_of
    from ..io import dxf
    doc = dxf.read(path)

    def lines(layers) -> list:
        out = []
        for L in layers:
            for it in leaves_of(L.items, hidden=True):
                if isinstance(it, Shape):
                    out.extend(p for p in it.path.flatten(0.005) if len(p) >= 2)
        return out
    by_name = {str(L.name).upper(): L for L in doc.layers}
    layers = [by_name[k] for k in ('PROFIL', 'CONTOUR') if k in by_name][:1] or \
        [L for L in doc.layers if str(L.name).upper() not in SKIP_LAYERS + AXIS_LAYERS]
    axis = _axis_x(lines([by_name[k] for k in AXIS_LAYERS if k in by_name]))
    return from_polylines(lines(layers), axis)


def from_triangles(T, flip: bool | None = None) -> list:
    """Le profil d'un solide maillé (triangles n×3×3, mm) : l'axe est celui des X, Y, Z où un bout de la pièce est rond
    (encombrement égal dans les deux autres directions) ; la pointe au bout le plus proche de l'origine (`flip` vrai :
    l'autre bout) ; le centre, celui de la queue (une partie coupante à nombre de dents impair n'est pas centrée sur
    son encombrement)."""
    T = np.asarray(T, dtype=float).reshape(-1, 3, 3)
    if not len(T):
        raise ProfileError('aucune surface dans le fichier')
    V = T.reshape(-1, 3)
    lo, hi = V.min(axis=0), V.max(axis=0)
    ext = hi - lo

    def round_end(P, b, c):
        """Le centre (b, c) d'un bout rond de la pièce ; None : pas rond."""
        if len(P) < 3:
            return None
        pl, ph = P.min(axis=0), P.max(axis=0)
        e = ph - pl
        if e[b] <= TOL or abs(e[b] - e[c]) > 0.02 * max(e[b], e[c]) + 1e-6:
            return None
        return (pl[b] + ph[b]) / 2, (pl[c] + ph[c]) / 2
    cands = {}
    for a in range(3):
        if ext[a] <= TOL:
            continue
        b, c = [k for k in range(3) if k != a]
        k = 0.1 * ext[a]                                 # un dixième de la longueur à chaque bout
        ends = (round_end(V[V[:, a] <= lo[a] + k], b, c), round_end(V[V[:, a] >= hi[a] - k], b, c))
        if ends[0] is not None or ends[1] is not None:
            cands[a] = ends
    if not cands:
        raise ProfileError('pas un solide de révolution autour d’un axe X, Y ou Z')
    a = max(cands, key=lambda k: ext[k])
    b, c = [k for k in range(3) if k != a]
    if flip is None:
        flip = abs(hi[a]) < abs(lo[a])                   # la pointe : le bout le plus proche de l'origine
    tip_end, shank_end = (cands[a][1], cands[a][0]) if flip else cands[a]
    cb, cc = shank_end if shank_end is not None else tip_end
    Z = T[:, :, a]
    if flip:
        Z = -Z
    X, Y = T[:, :, b] - cb, T[:, :, c] - cc

    def section(z) -> float:
        best = 0.0
        for i, j in ((0, 1), (1, 2), (2, 0)):
            za, zb = Z[:, i], Z[:, j]
            m = ((za - z) * (zb - z) <= 0) & (np.abs(zb - za) > 1e-12)
            if m.any():
                t = (z - za[m]) / (zb[m] - za[m])
                x = X[m, i] + t * (X[m, j] - X[m, i])
                y = Y[m, i] + t * (Y[m, j] - Y[m, i])
                best = max(best, float(np.sqrt(x * x + y * y).max()))
        return best
    return _envelope(_levels(Z.ravel()), section)


def from_step(path) -> list:
    """Le profil d'un STEP (lecteur 3D du cœur, `io.model3d`)."""
    from ..io.model3d import from_step as read3d
    return from_triangles(read3d(path).triangles)


def read(path) -> list:
    """Le profil d'un fichier DXF ou STEP ; `ProfileError` s'il n'en a pas de lisible."""
    kind = SUFFIXES.get(pathlib.Path(path).suffix.lower())
    if kind is None:
        raise ProfileError('format non lu : DXF ou STEP seulement')
    try:
        return from_dxf(path) if kind == 'dxf' else from_step(path)
    except ProfileError:
        raise
    except Exception as ex:                              # fichier abîmé, illisible
        raise ProfileError(str(ex)) from ex
