"""Round 1490 : Décaler et Contour du trait sur des contours très repliés. Les deux calculs de l'application s'y trompaient
parfois ensemble : une forme disparaissait, un trait large gardait un trou, une encoche restait. Chaque résultat est jugé
ici par shapely, sur le tracé coupé à ses croisements."""
import os
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np
import shapely

from vectordrive.core import decal_native, parallel, pathops, progress
from vectordrive.core.geom import Contour, Cubic, Line, Path, rect


def closed(*pts):
    pts = [(float(x), float(y)) for x, y in pts]
    return Path([Contour([Line(a, b) for a, b in zip(pts, pts[1:] + pts[:1])], True)])


def curves(*segs):
    return Path([Contour([Cubic(*[(float(x), float(y)) for x, y in s]) for s in segs], True)])


def region(path):
    """Surface pair-impair d'un tracé, faces du dessin noué comptées une à une."""
    out = shapely.Polygon()
    for c in path.contours:
        pts = np.asarray(c.flatten(0.0005), dtype=float)[:, :2]
        if np.hypot(*(pts[0] - pts[-1])) > 0:
            pts = np.vstack([pts, pts[:1]])
        a, b = pts[:-1], pts[1:]
        faces = shapely.get_parts(shapely.polygonize([shapely.unary_union(shapely.LineString(pts))]))
        keep = []
        for f in faces:
            q = f.representative_point()
            m = (a[:, 1] > q.y) != (b[:, 1] > q.y)
            x = a[m, 0] + (q.y - a[m, 1]) / (b[m, 1] - a[m, 1]) * (b[m, 0] - a[m, 0])
            if int((x > q.x).sum()) % 2:
                keep.append(f)
        out = out.symmetric_difference(shapely.unary_union(keep))
    return out


def expected(path, d, filled=True):
    lines = [shapely.LineString(np.asarray(c.flatten(0.0005), dtype=float)[:, :2]) for c in path.contours]
    band = shapely.unary_union(lines).buffer(abs(d), quad_segs=64)
    if not filled:
        return band
    return region(path).union(band) if d > 0 else region(path).difference(band)


#: deux boucles qui se touchent : agrandies, elles disparaissaient
TWO_LOOPS = curves([(8, 0), (2, 0), (0, 4), (8, 0)], [(8, 0), (2, 2), (7, 7), (8, 0)])
#: quatre droites qui se croisent : un tiers de la surface manquait
CROSSED = closed((6, 1), (5, 8), (8, 0), (0, 4))
#: une boucle seule sous un trait large : un trou de 10 mm² au milieu du trait
DROP = curves([(6, 0), (3, 0), (8, 6), (6, 0)])
#: contour simple dont le retrait laisse un petit reste, que le calcul exact perdait
ARROW = closed((3, 6), (4, 2), (2, 1), (8, 0))


class Rescue(unittest.TestCase):
    def right(self, got, want, tol=0.012):
        wrong = region(got).symmetric_difference(want)
        self.assertTrue(wrong.buffer(-tol).is_empty, (region(got).area, want.area))

    def test_two_loops_grown(self):
        got, _exact = parallel.offset_checked(TWO_LOOPS, 1.0)
        self.assertTrue(got.contours)
        self.right(got, expected(TWO_LOOPS, 1.0))

    def test_crossed_lines_grown(self):
        self.right(parallel.offset_checked(CROSSED, 1.0)[0], expected(CROSSED, 1.0))

    def test_wide_stroke_has_no_hole(self):
        got = parallel.stroke_checked(DROP, 6.0)[0]
        self.assertEqual(len(got.contours), 1)
        self.right(got, expected(DROP, 3.0, False))

    def test_small_rest_kept(self):
        self.right(parallel.offset_checked(ARROW, -1.0)[0], expected(ARROW, -1.0))
        self.right(parallel.stroke_checked(ARROW, 2.0)[0], expected(ARROW, 1.0, False))

    def test_command_and_python_engine(self):
        """La commande Décaler, et le repli Python des parallèles."""
        for native in (decal_native.NATIVE, None):
            with mock.patch.object(decal_native, 'NATIVE', native):
                out, _exact, _approx = parallel.offset_job(TWO_LOOPS, [1.0])
                self.assertEqual(len(out), 1)
                self.right(out[0], expected(TWO_LOOPS, 1.0))

    def test_result_is_light(self):
        """Des courbes ajustées, pas les centaines de points du juge."""
        self.assertLess(parallel.offset_checked(TWO_LOOPS, 1.0)[0].segment_count(), 80)

    def test_right_results_unchanged(self):
        """Garde-fou : un calcul exact accepté, ou un secours juste, est rendu tel quel."""
        plain = Path([rect(0, 0, 30, 20, 3)])
        with mock.patch.object(parallel, '_rescued', side_effect=AssertionError):
            self.assertTrue(parallel.offset_checked(plain, 2.0)[1])
            self.assertTrue(parallel.stroke_checked(plain, 2.0)[1])
        ref = pathops.offset(plain, 2.0)
        self.assertIs(parallel._rescued(ref, plain, 2.0, True)[0], ref)

    def test_cancel_goes_through(self):
        ref = pathops.offset(CROSSED, 1.0)
        with mock.patch.object(progress, 'check', side_effect=progress.Cancelled):
            self.assertRaises(progress.Cancelled, parallel._rescued, ref, CROSSED, 1.0, True)


if __name__ == '__main__':
    unittest.main()
