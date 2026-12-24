"""Retouches de parcours : inverser, translater."""
from __future__ import annotations

import copy

from .model import Move, Toolpath, keep_pass


#: avertissement d'un parcours inversé dont le premier passage prend toute la profondeur
FULL_DEPTH = ('parcours inversé : ses passes se font du fond vers le haut, la première prend toute la profondeur — à '
              'garder pour une seule passe, ou une matière déjà ébauchée')


def reversed_toolpath(tp: Toolpath) -> Toolpath:
    """Même trajet parcouru à l'envers : chaque mouvement mène au point
    d'où partait le suivant ; un arc garde son centre et change de sens. La remontée rapide devient une descente : à
    l'avance de plongée depuis la hauteur d'approche. Des perçages : les trous dans l'autre ordre, chacun percé comme
    avant. Les cycles machine d'une forme entière, qui ignorent le sens, laissent la place aux mouvements.
    Toujours le parcours entier, d'avant ses liaisons basses et sa reprise d'usinage (`strategies.apply_faced_all` les
    refait ensuite) : gardés dans leur sens d'origine, ils revenaient dans le programme à la place du montré."""
    from . import restart
    from .strategies import LOW_NOTES, _restored_moves, without_shape_cycles
    out = copy.copy(tp)
    out.uid = Toolpath('', '').uid                       # un autre parcours (une retouche à la main du programme est
    out.unfaced = out.uncut = None                       # périmée, la session le réécrit)
    out.warnings = [w for w in tp.warnings if w != FULL_DEPTH and not w.startswith((*LOW_NOTES, restart.NOTE))]
    ms, cycles = _restored_moves(tp)
    out.cycles = without_shape_cycles(cycles)[::-1]
    if len(ms) < 2:
        out.moves = list(ms)
        return out
    holes = _drilled_only(ms)
    if holes:
        out.moves = [m for h in reversed(holes) for m in h]
        return out
    flip = {'arc_cw': 'arc_ccw', 'arc_ccw': 'arc_cw'}
    rev = [Move('rapid', ms[-1].x, ms[-1].y, ms[-1].z)]
    for k in range(len(ms) - 1, 0, -1):
        m, prev = ms[k], ms[k - 1]
        rev.append(Move(flip.get(m.kind, m.kind), prev.x, prev.y, prev.z, m.cx, m.cy, fin=m.fin))
    _reverse_passes(ms, rev)
    out.moves = _safe_descents(rev, ms)
    if _deepens(ms):
        out.warnings.append(FULL_DEPTH)
    return out


def rapid_into_cut(ms: list) -> bool:
    """Une descente rapide sous Z 0 d'où l'outil part en coupant : un parcours inversé d'avant le 24/12."""
    return any(b.kind == 'rapid' and b.z < min(a.z, 0.0) - 1e-9 and c.kind != 'rapid' and c.z >= b.z - 1e-9
               for a, b, c in zip(ms, ms[1:], ms[2:]))


def _drilled_only(ms: list) -> list:
    """[mouvements de chaque trou] d'un parcours qui ne fait que descendre et remonter en des points ; [] sinon."""
    out, prev = [], None
    for m in ms:
        moved = prev is None or abs(m.x - prev.x) > 1e-9 or abs(m.y - prev.y) > 1e-9
        if moved and m.kind != 'rapid':
            return []
        if moved:
            out.append([])
        out[-1].append(m)
        prev = m
    return out if any(m.kind != 'rapid' for m in ms) else []


def _safe_descents(rev: list, ms: list) -> list:
    """Le parcours inversé `rev` de `ms`, ses descentes rapides vers une coupe en deux : rapide jusqu'à la hauteur
    d'approche (la plus basse où `ms` descendait en rapide), puis à l'avance de plongée ; et ses remontées verticales,
    des plongées à l'origine, en rapide."""
    near = min((m.z for a, m in zip(ms, ms[1:]) if m.kind == 'rapid' and m.z < a.z - 1e-9), default=None)
    out = rev[:1]
    for k, m in enumerate(rev[1:], 1):
        a = out[-1]
        upright = abs(m.x - a.x) <= 1e-9 and abs(m.y - a.y) <= 1e-9
        ends = k + 1 == len(rev) or rev[k + 1].kind == 'rapid'
        if m.kind == 'rapid' and m.z < a.z - 1e-9 and not ends:
            if near is not None and upright and m.z < near - 1e-9 and near < a.z - 1e-9:
                out.append(Move('rapid', m.x, m.y, near))
                if getattr(m, 'passe', None) is not None:
                    out[-1].passe, m.passe = m.passe, None
            if near is None or m.z < near - 1e-9:
                m.kind = 'plunge'
        elif m.kind != 'rapid' and not m.is_arc and upright and m.z > a.z + 1e-9 and ends and \
                (near is None or m.z >= near - 1e-9):
            m.kind, m.fin = 'rapid', False
        out.append(m)
    return out


def _deepens(ms: list) -> bool:
    """Ce parcours descend-il de passe en passe (ou en rampe, en hélice) sans jamais remonter en coupant ?"""
    floors, prev, first = [], None, None
    for m in ms:
        if m.kind == 'rapid':
            first = None
        else:
            flat = prev is not None and (m.is_arc or abs(m.x - prev.x) > 1e-9 or abs(m.y - prev.y) > 1e-9)
            if first is not None and flat and m.z > prev.z + 1e-6:
                return False                             # un relief : pas de passes
            if flat:
                if first is None:
                    first = prev.z
                    floors.append(first)
                floors.append(m.z)
        prev = m
    return bool(floors) and floors[0] > min(floors) + 1e-6 and floors[-1] <= min(floors) + 1e-6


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
