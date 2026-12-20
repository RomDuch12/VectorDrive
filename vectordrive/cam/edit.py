"""Retouches de parcours : inverser, translater."""
from __future__ import annotations

import copy

from .model import Move, Toolpath, keep_pass


def reversed_toolpath(tp: Toolpath) -> Toolpath:
    """Même trajet parcouru à l'envers : chaque mouvement mène au point
    d'où partait le suivant ; un arc garde son centre et change de sens."""
    out = copy.copy(tp)
    out.warnings = list(tp.warnings)
    ms = tp.moves
    if len(ms) < 2:
        out.moves = list(ms)
        return out
    flip = {'arc_cw': 'arc_ccw', 'arc_ccw': 'arc_cw'}
    rev = [Move('rapid', ms[-1].x, ms[-1].y, ms[-1].z)]
    for k in range(len(ms) - 1, 0, -1):
        m, prev = ms[k], ms[k - 1]
        rev.append(Move(flip.get(m.kind, m.kind), prev.x, prev.y, prev.z, m.cx, m.cy, fin=m.fin))
    _reverse_passes(ms, rev)
    out.moves = rev
    return out


def _reverse_passes(ms: list, rev: list) -> None:
    """Passages laser marqués (`strategies.mark_pass`) d'un parcours inversé : chaque mouvement de `rev` mène au
    point d'un mouvement de `ms` (`rev[0]` : le dernier, `rev[j]` : `ms[-j - 1]`) et prend son passage ; le premier
    de chaque suite porte la marque — les passages dans l'ordre inverse, chacun à son Z."""
    if not any(getattr(m, 'passe', None) is not None for m in ms):
        return
    of, k = [], None
    for m in ms:                                         # le passage de chaque mouvement d'origine
        k = getattr(m, 'passe', None) if getattr(m, 'passe', None) is not None else k
        of.append(k)
    last = object()
    for j, m in enumerate(rev):
        k = of[len(ms) - 1 - j]
        if k is not None and k != last:
            m.passe = k
        last = k


def translated_toolpath(tp: Toolpath, dx: float, dy: float, dz: float = 0.0) -> Toolpath:
    out = copy.copy(tp)
    out.moves = [keep_pass(m, Move(m.kind, m.x + dx, m.y + dy, m.z + dz, m.cx + dx, m.cy + dy, fin=m.fin))
                 for m in tp.moves]
    return out
