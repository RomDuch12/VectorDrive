"""Round relief6 : troisième relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — le cône d'une gamme borné par la plus large des bandes des outils d'avant (une
Ø 1 qui n'entre pas où la Ø 2 n'est pas passée ne le rétrécit pas), le passage de l'outil d'avant pris exactement
(ce qu'il coupe le long des formes, pas une poche entière), bornes sur tous les points, cône à plusieurs cotes."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from shapely.geometry import Point, box  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

from tests import test_round1214 as T  # noqa: E402  (scènes, outils, coupes au fond)
from vectordrive.cam import gamme, strategies as S  # noqa: E402

BEFORE = 'avant (round 1217) : '
DEPTH, WALL = T.DEPTH, T.WALL
TWO = (T.FRAME, (20, 0.6, 20, 20), (60, 0.6, 20, 20))                    # deux formes à 0,6 mm du cadre
NEARC = (T.FRAME, (3.0, 0.8, 10, 10))                                      # à 0,8 mm du cadre, près de son angle


def ops(tools, rects, vstep=0.0):
    d, setup = T.gamme_ops(tools, rects)
    for op in setup.operations[1:]:
        op.vcarve_step = vstep                                             # le cône à plusieurs cotes
        op.step_down = vstep or op.step_down
    return d, setup


def gap_left(tools, vstep=0.0) -> float:
    """La matière laissée au fond dans l'interstice de NEAR (forme à 1,5 mm du cadre), au-delà du flanc du cône."""
    cover, _tps = T.bottom(*ops(tools, T.NEAR, vstep))
    zone = box(38, 0, 62, 1.5).difference(T.edges_of(T.NEAR).buffer(WALL + 0.02, quad_segs=32))
    return zone.difference(cover.buffer(0.01)).area


class Bounds:
    def check(self, d, setup, rects):
        """Tous les points en avance sous la surface : l'outil à 2 R + s − son emprise des formes au plus (dans le
        passage de la première fraise), la paroi du cadre jamais entamée (les coins de l'interstice compris)."""
        edges = T.edges_of(rects)
        first = setup.tool(setup.operations[0].tool_id).diameter / 2
        x0, y0, w, h = T.FRAME
        n = 0
        for op in setup.operations[1:]:
            tool = setup.tool(op.tool_id)
            cone = gamme.is_cone(tool)
            stock = DEPTH * T.TAN if cone else float(op.stock or 0.0)      # (le cône : celle de la fraise, son flanc)
            for m in S.compute(d, setup, op).moves:
                if m.kind == 'rapid' or m.z > -1e-6:
                    continue
                n += 1
                rho = tool.tip / 2 - m.z * T.TAN if cone else tool.diameter / 2
                p = Point(m.x, m.y)
                self.assertLessEqual(edges.distance(p), 2 * first + stock - rho + 0.02, (op.kind, m))
                self.assertGreaterEqual(min(m.x - x0, m.y - y0, x0 + w - m.x, y0 + h - m.y) - rho, -1e-3,
                                        (op.kind, m, 'la paroi du cadre'))
        self.assertTrue(n)


class Cascade(Bounds, unittest.TestCase):
    """Ø 2 + Ø 1 + V : là où la Ø 2 n'a pas pu passer, la Ø 1 non plus ; le cône garde la bande de la Ø 2."""

    def test_near_mill_mill_cone(self):
        alone = gap_left([T.mill(2.0), T.cone()])
        both = gap_left([T.mill(2.0), T.mill(1.0), T.cone()])
        self.assertLessEqual(both, alone + 1e-3, BEFORE + 'plus de matière avec la Ø 1 que sans (21,5 contre 11,5)')
        self.check(*T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], T.NEAR), T.NEAR)

    def test_near_cone_after_cone(self):
        alone = gap_left([T.mill(3.0), T.cone()])
        both = gap_left([T.mill(3.0), T.cone(1.0), T.cone()])
        # (0,09 mm² de plus : deux éclats au bord du cadre, à l'entrée de l'interstice, que le cône suivant croit vidés
        # par le cône pointe 1 — `done_at` suppose tout son contour, NOTES)
        self.assertLessEqual(both, alone + 0.15, BEFORE + 'le cône pointe 1 rétrécit la bande du second (19,5 / 7,9)')
        for tools in ([T.mill(2.0), T.mill(1.0), T.cone()], [T.mill(3.0), T.cone(1.0), T.cone()]):
            self.assertLess(T.left_in_corners(*T.gamme_ops(tools, T.RING), 2.0), 1e-3)   # les angles du O, gardés


class SeveralLevels(Bounds, unittest.TestCase):
    """Le cône à plusieurs cotes (`vcarve_step`), la reprise à plusieurs passes : mêmes bornes à chaque cote."""

    def test_near(self):
        d, setup = ops([T.mill(2.0), T.mill(1.0), T.cone()], T.NEAR, 0.1)
        self.assertEqual(len(T.levels(S.compute(d, setup, setup.operations[2]))), 5)
        self.check(d, setup, T.NEAR)
        self.assertLessEqual(gap_left([T.mill(2.0), T.mill(1.0), T.cone()], 0.1),
                             gap_left([T.mill(2.0), T.cone()], 0.1) + 1e-3, BEFORE + 'la bande de la Ø 1')
        d, setup = ops([T.mill(2.0), T.mill(1.0), T.cone()], T.RING, 0.1)
        self.assertLess(T.left_in_corners(d, setup, 2.0), 1e-3)
        for rects in (TWO, NEARC):
            self.check(*ops([T.mill(2.0), T.mill(1.0), T.cone()], rects, 0.1), rects)


class ExactPassage(unittest.TestCase):
    """Le passage de l'outil d'avant, où la reprise et le cône peuvent déborder : ce que la première fraise coupe
    vraiment le long des formes, pas toute la poche qu'elle pourrait vider (près du cadre, elle n'y passe pas)."""

    def swept(self, tools, rects):
        d, setup = T.gamme_ops(tools, rects)
        got = []

        def room(band, swept=None):
            got.append(swept)
            return band if swept is None else band.union(swept)
        with mock.patch.object(S, 'relief_room', wraps=room):
            S.compute(d, setup, setup.operations[1])
        self.assertTrue(got, BEFORE + 'pas de passage')
        cut = unary_union([c.buffer(1.0, quad_segs=32) for c in T.cuts(S.compute(d, setup, setup.operations[0]),
                                                                       -DEPTH)])
        return got[0], cut

    def test_rest_and_cone(self):
        for rects in (TWO, NEARC, T.NEAR):
            for tools in ([T.mill(2.0), T.mill(1.0)], [T.mill(2.0), T.cone()]):
                swept, cut = self.swept(tools, rects)
                self.assertLess(swept.difference(cut.buffer(0.01)).area, 1e-3, (rects[1], tools[1].name))
                self.assertLess(cut.difference(swept.buffer(0.01)).area, 1e-3, (rects[1], tools[1].name))
        for rects in (TWO, NEARC, T.NEAR, (T.FRAME, (1.5, 1.5, 10, 10))):   # la reprise : bornes sur tous les points
            for small in (1.0, 0.5):
                Bounds.check(self, *T.gamme_ops([T.mill(2.0), T.mill(small)], rects), rects)


if __name__ == '__main__':
    unittest.main()
