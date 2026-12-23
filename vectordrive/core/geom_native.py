"""Tracés du dessin par le moteur natif (`vdpathops`, Rust, module `geom`) : transformer, englober et aplatir un contour
(`core/geom.py`), le déformer (`core/envelope.py`, `coons.py`, `pathbend.py`). Mêmes opérations flottantes que le code
Python, dans le même ordre : le résultat est le même au bit près.

Repli : le code Python d'origine, resté en place, quand le moteur natif manque ou date d'avant ces fonctions
(`GEOM_API`), quand `math.hypot` ou `** 2` de ce Python ne donnent pas les mêmes nombres (autre version : la sonde de
`install`), quand un contour sort de l'ordinaire (coordonnée entière ou non finie, segment d'une autre classe), ou si
la variable d'environnement VECTORDRIVE_GEOM_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import math
import os

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version attendue de ces fonctions du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_GEOM_PYTHON', '').strip() not in ('', '0')
#: les fonctions natives sur les segments de `core/geom.py` (`SegKit`), ou None : repli Python (les essais le
#: remplacent par None pour comparer)
KIT = None
#: segments déformés d'un coup : entre deux paquets, l'utilisateur peut annuler
CHUNK = 4096


def _same_numbers() -> bool:
    """`math.hypot` et `x ** 2` donnent-ils ici les mêmes nombres que dans le moteur natif ?"""
    pairs = [(0.0, 0.0), (3.0, 4.0), (-1e-9, 1e-9), (1e-310, 2e-310), (1e200, 1e200)]
    x, y = 0.1, 0.7
    for k in range(200):
        x, y = (x * 3.7 + 0.31) % 1.0, (y * 2.9 + 0.17) % 1.0
        pairs.append((x * 10.0 ** (k % 9 - 5), y * 10.0 ** (k % 7 - 4)))
    if _mod.geom_hypot(pairs) != [math.hypot(a, b) for a, b in pairs]:
        return False
    # « arc » sur la boîte unité, d'intensité 1 : y' = y + 1 − (2x − 1) ** 2
    f = _mod.Warp.shape('arc', (0.0, 0.0, 1.0, 1.0), (1.0, 1.0), 1.0)
    return all(f.at(a, 0.0) == (a, 0.0 + 1.0 * 1.0 * (1.0 - (2 * a - 1) ** 2)) for a, _b in pairs[5:])


def install(line, cubic, conic) -> None:
    """Appelé par `core/geom.py` avec ses trois classes de segments."""
    global KIT
    if _mod is None or getattr(_mod, 'GEOM_API', 0) < API or FORCE_PYTHON:
        return
    try:
        if _same_numbers():
            KIT = _mod.SegKit(line, cubic, conic)
    except (TypeError, ValueError, AttributeError):      # autre façon de ranger les segments : en Python
        KIT = None


def shape_warp(kind: str, bbox, size, k: float):
    """La déformation d'`envelope.mapping`, ou None."""
    return _make('shape', kind, tuple(bbox), size, k)


def patch_warp(origin, size, sides, corners):
    """Celle de `coons.mapping`, ou None."""
    return _make('patch', origin, size, [(s.s.tolist(), s.p[:, 0].tolist(), s.p[:, 1].tolist()) for s in sides],
                 [(float(c[0]), float(c[1])) for c in corners])


def bend_warp(guide, pose):
    """Celle de `pathbend.mapping` le long de `guide`, ou None."""
    return _make('bend', guide.closed, guide.length, (guide.S, guide.X, guide.Y), (guide.TX, guide.TY),
                 (guide.SA, guide.A), pose)


def _make(name: str, *args):
    if KIT is None:
        return None
    try:
        return getattr(_mod.Warp, name)(*args)
    except (TypeError, ValueError, OverflowError):
        return None


def warped(segments, f, tol: float, step: float | None = None) -> list | None:
    """Les segments déformés par `f` (fonction de `mapping`, qui porte sa déformation native dans `f.warp`), coupés
    d'abord tous les `step` s'il est donné ; None : à faire en Python."""
    from . import progress
    warp = getattr(f, 'warp', None)
    if KIT is None or warp is None or type(segments) is not list:
        return None
    out: list = []
    for lo in range(0, len(segments), CHUNK):
        progress.check()                                 # Annuler
        got = KIT.warp(segments, lo, lo + CHUNK, warp, tol, step)
        if got is None:
            return None
        out += got
    return out


def track(q):
    """La ligne brisée `q` (tableau n × 2) prête à mesurer des distances (`parallel._Track`), ou None."""
    if KIT is None:
        return None
    try:
        return _mod.Track.of(q[:, 0].tolist(), q[:, 1].tolist())
    except (TypeError, ValueError):
        return None


def qpath_bytes(path) -> bytes | None:
    """Le chemin d'affichage de `path` (`ui/canvas.to_qpath`) tel que Qt le lit dans un flux, ou None."""
    if KIT is None:
        return None
    try:
        return KIT.qpath([(c.segments, bool(c.closed)) for c in path.contours])
    except (TypeError, ValueError):
        return None


def ops(path, close_open: bool) -> list | None:
    """`pathops.to_ops`, ou None."""
    if KIT is None:
        return None
    try:
        return KIT.ops([(c.segments, bool(c.closed or close_open)) for c in path.contours])
    except (TypeError, ValueError):
        return None
