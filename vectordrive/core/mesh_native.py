"""Maillages 3D pour la mesure de distances : lancer de rayon sur des triangles et distances minimales entre un
point, des segments et des triangles. Chaque fonction passe par le moteur natif (`vdpathops`, Rust, module
`mesh3d` : arbre de boîtes, plusieurs cœurs) s'il est là et l'offre ; sinon par le même calcul écrit ici en numpy
(repli, et référence des essais).

Les algorithmes viennent de SolidCraft (tangency-labs/solidcraft, © 2026 SolidCraft contributors, MIT OR
Apache-2.0, utilisé sous MIT : `licences/solidcraft-LICENSE-MIT.txt`), crate `solidcraft-geom` :
`crates/geom/src/mesh.rs` (`RayFrame` : essai rayon-triangle étanche), `crates/geom/src/mesh_distance.rs`
(`closest_on_segments`, `segment_through`, `triangle_distance`, `box_gap`). Ici réécrits en numpy, par paquets de
paires ; l'arbre de boîtes de `crates/geom/src/bvh.rs` n'est repris que dans le moteur natif (le repli trie les
paires par l'écart de leurs boîtes). Le plus proche point d'un triangle n'est pas celui de SolidCraft
(`closest_on_triangle`, qui perd sa précision sur les triangles effilés) : pied de la perpendiculaire, sinon les
trois côtés.

Entrées, pour les cinq fonctions (moteur natif ou repli, mêmes règles) :
- triangles (m, 3, 3), segments (n, 2, 3), points (3,) : tout ce que numpy sait lire en flottants ; autre forme,
  point ou rayon non fini, direction nulle : ValueError ;
- élément (triangle, segment) dont une coordonnée n'est pas finie ou dépasse 1e60 en valeur absolue : ignoré ;
- ensemble vide ou dont tout est ignoré : None pour le rayon, ValueError pour les distances ;
- triangle aplati (sommets alignés ou confondus : hauteur sous 1e-8 fois le plus long côté) : jamais touché par
  un rayon ; pour les distances, c'est son plus long côté (un segment, ou un point).
Précision : celle des flottants (de l'ordre de 1e-15 fois la taille) sur des triangles ordinaires ; elle se perd
comme l'inverse du rapport hauteur / longueur d'un triangle effilé (2e-11 fois sa longueur pour un rapport de
1e-6), jusqu'à 1e-8 au seuil où il est tenu pour aplati.
Entre deux éléments à la même distance, le résultat est celui des plus petits indices ; pour une distance nulle
(éléments qui se coupent), le point commun rendu est l'un de ceux où ils se coupent.

VECTORDRIVE_MESH_PYTHON=1 impose le calcul numpy (comparaison, diagnostic)."""
from __future__ import annotations

import math
import os

import numpy as np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions attendue du moteur natif
API = 1
#: forcer le calcul numpy
FORCE_PYTHON = os.environ.get('VECTORDRIVE_MESH_PYTHON', '').strip() not in ('', '0')
NAMES = ('ray_tris', 'dist_point_tris', 'dist_segs_segs', 'dist_segs_tris', 'dist_tris_tris')

#: au-delà, une coordonnée est tenue pour non finie (les produits de quatre longueurs ne débordent jamais)
LIMIT = 1e60
#: triangle aplati : carré de l'aire double ≤ DEG × (carré du plus long côté)², soit une hauteur sous 1e-8 fois
#: le plus long côté (en deçà, la normale calculée n'a plus de sens)
DEG = 1e-16
#: longueur au carré tenue pour nulle
TINY = 1e-300
#: marge du tri des paires par l'écart de leurs boîtes : la même que le moteur natif (`SLACK` de mesh3d.rs)
SLACK = 1.0 + 1e-12
#: cases d'une table d'écarts de boîtes, paires calculées d'un coup
CHUNK, PAIRS = 1 << 21, 1 << 17


def _load(mod) -> dict:
    """Les fonctions qu'offre le moteur natif `mod` (aucune s'il manque, est d'avant, ou si numpy est imposé)."""
    if mod is None or FORCE_PYTHON or getattr(mod, 'MESH3D_API', 0) < API:
        return {}
    return {n: getattr(mod, n) for n in NAMES if callable(getattr(mod, n, None))}


#: les fonctions du moteur natif, par nom (les essais vident ce dictionnaire pour comparer avec le repli)
NATIVE = _load(_mod)


def available(name: str | None = None) -> bool:
    """Le moteur natif fait-il le calcul ? Sans nom : les cinq fonctions ; avec : celle-là."""
    if name is None:
        return all(n in NATIVE for n in NAMES)
    return name in NATIVE


# --- entrées ----------------------------------------------------------------------------------------------------

def _rows(x, name: str, tail: tuple):
    """Le tableau (n, …tail) en float64 contigu."""
    try:
        a = np.ascontiguousarray(x, dtype=np.float64)
    except (TypeError, ValueError) as e:
        raise ValueError(f'{name} : tableau de nombres attendu') from e
    if a.ndim != len(tail) + 1 or a.shape[1:] != tail:
        raise ValueError(f'{name} : tableau de forme (n, {", ".join(map(str, tail))}) attendu')
    return a


def _point(x, name: str):
    try:
        a = np.ascontiguousarray(x, dtype=np.float64)
    except (TypeError, ValueError) as e:
        raise ValueError(f'{name} : trois coordonnées finies attendues') from e
    if a.shape != (3,) or not bool((np.abs(a) <= LIMIT).all()):
        raise ValueError(f'{name} : trois coordonnées finies attendues')
    return a


def _out(r):
    d, pa, pb = r
    return float(d), np.array(pa, dtype=float), np.array(pb, dtype=float)


# --- les cinq fonctions -----------------------------------------------------------------------------------------

def ray_tris(tris, o, d):
    """Premier triangle de `tris` (m, 3, 3) touché par la demi-droite o + t·d (t ≥ 0 ; d n'a pas à être normé, t se
    compte en longueurs de d) : (t, i), i indice du triangle dans `tris` ; None si rien n'est touché. À t égal, le
    plus petit indice. Les deux faces d'un triangle arrêtent le rayon. Un rayon qui passe par une arête ou un
    sommet communs à des triangles voisins en touche toujours un (pas de fuite entre deux triangles) ; sur le bord
    libre d'un triangle, l'arrondi décide. Un triangle aplati, ou qui contient le rayon dans son plan, n'est pas
    touché ; un triangle à coordonnée non finie est ignoré. ValueError : formes, o ou d non finis, d nul."""
    T, O, D = _rows(tris, 'tris', (3, 3)), _point(o, 'o'), _point(d, 'd')
    if not D.any():
        raise ValueError('d : direction nulle')
    f = NATIVE.get('ray_tris')
    r = f(T, O, D) if f is not None else _ray_tris(T, O, D)
    return None if r is None else (float(r[0]), int(r[1]))


def dist_point_tris(p, tris):
    """Distance du point p (3,) aux triangles `tris` (m, 3, 3) : (d, q), q (3,) le point le plus proche, sur un
    triangle. Triangle aplati : son plus long côté ; triangle à coordonnée non finie : ignoré. ValueError : formes,
    p non fini, aucun triangle valide."""
    P, T = _point(p, 'p'), _rows(tris, 'tris', (3, 3))
    f = NATIVE.get('dist_point_tris')
    d, q = f(P, T) if f is not None else _dist_point_tris(P, T)
    return float(d), np.array(q, dtype=float)


def dist_segs_segs(a, b):
    """Distance minimale entre les segments `a` (n, 2, 3) et `b` (k, 2, 3) : (d, pa, pb), pa (3,) sur `a` et pb
    (3,) sur `b` ; 0 s'ils se coupent. Segment de longueur nulle : un point ; segment à coordonnée non finie :
    ignoré. ValueError : formes, un ensemble sans segment valide."""
    A, B = _rows(a, 'a', (2, 3)), _rows(b, 'b', (2, 3))
    f = NATIVE.get('dist_segs_segs')
    return _out(f(A, B) if f is not None else _dist_segs_segs(A, B))


def dist_segs_tris(segs, tris):
    """Distance minimale entre les segments `segs` (n, 2, 3) et les triangles `tris` (m, 3, 3) : (d, pa, pb), pa
    sur un segment et pb sur un triangle ; 0 si un segment traverse ou touche un triangle. Triangle aplati : son
    plus long côté ; élément à coordonnée non finie : ignoré. ValueError : formes, un ensemble sans élément
    valide."""
    S, T = _rows(segs, 'segs', (2, 3)), _rows(tris, 'tris', (3, 3))
    f = NATIVE.get('dist_segs_tris')
    return _out(f(S, T) if f is not None else _dist_segs_tris(S, T))


def dist_tris_tris(a, b):
    """Distance minimale entre les triangles `a` (m, 3, 3) et `b` (k, 3, 3) : (d, pa, pb), pa sur `a` et pb sur
    `b` ; 0 s'ils se coupent ou se touchent (pa = pb, un point commun). Triangle aplati : son plus long côté ;
    triangle à coordonnée non finie : ignoré. ValueError : formes, un ensemble sans triangle valide."""
    A, B = _rows(a, 'a', (3, 3)), _rows(b, 'b', (3, 3))
    f = NATIVE.get('dist_tris_tris')
    return _out(f(A, B) if f is not None else _dist_tris_tris(A, B))


# --- repli numpy : mêmes opérations que le moteur natif, par paquets ----------------------------------------------

def _dot(a, b):
    return a[..., 0] * b[..., 0] + a[..., 1] * b[..., 1] + a[..., 2] * b[..., 2]


def _cross(a, b):
    return np.stack([a[..., 1] * b[..., 2] - a[..., 2] * b[..., 1],
                     a[..., 2] * b[..., 0] - a[..., 0] * b[..., 2],
                     a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]], axis=-1)


def _len2(a):
    return _dot(a, a)


def _usable(a):
    """Les éléments dont toutes les coordonnées sont finies et dans la limite."""
    return (np.abs(a) <= LIMIT).all(axis=tuple(range(1, a.ndim)))


def _tris(T):
    """Les triangles valides : (A, B, C, aplati, S0, S1, N, NN) — un triangle aplati vaut son plus long côté
    S0–S1 ; N = AB × AC, la normale, et NN son carré."""
    T = T[_usable(T)]
    A, B, C = T[:, 0], T[:, 1], T[:, 2]
    lab, lbc, lca = _len2(B - A), _len2(C - B), _len2(A - C)
    first = (lab >= lbc) & (lab >= lca)
    second = ~first & (lbc >= lca)
    S0 = np.where(first[:, None], A, np.where(second[:, None], B, C))
    S1 = np.where(first[:, None], B, np.where(second[:, None], C, A))
    L = np.where(first, lab, np.where(second, lbc, lca))
    N = _cross(B - A, C - A)
    NN = _len2(N)
    return A, B, C, NN <= DEG * L * L, S0, S1, N, NN


def _segs(S):
    S = S[_usable(S)]
    return S[:, 0], S[:, 1]


def _take(pack, I):
    return tuple(x[I] for x in pack)


def _on_segment(P, A, B):
    """Le point du segment A–B le plus proche de P."""
    ab = B - A
    l2 = _len2(ab)
    with np.errstate(divide='ignore', invalid='ignore'):
        t = np.where(l2 > TINY, np.clip(_dot(P - A, ab) / l2, 0.0, 1.0), 0.0)
    return A + ab * t[:, None]


def _on_triangle(P, tp):
    """Le point du triangle le plus proche de P : le pied de la perpendiculaire s'il tombe dans le triangle,
    sinon le plus proche des trois côtés ; triangle aplati : de son plus long côté. (Les coordonnées
    barycentriques de SolidCraft `closest_on_triangle` se dégradent vite sur un triangle effilé : distance fausse
    de 2e-6 fois la longueur pour une hauteur de 1e-6 fois la longueur ; ici 2e-11.)"""
    A, B, C, deg, S0, S1, N, NN = tp
    with np.errstate(divide='ignore', invalid='ignore'):
        R = P - N * (_dot(N, P - A) / NN)[:, None]
        out = ~_inside(R, tp)
    if out.any():
        Po = P[out]
        Q = _on_segment(Po, A[out], B[out])
        d = _len2(Po - Q)
        for U, V in ((B, C), (C, A)):
            Q2 = _on_segment(Po, U[out], V[out])
            d2 = _len2(Po - Q2)
            m = d2 < d
            Q[m], d[m] = Q2[m], d2[m]
        R[out] = Q
    if deg.any():
        R[deg] = _on_segment(P[deg], S0[deg], S1[deg])
    return R


def _inside(X, tp):
    """Le point X du plan du triangle est-il dans le triangle (bords compris) ?"""
    A, B, C, N = tp[0], tp[1], tp[2], tp[6]
    return ((_dot(_cross(B - A, X - A), N) >= 0.0) & (_dot(_cross(C - B, X - B), N) >= 0.0)
            & (_dot(_cross(A - C, X - C), N) >= 0.0))


def _on_segments(P0, P1, Q0, Q1):
    """Les points les plus proches des segments P0–P1 et Q0–Q1 (SolidCraft `closest_on_segments`)."""
    d1, d2, r = P1 - P0, Q1 - Q0, P0 - Q0
    a, e, f = _len2(d1), _len2(d2), _dot(d2, r)
    c, b = _dot(d1, r), _dot(d1, d2)
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        den = a * e - b * b
        s = np.where(den > TINY * np.maximum(a * e, 1.0), np.clip((b * f - c * e) / den, 0.0, 1.0), 0.0)
        t = (b * s + f) / e
        lo, hi = t < 0.0, t > 1.0
        s = np.where(lo, np.clip(-c / a, 0.0, 1.0), np.where(hi, np.clip((b - c) / a, 0.0, 1.0), s))
        t = np.where(lo, 0.0, np.where(hi, 1.0, t))
        pa, pe = a <= TINY, e <= TINY                # segment réduit à un point
        s = np.where(pa, 0.0, np.where(pe, np.clip(-c / a, 0.0, 1.0), s))
        t = np.where(pe, 0.0, np.where(pa, np.clip(f / e, 0.0, 1.0), t))
    return P0 + d1 * s[:, None], Q0 + d2 * t[:, None]


def _through(P, Q, tp):
    """Où le segment P–Q traverse le triangle (pas s'il est dans son plan) : (touché, point)."""
    A, deg, N = tp[0], tp[3], tp[6]
    dp, dq = _dot(N, P - A), _dot(N, Q - A)
    miss = ((dp > 0.0) & (dq > 0.0)) | ((dp < 0.0) & (dq < 0.0)) | (dp == dq) | deg
    with np.errstate(divide='ignore', invalid='ignore'):
        X = P + (Q - P) * (dp / (dp - dq))[:, None]
        hit = ~miss & _inside(X, tp)
    return hit, X


class _Keep:
    """La paire de points la plus proche vue jusqu'ici, pour chaque paire d'éléments (carré de la distance)."""

    def __init__(self, n: int):
        self.d2 = np.full(n, np.inf)
        self.a = np.zeros((n, 3))
        self.b = np.zeros((n, 3))

    def take(self, a, b):
        d2 = _len2(a - b)
        m = d2 < self.d2
        self.d2[m], self.a[m], self.b[m] = d2[m], a[m], b[m]

    def cross(self, hits):
        """Les traversées (la première de la liste l'emporte) : distance nulle au point commun."""
        for hit, X in reversed(hits):
            self.d2[hit], self.a[hit], self.b[hit] = 0.0, X[hit], X[hit]
        return self.d2, self.a, self.b


def _seg_seg(sa, sb):
    a, b = _on_segments(sa[0], sa[1], sb[0], sb[1])
    return _len2(a - b), a, b


def _seg_tri(sg, tp):
    """Segment contre triangle : 0 où il le traverse ; sinon ses bouts contre le triangle, puis lui-même contre
    les trois côtés."""
    P, Q = sg
    A, B, C = tp[:3]
    k = _Keep(len(P))
    k.take(P, _on_triangle(P, tp))
    k.take(Q, _on_triangle(Q, tp))
    for U, V in ((A, B), (B, C), (C, A)):
        k.take(*_on_segments(P, Q, U, V))
    return k.cross([_through(P, Q, tp)])


def _tri_tri(sp, tp):
    """Triangle contre triangle (SolidCraft `triangle_distance`) : 0 où un côté de l'un traverse l'autre ; sinon
    les sommets de chacun contre l'autre, puis les neuf paires de côtés."""
    es = ((sp[0], sp[1]), (sp[1], sp[2]), (sp[2], sp[0]))
    et = ((tp[0], tp[1]), (tp[1], tp[2]), (tp[2], tp[0]))
    k = _Keep(len(sp[0]))
    for P in sp[:3]:
        k.take(P, _on_triangle(P, tp))
    for Q in tp[:3]:
        k.take(_on_triangle(Q, sp), Q)
    for P0, P1 in es:
        for Q0, Q1 in et:
            k.take(*_on_segments(P0, P1, Q0, Q1))
    return k.cross([_through(P, Q, tp) for P, Q in es] + [_through(P, Q, sp) for P, Q in et])


def _gap2(la, ha, lb, hb):
    """Carrés des écarts entre les boîtes (la, ha) et (lb, hb) : table (n, k) ; 0 si elles se touchent."""
    g = np.zeros((len(la), len(lb)))
    for k in range(3):
        d = np.maximum(lb[None, :, k] - ha[:, None, k], la[:, None, k] - hb[None, :, k])
        np.maximum(d, 0.0, out=d)
        d *= d
        g += d
    return g


def _closest(box_a, box_b, exact):
    """La paire la plus proche de deux ensembles : `exact(I, J)` rend, pour les paires d'indices (I, J), le carré
    de la distance et les deux points. Un premier résultat (quelques éléments du premier, chacun contre l'élément
    du second à la boîte la plus proche), puis seules les paires dont les boîtes sont à moins que la meilleure
    distance connue sont calculées ; les deux ensembles sont rangés le long de l'axe le plus étendu, pour ne
    regarder du second que la tranche à portée de chaque paquet du premier. Entre paires à la même distance : les
    plus petits indices."""
    (la, ha), (lb, hb) = box_a, box_b
    ax = int(np.argmax(np.maximum(ha.max(axis=0), hb.max(axis=0)) - np.minimum(la.min(axis=0), lb.min(axis=0))))
    oa, ob = np.argsort(la[:, ax], kind='stable'), np.argsort(lb[:, ax], kind='stable')
    la, ha, lb, hb = la[oa], ha[oa], lb[ob], hb[ob]
    top = np.maximum.accumulate(hb[:, ax])           # le plus haut bout des boîtes du second, jusqu'à chacune
    n, k = len(la), len(lb)
    rows = max(1, CHUNK // k)
    best = None                                      # ((d², i, j), pa, pb)

    def keep(ic, jc):
        """Le meilleur de `best` et des paires (ic, jc)."""
        d2, pa, pb = exact(ic, jc)
        m = np.nonzero(d2 == d2.min())[0]
        m = int(m[np.lexsort((jc[m], ic[m]))[0]])
        key = (float(d2[m]), int(ic[m]), int(jc[m]))
        return (key, pa[m].copy(), pb[m].copy()) if best is None or key < best[0] else best

    # la borne de départ est GARDÉE comme résultat : une distance calculée peut passer, par l'arrondi d'un point,
    # sous l'écart des boîtes de sa propre paire (éléments presque en contact loin de l'origine), que le tri
    # d'après écarterait alors
    seed = np.arange(0, n, max(1, n // 64))
    for s in range(0, len(seed), rows):
        I = seed[s:s + rows]
        best = keep(oa[I], ob[_gap2(la[I], ha[I], lb, hb).argmin(axis=1)])
    bound = best[0][0]
    for s in range(0, n, rows):
        e = min(n, s + rows)
        r = math.sqrt(bound * SLACK)
        j0 = int(np.searchsorted(top, la[s, ax] - r, side='left'))
        j1 = int(np.searchsorted(lb[:, ax], ha[s:e, ax].max() + r, side='right'))
        if j0 >= j1:
            continue
        I, J = np.nonzero(_gap2(la[s:e], ha[s:e], lb[j0:j1], hb[j0:j1]) <= bound * SLACK)
        io, jo = oa[I + s], ob[J + j0]
        for c in range(0, len(io), PAIRS):
            best = keep(io[c:c + PAIRS], jo[c:c + PAIRS])
            bound = best[0][0]
        if bound == 0.0:
            break
    return math.sqrt(best[0][0]), best[1], best[2]


def _tri_boxes(tp):
    A, B, C = tp[:3]
    return np.minimum(np.minimum(A, B), C), np.maximum(np.maximum(A, B), C)


def _seg_boxes(sg):
    return np.minimum(sg[0], sg[1]), np.maximum(sg[0], sg[1])


def _ray_tris(T, o, d):
    """SolidCraft `RayFrame` : le rayon ramené sur son axe dominant (z), essai étanche sur les signes des trois
    aires vues le long du rayon."""
    kz = int(np.argmax(np.abs(d)))
    dz = float(d[kz])
    kx, ky = (kz + 1) % 3, (kz + 2) % 3
    if dz < 0.0:
        kx, ky = ky, kx
    sx, sy, sz = float(d[kx]) / dz, float(d[ky]) / dz, 1.0 / dz
    good = _usable(T)
    with np.errstate(invalid='ignore', over='ignore', divide='ignore'):
        Q = T - o
        Z = Q[..., kz]
        X, Y, Z = Q[..., kx] - sx * Z, Q[..., ky] - sy * Z, sz * Z
        (ax, bx, cx), (ay, by, cy), (az, bz, cz) = X.T, Y.T, Z.T
        u = cx * by - cy * bx
        v = ax * cy - ay * cx
        w = bx * ay - by * ax
        miss = ((u < 0.0) | (v < 0.0) | (w < 0.0)) & ((u > 0.0) | (v > 0.0) | (w > 0.0))
        det = u + v + w
        t = (u * az + v * bz + w * cz) / det
        hit = good & ~miss & (det != 0.0) & np.isfinite(t) & (t >= 0.0)
    k = np.nonzero(hit)[0]
    hit[k[_tris(T[k])[3]]] = False                   # un triangle aplati n'est jamais touché
    if not hit.any():
        return None
    t = np.where(hit, t, np.inf)
    i = int(t.argmin())
    return float(t[i]), i


def _dist_point_tris(p, T):
    tp = _tris(T)
    if not len(tp[0]):
        raise ValueError('tris : aucun élément valide')
    Q = _on_triangle(np.broadcast_to(p, tp[0].shape), tp)
    d2 = _len2(p - Q)
    i = int(d2.argmin())
    return math.sqrt(d2[i]), Q[i]


def _dist_segs_segs(A, B):
    sa, sb = _segs(A), _segs(B)
    if not len(sa[0]) or not len(sb[0]):
        raise ValueError('a, b : aucun élément valide')
    return _closest(_seg_boxes(sa), _seg_boxes(sb), lambda I, J: _seg_seg(_take(sa, I), _take(sb, J)))


def _dist_segs_tris(S, T):
    sg, tp = _segs(S), _tris(T)
    if not len(sg[0]) or not len(tp[0]):
        raise ValueError('segs, tris : aucun élément valide')
    return _closest(_seg_boxes(sg), _tri_boxes(tp), lambda I, J: _seg_tri(_take(sg, I), _take(tp, J)))


def _dist_tris_tris(A, B):
    sp, tp = _tris(A), _tris(B)
    if not len(sp[0]) or not len(tp[0]):
        raise ValueError('a, b : aucun élément valide')
    return _closest(_tri_boxes(sp), _tri_boxes(tp), lambda I, J: _tri_tri(_take(sp, I), _take(tp, J)))
