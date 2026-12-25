"""Faces d'un modèle 3D, pour les choisir à la souris dans la vue 3D et
les usiner : une face est un morceau de surface d'un seul tenant, bordé
d'arêtes vives.

- STEP : les faces du fichier (le lecteur donne la face de chaque
  triangle) ;
- STL, 3D XML, volumes du dessin (maillages sans topologie) : triangles
  voisins regroupés tant que le pli entre eux reste sous `SHARP` degrés —
  les faces sont alors celles que bordent les arêtes affichées.

Aussi : le triangle visé par un clic (rayon de la caméra), les contours
fermés qui bordent un ensemble de faces, et le résumé d'une sélection.
"""
from __future__ import annotations

import math

import numpy as np

from . import vol_native

#: pli (°) au-delà duquel deux triangles voisins sont sur deux faces (celui des arêtes vives affichées)
SHARP = 30.0
#: sommets confondus à ce pas près (mm) : les maillages STL répètent leurs sommets
MERGE = 1e-3


def unique_rows(key, first: bool = False) -> tuple:
    """`np.unique(key, axis=0, return_inverse=True)` — avec `first`, aussi `return_index` : (lignes, inverse,
    premières) — sur des lignes d'entiers (n, 3), même résultat (mêmes lignes dans le même ordre, mêmes indices) en
    5 à 10 fois moins de temps : chaque ligne devient un seul entier (x, puis y, puis z : l'ordre des lignes est gardé)
    trié d'un coup, au lieu du tri de lignes de numpy, qui garde aussi le GIL (15/12 : 0,7 à 0,9 s sur 300 000
    triangles, l'interface gelée même quand un fil de travail le fait). Étendue trop grande pour 62 bits (deux
    axes), autre forme : le calcul de numpy, tel quel."""
    key = np.asarray(key)
    if key.ndim == 2 and key.shape[1] == 3 and len(key) and np.issubdtype(key.dtype, np.integer):
        lo = key.min(axis=0)
        span = key.max(axis=0).astype(np.float64) - lo.astype(np.float64) + 1.0
        if max(float(span[0]) * float(span[1]), len(key) * float(span[2])) < 2.0 ** 62:
            k = key.astype(np.int64) - lo.astype(np.int64)
            flat = k[:, 0] * int(span[1]) + k[:, 1]
            if float(span[0]) * float(span[1]) * float(span[2]) >= 2.0 ** 62:  # le rang de (x, y) d'abord
                flat = (vol_native.unique(flat) or np.unique(flat, return_index=True, return_inverse=True)[1:])[1]
            flat = flat * int(span[2]) + k[:, 2]
            idx, inv = vol_native.unique(flat) or np.unique(flat, return_index=True, return_inverse=True)[1:]
            return (key[idx], inv.reshape(-1), idx) if first else (key[idx], inv.reshape(-1))
    if first:
        uniq, idx, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        return uniq, inv.reshape(-1), idx
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    return uniq, inv.reshape(-1)


def merged_vertices(tris: np.ndarray, step: float = MERGE) -> tuple[np.ndarray, np.ndarray]:
    """(sommets uniques (k, 3), indices (n, 3)) des triangles (n, 3, 3)."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    key = np.round(t.reshape(-1, 3) / step).astype(np.int64)
    uniq, inv = unique_rows(key)
    return uniq * step, inv.reshape(-1, 3)


def edge_order(idx: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Les 3n arêtes des triangles (indices de sommets (n, 3)) — les 0-1, puis les 1-2, puis les 2-0 — triées par
    leurs deux sommets (le plus petit d'abord ; à égalité, dans cet ordre) : (leurs rangs, début de chaque groupe
    d'arêtes identiques). L'arête de rang k est du triangle k % n."""
    got = vol_native.edges(idx)
    if got is not None:
        return got
    e = np.sort(np.concatenate([idx[:, [0, 1]], idx[:, [1, 2]], idx[:, [2, 0]]]), axis=1)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e = e[order]
    return order, np.flatnonzero(np.r_[True, np.any(e[1:] != e[:-1], axis=1)]) if len(e) else np.zeros(0, int)


def _edge_pairs(idx: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Arêtes des triangles (indices de sommets) : (clés triées (e, 2),
    triangle de chaque arête (e,), début de chaque groupe d'arêtes
    identiques) — l'ordre est celui des clés."""
    order, starts = edge_order(idx)
    side, tri_of = np.divmod(order, max(1, len(idx)))
    p, q = idx[tri_of, side], idx[tri_of, (side + 1) % 3]
    return np.stack([np.minimum(p, q), np.maximum(p, q)], axis=1), tri_of, starts


def normals(tris: np.ndarray) -> np.ndarray:
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(n, axis=1)
    return n / np.where(ln > 0, ln, 1.0)[:, None]


def _components(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Composantes connexes du graphe à n sommets et aux liens (a, b) :
    étiquette (la plus petite des sommets de la composante) de chaque
    sommet — union par accrochage des racines et compression des chemins,
    tout en numpy (des centaines de milliers de triangles)."""
    lab = np.arange(n)
    if not len(a):
        return lab
    got = vol_native.components(n, a, b)
    if got is not None:
        return got
    while True:
        la, lb = lab[a], lab[b]
        diff = la != lb
        if not diff.any():
            break
        lo, hi = np.minimum(la[diff], lb[diff]), np.maximum(la[diff], lb[diff])
        np.minimum.at(lab, hi, lo)
        while True:
            nxt = lab[lab]
            if np.array_equal(nxt, lab):
                break
            lab = nxt
    return lab


def _numbered(lab: np.ndarray) -> np.ndarray:
    """Étiquettes (le plus petit rang de chaque morceau) → 0, 1, 2… dans l'ordre des premiers."""
    return (np.cumsum(lab == np.arange(len(lab))) - 1)[lab]


def _slivers(t: np.ndarray, idx: np.ndarray, a: np.ndarray, b: np.ndarray, keep: np.ndarray):
    """Un triangle aplati (hauteur au niveau du bruit des coordonnées en simple précision : le pôle d'une sphère
    d'un STL, souvent sans côté partagé une fois ses sommets confondus) a une normale quelconque : son pli ne compte
    pas, il rejoint la face d'UN triangle qui partage un de ses sommets (franc et le plus grand d'abord) — jamais
    deux : ses propres liens sont retirés, il ne relie pas deux faces (le long d'une arête vive : le dessus et le
    flanc). Rend (a, b, keep) avec ces liens retirés et ajoutés."""
    e = [t[:, (i + 1) % 3] - t[:, i] for i in range(3)]
    area2 = np.linalg.norm(np.cross(e[0], -e[2]), axis=1)
    longest = np.sqrt(np.max([(x * x).sum(axis=1) for x in e], axis=0))
    floor = 64.0 * max(float(np.abs(t).max()) * 2.4e-7, 1e-9) if len(t) else 1e-9
    flat = area2 < floor * longest                         # hauteur = 2·aire / plus grand côté
    if not flat.any():
        return a, b, keep
    tri = np.repeat(np.arange(len(t)), 3)
    vert = idx.ravel()
    order = np.lexsort((-area2[tri], flat[tri], vert))     # à chaque sommet : un triangle franc, le plus grand
    vs, ts = vert[order], tri[order]
    head = np.r_[True, vs[1:] != vs[:-1]]
    best = np.full(int(vert.max()) + 1, -1, dtype=np.int64)
    best[vs[head]] = ts[head]
    f = np.flatnonzero(flat)
    cand = best[idx[f]]                                    # (k, 3) : le meilleur triangle de chacun des 3 sommets
    key = np.where(flat[cand], np.inf, -area2[cand])       # franc d'abord, puis le plus grand
    j = cand[np.arange(len(f)), np.argmin(key, axis=1)]
    ok = j != f
    keep = keep & ~flat[a] & ~flat[b]                      # un seul lien par triangle aplati : celui-ci
    return np.r_[a, f[ok]], np.r_[b, j[ok]], np.r_[keep, np.ones(int(ok.sum()), dtype=bool)]


def segment(tris: np.ndarray, angle_deg: float = SHARP, groups=None) -> np.ndarray:
    """Face de chaque triangle (0, 1, 2… dans l'ordre de leur premier
    triangle) : triangles voisins dont le pli reste sous `angle_deg` ;
    `groups` (corps de chaque triangle) : jamais deux corps dans une face."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    n = len(t)
    if not n:
        return np.zeros(0, dtype=np.int64)
    v, idx = merged_vertices(t)
    if groups is not None:                                 # sommets propres à chaque corps : un contact entre deux
        idx = idx + np.asarray(groups, dtype=np.int64)[:, None] * len(v)    # corps ne coupe pas leurs faces
    key, tri_of, starts = _edge_pairs(idx)
    sizes = np.diff(np.r_[starts, len(key)])
    pairs = starts[sizes == 2]                             # arêtes partagées par deux triangles exactement
    a, b = tri_of[pairs], tri_of[pairs + 1]
    nrm = normals(t)
    keep = np.einsum('ij,ij->i', nrm[a], nrm[b]) >= math.cos(math.radians(angle_deg))
    a, b, keep = _slivers(t, idx, a, b, keep)
    return _numbered(_components(n, a[keep], b[keep]))     # numérotées dans l'ordre des triangles


def bodies(tris: np.ndarray) -> np.ndarray:
    """Corps de chaque triangle d'un maillage sans topologie (STL) : les
    morceaux d'un seul tenant (sommets communs), numérotés dans l'ordre de
    leur premier triangle."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    n = len(t)
    if not n:
        return np.zeros(0, dtype=np.int64)
    v, idx = merged_vertices(t)
    # triangle ↔ sommet : chaque triangle est relié à celui que chacun de ses sommets a gardé — deux triangles qui
    # partagent un sommet sont du même corps
    tri = np.repeat(np.arange(n), 3)
    vert = idx.ravel()
    kept = np.empty(len(v), dtype=np.int64)
    kept[vert] = tri
    return _numbered(_components(n, tri, kept[vert]))


def segment_owner(tris: np.ndarray, owner: np.ndarray, segments: np.ndarray) -> np.ndarray:
    """Pour chaque arête (m, 2, 3), le numéro (`owner`, par triangle) du
    triangle qui a un sommet au même endroit que son premier point (au µm
    près) ; -1 sinon."""
    seg = np.asarray(segments, dtype=np.float64).reshape(-1, 2, 3)
    if not len(seg):
        return np.zeros(0, dtype=np.int64)
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    key = np.round(t.reshape(-1, 3) / MERGE).astype(np.int64)
    own = np.repeat(np.asarray(owner, dtype=np.int64), 3)
    uniq, _inv, first = unique_rows(key, first=True)
    q = np.round(seg[:, 0] / MERGE).astype(np.int64)
    # recherche par lignes : clés combinées en un seul entier (coordonnées bornées)
    lo = np.minimum(uniq.min(axis=0), q.min(axis=0))
    span = np.maximum(uniq.max(axis=0), q.max(axis=0)) - lo + 1
    def flat(a):
        a = a - lo
        return (a[:, 0] * span[1] + a[:, 1]) * span[2] + a[:, 2]
    fu, fq = flat(uniq), flat(q)
    pos = np.searchsorted(fu, fq)
    pos = np.minimum(pos, len(fu) - 1)
    ok = fu[pos] == fq
    out = np.full(len(seg), -1, dtype=np.int64)
    out[ok] = own[first[pos[ok]]]
    return out


def ray_hit(tris: np.ndarray, origin, direction) -> tuple[int, float]:
    """Le triangle que le rayon `origin` + t·`direction` (t > 0) touche
    en premier, et t ; (-1, inf) s'il n'en touche aucun (Möller-Trumbore,
    les deux côtés des triangles)."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    if not len(t):
        return -1, math.inf
    o = np.asarray(origin, dtype=np.float64)
    d = np.asarray(direction, dtype=np.float64)
    v0 = t[:, 0]
    e1, e2 = t[:, 1] - v0, t[:, 2] - v0
    p = np.cross(d, e2)
    det = np.einsum('ij,ij->i', e1, p)
    ok = np.abs(det) > 1e-14
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = o - v0
    u = np.einsum('ij,ij->i', s, p) * inv
    q = np.cross(s, e1)
    v = (q @ d) * inv
    dist = np.einsum('ij,ij->i', e2, q) * inv
    eps = 1e-9
    hit = ok & (u >= -eps) & (v >= -eps) & (u + v <= 1 + eps) & (dist > 1e-9)
    if not hit.any():
        return -1, math.inf
    dist = np.where(hit, dist, np.inf)
    i = int(np.argmin(dist))
    return i, float(dist[i])


def boundary_loops(tris: np.ndarray, which=None, exact: bool = False) -> list[np.ndarray]:
    """Contours fermés (polylignes (k, 3), premier point répété à la fin)
    qui bordent les triangles `which` (indices ; tous si None) : arêtes
    qu'un seul de ces triangles emploie, chaînées. Une arête en trop
    (maillage non manifold) interrompt la chaîne : seules les boucles
    fermées sont rendues. Deux contours qui se touchent par un sommet (trou
    au bord, trous voisins) font deux boucles, jamais une seule croisée : une
    boucle ne passe qu'une fois par un sommet. `exact` : les sommets tels que lus, pas ramenés
    au pas de `MERGE` (faces → calques 2D : rayons et centres justes)."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    if which is not None:
        t = t[np.asarray(which, dtype=np.int64)]
    if not len(t):
        return []
    verts, idx = merged_vertices(t)
    if exact:                                          # un des sommets confondus, tel que lu
        verts = np.empty_like(verts)
        verts[idx.ravel()] = t.reshape(-1, 3)
    e = np.concatenate([idx[:, [0, 1]], idx[:, [1, 2]], idx[:, [2, 0]]])
    key = np.sort(e, axis=1)
    _u, inv, counts = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    border = e[counts[inv.ravel()] == 1]
    nxt: dict[int, list[int]] = {}
    for a, b in border.tolist():
        nxt.setdefault(a, []).append(b)
        nxt.setdefault(b, []).append(a)
    loops = []
    used: set[tuple[int, int]] = set()
    for a0, b0 in border.tolist():
        if (min(a0, b0), max(a0, b0)) in used:
            continue
        chain = [a0, b0]
        used.add((min(a0, b0), max(a0, b0)))
        prev, cur = a0, b0
        while cur != a0:
            cand = [c for c in nxt.get(cur, ()) if c != prev and (min(cur, c), max(cur, c)) not in used]
            if not cand:
                break
            c = cand[0]
            used.add((min(cur, c), max(cur, c)))
            chain.append(c)
            prev, cur = cur, c
        if cur == a0 and len(chain) >= 4:
            loops += [verts[c] for c in ([chain] if len(set(chain)) == len(chain) - 1 else _simple(chain))]
    return loops


def _simple(chain: list) -> list:
    """Une chaîne fermée (premier sommet répété à la fin) coupée là où elle repasse par un même sommet."""
    out, path, at = [], [], {}
    for v in chain:
        if v in at:
            k = at[v]
            if len(path) - k >= 3:
                out.append(path[k:] + [v])
            for w in path[k + 1:]:
                del at[w]
            del path[k + 1:]
        else:
            at[v] = len(path)
            path.append(v)
    return out


def face_triangles(face_of: np.ndarray, faces) -> np.ndarray:
    """Indices des triangles des faces `faces`."""
    if face_of is None or not len(face_of):
        return np.zeros(0, dtype=np.int64)
    return np.flatnonzero(np.isin(face_of, np.asarray(list(faces), dtype=np.int64)))


def area(tris: np.ndarray) -> float:
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    if not len(t):
        return 0.0
    return float(0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum())


def describe(tris: np.ndarray) -> dict:
    """Ce qu'il faut savoir d'un morceau de surface pour l'usiner :
    {'aire' mm², 'z_min', 'z_max', 'plat' (horizontal), 'vertical',
    'pente_max' (° depuis l'horizontale)}."""
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    if not len(t):
        return {'aire': 0.0, 'z_min': 0.0, 'z_max': 0.0, 'plat': False, 'vertical': False, 'pente_max': 0.0}
    nrm = normals(t)
    a = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    slope = np.degrees(np.arccos(np.clip(np.abs(nrm[:, 2]), 0.0, 1.0)))
    big = a > a.max() * 1e-6
    return {'aire': float(a.sum()), 'z_min': float(t[:, :, 2].min()), 'z_max': float(t[:, :, 2].max()),
            'plat': bool((slope[big] < 0.5).all()),
            'vertical': bool((slope[big] > 89.5).all()),
            'pente_max': float(slope[big].max()) if big.any() else 0.0}
