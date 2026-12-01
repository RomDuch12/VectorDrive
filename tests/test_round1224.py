"""Round relief7 : quatrième relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — dans une gamme, chaque outil compte comme vidé ce que les outils d'avant ont
vraiment coupé (leurs parcours), pas leurs poches entières ; la reprise bornée par la plus large des bandes ; le
rayon de coupe réel d'une boule."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief7.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from shapely.geometry import Point, box  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

from tests import test_round1214 as T  # noqa: E402  (scènes, outils, coupes au fond)
from vectordrive.cam import gamme, linkprev, model as M, strategies as S  # noqa: E402

BEFORE = 'avant (round 1221) : '
DEPTH, WALL = T.DEPTH, T.WALL
GAP22 = (T.FRAME, (40, 2.2, 20, 20))                                       # une forme à 2,2 mm du cadre


def ball(d):
    return M.CamTool(name=f'B{d:g}', kind='boule', diameter=d)


def left(tools, rects, toolpaths=None) -> float:
    """La matière laissée au fond dans l'interstice sous la forme (x 38-62), au-delà du flanc du cône (fraises
    seules : 0,02). `toolpaths` : ceux de compute_all, sinon calculés un à un."""
    d, setup = T.gamme_ops(tools, rects)
    if toolpaths is None:
        cover, _tps = T.bottom(d, setup)
    else:
        tps = toolpaths(d, setup)
        cover = unary_union([s.buffer(t.tip / 2 if gamme.is_cone(t) else t.diameter / 2, quad_segs=32)
                             for tp in tps if (t := setup.tool(tp.tool_id)) is not None
                             for s in T.cuts(tp, -DEPTH)])
    wall = WALL if any(gamme.is_cone(t) for t in tools) else 0.0
    y = rects[1][1]
    zone = box(38, 0, 62, y).difference(T.edges_of(rects).buffer(wall + 0.02, quad_segs=32))
    return zone.difference(cover.buffer(0.01)).area


def line_of(setup, op) -> float:
    """La ligne des centres d'une opération de la gamme, depuis les formes (fraise, boule : rayon de coupe à sa cote
    + surépaisseur ; cône : son tour au fond)."""
    t = setup.tool(op.tool_id)
    if gamme.is_cone(t):
        return t.tip / 2 + DEPTH * T.TAN + float(op.stock or 0.0) + float(op.vcarve_offset or 0.0)
    return S.cut_radius(op, t) + float(op.stock or 0.0)


class Band(unittest.TestCase):
    def check(self, tools, rects):
        """Chaque empreinte d'outil (à sa cote) tient dans la bande de la plus large des lignes de la gamme jusqu'à
        lui, ou dans ce que les outils d'avant ont coupé ; la paroi du cadre jamais entamée ; le logo non plus (à son
        emprise + sa surépaisseur des formes au moins, hors des formes : relief8)."""
        d, setup = T.gamme_ops(tools, rects)
        edges = T.edges_of(rects)
        x0, y0, w, h = T.FRAME
        reg = box(x0, y0, x0 + w, y0 + h)                                  # (pair-impair : le trou d'un O compris)
        for x, y, a, b in rects[1:]:
            reg = reg.symmetric_difference(box(x, y, x + a, y + b))
        tps = []
        for k, op in enumerate(setup.operations):
            tp = S.compute(d, setup, op)
            if k:
                tool = setup.tool(op.tool_id)
                band = edges.buffer(max(line_of(setup, o) for o in setup.operations[:k + 1]) + 0.02, quad_segs=16)
                rooms: dict = {}
                for m in tp.moves:
                    if m.kind == 'rapid' or m.z > -1e-6:
                        continue
                    rho = tool.radius_at(-m.z) if gamme.is_cone(tool) else S.cut_radius(op, tool)
                    if m.z not in rooms:
                        cut = linkprev.cleared(tps, setup, m.z, setup.tolerance)
                        rooms[m.z] = band if cut is None else band.union(cut.buffer(0.04))   # (8 segments)
                    self.assertTrue(rooms[m.z].covers(Point(m.x, m.y).buffer(rho, quad_segs=8)),
                                    (tool.name, m, BEFORE + 'hors de la bande'))
                    self.assertGreaterEqual(min(m.x - x0, m.y - y0, x0 + w - m.x, y0 + h - m.y) - rho, -1e-3,
                                            (tool.name, m, 'la paroi du cadre'))
                    p = Point(m.x, m.y)
                    self.assertTrue(reg.covers(p) and edges.distance(p) >= rho + float(op.stock or 0.0) - 0.01,
                                    (tool.name, m, 'le logo'))
            tps.append(tp)


class RealCuts(Band):
    """Ce que les outils d'avant ont vraiment coupé, pas leurs poches entières."""

    def test_mill_that_cuts_nothing(self):
        """F2 + F1,5 + V60, forme à 2,2 mm du cadre : la Ø 1,5 ne coupe rien dans l'interstice (son disque sortirait
        de la bande de la Ø 2) ; le cône y passe comme sans elle."""
        alone = left([T.mill(2.0), T.cone()], GAP22)
        for mid in (1.5, 1.0):
            both = left([T.mill(2.0), T.mill(mid), T.cone()], GAP22)
            self.assertLessEqual(both, alone + 1e-3, (mid, BEFORE + 'le cône croit l’interstice vidé (35,8 / 25,7)'))
        self.check([T.mill(2.0), T.mill(1.5), T.cone()], GAP22)

    def test_cone_after_cone(self):
        alone = left([T.mill(3.0), T.cone()], GAP22)
        both = left([T.mill(3.0), T.cone(1.0), T.cone()], GAP22)
        self.assertLessEqual(both, alone + 1e-3, BEFORE + 'le cône pointe 1 croit avoir vidé son tour (18,2 / 15,8)')
        self.assertLess(T.left_in_corners(*T.gamme_ops([T.mill(3.0), T.cone(1.0), T.cone()], T.RING), 2.0), 1e-3)

    def test_rest_after_rest(self):
        """F3 + F2 + F1 : la Ø 2 ne passe pas sous la forme ; la Ø 1 y reprend comme derrière la seule Ø 3 (bande
        de la plus large)."""
        for rects in (T.NEAR, GAP22):
            alone = left([T.mill(3.0), T.mill(1.0)], rects)
            three = left([T.mill(3.0), T.mill(2.0), T.mill(1.0)], rects)
            self.assertLessEqual(three, alone + 1e-3, (rects[1], BEFORE + 'bande de la Ø 2 (29,3 / 0,2)'))
        self.check([T.mill(3.0), T.mill(2.0), T.mill(1.0)], T.NEAR)

    def test_compute_all(self):
        """Dans compute_all, le cône reçoit les parcours d'avant (pas de second calcul de la gamme)."""
        def every(d, setup):
            S.clear_toolpath_cache()                                       # (rien de mémorisé : tout calculé)
            with mock.patch.object(S, 'compute', wraps=S.compute) as f:
                out = S.compute_all(d, setup)
            self.assertEqual(f.call_count, len(setup.operations))
            return out
        alone = left([T.mill(2.0), T.cone()], GAP22, every)
        both = left([T.mill(2.0), T.mill(1.5), T.cone()], GAP22, every)
        self.assertLessEqual(both, alone + 1e-3, BEFORE)


class Ball(Band):
    """Une boule : son rayon de coupe à sa cote (Ø 2 à 0,5 mm : 0,866), pas son demi-diamètre."""

    def test_ball_then_cone_or_mill(self):
        for tools in ([ball(2.0), T.cone()], [ball(2.0), T.mill(1.0)], [ball(2.0), T.mill(1.0), T.cone()]):
            for rects in (T.NEAR, GAP22, T.RING):
                self.check(tools, rects)


if __name__ == '__main__':
    unittest.main()
