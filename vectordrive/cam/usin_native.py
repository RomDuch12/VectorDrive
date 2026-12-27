"""Calcul des parcours hors trochoïdal par le moteur natif (`vdpathops`, Rust, module `usin`) : distance de beaucoup de
points aux parois d'une région (`advanced._vcarve_axis`, `engraving_surface`), points d'une grille dans une région
(`engraving_surface`), compensation d'un outil sur une carte de hauteurs (`advanced.compensate`). Mêmes valeurs que
shapely et numpy au bit près ; chaque fonction rend None quand c'est au code Python de faire.

Repli : le code Python, tel quel, quand le moteur natif manque ou est d'une version sans ces fonctions (`USIN_API`),
quand il ne donne pas les mêmes bits que shapely et numpy (sonde à la première demande), ou si la variable
d'environnement VECTORDRIVE_USIN_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import math
import os

from ..core.numpy_tard import np

from ..core import progress

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_USIN_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'USIN_API', 0) == API and not FORCE_PYTHON else None
#: compensation : cases × décalages calculés entre deux demandes d'annulation (≈ 0,1 s sur un seul cœur)
BAND = 100_000_000

_SAME_MATH = None


def _same_math() -> bool:
    """Le moteur donne-t-il les bits de shapely (distances) et de numpy (maximum, signe des zéros) ? (une fois)"""
    global _SAME_MATH
    if _SAME_MATH is None:
        import shapely
        r = np.random.default_rng(1465)
        line = shapely.MultiLineString([r.uniform(-50, 50, (12, 2)), r.uniform(-50, 50, (9, 2)) * 1e-3])
        P = np.concatenate([r.uniform(-60, 60, (800, 2)), r.uniform(-.06, .06, (200, 2)),
                            shapely.get_coordinates(line)])
        raw = NATIVE.usin_near(P, _segments(line))
        near = raw is not None and np.array_equal(np.frombuffer(raw), shapely.distance(shapely.points(P), line))
        M = r.choice([0.0, -0.0, -1.0, -np.inf, 0.25], (15, 23))
        offs = [(a, b, float(p)) for a, b, p in zip(r.integers(0, 3, 9), r.integers(0, 3, 9), r.choice([0.0, 0.25], 9))]
        T = np.full((13, 21), -np.inf)
        for a, b, p in offs:
            np.maximum(T, M[a:a + 13, b:b + 21] - p, out=T)
        _SAME_MATH = near and NATIVE.usin_compensate(M, 1, offs, 0, 13) == T.tobytes()
    return _SAME_MATH


def ready() -> bool:
    """Le moteur natif est-il employé ?"""
    return NATIVE is not None and _same_math()


def _segments(geom):
    """Les côtés (m, 4) de toutes les lignes ou de tous les anneaux de `geom`."""
    import shapely
    parts = shapely.get_parts(geom)
    lines = shapely.get_rings(parts) if len(parts) and parts[0].geom_type == 'Polygon' else parts
    xy, at = shapely.get_coordinates(lines, return_index=True)
    same = at[1:] == at[:-1]
    return np.ascontiguousarray(np.concatenate([xy[:-1][same], xy[1:][same]], axis=1))


def _areas(reg) -> bool:
    return reg.geom_type in ('Polygon', 'MultiPolygon') and not reg.is_empty


def distances(P, reg):
    """La distance de chaque point P (n, 2) au bord de la région `reg` (celle de `shapely.distance`), ou None."""
    if not ready() or not _areas(reg) or not len(P):
        return None
    got = NATIVE.usin_near(np.ascontiguousarray(P, dtype=np.float64), _segments(reg))
    return None if got is None else np.frombuffer(got)


def near(P, segs):
    """La distance de chaque point P (n, 2) au plus proche de ces côtés (m, 4) ; ou None."""
    if not ready() or not len(P) or not len(segs):
        return None
    got = NATIVE.usin_near(np.ascontiguousarray(P, dtype=np.float64), np.ascontiguousarray(segs, dtype=np.float64))
    return None if got is None else np.frombuffer(got)


def inside(reg, xs, ys):
    """`shapely.contains_xy(reg, X, Y)` de la grille des `xs` et `ys` croissants : booléens (ny, nx), ou None."""
    import shapely
    if not ready() or not _areas(reg):
        return None
    rings = shapely.get_rings(shapely.get_parts(reg))
    got = NATIVE.usin_inside(shapely.get_coordinates(rings), np.cumsum(shapely.get_num_coordinates(rings)).tolist(),
                             np.ascontiguousarray(xs, dtype=np.float64), np.ascontiguousarray(ys, dtype=np.float64))
    if got is None:
        return None
    grid = np.frombuffer(got, dtype=np.uint8).reshape(len(ys), len(xs))
    out = grid == 1
    j, i = np.nonzero(grid == 2)                         # trop près d'un bord : shapely répond
    if len(j):
        out[j, i] = shapely.contains_xy(reg, np.asarray(xs)[i], np.asarray(ys)[j])
    return out


#: en dessous, `inside_at` laisse shapely répondre
FEW = 2000


def inside_at(reg, P):
    """`shapely.contains_xy(reg, x, y)` des points P (n, 2) : booléens, ou None (peu de points, moteur sans la
    fonction : à shapely de répondre)."""
    import shapely
    if len(P) < FEW or not hasattr(NATIVE, 'usin_inside_at') or not ready() or not _areas(reg):
        return None
    P = np.ascontiguousarray(P, dtype=np.float64)
    rings = shapely.get_rings(shapely.get_parts(reg))
    got = NATIVE.usin_inside_at(shapely.get_coordinates(rings),
                                np.cumsum(shapely.get_num_coordinates(rings)).tolist(), P)
    if got is None:
        return None
    got = np.frombuffer(got, dtype=np.uint8)
    out = got == 1
    ask = np.nonzero(got == 2)[0]                        # trop près d'un bord : shapely répond
    if len(ask):
        out[ask] = shapely.contains_xy(reg, P[ask, 0], P[ask, 1])
    return out


def compensate(P, k: int, res: float, profile):
    """La boucle de `advanced.compensate` sur la carte bordée `P` ; `profile(d)` : le profil de l'outil. Ou None."""
    if not ready() or np.isnan(P).any():
        return None
    offs = []
    for dy in range(-k, k + 1):
        for dx in range(-k, k + 1):
            prof = float(profile(np.array([math.hypot(dx, dy) * res]))[0])
            if math.isfinite(prof):
                offs.append((k + dy, k + dx, prof))
    ny, nx = P.shape[0] - 2 * k, P.shape[1] - 2 * k
    out = np.full((ny, nx), -np.inf)
    band = max(1, BAND // max(1, nx * len(offs)))
    for j in range(0, ny, band):
        progress.step(j, ny, "Compensation de l'outil : ligne {0} sur {1}")
        end = min(ny, j + band)
        out[j:end] = np.frombuffer(NATIVE.usin_compensate(P, k, offs, j, end)).reshape(end - j, nx)
    return out
