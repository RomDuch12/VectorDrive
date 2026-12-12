"""Round rcircle (12/12) : `Conic.circle_params` ne prend plus un arc d'ellipse (ou une conique isocèle de poids
quelconque) pour un arc de cercle ; les vrais arcs de cercle restent reconnus, avec les mêmes paramètres."""
import math
import random
import unittest

from vectordrive.core import geom
from vectordrive.core.geom import Affine, Conic, arc_conics


def numeric_length(s, n=20000):
    pts = [s.point(i / n) for i in range(n + 1)]
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


class EllipseNotCircle(unittest.TestCase):

    def test_symmetric_ellipse_arc(self):
        """Arc d'ellipse 3 × 2 de -45° à 45° : triangle de contrôle isocèle, pas un cercle."""
        for rx, ry in ((3, 2), (2, 3), (10, 9.9), (1, 1.01)):
            for start, sweep in ((-45, 90), (45, 90), (-30, 60), (135, 90)):
                for s in arc_conics((5, -7), rx, ry, start, sweep):
                    p0, p1, p2 = s.p0, s.p1, s.p2
                    self.assertAlmostEqual(math.dist(p0, p1), math.dist(p2, p1), places=9)   # isocèle
                    self.assertIsNone(s.circle_params(), (rx, ry, start, sweep))

    def test_isosceles_any_weight(self):
        """Triangle isocèle (1,0) (1,1) (0,1) : seul w = cos 45° donne le quart de cercle de rayon 1."""
        for w in (0.1, 0.5, 0.7, 0.71, 0.9, 0.99):
            self.assertIsNone(Conic((1, 0), (1, 1), (0, 1), w).circle_params(), w)
        c, r, a0, sweep = Conic((1, 0), (1, 1), (0, 1), math.cos(math.pi / 4)).circle_params()
        self.assertAlmostEqual(c[0], 0, places=12)
        self.assertAlmostEqual(c[1], 0, places=12)
        self.assertAlmostEqual(r, 1, places=12)
        self.assertAlmostEqual(a0, 0, places=9)
        self.assertAlmostEqual(sweep, 90, places=9)

    def test_length_of_ellipse_arc(self):
        """La longueur d'un arc d'ellipse symétrique n'est plus celle d'un arc de cercle inventé."""
        s = arc_conics((0, 0), 3, 2, -45, 90)[0]
        self.assertAlmostEqual(s.length(), numeric_length(s), places=5)

    def test_dxf_bulge(self):
        """L'export DXF n'écrit plus un arc d'ellipse comme un arc de cercle (bulge)."""
        from vectordrive.io import dxf
        self.assertIsNone(dxf._bulge_of(arc_conics((0, 0), 3, 2, -45, 90)[0]))
        b = dxf._bulge_of(arc_conics((0, 0), 3, 3, -45, 90)[0])
        self.assertAlmostEqual(b, math.tan(math.radians(90) / 4), places=12)

    def test_stretched_circle(self):
        """Cercle étiré le long d'un axe de symétrie de ses quarts : plus un cercle ; tourné ou agrandi : si."""
        for s in arc_conics((0, 0), 1, 1, -45, 360):
            self.assertIsNone(s.transformed(Affine.scaling(1.5, 1)).circle_params())
            t = s.transformed(Affine.translation(3, 4) @ Affine.rotation(33) @ Affine.scaling(2.5, 2.5))
            c, r, _, sweep = t.circle_params()
            self.assertAlmostEqual(r, 2.5, places=9)
            self.assertAlmostEqual(c[0], 3, places=9)
            self.assertAlmostEqual(c[1], 4, places=9)
            self.assertAlmostEqual(sweep, 90, places=9)


class CirclesKept(unittest.TestCase):

    def test_arcs_still_circles(self):
        """Arcs de cercle tirés au hasard (centres lointains, rayons de 0,005 à 5000, tous balayages, rotations,
        sens inversé, moitiés exactes) : toujours reconnus, mêmes centre, rayon et balayage."""
        rnd = random.Random(1330)
        n = 0
        for _ in range(400):
            cx, cy = rnd.uniform(-5000, 5000), rnd.uniform(-5000, 5000)
            r = 10 ** rnd.uniform(-2.3, 3.7)
            start, sweep = rnd.uniform(-360, 360), rnd.choice((-1, 1)) * rnd.uniform(0.5, 360)
            for s in arc_conics((cx, cy), r, r, start, sweep, rnd.uniform(0, 360)):
                part = abs(sweep) / math.ceil(abs(sweep) / 90.0 - 1e-9)
                for t in (s, s.reversed(), *s.split()):
                    got = t.circle_params()
                    self.assertIsNotNone(got, (cx, cy, r, start, sweep))
                    c, rr, _, sw = got
                    self.assertLess(math.dist(c, (cx, cy)), 1e-7 * max(1.0, r))
                    self.assertLess(abs(rr - r), 1e-7 * max(1.0, r))
                    n += 1
                self.assertAlmostEqual(abs(s.circle_params()[3]), part, places=6)
        self.assertGreater(n, 1000)

    def test_not_a_conic_arc(self):
        """Hors de 0 < w < 1 ou à corde nulle : toujours None."""
        self.assertIsNone(Conic((1, 0), (1, 1), (0, 1), 1.0).circle_params())
        self.assertIsNone(Conic((1, 0), (1, 1), (0, 1), 1.5).circle_params())
        self.assertIsNone(Conic((1, 0), (1, 1), (1, 0), 0.5).circle_params())
        self.assertTrue(hasattr(geom, 'arc_conics'))


if __name__ == '__main__':
    unittest.main()
