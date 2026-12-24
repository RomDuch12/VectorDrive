"""Restes de calcul Python par le moteur natif (`vdpathops`, Rust, module `reste`) : chaînage des arêtes de l'axe médian
(`cam.advanced._medial_axis`), relief d'un balayage entre deux chemins (`sweep.two_rails_field`). Mêmes valeurs au bit
près ; chaque fonction rend None quand c'est au code Python de faire.

Repli : ce code Python, resté en place, quand le moteur natif manque ou date d'avant ces fonctions (`RESTE_API`), quand
il ne donne pas ici les mêmes nombres (autre numpy, autre Python : sonde à la première demande), quand une valeur sort de
l'ordinaire, ou si la variable d'environnement VECTORDRIVE_RESTE_PYTHON vaut 1."""
from __future__ import annotations

import os

import numpy as np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version attendue de ces fonctions du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_RESTE_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : tout en Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if getattr(_mod, 'RESTE_API', 0) == API and not FORCE_PYTHON else None

_SAME: dict = {}                                         # sonde → ce moteur donne-t-il les nombres du code Python ?


def _same(name: str, probe) -> bool:
    """La sonde `probe`, une fois ; pendant qu'elle tourne, tout se fait en Python."""
    got = _SAME.get(name)
    if got is None:
        _SAME[name] = False
        got = _SAME[name] = bool(probe())
    return got


def _chains(a, b) -> list | None:
    try:
        got = NATIVE.axis_chains(np.ascontiguousarray(np.concatenate([a, b], axis=1), dtype=np.float64))
    except (TypeError, ValueError, BufferError):
        return None
    if got is None:
        return None
    pts = list(map(tuple, np.frombuffer(got[0]).reshape(-1, 2).tolist()))
    ends = np.frombuffer(got[1]).astype(np.int64).tolist()
    return [pts[i:j] for i, j in zip([0] + ends, ends)]


def _probe_chains() -> bool:
    """Des arêtes sur une grille (carrefours, boucles, doublons, zéros négatifs, demi-unités du dernier chiffre)."""
    from ..cam.advanced import _chain_edges
    r = np.random.default_rng(24)
    a = np.concatenate([r.integers(-6, 7, (260, 2)) / 64.0, r.uniform(-300, 300, (60, 2)),
                        r.integers(-2, 3, (80, 2)) * 1e-6])
    b = np.concatenate([a[:260] + r.integers(-1, 2, (260, 2)) / 64.0, a[261:320], a[:1], a[320:] * -1.0])
    return repr(_chains(a, b)) == repr(_chain_edges(a, b))


def chains(a, b) -> list | None:
    """`advanced._chain_edges(a, b)` : les arêtes (a, b), deux tableaux (n, 2), mises bout à bout ; None : en Python."""
    if NATIVE is None or not len(a) or not _same('chains', _probe_chains):
        return None
    return _chains(a, b)


def _rails(A, B, prof1, prof2, proportional: bool, xs, ys, j0: int, j1: int):
    none = np.empty(0)
    x2, h2 = prof2 if prof2 is not None else (none, none)
    try:
        got = NATIVE.rails_field(*(np.ascontiguousarray(v, dtype=np.float64) for v in (A, B, xs, ys, *prof1, x2, h2)),
                                 bool(proportional), j0, j1)
    except (TypeError, ValueError, BufferError, OverflowError):
        return None
    if got is None:
        return None
    shape = (j1 - j0, len(xs))
    return np.frombuffer(got[0]).reshape(shape), np.frombuffer(got[1], dtype=np.uint8).reshape(shape).astype(bool)


def _probe_rails() -> bool:
    """Deux chemins courbes, un ou deux profils, hauteur proportionnelle ou non : le même relief ?"""
    from . import sweep
    t = np.linspace(0.0, 3.0, 23)
    A = np.column_stack([10.7 * t, 3.1 * np.sin(2.3 * t)])
    B = np.column_stack([10.1 * t + 0.7, 7.9 + 2.3 * np.cos(1.7 * t)])
    p1 = (np.linspace(0.0, 7.3, 40), np.sin(np.linspace(0.0, 3.1, 40)) * 1.7)
    p2 = (np.linspace(0.0, 4.1, 27), np.linspace(0.0, 1.0, 27) ** 2)
    xs, ys = np.arange(60) * 0.61 - 1.3, 11.9 - np.arange(31) * 0.53
    X, Y = np.meshgrid(xs, ys)
    for prof2 in (None, p2):
        for prop in (False, True):
            H, ok = sweep.two_rails_python(A, B, p1, prof2, prop)(X, Y)
            got = _rails(A, B, p1, prof2, prop, xs, ys, 0, len(ys))
            if got is None or got[0].tobytes() != H.tobytes() or not np.array_equal(got[1], ok):
                return False
    return True


def rails(A, B, prof1, prof2, proportional: bool, xs, ys) -> tuple | None:
    """(hauteurs, atteint) de `sweep.two_rails_field` sur la grille `xs` × `ys`, partagée entre les fils ; None : en
    Python."""
    if NATIVE is None or not _same('rails', _probe_rails):
        return None
    from . import workers
    n = len(ys)
    m = max(1, min(workers.count(), n * len(xs) // 20_000))
    at = [n * k // m for k in range(m + 1)]
    got = workers.pmap(lambda k: _rails(A, B, prof1, prof2, proportional, xs, ys, at[k], at[k + 1]), range(m))
    if any(g is None for g in got):
        return None
    return np.concatenate([g[0] for g in got]), np.concatenate([g[1] for g in got])
