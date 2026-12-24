"""Round « drust2 » (24/12) : une goutte (contour fermé d'une seule courbe) et un filet très fin disparaissaient des
décalages et des booléens ; un décalage dont un raccord droit coupait trop près du tracé passait le contrôle."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402  (réglages et dossiers isolés)

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.core import decal_native, geom as G, parallel, pathops  # noqa: E402

DROP = G.Contour([G.Cubic((0, 0), (20, 15), (-20, 15), (0, 0))], True)          # aire : 90 mm²
SQUARE = G.rect(50, 50, 10, 10)



def area(path):
    return pathops.area(path)


class TestDrop(unittest.TestCase):
    """Une seule Bézier qui revient à son départ."""

    def test_area_and_normalize(self):
        for c in (DROP, DROP.reversed()):
            self.assertAlmostEqual(area(G.Path([c])), 90.0, 6)
            self.assertAlmostEqual(area(pathops.normalize(G.Path([c]))), 90.0, 6)

    def test_offset(self):
        d = G.Path([DROP])
        poly = shapely.Polygon(np.asarray(DROP.flatten(0.0005))[:, :2])
        for v in (-0.5, -0.05, 0.05, 0.5, 8.0):
            want = poly.buffer(v, quad_segs=64).area
            got = [area(p) for p in parallel.offset_job(d, [v])[0]]
            self.assertEqual(len(got), 1, v)
            self.assertAlmostEqual(got[0], want, delta=0.01 * abs(v) * DROP.length() + 1e-3)

    def test_booleans(self):
        d, r = G.Path([DROP]), G.Path([G.rect(0, 5, 2, 2)])
        for op, want in (('union', 90.0), ('difference', 86.0), ('intersect', 4.0)):
            self.assertAlmostEqual(area(pathops.boolean(d, r, op)), want, 4, op)
        self.assertAlmostEqual(area(pathops.boolean(d, G.Path([SQUARE]), 'union')), 190.0, 4)

    def test_loop_of_a_crossing(self):
        """La boucle d'une courbe qui se croise : une seule courbe aussi, entre ses deux passages au croisement."""
        c = G.Contour([G.Cubic((0, 0), (20, 15), (-20, 15), (3, 0))], True)
        want = shapely.make_valid(shapely.Polygon(np.asarray(c.flatten(0.0002))[:, :2])).area
        p, far = G.Path([c]), G.Path([SQUARE])
        self.assertAlmostEqual(area(p), want, 2)
        self.assertAlmostEqual(area(pathops.normalize(p)), want, 2)
        self.assertAlmostEqual(area(pathops.boolean(p, far, 'union')), want + 100, 2)
        self.assertAlmostEqual(area(pathops.boolean(p, far, 'difference')), want, 2)

    def test_point_stays_a_point(self):
        p = G.Path([G.Contour([G.Cubic((1, 1), (1, 1), (1, 1), (1, 1))], True)])
        self.assertEqual(area(pathops.outline_stroke(p, 2.0)), 0.0)


class TestThin(unittest.TestCase):
    """Un contour fermé épais de 2 à 10 µm à côté d'une autre forme."""

    def test_kept_beside_another(self):
        big = G.Path([SQUARE])
        for w in (0.002, 0.005, 0.01):
            for d in (0.05, 1.0, 3.0):
                thin = G.rect(5, 0, 10, w)
                alone = area(parallel.offset_checked(G.Path([thin]), d)[0])
                self.assertAlmostEqual(alone, 20 * d + math.pi * d * d + 10 * w + 2 * d * w, delta=0.02 * d * d + 1e-3)
                both = area(parallel.offset_checked(G.Path([thin, SQUARE]), d)[0])
                self.assertAlmostEqual(both, alone + area(parallel.offset_checked(big, d)[0]), delta=0.02 * d * d + 1e-3)

    def test_others_untouched(self):
        p = G.Path([SQUARE, G.rect(0, 0, 8, 1), G.rect(20, 0, 8, 0.05)])
        self.assertEqual(pathops._thin(p.contours), [])


class TestMisses(unittest.TestCase):
    """Un côté droit du résultat passe trop près du tracé, ses deux bouts étant justes."""
    PATH = G.Path([G.polyline([(-0.5, 0.0), (0.5, 0.0)])])

    def ask(self, half, gap):
        res = G.Path([G.polyline([(-half, gap), (half, gap), (half, 60.0), (-half, 60.0)], True)])
        out = [parallel.misses(res, self.PATH, 5.0)]
        with mock.patch.object(decal_native, 'NATIVE', None):
            out.append(parallel.misses(res, self.PATH, 5.0))
        return out

    def test_side(self):
        self.assertEqual(self.ask(9.0, 3.0), [True, True])
        self.assertEqual(self.ask(9.0, 5.0), [False, False])
        self.assertEqual(self.ask(9.0, 4.99), [False, False])       # à 1 % et 5 µm près

    def test_native_version(self):
        self.assertEqual(decal_native.API, 2)
        self.assertIsNotNone(decal_native.NATIVE)


if __name__ == '__main__':
    unittest.main()
