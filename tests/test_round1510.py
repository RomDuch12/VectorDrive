"""Round « rvite2 » (26/12, « invest debug rust improve ») : les plus longues attentes de la FAO, sans rien changer aux
parcours. Gravure 2,5D, finition au cône et fer à dorer par lots (parois, axes et recoins de toutes les lettres en peu
d'appels, parois et arêtes de Voronoï par le moteur natif) ; un palier de gravure reprend la région déjà faite ; une
opération que le calcul reprend telle quelle garde ses liaisons abaissées, son temps, ses longueurs et son tracé.
Les essais comparent aux calculs d'avant (gardés ici ou dans le repli Python) et aux valeurs relevées avant le round."""
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rvite2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import advanced as A, finish as F, strategies as S  # noqa: E402
from vectordrive.cam.model import CamSetup, CamTool, Move, Operation  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.core.geom import Contour, Path  # noqa: E402

FORCED = any(os.environ.get(f'VECTORDRIVE_{n}_PYTHON', '') not in ('', '0') for n in ('VITE', 'USIN'))


def star(rnd, x, y, r, n) -> Path:
    pts = [(x + r * (1 if k % 2 else rnd.uniform(.25, .8)) * math.cos(math.pi * k / n),
            y + r * (1 if k % 2 else rnd.uniform(.25, .8)) * math.sin(math.pi * k / n)) for k in range(2 * n)]
    return Path([Contour([geom.Line(p, q) for p, q in zip(pts, pts[1:] + pts[:1])], True)])


def drawing(n: int = 12, seed: int = 7) -> Document:
    """Des étoiles, des couronnes et des traits fins : ce que des lettres ont de recoins, sans police."""
    rnd, doc = random.Random(seed), Document()
    for k in range(n):
        x, y = 12.0 * (k % 5), 12.0 * (k // 5)
        doc.add(Shape(path=star(rnd, x, y, rnd.uniform(3, 5.5), rnd.randint(3, 8)) if k % 3 else
                      Path([geom.circle((x, y), 5), geom.circle((x + .4, y), rnd.uniform(3, 4.4))])
                      if k % 2 else Path([geom.rect(x - 5, y - 4, 10, rnd.uniform(.3, 1.2)),
                                          geom.rect(x - 5, y, 7, 4)])))
    return doc


def setup_of(doc, **kw) -> CamSetup:
    tool = CamTool(id='v', name='V', kind='conique', diameter=6.0, angle=30.0, tip=0.2, step_down=1.0, cut_length=9)
    kw = {'kind': 'vcarve', 'depth': 0.8, **kw}
    return CamSetup(tools=[tool], operations=[Operation(id='o', name='o', tool_id='v', items=[
        it.id for layer in doc.layers for it in layer.items], **kw)])


def snap(tp, moves=None) -> list:
    return [(m.kind, m.x, m.y, m.z, m.cx, m.cy, m.fin) for m in (tp.moves if moves is None else moves)]


def told(tp) -> tuple:
    """Un parcours en deux nombres : ses mouvements, la somme de leurs cotes."""
    return len(tp.moves), round(sum(m.x + 2 * m.y + 3 * m.z for m in tp.moves), 2)


class Same(unittest.TestCase):
    """Les parcours relevés avant le round."""

    KINDS = {
        'passes': {},
        'finition': {'vcarve_edges_only': True},
        'ligne médiane': {'vcarve_mode': 'axe'},
        'fer à dorer': {'kind': 'fer_dorer'},
        'paliers, forme par forme': {'vcarve_walls': False, 'vcarve_step': 0.2},
        'paliers, passe par passe': {'vcarve_walls': False, 'vcarve_step': 0.2, 'pass_order': 'global'},
    }
    WANT = {                                             # (mouvements, somme de leurs cotes) : v1.360.0, et les fonds
        'passes': (4284, 178657.61),                     # plats sans crête au milieu (`advanced._floor_shells`) ; relevés
        'finition': (1138, 57851.0),                     # au round 1528 : un ou deux points d'arc de moins
        'ligne médiane': (4612, 183553.29),
        'fer à dorer': (8634, 353541.94),
        'paliers, forme par forme': (13990, 604984.69),
        'paliers, passe par passe': (14156, 603482.03),
    }

    def setUp(self):
        self.addCleanup(S.clear_toolpath_cache)
        self.doc = drawing()

    def one(self, **kw):
        S.clear_toolpath_cache()
        A._AXIS_MEMO.clear()
        return S.compute_all(self.doc, setup_of(self.doc, **kw))[0]

    def test_the_paths_are_those_of_before(self):
        for name, kw in self.KINDS.items():
            with self.subTest(name):
                self.assertEqual(told(self.one(**kw)), self.WANT[name])

    def test_with_or_without_the_engine(self):
        from vectordrive.cam import vite_native as V
        for name, kw in self.KINDS.items():
            with self.subTest(name):
                want = snap(self.one(**kw))
                with mock.patch.object(V, 'NATIVE', None):
                    self.assertEqual(snap(self.one(**kw)), want)

    def test_a_level_does_not_make_the_region_again(self):
        for order in ('poche', 'global'):
            with self.subTest(order), mock.patch.object(S, 'region', wraps=S.region) as made:
                tp = self.one(vcarve_walls=False, vcarve_step=0.2, pass_order=order)
                self.assertTrue(tp.moves)
                self.assertLessEqual(made.call_count, 2, 'avant : la région de tout le dessin refaite à chaque palier '
                                                         'de chaque forme (dix textes : 93 s, puis 14)')


class Engine(unittest.TestCase):
    """Le module natif `vite` et son repli."""

    def setUp(self):
        from vectordrive.cam import vite_native as V
        self.V = V
        if V.NATIVE is None:
            if not FORCED:
                self.fail('moteur natif absent ou d’avant ce round (`VITE_API`) : le reconstruire')
            self.skipTest('repli Python demandé')

    def test_distances_to_the_walls(self):
        r = np.random.default_rng(3)
        for seed in range(6):
            reg = S.region([it.path for it in drawing(9, seed).layers[0].items], 0.01)
            walls = F._walls_index(reg)
            self.assertIsNotNone(walls.fast)
            c = shapely.get_coordinates(reg)
            pts = np.concatenate([r.uniform(-8, 60, (400, 2)), c, (c[1:] + c[:-1]) / 2])
            want = walls.query_nearest(shapely.points(pts), return_distance=True, all_matches=False)[1]
            self.assertEqual(F._wall_distances(walls, pts).tobytes(), want.tobytes())

    def test_voronoi_edges(self):
        r = np.random.default_rng(5)
        for n in (3, 4, 9, 60, 700):
            pts = np.round(r.uniform(-50, 50, (n, 2)), 2)
            pts[: n // 3, 0] = 7.0                       # des points alignés : triangles plats
            tris = shapely.get_parts(shapely.delaunay_triangles(shapely.multipoints(pts)))
            xy = shapely.get_coordinates(tris).reshape(-1, 4, 2)
            got = self.V.voronoi(xy)
            for a, b in zip(got, A._edges_of(xy)):
                self.assertEqual(a.tobytes(), b.tobytes())

    def test_what_the_low_links_ask(self):
        rnd = random.Random(11)
        for size in (0, 1, 2, 5, 40, 400):
            moves = [Move(rnd.choice(('rapid', 'rapid', 'feed', 'plunge')), rnd.randint(0, 4), rnd.randint(0, 4),
                          rnd.choice((-1.0, 0.2, 3.0, 5.0))) for _ in range(size)]
            fast = S._Facts(moves)
            with mock.patch.object(self.V, 'NATIVE', None):
                slow = S._Facts(moves)
            self.assertIsNotNone(fast.got)
            self.assertIsNone(slow.got)
            self.assertEqual(fast.mark(), slow.mark())
            for z in (-2.0, -1.0, 0.2, 2.9, 3.0, 5.0):
                self.assertEqual(fast.cuts_above(z), slow.cuts_above(z))
                self.assertEqual(fast.links(z).tolist(), slow.links(z).tolist())

    def test_odd_moves_are_left_to_python(self):
        class Other(Move):
            pass
        self.assertIsNone(self.V.facts([Other('rapid', 0, 0, 0)]))
        self.assertIsNone(self.V.facts((Move('rapid', 0, 0, 0),)))


class Lots(unittest.TestCase):
    """Beaucoup de formes à la fois : les mêmes réponses qu'une par une."""

    def test_axes_of_many_shapes(self):
        rnd = random.Random(2)
        regs = [S.region([star(rnd, 0, 0, rnd.uniform(.2, 3), rnd.randint(3, 9))], 0.01) for _ in range(60)]
        regs += [shapely.box(0, 0, 3, .4), shapely.Point(0, 0).buffer(1).difference(shapely.Point(.1, 0).buffer(.6)),
                 shapely.Polygon([(0, 0), (1e-10, 0), (0, 1e-10)])]
        regs = np.array([p for g in regs for p in S._solid_parts(g)], dtype=object)
        got = A._medial_axes(regs, 0.1, 0.05)
        self.assertEqual(len(got), len(regs))
        self.assertTrue(any(got))
        for g, chains in zip(regs, got):
            self.assertEqual(chains, A._medial_axis(g, 0.1, 0.05))

    def test_nearest_shape_first(self):
        rnd = random.Random(4)
        polys = [shapely.box(x, y, x + rnd.randint(1, 5), y + rnd.randint(1, 5)) for x, y in (
            (rnd.randint(0, 40), rnd.randint(0, 40)) for _ in range(80))]        # (sur une grille : des égalités)
        at, todo, near = (3.0, 4.0), list(range(len(polys))), A._Nearest(polys)
        while todo:
            here = shapely.Point(at)
            want = min(todo, key=lambda k: polys[k].exterior.distance(here))
            todo.remove(want)
            self.assertEqual(near.pop(at), want)
            at = polys[want].exterior.coords[0]

    def test_rings_of_nested_offsets(self):
        reg = S.region([it.path for it in drawing(10, 1).layers[0].items], 0.01)
        geoms = [S.erode(reg, d, 8) for d in (.15, .3, .5, .8, 1.3)]
        got = S.nested_rings(reg, geoms, True, here=(0.0, 0.0))
        for right in (True, False):
            table = S._RingTable(geoms[1])
            for i, p in enumerate(S._solid_parts(geoms[1])):
                self.assertEqual([[tuple(q) for q in r.tolist()] for r in table.turned(i, right, True)],
                                 [[tuple(q[:2]) for q in r] for r in S.rings_of(p, right, exteriors=True)])
        flat = sorted((k, len(r)) for g in got for k, rings in g for r in rings)
        self.assertEqual(flat, sorted((k, len(r)) for k, g in enumerate(geoms) for p in S._solid_parts(g)
                                      for r in S.rings_of(p, True, exteriors=True)))
        self.assertTrue(all(type(v) is float for g in got for _k, rings in g for r in rings for q in r for v in q))


class Ridges(unittest.TestCase):
    """« Passes écartées… » : ce qui reste plein, zone par zone."""

    def warning(self, rects) -> str:
        doc = Document()
        for r in rects:
            doc.add(Shape(path=Path([geom.rect(*r)])))
        tool = CamTool(id='f', name='F', diameter=1.0, step_down=1.0, cut_length=5)
        op = Operation(id='p', name='p', kind='poche', tool_id='f', depth=0.5, stepover_mm=1.8, items=[
            it.id for it in doc.layers[0].items])
        self.addCleanup(S.clear_toolpath_cache)
        S.clear_toolpath_cache()
        tp = S.compute_all(doc, CamSetup(tools=[tool], operations=[op]))[0]
        z = min(m.z for m in tp.moves)
        opened = S.opened_by(tp.moves, z, .502, S._quad_segs(.5, 0.01))
        self.left = S._solid_parts(shapely.union_all([shapely.box(x, y, x + w, y + h) for x, y, w, h in rects])
                                   .difference(opened))
        got = [w for w in tp.warnings if 'passes écartées' in w]
        self.assertEqual(len(got), 1, tp.warnings)
        return got[0]

    def test_the_area_left_is_right(self):
        text = self.warning([(0, 0, 20, 13), (30, 0, 11, 9.4), (0, 20, 14, 14)])
        area = sum(p.area for p in self.left if p.area > 0.05)
        said = float(text.split(' mm² restent')[0].split()[-1].replace(',', '.'))
        self.assertAlmostEqual(said, area, delta=area * 0.02)

    def test_equal_areas_name_the_lowest(self):
        """Quatre poches pareilles : la place citée ne dépend plus de l'ordre des calculs."""
        text = self.warning([(40, 40, 9, 9), (0, 40, 9, 9), (40, 0, 9, 9), (0, 0, 9, 9)])
        x, y = (float(text.split(f' {c} ')[1].split(')')[0].split()[0]) for c in 'XY')
        self.assertTrue(0 < x < 9 and 0 < y < 9, text)


class Again(unittest.TestCase):
    """Un second calcul sans changement : ce qui n'a pas bougé n'est pas refait."""

    def setUp(self):
        for f in (S.faced_clear, S.clear_toolpath_cache):
            f()
            self.addCleanup(f)
        self.doc = Document()
        pocket = self.doc.add(Shape(path=Path([geom.circle((30, 30), 28)])))
        marks = [self.doc.add(Shape(path=Path([geom.rect(16 + 4 * (k % 7), 16 + 4 * (k // 7), 1, 1)])))
                 for k in range(49)]
        self.s = CamSetup(tools=[CamTool(id='p', name='P', diameter=6.0, step_down=1.0),
                                 CamTool(id='g', name='G', diameter=0.5)], operations=[
            Operation(id='a', name='poche', kind='poche', tool_id='p', depth=2.0, items=[pocket.id]),
            Operation(id='b', name='marques', kind='gravure', tool_id='g', depth=0.2, items=[m.id for m in marks],
                      safe_z=3.0, safe_z_faced=0.2, z_start=-2.0)])

    def compute(self) -> list:
        return S.compute_all(self.doc, self.s)

    def test_the_lowered_links_are_kept(self):
        first = self.compute()[1]
        self.assertIsNotNone(first.unfaced, first.warnings)
        want = snap(first)
        again = self.compute()[1]
        self.assertIs(again.moves, first.moves, 'avant : les liaisons basses refaites à chaque calcul (une seconde '
                                                'pour 1,6 million de mouvements)')
        self.assertEqual(again.warnings, first.warnings)
        self.assertEqual(snap(again), want)

    def fresh(self, name: str) -> None:
        """Le calcul du moment, avec ce qui était gardé puis sans rien : les mêmes parcours."""
        kept = self.compute()
        S.clear_toolpath_cache()
        S.faced_clear()
        with self.subTest(name):
            self.assertEqual([(snap(tp), tp.warnings) for tp in kept],
                             [(snap(tp), tp.warnings) for tp in self.compute()])

    def test_every_reason_to_make_them_again(self):
        first = self.compute()[1]
        a, b = self.s.operations
        b.safe_z_faced = 0.6
        self.assertNotEqual(snap(self.compute()[1]), snap(first))
        self.fresh('une autre hauteur basse')
        a.enabled = False
        self.assertIsNone(self.compute()[-1].unfaced)
        self.fresh('la poche au repos : plus rien de vidé dessous')
        a.enabled, b.safe_z_faced = True, 0.2
        self.assertEqual(snap(self.compute()[1]), snap(first))
        self.fresh('comme au début')
        a.depth = 1.0
        self.fresh('une poche moins profonde')
        a.depth, b.z_start = 2.0, -1.5
        self.fresh('un autre Z de départ')
        self.doc.layers[0].items[0] = self.doc.layers[0].items[0].transformed(geom.Affine.translation(9.0, 0.0))
        self.fresh('la poche déplacée')


class Window(unittest.TestCase):
    """Le panneau FAO et la fenêtre de dessin : temps, longueurs et tracés passés au parcours repris tel quel."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.resize(1200, 800)
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.close)
        self.p = self.w.cam_panel
        self.addCleanup(self.w.settings.remove, self.p.LAST_KEY)
        doc = self.w.canvas.doc
        s = self.p.setup()
        s.tools = [CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)]
        s.operations = [Operation(name=n, kind='gravure', tool_id=s.tools[0].id, depth=0.2, items=[
            doc.add(Shape(path=Path([geom.rect(30 * k, 0, 20, 14)]), tool=0)).id])
            for k, n in enumerate(('Un', 'Deux', 'Trois'))]
        self.p.save(s)
        self.p.compute()
        self.p._report()
        self.w.canvas.grab()                             # les tracés faits

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def counted(self) -> tuple:
        """(temps, longueurs, tracés) refaits par un nouveau calcul et son affichage."""
        from vectordrive.cam import timing as TM
        from vectordrive.cam.model import Toolpath
        from vectordrive.ui import canvas
        before = {id(tp) for tp in self.p.toolpaths}
        with mock.patch.object(TM, 'path_seconds', wraps=TM.path_seconds) as secs, \
                mock.patch.object(Toolpath, 'lengths', autospec=True, side_effect=Toolpath.lengths) as lens, \
                mock.patch.object(canvas, '_bands_of', wraps=canvas._bands_of) as lines:
            self.p.compute()
            self.w.canvas.grab()
            self.app.processEvents()
        self.assertFalse(before & {id(tp) for tp in self.p.toolpaths}, 'le calcul rend de nouveaux parcours')
        return secs.call_count, lens.call_count, lines.call_count

    def test_nothing_changed_nothing_walked_again(self):
        text = self.p.info.text()
        secs, lens, _lines = self.counted()
        self.assertEqual((secs, lens), (0, 0), 'avant : tous les mouvements relus après chaque calcul, même repris')
        self.assertEqual(self.p.info.text(), text)
        drawn = self.w.canvas._tp_cache
        self.assertEqual({id(tp) for tp in self.p.toolpaths}, set(drawn))
        for tp in self.p.toolpaths:                      # la mémoire est bien au nouveau parcours, à ses mouvements
            self.assertIs(drawn[id(tp)][0], tp)
            self.assertIs(drawn[id(tp)][3], tp.moves)

    def test_the_drawn_lines_are_handed_over(self):
        self.assertEqual(len(self.w.canvas._tp_cache), 3)
        self.assertEqual(self.counted()[2], 0, 'avant : le tracé de chaque parcours refait')
        self.assertEqual(len(self.w.canvas._tp_cache), 3)

    def test_a_changed_operation_is_walked_again(self):
        s = self.p.setup()
        s.operations[1].feed = 123.0
        self.p.save(s)
        total = self.p.last_estimate['total']
        secs, _lens, _lines = self.counted()
        self.assertGreaterEqual(secs, 1)
        self.assertNotEqual(self.p.last_estimate['total'], total)


class Morceaux(unittest.TestCase):
    """Le nombre de processus de la suite se règle sans toucher au script de fin de round."""

    def test_number_of_pieces(self):
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'outils'))
        import tests_paralleles as TP
        self.assertEqual(TP.processes([], {}), TP.cores())
        self.assertEqual(TP.processes([], {'VD_ESSAIS_PROCESSUS': ' 6 '}), 6)
        self.assertEqual(TP.processes(['--processus', '2'], {'VD_ESSAIS_PROCESSUS': '6'}), 2)
        for odd in ('', 'x', '-3', '2,5'):
            self.assertEqual(TP.processes([], {'VD_ESSAIS_PROCESSUS': odd}), TP.cores())
        self.assertEqual(TP.processes([], {'VD_ESSAIS_PROCESSUS': '0'}), 1)


if __name__ == '__main__':
    unittest.main()
