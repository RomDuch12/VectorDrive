"""Contrôles d'un programme par le moteur natif (`vdpathops`, Rust, module `fao`) : lecture des lignes ordinaires d'un
G-code (`ncread.read_iso`), segments de coupe comparés (`postcheck.cut_segments`), segments à creuser entre deux
rapides (`rapid_check.check_runs`), écart entre l'outil et la matière le long d'un rapide
(`rapid_check._Probe.gaps`). Mêmes mouvements, mêmes segments, mêmes écarts au bit près : mêmes opérations dans le même
ordre ; ce qui sort de l'ordinaire revient au code Python.

Repli : le code Python, tel quel, quand le moteur natif manque ou est d'une version sans ces fonctions (`FAO_API`), quand
ses fonctions de calcul ne donnent pas les mêmes bits que `math` (sonde à la première demande), ou si la variable
d'environnement VECTORDRIVE_FAO_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import math
import os
import random

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_FAO_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'FAO_API', 0) == API and not FORCE_PYTHON else None
#: lignes lues d'affilée (≈ 2 ms) : entre deux paquets, les autres fils Python (la fenêtre) ont la main
ROWS = 4096

_SAME_MATH = None


def _same_math() -> bool:
    """Les fonctions de calcul du moteur donnent-elles les bits de `math` ? (une fois : 2 000 couples)"""
    global _SAME_MATH
    if _SAME_MATH is None:
        r = random.Random(1450)
        pairs = [(r.uniform(-1, 1) * 10.0 ** r.randint(-9, 4), r.uniform(-1, 1) * 10.0 ** r.randint(-9, 4))
                 for _ in range(2000)]
        pairs += [(0.0, 0.0), (1.0, 0.0), (-1.0, -0.0), (0.0, -1.0), (-0.0, 1.0), (3.0, 4.0)]
        _SAME_MATH = all(
            NATIVE.fao_math(x, y)[:4] == (math.hypot(x, y), math.atan2(y, x), math.cos(x), math.sin(x)) and
            (abs(x) > 1 or NATIVE.fao_math(x, y)[4] == math.acos(x)) for x, y in pairs)
    return _SAME_MATH


def ready() -> bool:
    """Le moteur natif est-il employé ?"""
    return NATIVE is not None and _same_math()


def iso_reader():
    """La lecture d'un paquet de lignes ordinaires (`fao_iso`), ou None : ligne par ligne en Python."""
    return NATIVE.fao_iso if ready() else None


def cut_segments(paths, tol: float):
    """`postcheck.cut_segments` des listes de mouvements `paths`, ou None : à faire par le code Python."""
    if not ready():
        return None
    import numpy as np
    try:
        got = NATIVE.fao_cut_segments(paths, tol)
    except (TypeError, ValueError, AttributeError):
        return None
    if got is None:
        return None
    a, b = (np.frombuffer(raw, dtype=np.float64).reshape(-1, 3).copy() for raw in got)
    return a, b


def cut_rows(steps, start: int, limit: int, prev, top: float, tol: float):
    """Les mouvements de coupe `steps[start:]` (`rapid_check.check_runs`), `limit` au plus : (rang d'après, segments sous
    le haut du brut (n, 6)), ou None — un à un par le code Python. À appeler si `ready()`."""
    import numpy as np
    try:
        got = NATIVE.fao_cut_rows(steps, start, limit, prev, top, tol)
    except (TypeError, ValueError, IndexError):
        return None
    return None if got is None else (got[0], np.frombuffer(got[1]).reshape(-1, 6))


def rapid_probe(tool, body: float, di, dj, lo, tip_r: float, res: float, no_matter: float, cut_eps: float):
    """Le pied de l'outil (`rapid_check._Probe`) pour le moteur natif, ou None. `body` : rayon du corps."""
    if NATIVE is None:
        return None
    if tool.kind == 'boule':
        shape = (1, body, body, 0.0, [], [])
    elif tool.kind == 'conique' and 0 < tool.angle < 180:
        shape = (2, body, tool.tip / 2, math.tan(math.radians(tool.angle) / 2), [], [])
    elif tool.kind == 'profil' and getattr(tool, 'profile', None):
        from .advanced import profile_table
        H, R = profile_table(tool)
        shape = (3, body, 0.0, 0.0, H.tolist(), R.tolist())
    else:
        shape = (0, body, 0.0, 0.0, [], [])
    try:
        return NATIVE.RapidProbe(di.tolist(), dj.tolist(), lo.tolist(), shape, tip_r, res, no_matter, cut_eps)
    except (TypeError, ValueError, OverflowError):
        return None


def rapid_gaps(probe, H, H0, P, x0: float, y0: float, need: float, peak: float):
    """`rapid_check._Probe.gaps` : (écarts, hauts, vierges), ou None — à faire par le code Python."""
    import numpy as np
    try:
        got = probe.gaps(H, H0, P, x0, y0, need, peak)
    except (TypeError, ValueError, BufferError):
        return None
    if got is None:
        return None
    return np.frombuffer(got[0]), np.frombuffer(got[1]), np.frombuffer(got[2], dtype=bool)
