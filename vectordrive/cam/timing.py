"""Temps d'usinage estimé d'après les mouvements réels des parcours :
avance de coupe ou de plongée de l'opération (sinon de l'outil), rapides à
la vitesse de la machine, accélération en trapèze (pas d'arrêt entre deux
segments presque alignés : arcs aplatis, courbes), changements d'outil.

Une estimation — la machine a ses propres réglages d'anticipation — mais
fondée sur les distances et les avances effectives : utile au devis.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import post_native as _PN
from .model import Move, arc_length, arc_points, cut_op, fin_key, move_feed


@dataclass
class TimingSpec:
    rapid: float = 15000.0          # vitesse des rapides (mm/min)
    accel: float = 1000.0           # accélération (mm/s²)
    tool_change: float = 10.0       # changement d'outil (s)
    corner: float = 15.0            # écart de direction sans arrêt (°)


def run_time(length: float, speed: float, accel: float) -> float:
    """Temps (s) d'un trajet de `length` mm à `speed` mm/s, parti et arrivé
    à l'arrêt, accélération `accel` mm/s² (trapèze, ou triangle si court)."""
    if length <= 0 or speed <= 0:
        return 0.0
    if accel <= 0:
        return length / speed
    if length >= speed * speed / accel:
        return length / speed + speed / accel
    return 2.0 * math.sqrt(length / accel)


def _speeds(m, prev, op, tool, spec: TimingSpec) -> float:
    """Vitesse (mm/min) du mouvement m."""
    if m.kind == 'rapid':
        return spec.rapid
    plunge = m.kind == 'plunge' or (m.z < prev[2] - 1e-9 and math.hypot(m.x - prev[0], m.y - prev[1]) < 1e-6)
    feed = move_feed(m, op, tool) or 600.0           # cadre actif ; passe de finition : l'avance de finition
    if plunge:
        return (op.plunge if op is not None and op.plunge else 0.0) or \
            (tool.plunge if tool is not None and tool.plunge else 0.0) or feed
    return feed


def path_seconds(tp, setup, spec: TimingSpec | None = None) -> float:
    """Temps d'un parcours (s). (15/12 : 14,5 s pour 10 000 objets dans le fil de l'interface, refaite plus vite —
    les avances lues une fois par parcours, un segment droit sans liste de points — : le même temps, au bit près.)"""
    spec = spec or TimingSpec()
    op = cut_op(next((o for o in setup.operations if o.id == tp.op_id), None), (tp,))
    tool = setup.tool(tp.tool_id)
    total = 0.0
    run_len, run_speed, has_dir = 0.0, 0.0, False
    rx = ry = rz = 0.0                                   # la direction du trajet en cours
    cos_lim = math.cos(math.radians(spec.corner))
    accel, rapid = spec.accel, spec.rapid / 60.0
    feeds = getattr(tp, 'feeds', None)                 # programme lu : avances programmées (F)
    feeds = feeds if feeds and len(feeds) == len(tp.moves) else None
    got = _PN.seconds(tp.moves, _asker(tp.moves, op, tool, spec), feeds, accel, rapid, cos_lim)
    if got is not None:                                  # moteur natif : le même temps, au bit près
        return got
    speeds: dict = {}                                    # (finition, plongée) → mm/s : `_speeds`, lue une fois
    sqrt, hypot = math.sqrt, math.hypot
    px = py = pz = 0.0
    first = True
    for k, m in enumerate(tp.moves):
        x, y, z = m.x, m.y, m.z
        if first:
            px, py, pz, first = x, y, z, False
            continue
        kind = m.kind
        if feeds is not None and kind != 'rapid' and feeds[k] > 0:
            speed = feeds[k] / 60.0
        elif kind == 'rapid':
            speed = rapid
        else:
            plunge = kind == 'plunge' or (z < pz - 1e-9 and hypot(x - px, y - py) < 1e-6)
            key = (fin_key(m), plunge)
            speed = speeds.get(key)
            if speed is None:
                speed = speeds[key] = _speeds(m, (px, py, pz), op, tool, spec) / 60.0
        if (kind in _ARCS) if type(m) is Move else getattr(m, 'is_arc', False):
            pts = arc_points((px, py, pz), m, 0.05)
        else:
            pts = ((x, y, z),)
        ax, ay, az = px, py, pz
        for bx, by, bz in pts:
            dx, dy, dz = bx - ax, by - ay, bz - az
            ax, ay, az = bx, by, bz
            L = sqrt(dx ** 2 + dy ** 2 + dz ** 2)
            if L < 1e-9:
                continue
            ux, uy, uz = dx / L, dy / L, dz / L
            if has_dir and abs(speed - run_speed) < 1e-9 and ux * rx + uy * ry + uz * rz >= cos_lim:
                run_len += L
            else:
                total += run_time(run_len, run_speed, accel)
                run_len, run_speed = L, speed
            rx, ry, rz, has_dir = ux, uy, uz, True
        px, py, pz = x, y, z
    return total + run_time(run_len, run_speed, accel)


_ARCS = ('arc_cw', 'arc_ccw')                            # `Move.is_arc`


def _asker(moves, op, tool, spec: TimingSpec):
    """La vitesse (mm/min) du mouvement de rang k, pour le moteur natif : demandée une fois par sorte de coupe."""
    return lambda k: float(_speeds(moves[k], (moves[k - 1].x, moves[k - 1].y, moves[k - 1].z), op, tool, spec))


def cumulative(toolpaths, setup, spec: TimingSpec | None = None) -> list[float]:
    """Temps écoulé (s) à la fin de chaque mouvement, parcours à la suite
    (longueur ÷ vitesse, sans les accélérations : pour la lecture pas à pas)."""
    spec = spec or TimingSpec()
    out, t = [], 0.0
    for tp in toolpaths:
        op = cut_op(next((o for o in setup.operations if o.id == tp.op_id), None), (tp,))
        tool = setup.tool(tp.tool_id)
        feeds = getattr(tp, 'feeds', None)
        feeds = feeds if feeds and len(feeds) == len(tp.moves) else None
        got = _PN.cumulative(tp.moves, _asker(tp.moves, op, tool, spec), feeds, spec.rapid, t)
        if got is not None:                              # moteur natif : les mêmes temps, au bit près
            out += got
            t = got[-1] if got else t
            continue
        prev = None
        for k, m in enumerate(tp.moves):
            here = (m.x, m.y, m.z)
            if prev is not None:
                L = arc_length(prev, m) if getattr(m, 'is_arc', False) else math.dist(prev, here)
                if feeds is not None and m.kind != 'rapid' and feeds[k] > 0:
                    v = feeds[k]
                else:
                    v = _speeds(m, prev, op, tool, spec)
                t += L / max(v / 60.0, 1e-6)
            out.append(t)
            prev = here
    return out


def estimate(toolpaths, setup, spec: TimingSpec | None = None, seconds=None) -> dict:
    """{'paths': [(parcours, s)], 'changes': n, 'change_s': s, 'total': s}. `seconds` : la fonction qui rend le temps
    d'un parcours (d'office `path_seconds` ; le panneau FAO y met la sienne, qui garde le temps d'un parcours resté le
    même)."""
    spec = spec or TimingSpec()
    seconds = seconds or path_seconds
    paths = [(tp, seconds(tp, setup, spec)) for tp in toolpaths if tp.moves]
    changes, last = 0, None
    for tp, _s in paths:
        if tp.tool_id != last:
            changes += 1
            last = tp.tool_id
    change_s = changes * spec.tool_change
    return {'paths': paths, 'changes': changes, 'change_s': change_s,
            'total': sum(s for _tp, s in paths) + change_s}


def format_duration(seconds: float) -> str:
    s = int(round(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f'{h} h {m:02d} min'
    if m:
        return f'{m} min {s:02d} s'
    return f'{s} s'


def spec_from_settings(settings) -> TimingSpec:
    """Réglages F10 (FAO) ; à défaut, ceux d'un plugin (`defaults['timing']`)."""
    from ..plugins import REGISTRY
    plug = REGISTRY.defaults.get('timing', {})
    d = TimingSpec()

    def val(key, field, default):
        if settings is not None and settings.contains(key):
            try:
                return float(settings.value(key))
            except (TypeError, ValueError):
                return default
        return float(plug.get(field, default))
    return TimingSpec(rapid=val('fao/vitesse_rapide', 'rapid', d.rapid), accel=val('fao/acceleration', 'accel', d.accel),
                      tool_change=val('fao/changement_outil', 'tool_change', d.tool_change), corner=d.corner)
