"""Round « vfin » (25/12) : transformer et étirer un grand dessin, passer d'un onglet à l'autre, lire un relief
B-spline, plus vite. Les résultats sont ceux du code d'avant, au bit près."""
import ast
import copy
import gc
import inspect
import math
import os
import random
import tempfile
import textwrap
import unittest
import weakref
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import document as D  # noqa: E402
from vectordrive.core import geom, geom_native, memory, stretch  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape  # noqa: E402
from vectordrive.core.geom import Affine, Conic, Contour, Cubic, Line, Path, RunCubic  # noqa: E402
from vectordrive.io.neostep import step3d  # noqa: E402

app = QApplication.instance() or QApplication([])


def drawing(n, seed=1):
    r = random.Random(seed)
    items = [Shape(path=Path([geom.rect(r.uniform(0, 400), r.uniform(0, 300), 2, 1),
                              geom.circle((r.uniform(0, 400), r.uniform(0, 300)), 1)])) for _ in range(n)]
    return Document(layers=[Layer(name='a', items=items)])


def numbers(path):
    return [(c.closed, [(type(s).__name__, s.controls(), getattr(s, 'w', None)) for s in c.segments])
            for c in path.contours]


class Suivre(unittest.TestCase):
    def test_every_key_is_listed(self):
        """Une clé lue par `_after_transform` et absente de `_FOLLOWING` ne suivrait plus une forme déplacée."""
        tree = ast.parse(textwrap.dedent(inspect.getsource(D.Item._after_transform)))
        keys = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        extras = set()
        for n in ast.walk(tree):                         # self.extra['x'], c.extra.get('x'), 'x' in self.extra…
            if isinstance(n, ast.Subscript) and ast.unparse(n.value).endswith('.extra') \
                    and isinstance(n.slice, ast.Constant):
                extras.add(n.slice.value)
            if isinstance(n, ast.Call) and ast.unparse(n.func).endswith('.extra.get') \
                    and isinstance(n.args[0], ast.Constant):
                extras.add(n.args[0].value)
            if isinstance(n, ast.Compare) and isinstance(n.left, ast.Constant) \
                    and any(ast.unparse(k).endswith('.extra') for k in n.comparators):
                extras.add(n.left.value)
            if isinstance(n, ast.For) and isinstance(n.iter, ast.Tuple):        # for key in ('tabs_xy', …)
                extras |= {k.value for k in n.iter.elts}
        self.assertTrue(extras and extras <= keys)
        # `vnd_shift`, `vnd_moved` : lues et écrites seulement avec `vnd_obj` ; la pose : seulement avec les `POSED`
        self.assertLessEqual(extras - {'pose', 'vnd_shift', 'vnd_moved'}, D._FOLLOWING)
        self.assertLessEqual(set(D.POSED), D._FOLLOWING)

    def test_points_still_follow(self):
        s = Shape(path=Path([geom.rect(0, 0, 10, 10)]), extra={'start_xy': [[1.0, 2.0]], 'autre': 3})
        t = s.transformed(Affine.translation(5, 7))
        self.assertEqual(t.extra['start_xy'], [[6.0, 9.0]])
        self.assertEqual(t.extra['autre'], 3)
        self.assertEqual(s.extra['start_xy'], [[1.0, 2.0]])

    def test_class_with_its_own_copy(self):
        class Mine(Shape):
            def __copy__(self):
                c = Mine(path=self.path)
                c.extra = dict(self.extra, copied=True)
                return c
        got = Mine(path=Path([geom.rect(0, 0, 1, 1)])).transformed(Affine.translation(1, 0))
        self.assertTrue(got.extra['copied'])

    def test_same_as_copy(self):
        for it in (Shape(path=Path([geom.rect(0, 0, 1, 1)]), extra={'a': 1}), Group(children=[])):
            a, b = D._shallow(it), copy.copy(it)
            self.assertIs(type(a), type(b))
            self.assertEqual(list(a.__dict__), list(b.__dict__))
            self.assertTrue(all(a.__dict__[k] is b.__dict__[k] for k in b.__dict__))


class Memoire(unittest.TestCase):
    def setUp(self):
        if memory.anywhere():                            # pas de collecte du veilleur parmi celles comptées (vfil)
            self.addCleanup(memory.only_here)
        self.addCleanup(gc.unfreeze)

    def calls(self, **kw):
        with mock.patch.object(memory.gc, 'collect') as f, mock.patch.object(memory.gc, 'freeze') as g:
            with memory.bulk(grown=0, **kw):
                during = f.call_count
        return during, f.call_count, g.call_count

    def test_plain_collects_before(self):
        self.assertEqual(self.calls(plain=True), (1, 1, 1))
        self.assertEqual(self.calls(), (0, 1, 1))

    def test_nested_not_plain_wins(self):
        with mock.patch.object(memory.gc, 'collect') as f, mock.patch.object(memory.gc, 'freeze'):
            with memory.bulk(grown=0, plain=True):
                with memory.bulk():
                    pass
        self.assertEqual(f.call_count, 2)                # avant, et après : l'un des deux peut avoir fait des cycles
        self.assertTrue(memory.collecting())


class Etirer(unittest.TestCase):
    @unittest.skipIf(geom_native.KIT is None, 'moteur natif absent')
    def test_whole_path_moves_in_one_go(self):
        path = Path([geom.rect(10., 10., 5., 5.), geom.circle((20., 20.), 3.),
                     Contour([Line((11.0, 12.0), (13.0, 14.0)),
                              Cubic((13.0, 14.0), (14.0, 14.5), (15.0, 13.0), (16.0, 12.0))], False)])
        with mock.patch.object(stretch, 'stretch_contour') as f:
            got, n = stretch.stretch_path(path, (0, 0, 50, 50), 1.1, -2.3)
        f.assert_not_called()
        want = [stretch.stretch_contour(c, (0, 0, 50, 50), 1.1, -2.3) for c in path.contours]
        self.assertEqual(numbers(got), numbers(Path([c for c, _n in want])))
        self.assertEqual(n, sum(k for _c, k in want))
        self.assertIs(got.__dict__['_from'][0](), path)

    def test_same_as_contour_by_contour(self):
        r = random.Random(4)
        for k in range(300):
            p = [(r.uniform(-5, 25), r.uniform(-5, 25)) for _ in range(9)]
            segs = [Line(p[0], p[1]), Cubic(p[1], p[2], p[3], p[4]), Conic(p[4], p[5], p[6], .7)]
            if k % 5 == 0:
                segs.append(RunCubic(p[6], p[7], p[8], p[0], (p[7], p[8], p[1]), 1))
            path = Path([Contour(segs, k % 2 == 0), geom.circle((r.uniform(0, 20), 5), 3)])
            rect = [r.uniform(-10, 30) for _ in range(4)] if k % 3 else (-1000, 1000, 1000, -1000)
            dx, dy = (r.uniform(-3, 3), r.uniform(-3, 3)) if k % 7 else (2, 0)
            got, n = stretch.stretch_path(path, rect, dx, dy)
            want = [stretch.stretch_contour(c, rect, dx, dy) for c in path.contours]
            self.assertEqual(n, sum(m for _c, m in want), k)
            if got is path:                              # loin de la fenêtre : rien n'est refait
                self.assertEqual(n, 0)
            else:
                self.assertEqual(repr(got.contours), repr([c for c, _m in want]), k)

    def test_canvas_keeps_the_display_paths(self):
        from vectordrive.ui.canvas import Canvas
        c = Canvas()
        self.addCleanup(c.deleteLater)
        c.set_document(drawing(20))
        for it in c.doc.layers[0].items:
            c._entry(it)
        c.stretch((-10, -10, 1000, 1000), 3.0, -1.0)
        for it in c.doc.layers[0].items:
            e = c._cache.get(id(it.path))
            self.assertIsNotNone(e)
            self.assertIs(e[0], it.path)
            fresh = type(c)._entry.__globals__['display_entry'](it.path)
            self.assertEqual(e[1].elementCount(), fresh[1].elementCount())
            self.assertEqual(e[1].fillRule(), fresh[1].fillRule())
            for k in range(0, fresh[1].elementCount(), 3):
                a, b = e[1].elementAt(k), fresh[1].elementAt(k)
                self.assertAlmostEqual(a.x, b.x, 9)
                self.assertAlmostEqual(a.y, b.y, 9)


class Onglets(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.canvas import Canvas
        self.c = Canvas()
        self.addCleanup(self.c.deleteLater)
        self.a, self.b = drawing(600, 1), drawing(600, 2)

    def show(self, doc):
        self.c.set_document(doc)
        for it in doc.layers[0].items:
            self.c._entry(it)

    def built(self, doc):
        """Combien de chemins d'affichage sont refaits en montrant `doc`."""
        g = type(self.c)._entry.__globals__
        with mock.patch.dict(g, display_entry=mock.Mock(side_effect=g['display_entry'])) as _:
            self.show(doc)
            return g['display_entry'].call_count

    def test_back_to_a_drawing(self):
        self.show(self.a)
        self.show(self.b)
        self.assertEqual(self.built(self.a), 0)

    def test_what_changed_meanwhile_is_redone(self):
        self.show(self.a)
        self.show(self.b)
        items = self.a.layers[0].items
        for k in range(7):
            items[k] = items[k].transformed(Affine.translation(1, 1))
        self.assertEqual(self.built(self.a), 7)
        for it in items:
            self.assertIs(self.c._entry(it)[0], it.path)

    def test_old_paths_are_not_kept(self):
        self.show(self.a)
        old = weakref.ref(self.a.layers[0].items[0].path)
        self.a.layers[0].items[0] = Shape(path=Path([geom.rect(0, 0, 1, 1)]))
        self.show(self.b)
        gc.collect()
        self.assertIsNone(old())

    def test_closed_drawing_is_forgotten(self):
        self.show(self.a)
        self.show(self.b)
        self.assertEqual(len(self.c._path_stash), 1)
        self.c.drop_paths(self.a)
        self.assertEqual(self.c._path_stash, [])
        self.show(self.a)                                # affiché, puis fermé : ses chemins ne sont pas mis de côté
        self.c.drop_paths(self.a)
        self.show(self.b)
        self.assertNotIn(self.a, [r() for r, _c, _n in self.c._path_stash])

    def test_dead_drawing_goes_with_its_paths(self):
        self.show(self.a)
        self.show(self.b)
        path = weakref.ref(self.a.layers[0].items[0].path)
        self.a = None
        gc.collect()
        self.assertEqual(self.c._path_stash, [])
        self.assertIsNone(path())

    def test_bounded(self):
        docs = [drawing(500, k) for k in range(12)]
        for d in docs:
            self.show(d)
        self.assertLessEqual(len(self.c._path_stash), self.c.STASH_DOCS)
        with mock.patch.object(type(self.c), 'STASH_BYTES', 1):
            self.show(self.a)
        self.assertEqual(self.c._path_stash, [])

    def test_small_drawing_is_not_kept(self):
        self.show(drawing(20))
        self.show(self.b)
        self.assertEqual(self.c._path_stash, [])


class Encombrement(unittest.TestCase):
    def test_same_box(self):
        from vectordrive.core.geom import bbox_union
        d = drawing(200)
        d.layers[0].items.append(Group(children=[Shape(path=Path([geom.circle((900, 1), 4)]))]))
        self.assertEqual(d.bbox(), bbox_union([it.bbox() for it in d.iter_items()]))
        self.assertIsNone(Document(layers=[Layer(name='a')]).bbox())


class Relief(unittest.TestCase):
    def test_rectangles_as_geos(self):
        """Mêmes triangles, mêmes coins, même ordre que GEOS : rectangles quelconques et damiers."""
        r = np.random.default_rng(3)
        sets = []
        for e in (1e-2, 1.0, 300.0, 1e4):
            x, y = r.uniform(-e, e, (2, 4000))
            sets.append((x, y, x + 10 ** r.uniform(-3, 2, 4000), y + 10 ** r.uniform(-3, 2, 4000)))
        i, j = (k.ravel() for k in np.meshgrid(np.arange(70), np.arange(50), indexing='ij'))
        for w, h, x, y in ((200, 200, 0, 0), (37.3, 0.9, -12.7, 1e3)):
            sets.append((x + w * i / 70, y + h * j / 50, x + w * (i + 1) / 70, y + h * (j + 1) / 50))
        if not step3d._rectangles_surs():                # GEOS 3.14 (shapely 2.2) : l'autre diagonale, la sonde rend
            self.skipTest('GEOS coupe autrement')        # la main à GEOS (`_delaunay_geos`), plus lent, juste
        for s in sets:
            g = shapely.box(*s)
            want = step3d._delaunay_geos(g)[0]
            with mock.patch.object(step3d, '_delaunay_geos') as f:
                got = step3d._delaunay(g, np.ones(len(g), bool))
            f.assert_not_called()
            self.assertTrue(np.array_equal(got, want))

    def test_mixed_keeps_the_order(self):
        disc = shapely.Point(5, 5).buffer(4.3)
        i, j = (k.ravel() for k in np.meshgrid(np.arange(20), np.arange(20), indexing='ij'))
        g = shapely.box(i * .5, j * .5, i * .5 + .5, j * .5 + .5)
        whole = shapely.contains_properly(disc, g)
        g[~whole] = shapely.intersection(disc, g[~whole])
        keep = shapely.area(g) > 0
        g, whole = g[keep], whole[keep]
        self.assertTrue(whole.any() and not whole.all())
        self.assertTrue(np.array_equal(step3d._delaunay(g, whole), step3d._delaunay_geos(g)[0]))
        with mock.patch.object(step3d, '_RECTANGLES', [False]), \
                mock.patch.object(step3d, '_rectangles') as f:       # un GEOS qui coupe autrement : tout par lui
            step3d._delaunay(g, whole)
            f.assert_not_called()

    def test_no_edge_point_is_missed(self):
        r = np.random.default_rng(9)
        for k in range(12):
            t = np.linspace(0, 2 * math.pi, 40, endpoint=False)
            a = np.column_stack([50 * np.cos(t) * r.uniform(.2, 3), 30 * np.sin(t)]) + r.uniform(-100, 100, 2)
            b = np.roll(a, -1, axis=0)
            u = r.uniform(0, 1, 3000)[:, None]
            s = r.integers(0, 40, 3000)
            q = np.concatenate([a[s] + u * (b[s] - a[s]), a, r.uniform(a.min(0), a.max(0), (9000, 2))])
            eps = 1e-9 * max(1.0, float(np.ptp(q, axis=0).max()))
            near = step3d._pres_des_segments(q, a, b, eps)
            self.assertLess(len(near), len(q))
            seg = shapely.STRtree(shapely.linestrings(np.stack([a, b], axis=1)))
            pi, si = seg.query(shapely.points(q), predicate='dwithin', distance=eps)
            pj, sj = seg.query(shapely.points(q[near]), predicate='dwithin', distance=eps)
            self.assertTrue(len(pi) > 100)
            self.assertTrue(np.array_equal(near[pj], pi) and np.array_equal(sj, si), k)


if __name__ == '__main__':
    unittest.main()
