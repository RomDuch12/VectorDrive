"""Usinage trochoïdal par le moteur natif (`vdpathops`, Rust, module `troch`) : ce que les boucles ont dégagé
(`trochoidal.Clearing.gap`, `free_line`, `holder`, part libre d'un cercle) et le plus long pas dont l'engagement tient
dans l'angle demandé (`step_of`, `widening`, `swell`, `walk`). Mêmes parcours au bit près : mêmes opérations dans le même
ordre ; une valeur non finie ou démesurée revient au code Python. Chaque fonction rend None quand c'est à lui de faire.

Repli : le code Python, tel quel, quand le moteur natif manque ou est d'une version sans ces fonctions (`TROCH_API`),
quand ses fonctions de calcul ne donnent pas les mêmes bits que `math`, `numpy` et `shapely` (sonde à la première
demande), ou si la variable d'environnement VECTORDRIVE_TROCH_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import functools
import math
import os
import random

from ..core.numpy_tard import np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_TROCH_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'TROCH_API', 0) == API and not FORCE_PYTHON else None
#: points d'une boucle entière regardés par `Clearing.loop`
RING = 180

_SAME_MATH = None
_KERNEL = None


@functools.lru_cache(maxsize=None)
def ring() -> tuple:
    """Les angles des `RING` points d'une boucle entière, leurs cosinus et leurs sinus."""
    ang = np.arange(RING) * (2 * math.pi / RING)
    return ang, np.cos(ang), np.sin(ang)


def _same_math() -> bool:
    """Les fonctions de calcul du moteur donnent-elles les bits de `math`, `numpy` et `shapely` ? (une fois, ≈ 5 ms)"""
    global _SAME_MATH
    if _SAME_MATH is None:
        import shapely
        r = random.Random(1460)
        P = np.array([(r.uniform(-1, 1) * 10.0 ** r.randint(-6, 4), r.uniform(-1, 1) * 10.0 ** r.randint(-6, 4))
                      for _ in range(1500)] + [(0.0, 0.0), (1.0, 0.0), (0.0, -1.0), (3.0, 4.0)])
        with np.errstate(invalid='ignore'):
            want = [np.hypot(P[:, 0], P[:, 1]), np.arccos(np.clip(P[:, 0], -1, 1)), np.arcsin(np.clip(P[:, 0], -1, 1)),
                    [math.hypot(x, y) for x, y in P.tolist()]]
        same = [NATIVE.troch_math(x, y) for x, y in P.tolist()] == list(zip(*(np.asarray(w).tolist() for w in want)))
        line = shapely.LineString([(r.uniform(-50, 50), r.uniform(-50, 50)) for _ in range(12)])
        at = P[np.abs(P).max(1) < 200]
        own = NATIVE.TrochWall(shapely.get_coordinates(line), [12])
        _SAME_MATH = same and [own.distance(x, y) for x, y in at.tolist()] == \
            shapely.distance(shapely.points(at), line).tolist()
    return _SAME_MATH


def ready() -> bool:
    """Le moteur natif est-il employé ?"""
    return NATIVE is not None and _same_math()


def _kernel():
    global _KERNEL
    if _KERNEL is None:
        from . import trochoidal as T
        _KERNEL = NATIVE.TrochKernel(*(a.tolist() for a in (*T.half_loop(), *ring()[1:])))
    return _KERNEL


def gap(C, n: int, P, D: float):
    """`Clearing.gap` des points P (n, 2)."""
    if not ready():
        return None
    got = NATIVE.troch_gap(C, n, np.ascontiguousarray(P, dtype=np.float64), D)
    return None if got is None else np.frombuffer(got)


def holder(C, n: int, p):
    """`Clearing.holder` : le rang du disque."""
    return NATIVE.troch_holder(C, n, p[0], p[1]) if ready() else None


def free_line(C, n: int, a, b, counts, D: float, eps: float):
    """`Clearing.free_line`, la droite coupée en `counts` morceaux (deux finesses)."""
    return NATIVE.troch_free_line(C, n, (a[0], a[1]), (b[0], b[1]), *counts, D, eps) if ready() else None


def free_run(C, n: int, x, y, r, ccw: bool, D: float, eps: float, own=None):
    """La part libre d'une boucle : (0 tout, 1 rien, 2 une part ; sa longueur ; son dernier point ; son premier)."""
    return _kernel().free_run(C, n, x, y, r, ccw, D, eps, own) if ready() else None


def largest(how: int, angle: float, ra: float, R: float, most: float):
    """Le plus grand pas ou agrandissement qui tient dans l'angle : `how` 0 `step_of`, 1 `widening`, 2 `swell`."""
    return _kernel().largest(how, angle, ra, R, (ra + R) ** 2, most) if ready() else None


def wall(line):
    """Les lignes de la géométrie `line` pour mesurer des distances, ou None (autre géométrie, vide)."""
    import shapely
    if not ready() or line.is_empty or line.geom_type not in ('LineString', 'LinearRing', 'MultiLineString'):
        return None
    parts = shapely.get_parts(line)
    try:
        return NATIVE.TrochWall(shapely.get_coordinates(parts), np.cumsum(shapely.get_num_coordinates(parts)).tolist())
    except (TypeError, ValueError):
        return None


def distances(P, line, own=None):
    """La distance de chaque point P (n, 2) à `line` ; `own` : ses lignes déjà lues (`wall`)."""
    import shapely
    own = own or wall(line)
    got = own.distances(np.ascontiguousarray(P, dtype=np.float64)) if own is not None else None
    return np.frombuffer(got) if got is not None else shapely.distance(shapely.points(P), line)


def step(P,seg, cum, done: float, hi: float, disc, ease: float, s, even, rim):
    """Un pas de `Clearing.walk` après le disque `disc` : la plus longue abscisse entre `done` et `hi`. `even` : pas des
    boucles de même rayon, sinon `rim` (`trochoidal.Rim`) donne le rayon permis."""
    if not ready() or (even is None and getattr(rim, 'wall', None) is None):
        return None
    ax, ay, ra = disc
    more = (even,) if even is not None else (None, rim.wall, rim.base, rim.sign, rim.least)
    return _kernel().step(P, seg, cum, done, hi, (ax, ay), ra, ease, s.D, s.angle, s.R, (ra + s.R) ** 2, *more)
