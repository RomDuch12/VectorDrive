"""Empreinte de l'outil dans la carte des hauteurs par le moteur natif (`vdpathops`, Rust, module `stamp`) : la
simulation (`simulate._stamp_segment`, `_stamp_batch`, longs segments en attente de `_flush`), « seulement le reste »
et les finitions liées (`linkprev.remaining_only`) et le contrôle des rapides (par `simulate`). Même calcul que le
code numpy, cellule par cellule et dans le même ordre d'opérations : cartes identiques au bit près, sans le coût fixe
d'une quinzaine d'appels numpy par segment (45 µs) ni les cellules loin d'un long segment ; les gros paquets de
segments sont partagés entre les cœurs (bandes de lignes, tuiles), chaque cellule voyant la même suite de minimums.

Repli : le code numpy d'origine, tel quel, quand le moteur natif manque, est d'une version sans ces fonctions
(`STAMP_API`), ne sait pas lire la carte (ni float64 ni float32), ou si la variable d'environnement
VECTORDRIVE_TAMPON_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import math
import os

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions d'empreinte attendue du moteur natif
API = 1
#: forcer le calcul numpy (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_TAMPON_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli numpy (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'STAMP_API', 0) >= API and not FORCE_PYTHON else None

#: modes du noyau : segment seul (`_stamp_segment`), lot (`_stamp_batch`)
SEGMENT, BATCH = 0, 1

_TOOLS: dict = {}


def tool_of(tool):
    """L'outil du moteur natif : le profil de `advanced.tool_profile` (plat, boule, cône, outil profilé), gardé
    par ce qui le définit (sorte, rayon du corps — `advanced._body` —, pointe, angle, profil)."""
    kind = tool.kind
    f = getattr(tool, 'body_diameter', None)
    body = f() if callable(f) else tool.diameter
    prof = getattr(tool, 'profile', None) if kind == 'profil' else None
    key = (kind, body, getattr(tool, 'tip', 0.0), getattr(tool, 'angle', 0.0), repr(prof) if prof else None)
    nt = _TOOLS.get(key)
    if nt is None:
        if len(_TOOLS) > 64:
            _TOOLS.clear()
        nt = _TOOLS[key] = _make(tool, kind, body / 2)
    return nt


def reach_of(reach):
    """`simulate.cut_radius_of` pour le moteur natif (`TileMap.keeps`), ou None : moteur d'avant ces questions."""
    table = getattr(reach, 'table', None)
    return NATIVE.StampReach(*table) if table and hasattr(NATIVE, 'StampReach') else None


def _make(tool, kind: str, r: float):
    """Les cotes du profil, calculées comme dans `tool_profile` (mêmes opérations Python)."""
    if kind == 'boule':
        return NATIVE.StampTool(1, r, r)
    if kind == 'conique' and 0 < tool.angle < 180:
        return NATIVE.StampTool(2, r, tool.tip / 2, math.tan(math.radians(tool.angle) / 2))
    if kind == 'profil' and getattr(tool, 'profile', None):
        from .advanced import profile_table
        H, R = profile_table(tool)
        return NATIVE.StampTool(3, r, 0.0, 0.0, H.tolist(), R.tolist())
    return NATIVE.StampTool(0, r)


def stamp_segment(H, a, b, tool, r: float, x0: float, y0: float, res: float, top: float) -> bool:
    """`simulate._stamp_segment` par le moteur natif ; False : carte illisible pour lui (le code numpy la prend)."""
    try:
        NATIVE.stamp_segment(H, a[0], a[1], a[2], b[0], b[1], b[2], r, tool_of(tool), x0, y0, res, top, SEGMENT)
    except (TypeError, BufferError):
        return False
    return True


def stamp_many(H, segs, tool, r, x0: float, y0: float, res: float, mode: int = BATCH) -> bool:
    """Des segments d'un coup par le moteur natif : (K, 6) au rayon r ou (K, 7) au rayon de chacun ; mode `BATCH`
    comme `simulate._stamp_batch`, `SEGMENT` comme `_stamp_segment` pour chacun. False : à faire en numpy."""
    import numpy as np
    S = np.asarray(segs, dtype=float)
    if S.ndim != 2 or S.shape[1] not in (6, 7) or not len(S):
        return False
    if S.shape[1] == 6:
        S = np.column_stack([S, np.broadcast_to(np.asarray(r, dtype=float), (len(S),))])
    try:
        NATIVE.stamp_many(H, np.ascontiguousarray(S), tool_of(tool), x0, y0, res, None, mode)
    except (TypeError, BufferError):
        return False
    return True
