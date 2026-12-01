"""Round relief4 : relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement entre fraise
précédente et logo ») — le cône d'une gamme reprend le fond laissé par l'outil d'avant dans les angles (entre lui et
les formes), la reprise des restes ne sort pas de la bande de l'outil d'avant."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, MultiLineString, Point, box  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

from vectordrive.cam import gamme, model as M, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant (round 1212) : '
FRAME = (0, 0, 100, 60)
DEPTH = 0.5
TAN = math.tan(math.radians(30))                 # cône à 60°
WALL = DEPTH * TAN                               # au fond, le flanc du cône s'arrête à cette distance des formes
RING = (FRAME, (30, 15, 40, 30), (35, 20, 30, 20))                       # un O : son intérieur, 30 × 20, à usiner
CORNERS = (((35, 20), (1, 1)), ((65, 20), (-1, 1)), ((35, 40), (1, -1)), ((65, 40), (-1, -1)))   # angles du trou
NEAR = (FRAME, (40, 1.5, 20, 20))                                         # une forme à 1,5 mm du cadre


def scene(rects):
    d = Document()
    d.plate = None
    for x, y, w, h in rects:
        d.add(Shape(path=geom.Path([geom.rect(x, y, w, h)]), tool=1))
    return d


def edges_of(rects):
    return MultiLineString([list(box(x, y, x + w, y + h).exterior.coords) for x, y, w, h in rects[1:]])


def cone(tip=0.2):
    return M.CamTool(name=f'V60-{tip:g}', kind='conique', angle=60.0, tip=tip, diameter=6.0)


def mill(d=2.0):
    return M.CamTool(name=f'F{d:g}', kind='fraise', diameter=d)


def gamme_ops(tools, rects):
    d = scene(rects)
    setup = M.setup_of(d)
    setup.tools = list(tools)
    steps = [gamme.Step(t.id, 'contournage' if i else 'balayage') for i, t in enumerate(tools)]
    setup.operations = gamme.build(setup, steps, DEPTH, skip_frame=True, relief_band=True)
    return d, setup


def cuts(tp, at=None):
    """Les traits en avance, à plat (x, y) ; `at` : seulement ceux à cette cote."""
    out, prev = [], None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid' and (m.x, m.y) != prev[:2] and \
                (at is None or (abs(m.z - at) < 1e-6 and abs(prev[2] - at) < 1e-6)):
            out.append(LineString([prev[:2], (m.x, m.y)]))
        prev = (m.x, m.y, m.z)
    return out


def levels(tp):
    return sorted({round(m.z, 6) for m in tp.moves if m.kind != 'rapid' and m.z < -1e-6})


def corridor(tp, y):
    """Les points des traits dans le couloir sous la forme (42 ≤ x ≤ 58, sous y), traits découpés (relief5)."""
    zone = box(42, -1, 58, y)
    return [Point(c) for s in cuts(tp) if s.intersects(zone) for c in s.intersection(zone).coords]


def bottom(d, setup):
    """Ce que toute la gamme coupe au fond : les traits à la cote du fond, élargis du rayon qui coupe au fond (fraise :
    son rayon ; cône : sa demi-pointe). Rend (zone coupée, {opération : parcours})."""
    done, tps = [], {}
    for op in setup.operations:
        tool = setup.tool(op.tool_id)
        tp = S.compute(d, setup, op)
        tps[op.id] = tp
        rad = tool.tip / 2 if gamme.is_cone(tool) else tool.diameter / 2
        done += [s.buffer(rad, quad_segs=32) for s in cuts(tp, -DEPTH)]
    return unary_union(done), tps


def left_in_corners(d, setup, size=1.5) -> float:
    """La matière laissée au fond (mm²) dans les angles du trou du O, au-delà du flanc du cône."""
    cover, _tps = bottom(d, setup)
    wall = edges_of(RING).buffer(WALL + 0.02, quad_segs=32)
    left = 0.0
    for (x, y), (sx, sy) in CORNERS:
        zone = box(min(x, x + sx * size), min(y, y + sy * size), max(x, x + sx * size), max(y, y + sy * size))
        left += zone.difference(wall).difference(cover.buffer(0.01)).area
    return left


class ConeCorners(unittest.TestCase):
    """Le cône passe entre l'outil d'avant et les formes : les angles rentrants repris au fond."""

    def test_mill_then_cone(self):
        d, setup = gamme_ops([mill(2.0), cone()], RING)
        self.assertLess(left_in_corners(d, setup), 1e-3, BEFORE + 'une pointe dans chaque angle')
        tp = S.compute(d, setup, setup.operations[1])
        self.assertAlmostEqual(levels(tp)[0], -DEPTH, 6)
        far = max(edges_of(RING).distance(Point(c)) for s in cuts(tp) for c in s.coords)
        self.assertLess(far, 1.0 + WALL + 0.02)                            # au plus, le centre de la fraise

    def test_three_tools(self):
        d, setup = gamme_ops([mill(2.0), mill(0.5), cone()], RING)
        self.assertLess(left_in_corners(d, setup), 1e-3)
        self.assertAlmostEqual(levels(S.compute(d, setup, setup.operations[2]))[0], -DEPTH, 6)
        near = (FRAME, (40, 2.5, 20, 20))                                  # à 2,5 mm du cadre : Ø 2 n'y entre pas
        d, setup = gamme_ops([mill(2.0), mill(0.5), cone()], near)
        tp = S.compute(d, setup, setup.operations[1])
        pts = corridor(tp, 2.5)                                            # sous la forme, où Ø 2 n'est pas passée
        self.assertTrue(pts)
        self.assertLess(max(edges_of(near).distance(p) for p in pts), 1.0 - 0.25 + WALL + 0.02,
                        BEFORE + 'la reprise jusqu’au cadre')

    def test_cone_after_cone(self):
        d, setup = gamme_ops([mill(3.0), cone(1.0), cone(0.2)], RING)
        self.assertLess(left_in_corners(d, setup, 2.0), 1e-3, BEFORE + 'une pointe dans chaque angle')
        tp = S.compute(d, setup, setup.operations[2])
        self.assertAlmostEqual(levels(tp)[0], -DEPTH, 6)

    def test_nothing_between_the_passages(self):
        """Le fond repris reste au contact des formes : rien au milieu du trou, rien entre le O et le cadre."""
        d, setup = gamme_ops([mill(2.0), cone()], RING)
        _cover, tps = bottom(d, setup)
        tp = tps[setup.operations[1].id]
        self.assertFalse([s for s in cuts(tp) if s.intersects(box(40, 25, 60, 35))])
        self.assertFalse([s for s in cuts(tp) if s.intersects(box(5, 5, 25, 55))])
        self.assertLess(left_in_corners(d, setup), 1e-3, BEFORE + 'une pointe dans chaque angle')


class RestBand(unittest.TestCase):
    """La reprise ne sort pas de la bande de l'outil d'avant (forme à 1,5 mm du cadre)."""

    def test_rest_does_not_reach_the_frame(self):
        d, setup = gamme_ops([mill(2.0), mill(0.5)], NEAR)
        rest = setup.operations[1]
        self.assertEqual(rest.kind, 'reste')
        tp = S.compute(d, setup, rest)
        edges = edges_of(NEAR)
        pts = corridor(tp, 1.5)                                            # sous la forme, où Ø 2 n'est pas passée
        self.assertTrue(pts)                                               # l'interstice, que Ø 2 laisse, repris
        far = max(edges.distance(p) for p in pts)
        self.assertLess(far, 1.0 - 0.25 + 0.02, BEFORE + 'jusqu’au cadre')   # le bord de l'outil : à R au plus
        self.assertGreater(min(p.y for p in pts), 1.5 - 0.75 - 0.02)


if __name__ == '__main__':
    unittest.main()
