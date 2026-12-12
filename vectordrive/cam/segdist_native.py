"""Contrôle du programme relu par le moteur natif (`vdpathops`, Rust, module `segdist`) : les points pris le long
des mouvements de coupe (`postcheck.samples`) et le plus grand écart de ces points aux segments de l'autre tracé
(`postcheck.deviation`). Les points sont les mêmes au bit près ; l'écart de chaque point est calculé par les mêmes
opérations que numpy, dans le même ordre, sur les segments à moins de `r` en XY — trouvés par une grille de cases au
lieu de l'arbre de shapely, sans tableau de tous les couples point-segment (ce qui faisait le temps et la mémoire du
contrôle sur les parcours serrés). Seule différence possible : un segment à `r` exactement, au dernier bit, d'un
point déjà loin de tout le reste (contrôle déjà en défaut).

Repli : le code Python d'origine, tel quel, quand le moteur natif manque, est d'une version sans ces fonctions
(`SEGDIST_API`), reçoit autre chose que des tableaux float64 (n, 3) ou une valeur non finie, ou si la variable
d'environnement VECTORDRIVE_CONTROLE_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import os

import numpy as np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions de distance attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_CONTROLE_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'SEGDIST_API', 0) >= API and not FORCE_PYTHON else None


def _rows(*arrays):
    """Les tableaux float64 (n, 3) contigus que lit le moteur, ou None : entrée pour le code Python."""
    out = []
    for a in arrays:
        if type(a) is not np.ndarray or a.dtype != np.float64 or a.ndim != 2 or a.shape[1] != 3:
            return None
        out.append(np.ascontiguousarray(a))
    return out


def samples(A, B, step, max_points):
    """`postcheck.samples` par le moteur natif : les points (n, 3), ou None — à faire par le code Python."""
    nat, rows = NATIVE, _rows(A, B)
    if nat is None or rows is None or len(A) != len(B) or not isinstance(step, (float, int)) \
            or type(max_points) is not int or max_points < 1:
        return None
    try:
        raw = nat.segdist_samples(rows[0], rows[1], float(step), max_points)
    except (TypeError, ValueError, BufferError, OverflowError):
        return None
    return None if raw is None else np.frombuffer(raw, dtype=np.float64).reshape(-1, 3).copy()


def deviation(P, A, B, r):
    """`postcheck.deviation` par le moteur natif : (plus grand écart, point le plus loin), ou None — à faire par
    le code Python."""
    nat, rows = NATIVE, _rows(P, A, B)
    if nat is None or rows is None or not len(P) or not len(A) or len(A) != len(B) \
            or not isinstance(r, (float, int)):
        return None
    try:
        out = nat.segdist_deviation(rows[0], rows[1], rows[2], float(r))
    except (TypeError, ValueError, BufferError, OverflowError):
        return None
    return None if out is None else (out[0], P[out[1]])
