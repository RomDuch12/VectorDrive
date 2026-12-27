"""Gravure au cône et liaisons basses par le moteur natif (`vdpathops`, Rust, module `vite`) : distance aux parois d'une
région interrogée beaucoup de fois (`finish._level_graph`), arêtes de Voronoï (`advanced._voronoi_edges`), ce que les
liaisons basses demandent aux mouvements d'un parcours (`strategies._Facts`). Mêmes valeurs que le code Python au
bit près ; chaque fonction rend None quand c'est à lui de faire.

Repli : le code Python, resté en place, quand le moteur natif manque ou date d'avant ces fonctions (`VITE_API`), quand
il ne donne pas ici les mêmes nombres (sonde à la première demande), quand une valeur sort de l'ordinaire, ou si la
variable d'environnement VECTORDRIVE_VITE_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import os

from ..core.numpy_tard import np

from . import usin_native
from .model import Move

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_VITE_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if getattr(_mod, 'VITE_API', 0) == API and not FORCE_PYTHON else None

_SAME: dict = {}                                         # sonde → ce moteur donne-t-il les nombres du code Python ?


def _same(name: str, probe) -> bool:
    """La sonde `probe`, une fois ; pendant qu'elle tourne, tout se fait en Python."""
    got = _SAME.get(name)
    if got is None:
        _SAME[name] = False
        got = _SAME[name] = bool(probe())
    return got


def walls(reg):
    """Les parois de la région `reg`, rangées une fois : `.near(points)` et `.clear(…)` (`finish._Walls`) ; ou None."""
    if NATIVE is None or not usin_native.ready() or not usin_native._areas(reg):    # (les distances de shapely ?)
        return None
    return NATIVE.vite_walls(usin_native._segments(reg))


def _voronoi(xy):
    got = NATIVE.vite_voronoi(np.ascontiguousarray(xy, dtype=np.float64))
    return None if got is None else tuple(np.frombuffer(v).reshape(-1, 2) for v in got)


def _probe_voronoi() -> bool:
    """Des points quelconques, une grille (carrefours, triangles plats, zéros négatifs) : les mêmes arêtes ?"""
    import shapely
    from .advanced import _edges_of
    r = np.random.default_rng(1504)
    grid = np.stack(np.meshgrid(np.arange(-3.0, 4.0), np.arange(-2.0, 3.0)), axis=-1).reshape(-1, 2) * 0.1
    for pts in (r.uniform(-300, 300, (70, 2)), grid, np.concatenate([grid * -7.0, r.uniform(-1, 1, (40, 2)) * 1e-3])):
        tris = shapely.get_parts(shapely.delaunay_triangles(shapely.multipoints(pts)))
        xy = shapely.get_coordinates(tris).reshape(-1, 4, 2)
        got = _voronoi(xy)
        if got is None or any(a.tobytes() != b.tobytes() for a, b in zip(got, _edges_of(xy))):
            return False
    return True


def voronoi(xy):
    """`advanced._edges_of(xy)` : les bouts des arêtes de Voronoï de ces triangles ; ou None."""
    return _voronoi(xy) if NATIVE is not None and _same('voronoi', _probe_voronoi) else None


def facts(moves):
    """Une lecture des mouvements : (somme de x + 2 y + 3 z, plus haute cote qui coupe ou −∞, suites de rapides qui
    avancent, sauf la dernière : tableau (n, 5) x y du départ, x y de l'arrivée, plus haute cote) ; ou None."""
    if NATIVE is None or type(moves) is not list:
        return None
    got = NATIVE.vite_facts(moves, Move)
    return None if got is None else (got[0], got[1], np.frombuffer(got[2]).reshape(-1, 5))
