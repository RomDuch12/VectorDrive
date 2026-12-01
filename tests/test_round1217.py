"""Round relief5 : seconde relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — la règle du disque : la reprise et le cône d'une gamme vont où leur disque (le
cône : son emprise en surface) tient dans la bande de l'outil d'avant ; une Ø 1 reprend derrière une Ø 2, le cône ne
va pas jusqu'au cadre."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from shapely.geometry import MultiLineString, MultiPolygon, Point, box  # noqa: E402

from tests import test_round1214 as T  # noqa: E402  (scènes, outils, coupes au fond)
from vectordrive.cam import strategies as S  # noqa: E402

BEFORE = 'avant (round 1214) : '
DEPTH, WALL = T.DEPTH, T.WALL
CLOSE = (T.FRAME, (35, 20, 10, 10), (47.2, 20, 10, 10))                   # deux formes à 2,2 mm l'une de l'autre
CORNER = (T.FRAME, (1.5, 1.5, 10, 10))                                     # une forme dans l'angle du cadre


def points(tp, at=None):
    return [Point(c) for s in T.cuts(tp, at) for c in s.coords]


class SmallerRest(unittest.TestCase):
    """Ø 2 puis Ø 1 (R ≤ 2 r) : la reprise passe où son disque tient dans la bande de la Ø 2."""

    def test_corners_of_the_ring(self):
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0)], T.RING)
        rest = S.compute(d, setup, setup.operations[1])
        self.assertTrue(T.cuts(rest), BEFORE + 'aucune reprise')
        self.assertLess(T.left_in_corners(d, setup), 1e-3)
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], T.RING)
        self.assertLess(T.left_in_corners(d, setup), 1e-3, BEFORE + 'la pointe de la Ø 2 au fond des angles')

    def test_mills_close_in_size(self):
        """Ø 3 puis Ø 2, Ø 4 puis Ø 3 : la reprise déborde dans le vide de l'outil d'avant (son passage) dans l'angle ;
        ne reste que l'arrondi de la petite fraise."""
        for big, small, most in ((3.0, 2.0, 0.7), (4.0, 3.0, 1.7)):
            d, setup = T.gamme_ops([T.mill(big), T.mill(small)], T.RING)
            cover, tps = T.bottom(d, setup)
            self.assertTrue(T.cuts(tps[setup.operations[1].id]), BEFORE + f'aucune reprise Ø {small:g}')
            wall = T.edges_of(T.RING).buffer(0.02, quad_segs=32)
            left = sum(box(min(x, x + 2 * sx), min(y, y + 2 * sy), max(x, x + 2 * sx), max(y, y + 2 * sy))
                       .difference(wall).difference(cover.buffer(0.01)).area for (x, y), (sx, sy) in T.CORNERS)
            self.assertLess(left, most, (big, small))                      # (l'arrondi de la petite : 0,68 et 1,65)

    def test_two_close_shapes(self):
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], CLOSE)
        cover, tps = T.bottom(d, setup)
        gap = box(45 + WALL + 0.02, 21, 47.2 - WALL - 0.02, 29)            # entre les deux, au fond
        self.assertLess(gap.difference(cover.buffer(0.01)).area, 1e-3, BEFORE + 'une bande à pleine hauteur')
        rest = tps[setup.operations[1].id]
        self.assertTrue([s for s in T.cuts(rest) if s.intersects(box(45.1, 21, 47.1, 29))])
        far = max(T.edges_of(CLOSE).distance(p) for p in points(rest))
        self.assertLess(far, 1.0 + WALL + 0.02)                           # dans la bande de la Ø 2


class ConeBand(unittest.TestCase):
    """Le cône : son emprise en surface tient dans la bande de l'outil d'avant — rien jusqu'au cadre."""

    def test_near_the_frame(self):
        d, setup = T.gamme_ops([T.mill(2.0), T.cone()], T.NEAR)
        tp = S.compute(d, setup, setup.operations[1])
        edges = T.edges_of(T.NEAR)
        reach = 1.0 + WALL                                                 # le centre de la Ø 2
        for m in tp.moves:
            if m.kind != 'rapid' and m.z < -1e-6:                         # l'emprise du cône à sa cote, en surface
                rho = 0.1 - m.z * T.TAN
                self.assertLess(edges.distance(Point(m.x, m.y)) + rho, reach + 0.02, (m, BEFORE + 'jusqu’au cadre'))
        self.assertTrue([p for p in points(tp, -DEPTH) if p.y < 1.5])     # l'interstice a son fond, au contact
        self.assertLess(T.left_in_corners(*T.gamme_ops([T.mill(2.0), T.cone()], T.RING)), 1e-3)

    def test_frame_corner(self):
        """Une forme dans l'angle du cadre : ni la reprise ni le cône ne touchent la paroi du cadre."""
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], CORNER)
        reach = 1.0 + WALL                                 # le centre de la Ø 2 : la plus large des bandes (relief6)
        for op in setup.operations[1:]:
            tp = S.compute(d, setup, op)
            for m in tp.moves:
                if m.kind != 'rapid' and m.z < -1e-6:
                    rho = 0.5 if op.kind == 'reste' else 0.1 - m.z * T.TAN
                    self.assertGreater(min(m.x, m.y) - rho, 0.2, (op.kind, m))   # la paroi du cadre pas touchée
                    if max(m.x, m.y) < 11.5:                       # dans le couloir, où la Ø 2 n'est pas passée :
                        self.assertLess(T.edges_of(CORNER).distance(Point(m.x, m.y)) + rho, reach + 0.02,
                                        (op.kind, m, BEFORE))      # dans la bande des outils d'avant


class Touching(unittest.TestCase):
    """Le filtre « au contact des formes », commun à la reprise et au fond du cône (`relief_touching`)."""

    def parts(self):
        logo = box(40, 20, 60, 40)
        return box(0, 0, 100, 60).difference(logo), box(0, 0, 0, 0), MultiLineString([list(logo.exterior.coords)])

    def test_pieces_away_from_the_shapes_dropped(self):
        parts = self.parts()
        touching, at_reach, far, outside = (box(60.0, 25, 60.5, 30), box(60.48, 31, 61, 33), box(80, 25, 81, 30),
                                            box(110, 0, 111, 1))
        geom = MultiPolygon([touching, at_reach, far, outside])
        kept = S.relief_touching(geom, parts, 0.0, 0.01)                   # la reprise, sans surépaisseur
        self.assertEqual(sorted(p.bounds for p in kept), sorted([touching.bounds, outside.bounds]), BEFORE)
        kept = S.relief_touching(geom, parts, 0.4887, 0.01)                # le fond d'un cône, à off + rt
        self.assertEqual(len(kept), 3)
        self.assertNotIn(far.bounds, [p.bounds for p in kept])

    def test_used_by_the_rest_and_the_cone(self):
        from unittest import mock
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], T.RING)
        with mock.patch.object(S, 'relief_touching', wraps=S.relief_touching) as f:
            S.compute(d, setup, setup.operations[1])
            n = f.call_count
            self.assertGreater(n, 0, BEFORE)
            S.compute(d, setup, setup.operations[2])
            self.assertGreater(f.call_count, n)


if __name__ == '__main__':
    unittest.main()
