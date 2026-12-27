"""Courbes de niveau d'une carte par le moteur natif (`vdpathops`, Rust, module `isoline`) : les segments des carrés
marchants de `mill3d.iso_segments` (zone usinable et région de chaque palier des ébauches 3D). Mêmes cas, mêmes
points interpolés, même ordre des segments que le code numpy, avec les mêmes opérations flottantes : le tableau rendu
est identique au bit près, donc les régions et les parcours aussi.

Repli : le code numpy d'origine, tel quel, quand le moteur natif manque, est d'une version sans cette fonction
(`ISOLINE_API`), reçoit autre chose qu'une carte numpy float64 à deux dimensions ou une grille dont l'origine ou le
pas ne sont pas des nombres simples, quand la sonde du premier appel trouve un écart avec numpy, ou si la variable
d'environnement VECTORDRIVE_ISOLIGNES_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import os
import threading

from ..core.numpy_tard import np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version de la fonction de courbes de niveau attendue du moteur natif
API = 1
#: forcer le calcul numpy (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_ISOLIGNES_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli numpy (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'ISOLINE_API', 0) >= API and not FORCE_PYTHON else None

_LOCK = threading.Lock()
_SURE = None                                     # le moteur dont la sonde a réussi


def _num(v):
    """`v` en flottant si la conversion ne change rien au calcul numpy, sinon None."""
    if type(v) in (float, np.float64):
        return float(v)
    if type(v) is int and abs(v) < 2 ** 53:
        return float(v)
    return None


def _segments(nat, F, g):
    if type(F) is not np.ndarray or F.dtype != np.float64 or F.ndim != 2:
        return None
    x0, y0, res = _num(g.x0), _num(g.y0), _num(g.res)
    if x0 is None or y0 is None or res is None:
        return None
    try:
        raw = nat.isoline_segments(F, x0, y0, res)
    except (TypeError, ValueError, OverflowError, BufferError, MemoryError):
        return None
    if raw is None:
        return None
    if not len(raw):
        return np.zeros((0, 2, 2))
    return np.frombuffer(raw, dtype=np.float64).reshape(-1, 2, 2)


def _probe_maps():
    """Cartes de la sonde : bosses et creux, cols, plateaux à zéro, valeurs non finies, grilles décalées."""
    from .mill3d import Grid
    y, x = np.mgrid[0:37, 0:53].astype(float)
    F = np.sin(x / 3.1) * np.cos(y / 4.7) - 0.15
    yield F, Grid(-12.5, 3.25, 53, 37, 0.2)
    G = np.round(F * 4.0) / 4.0                              # plateaux exactement à 0
    G[5, 7], G[9, 20], G[30, 40] = np.inf, -np.inf, np.nan
    yield G, Grid(0.0, 0.0, 53, 37, 0.05)
    C = np.array([[-1.0, 1.0, -1.0], [1.0, -1.0, 1.0], [-1.0, 1.0, 0.5]])      # cols dedans et dehors
    yield C, Grid(1.0, 2.0, 3, 3, 1.0)
    yield np.where(np.hypot(x - 20, y - 15) < 9.5, -1.0, 1.0), Grid(np.float64(7.1), -4.3, 53, 37, 0.3)


def _probe(nat) -> bool:
    """Le moteur rend-il, au bit près, le tableau du code numpy sur quelques cartes ? Pendant la sonde,
    `mill3d.iso_segments` prend le code numpy."""
    global NATIVE
    from . import mill3d
    NATIVE = None
    try:
        for F, g in _probe_maps():
            got, want = _segments(nat, F, g), mill3d.iso_segments(F, g)
            if got is None or got.shape != want.shape or got.tobytes() != want.tobytes():
                return False
        return True
    finally:
        NATIVE = nat


def _native():
    """Le moteur natif éprouvé par la sonde, ou None (le moteur est alors écarté pour de bon)."""
    global NATIVE, _SURE
    nat = NATIVE
    if nat is None or nat is _SURE:
        return nat
    with _LOCK:
        nat = NATIVE
        if nat is None or nat is _SURE:
            return nat
        try:
            ok = _probe(nat)
        except Exception:                            # une sonde qui plante écarte le moteur sans gêner le calcul
            ok = False
        if ok:
            _SURE = nat
            return nat
        NATIVE = None
        return None


def segments(F, g):
    """`mill3d.iso_segments(F, g)` par le moteur natif : tableau (m, 2, 2), ou None — à faire par le code numpy."""
    nat = _native()
    return None if nat is None else _segments(nat, F, g)
