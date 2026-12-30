"""Round 1527 — booléens contrôlés, contours qui se croisent, bandes le long d'une ligne repliée, petites formes gardées au
décalage, objets vides dans Répartir et Même taille, Repères sans plaque, « Pièce du dessin » à des milliers de contours."""
import math
import os
import random
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import shapely
from shapely.geometry import LineString

import tests  # noqa: F401 — réglages isolés
from outils import fuzz_cam as F
from vectordrive.core import combine, eraser, geom, pathops, stepdraw
from vectordrive.core.document import Document, Shape
from vectordrive.core.geom import Path


def gap(a, b) -> float:
    """Surface de l'écart, sans les lamelles de 0,02 mm de part et d'autre du bord."""
    return shapely.make_valid(a).symmetric_difference(b).buffer(-0.02).area


def folded(rnd, r):
    size = r * rnd.choice((0.1, 0.3, 1.0, 3.0))
    p = [(size * rnd.random(), size * rnd.random()) for _k in range(rnd.randint(3, 30))]
    return LineString(p + p[::-1] if rnd.random() < 0.5 else p + p[:1])


class TestRegions(unittest.TestCase):
    #: dessins au hasard que le moteur rendait faux (balayage, puis recollage des courbes)
    SEEDS = (7001846, 7004612, 8006232, 6006059, 7005526, 7003791, 6003265, 8004465, 8004199, 8002532, 9101292, 9102818)

    def test_normalize(self):
        for s in self.SEEDS:
            path = F.drawing(random.Random(s))
            true = F.parity(path)
            self.assertLess(gap(pathops._to_shapely(pathops.normalize(path)), true), 0.01, s)
            self.assertAlmostEqual(pathops.area(path), true.area, delta=2e-3 * true.area, msg=s)

    def test_boolean(self):
        for k in range(25):
            rnd = random.Random(300 + k)
            a, b = F.drawing(rnd), F.drawing(rnd)
            ta, tb = F.parity(a), F.parity(b)
            for op, true in (('union', ta | tb), ('difference', ta - tb), ('intersect', ta & tb)):
                self.assertLess(gap(pathops._to_shapely(pathops.boolean(a, b, op)), true), 0.05, (k, op))

    def test_self_crossing_contour(self):
        star = [(math.cos(math.radians(90 + 144 * k)) * 10, math.sin(math.radians(90 + 144 * k)) * 10) for k in range(5)]
        for path in [Path([geom.polyline(star, closed=True)])] + [F.drawing(random.Random(s)) for s in range(60)]:
            self.assertLess(gap(pathops._to_shapely(path), F.parity(path)), 0.01)


class TestBands(unittest.TestCase):
    def test_folded_line(self):
        rnd = random.Random(4)
        lost = 0
        for _k in range(120):
            r = rnd.choice((0.5, 1.0, 3.0))
            line = folded(rnd, r)
            p = list(line.coords)
            true = shapely.union_all([LineString(ab).buffer(r, quad_segs=16) for ab in zip(p, p[1:]) if ab[0] != ab[1]])
            for got in (pathops.wide_line(line, r), pathops.bands([line], r)[0]):
                self.assertLess(got.symmetric_difference(true).area, 0.02 * true.area)
            lost += line.buffer(r, quad_segs=16).area < 0.95 * true.area
        self.assertGreater(lost, 5)                      # GEOS, seul, se trompe encore : le contrôle sert

    def test_plain_lines_unchanged(self):
        lines = [LineString([(0, 0), (30, 4), (50, -9)]), LineString([(5, 5), (9, 60)])]
        for a, b in zip(pathops.bands(lines, 2.0), shapely.buffer(lines, 2.0, quad_segs=16)):
            self.assertEqual(a.wkb, b.wkb)

    def test_empty_and_dot(self):
        self.assertTrue(pathops.wide_line(LineString(), 1.0).is_empty)
        self.assertAlmostEqual(pathops.wide_line(LineString([(1, 1), (1, 1)]), 1.0).area, math.pi, delta=0.02)
        self.assertEqual(len(pathops.bands([], 1.0)), 0)

    def test_eraser_long_scribble(self):
        rnd = random.Random(1)
        pts = [(100 * rnd.random(), 100 * rnd.random()) for _k in range(400)]
        with mock.patch.object(shapely.LineString, 'buffer', side_effect=AssertionError('tampon de la ligne entière')):
            g = eraser.eraser_region(pts, 6.0)
        self.assertTrue(all(g.buffer(1e-6).covers(shapely.Point(p)) for p in pts[::20]))


class TestCam(unittest.TestCase):
    def test_random_jobs(self):
        for k in range(24):
            text, faults = F.run_case(14000100 + k, ('contour', 'poche', 'reste'))
            self.assertEqual(faults, [], (k, text))

    def test_trochoidal(self):
        with mock.patch.object(shapely, 'voronoi_polygons', side_effect=AssertionError('Voronoï de GEOS')):
            for k in (33000100, 33000103, 33000106):
                text, faults = F.run_case(k, ('trochoidal',))
                self.assertEqual(faults, [], (k, text))


class TestCrossedTraces(unittest.TestCase):
    def test_trochoidal_side_of_an_eight(self):
        from vectordrive.cam import model as M, strategies as S
        eight = geom.polyline([(-40, -20), (60, 30), (60, -30), (-40, 20)], closed=True)
        doc = Document()
        doc.add(Shape(path=Path([eight]), tool=1))
        tool = M.CamTool(name='f', diameter=2.0, step_down=1.0, cut_length=10.0)
        for side in ('gauche', 'droite'):
            op = M.Operation(kind='trochoidal', tool_id=tool.id, troch_geom='rainure', troch_side=side, depth=1.0)
            tp = S.compute(doc, M.CamSetup(tools=[tool], operations=[op]), op)
            low = [m.x for m in tp.moves if m.z < 0]
            self.assertGreater(min(low), -5.0, side)     # la boucle de gauche, annoncée non usinée, ne l'est pas
            self.assertTrue(any('se croise' in w for w in tp.warnings), side)

    def test_lasso_twice_around(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from vectordrive.ui.canvas import Canvas
        c = Canvas()
        c.doc = Document()
        c.doc.add(Shape(path=Path([geom.circle((0, 0), 3)]), tool=1))
        for turns in (1.0, 2.0):
            pts = [((20 + k / 20) * math.cos(k / 10), (20 + k / 20) * math.sin(k / 10)) for k in range(int(63 * turns))]
            self.assertEqual(len(c.lasso_items(pts)), 1, turns)

    def test_broken_coordinate(self):
        self.assertTrue(pathops.filled(shapely.Polygon([(0, 0), (math.nan, 1), (2, 2)])).is_empty)


class TestEmptyItems(unittest.TestCase):
    def setUp(self):
        self.items = [Shape(path=Path([geom.rect(20 * k * k, 0, 5 + k, 5, 0)])) for k in range(4)]
        self.items.insert(2, Shape(path=Path([])))

    def test_distribute(self):
        got = combine.distribute(self.items, 'x', 'centers')
        self.assertEqual(len(got), 5)
        self.assertIsNone(got[2].bbox())
        c = [(b[0] + b[2]) / 2 for b in (g.bbox() for i, g in enumerate(got) if i != 2)]
        self.assertAlmostEqual(c[1] - c[0], c[2] - c[1])

    def test_same_size(self):
        got = combine.same_size(self.items, 'w')
        self.assertEqual(len({round(g.bbox()[2] - g.bbox()[0], 6) for i, g in enumerate(got) if i != 2}), 1)


class TestStepDrawing(unittest.TestCase):
    def test_nesting(self):
        plate = geom.rect(0, 0, 400, 400, 0)
        cs = [plate] + [geom.circle((10 + 20 * i, 10 + 20 * j), r) for i in range(19) for j in range(19) for r in (6, 3)]
        lps, _left = stepdraw.loops(Path(cs))
        nest = stepdraw.nesting(lps)
        self.assertEqual(sorted(d for d, _p in nest), [0] + [1] * 361 + [2] * 361)
        for d, parent in nest:
            self.assertEqual(nest[parent][0] if parent is not None else -1, d - 1)


class TestGuidesWithoutPlate(unittest.TestCase):
    def test_opens(self):
        from PySide6.QtWidgets import QApplication, QDialog
        QApplication.instance() or QApplication([])
        from vectordrive.ui.main_window import MainWindow
        win = MainWindow()
        try:
            win.canvas.doc = Document()
            win.canvas.doc.plate = None
            with mock.patch.object(QDialog, 'exec', return_value=0):
                win.guides_dialog()
        finally:
            win.close()


if __name__ == '__main__':
    unittest.main()
