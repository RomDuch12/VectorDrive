"""Reconnaissance des formes d'une face maillée : plan (normale), cylindre (rayon, axe), sphère (centre, rayon), cône
(sommet, axe, demi-angle), tore (centre, axe, grand et petit rayons) — pour la mesure 3D et le sélecteur 3D (demande
du 14/12 : « Utilise solidcraft pour improve 3d »).

Module pur : numpy seul, ni Qt ni OpenGL.

Un STEP dit la nature de chaque face (`Model3D.face_kinds`) ; un maillage (STL, 3MF, OBJ, volumes) ne dit rien, et
ses faces (`core.faces3d.segment` : triangles voisins jusqu'aux arêtes vives) réunissent ce qui se raccorde sans pli :
le flanc droit d'une plaque et le congé qui le prolonge, un arbre et la sphère qui le termine. Ici :
- `classify` : la forme que portent des triangles (plan, cylindre, sphère, cône, tore, sinon surface libre), par les
  normales (un cylindre : toutes perpendiculaires à son axe ; un cône : toutes au même angle de son axe ; un tore :
  toutes rencontrent son axe) puis par les sommets (moindres carrés géométriques : cercle, sphère, cône, méridienne
  du tore), avec l'écart des sommets à la forme et le contrôle des normales ;
- `from_kind` : la même chose quand le STEP dit la nature (le rayon du fichier, la position tirée des triangles
  montrés : un corps déplacé dans la vue garde sa vraie position) ;
- `patches` : une face maillée découpée en morceaux d'une seule forme (le flanc, puis le congé…), d'un bloc ;
- l'aire VRAIE d'un morceau (`Shape.true_area`) : un cylindre déroulé, une sphère par triangles sphériques — le
  maillage, inscrit, sous-estime l'aire des faces courbes (cordes au lieu des arcs).

Repères pris chez SolidCraft (tangency-labs/solidcraft, MIT OR Apache-2.0, utilisé sous MIT :
`licences/solidcraft-LICENSE-MIT.txt`) : les natures et grandeurs qu'il donne d'une face (`body_topology` : plan,
cylindre — origine, axe, rayon —, sphère), qui servent de vérité aux essais (pièces du corpus faites par lui) ; idées
seulement, le calcul est écrit ici.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

PLANE, CYLINDER, SPHERE, FREE = 'plan', 'cylindre', 'sphere', 'surface'
CONE, TORUS = 'cone', 'tore'
#: écart (°) toléré entre la normale d'un triangle et ce que la forme attend (plan : sa normale ; cylindre :
#: perpendiculaire à l'axe ; sphère : vers le centre) — les facettes d'une forme courbe sont des cordes
ANGLE_DEG = 1.0
#: écart des sommets à la forme toléré, relatif à la taille du morceau (au moins le bruit des coordonnées)
REL_TOL = 2e-4
#: au-delà de tant de triangles, une face n'est pas découpée en morceaux (relief, surface libre géante)
MAX_SPLIT = 20_000
#: découpage d'une face : au plus tant de secondes (au survol) ; ce qui reste est surface libre
SPLIT_SECONDS = 0.4
#: au-delà de tant de triangles, une face cliquée n'est pas reconnue (un relief géant : surface libre, tout de suite)
MAX_CLASSIFY = 300_000
#: au-delà de tant de triangles, `classify` essaie d'abord un échantillon de `SAMPLE` triangles : une surface libre
#: s'y voit sans tout parcourir, et une seule forme est ensuite vérifiée sur la face entière
SAMPLE = 4_000
#: au plus tant de morceaux par face ; le reste fait un morceau de surface libre
MAX_PATCHES = 64
#: anneaux de voisins autour d'un triangle germe pour deviner la forme du morceau
RINGS = 3
#: cylindre : les normales des facettes d'un maillage isotrope (sommets semés sur la surface, pas en bandes) ne
#: sont perpendiculaires à l'axe qu'à peu près ; l'axe deviné d'elles est ensuite ajusté sur les sommets
AXIS_DEG = 6.0
#: cylindre : au moins tant de points distincts sur le cercle (3 inconnues) ; sphère : 2 de plus (4 inconnues)
MIN_POINTS = 5
#: bord d'une face plane : une corde d'arc et ses deux voisines couvrent chacune au plus tant de degrés
#: (`plane_arc_area`)
ARC_DEG = 30.0


def mesh_area(tris) -> float:
    """Aire du maillage (mm²)."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    return float(np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() * 0.5)


def noise(pts) -> float:
    """Le bruit des coordonnées (mm) : un maillage en simple précision (STL, 3MF) ne vaut pas mieux que 2⁻²³ de la
    plus grande coordonnée."""
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    if not len(p):
        return 1e-9
    return max(float(np.abs(p).max()) * 2.4e-7, 1e-9)


@dataclass(eq=False)
class Shape:
    """La forme d'un morceau de face. `kind` : PLANE, CYLINDER, SPHERE ou FREE ; `axis` (cylindre : son axe ; plan :
    sa normale ; unitaire) ; `centre` (cylindre : le point de l'axe au milieu de la face ; sphère : son centre ;
    plan : le centre des sommets) ; `radius` ; `error` (écart maximal des sommets à la forme, mm) ; `area` (aire du
    maillage) ; `true_area` (aire de la forme vraie) ; `length` (cylindre : étendue le long de l'axe) ; `hollow`
    (cylindre, sphère : creux, la matière autour) ; `exact` (nature dite par le fichier STEP).
    Cône : `axis` du sommet vers l'ouverture, `centre` le point de l'axe au milieu de la face, `apex` le sommet,
    `half_angle` le demi-angle (radians), `length` l'étendue le long de l'axe, `extra` 'r_min', 'r_max' (rayons aux
    bouts de la face). Tore : `centre`, `axis`, `radius` le grand rayon, `minor` le petit (rayon du tube)."""
    kind: str
    axis: np.ndarray | None = None
    centre: np.ndarray | None = None
    radius: float | None = None
    error: float = 0.0
    area: float = 0.0
    true_area: float = 0.0
    length: float | None = None
    hollow: bool | None = None
    exact: bool = False
    extra: dict = field(default_factory=dict)
    apex: np.ndarray | None = None
    half_angle: float | None = None
    minor: float | None = None

    @property
    def diameter(self) -> float | None:
        return None if self.radius is None else 2.0 * self.radius

    def curved(self) -> bool:
        """Un cylindre ou une sphère, grandeurs connues."""
        return self.kind in (CYLINDER, SPHERE) and self.radius is not None and self.centre is not None \
            and (self.kind == SPHERE or self.axis is not None)

    def project(self, p) -> np.ndarray:
        """Le point de la surface vraie (cylindre : radialement, à la même cote le long de l'axe ; sphère :
        radialement) le plus proche de p ; p lui-même pour une autre forme ou un point sur l'axe ou au centre."""
        p = np.asarray(p, dtype=np.float64).reshape(3)
        if not self.curved():
            return p
        w = p - self.centre
        along = (w @ self.axis) * self.axis if self.kind == CYLINDER else np.zeros(3)
        rad = w - along
        n = float(np.linalg.norm(rad))
        return p if not n > 0 else self.centre + along + rad * (self.radius / n)

    def describe(self) -> str:
        """En clair (journal, sondes) ; l'interface écrit la sienne (traduite)."""
        def v(a):
            return '(' + ', '.join(f'{x:.4f}' for x in a) + ')'
        if self.kind == PLANE:
            return f'plan normale {v(self.axis)} aire {self.true_area:.4f}'
        if self.kind == CYLINDER:
            return (f'cylindre r {self.radius:.5f} axe {v(self.axis)} par {v(self.centre)} long. {self.length:.4f} '
                    f'{"creux " if self.hollow else ""}aire {self.true_area:.4f} écart {self.error:.2e}')
        if self.kind == SPHERE:
            return (f'sphère r {self.radius:.5f} centre {v(self.centre)} aire {self.true_area:.4f} '
                    f'écart {self.error:.2e}')
        if self.kind == CONE:
            return (f'cône sommet {v(self.apex)} axe {v(self.axis)} demi-angle {math.degrees(self.half_angle):.5f}° '
                    f'r {self.extra.get("r_min", 0):.4f} à {self.extra.get("r_max", 0):.4f} '
                    f'{"creux " if self.hollow else ""}aire {self.true_area:.4f} écart {self.error:.2e}')
        if self.kind == TORUS:
            return (f'tore centre {v(self.centre)} axe {v(self.axis)} R {self.radius:.5f} r {self.minor:.5f} '
                    f'aire {self.true_area:.4f} écart {self.error:.2e}')
        return f'surface aire {self.area:.4f}'


# --- ajustements ----------------------------------------------------------------------------------------------------
def _unique(T: np.ndarray, step: float) -> np.ndarray:
    P = T.reshape(-1, 3)
    _u, first = np.unique(np.round(P / step).astype(np.int64), axis=0, return_index=True)
    return P[np.sort(first)]


def _normals(T: np.ndarray):
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    a = np.linalg.norm(n, axis=1)
    return n / np.where(a > 0, a, 1.0)[:, None], a * 0.5


def _reliable(T: np.ndarray, a: np.ndarray) -> np.ndarray:
    """Les triangles dont la normale est sûre : hauteur bien au-dessus du bruit des coordonnées (un triangle aplati
    d'un pôle de sphère a une normale quelconque)."""
    h = 2.0 * a / np.maximum(_longest(T), 1e-300)
    return h > 64.0 * noise(T)


def _longest(T: np.ndarray) -> np.ndarray:
    """Le plus grand côté de chaque triangle."""
    return np.sqrt(np.maximum.reduce([((T[:, i] - T[:, (i + 1) % 3]) ** 2).sum(axis=1) for i in range(3)]))


def _inner_vertex(T: np.ndarray) -> bool:
    """Vrai si un sommet n'est pas sur le bord des triangles (aucun de ses côtés n'est à un seul triangle) : une
    bande d'une seule rangée de triangles n'en a pas."""
    from . import faces3d
    if len(T) < 3:
        return False
    _v, idx = faces3d.merged_vertices(T, max(noise(T) * 8.0, 1e-7))
    key, _t, starts = faces3d._edge_pairs(idx)
    sizes = np.diff(np.r_[starts, len(key)])
    border = np.zeros(int(idx.max()) + 1, dtype=bool)
    border[key[starts[sizes == 1]].ravel()] = True
    return not bool(border[np.unique(idx)].all())


def fit_circle_2d(uv: np.ndarray):
    """(centre (2,), rayon, écart maximal) du cercle des moindres carrés géométriques par les points (k, 2) : départ
    algébrique (Kåsa), puis Gauss-Newton ; None si les points sont alignés ou trop peu nombreux."""
    uv = np.asarray(uv, dtype=np.float64).reshape(-1, 2)
    if len(uv) < 3:
        return None
    o = uv.mean(axis=0)
    q = uv - o
    A = np.c_[q, np.ones(len(q))]
    try:
        sol, *_r = np.linalg.lstsq(A, (q ** 2).sum(axis=1), rcond=None)
    except np.linalg.LinAlgError:
        return None
    c = sol[:2] * 0.5
    r2 = float(sol[2] + c @ c)
    if not (np.isfinite(r2) and r2 > 0):
        return None
    r = math.sqrt(r2)
    span = float(np.ptp(q, axis=0).max())
    if not span > 0 or r > 1e4 * span:
        return None                                       # presque alignés : un plan, pas un arc
    for _ in range(8):                                    # moindres carrés géométriques
        w = q - c
        d = np.linalg.norm(w, axis=1)
        if not (d > 0).all():
            break
        J = np.c_[-w / d[:, None], -np.ones(len(d))]
        res = d - r
        try:
            step, *_r = np.linalg.lstsq(J, -res, rcond=None)
        except np.linalg.LinAlgError:
            break
        c, r = c + step[:2], r + float(step[2])
        if float(np.abs(step).max()) <= 1e-13 * max(r, 1.0):
            break
    err = float(np.abs(np.linalg.norm(q - c, axis=1) - r).max())
    return (c + o, abs(r), err) if np.isfinite(r) else None


def fit_circle_3d(pts, tol: float):
    """(centre, axe unitaire, rayon) du cercle des moindres carrés par les points (k, 3) d'une polyligne, si tous en
    sont à moins de `tol` (et dans son plan) ; None sinon. Pour une arête ronde d'un maillage, dont les sommets
    sont arrondis : `core.measure3d.fit_circle` passe par trois points seulement, qui portent tout le bruit."""
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    if len(p) > 1 and np.allclose(p[0], p[-1], rtol=0.0, atol=tol):
        p = p[:-1]
    if len(p) < 4 or not np.isfinite(p).all():
        return None
    o = p.mean(axis=0)
    try:
        _u, s, vt = np.linalg.svd(p - o, full_matrices=False)
    except np.linalg.LinAlgError:
        return None
    n = vt[2]
    if float(np.abs((p - o) @ n).max()) > tol or not s[1] > 0:
        return None
    u, v = vt[0], vt[1]
    got = fit_circle_2d(np.c_[(p - o) @ u, (p - o) @ v])
    if got is None or got[2] > tol:
        return None
    c, r, _e = got
    return o + c[0] * u + c[1] * v, n, float(r)


def _axis(N: np.ndarray, w: np.ndarray):
    """L'axe d'un cylindre d'après les normales (unitaires) de ses facettes : la direction à laquelle elles sont
    toutes perpendiculaires (plus petite valeur propre de Σ w n nᵀ) ; None si elles ne s'étalent pas (un plan) ou
    sortent d'un plan (une sphère)."""
    if len(N) < 2:
        return None
    C = (N * w[:, None]).T @ N / max(float(w.sum()), 1e-300)
    lam, vec = np.linalg.eigh(C)
    if lam[1] < 1e-6:                                     # normales parallèles : un plan
        return None
    if lam[0] > math.sin(math.radians(AXIS_DEG)) ** 2:    # normales hors d'un plan : pas un cylindre
        return None
    a = vec[:, 0]
    return a / float(np.linalg.norm(a))


def _refine_cylinder(P: np.ndarray, a: np.ndarray, c: np.ndarray, r: float):
    """Cylindre des moindres carrés géométriques par les points P (k, 3), depuis (axe a, point c de l'axe, rayon r) :
    Gauss-Newton sur cinq inconnues (deux pour l'axe, deux pour le point, le rayon). Rend (a, c, r)."""
    def resid(a, c, r):
        W = P - c
        return np.linalg.norm(W - np.outer(W @ a, a), axis=1) - r

    for _ in range(12):
        u, v = _frame(a)
        base = resid(a, c, r)
        h = 1e-7 * max(r, 1.0)
        cols = []
        for da, dc in (((u, 0), None), ((v, 0), None), (None, u), (None, v)):
            if da is not None:
                aa = a + da[0] * (h / max(r, 1.0))
                aa = aa / float(np.linalg.norm(aa))
                cols.append((resid(aa, c, r) - base) / (h / max(r, 1.0)))
            else:
                cols.append((resid(a, c + dc * h, r) - base) / h)
        J = np.c_[np.column_stack(cols), -np.ones(len(P))]
        try:
            step, *_r = np.linalg.lstsq(J, -base, rcond=None)
        except np.linalg.LinAlgError:
            break
        if not np.isfinite(step).all():
            break
        a2 = a + step[0] * u + step[1] * v
        a2 = a2 / float(np.linalg.norm(a2))
        c2, r2 = c + step[2] * u + step[3] * v, r + float(step[4])
        if float((resid(a2, c2, r2) ** 2).sum()) > float((base ** 2).sum()) * (1 + 1e-9) + 1e-30:
            break                                         # n'améliore plus : garder le précédent
        a, c, r = a2, c2, r2
        if float(np.abs(step).max()) <= 1e-12 * max(r, 1.0):
            break
    return a, c, r


def _frame(a: np.ndarray):
    u = np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0])
    u /= float(np.linalg.norm(u))
    return u, np.cross(a, u)


def _cyl_area(T: np.ndarray, a: np.ndarray, p0: np.ndarray, r: float) -> float:
    """Aire vraie des triangles posés sur le cylindre (axe a par p0, rayon r) : chacun déroulé (angle × rayon,
    cote le long de l'axe) — exact pour les bandes des génératrices et les bords circulaires."""
    u, v = _frame(a)
    W = T - p0
    th = np.arctan2(W @ v, W @ u)                         # (n, 3)
    th = th[:, :1] + (th - th[:, :1] + math.pi) % (2 * math.pi) - math.pi     # déroulé autour du 1er sommet
    z = W @ a
    x, y = th * r, z
    cr = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0])
    return float(np.abs(cr).sum() * 0.5)


def _sphere_area(T: np.ndarray, c: np.ndarray, r: float) -> float:
    """Aire vraie des triangles posés sur la sphère : triangles sphériques (excès sphérique, Van Oosterom et
    Strackee) × r²."""
    U = T - c
    U = U / np.maximum(np.linalg.norm(U, axis=2), 1e-300)[:, :, None]
    a, b, d = U[:, 0], U[:, 1], U[:, 2]
    num = np.abs(np.einsum('ij,ij->i', a, np.cross(b, d)))
    den = 1.0 + np.einsum('ij,ij->i', a, b) + np.einsum('ij,ij->i', b, d) + np.einsum('ij,ij->i', d, a)
    return float((2.0 * np.arctan2(num, den)).sum() * r * r)


def _circum(A: np.ndarray, B: np.ndarray, C: np.ndarray):
    """Cercles par trois points, ligne à ligne : (centres (n, 3), rayons (n,), valides (n,))."""
    a, b = A - C, B - C
    w = np.cross(a, b)
    w2 = np.einsum('ij,ij->i', w, w)
    ok = w2 > 1e-24 * np.einsum('ij,ij->i', a, a) * np.einsum('ij,ij->i', b, b)
    num = np.cross(np.einsum('ij,ij->i', a, a)[:, None] * b - np.einsum('ij,ij->i', b, b)[:, None] * a, w)
    c = C + num / np.where(ok, 2.0 * w2, 1.0)[:, None]
    return c, np.linalg.norm(c - C, axis=1), ok


def plane_arc_area(T, normal) -> float:
    """Ce qu'il faut ajouter à l'aire d'une face plane maillée pour avoir son aire vraie : ses bords en arcs de cercle
    (le tour d'un trou, un congé) sont maillés en cordes — un segment de disque par corde, ajouté si le centre de
    l'arc est du côté de la face (coin arrondi), retiré sinon (trou). Une corde est sur un arc quand le cercle par
    elle et son point d'avant et celui par elle et son point d'après sont le même, dans le plan de la face."""
    from . import faces3d
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    n = np.asarray(normal, dtype=np.float64).reshape(3)
    if len(T) < 2:
        return 0.0
    verts, idx = faces3d.merged_vertices(T, max(8.0 * noise(T), 1e-9))
    verts = np.empty_like(verts)
    verts[idx.ravel()] = T.reshape(-1, 3)                 # les sommets tels que lus
    e = np.concatenate([idx[:, [0, 1]], idx[:, [1, 2]], idx[:, [2, 0]]])
    third = np.concatenate([idx[:, 2], idx[:, 0], idx[:, 1]])
    key = np.sort(e, axis=1)
    _u, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    border = cnt[inv.ravel()] == 1
    e, third = e[border], third[border]
    if len(e) < 3:
        return 0.0
    starts, first = np.unique(e[:, 0], return_index=True)
    if len(starts) != len(e):                             # bord qui se touche (non manifold) : pas de correction
        return 0.0
    pos = np.full(int(idx.max()) + 1, -1, dtype=np.int64)
    pos[starts] = first
    nxt = pos[e[:, 1]]
    prv = np.full(len(e), -1, dtype=np.int64)
    prv[nxt[nxt >= 0]] = np.flatnonzero(nxt >= 0)
    ok = (nxt >= 0) & (prv >= 0)
    ok[ok] &= (prv[prv[ok]] >= 0) & (nxt[nxt[ok]] >= 0)
    if not ok.any():
        return 0.0
    k = np.flatnonzero(ok)
    # six points du bord, la corde [P, Q] au milieu : les quatre cercles par trois points voisins doivent être le même
    # (quatre points ne suffisent pas : un côté droit entre deux arcs symétriques les met sur un même cercle)
    N, S = verts[e[prv[prv[k]], 0]], verts[e[nxt[nxt[k]], 1]]
    O, P, Q, R = verts[e[prv[k], 0]], verts[e[k, 0]], verts[e[k, 1]], verts[e[nxt[k], 1]]
    c1, r1, g1 = _circum(O, P, Q)
    c2, r2, g2 = _circum(P, Q, R)
    # cercles par trois points voisins : le bruit des sommets (simple précision) y pèse en 1/angle² — 2 ‰ du rayon
    tol = 2e-3 * np.maximum(r1, 1e-9) + 64.0 * noise(T)
    same = g1 & g2 & (np.abs(r1 - r2) <= tol) & (np.linalg.norm(c1 - c2, axis=1) <= tol)
    for X in (_circum(N, O, P), _circum(Q, R, S)):
        same &= X[2] & (np.abs(X[1] - r1) <= tol) & (np.linalg.norm(X[0] - c1, axis=1) <= tol)
    same &= np.abs((c1 - P) @ n) <= tol                   # l'arc est dans le plan de la face
    L = np.stack([np.linalg.norm(P - O, axis=1), np.linalg.norm(Q - P, axis=1), np.linalg.norm(R - Q, axis=1)])
    th = 2.0 * np.arcsin(np.clip(L / (2.0 * np.maximum(r1, 1e-300)), 0.0, 1.0))
    # trois cordes d'arc, chacune sur au plus `ARC_DEG` : pas les coins d'un rectangle (cocycliques), ni un côté droit
    # entre deux arcs symétriques (les deux cercles sont alors le même, centré sur l'axe de symétrie)
    same &= th.max(axis=0) <= math.radians(ARC_DEG)
    if not same.any():
        return 0.0
    r = (r1 + r2)[same] * 0.5
    c = (c1 + c2)[same] * 0.5
    P, Q, W = P[same], Q[same], verts[third[k[same]]]
    chord = np.linalg.norm(Q - P, axis=1)
    th = 2.0 * np.arcsin(np.clip(chord / (2.0 * r), 0.0, 1.0))
    seg = 0.5 * r * r * (th - np.sin(th))
    side_w = np.cross(Q - P, W - P) @ n
    side_c = np.cross(Q - P, c - P) @ n
    return float(np.where(side_w * side_c > 0, seg, -seg).sum())


def _span(P: np.ndarray) -> float:
    """L'étendue des points, la même quelle que soit l'orientation : deux fois le plus loin du barycentre."""
    if not len(P):
        return 0.0
    return 2.0 * float(np.linalg.norm(P - P.mean(axis=0), axis=1).max())


def _tol(P: np.ndarray, tol, r: float | None = None) -> float:
    """L'écart toléré des sommets à la forme : `REL_TOL` de l'étendue (indépendante de l'orientation), et pas plus
    que du diamètre `2 r` d'un cylindre ou d'une sphère (un pion long et fin : son rayon fait la tolérance, pas sa
    longueur) ; au moins le bruit des coordonnées."""
    if tol is not None:
        return float(tol)
    span = _span(P)
    if r is not None and math.isfinite(r) and r > 0:
        span = min(span, 2.0 * r)
    return max(span * REL_TOL, 8.0 * noise(P))


def fit_plane(T, tol=None, prove: bool = True) -> Shape | None:
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    P = _unique(T, noise(T))
    if len(P) < 3:
        return None
    o = P.mean(axis=0)
    N, a = _normals(T)
    ok = _reliable(T, a)
    n = (N[ok] * (a[ok] * np.where(N[ok] @ N[ok][int(np.argmax(a[ok]))] < 0, -1.0, 1.0))[:, None]).sum(axis=0) \
        if ok.any() else np.zeros(3)
    if not float(np.linalg.norm(n)) > 0:
        return None
    n = n / float(np.linalg.norm(n))
    err = float(np.abs((P - o) @ n).max())
    if err > _tol(P, tol) or (ok.any() and float(np.abs(N[ok] @ n).min()) < math.cos(math.radians(ANGLE_DEG))):
        return None
    area = float(a.sum())
    return Shape(PLANE, n, o, None, err, area, area)


def fit_cylinder(T, tol=None, prove: bool = True) -> Shape | None:
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    N, a = _normals(T)
    ok = _reliable(T, a)
    if ok.sum() < 2:
        return None
    ax = _axis(N[ok], a[ok])
    if ax is None:
        return None
    P = _unique(T, noise(T))
    u, v = _frame(ax)
    uv = np.c_[P @ u, P @ v]
    if len(np.unique(np.round(uv / max(64.0 * noise(P), 1e-9)), axis=0)) < MIN_POINTS:
        return None                                       # trop peu de points sur le cercle : rien ne le prouve
    got = fit_circle_2d(uv)
    if got is None:
        return None
    c2, r, err = got
    if err > 2.0 * noise(P) and err < 0.2 * r:            # axe deviné des normales : ajusté sur les sommets
        ax, c, r = _refine_cylinder(P, ax, c2[0] * u + c2[1] * v, r)
        u, v = _frame(ax)
        W = P - c
        err = float(np.abs(np.linalg.norm(W - np.outer(W @ ax, ax), axis=1) - r).max())
        c2 = np.array([float(c @ u), float(c @ v)])
    t = _tol(P, tol, r)
    if err > t or r > 50.0 * max(_span(P), 1e-9):
        return None
    z = P @ ax
    zmid = (float(z.min()) + float(z.max())) * 0.5
    centre = c2[0] * u + c2[1] * v + zmid * ax
    W = T.mean(axis=1) - centre
    radial = W - np.outer(W @ ax, ax)
    hollow = float((np.einsum('ij,ij->i', N, radial) * a).sum()) < 0
    sh = Shape(CYLINDER, ax, centre, float(r), err, float(a.sum()), _cyl_area(T, ax, centre, float(r)),
               float(z.max() - z.min()), hollow)
    return sh


def fit_sphere(T, tol=None, prove: bool = True) -> Shape | None:
    """Une sphère par les sommets (moindres carrés géométriques). `prove` : exiger un sommet intérieur (faux pour un
    échantillon de triangles épars, `classify`, que la face entière vérifie ensuite)."""
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    P = _unique(T, noise(T))
    if len(P) < MIN_POINTS + 2:                           # 4 inconnues : assez de points pour que l'ajustement prouve
        return None
    o = P.mean(axis=0)
    q = P - o
    A = np.c_[q, np.ones(len(q))]
    try:
        sol, *_r = np.linalg.lstsq(A, (q ** 2).sum(axis=1), rcond=None)
    except np.linalg.LinAlgError:
        return None
    c = sol[:3] * 0.5
    r2 = float(sol[3] + c @ c)
    if not (np.isfinite(r2) and r2 > 0):
        return None
    r = math.sqrt(r2)
    for _ in range(8):                                    # moindres carrés géométriques
        w = q - c
        d = np.linalg.norm(w, axis=1)
        if not (d > 0).all():
            break
        J = np.c_[-w / d[:, None], -np.ones(len(d))]
        try:
            step, *_r = np.linalg.lstsq(J, -(d - r), rcond=None)
        except np.linalg.LinAlgError:
            break
        c, r = c + step[:3], r + float(step[3])
        if float(np.abs(step).max()) <= 1e-13 * max(r, 1.0):
            break
    r = abs(r)
    err = float(np.abs(np.linalg.norm(q - c, axis=1) - r).max())
    if not np.isfinite(err) or err > _tol(P, tol, r) or r > 50.0 * max(_span(P), 1e-9):
        return None
    N, a = _normals(T)
    centre = c + o
    # deux cercles parallèles sont toujours sur une sphère (une bande de cône, de chanfrein, de fraisure, de tore) :
    # la sphère se prouve par un sommet intérieur (pas sur le bord : une autre hauteur) et des normales radiales
    if prove and not _inner_vertex(T):
        return None
    ok = _reliable(T, a)
    g = T.mean(axis=1) - centre
    cosang = np.abs(np.einsum('ij,ij->i', N, g)) / np.maximum(np.linalg.norm(g, axis=1), 1e-300)
    lim = np.minimum(np.maximum(math.radians(ANGLE_DEG), _longest(T) / max(r, 1e-9)), math.pi / 2)
    if (cosang[ok] < np.cos(lim[ok])).any():
        return None
    hollow = float((np.einsum('ij,ij->i', N, T.mean(axis=1) - centre) * a).sum()) < 0
    return Shape(SPHERE, None, centre, float(r), err, float(a.sum()), _sphere_area(T, centre, float(r)), None, hollow)


# --- cône, tore -----------------------------------------------------------------------------------------------------
def _polar(P, o, a):
    """Cote le long de l'axe a (depuis le point o de l'axe), distance à l'axe et direction radiale unitaire de chaque
    point de P (..., 3)."""
    W = np.asarray(P, dtype=np.float64) - o
    z = W @ a
    R = W - z[..., None] * a
    rho = np.linalg.norm(R, axis=-1)
    return z, rho, R / np.where(rho > 0, rho, 1.0)[..., None]


def surface_distance(sh, P) -> np.ndarray:
    """Distance (mm) des points P (..., 3) à la surface vraie d'un cône (sa nappe, du sommet vers l'ouverture) ou
    d'un tore."""
    if sh.kind == CONE:
        z, rho, _r = _polar(P, sh.apex, sh.axis)
        c, s = math.cos(sh.half_angle), math.sin(sh.half_angle)
        return np.where(z * c + rho * s >= 0, np.abs(rho * c - z * s), np.hypot(z, rho))
    z, rho, _r = _polar(P, sh.centre, sh.axis)
    return np.abs(np.hypot(rho - sh.radius, z) - sh.minor)


def surface_normal(sh, P) -> np.ndarray:
    """Normale unitaire (au signe près) de la surface vraie d'un cône ou d'un tore au droit des points P (k, 3)."""
    z, rho, r = _polar(P, sh.apex if sh.kind == CONE else sh.centre, sh.axis)
    if sh.kind == CONE:
        n = math.cos(sh.half_angle) * r - math.sin(sh.half_angle) * sh.axis
    else:
        n = (rho - sh.radius)[:, None] * r + z[:, None] * sh.axis
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]


def _normals_agree(T: np.ndarray, N: np.ndarray, ok: np.ndarray, sh) -> np.ndarray:
    """Les triangles dont la normale (si elle est sûre) est celle du cône ou du tore au droit de leur centre, à la
    corde près : une facette couvre L / ρ radians autour de l'axe (ρ : distance à l'axe), L / r autour du tube."""
    C = T.mean(axis=1)
    z, rho, _r = _polar(C, sh.apex if sh.kind == CONE else sh.centre, sh.axis)
    size = np.minimum(rho, sh.minor) if sh.kind == TORUS else rho
    cosang = np.abs(np.einsum('ij,ij->i', N, surface_normal(sh, C)))
    lim = np.minimum(np.maximum(math.radians(ANGLE_DEG), _longest(T) / np.maximum(size, 1e-9)), math.pi / 2)
    return (cosang >= np.cos(lim)) | ~ok


def _unwrap(th: np.ndarray) -> np.ndarray:
    """Angles (n, 3) d'un triangle ramenés autour de celui de son premier sommet."""
    return th[:, :1] + (th - th[:, :1] + math.pi) % (2 * math.pi) - math.pi


def _cone_area(T: np.ndarray, apex, a, half: float) -> float:
    """Aire vraie des triangles posés sur le cône : élément d'aire t·sin(demi-angle)·dθ·dt (t : distance au sommet le
    long de la génératrice), linéaire en t — exact sur chaque triangle des coordonnées (θ, t) ; un triangle de la
    pointe (un sommet au sommet du cône, θ quelconque) y est un quadrilatère (θ₁, 0), (θ₂, 0), (θ₂, t₂), (θ₁, t₁)."""
    c, s = math.cos(half), math.sin(half)
    u, v = _frame(a)
    W = T - apex
    x, y = W @ u, W @ v
    t = (W @ a) * c + np.hypot(x, y) * s
    th = np.arctan2(y, x)
    tip = t <= max(64.0 * noise(T), 1e-9)

    def part(th, t):                                       # aire signée de chaque triangle (θ, t)
        cr = (th[:, 1] - th[:, 0]) * (t[:, 2] - t[:, 0]) - (th[:, 2] - th[:, 0]) * (t[:, 1] - t[:, 0])
        return cr * 0.5 * t.mean(axis=1)
    one = tip.sum(axis=1) == 1
    # chaque triangle compté positivement : le sens des triangles n'y fait rien (un cylindre de même)
    total = float(np.abs(part(_unwrap(th[~one & ~tip.all(axis=1)]), t[~one & ~tip.all(axis=1)])).sum())
    if one.any():                                          # triangles de la pointe : les deux autres sommets
        k = np.argmax(tip[one], axis=1)
        i1, i2 = (k + 1) % 3, (k + 2) % 3
        rows = np.arange(int(one.sum()))
        a1, a2 = th[one][rows, i1], th[one][rows, i2]
        a2 = a1 + (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        t1, t2 = t[one][rows, i1], t[one][rows, i2]
        z0 = np.zeros_like(t1)
        # le sommet devient le côté (θ₂, 0) → (θ₁, 0) : même sens que le triangle (pointe, 1, 2)
        total += float(np.abs(part(np.c_[a2, a1, a1], np.c_[z0, z0, t1])
                              + part(np.c_[a2, a1, a2], np.c_[z0, t1, t2])).sum())
    return total * s


def _torus_area(T: np.ndarray, centre, a, R: float, r: float) -> float:
    """Aire vraie des triangles posés sur le tore : élément d'aire r·(R + r·cos φ)·dθ·dφ, intégré sur chaque triangle
    des coordonnées (θ autour de l'axe, φ autour du tube) — cos φ par les milieux des côtés (exact au second ordre)."""
    u, v = _frame(a)
    W = T - centre
    x, y = W @ u, W @ v
    th = _unwrap(np.arctan2(y, x))
    ph = _unwrap(np.arctan2(W @ a, np.hypot(x, y) - R))
    cr = (th[:, 1] - th[:, 0]) * (ph[:, 2] - ph[:, 0]) - (th[:, 2] - th[:, 0]) * (ph[:, 1] - ph[:, 0])
    mid = np.cos(0.5 * (ph + np.roll(ph, -1, axis=1))).mean(axis=1)
    return float((np.abs(cr) * 0.5 * r * (R + r * mid)).sum())     # le sens des triangles n'y fait rien


def _gauss_newton(resid, x0: np.ndarray, steps: np.ndarray, iters: int = 16) -> np.ndarray:
    """Moindres carrés géométriques : Gauss-Newton à jacobien par différences (pas `steps`), qui ne garde un pas que
    s'il améliore ; `resid(x)` rend les écarts (k,)."""
    x = np.asarray(x0, dtype=np.float64)
    base = resid(x)
    for _ in range(iters):
        J = np.column_stack([(resid(x + np.eye(len(x))[i] * steps[i]) - base) / steps[i] for i in range(len(x))])
        try:
            step, *_r = np.linalg.lstsq(J, -base, rcond=None)
        except np.linalg.LinAlgError:
            break
        if not np.isfinite(step).all():
            break
        new = resid(x + step)
        if not float((new ** 2).sum()) < float((base ** 2).sum()) * (1 + 1e-12) + 1e-30:
            break                                         # n'améliore plus : garder le précédent
        x, base = x + step, new
        if float(np.abs(step / steps).max()) <= 1e-5:
            break
    return x


#: ajustement d'un cône ou d'un tore : au plus tant de sommets (pris régulièrement), l'écart final sur tous
FIT_POINTS = 3000


def _thin(P: np.ndarray) -> np.ndarray:
    """Les sommets P, un sur k, `FIT_POINTS` au plus (temps borné de l'ajustement)."""
    return P[::max(1, -(-len(P) // FIT_POINTS))]


def _tilt(a: np.ndarray, p, q) -> np.ndarray:
    """L'axe a penché de (p, q) radians dans son repère, unitaire."""
    u, v = _frame(a)
    b = a + p * u + q * v
    return b / float(np.linalg.norm(b))


def _enough(P: np.ndarray, a: np.ndarray) -> bool:
    """Assez de points distincts autour de l'axe a (`MIN_POINTS` vus le long de l'axe) pour que l'ajustement prouve."""
    u, v = _frame(a)
    uv = np.c_[P @ u, P @ v]
    return len(np.unique(np.round(uv / max(64.0 * noise(P), 1e-9)), axis=0)) >= MIN_POINTS


def _cone_axis(N: np.ndarray, w: np.ndarray):
    """L'axe d'un cône d'après les normales (unitaires, orientées de même : le sens des triangles d'une face) de ses
    facettes : elles font toutes le même angle avec lui, donc ne varient pas le long de lui (plus petite valeur propre
    de leur covariance) ; None si elles ne s'étalent pas (un plan) ou sortent d'un cône (une sphère, un tore)."""
    if len(N) < 3:
        return None
    W = max(float(w.sum()), 1e-300)
    D = N - (N * w[:, None]).sum(axis=0) / W
    lam, vec = np.linalg.eigh((D * w[:, None]).T @ D / W)
    if lam[1] < 1e-6 or lam[0] > math.sin(math.radians(AXIS_DEG)) ** 2:
        return None
    return vec[:, 0] / float(np.linalg.norm(vec[:, 0]))


def fit_cone(T, tol=None, prove: bool = True) -> Shape | None:
    """Un cône : l'axe tiré des normales (`_cone_axis`), puis, l'axe connu, les sections circulaires ρ(z) = k·z + r₀
    aux moindres carrés algébriques (x² + y² = 2·cu·x + 2·cv·y + k²·z² + 2·k·r₀·z + …), puis le cône aux moindres
    carrés géométriques (sommet, axe, demi-angle : 6 inconnues), écart des sommets et normales contrôlés. Une seule
    rangée de triangles entre deux cercles (un chanfrein) est un cône : le maillage n'est rien d'autre."""
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    N, a = _normals(T)
    ok = _reliable(T, a)
    if ok.sum() < 3:
        return None
    ax = _cone_axis(N[ok], a[ok])
    if ax is None:
        return None
    P = _unique(T, noise(T))
    if len(P) < MIN_POINTS + 1 or not _enough(P, ax):
        return None
    u, v = _frame(ax)
    o = P.mean(axis=0)
    x, y, z = (P - o) @ u, (P - o) @ v, (P - o) @ ax
    if not float(np.ptp(z)) > 64.0 * noise(P):            # une seule hauteur : un cercle, pas un cône
        return None
    # deux hauteurs seulement (une rangée de triangles : un chanfrein) : z² et z s'y confondent, ρ² y est affine en z
    heights = len(np.unique(np.round(z / max(64.0 * noise(P), 1e-9))))
    cols = [2 * x, 2 * y, z * z, z, np.ones(len(z))] if heights >= 3 else [2 * x, 2 * y, z, np.ones(len(z))]
    try:
        sol, *_r = np.linalg.lstsq(np.column_stack(cols), x * x + y * y, rcond=None)
        cu, cv = float(sol[0]), float(sol[1])
        k, r0 = (float(w) for w in np.polyfit(z, np.hypot(x - cu, y - cv), 1))   # ρ = k·z + r₀, r₀ à la cote moyenne
    except (np.linalg.LinAlgError, ValueError):
        return None
    if not (r0 > 0 and k != 0 and math.isfinite(k) and math.isfinite(r0)):
        return None                                       # rayon constant : un cylindre, pas un cône
    rho = np.hypot(x - cu, y - cv)
    rmax = float(rho.max())
    if float(np.abs(rho - (k * z + r0)).max()) > max(20.0 * _tol(P, tol, rmax), 0.02 * rmax):
        return None                                       # loin d'un cône dès le départ : pas d'ajustement (temps)
    d = ax if k > 0 else -ax
    apex = o + cu * u + cv * v - (r0 / k) * ax
    span = max(_span(P), 1e-9)

    def resid(x, apex=apex, d=d, Q=_thin(P)):
        dd = _tilt(d, x[3], x[4])
        zz, rr, _r = _polar(Q, apex + x[:3], dd)
        return rr * math.cos(x[5]) - zz * math.sin(x[5])
    h0 = math.atan(abs(k))
    x = _gauss_newton(resid, np.array([0, 0, 0, 0, 0, h0]), np.array([1e-7 * span] * 3 + [1e-8] * 3))
    apex, d, h = apex + x[:3], _tilt(d, x[3], x[4]), float(x[5])
    if not (1e-5 < h < math.radians(89.9)) or float(np.linalg.norm(P - apex, axis=1).min()) > 1e4 * span:
        return None
    zz, rr, _r = _polar(P, apex, d)
    if float(zz.min()) < -64.0 * noise(P):                 # des points de l'autre nappe : pas un cône
        return None
    sh = Shape(CONE, d, None, None, 0.0, float(a.sum()), 0.0, None, None, apex=apex, half_angle=h)
    err = float(surface_distance(sh, P).max())
    if err > _tol(P, tol, float(rr.max())) or not _normals_agree(T, N, ok, sh).all():
        return None
    _fill_cone(sh, T, err)
    if prove and not _inner_vertex(T):                    # une rangée entre deux cercles : chanfrein, congé ou bande
        sh.extra['une_rangee'] = True                     # de sphère maillés grossièrement — le volet le dit
    return sh


def _fill_cone(sh: Shape, T: np.ndarray, err: float) -> None:
    """Les grandeurs d'un cône tirées de ses triangles : étendue le long de l'axe, milieu, rayons aux bouts, aire
    vraie, creux (les normales regardent l'axe)."""
    P = T.reshape(-1, 3)
    z = (P - sh.apex) @ sh.axis
    z0, z1 = float(max(z.min(), 0.0)), float(z.max())
    t = math.tan(sh.half_angle)
    sh.error, sh.length = err, z1 - z0
    sh.centre = sh.apex + sh.axis * (z0 + z1) * 0.5
    sh.extra.update(r_min=z0 * t, r_max=z1 * t)
    sh.true_area = _cone_area(T, sh.apex, sh.axis, sh.half_angle)
    Ts = T[::max(1, len(T) // 20_000)]                    # le creux : sur 20 000 triangles au plus
    N, a = _normals(Ts)
    _z, _rho, r = _polar(Ts.mean(axis=1), sh.apex, sh.axis)
    sh.hollow = float((np.einsum('ij,ij->i', N, r) * a).sum()) < 0


def _revolution_axis(T: np.ndarray, N: np.ndarray, w: np.ndarray):
    """L'axe d'une surface de révolution : la droite que rencontrent toutes les normales (droites par le centre de
    chaque facette) — complexe linéaire de Plücker a·mᵢ + nᵢ·m = 0, plus petite valeur singulière ; (point, direction)
    ou None (une extrusion : les normales ne rencontrent qu'une droite à l'infini)."""
    C = T.mean(axis=1)
    o = C.mean(axis=0)
    p = C - o
    s = max(float(np.linalg.norm(p, axis=1).max()), 1e-9)
    A = np.c_[np.cross(p, N) / s, N] * np.sqrt(w / max(float(w.max()), 1e-300))[:, None]
    try:
        _u, _s, vt = np.linalg.svd(A, full_matrices=False)
    except np.linalg.LinAlgError:
        return None
    a, m = vt[-1][:3] / s, vt[-1][3:]
    na = float(np.linalg.norm(a))
    if not na > 0 or float(np.linalg.norm(m)) / na > 1e3 * s:
        return None
    a, m = a / na, m / na
    return o + np.cross(a, m), a


def fit_torus(T, tol=None, prove: bool = True) -> Shape | None:
    """Un tore : l'axe que rencontrent toutes les normales (`_revolution_axis`), puis la méridienne (distance à l'axe,
    cote) : un cercle (centre à R de l'axe, rayon r), puis le tore aux moindres carrés géométriques (centre, axe, R,
    r : 7 inconnues), écart des sommets et normales contrôlés. `prove` : exiger un sommet intérieur (plusieurs
    rangées : une seule entre deux cercles est un cône)."""
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    N, a = _normals(T)
    ok = _reliable(T, a)
    if ok.sum() < 6:
        return None
    got = _revolution_axis(T[ok], N[ok], a[ok])
    if got is None:
        return None
    c, ax = got
    P = _unique(T, noise(T))
    if len(P) < MIN_POINTS + 2 or not _enough(P, ax):
        return None
    z, rho, _r = _polar(P, c, ax)
    step = max(64.0 * noise(P), 1e-6 * _span(P), 1e-9)
    if len(np.unique(np.round(np.c_[rho, z] / step), axis=0)) < 3:
        return None                                       # deux cercles seulement : aucune méridienne ne se prouve
    mer = fit_circle_2d(np.c_[rho, z])
    if mer is None:
        return None
    (R, z0), r, e = mer
    span = max(_span(P), 1e-9)
    if not (r > 0 and r <= 50.0 * span and R > 1e-6 * max(r, 1.0)):
        return None
    if e > max(20.0 * _tol(P, tol, r), 0.25 * r):          # (l'axe deviné d'un petit morceau est encore loin)
        return None                                       # méridienne loin d'un cercle : pas d'ajustement (temps)
    c = c + z0 * ax

    def resid(x, c=c, ax=ax, Q=_thin(P)):
        zz, rr, _r = _polar(Q, c + x[:3], _tilt(ax, x[3], x[4]))
        return np.hypot(rr - x[5], zz) - x[6]
    st = 1e-7 * span
    x = _gauss_newton(resid, np.array([0, 0, 0, 0, 0, R, r]), np.array([st, st, st, 1e-8, 1e-8, st, st]))
    sh = Shape(TORUS, _tilt(ax, x[3], x[4]), c + x[:3], float(x[5]), 0.0, float(a.sum()), minor=abs(float(x[6])))
    if not (sh.minor > 0 and sh.radius > 1e-6 * sh.minor):
        return None
    err = float(surface_distance(sh, P).max())
    if err > _tol(P, tol, sh.minor) or not _normals_agree(T, N, ok, sh).all():
        return None
    if prove and not _inner_vertex(T):
        return None
    sh.error = err
    sh.true_area = _torus_area(T, sh.centre, sh.axis, sh.radius, sh.minor)
    return sh


def _verified(T: np.ndarray, sh: Shape, tol) -> Shape:
    """Une grande face (au-delà de 5 × `SAMPLE` triangles) : le cône ou le tore ajusté sur l'échantillon, gardé si tous
    les sommets sont sur lui (à la tolérance de la face) et toutes les normales comme il les attend — sans réajuster
    ni chercher de sommet intérieur (temps borné : la méridienne de l'échantillon a déjà plus de deux points) ; sinon
    surface libre."""
    P = T[:, 0]                                           # un sommet par triangle : tous, ou presque, une seule fois
    area = mesh_area(T)
    err = float(surface_distance(sh, P).max())
    size = sh.minor if sh.kind == TORUS else float(_polar(P, sh.apex, sh.axis)[1].max())
    Ts = T[::max(1, len(T) // 20_000)]                    # les normales : sur 20 000 triangles pris régulièrement
    N, a = _normals(Ts)
    if not err <= _tol(P, tol, size) \
            or not _normals_agree(Ts, N, _reliable(Ts, a), sh).all():
        return Shape(FREE, area=area, true_area=area)
    sh.area = area
    if sh.kind == CONE:
        _fill_cone(sh, T, err)
        sh.extra.pop('une_rangee', None)
    else:
        sh.error, sh.true_area = err, _torus_area(T, sh.centre, sh.axis, sh.radius, sh.minor)
    return sh


def _fit(kind):
    return {PLANE: fit_plane, CYLINDER: fit_cylinder, SPHERE: fit_sphere, CONE: fit_cone, TORUS: fit_torus}[kind]


def classify(tris, tol=None, arcs: bool = True) -> Shape:
    """La forme que portent les triangles `tris` (k, 3, 3) : plan, cylindre, sphère (écart des sommets au plus `tol`,
    d'office `REL_TOL` de leur étendue), sinon surface libre. `arcs` : l'aire vraie d'un plan compte ses bords en arcs
    (`plane_arc_area`)."""
    T = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    T = T[np.isfinite(T).all(axis=(1, 2))]
    if not len(T):
        return Shape(FREE)
    fits = (fit_plane, fit_cylinder, fit_sphere, fit_cone, fit_torus)
    if len(T) > MAX_CLASSIFY:                            # relief géant : surface libre, sans calcul
        area = mesh_area(T)
        return Shape(FREE, area=area, true_area=area)
    if len(T) > 5 * SAMPLE:                               # grande face : un échantillon d'abord (temps borné)
        pick = np.random.default_rng(0).choice(len(T), SAMPLE, replace=False)
        quick = None
        for fit in fits:
            quick = fit(T[pick], tol, prove=False)
            if quick is not None:
                break
        if quick is None:
            area = mesh_area(T)
            return Shape(FREE, area=area, true_area=area)
        if quick.kind in (CONE, TORUS):                   # la forme de l'échantillon, vérifiée sur tous les sommets
            return _verified(T, quick, tol)
        fits = (_fit(quick.kind),)
    for fit in fits:
        sh = fit(T, tol)
        if sh is not None:
            if sh.kind == PLANE and arcs:
                sh.true_area = sh.area + plane_arc_area(T, sh.axis)
            return sh
    area = mesh_area(T)
    return Shape(FREE, area=area, true_area=area)


def from_kind(tris, kind) -> Shape:
    """La forme d'une face dont le STEP dit la nature (`kind` : {'genre', 'rayon', 'axe', 'centre', 'normale', 'creux'},
    placé comme les triangles montrés : `placed_kinds`) : ses grandeurs exactes, du fichier ; l'étendue (milieu de
    l'axe, longueur) et l'aire vraie, des triangles `tris`. Le maillage d'un STEP n'est pas toujours posé sur la
    surface (des sommets sur les cordes du bord : jusqu'à la flèche), d'où le fichier d'abord ; une sphère sans rayon
    lu : le sommet le plus loin du centre (les cordes sont dedans) ; un cône ('pente' : tangente du demi-angle, signée
    le long de 'axe' ; 'rayon_centre' : rayon au point 'centre' de l'axe), un tore ('grand_rayon', 'petit_rayon') ;
    une nature sans ses grandeurs : `classify`, si elle la retrouve ; un cône, un tore sans leurs grandeurs, une
    autre nature : surface libre (jamais une sphère qui passerait par deux cercles)."""
    T = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    T = T[np.isfinite(T).all(axis=(1, 2))]
    if not len(T):
        return Shape(FREE)
    k = kind or {}
    genre = k.get('genre')
    P = _unique(T, noise(T))
    area = mesh_area(T)

    def vec(name):
        try:
            v = np.asarray(k.get(name), dtype=np.float64).reshape(3)
        except (TypeError, ValueError):
            return None
        if not np.isfinite(v).all():
            return None
        if name == 'centre':                              # un point : tel quel
            return v
        n = float(np.linalg.norm(v))
        return v / n if n > 0 else None

    def radius():
        try:
            r = float(k.get('rayon'))
        except (TypeError, ValueError):
            return None
        return r if math.isfinite(r) and r > 0 else None

    def num(name, low=None):
        """Un nombre du fichier, fini et non nul (`low` : au moins `low`, zéro permis) ; None sinon."""
        try:
            x = float(k.get(name))
        except (TypeError, ValueError):
            return None
        if not math.isfinite(x) or (x == 0 if low is None else x < low):
            return None
        return x

    sh = None
    c, r = vec('centre'), radius()
    if genre == 'plan':
        n = vec('normale')
        if n is None:
            got = fit_plane(T, 1e-3 * max(float(np.ptp(P, axis=0).max()), 1e-9))
            n = got.axis if got is not None else None
        if n is not None:
            o = P.mean(axis=0)
            sh = Shape(PLANE, n, o, None, float(np.abs((P - o) @ n).max()), area, area + plane_arc_area(T, n))
    elif genre == 'cylindre' and c is not None and r is not None and vec('axe') is not None:
        a = vec('axe')
        W = P - c
        z = W @ a
        centre = c + a * (float(z.min()) + float(z.max())) * 0.5
        err = float(np.abs(np.linalg.norm(W - np.outer(z, a), axis=1) - r).max())
        hollow = bool(k['creux']) if k.get('creux') is not None else None
        sh = Shape(CYLINDER, a, centre, r, err, area, _cyl_area(T, a, centre, r), float(z.max() - z.min()), hollow)
    elif genre == 'sphere' and c is not None:
        d = np.linalg.norm(P - c, axis=1)
        r = r if r is not None else float(d.max())
        N, w = _normals(T)
        hollow = float((np.einsum('ij,ij->i', N, T.mean(axis=1) - c) * w).sum()) < 0
        sh = Shape(SPHERE, None, c, r, float(np.abs(d - r).max()), area, _sphere_area(T, c, r), None, hollow)
    elif genre == CONE and c is not None and vec('axe') is not None and num('pente') and num('rayon_centre', 0.0) \
            is not None:
        pente, a = num('pente'), vec('axe')               # ρ = rayon_centre + pente · v, v le long de 'axe'
        d = a if pente > 0 else -a
        sh = Shape(CONE, d, None, None, 0.0, area, 0.0, apex=c - a * (num('rayon_centre', 0.0) / pente),
                   half_angle=math.atan(abs(pente)))
        _fill_cone(sh, T, float(surface_distance(sh, P).max()))
    elif genre == TORUS and c is not None and vec('axe') is not None and num('grand_rayon') and num('petit_rayon'):
        sh = Shape(TORUS, vec('axe'), c, num('grand_rayon'), 0.0, area, minor=num('petit_rayon'))
        sh.error = float(surface_distance(sh, P).max())
        sh.true_area = _torus_area(T, c, sh.axis, sh.radius, sh.minor)
    if sh is None and genre in (PLANE, CYLINDER, SPHERE):    # nature sans ses grandeurs : reconnue, si c'est elle
        got = classify(T)
        return got if got.kind == genre else Shape(FREE, area=area, true_area=area)
    if sh is None and genre:                              # cône, tore, autre : ni cylindre ni sphère
        return Shape(FREE, area=area, true_area=area)
    if sh is None:
        return classify(T)
    sh.exact = True
    return sh


def placed_kinds(kinds, face_body, moves) -> list:
    """Les natures des faces (`Model3D.face_kinds`) placées comme les corps déplacés dans la vue : `face_body[f]`, le
    corps de la face f ; `moves` {corps: (R, t)} (point montré = R·p + t)."""
    if not moves:
        return list(kinds or [])
    out = []
    for f, k in enumerate(kinds or []):
        b = int(face_body[f]) if f < len(face_body) else -1
        if b not in moves or not k:
            out.append(k)
            continue
        R, t = (np.asarray(x, dtype=np.float64) for x in moves[b])
        k = dict(k)
        for key in ('axe', 'normale'):
            if k.get(key) is not None:
                k[key] = (R @ np.asarray(k[key], dtype=np.float64).reshape(3)).tolist()
        if k.get('centre') is not None:
            k['centre'] = (R @ np.asarray(k['centre'], dtype=np.float64).reshape(3) + t.reshape(3)).tolist()
        out.append(k)
    return out


# --- une face maillée en morceaux d'une seule forme -----------------------------------------------------------------
def _accept(T: np.ndarray, N: np.ndarray, ok: np.ndarray, sh: Shape, tol: float) -> np.ndarray:
    """Les triangles qui sont sur la forme : leurs trois sommets à moins de `tol`, leur normale (si elle est sûre)
    comme la forme l'attend."""
    s = math.sin(math.radians(ANGLE_DEG))
    if sh.kind == PLANE:
        d = np.abs((T - sh.centre) @ sh.axis).max(axis=1)
        good = np.abs(N @ sh.axis) >= math.cos(math.radians(ANGLE_DEG))
    elif sh.kind == CYLINDER:
        W = T - sh.centre
        radial = W - (W @ sh.axis)[..., None] * sh.axis
        d = np.abs(np.linalg.norm(radial, axis=2) - sh.radius).max(axis=1)
        L = np.sqrt(np.maximum.reduce([((T[:, i] - T[:, (i + 1) % 3]) ** 2).sum(axis=1) for i in range(3)]))
        good = np.abs(N @ sh.axis) <= np.maximum(s, np.minimum(L / max(sh.radius, 1e-9), 1.0))
    elif sh.kind == SPHERE:
        W = T - sh.centre
        d = np.abs(np.linalg.norm(W, axis=2) - sh.radius).max(axis=1)
        g = T.mean(axis=1) - sh.centre
        cosang = np.abs(np.einsum('ij,ij->i', N, g)) / np.maximum(np.linalg.norm(g, axis=1), 1e-300)
        L = np.sqrt(np.maximum.reduce([((T[:, i] - T[:, (i + 1) % 3]) ** 2).sum(axis=1) for i in range(3)]))
        lim = np.maximum(math.radians(ANGLE_DEG), L / max(sh.radius, 1e-9))     # une facette : une corde
        good = cosang >= np.cos(np.minimum(lim, math.pi / 2))
    elif sh.kind in (CONE, TORUS):
        d = surface_distance(sh, T).max(axis=1)
        good = _normals_agree(T, N, ok, sh)
    else:
        return np.zeros(len(T), dtype=bool)
    return (d <= tol) & (good | ~ok)


def patches(tris, tol=None) -> tuple[np.ndarray, list]:
    """Une face maillée (triangles (n, 3, 3), d'un seul tenant) découpée en morceaux d'une seule forme : (numéro du
    morceau de chaque triangle (n,), formes des morceaux). Une face qui est déjà d'une seule forme, ou trop grande
    (`MAX_SPLIT`) : un seul morceau. Germes : les plus grands triangles d'abord ; la forme se devine sur `RINGS`
    anneaux de voisins, s'étend à tout ce qui la porte d'un seul tenant, puis s'ajuste sur le morceau entier. Au plus
    `MAX_PATCHES` morceaux et `SPLIT_SECONDS` ; un reste ne rejoint un morceau voisin que s'il est sur sa forme,
    sinon il est surface libre ; chaque morceau est contrôlé (tous ses sommets sur sa forme)."""
    from . import faces3d
    T = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    n = len(T)
    whole = classify(T, tol)                              # temps borné : `MAX_CLASSIFY`, `SAMPLE`
    if n < 4 or whole.kind != FREE or n > MAX_SPLIT:
        return np.zeros(n, dtype=np.int64), [whole]
    deadline = time.perf_counter() + SPLIT_SECONDS
    _v, idx = faces3d.merged_vertices(T, max(noise(T) * 8.0, 1e-7))
    key, tri_of, starts = faces3d._edge_pairs(idx)
    sizes = np.diff(np.r_[starts, len(key)])
    pairs = starts[sizes == 2]
    ea, eb = tri_of[pairs], tri_of[pairs + 1]
    N, a = _normals(T)
    ok = _reliable(T, a)
    nv = int(idx.max()) + 1
    span = _span(T.reshape(-1, 3))
    label = np.full(n, -1, dtype=np.int64)
    shapes: list = []
    lims: list = []                                       # écart des sommets toléré pour chaque morceau
    order = np.argsort(-a, kind='stable')
    fails = 0
    for seed in order.tolist():
        if label[seed] >= 0 or not ok[seed]:
            continue
        if len(shapes) >= MAX_PATCHES - 1 or fails >= 8 or time.perf_counter() > deadline:
            break
        free = label < 0
        ring = np.zeros(n, dtype=bool)
        ring[seed] = True
        for _ in range(RINGS):                             # anneaux de voisins (sommet commun) encore libres
            vm = np.zeros(nv, dtype=bool)
            vm[idx[ring]] = True
            ring = vm[idx].any(axis=1) & free
        sh = classify(T[ring], tol, arcs=False)
        if sh.kind == FREE:
            fails += 1
            continue
        # ce qui est sur la forme : à l'écart de l'ajustement près (un maillage précis ne mord pas sur le congé voisin)
        t = max(4.0 * sh.error, 16.0 * noise(T), 1e-6 * span) if tol is None else tol
        for _ in range(2):                                 # étendre, puis ajuster sur le morceau entier
            acc = _accept(T, N, ok, sh, t) & free
            acc[seed] = True
            keep = acc[ea] & acc[eb]
            comp = faces3d._components(n, ea[keep], eb[keep])
            part = (comp == comp[seed]) & acc
            # un cône, un tore (6, 7 inconnues) épousent un bout de n'importe quelle surface de révolution (cercle
            # osculateur de la méridienne) : réajustés et contrôlés à la tolérance d'une face entière, sans marge
            strict = sh.kind in (CONE, TORUS)
            refit = _fit(sh.kind)(T[part], None if strict else t * 4.0)
            if refit is None:
                break
            sh = refit
        if part.sum() < 2:
            fails += 1
            continue
        label[part] = len(shapes)
        shapes.append(sh)
        if sh.kind in (CONE, TORUS):
            lims.append(_tol(T[part].reshape(-1, 3), None,
                             sh.minor if sh.kind == TORUS else sh.extra.get('r_max')))
        else:
            lims.append(max(4.0 * t, _tol(T[part].reshape(-1, 3), None, sh.radius)))
    # bords et restes : au morceau voisin s'ils sont sur sa forme (à sa limite près), sinon surface libre — jamais un
    # reste loin de la forme dont il prendrait le nom (une tôle de 70 congés : au-delà de `MAX_PATCHES`, du temps)
    for _ in range(64):
        rest = label < 0
        if not rest.any():
            break
        la, lb = label[ea], label[eb]
        cand = np.r_[ea[(la < 0) & (lb >= 0)], eb[(lb < 0) & (la >= 0)]]
        to = np.r_[lb[(la < 0) & (lb >= 0)], la[(lb < 0) & (la >= 0)]]
        moved = False
        for k in np.unique(to).tolist():
            ti = np.unique(cand[to == k])
            ti = ti[label[ti] < 0]
            good = ti[_accept(T[ti], N[ti], ok[ti], shapes[k], lims[k])]
            if len(good):
                label[good] = k
                moved = True
        if not moved:
            break
    out = []
    for k, sh in enumerate(shapes):                       # contrôle : chaque sommet d'un morceau sur sa forme
        sel = label == k
        gap = mesh_gap(T[sel], sh, centres=False)
        if not gap <= lims[k]:
            label[sel] = -1
            shapes[k] = Shape(FREE)
        else:
            sh.error = max(sh.error, gap)
    # un cône, un tore d'un morceau ne bordent que des formes reconnues (un congé entre un flanc et un dessus) : un
    # morceau qui touche la surface libre est un bout de méridienne quelconque (dôme elliptique, tube ovale) que le
    # cercle osculateur épouse — rendu à la surface libre, et ainsi de suite
    for _ in range(MAX_PATCHES):
        la, lb = label[ea], label[eb]
        drop = [k for k, sh in enumerate(shapes) if sh.kind in (CONE, TORUS)
                and bool((((la == k) & (lb < 0)) | ((lb == k) & (la < 0))).any())]
        if not drop:
            break
        for k in drop:
            label[label == k] = -1
            shapes[k] = Shape(FREE)
    rest = label < 0
    if rest.any():
        label[rest] = len(shapes)
        shapes.append(Shape(FREE))
    used = np.unique(label)                               # sans les morceaux rendus à la surface libre
    remap = np.full(len(shapes), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    label, shapes = remap[label], [shapes[k] for k in used.tolist()]
    for k, sh in enumerate(shapes):                       # aires des morceaux tels qu'ils sont, restes compris
        sel = label == k
        Tk = T[sel]
        sh.area = mesh_area(Tk)
        if sh.kind == CYLINDER:
            sh.true_area = _cyl_area(Tk, sh.axis, sh.centre, sh.radius)
        elif sh.kind == SPHERE:
            sh.true_area = _sphere_area(Tk, sh.centre, sh.radius)
        elif sh.kind == PLANE:
            sh.true_area = sh.area + plane_arc_area(Tk, sh.axis)
        elif sh.kind == CONE:
            _fill_cone(sh, Tk, sh.error)
        elif sh.kind == TORUS:
            sh.true_area = _torus_area(Tk, sh.centre, sh.axis, sh.radius, sh.minor)
        else:
            sh.true_area = sh.area
        out.append(sh)
    return label, out


# --- distance entre surfaces vraies ---------------------------------------------------------------------------------
def _proj(sh, p: np.ndarray) -> np.ndarray:
    if sh is None:                                        # un point : fixe
        return p
    if sh.kind == PLANE:
        return p - float((p - sh.centre) @ sh.axis) * sh.axis
    return sh.project(p)


def mesh_gap(tris, sh, centres: bool = True) -> float:
    """Écart maximal (mm) entre le maillage `tris` et la surface vraie `sh` : sommets et (`centres`) centres des
    triangles (la flèche des cordes)."""
    T = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    if not len(T) or sh is None or sh.kind == FREE:
        return 0.0
    Q = np.concatenate([T.reshape(-1, 3), T.mean(axis=1)]) if centres else T.reshape(-1, 3)
    if sh.kind == PLANE:
        return float(np.abs((Q - sh.centre) @ sh.axis).max())
    if sh.kind in (CONE, TORUS):
        return float(surface_distance(sh, Q).max())
    W = Q - sh.centre
    if sh.kind == CYLINDER:
        W = W - np.outer(W @ sh.axis, sh.axis)
    return float(np.abs(np.linalg.norm(W, axis=1) - sh.radius).max())


def true_closest(sa, sb, pa, pb, iters: int = 200):
    """Les points les plus proches de deux surfaces VRAIES (`Shape` plan, cylindre, sphère ; None : un point fixe),
    depuis les points les plus proches des maillages `pa`, `pb` : projections alternées (le point de l'une le plus
    proche du point de l'autre, et ainsi de suite) — une fois pour un point, aussitôt fini pour deux axes parallèles
    (sur la droite qui joint les axes). Rend (pa, pb) ; le premier jet si l'une n'est ni plan, ni cylindre, ni
    sphère."""
    pa, pb = np.asarray(pa, dtype=np.float64).reshape(3), np.asarray(pb, dtype=np.float64).reshape(3)
    for sh in (sa, sb):
        if sh is not None and not (sh.kind == PLANE or sh.curved()):
            return pa, pb
    scale = max(float(np.abs(np.r_[pa, pb]).max()), 1.0)
    for _ in range(iters):
        na = _proj(sa, pb) if sa is not None else pa
        nb = _proj(sb, na) if sb is not None else pb
        moved = max(float(np.abs(na - pa).max()), float(np.abs(nb - pb).max()))
        pa, pb = na, nb
        if moved <= 1e-14 * scale:
            break
    return pa, pb


def face_shapes(tris, kind=None) -> list:
    """Les formes d'une face : celle du STEP (`kind`), sinon ses morceaux (`patches`) — pour les sondes et les
    bilans (aire vraie d'une pièce)."""
    if kind:
        return [from_kind(tris, kind)]
    return patches(tris)[1]
