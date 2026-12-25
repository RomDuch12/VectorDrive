"""La 3D et les images par le moteur natif (`vdpathops`, Rust, module `vol`) : sommets confondus, arêtes partagées et
morceaux d'un maillage, cartes de hauteurs, distance à une surface, lecture d'un STEP, vectorisation d'une image et
ajustement de courbes. Mêmes résultats au bit près : mêmes opérations dans le même ordre. Chaque fonction rend None
quand c'est au code Python de faire (valeur non finie ou démesurée, forme inhabituelle).

Repli : le code Python, tel quel, quand le moteur natif manque ou est d'une version sans ces fonctions (`VOL_API`),
quand ses fonctions de calcul ne donnent pas les mêmes bits que `math` et `numpy` (sonde à la première demande), ou si
la variable d'environnement VECTORDRIVE_VOL_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import math
import os
import random

import numpy as np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_VOL_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'VOL_API', 0) == API and not FORCE_PYTHON else None

_SAME_MATH = None


def _same_math() -> bool:
    """`hypot`, le cube et les sommes du moteur donnent-ils les bits de `math` et `numpy` ? (une fois, ≈ 5 ms)"""
    global _SAME_MATH
    if _SAME_MATH is None:
        r = random.Random(1465)
        P = np.array([(r.uniform(-1, 1) * 10.0 ** r.randint(-6, 4), r.uniform(-1, 1) * 10.0 ** r.randint(-6, 4))
                      for _ in range(1500)] + [(r.random(), r.random()) for _ in range(1500)]
                     + [(0.0, 0.0), (3.0, 4.0)])
        want = [(P[:, 0] ** 3).tolist(), np.hypot(P[:, 0], P[:, 1]).tolist(), [math.hypot(x, y) for x, y in P.tolist()]]
        same = [NATIVE.vol_math(x, y) for x, y in P.tolist()] == list(zip(*want))
        same = same and all(NATIVE.vol_sum(P[:k].ravel()) == float((P[:k] * np.ones((k, 1))).sum())
                            for k in (1, 2, 3, 5, 9, 60, 64, 65, 200, 1000, 3000))
        T = P[:1500].reshape(25, 40, 3)                  # trois termes : (a + b) + c
        a = T[..., 0] + T[..., 1] + T[..., 2]
        _SAME_MATH = bool(same and np.array_equal(T.sum(-1), a)
                          and np.array_equal(T.reshape(-1, 3).sum(axis=1), a.ravel())
                          and np.array_equal(T.transpose(1, 0, 2).sum(axis=2), a.T))
    return _SAME_MATH


def ready() -> bool:
    """Le moteur natif est-il employé, calculs compris ?"""
    return NATIVE is not None and _same_math()


def _f(a) -> np.ndarray:
    return np.ascontiguousarray(a, dtype=np.float64)


def _i(a) -> np.ndarray:
    return np.ascontiguousarray(a, dtype=np.int64)


def _ints(b) -> np.ndarray:
    return np.frombuffer(b, dtype=np.int64).copy()       # copie : un tableau qu'on peut modifier, comme numpy


def _reals(b) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float64).copy()


# --- maillages ---------------------------------------------------------------------------

def unique(codes):
    """(premiers rangs, inverse) de `np.unique` d'entiers ≥ 0."""
    got = NATIVE.vol_unique(_i(codes)) if NATIVE is not None else None
    return None if got is None else (_ints(got[0]), _ints(got[1]))


def edges(idx):
    """Arêtes des triangles idx (n, 3), les 01, puis les 12, puis les 20 : (leurs rangs triés, début des groupes)."""
    got = NATIVE.vol_edges(_i(idx)) if NATIVE is not None else None
    return None if got is None else (_ints(got[0]), _ints(got[1]))


def components(n: int, a, b):
    """`faces3d._components`."""
    got = NATIVE.vol_components(n, _i(a), _i(b)) if NATIVE is not None else None
    return None if got is None else _ints(got)


def heights(T, x0: float, y1: float, res: float, nx: int, ny: int):
    """La carte de `solids.heights` (−inf hors des triangles)."""
    if NATIVE is None or T.dtype != np.float64:
        return None
    got = NATIVE.vol_heights(_f(T), x0, y1, res, nx, ny)
    return None if got is None else _reals(got).reshape(ny, nx)


def heightmap(tris, x0: float, y0: float, nx: int, ny: int, res: float) -> np.ndarray:
    """`cam.advanced.heightmap_from_triangles`, même carte."""
    got = NATIVE.vol_heightmap(_f(tris), x0, y0, nx, ny, res) if NATIVE is not None else None
    if got is not None:
        return _reals(got).reshape(ny, nx)
    from ..cam.advanced import heightmap_from_triangles
    return heightmap_from_triangles(tris, x0, y0, nx, ny, res)


def surface(P, T, order, r0: float, chunk: int):
    """(distance, point atteint) de `solids.surface_distance`."""
    got = NATIVE.vol_surface(_f(P), _f(T), _i(order), r0, chunk) if ready() else None
    return None if got is None else (_reals(got[0]), _reals(got[1]).reshape(-1, 3))


# --- reliefs (25/12 ; un moteur d'avant ne les a pas : None, le code Python) --------------

def _carte(name: str, H, *args):
    """La fonction `name` du moteur sur la carte H (ny, nx) et ses masques ; une carte de même taille, ou None."""
    f = getattr(NATIVE, name, None)
    if f is None or H.ndim != 2 or H.dtype not in (np.float64, np.bool_):
        return None
    H, *args = [np.ascontiguousarray(a, dtype=np.uint8 if a.dtype == np.bool_ else np.float64)
                if isinstance(a, np.ndarray) else a for a in (H, *args)]
    got = f(H, *args, *H.shape)
    return None if got is None else _reals(got).reshape(H.shape)


def edt(inside):
    """`galbe._edt`."""
    return _carte('vol_edt', inside)


def border(H, known, todo):
    """`relief_ops.border` dans la continuité : les cases `todo` remplies de proche en proche depuis `known`."""
    return _carte('vol_border', H, known, todo)


def fill_holes(H):
    """`relief_ops.fill_holes`."""
    return _carte('vol_fill', H)


def mean(H, zone=None):
    """Une passe de `galbe.smooth`."""
    return _carte('vol_mean', H, zone)


def inside(region, x0: float, y1: float, nx: int, ny: int, res: float):
    """`galbe._inside` : la parité des bords traversés ; au ras d'un bord, la réponse de GEOS
    (pas toujours la parité quand la région se croise : tout lui est alors laissé)."""
    import shapely
    f = getattr(NATIVE, 'vol_inside', None)
    if f is None or region.geom_type not in ('Polygon', 'MultiPolygon') or not region.is_valid:
        return None
    xy, ring = shapely.get_coordinates(shapely.get_rings(shapely.get_parts(region)), return_index=True)
    ends = np.append(np.flatnonzero(np.diff(ring)) + 1, len(ring))
    got = f(_f(xy), _i(ends), float(x0), float(y1), float(res), nx, ny)
    if got is None:
        return None
    m = np.frombuffer(got, dtype=np.uint8).reshape(ny, nx)
    out = m == 1
    j, i = np.nonzero(m == 2)
    if len(j):
        shapely.prepare(region)
        out[j, i] = shapely.contains_xy(region, x0 + (i + 0.5) * res, y1 - (j + 0.5) * res)
    return out


def rays(H, x0: float, y1: float, res: float, xs, ys, ax: float, ay: float, steps: int):
    """La longueur du chemin mesuré sur la carte H, de (ax, ay) à chaque point de la grille xs × ys."""
    from . import progress
    f = getattr(NATIVE, 'vol_rays', None)
    if f is None or not ready() or H.dtype != np.float64:
        return None
    H, out, band = _f(H), np.empty((len(ys), len(xs))), max(1, 100_000 // max(1, len(xs)))
    for j in range(0, len(ys), band):
        progress.step(j, len(ys))
        part = ys[j:j + band]
        got = f(H, *H.shape, (float(x0), float(y1), float(res)), _f(xs), _f(part), (float(ax), float(ay)), steps)
        if got is None:
            return None
        out[j:j + band] = _reals(got).reshape(len(part), len(xs))
    return out


def raised(P, k: int, offs: list):
    """Le plus haut de P[k + dy, k + dx] − profil sous chaque case, `offs` : (dy, dx, profil) ; P bordée de k cases."""
    from . import progress
    from ..cam import usin_native as U
    if not U.ready() or np.isnan(P).any():
        return None
    P, offs = _f(P), [(k + dy, k + dx, float(v)) for dy, dx, v in offs]
    ny, nx = P.shape[0] - 2 * k, P.shape[1] - 2 * k
    out, band = np.empty((ny, nx)), max(1, U.BAND // max(1, nx * len(offs)))
    for j in range(0, ny, band):
        progress.step(j, ny)
        end = min(ny, j + band)
        out[j:end] = np.frombuffer(U.NATIVE.usin_compensate(P, k, offs, j, end)).reshape(end - j, nx)
    return out


# --- STEP --------------------------------------------------------------------------------

def step_entities(text: str, ref, enum, tick=None):
    """Les entités de la section DATA (`stepread.lire_entites`)."""
    try:
        return NATIVE.vol_step(text, ref, enum, tick) if NATIVE is not None else None
    except UnicodeEncodeError:                           # caractère isolé, sans forme UTF-8
        return None


def bspline(pu: int, pv: int, P, W, U, V, UV):
    """Points (n, 3) d'une surface B-spline."""
    got = NATIVE.vol_bspline(pu, pv, _f(P), _f(W), _f(U), _f(V), _f(UV)) if NATIVE is not None else None
    return None if got is None else _reals(got).reshape(-1, 3)


def nearest(G, P):
    """Pour chaque point P (n, 3), le rang du plus proche des points G."""
    got = NATIVE.vol_nearest(_f(G), _f(P)) if ready() else None
    return None if got is None else _ints(got)


def seam(UV, edge, period_u: float, period_v: float):
    """Pour chaque sommet UV, le rang du point de bord `edge` au même endroit, −1 sinon."""
    if NATIVE is None:
        return None
    got = NATIVE.vol_seam(_f(UV), _f(edge), float(period_u or 0.0), float(period_v or 0.0))
    return None if got is None else _ints(got)


# --- images ------------------------------------------------------------------------------

def _split(got) -> list:
    """(points, fins) → une liste de polylignes (k, 2)."""
    p = _reals(got[0]).reshape(-1, 2)
    ends = np.frombuffer(got[1], dtype=np.int64).tolist()
    return [p[a:b] for a, b in zip([0] + ends, ends)]


def outline(ink, most: int, speckle: float, tol: float):
    """[(boucle, boucle simplifiée)] des taches d'encre d'au moins `speckle` pixels."""
    if not ready():
        return None
    h, w = ink.shape
    got = NATIVE.vol_outline(np.ascontiguousarray(ink, dtype=np.uint8), h, w, most, speckle, tol)
    return None if got is None else list(zip(_split(got[0]), _split(got[1])))


def rdp(p, tol: float):
    """Les rangs gardés par `trace._rdp`."""
    return NATIVE.vol_rdp(_f(p), tol) if ready() and p.dtype == np.float64 else None


def thin(ink):
    """Le squelette de `trace.thin`."""
    h, w = ink.shape
    got = NATIVE.vol_thin(np.ascontiguousarray(ink, dtype=np.uint8), h, w) if NATIVE is not None else None
    return None if got is None else np.frombuffer(got, dtype=np.uint8).reshape(h, w).astype(bool)


def skeleton(sk, least: float):
    """[(points, fermée)] de `trace.skeleton_paths`."""
    if NATIVE is None:
        return None
    h, w = sk.shape
    got = NATIVE.vol_skeleton(np.ascontiguousarray(sk, dtype=np.uint8), h, w, least)
    return None if got is None else list(zip(_split(got[0]), got[1]))


def fit(P, t0, t1, tol: float):
    """Les points de contrôle de `fitcurve.fit_points`, une Bézier (4, 2) par élément."""
    if not ready() or getattr(P, 'dtype', None) != np.float64 or P.ndim != 2 or P.shape[1] != 2:
        return None
    got = NATIVE.vol_fit(_f(P), (float(t0[0]), float(t0[1])), (float(t1[0]), float(t1[1])), tol)
    return None if got is None else list(_reals(got).reshape(-1, 4, 2))
