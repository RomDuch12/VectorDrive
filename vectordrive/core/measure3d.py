"""Mesure de distances en 3D entre points, lignes, courbes et faces (demande du 12/12 : « Permettre en 3d de mesurer
distances entre points de controle, lignes, courbes et faces (selectionnables à la souris) »).

Module pur : numpy seul, ni Qt ni OpenGL. L'interface (`ui/measure3d_mode.py`, vue 3D) ne fait que l'appeler.

Éléments mesurables (`Element`) : un point (sommet d'une arête, nœud d'une courbe, centre d'une arête ronde, milieu
d'une arête droite), une ligne (un segment), une courbe (polyligne 3D : l'arête ou la courbe échantillonnée), une face
(ses triangles ; plane, elle porte son plan). `pick` choisit l'élément sous le rayon de la souris (point avant ligne ou
courbe, avant face, à distance d'écran comparable ; ce qu'une face cache n'est pas visé). `distance` mesure toutes les
paires : distance minimale, les deux points les plus proches, ΔX ΔY ΔZ et, quand cela a un sens, l'angle (deux lignes,
deux faces planes, une ligne et une face plane), le parallélisme et l'écart entre les deux supports parallèles.

Les calculs lourds sur triangles sont dans cinq fonctions numpy à signature fixe, au niveau du module, qu'un module
natif peut remplacer telles quelles : `ray_tris`, `dist_point_tris`, `dist_segs_segs`, `dist_segs_tris`,
`dist_tris_tris` (tableaux float64 contigus ; une primitive qui porte un nan est ignorée ; rien à mesurer : distance
`inf` et points nan, jamais d'exception). Les trois dernières bornent leur coût par des boîtes : primitives rangées le
long d'une courbe de Morton, blocs de `BLOCK`, couples de blocs traités du plus proche au plus loin, arrêt dès que
l'écart des boîtes dépasse la meilleure distance trouvée.

Idées et code repris de SolidCraft (tangency-labs/solidcraft, © 2026 SolidCraft contributors, MIT OR Apache-2.0, utilisé
sous MIT : `licences/solidcraft-LICENSE-MIT.txt`) :
- `crates/engine/src/cmd/measure_sel.rs` : un élément choisi est décrit par des points ou des triangles, deux éléments
  donnent leur distance minimale avec leurs deux points, et l'angle quand les deux ont une direction (face plane,
  arête droite) ; `fit_circle` (le cercle par trois points d'une polyligne, vérifié sur tous) est porté ici en numpy
  (`fit_circle`) pour offrir le centre d'une arête ronde ; `closest_on_triangle` a inspiré `dist_point_tris`
  (réécrit, vectorisé, par régions) ;
- `crates/ui-egui/src/view_pick.rs` (`near_edges`) : sommet avant arête avant face, tolérance en pixels, un sommet ou
  une arête derrière la face touchée (à une marge près) n'est pas visé ;
- `crates/ui-egui/src/quick_measure.rs` : la mesure lue en lignes « libellé valeur », copiée d'un clic.
De CADCraft (storytold/cadcraft, MIT OR Apache-2.0) : `crates/engine/src/cmd/inquiry.rs` (`run_dist`, `dist_text` :
distance et Delta X, Delta Y, Delta Z) et les accrochages extrémité, milieu, centre, nœud de
`crates/engine/src/snap.rs` (`mode::END`, `MID`, `CEN`, `NOD`) — idées seulement, aucun code repris.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

#: natures d'élément
POINT, LINE, CURVE, FACE = 'point', 'ligne', 'courbe', 'face'
KINDS = (POINT, LINE, CURVE, FACE)
#: angle (°) sous lequel deux lignes, deux plans, une ligne et un plan sont dits parallèles
PARALLEL_DEG = 0.05
#: pli (°) au-delà duquel deux segments d'arête qui se suivent sont deux arêtes (un cercle en 9 côtés ou plus : une)
SHARP_DEG = 40.0
#: maillage sans vraies arêtes : un segment tant de fois plus long que son voisin est une autre arête (`chains`)
LEN_RATIO = 3.0
#: maillage : écart (mm) toléré au cercle d'une arête ronde — ses arêtes vives ont leurs sommets arrondis au µm
#: (`io.model3d.sharp_edges`), jusqu'à 0,9 µm d'un point à son arrondi
MESH_ROUND = 1e-3
#: marge de visibilité : ce qui est derrière une face de moins de tant de pixels (taille du pixel à cet endroit du
#: modèle, pas taille de la pièce) est dit posé dessus, donc visible
VIS_PX = 0.5
#: en plus, pour une trajectoire posée sur la pièce : la flèche des facettes sous lesquelles elle passe (mm)
SAG = 0.05
#: ce qu'est (`Element.what`) un élément posé sur la pièce : trajectoire, courbe ajoutée, leurs nœuds
ON_PART = ('parcours', 'courbe', 'noeud')
#: couples de blocs de la table des écarts tenus à la fois en mémoire (`_closest`)
TABLE = 1 << 17
#: primitives par bloc (boîtes), couples de blocs par lot, couples traités d'un coup sans boîtes, par tranche
BLOCK = 16
BATCH = 512
DIRECT = 16384
CHUNK = 1 << 16
#: couples mesurés d'un coup dans un lot de blocs (triés par borne : la suite est souvent écartée par le résultat)
SLICE = 4096


def _nan3() -> np.ndarray:
    return np.full(3, np.nan)


def _dot(a, b):
    return np.einsum('...i,...i->...', a, b)


def _arr(x, shape) -> np.ndarray:
    """Tableau float64 contigu (n, *shape) ; vide si `x` n'a pas cette forme."""
    try:
        return np.ascontiguousarray(x, dtype=np.float64).reshape((-1,) + tuple(shape))
    except (TypeError, ValueError):
        return np.zeros((0,) + tuple(shape))


def _finite(a: np.ndarray) -> np.ndarray:
    """Les primitives sans nan ni infini."""
    return np.isfinite(a).all(axis=tuple(range(1, a.ndim)))


def _vec(v):
    """Vecteur (3,) fini, ou None."""
    try:
        a = np.asarray(v, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        return None
    return a if np.isfinite(a).all() else None


# --- couples de primitives (vectorisés : une ligne par couple) -------------------------------------------------------
def _pt_seg(p, a, b):
    """Point de [a, b] le plus proche de p."""
    ab = b - a
    den = _dot(ab, ab)
    t = np.clip(_dot(p - a, ab) / np.where(den > 0, den, 1.0), 0.0, 1.0)
    return a + ab * np.where(den > 0, t, 0.0)[..., None]


def _seg_seg(p1, q1, p2, q2):
    """Points les plus proches des segments [p1, q1] et [p2, q2] (segments réduits à un point compris)."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f, c, b = np.broadcast_arrays(_dot(d1, d1), _dot(d2, d2), _dot(d2, r), _dot(d1, r), _dot(d1, d2))
    az, ez = a <= 1e-300, e <= 1e-300
    sa, se = np.where(az, 1.0, a), np.where(ez, 1.0, e)
    den = a * e - b * b
    ok = den > 1e-14 * a * e                              # pas parallèles
    s = np.where(ok, np.clip((b * f - c * e) / np.where(ok, den, 1.0), 0.0, 1.0), 0.0)
    t = (b * s + f) / se
    s = np.where(t < 0.0, np.clip(-c / sa, 0.0, 1.0), s)
    s = np.where(t > 1.0, np.clip((b - c) / sa, 0.0, 1.0), s)
    t = np.clip(t, 0.0, 1.0)
    s = np.where(az, 0.0, s)
    t = np.where(az & ~ez, np.clip(f / se, 0.0, 1.0), t)
    t = np.where(ez, 0.0, t)
    s = np.where(ez & ~az, np.clip(-c / sa, 0.0, 1.0), s)
    return p1 + d1 * s[..., None], p2 + d2 * t[..., None]


def _pt_tri(p, a, b, c):
    """Point du triangle (a, b, c) le plus proche de p (par régions : sommets, côtés, intérieur)."""
    p, a, b, c = np.broadcast_arrays(p, a, b, c)
    ab, ac = b - a, c - a
    ap, bp, cp = p - a, p - b, p - c
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4

    def div(x, y):
        return x / np.where(np.abs(y) > 0, y, 1.0)
    den = va + vb + vc
    q = a + ab * div(vb, den)[..., None] + ac * div(vc, den)[..., None]              # dedans
    m = (va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0)                                  # côté bc
    q = np.where(m[..., None], b + (c - b) * div(d4 - d3, (d4 - d3) + (d5 - d6))[..., None], q)
    m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)                                            # côté ac
    q = np.where(m[..., None], a + ac * div(d2, d2 - d6)[..., None], q)
    q = np.where(((d6 >= 0) & (d5 <= d6))[..., None], c, q)                          # sommet c
    m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)                                            # côté ab
    q = np.where(m[..., None], a + ab * div(d1, d1 - d3)[..., None], q)
    q = np.where(((d3 >= 0) & (d4 <= d3))[..., None], b, q)                          # sommet b
    q = np.where(((d1 <= 0) & (d2 <= 0))[..., None], a, q)                           # sommet a
    n = np.cross(ab, ac)
    flat = _dot(n, n) <= 1e-24 * _dot(ab, ab) * _dot(ac, ac)                         # triangle aplati : ses côtés
    if flat.any():
        _d, _x, y = _best([(p, _pt_seg(p, a, b)), (p, _pt_seg(p, b, c)), (p, _pt_seg(p, c, a))])
        q = np.where(flat[..., None], y, q)
    return q


def _seg_hits_tri(p, q, a, b, c):
    """Le segment [p, q] traverse-t-il le triangle ? (oui ou non, point de traversée)."""
    d, e1, e2 = q - p, b - a, c - a
    h = np.cross(d, e2)
    det = _dot(e1, h)
    ok = np.abs(det) > 1e-12 * np.sqrt(_dot(e1, e1) * _dot(e2, e2) * _dot(d, d))
    inv = 1.0 / np.where(ok, det, 1.0)
    s = p - a
    u = _dot(s, h) * inv
    k = np.cross(s, e1)
    v = _dot(d, k) * inv
    t = _dot(e2, k) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t >= 0) & (t <= 1)
    return hit, p + d * np.where(hit, t, 0.0)[..., None]


def _best(cands):
    """Le plus court de plusieurs couples de points (x, y) proposés pour chaque ligne : (d², x, y)."""
    d2 = pa = pb = None
    for x, y in cands:
        x, y = np.broadcast_arrays(x, y)
        w = x - y
        e = _dot(w, w)
        if d2 is None:
            d2, pa, pb = e, np.array(x), np.array(y)
        else:
            m = e < d2
            d2 = np.where(m, e, d2)
            pa = np.where(m[..., None], x, pa)
            pb = np.where(m[..., None], y, pb)
    return d2, pa, pb


def _seg_tri(p, q, a, b, c):
    """Segment [p, q] et triangle : (d², point du segment, point du triangle)."""
    cands = [(x, _pt_tri(x, a, b, c)) for x in (p, q)]
    cands += [_seg_seg(p, q, u, v) for u, v in ((a, b), (b, c), (c, a))]
    d2, pa, pb = _best(cands)
    hit, pt = _seg_hits_tri(p, q, a, b, c)
    if hit.any():
        d2 = np.where(hit, 0.0, d2)
        pa = np.where(hit[..., None], pt, pa)
        pb = np.where(hit[..., None], pt, pb)
    return d2, pa, pb


def _tri_tri(A, B):
    """Deux triangles (n, 3, 3) : (d², point de A, point de B) — côtés deux à deux, sommets contre triangle, côté
    qui traverse l'autre triangle."""
    ea = [(A[:, i], A[:, (i + 1) % 3]) for i in range(3)]
    eb = [(B[:, i], B[:, (i + 1) % 3]) for i in range(3)]
    cands = [_seg_seg(u1, v1, u2, v2) for u1, v1 in ea for u2, v2 in eb]
    cands += [(A[:, i], _pt_tri(A[:, i], B[:, 0], B[:, 1], B[:, 2])) for i in range(3)]
    cands += [(_pt_tri(B[:, i], A[:, 0], A[:, 1], A[:, 2]), B[:, i]) for i in range(3)]
    d2, pa, pb = _best(cands)
    for edges, T in ((ea, B), (eb, A)):
        for u, v in edges:
            hit, pt = _seg_hits_tri(u, v, T[:, 0], T[:, 1], T[:, 2])
            if hit.any():
                d2 = np.where(hit, 0.0, d2)
                pa = np.where(hit[..., None], pt, pa)
                pb = np.where(hit[..., None], pt, pb)
    return d2, pa, pb


# --- deux ensembles de primitives : boîtes, blocs, du plus proche au plus loin ----------------------------------------
def _morton(c: np.ndarray) -> np.ndarray:
    """Clé de Morton (10 bits par axe) des centres `c` (n, 3) : deux clés voisines, deux centres voisins."""
    lo = c.min(axis=0)
    span = max(float((c.max(axis=0) - lo).max()), 1e-300)
    q = np.minimum(((c - lo) / span * 1023.0).astype(np.uint64), 1023)

    def spread(x):
        x = (x | (x << np.uint64(16))) & np.uint64(0x030000FF)
        x = (x | (x << np.uint64(8))) & np.uint64(0x0300F00F)
        x = (x | (x << np.uint64(4))) & np.uint64(0x030C30C3)
        return (x | (x << np.uint64(2))) & np.uint64(0x09249249)
    return spread(q[:, 0]) | (spread(q[:, 1]) << np.uint64(1)) | (spread(q[:, 2]) << np.uint64(2))


def _blocks(lo: np.ndarray, hi: np.ndarray):
    """Primitives rangées par blocs de `BLOCK` voisines : (membres (nb, BLOCK), boîtes basses, boîtes hautes) ; le
    dernier bloc est complété par sa dernière primitive, répétée."""
    order = np.argsort(_morton((lo + hi) * 0.5), kind='stable')
    pad = (-len(order)) % BLOCK
    if pad:
        order = np.r_[order, np.full(pad, order[-1])]
    M = order.reshape(-1, BLOCK)
    return M, lo[M].min(axis=1), hi[M].max(axis=1)


def _gap2(alo, ahi, blo, bhi):
    """Carré de l'écart entre boîtes (0 si elles se touchent) : jamais plus que la vraie distance."""
    g = np.maximum(0.0, np.maximum(alo - bhi, blo - ahi))
    return _dot(g, g)


def _sep2(PA, PB):
    """Borne basse du carré de la distance entre primitives (sommets (n, k, 3)) : l'écart de leurs projections sur
    l'axe de leurs centres et, pour un triangle, sur sa normale (deux faces courbes voisines : presque la distance)."""
    def gap(u):
        n = np.sqrt(_dot(u, u))
        ok = n > 1e-300
        u = u / np.where(ok, n, 1.0)[:, None]
        sa, sb = np.einsum('nki,ni->nk', PA, u), np.einsum('nki,ni->nk', PB, u)
        g = np.maximum(sb.min(axis=1) - sa.max(axis=1), sa.min(axis=1) - sb.max(axis=1))
        return np.where(ok, np.maximum(g, 0.0), 0.0)

    g = gap(PB.mean(axis=1) - PA.mean(axis=1))
    for P in (PA, PB):
        if P.shape[1] == 3:
            g = np.maximum(g, gap(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])))
    g = g * (1.0 - 1e-12)                                 # l'arrondi ne doit jamais écarter le vrai minimum
    return g * g


def _closest(alo, ahi, blo, bhi, exact, bound=None):
    """Le couple le plus proche de deux ensembles de primitives de boîtes (`alo`, `ahi`) et (`blo`, `bhi`) ;
    `exact(ia, ib)` rend (d², point de A, point de B) pour chaque couple d'indices ; `bound(ia, ib)` : une borne
    basse de d², moins chère, qui écarte les couples des boîtes voisines. Rend (d², pa, pb)."""
    n, k = len(alo), len(blo)
    best = [math.inf, _nan3(), _nan3()]

    def run(ia, ib):
        for s in range(0, len(ia), CHUNK):
            d2, pa, pb = exact(ia[s:s + CHUNK], ib[s:s + CHUNK])
            d2 = np.where(np.isfinite(d2), d2, np.inf)
            j = int(np.argmin(d2))
            if d2[j] < best[0]:
                best[0], best[1], best[2] = float(d2[j]), np.array(pa[j]), np.array(pb[j])

    if n * k <= DIRECT:
        ia, ib = np.divmod(np.arange(n * k), k)
        run(ia, ib)
        return tuple(best)
    # amorce : les centres les plus proches (échantillon, puis affinés sur tout l'ensemble)
    ca, cb = (alo + ahi) * 0.5, (blo + bhi) * 0.5
    sa = np.unique(np.linspace(0, n - 1, min(n, 512)).astype(np.int64))
    sb = np.unique(np.linspace(0, k - 1, min(k, 512)).astype(np.int64))
    w = ca[sa][:, None, :] - cb[sb][None, :, :]
    i, j = np.unravel_index(int(np.argmin(_dot(w, w))), (len(sa), len(sb)))
    i, j = int(sa[i]), int(sb[j])
    for _ in range(2):
        j = int(np.argmin(_dot(cb - ca[i], cb - ca[i])))
        i = int(np.argmin(_dot(ca - cb[j], ca - cb[j])))
    run(np.array([i]), np.array([j]))
    MA, Alo, Ahi = _blocks(alo, ahi)
    MB, Blo, Bhi = _blocks(blo, bhi)
    na, nb = len(MA), len(MB)
    # la table des écarts de blocs (na × nb) n'est jamais tenue entière : `rows` lignes à la fois (mémoire bornée
    # par `TABLE` couples, quelle que soit la taille des faces)
    rows = max(1, TABLE // nb)
    low = np.empty(na)                                   # écart de chaque bloc de A au bloc de B le plus proche
    for s in range(0, na, rows):
        low[s:s + rows] = _gap2(Alo[s:s + rows, None, :], Ahi[s:s + rows, None, :],
                                Blo[None, :, :], Bhi[None, :, :]).min(axis=1)
    order = np.argsort(low, kind='stable')               # les blocs de A les plus près de B d'abord
    for r in range(0, na, rows):
        ra = order[r:r + rows]
        ra = ra[low[ra] < best[0]]                       # triés : plus rien de mieux après la première tranche vide
        if not len(ra):
            break
        L = _gap2(Alo[ra][:, None, :], Ahi[ra][:, None, :], Blo[None, :, :], Bhi[None, :, :]).ravel()
        todo = np.flatnonzero(L < best[0])
        todo = todo[np.argsort(L[todo], kind='stable')]
        for s in range(0, len(todo), BATCH):
            part = todo[s:s + BATCH]
            part = part[L[part] < best[0]]               # triés : plus rien de mieux après le premier lot vide
            if not len(part):
                break
            ba, bb = np.divmod(part, nb)
            ia = np.broadcast_to(MA[ra[ba]][:, :, None], (len(part), BLOCK, BLOCK)).ravel()
            ib = np.broadcast_to(MB[bb][:, None, :], (len(part), BLOCK, BLOCK)).ravel()
            g = _gap2(alo[ia], ahi[ia], blo[ib], bhi[ib])
            keep = np.flatnonzero(g < best[0])
            g = g[keep]
            if bound is not None and len(keep) > 256:
                g = np.maximum(g, bound(ia[keep], ib[keep]))
                ok = g < best[0]
                keep, g = keep[ok], g[ok]
            keep = keep[np.argsort(g, kind='stable')]    # les plus proches d'abord : la borne tombe vite
            g = np.sort(g, kind='stable')
            for c in range(0, len(keep), SLICE):
                if not g[c] < best[0]:
                    break
                sub = keep[c:c + SLICE]
                sub = sub[g[c:c + SLICE] < best[0]]
                run(ia[sub], ib[sub])
        del L, todo
    return tuple(best)


def _ray_hits(tris, origins, d):
    """Premier triangle de `tris` (m, 3, 3) touché par chacun des rayons parallèles `origins[j]` + t·`d` (r, 3) :
    t (r,), `inf` pour un rayon qui n'en touche aucun (Möller-Trumbore, par tranches : mémoire bornée)."""
    out = np.full(len(origins), np.inf)
    if not len(tris) or not len(origins):
        return out
    with np.errstate(all='ignore'):
        v0 = tris[:, 0]
        e1, e2 = tris[:, 1] - v0, tris[:, 2] - v0
        p = np.cross(d, e2)
        det = _dot(e1, p)
        ok = np.abs(det) > 1e-14 * np.sqrt(_dot(e1, e1) * _dot(e2, e2) * float(d @ d))
        inv = 1.0 / np.where(ok, det, 1.0)
        qd, nrm = np.cross(e1, d), np.cross(e1, e2)
        step = max(1, (1 << 18) // len(tris))
        eps = 1e-9
        for a in range(0, len(origins), step):
            s = origins[a:a + step, None, :] - v0[None, :, :]
            u = np.einsum('rmi,mi->rm', s, p) * inv
            v = np.einsum('rmi,mi->rm', s, qd) * inv
            dist = np.einsum('rmi,mi->rm', s, nrm) * inv
            hit = ok & (u >= -eps) & (v >= -eps) & (u + v <= 1 + eps) & (dist > 0) & np.isfinite(dist)
            out[a:a + step] = np.where(hit, dist, np.inf).min(axis=1)
    return out


def _seg_screen(o, d, a, b, scale):
    """Écart à l'écran, en pixels, du rayon `o` + t·`d` (d unitaire) aux segments [a, b] (n, 3) : (px, point du
    segment le plus proche À L'ÉCRAN, sa distance t le long du rayon) ; px `inf` pour un segment derrière l'œil.
    Un pixel vaut `scale[0] + scale[1]·t` : le long du segment, l'écart au rayon et t sont affines, leur quotient
    n'a qu'un minimum (la droite projetée) — pris entre les bouts de la partie devant l'œil."""
    ta, tb = (a - o) @ d, (b - o) @ d
    wa = (a - o) - ta[:, None] * d
    w1 = ((b - o) - tb[:, None] * d) - wa
    t1 = tb - ta
    c0, c1 = scale[0] + scale[1] * ta, scale[1] * t1
    tmin = 1e-9
    cut = np.clip((tmin - ta) / np.where(t1 != 0, t1, 1.0), 0.0, 1.0)
    lo, hi = np.where(t1 > 0, cut, 0.0), np.where(t1 < 0, cut, 1.0)
    front = np.maximum(ta, tb) >= tmin
    ww, w01, w11 = _dot(wa, wa), _dot(wa, w1), _dot(w1, w1)
    den = c0 * w11 - c1 * w01
    flat = np.abs(den) <= 1e-300
    us = np.clip(np.where(flat, 0.0, (c1 * ww - c0 * w01) / np.where(flat, 1.0, den)), lo, hi)
    px, u = np.full(len(a), np.inf), np.zeros(len(a))
    for cand in (us, lo, hi):
        w = wa + cand[:, None] * w1
        f = np.sqrt(_dot(w, w)) / np.maximum(c0 + cand * c1, 1e-300)
        better = f < px
        px, u = np.where(better, f, px), np.where(better, cand, u)
    px = np.where(front & np.isfinite(px), px, np.inf)
    return px, a + u[:, None] * (b - a), ta + u * t1


# --- les cinq fonctions à signature fixe : le moteur natif s'il les offre, sinon le numpy d'ici -----------------------
#: False : jamais le moteur natif (`core.mesh_native`), toujours le numpy de ce module (essais, comparaison) ; la
#: variable d'environnement VECTORDRIVE_MESH_PYTHON=1 a le même effet pour tout le processus
USE_NATIVE = True
_SKIP = object()


def _native(name, *args):
    """Le résultat de la fonction `name` du moteur natif des maillages (`core.mesh_native`, entrées déjà mises en
    tableaux float64 sans primitive non finie) ; `_SKIP` s'il ne l'offre pas, si `USE_NATIVE` est faux, ou s'il
    refuse l'entrée (coordonnée au-delà de 1e60, rien de valide) : le numpy d'ici fait alors le calcul."""
    if not USE_NATIVE:
        return _SKIP
    from . import mesh_native                        # ici, pas en tête : le noyau s'importe seul (numpy)
    if not mesh_native.available(name):
        return _SKIP
    try:
        return getattr(mesh_native, name)(*args)
    except (ValueError, RuntimeError):
        return _SKIP


def ray_tris(tris, o, d):
    """Premier triangle de `tris` (m, 3, 3) touché par le rayon `o` + t·`d` (t > 0, des deux côtés) : (t, indice),
    ou None s'il n'en touche aucun (Möller-Trumbore)."""
    t, o, d = _arr(tris, (3, 3)), _vec(o), _vec(d)
    if not len(t) or o is None or d is None or not float(d @ d) > 0:
        return None
    r = _native('ray_tris', t, o, d)
    if r is None:
        return None
    if r is not _SKIP and r[0] > 0.0:                # t = 0 (départ sur un triangle) : au numpy, qui veut t > 0
        return float(r[0]), int(r[1])
    with np.errstate(all='ignore'):
        v0 = t[:, 0]
        e1, e2 = t[:, 1] - v0, t[:, 2] - v0
        p = np.cross(d, e2)
        det = _dot(e1, p)
        ok = np.abs(det) > 1e-14 * np.sqrt(_dot(e1, e1) * _dot(e2, e2) * float(d @ d))
        inv = 1.0 / np.where(ok, det, 1.0)
        s = o - v0
        u = _dot(s, p) * inv
        q = np.cross(s, e1)
        v = (q @ d) * inv
        dist = _dot(e2, q) * inv
        eps = 1e-9
        hit = ok & (u >= -eps) & (v >= -eps) & (u + v <= 1 + eps) & (dist > 0) & np.isfinite(dist)
    if not hit.any():
        return None
    dist = np.where(hit, dist, np.inf)
    i = int(np.argmin(dist))
    return float(dist[i]), i


def dist_point_tris(p, tris):
    """Distance du point `p` (3,) aux triangles `tris` (m, 3, 3) : (d, point le plus proche sur les triangles)."""
    t, p = _arr(tris, (3, 3)), _vec(p)
    if p is None or not len(t):
        return math.inf, _nan3()
    t = t[_finite(t)]
    if not len(t):
        return math.inf, _nan3()
    r = _native('dist_point_tris', p, t)
    if r is not _SKIP:
        return float(r[0]), np.array(r[1], dtype=np.float64)
    q = _pt_tri(p, t[:, 0], t[:, 1], t[:, 2])
    w = q - p
    d2 = _dot(w, w)
    i = int(np.argmin(d2))
    return math.sqrt(float(d2[i])), np.array(q[i])


def _sets(a, b, shape, exact, name):
    a, b = _arr(a, shape[0]), _arr(b, shape[1])
    a, b = a[_finite(a)], b[_finite(b)]
    if not len(a) or not len(b):
        return math.inf, _nan3(), _nan3()
    r = _native(name, a, b)
    if r is not _SKIP:
        return float(r[0]), np.array(r[1], dtype=np.float64), np.array(r[2], dtype=np.float64)
    d2, pa, pb = _closest(a.min(axis=1), a.max(axis=1), b.min(axis=1), b.max(axis=1),
                          lambda i, j: exact(a[i], b[j]), lambda i, j: _sep2(a[i], b[j]))
    return (math.sqrt(d2), pa, pb) if math.isfinite(d2) else (math.inf, _nan3(), _nan3())


def dist_segs_segs(a, b):
    """Distance minimale entre les segments `a` (n, 2, 3) et `b` (k, 2, 3) : (d, point sur a, point sur b)."""
    return _sets(a, b, ((2, 3), (2, 3)), lambda s, t: _best([_seg_seg(s[:, 0], s[:, 1], t[:, 0], t[:, 1])]),
                 'dist_segs_segs')


def dist_segs_tris(segs, tris):
    """Distance minimale entre les segments `segs` (n, 2, 3) et les triangles `tris` (m, 3, 3) : (d, point sur les
    segments, point sur les triangles) ; 0 si un segment traverse un triangle."""
    return _sets(segs, tris, ((2, 3), (3, 3)),
                 lambda s, t: _seg_tri(s[:, 0], s[:, 1], t[:, 0], t[:, 1], t[:, 2]), 'dist_segs_tris')


def dist_tris_tris(a, b):
    """Distance minimale entre les triangles `a` (m, 3, 3) et `b` (k, 3, 3) : (d, point sur a, point sur b) ; 0
    s'ils se coupent."""
    return _sets(a, b, ((3, 3), (3, 3)), _tri_tri, 'dist_tris_tris')


# --- éléments mesurables ---------------------------------------------------------------------------------------------
@dataclass(eq=False)
class Element:
    """Un élément mesurable : `kind` (POINT, LINE, CURVE, FACE), ses points `pts` (point : 1 ; ligne : 2 ; courbe :
    k) ou ses triangles `tris` (face), `what` (ce qu'il est : 'sommet', 'noeud', 'centre', 'milieu', 'arete',
    'parcours'…), `ref` (d'où il vient, libre)."""
    kind: str
    pts: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    tris: np.ndarray = field(default_factory=lambda: np.zeros((0, 3, 3)))
    what: str = ''
    ref: object = None
    _plane: object = field(default=False, repr=False)
    _shape: object = field(default=False, repr=False)

    def is_empty(self) -> bool:
        """Rien à mesurer : pas de point fini, moins de deux points pour une ligne ou une courbe, aucun triangle."""
        if self.kind == FACE:
            return not bool(_finite(self.tris).any())
        need = 1 if self.kind == POINT else 2
        return len(self.pts) < need or not bool(np.isfinite(self.pts).all())

    def segs(self) -> np.ndarray:
        """Ses segments (n, 2, 3) : un point est un segment nul."""
        p = self.pts
        if self.kind == POINT:
            return np.ascontiguousarray(np.stack([p[:1], p[:1]], axis=1))
        return np.ascontiguousarray(np.stack([p[:-1], p[1:]], axis=1))

    def length(self) -> float:
        """Longueur d'une ligne ou d'une courbe (0 sinon)."""
        if self.kind in (LINE, CURVE) and len(self.pts) > 1:
            return float(np.linalg.norm(np.diff(self.pts, axis=0), axis=1).sum())
        return 0.0

    def area(self) -> float:
        """Aire d'une face (0 sinon)."""
        t = self.tris
        if self.kind != FACE or not len(t):
            return 0.0
        return float(np.nansum(np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)) * 0.5)

    def plane(self):
        """(normale unitaire, cote le long de la normale) d'une face plane, sinon None."""
        if self._plane is False:
            self._plane = plane_of(self.tris) if self.kind == FACE else None
        return self._plane

    def shape(self):
        """La forme d'une face (`core.shape3d.Shape` : plan, cylindre, sphère, surface libre — rayon, axe, centre,
        aire vraie), reconnue sur ses triangles s'il le faut (une face d'un STEP : posée par la scène) ; None pour un
        point, une ligne, une courbe."""
        if self.kind != FACE or self.is_empty():
            return None
        if self._shape is False:
            from . import shape3d
            if len(self.tris) > shape3d.MAX_CLASSIFY:      # relief géant : surface libre, sans attendre
                self._shape = shape3d.Shape(shape3d.FREE, area=self.area(), true_area=self.area())
            else:
                self._shape = shape3d.classify(self.tris)
        return self._shape

    def centre(self):
        """Le centre d'un point (lui-même) ou d'une face sphérique, sinon None."""
        if self.is_empty():
            return None
        if self.kind == POINT:
            return np.array(self.pts[0])
        sh = self.shape()
        return None if sh is None or sh.kind != 'sphere' else np.asarray(sh.centre, dtype=np.float64)

    def support(self):
        """('ligne', direction unitaire, un point) d'une ligne, ('plan', normale, un point) d'une face plane, ('axe',
        direction, un point) de l'axe d'une face cylindrique, sinon None : ce qui donne un angle et un parallélisme."""
        if self.is_empty():
            return None
        if self.kind == LINE:
            d = self.pts[-1] - self.pts[0]
            n = float(np.linalg.norm(d))
            return ('ligne', d / n, self.pts[0]) if n > 0 else None
        if self.kind == FACE and self.plane() is not None:
            nrm, off = self.plane()
            return ('plan', nrm, nrm * off)
        sh = self.shape()
        if sh is not None and sh.kind in ('cylindre', 'cone', 'tore'):           # un cône, un tore : leur axe aussi
            return ('axe', np.asarray(sh.axis, dtype=np.float64), np.asarray(sh.centre, dtype=np.float64))
        return None


def point(p, what: str = '', ref=None) -> Element:
    return Element(POINT, _arr(p, (3,))[:1], what=what, ref=ref)


def line(a, b, what: str = '', ref=None) -> Element:
    return Element(LINE, np.concatenate([_arr(a, (3,))[:1], _arr(b, (3,))[:1]]), what=what, ref=ref)


def curve(pts, what: str = '', ref=None) -> Element:
    return Element(CURVE, _arr(pts, (3,)), what=what, ref=ref)


def face(tris, what: str = '', ref=None) -> Element:
    return Element(FACE, tris=_arr(tris, (3, 3)), what=what, ref=ref)


def is_straight(pts, tol: float | None = None) -> bool:
    """La polyligne `pts` (k, 3) est-elle un segment de droite (ouverte, ses points sur la corde, dans l'ordre) ?"""
    p = _arr(pts, (3,))
    if len(p) < 2 or not np.isfinite(p).all():
        return False
    d = p[-1] - p[0]
    n = float(np.linalg.norm(d))
    if n <= 0:
        return False
    if tol is None:
        tol = max(n * 1e-6, float(np.abs(p).max()) * 4e-7, 1e-9)
    w = p - p[0]
    t = w @ (d / n)
    off = np.linalg.norm(w - np.outer(t, d / n), axis=1)
    return bool(off.max() <= tol and (np.diff(t) >= -tol).all())


def edge(pts, what: str = 'arete', ref=None) -> Element:
    """Une arête ou une courbe échantillonnée : une ligne si elle est droite, sinon une courbe."""
    p = _arr(pts, (3,))
    return line(p[0], p[-1], what, ref) if is_straight(p) else curve(p, what, ref)


def plane_of(tris, tol: float | None = None):
    """(normale unitaire, cote) du plan qui porte tous les triangles, à `tol` près (par défaut : le millionième de
    leur étendue, le bruit de coordonnées en simple précision) ; None s'ils ne sont pas dans un plan."""
    t = _arr(tris, (3, 3))
    t = t[_finite(t)]
    if not len(t):
        return None
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a2 = np.linalg.norm(n, axis=1)
    k = int(np.argmax(a2))
    if not a2[k] > 0:
        return None
    ref = n[k] / a2[k]
    n = (n * np.where(n @ ref < 0, -1.0, 1.0)[:, None]).sum(axis=0)       # tournés du même côté, pondérés par l'aire
    n = n / float(np.linalg.norm(n))
    pts = t.reshape(-1, 3)
    off = pts @ n
    if tol is None:
        tol = max(float(np.ptp(pts, axis=0).max()) * 1e-6, float(np.abs(pts).max()) * 4e-7, 1e-9)
    lo, hi = float(off.min()), float(off.max())
    if hi - lo > 2 * tol:
        return None
    return n, (lo + hi) * 0.5


def fit_circle(pts, tol: float):
    """(centre, axe unitaire, rayon) du cercle qui passe par tous les points de la polyligne `pts`, à `tol` près ;
    None sinon. Porté de SolidCraft (`crates/engine/src/cmd/measure_sel.rs`, `fit_circle`, MIT) : le cercle par le
    premier point, celui du tiers et celui des deux tiers, vérifié sur tous."""
    p = _arr(pts, (3,))
    if len(p) > 1 and np.allclose(p[0], p[-1], rtol=0.0, atol=tol):
        p = p[:-1]                                       # boucle fermée : son dernier point est le premier
    n = len(p) - 1
    if n < 3 or not np.isfinite(p).all():
        return None
    a, b, c = p[0], p[max(1, n // 3)], p[max(2, 2 * n // 3)]
    u, v = b - a, c - a
    w = np.cross(u, v)
    w2 = float(w @ w)
    if not w2 > float(u @ u) * float(v @ v) * 1e-16:
        return None
    centre = a + np.cross(v * float(u @ u) - u * float(v @ v), w) / (2.0 * w2)
    axis = w / math.sqrt(w2)
    radius = float(np.linalg.norm(centre - a))
    r = p - centre
    on = bool((np.abs(np.linalg.norm(r, axis=1) - radius) <= tol).all() and (np.abs(r @ axis) <= tol).all())
    return (centre, axis, radius) if on and math.isfinite(radius) else None


def chains(segments, sharp_deg: float = SHARP_DEG, merge: float | None = None, ratio: float | None = None) -> list:
    """Les segments d'arête (m, 2, 3) réunis en polylignes (k, 3) : une chaîne s'arrête à un sommet où se rejoignent
    plus ou moins de deux segments, ou qui plie de plus de `sharp_deg` ; une boucle sans tel sommet finit sur son
    premier point. `ratio` (maillage sans vraies arêtes, STL) : elle s'arrête aussi où un segment est `ratio` fois
    plus long que son voisin sans être dans son prolongement — un côté droit suivi d'un arrondi en petites cordes."""
    s = _arr(segments, (2, 3))
    s = s[_finite(s)]
    if not len(s):
        return []
    pts = s.reshape(-1, 3)
    step = merge or max(float(np.ptp(pts, axis=0).max()) * 1e-7, float(np.abs(pts).max()) * 4e-7, 1e-9)
    _u, first, inv = np.unique(np.round(pts / step).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    V = pts[first]
    e = np.asarray(inv).reshape(-1, 2)
    e = e[e[:, 0] != e[:, 1]]
    if not len(e):
        return []
    e = np.unique(np.sort(e, axis=1), axis=0)
    src = np.r_[e[:, 0], e[:, 1]]
    dst = np.r_[e[:, 1], e[:, 0]]
    eid = np.r_[np.arange(len(e)), np.arange(len(e))]
    order = np.argsort(src, kind='stable')
    src, dst, eid = src[order], dst[order], eid[order]
    starts = np.searchsorted(src, np.arange(len(V) + 1))
    deg = np.diff(starts)
    brk = deg != 2
    two = np.flatnonzero(deg == 2)
    if len(two):                                          # deux segments : un pli vif est une rupture
        u = V[dst[starts[two]]] - V[two]
        w = V[dst[starts[two] + 1]] - V[two]
        lu, lw = np.linalg.norm(u, axis=1), np.linalg.norm(w, axis=1)
        cosang = _dot(u, w) / np.maximum(lu * lw, 1e-300)
        sharp = cosang > -math.cos(math.radians(sharp_deg))
        if ratio:
            sharp |= (np.maximum(lu, lw) > ratio * np.minimum(lu, lw)) & (cosang > -math.cos(math.radians(0.5)))
        brk[two[sharp]] = True
    dstL, eidL, startL, brkL = dst.tolist(), eid.tolist(), starts.tolist(), brk.tolist()
    used = [False] * len(e)
    out = []

    def walk(v0: int, k: int) -> list:
        path = [v0]
        while True:
            used[eidL[k]] = True
            v = dstL[k]
            path.append(v)
            if brkL[v] or v == v0:
                return path
            k = startL[v] if not used[eidL[startL[v]]] else startL[v] + 1
            if used[eidL[k]]:
                return path

    for v in np.flatnonzero(brk).tolist():
        for k in range(startL[v], startL[v + 1]):
            if not used[eidL[k]]:
                out.append(V[walk(v, k)])
    srcL = src.tolist()
    for k in range(len(srcL)):                            # boucles sans sommet de rupture
        if not used[eidL[k]]:
            out.append(V[walk(srcL[k], k)])
    return out


# --- distance entre deux éléments ------------------------------------------------------------------------------------
@dataclass
class Measure:
    """Mesure entre deux éléments : `ok` (faux : élément vide ou nan, rien de mesuré), `distance` minimale, les
    points les plus proches `pa` (sur le premier) et `pb` (sur le second), `dx`, `dy`, `dz` (de pa à pb) ; quand les
    deux éléments ont un support (ligne, face plane) : `angle` en degrés (0 à 90 ; ligne et plan : l'angle de la ligne
    sur le plan), `parallel`, et `gap`, l'écart entre les deux supports parallèles (droites ou plans entiers) ;
    `supports` : ce que sont ces supports ('ligne', 'plan', 'axe' d'une face cylindrique : deux axes parallèles, `gap`
    est l'entraxe) ; `centres` : la distance des centres quand l'un est une face sphérique et l'autre a un centre."""
    ok: bool
    kinds: tuple
    distance: float = math.nan
    pa: np.ndarray = field(default_factory=_nan3)
    pb: np.ndarray = field(default_factory=_nan3)
    dx: float = math.nan
    dy: float = math.nan
    dz: float = math.nan
    angle: float | None = None
    parallel: bool | None = None
    gap: float | None = None
    supports: tuple = ()
    centres: float | None = None
    true_surface: bool = False


def _true(a: Element, b: Element, d: float, pa, pb):
    """La distance d'une face cylindrique ou sphérique (à un point, à une autre face) prise sur les surfaces VRAIES
    (`core.shape3d.true_closest`) plutôt que sur leurs facettes, quand les deux points trouvés restent sur les faces
    (à la flèche du maillage près) et que les sommets de chaque face sont sur sa forme (à quelques fois son écart
    d'ajustement près) : (d, pa, pb, vrai) ; sinon la mesure des maillages, faux."""
    from . import shape3d
    sa = a.shape() if a.kind == FACE else None
    sb = b.shape() if b.kind == FACE else None
    if not (d > 0) or not any(s is not None and s.curved() for s in (sa, sb)):
        return d, pa, pb, False
    if any(s is not None and not (s.kind == shape3d.PLANE or s.curved()) for s in (sa, sb)):
        return d, pa, pb, False                           # un cône, un tore, une surface libre : rien de projeté
    for el, sh in ((a, sa), (b, sb)):
        if sh is not None and sh.kind != shape3d.FREE and not shape3d.mesh_gap(el.tris, sh, centres=False) <= \
                max(4.0 * sh.error, 64.0 * shape3d.noise(el.tris), 1e-9):
            return d, pa, pb, False                       # la forme ne porte pas tout le maillage : pas la sienne
    qa, qb = shape3d.true_closest(sa, sb, pa, pb)
    slack = 0.0
    for el, sh, q in ((a, sa, qa), (b, sb, qb)):
        if el.kind == FACE:
            g = shape3d.mesh_gap(el.tris, sh)
            slack += g
            if not dist_point_tris(q, el.tris)[0] <= 2.0 * g + 1e-9:
                return d, pa, pb, False                   # sorti de la face : la mesure des facettes
    dq = float(np.linalg.norm(qb - qa))
    if not dq <= d + 2.0 * slack + 1e-9:
        return d, pa, pb, False
    return dq, qa, qb, True


def _fold(u, v) -> float:
    """Angle (°) entre deux directions sans sens : 0 à 90."""
    return math.degrees(math.atan2(float(np.linalg.norm(np.cross(u, v))), abs(float(u @ v))))


def distance(a: Element, b: Element, parallel_deg: float = PARALLEL_DEG) -> Measure:
    """La mesure entre les éléments `a` et `b` (toutes les paires de natures) ; jamais d'exception : un élément vide
    ou qui porte un nan rend une mesure `ok` fausse."""
    kinds = (a.kind, b.kind)
    if a.is_empty() or b.is_empty():
        return Measure(False, kinds)
    if a.kind == FACE and b.kind == FACE:
        d, pa, pb = dist_tris_tris(a.tris, b.tris)
    elif a.kind == FACE or b.kind == FACE:
        f, o = (a, b) if a.kind == FACE else (b, a)
        if o.kind == POINT:
            d, pf = dist_point_tris(o.pts[0], f.tris)
            po = np.array(o.pts[0])
        else:
            d, po, pf = dist_segs_tris(o.segs(), f.tris)
        pa, pb = (pf, po) if a.kind == FACE else (po, pf)
    elif a.kind == POINT and b.kind == POINT:
        pa, pb = np.array(a.pts[0]), np.array(b.pts[0])
        d = float(np.linalg.norm(pb - pa))
    else:
        d, pa, pb = dist_segs_segs(a.segs(), b.segs())
    if not math.isfinite(d):
        return Measure(False, kinds)
    true = False
    if FACE in kinds and a.kind in (POINT, FACE) and b.kind in (POINT, FACE):
        d, pa, pb, true = _true(a, b, d, pa, pb)
    w = pb - pa
    m = Measure(True, kinds, float(d), pa, pb, float(w[0]), float(w[1]), float(w[2]), true_surface=true)
    sa, sb = a.support(), b.support()
    if sa is not None and sb is not None:
        m.supports = (sa[0], sb[0])
        between = sb[2] - sa[2]
        if (sa[0] == 'plan') == (sb[0] == 'plan'):        # deux lignes (ou axes), ou deux plans
            m.angle = _fold(sa[1], sb[1])
            m.parallel = m.angle <= parallel_deg
            if m.parallel and sa[0] != 'plan':
                m.gap = float(np.linalg.norm(between - float(between @ sa[1]) * sa[1]))
            elif m.parallel:
                m.gap = abs(float(between @ sa[1]))
        else:                                             # une ligne et un plan : l'angle de la ligne sur le plan
            nrm = sa[1] if sa[0] == 'plan' else sb[1]
            m.angle = 90.0 - _fold(sa[1], sb[1])
            m.parallel = m.angle <= parallel_deg
            if m.parallel:
                m.gap = abs(float(between @ nrm))
    ca, cb = a.centre(), b.centre()
    if ca is not None and cb is not None and FACE in kinds:   # une sphère et un point, ou deux sphères
        m.centres = float(np.linalg.norm(cb - ca))
    return m


# --- ce que la souris peut désigner ----------------------------------------------------------------------------------
@dataclass
class Hit:
    """Élément désigné : l'élément, le point visé dessus, sa distance le long du rayon, son écart à l'écran (px)."""
    element: Element
    point: np.ndarray
    t: float
    px: float


class Scene:
    """Les candidats d'un clic : des points, des lignes et des courbes, et un maillage dont chaque triangle porte le
    numéro de sa face (une face n'est faite `Element` que lorsqu'elle est désignée)."""

    def __init__(self):
        self.point_els: list = []
        self.curve_els: list = []
        self.tris = np.zeros((0, 3, 3))
        self.face_of = np.zeros(0, dtype=np.int64)
        self._faces: dict = {}
        self._cache = None
        self._spheres = None
        #: natures des faces dites par le fichier (STEP, `Model3D.face_kinds`, placées comme montrées), ou None
        self.kinds = None
        #: maillage sans natures (STL…) : une face désignée est le morceau d'une seule forme sous la souris
        self.split = False
        self._patches: dict = {}

    def add(self, el: Element) -> Element:
        """Un élément de plus (une face : ses triangles, sous un numéro de face neuf)."""
        self._cache = None
        if el.is_empty():                                 # vide ou nan : rien à viser
            return el
        if el.kind == POINT:
            self.point_els.append(el)
        elif el.kind in (LINE, CURVE):
            self.curve_els.append(el)
        elif el.kind == FACE and len(el.tris):
            f = int(self.face_of.max()) + 1 if len(self.face_of) else 0
            self.tris = np.ascontiguousarray(np.concatenate([self.tris, el.tris]))
            self.face_of = np.r_[self.face_of, np.full(len(el.tris), f, dtype=np.int64)]
            self._faces[f] = el
        return el

    def add_curve(self, pts, what: str = 'courbe', nodes: bool = True, ref=None):
        """Une courbe échantillonnée (ligne si elle est droite) et, avec `nodes`, ses nœuds en points."""
        p = _arr(pts, (3,))
        if len(p) < 2 or not np.isfinite(p).all():
            return None
        el = self.add(edge(p, what, ref))
        if nodes:
            closed = len(p) > 2 and bool((p[0] == p[-1]).all())
            for q in (p[:-1] if closed else p):
                self.add(point(q, 'noeud', ref))
        return el

    def set_mesh(self, tris, face_of) -> None:
        """Le maillage : triangles (m, 3, 3) et la face de chacun."""
        self._cache, self._spheres, self._patches = None, None, {}
        self.tris = _arr(tris, (3, 3))
        self.face_of = np.asarray(face_of, dtype=np.int64).reshape(-1)[:len(self.tris)]
        if len(self.face_of) < len(self.tris):
            self.tris = self.tris[:len(self.face_of)]
        self._faces = {}

    def face(self, f: int) -> Element:
        """La face numéro `f`, en élément (gardée)."""
        el = self._faces.get(int(f))
        if el is None:
            el = self._faces[int(f)] = face(self.tris[self.face_of == int(f)], 'face', ('face', int(f)))
        return el

    def face_at(self, i: int) -> Element:
        """La face du triangle numéro `i`, en élément, sa forme posée (`Element.shape`) : celle du fichier (STEP),
        sinon, sur un maillage (`split`), le morceau d'une seule forme qui le porte (`core.shape3d.patches` : le congé
        plutôt que tout le flanc qu'il prolonge sans pli) — la face entière si elle n'a qu'une forme."""
        from . import shape3d
        f = int(self.face_of[int(i)])
        if not self.split:
            el = self.face(f)
            if el._shape is False and self.kinds is not None:
                k = self.kinds[f] if f < len(self.kinds) else None
                el._shape = shape3d.from_kind(el.tris, k) if k and k.get('genre') else el.shape()
            return el
        got = self._patches.get(f)
        if got is None:
            idx = np.flatnonzero(self.face_of == f)
            label, shapes = shape3d.patches(self.tris[idx])
            els = []
            for k, sh in enumerate(shapes):
                el = self.face(f) if len(shapes) == 1 else face(self.tris[idx[label == k]], 'face', ('face', f))
                el._shape = sh
                els.append(el)
            got = self._patches[f] = (idx, label, els)
        idx, label, els = got
        return els[int(label[int(np.searchsorted(idx, int(i)))])]

    def is_empty(self) -> bool:
        """Rien à désigner."""
        return not (self.point_els or self.curve_els or len(self.tris))

    def spheres(self):
        """(centre (m, 3), rayon (m,)) de la sphère qui englobe chaque triangle — gardés."""
        if self._spheres is None or len(self._spheres[0]) != len(self.tris):
            with np.errstate(all='ignore'):
                c = self.tris.mean(axis=1)
                r = np.linalg.norm(self.tris - c[:, None, :], axis=2).max(axis=1)
            self._spheres = (c, np.where(np.isfinite(r), r, 0.0))
        return self._spheres

    def arrays(self):
        """(points (p, 3), segments (s, 2, 3), courbe de chaque segment, centre et étendue de tout, courbes qui sont
        des lignes, (points, courbes) posés sur la pièce — `ON_PART`) — gardés."""
        if self._cache is None:
            P = np.concatenate([e.pts[:1] for e in self.point_els]) if self.point_els else np.zeros((0, 3))
            segs = [e.segs() for e in self.curve_els]
            S = np.concatenate(segs) if segs else np.zeros((0, 2, 3))
            owner = np.concatenate([np.full(len(s), k, dtype=np.int64) for k, s in enumerate(segs)]) \
                if segs else np.zeros(0, dtype=np.int64)
            every = [x.reshape(-1, 3) for x in (P, S, self.tris) if len(x)]
            every = np.concatenate(every) if every else np.zeros((1, 3))
            every = every[np.isfinite(every).all(axis=1)]
            if len(every):
                lo, hi = every.min(axis=0), every.max(axis=0)
            else:
                lo, hi = np.zeros(3), np.zeros(3)
            straight = np.array([e.kind == LINE for e in self.curve_els], dtype=bool)
            loose = (np.array([e.what in ON_PART for e in self.point_els], dtype=bool),
                     np.array([e.what in ON_PART for e in self.curve_els], dtype=bool))
            self._cache = (P, S, owner, (lo + hi) * 0.5, float(np.linalg.norm(hi - lo)), straight, loose)
        return self._cache

    @classmethod
    def from_elements(cls, elements) -> 'Scene':
        sc = cls()
        for el in elements:
            sc.add(el)
        return sc

    @classmethod
    def from_model(cls, triangles, face_of, segments, sharp_deg: float = SHARP_DEG,
                   ratio: float | None = None, kinds=None) -> 'Scene':
        """Une pièce 3D (STEP, IGES, BREP, STL, volumes) : ses faces (triangles et face de chacun), ses arêtes
        réunies en chaînes (`chains` : lignes et courbes ; `ratio` : voir `chains`), et en points les sommets des
        arêtes, le milieu des arêtes droites, le centre des arêtes rondes (`fit_circle` ; sur un maillage, `ratio`
        donné, aussi le cercle des moindres carrés : ses sommets arrondis écartent un cercle par trois points).
        `kinds` : la nature de chaque face (STEP) ; sans elle, un maillage (`ratio`) est découpé en morceaux d'une
        seule forme à la demande (`face_at`)."""
        sc = cls()
        sc.set_mesh(triangles, face_of)
        sc.kinds = list(kinds) if kinds else None
        sc.split = sc.kinds is None and ratio is not None
        ch = chains(segments, sharp_deg, ratio=ratio)
        if not ch:
            return sc
        every = np.concatenate(ch)
        tol = max(float(np.ptp(every, axis=0).max()) * 1e-6, float(np.abs(every).max()) * 2e-6, 1e-9)
        found = {'sommet': [], 'milieu': [], 'centre': []}          # (point, arête), les sommets d'abord
        for k, p in enumerate(ch):
            straight = len(p) == 2 or is_straight(p)
            sc.curve_els.append(Element(LINE if straight else CURVE, np.stack([p[0], p[-1]]) if straight else p,
                                        what='arete', ref=('arete', k)))
            if not (len(p) > 2 and bool((p[0] == p[-1]).all())):     # une boucle n'a pas de bouts
                found['sommet'] += [(p[0], k), (p[-1], k)]
            if straight:
                found['milieu'].append(((p[0] + p[-1]) * 0.5, k))
            elif len(p) >= 5:
                c = fit_circle(p, tol)
                if c is None and ratio is not None:      # maillage : le cercle des moindres carrés, à son bruit près
                    from . import shape3d                # (arêtes vives d'un STL : sommets arrondis au µm)
                    c = shape3d.fit_circle_3d(p, max(tol, 64.0 * shape3d.noise(p), MESH_ROUND))
                if c is not None:
                    found['centre'].append((c[0], k))
        every = [(q, k, what) for what, items in found.items() for q, k in items]
        if every:
            Q = np.array([q for q, _k, _w in every])
            _u, first = np.unique(np.round(Q / tol).astype(np.int64), axis=0, return_index=True)
            for i in np.sort(first).tolist():                         # un seul point par endroit
                sc.point_els.append(Element(POINT, Q[i:i + 1], what=every[i][2], ref=('arete', every[i][1])))
        return sc


def pick(ray_o, ray_d, elements, tol_px: float = 10.0, scale=(0.0, 1e-3), kinds=KINDS, through: bool = False):
    """L'élément sous le rayon de la souris `ray_o` + t·`ray_d`, parmi `elements` (une liste d'`Element` ou une
    `Scene`) ; None : rien. Un pixel vaut `scale[0] + scale[1]·t` à la distance t le long du rayon (perspective :
    (0, taille angulaire d'un pixel), un cône ; orthogonale : (mm par pixel, 0)) ; un point à moins de `tol_px`
    pixels du rayon passe avant une ligne ou une courbe à moins de `tol_px`, qui passe avant la face touchée ; le
    plus proche à l'écran d'abord, puis le plus près de l'œil. `kinds` : les natures qui s'accrochent. Ce qui est
    derrière une face du maillage n'est pas visé, sauf `through` (affichage filaire)."""
    sc = elements if isinstance(elements, Scene) else Scene.from_elements(elements)
    o, d = _vec(ray_o), _vec(ray_d)
    if o is None or d is None or not float(d @ d) > 0:
        return None
    d = d / float(np.linalg.norm(d))
    kinds = set(kinds)
    P, S, owner, centre, span, straight, loose = sc.arrays()
    floor = max(span * 2e-6, 1e-9)                        # l'arrondi des coordonnées (modèles en simple précision)
    tris, near = sc.tris, None
    if len(tris) > 4096:                                  # grande pièce : seuls les triangles autour du rayon comptent
        C, rad = sc.spheres()                             # (les lignes de visée des candidats lui sont parallèles, à
        w = C - o                                         # `tol_px` pixels au plus)
        t = w @ d
        far = t[np.isfinite(t)]
        reach = 1.5 * tol_px * (scale[0] + scale[1] * max(float(far.max()) if len(far) else 0.0, 0.0))
        near = np.flatnonzero(np.linalg.norm(w - np.outer(t, d), axis=1) <= rad + reach)
        tris = np.ascontiguousarray(tris[near])
    hit_f = ray_tris(tris, o, d) if len(tris) else None
    if hit_f is not None and near is not None:
        hit_f = (hit_f[0], int(near[hit_f[1]]))

    def first_visible(order, q, t, on_part):
        """Le premier candidat visible de `order` (du plus proche à l'écran au plus loin), ou None : tous essayés,
        par lots qui grandissent. Visible : rien sur sa ligne de visée (parallèle au rayon) devant lui, à une marge
        près — `VIS_PX` pixel à cet endroit, plus la flèche `SAG` pour ce qui est posé sur la pièce."""
        if not len(order):
            return None
        if through or not len(tris):
            return int(order[0])
        s, size = 0, 8
        while s < len(order):
            part = order[s:s + size]
            tt = t[part]
            hit = _ray_hits(tris, q[part] - tt[:, None] * d, d)
            slack = np.maximum(floor, VIS_PX * (scale[0] + scale[1] * tt)) + np.where(on_part[part], SAG, 0.0)
            ok = np.flatnonzero(hit >= tt - slack)
            if len(ok):
                return int(part[ok[0]])
            s, size = s + size, min(size * 4, 2048)
        return None

    def nearest(px, t, ok):
        c = np.flatnonzero(ok)
        return c[np.lexsort((t[c], np.round(px[c] * 2.0)))]          # écart à l'écran (au demi-pixel), puis l'œil

    with np.errstate(all='ignore'):
        if POINT in kinds and len(P):
            w = P - o
            t = w @ d
            px = np.linalg.norm(w - np.outer(t, d), axis=1) / np.maximum(scale[0] + scale[1] * t, 1e-300)
            i = first_visible(nearest(px, t, (t > 0) & (px <= tol_px)), P, t, loose[0])
            if i is not None:
                return Hit(sc.point_els[i], np.array(P[i]), float(t[i]), float(px[i]))
        if kinds & {LINE, CURVE} and len(S):
            px, c2, t = _seg_screen(o, d, S[:, 0], S[:, 1], scale)   # l'écart À L'ÉCRAN, pas au point 3D le plus proche
            wanted = np.where(straight, LINE in kinds, CURVE in kinds)[owner]
            i = first_visible(nearest(px, t, (t > 0) & (px <= tol_px) & wanted), c2, t, loose[1][owner])
            if i is not None:
                return Hit(sc.curve_els[int(owner[i])], np.array(c2[i]), float(t[i]), float(px[i]))
    if FACE in kinds and hit_f is not None:
        return Hit(sc.face_at(int(hit_f[1])), o + hit_f[0] * d, float(hit_f[0]), 0.0)
    return None
