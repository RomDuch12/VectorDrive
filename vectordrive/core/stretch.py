"""Étirer (comme ÉTIRER des logiciels de DAO) : les nœuds pris dans une
fenêtre se déplacent, les autres restent ; les segments entre les deux
s'allongent ou se raccourcissent.

Règles par segment : une extrémité bouge si elle est dans la fenêtre ; une
poignée de Bézier suit l'extrémité à laquelle elle est attachée ; le point
de contrôle d'un arc (conique) ne bouge que si les deux extrémités bougent
(l'arc reste un arc) — sinon l'arc devient une conique qui rejoint ses
nouveaux bouts.
"""
from __future__ import annotations

import math
import weakref
from dataclasses import replace

from . import geom_native as _GN
from .geom import Affine, Conic, Contour, Cubic, Line, Path, RunCubic


def _in(p, rect) -> bool:
    x0, y0, x1, y1 = rect
    return min(x0, x1) <= p[0] <= max(x0, x1) and min(y0, y1) <= p[1] <= max(y0, y1)


def stretch_contour(c: Contour, rect, dx: float, dy: float) -> tuple[Contour, int]:
    """Contour étiré, et le nombre de nœuds déplacés."""
    def mv(p):
        return (p[0] + dx, p[1] + dy)
    x0, x1 = min(rect[0], rect[2]), max(rect[0], rect[2])
    y0, y1 = min(rect[1], rect[3]), max(rect[1], rect[3])
    if not any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 or type(s) is RunCubic
               for s in c.segments for p in (s.start, s.end)):
        return Contour(list(c.segments), c.closed), 0    # aucun nœud pris : les mêmes segments (jamais modifiés)
    out, n = [], 0
    for s in c.segments:
        p, q = s.start, s.end
        a, b = x0 <= p[0] <= x1 and y0 <= p[1] <= y1, x0 <= q[0] <= x1 and y0 <= q[1] <= y1
        n += a
        if isinstance(s, Line):
            out.append(Line(mv(s.p0) if a else s.p0, mv(s.p1) if b else s.p1))
        elif isinstance(s, Cubic):
            out.append(Cubic(mv(s.p0) if a else s.p0, mv(s.p1) if a else s.p1,
                             mv(s.p2) if b else s.p2, mv(s.p3) if b else s.p3))
        elif isinstance(s, Conic):
            out.append(replace(s, p0=mv(s.p0) if a else s.p0, p1=mv(s.p1) if a and b else s.p1,
                               p2=mv(s.p2) if b else s.p2))
        else:
            out.append(s)
    if not c.closed and c.segments and _in(c.segments[-1].end, rect):
        n += 1
    return Contour(out, c.closed), n


def _whole(c: Contour, dx: float, dy: float) -> tuple[Contour, int] | None:
    """`stretch_contour` d'un contour dont tous les nœuds sont dans la fenêtre : il se déplace d'un bloc, par le moteur
    natif (les mêmes nombres) ; None : à faire segment par segment."""
    segs = c.segments
    if _GN.KIT is None or type(segs) is not list or not segs:
        return None
    got = _GN.KIT.transform(segs, 1.0, 0.0, 0.0, 1.0, dx, dy)
    return None if got is None else (Contour(got, c.closed), len(segs) + (not c.closed))


def stretch_path(path: Path, rect, dx: float, dy: float) -> tuple[Path, int]:
    """Tracé étiré (contours ouverts et fermés ; le tracé donné si aucun nœud n'est pris) ; nombre de nœuds déplacés.
    Déplacé d'un bloc, il dit d'où il vient (`_from`), comme après `Path.transformed`."""
    cs, n = [], 0
    box = path.bbox()                                    # (gardée avec le tracé)
    if box and (box[0] > max(rect[0], rect[2]) + 1e-6 or box[2] < min(rect[0], rect[2]) - 1e-6
                or box[1] > max(rect[1], rect[3]) + 1e-6 or box[3] < min(rect[1], rect[3]) - 1e-6):
        return path, 0                                   # loin de la fenêtre : rien à y chercher
    # tout entier dans la fenêtre, sans être juste au bord (tout le dessin étiré : presque tous les objets, 25/12)
    whole = (box and box[0] > min(rect[0], rect[2]) + 1e-6 and box[2] < max(rect[0], rect[2]) - 1e-6
             and box[1] > min(rect[1], rect[3]) + 1e-6 and box[3] < max(rect[1], rect[3]) - 1e-6
             and type(dx) is float and type(dy) is float and math.isfinite(dx) and math.isfinite(dy))
    for c in path.contours:
        got = _whole(c, dx, dy) if whole else None
        if got is None:
            whole, got = False, stretch_contour(c, rect, dx, dy)
        nc, k = got
        cs.append(nc)
        n += k
    out = Path(cs)
    if whole and n:
        out.__dict__['_from'] = (weakref.ref(path), Affine.translation(dx, dy), False)
    return out, n
