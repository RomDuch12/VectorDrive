"""Round rcircle2 (12/12) : `Conic.circle_params` tire le cercle de la courbe (p0, point milieu, p2), plus du poids.
Les arcs au poids arrondi (fichiers relus, poids saisi à 6 décimales) restent des arcs de cercle, avec le centre et le
rayon de la courbe ; les arcs d'ellipse restent refusés."""
import math
import random
import unittest

from vectordrive.core import biarc, geom, parallel
from vectordrive.core.geom import Conic, arc_conics


def noisy(s, rel):
    """Le même arc, poids décalé de `rel` en relatif (comme un poids arrondi dans un fichier)."""
    return Conic(s.p0, s.p1, s.p2, s.w * (1 + rel))


def deviation(s, c, r):
    return max(abs(math.dist(c, s.point(i / 64)) - r) for i in range(65))


class RoundedWeight(unittest.TestCase):

    def test_noisy_arcs_kept(self):
        """Poids décalé de 1e-7 à 2e-6 en relatif, petits balayages compris : toujours un arc, et le cercle rendu
        est celui de la courbe (écart de la courbe à ce cercle sous la tolérance de forme)."""
        rnd = random.Random(1331)
        for _ in range(300):
            r = 10 ** rnd.uniform(-1, 2.5)
            sweep = rnd.choice((rnd.uniform(5, 30), rnd.uniform(30, 90)))
            s = arc_conics((rnd.uniform(-300, 300), rnd.uniform(-300, 300)), r, r, rnd.uniform(0, 360), sweep)[0]
            for rel in (1e-7, -1e-7, 1e-6, -1e-6, 2e-6):
                t = noisy(s, rel)
                got = t.circle_params()
                self.assertIsNotNone(got, (r, sweep, rel))
                c, rr, a0, sw = got
                self.assertLess(deviation(t, c, rr), geom.ARC_SHAPE_TOL * max(1.0, rr))
                self.assertAlmostEqual(math.degrees(math.atan2(t.p0[1] - c[1], t.p0[0] - c[0])), a0, places=6)

    def test_six_decimals(self):
        """Quart de cercle de rayon 1, poids saisi à 6 décimales : un cercle de centre (0, 0), de 90°."""
        c, r, a0, sweep = Conic((1, 0), (1, 1), (0, 1), 0.707107).circle_params()
        self.assertLess(math.dist(c, (0, 0)), 1e-6)
        self.assertAlmostEqual(r, 1, places=6)
        self.assertAlmostEqual(sweep, 90, places=4)

    def test_callers_keep_arcs(self):
        """Un arc au poids arrondi : un seul arc en biarcs, décalage exact (une conique), bulge DXF."""
        from vectordrive.io import dxf
        s = noisy(arc_conics((9, -13), 8.5, 8.5, 20, 35)[0], 3e-6)
        self.assertIsNotNone(dxf._bulge_of(s))
        self.assertEqual(len(biarc.segment_to_arcs(s, 0.01)), 1)
        off = parallel.offset_segment(s, 1.0)
        self.assertEqual([type(o).__name__ for o in off], ['Conic'])

    def test_sweep_from_shape(self):
        """Le balayage est celui de la courbe : petit arc au poids décalé, balayage juste à 1e-6 degré près."""
        s = arc_conics((0, 0), 20, 20, 0, 12)[0]
        for rel in (1e-6, -1e-6):
            c, r, a0, sweep = noisy(s, rel).circle_params()
            e = noisy(s, rel).p2
            self.assertAlmostEqual(sweep, math.degrees(math.atan2(e[1] - c[1], e[0] - c[0])) - a0, places=6)


class EllipsesStillRefused(unittest.TestCase):

    def test_ellipses(self):
        for rx, ry in ((3, 2), (2, 3), (10, 9.9), (1, 1.01), (100, 101)):
            for start, sweep in ((-45, 90), (45, 90), (-30, 60), (135, 90)):
                for s in arc_conics((5, -7), rx, ry, start, sweep):
                    self.assertIsNone(s.circle_params(), (rx, ry, start, sweep))

    def test_weights(self):
        for w in (0.1, 0.5, 0.7, 0.71, 0.9, 0.99):
            self.assertIsNone(Conic((1, 0), (1, 1), (0, 1), w).circle_params(), w)

    def test_endpoints_checked(self):
        """Petit arc (r = 4) dont p2 a glissé de 8e-8 mm : triangle isocèle à 1e-7 près, mais bouts hors du cercle
        de la courbe : refusé, comme avant."""
        s = Conic((3.939231012048832, 0.6945927106677213), (3.936806416248868, 0.7083432767479769),
                  (3.9342858690867644, 0.7220766597378886), 0.9999939076577904)
        self.assertIsNone(s.circle_params())

    def test_flat_arcs_capped(self):
        """Arcs plats de grand rayon : l'écart admis est plafonné à 1 µm (ARC_SHAPE_MAX)."""
        self.assertIsNone(Conic((0, 0), (470.8, 174.6), (941.6, 0), 0.012276).circle_params())
        self.assertIsNone(arc_conics((0, 0), 300, 30, 70, 40)[0].circle_params())
        self.assertIsNone(arc_conics((0, 0), 2000, 300, 70, 40)[0].circle_params())
        s = arc_conics((0, 0), 5000, 5000, 70, 40)[0]                          # un vrai grand arc : gardé
        self.assertIsNotNone(noisy(s, 1e-7).circle_params())
        self.assertEqual(geom.ARC_SHAPE_MAX, 1e-3)

    def test_true_arc_implies_circle(self):
        """La mesure 3D, plus stricte : tout ce qu'elle tient pour un arc en est un pour circle_params."""
        from vectordrive.ui.measure3d_mode import true_arc
        rnd = random.Random(7)
        for _ in range(300):
            r = 10 ** rnd.uniform(-1, 2)
            ry = r * rnd.choice((1, 1, rnd.uniform(0.5, 1.5)))
            for s in arc_conics((rnd.uniform(-50, 50), rnd.uniform(-50, 50)), r, ry, rnd.uniform(-180, 180),
                                rnd.uniform(5, 90)):
                for t in (s, noisy(s, 1e-6)):
                    if true_arc(t) is not None:
                        self.assertIsNotNone(t.circle_params())

    def test_exact_arcs(self):
        """Arcs exacts : mêmes centre, rayon et balayage qu'avant, à 1e-9 près en relatif."""
        rnd = random.Random(5)
        for _ in range(300):
            cx, cy, r = rnd.uniform(-5000, 5000), rnd.uniform(-5000, 5000), 10 ** rnd.uniform(-2, 3.5)
            sweep = rnd.choice((-1, 1)) * rnd.uniform(0.5, 360)
            n = math.ceil(abs(sweep) / 90.0 - 1e-9)
            for s in arc_conics((cx, cy), r, r, rnd.uniform(0, 360), sweep):
                c, rr, _, sw = s.circle_params()
                self.assertLess(math.dist(c, (cx, cy)), 1e-8 * max(1.0, r))
                self.assertLess(abs(rr - r), 1e-8 * max(1.0, r))
                self.assertAlmostEqual(sw, sweep / n, places=6)


if __name__ == '__main__':
    unittest.main()
