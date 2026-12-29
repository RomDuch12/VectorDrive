"""Lissage en arcs des programmes par le moteur natif (`vdpathops`, Rust, module `arcfit`) : la découpe d'une suite
de points en arcs et en droites (`arcfit.fit_points`, donc `fit_moves`, `fit_toolpaths` et le post Robocut). C'est le
même algorithme que le code Python — cercle par trois points, contrôles du rayon, du sens, du balayage et de la
flèche, arc le plus long par doublement puis dichotomie — avec les mêmes opérations flottantes dans le même ordre :
la découpe est identique au bit près, donc les programmes écrits aussi, sans le coût fixe d'une dizaine d'appels
numpy par essai d'arc.

Repli : le code Python d'origine, tel quel, quand le moteur natif manque, est d'une version sans ces fonctions
(`ARCFIT_API`), reçoit autre chose qu'un tableau float64 (n, 2) ou une coordonnée non finie, quand la sonde du
premier appel trouve un écart avec numpy (autre bibliothèque C, autre somme), ou si la variable d'environnement
VECTORDRIVE_ARCS_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import math
import os
import threading

import numpy as np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions d'ajustement attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_ARCS_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'ARCFIT_API', 0) >= API and not FORCE_PYTHON else None

#: réponse de `arc_of` quand le moteur ne traite pas l'entrée
SKIP = object()

_LOCK = threading.Lock()
_SURE = None                                     # le moteur dont la sonde a réussi


def _args(P, tol):
    """Les arguments du moteur, ou None : entrée ou réglages du module que seul le code Python sait prendre."""
    from . import arcfit as A
    if type(P) is not np.ndarray or P.dtype != np.float64 or P.ndim != 2 or P.shape[1] != 2:
        return None
    ms = A.MIN_SEGMENTS
    if not isinstance(tol, (float, int)) or type(ms) is not int or ms < 1:
        return None
    return np.ascontiguousarray(P), float(tol), ms, float(A.MAX_RADIUS), float(A.MAX_SWEEP)


def _points(nat, P, tol):
    a = _args(P, tol)
    if a is None:
        return None
    try:
        return nat.arcfit_points(*a)
    except (TypeError, ValueError, BufferError, OverflowError):
        return None


def _probe_points() -> np.ndarray:
    """Points de la sonde : 9000 couples fabriqués, de 1e-4 à 1e4 (au-delà d'une tranche de somme de numpy)."""
    k = np.arange(1, 9001, dtype=np.uint64)
    u = ((k * np.uint64(2654435761)) % np.uint64(2 ** 32)).astype(float) / 2.0 ** 32
    v = ((k * np.uint64(40503) + np.uint64(12345)) % np.uint64(2 ** 16)).astype(float) / 2.0 ** 16
    s = 10.0 ** ((k % np.uint64(9)).astype(float) - 4.0)
    return np.ascontiguousarray(np.column_stack([(u - 0.5) * s, (v - 0.5) * s]))


def _probe_runs():
    """Suites de la sonde : arcs à facettes fines ou grosses, cercle entier, S, droite, bruit au-delà de l'écart."""
    t = np.linspace(0.0, 1.0, 241)
    wob = 0.004 * np.sin(37.0 * t * 2 * math.pi)
    for r, a0, sweep, k in ((12.5, 0.3, 4.0, 1.0), (3.0, -2.0, -6.5, 1.0), (80.0, 1.0, 0.9, 1.0), (7.0, 0.0, 5.0, 0.0)):
        a = a0 + sweep * t
        yield np.column_stack([31.0 + (r + k * wob) * np.cos(a), -17.0 + (r + k * wob) * np.sin(a)])
    yield np.column_stack([10.0 * t, 5.0 * np.sin(6.0 * t)])
    yield np.column_stack([40.0 * t, 3.0 * t])


def _probe(nat) -> bool:
    """Le moteur rend-il, au bit près, les fonctions de numpy (hypot, arctan2, cos, modulo, somme) et la même
    découpe que le code Python sur quelques suites ? Pendant la sonde, `arcfit.fit_points` prend le code Python."""
    global NATIVE
    from . import arcfit as A
    X = _probe_points()
    x, y = np.ascontiguousarray(X[:, 0]), np.ascontiguousarray(X[:, 1])
    got = nat.arcfit_probe(X)
    if got is None:
        return False
    want = (np.hypot(x, y), np.arctan2(y, x), np.cos(np.abs(x) / 2.0), (x + math.pi) % (2 * math.pi) - math.pi)
    if any(np.asarray(g, dtype=float).tobytes() != w.tobytes() for g, w in zip(got[:4], want)):
        return False
    if np.float64(got[4]).tobytes() != np.float64(A.slice_sum(x)).tobytes():
        return False
    NATIVE = None
    try:
        return all(_points(nat, P, tol) == A.fit_points(P, tol) for P in _probe_runs() for tol in (0.002, 0.01, 0.05))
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
        except Exception:                            # une sonde qui plante écarte le moteur sans gêner l'écriture
            ok = False
        if ok:
            _SURE = nat
            return nat
        NATIVE = None
        return None


def fit_points(P, tol):
    """`arcfit.fit_points` par le moteur natif : [(j, None) ou (j, (cx, cy, horaire))], ou None — à faire par le
    code Python."""
    nat = _native()
    return None if nat is None else _points(nat, P, tol)


def arc_of(P, tol):
    """`arcfit.arc_of` par le moteur natif (essais, diagnostic) : (cx, cy, horaire), None, ou `SKIP` — entrée que
    le moteur ne traite pas."""
    nat = _native()
    a = None if nat is None else _args(P, tol)
    if a is None:
        return SKIP
    try:
        done, fit = nat.arcfit_arc(*a)
    except (TypeError, ValueError, BufferError, OverflowError):
        return SKIP
    return fit if done else SKIP
