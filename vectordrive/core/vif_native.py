"""Les parcours à l'écran par le moteur natif (`vdpathops`, Rust, module `vif`) : tracés de la fenêtre de dessin
(`ui/canvas._bands_of`) et tampon de la vue 3D (`ui/view3d.path_batch`). Mêmes valeurs que le code Python au bit près.

Chaque fonction rend None quand c'est au code Python de faire, resté en place chez l'appelant : moteur absent ou d'avant
ces fonctions (`VIF_API`), qui ne donne pas ici les nombres de `math` (sonde de `cam/post_native`) ou les tracés de Qt
(sonde `_same_paths`), mouvement ou valeur hors de l'ordinaire, ou variable d'environnement VECTORDRIVE_VIF_PYTHON à 1
(essais, comparaison)."""
from __future__ import annotations

import os
import struct

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version attendue de ces fonctions du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_VIF_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : tout en Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if getattr(_mod, 'VIF_API', 0) == API and not FORCE_PYTHON else None
#: mouvements d'un parcours à partir desquels le moteur sert (en dessous, le code Python est aussi rapide)
MIN_MOVES = 64
#: éléments d'un tracé en dessous desquels Qt les reçoit un à un : il note alors aussi si le tracé est convexe
FEW = 8

_SAME = None                                             # ce que la sonde des tracés a dit


def _ask(name: str, *args):
    from ..cam import post_native
    if NATIVE is None or not post_native.ready():
        return None
    try:
        return getattr(NATIVE, name)(*args)
    except (TypeError, ValueError, AttributeError, OverflowError, MemoryError):
        return None


def _qpath(data: bytes | None):
    """Le `QPainterPath` écrit dans `data` ; None : flux refusé par Qt."""
    from PySide6.QtCore import QByteArray, QDataStream
    from PySide6.QtGui import QPainterPath
    q = QPainterPath()
    if data is None:
        return q
    n = struct.unpack_from('>i', data)[0]
    if n < FEW:
        for k in range(n):
            line, x, y = struct.unpack_from('>idd', data, 4 + 20 * k)
            (q.lineTo if line else q.moveTo)(x, y)
        return q
    ds = QDataStream(QByteArray(data))
    ds >> q
    return q if ds.status() == QDataStream.Status.Ok and q.elementCount() == n else None


def _same_paths() -> bool:
    """Le moteur écarte-t-il les points confondus comme ce Qt ? (une fois : des écarts autour de sa limite)"""
    global _SAME
    if _SAME is None:
        from PySide6.QtGui import QPainterPath
        from ..cam.model import Move, Rate
        xs = [v for base in (1.0, -37.5, 812.25, 1e-3) for k in (.2, .9, .999, 1.001, 1.1, 5.0, 1e3)
              for v in (base, base * (1 + k * 1e-12))]
        xs += [v for k in (.5, .999, 1.001, 2.0) for v in (0.0, k * 1e-12, 1.0)]
        moves, want = [Move('feed', 0.0, 0.0, 0.0)], QPainterPath()
        want.moveTo(0.0, 0.0)
        for x in xs:
            for m in (Move('feed', x, 1.0, 0.0), Move('feed', 1.0, x, 0.0)):
                moves.append(m)
                want.lineTo(m.x, m.y)
        try:
            got = NATIVE.vif_bands(moves, Move, Rate, 0.05, 1, None, 0.0, [])
            _SAME = got is not None and _qpath(got[0]) == want and _qpath(got[0]).elementCount() == want.elementCount()
        except Exception:                                # noqa: BLE001 — au moindre doute, le code Python
            _SAME = False
    return _SAME


def bands(tp, tol: float, n: int, top):
    """[n tranches d'avances, rapides, avances hors matière, rapides dans la matière] (`QPainterPath`) de `tp`, ou
    None."""
    from ..cam import travel
    from ..cam.model import Move, Rate, Toolpath
    if NATIVE is None or type(tp) is not Toolpath or type(tp.moves) is not list or len(tp.moves) < MIN_MOVES:
        return None
    floor, lows = travel.alert_floor(top)
    if not _same_paths():
        return None
    got = _ask('vif_bands', tp.moves, Move, Rate, tol, n, top, floor, list(lows))
    paths = [_qpath(b) for b in got or ()]
    return paths if paths and None not in paths else None


def batch(toolpaths, tops: dict, colors: list, depth, exag: float, dz: float, rapids: bool, rapid, alert):
    """(tableau n × 9 float32, morceaux (début, nombre, rang du parcours, rapide ?), déplacements [(début, fin)],
    parcours à alerte) de `view3d.path_batch`, ou None. `depth` : (couleur en haut, au fond) ou None."""
    import numpy as np
    from ..cam import travel
    from ..cam.model import Move, Rate, Toolpath
    if NATIVE is None or sum(len(tp.moves) for tp in toolpaths) < MIN_MOVES:
        return None
    if any(type(tp) is not Toolpath or type(tp.moves) is not list for tp in toolpaths):
        return None
    paths = []
    for tp, color in zip(toolpaths, colors):
        top = tops.get(id(tp))
        floor, lows = travel.alert_floor(top)
        paths.append((tp.moves, top, floor, list(lows), color))
    got = _ask('vif_batch', paths, Move, Rate, 0.05, exag, dz, rapids, depth, rapid, alert)
    if got is None:
        return None
    rows, meta, away, alerts = got
    return (np.frombuffer(rows, dtype=np.float32).reshape(-1, 9), meta,
            np.frombuffer(away, dtype=np.int64).reshape(-1, 2), alerts)
