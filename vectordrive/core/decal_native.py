"""Courbes parallèles exactes par le moteur natif (`vdpathops`, Rust, module `decal`) : `parallel.parallel`, `band` et
`misses` (Décaler, trait double, contour du trait) ; points des morceaux, recherche des arcs et contrôle de l'écart de
`curvefit` (points minimaux) ; tracés aplatis et boucles d'`intersect` (croisements). Mêmes résultats au bit près :
mêmes opérations dans le même ordre ; là où numpy ne se refait pas (moindres carrés d'un cercle), le moteur natif ne
tranche que par oui ou non, et seulement quand c'est net. Chaque fonction rend None quand c'est au code Python de faire.

Repli : ce code Python, resté en place, quand le moteur natif manque ou date d'avant ces fonctions (`DECAL_API`), quand
il ne donne pas ici les mêmes nombres (autre numpy, autre Python : sonde à la première demande), quand un contour sort
de l'ordinaire (`decal.rs`), ou si la variable d'environnement VECTORDRIVE_GEOM_PYTHON vaut 1."""
from __future__ import annotations

import numpy as np

from . import geom, geom_native
from .geom_native import FORCE_PYTHON, _mod

#: version attendue de ces fonctions du moteur natif
API = 2
#: le moteur natif, ou None : tout en Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if getattr(_mod, 'DECAL_API', 0) == API and not FORCE_PYTHON else None

_SAME: list = []                                         # [ce moteur donne-t-il les nombres du code Python ?]


def _probe() -> bool:
    """Trois contours (droites, arcs, Bézier serrées ou qui se recoupent), des deux côtés, à trois distances : les mêmes
    courbes ? (≈ 50 ms, une fois)"""
    from . import parallel
    drop = geom.Contour([geom.Cubic((3.1, 0.2), (9.7, 1.3), (8.9, 7.7), (4.3, 8.1)), geom.Line((4.3, 8.1), (1.7, 5.9)),
                         geom.Conic((1.7, 5.9), (0.3, 4.1), (1.9, 3.3), 0.8), geom.Line((1.9, 3.3), (3.1, 0.2))], True)
    loop = geom.Contour([geom.Cubic((0.0, 0.0), (7.3, 6.1), (-5.2, 6.4), (2.9, 0.3)),
                         geom.Cubic((2.9, 0.3), (3.3, -0.4), (3.9, 0.7), (6.1, 0.9))], False)
    for c in (geom.rect(10.3, 7.7, 5.0, 3.0, 0.6), drop, loop):
        for d in (0.13, 0.71, 2.3):
            want = [[(k.segments, k.closed) for k in parallel.parallel(c, s)] for s in (d, -d)]
            got = _loops(c, [d, -d], parallel.TOL)
            if got is None or repr([[(k.segments, k.closed) for k in side] for side in got]) != repr(want):
                return False
    return True


def _ready() -> bool:
    """Le moteur natif sert-il ? Pendant la sonde, tout se fait en Python."""
    if NATIVE is None or geom_native.KIT is None:
        return False
    if not _SAME:
        _SAME.append(False)
        _SAME[0] = _probe()
    return _SAME[0]


def _loops(contour, ds: list, tol: float) -> list | None:
    c = contour.close() if contour.closed else contour
    try:
        got = NATIVE.parallel_loops(geom_native.KIT, c.segments, bool(c.closed), [float(d) for d in ds], float(tol))
    except (TypeError, ValueError):
        return None
    return None if got is None else [[geom.Contour(segs, closed) for segs, closed in side] for side in got]


def loops(contour, ds: list, tol: float) -> list | None:
    """[`parallel.parallel(contour, d, tol)` pour d dans `ds`], raccords arrondis ; None : en Python."""
    return _loops(contour, ds, tol) if _ready() else None


def misses(res, path, tol: float, lim: float, sides: bool) -> bool | None:
    """Un point de `res` (`sides` : côtés compris), aplati à `tol`, est-il à moins de `lim` de `path` ? None : en
    Python."""
    if not _ready():
        return None
    try:
        return NATIVE.parallel_misses(geom_native.KIT, [(c.segments, bool(c.closed)) for c in res.contours],
                                      [(c.segments, bool(c.closed)) for c in path.contours], float(tol), float(lim),
                                      sides)
    except (TypeError, ValueError):
        return None


def _points(name: str, segs: list, tol: float) -> tuple | None:
    if not _ready():
        return None
    try:
        got = getattr(NATIVE, name)(geom_native.KIT, segs, float(tol))
    except (TypeError, ValueError):
        return None
    return None if got is None else (np.frombuffer(got[0], dtype=float).reshape(-1, 2), got[1])


def run_points(segs: list, tol: float) -> tuple | None:
    """(points de `curvefit._samples` de chaque segment, bout à bout, rang où chacun commence puis la fin) ; None : en
    Python."""
    return _points('run_points', segs, tol)


def flat_points(segs: list, tol: float) -> tuple | None:
    """(départ puis `flatten(tol)` de chaque segment, bout à bout, rang où chacun commence puis la fin) ; None : en
    Python."""
    return _points('flat_points', segs, tol)


def never_crosses(contour) -> bool | None:
    """Le contour ne se recoupe-t-il nulle part (`trim.self_crossings` vide) ? None : en Python."""
    if not _ready():
        return None
    try:
        return NATIVE.never_crosses(geom_native.KIT, contour.segments, bool(contour.closed))
    except (TypeError, ValueError):
        return None


def arc_search(points, ends: list):
    """Un morceau lisse prêt pour y chercher des arcs (`longest`), ou None."""
    if not _ready():
        return None
    try:
        return NATIVE.ArcSearch.of(points, ends)
    except (TypeError, ValueError, OverflowError, BufferError):
        return None


def lines_within(a, b, lim: float) -> bool | None:
    """`curvefit._deviation(a, b) <= lim` ; None : en Python."""
    if not _ready():
        return None
    try:
        return NATIVE.lines_within(a, b, float(lim))
    except (TypeError, ValueError, BufferError):
        return None
