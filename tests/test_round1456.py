"""Round « rgeom » (23/12) : tracés transformés, englobés, aplatis, déformés et affichés par le moteur natif, au bit
près comme en Python ; Contour du trait, Plume, Largeur variable sans un objet par point ; Ctrl+Z qui rend la main avant
de ranger. Les essais « natif » sont sautés si le moteur du poste date d'avant (repli Python, éprouvé quand même)."""
import gc
import math
import os
import random
import struct
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtCore import QByteArray, QDataStream, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import (coons, dims, envelope as EN, geom as G, geom_native as GN, memory, parallel, pathbend as PB,  # noqa: E402
                              pathops, varstroke as VS)
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.ui import canvas  # noqa: E402

app = QApplication.instance() or QApplication([])
natif = unittest.skipIf(GN.KIT is None, 'moteur natif sans ces fonctions : repli Python')


def bits(o):
    """Un résultat, ses nombres au bit près (signe des zéros compris) et leurs types."""
    if isinstance(o, float):
        return type(o).__name__, 'nan' if o != o else struct.pack('>d', o)
    if isinstance(o, G.Contour):
        return bits(o.segments), o.closed
    if isinstance(o, G.Path):
        return bits(o.contours)
    if isinstance(o, G.Segment):
        return type(o).__name__, bits(o.controls()), bits(getattr(o, 'w', 0))
    if isinstance(o, (list, tuple)):
        return type(o).__name__, [bits(x) for x in o]
    return type(o).__name__, o


def both(fn):
    """`fn()` avec le moteur natif, puis en Python (résultat, ou sorte d'erreur)."""
    out = []
    for kit in (GN.KIT, None):
        with mock.patch.object(GN, 'KIT', kit):
            try:
                out.append(bits(fn()))
            except (ValueError, ZeroDivisionError, OverflowError) as ex:
                out.append(type(ex).__name__)
    return out


def drawing(seed, n=12, size=50.0):
    """Un contour au hasard : droites, cubiques, arcs, paraboles, segments nuls."""
    r = random.Random(seed)

    def pt():
        return r.uniform(-size, size), r.uniform(-size, size)
    p, segs = pt(), []
    for _ in range(n):
        k, q = r.random(), pt()
        if k < 0.3:
            segs.append(G.Line(p, q))
        elif k < 0.6:
            segs.append(G.Cubic(p, pt(), pt(), q))
        elif k < 0.8:
            segs.append(G.Conic(p, pt(), q, r.choice([1.0, 0.7071067811865476, 0.2, 0.999, 1.7])))
        elif k < 0.9:
            segs.append(G.Line(p, p))
            q = p
        else:
            segs.append(G.Cubic(p, p, q, q))
        p = q
    return G.Contour(segs, r.random() < 0.6)


CASES = [drawing(k) for k in range(40)] + [G.circle((1.5, -2.25), 3.3), G.rect(0.5, 0.5, 3.0, 4.0, 1.0)]
nan, inf = math.nan, math.inf
ODD = [G.Contour([], True), G.Contour([G.Line((0, 0), (1, 2))]), G.Contour([G.Line((0.0, -0.0), (-0.0, 0.0))], True),
       G.Contour([G.Line((nan, 1.0), (2.0, inf))]), G.Contour([G.Cubic((0.0, 0.0), (1e200, 1.0), (1.0, 1e200), (3.0, 3.0))]),
       G.Contour([G.Conic((0.0, 0.0), (1.0, 1.0), (2.0, 0.0), -1.0)]), G.Contour([G.Conic((0.0, 0.0), (1.0, 1.0), (2.0, 0.0), 0.0)]),
       G.Contour([G.Line((np.float64(1.5), 2.0), (3.0, 4.0))]),
       G.Contour([G.RunCubic((0.0, 0.0), (1.0, 1.0), (2.0, 1.0), (3.0, 0.0), ((1.0, 2.0),), 1), G.Line((3.0, 0.0), (4.0, 0.5))])]
ODD_FLAT = [c for k, c in enumerate(ODD) if k not in (3, 4)]             # (non fini : 65 000 points par segment, trop long)


class SameNumbers(unittest.TestCase):
    def check(self, fn, what=''):
        a, b = both(fn)
        self.assertEqual(a, b, what)

    def test_transform(self):
        ms = [G.Affine.translation(1.1, 0.3), G.Affine.translation(1, 2), G.Affine.rotation(33.0, (4, 5)), G.Affine.mirror_y(2.0),
              G.Affine(1.2, 0.1, -0.3, 0.8, np.float64(1.0), 2.0), G.Affine(nan, 0.0, 0.0, inf, 0.0, 0.0), G.Affine(2 ** 60, 0, 0, 1, 0, 0)]
        for k, c in enumerate(CASES + ODD):
            for m in ms:
                self.check(lambda: c.transformed(m), (k, m))

    def test_bbox(self):
        for k, c in enumerate(CASES + ODD):
            self.check(lambda: G.Contour(c.segments, c.closed).bbox(), k)

    def test_flatten(self):
        for k, c in enumerate(CASES + ODD_FLAT):
            for tol in (0.01, 0.3):
                self.check(lambda: c.flatten(tol), k)

    def test_warps(self):
        box = (-50.0, -40.0, 50.0, 45.0)
        fs = [lambda kind=kind: EN.mapping(EN.EnvelopeSpec(kind=kind, amount=37.0), box) for kind in EN.KINDS]
        sides = coons.sides_of([G.through_points(p) for p in ([(0, 0), (50, -10), (100, 0)], [(100, 0), (110, 40), (100, 80)],
                                                              [(100, 80), (50, 95), (0, 80)], [(0, 80), (-10, 40), (0, 0)])])
        fs += [lambda t=t: coons.mapping(coons.normalized(sides, box), t, box) for t in range(4)]
        for k, f in enumerate(fs):
            for c in CASES[:4] + ODD_FLAT:
                self.check(lambda: EN.map_path(G.Path([c]), f(), 0.02), k)

    def test_bend(self):
        guides = [G.through_points([(0, 0), (60, 40), (120, 0), (200, 60)]), G.circle((0, 0), 40.0),
                  G.rect(0, 0, 90, 60), G.polyline([(0.0, 0.0), (300.0, 10.0)]), G.polyline([(0, 0), (50, 0), (50, 70)])]
        for k, g in enumerate(guides):
            for spec in (PB.BendSpec(tolerance=0.02), PB.BendSpec(mode='garder', start=-20.0, offset=3.0, flip=True, tolerance=0.02)):
                def run():
                    items = [Shape(path=G.Path([c])) for c in CASES[:2]]
                    return [s.path for s in PB.build(items, Shape(path=G.Path([g])), spec).children]
                self.check(run, k)

    @mock.patch.object(canvas, 'QPATH_MIN', 0)
    def test_ops_and_display(self):
        def dump(c):
            b = QByteArray()
            ds = QDataStream(b, QIODevice.OpenModeFlag.WriteOnly)
            ds << canvas.to_qpath(G.Path([c, G.rect(0.5, 0.5, 3.0, 4.0)]))
            return bytes(b.data())
        for k, c in enumerate(CASES + ODD_FLAT + [G.circle((10.0 ** e, 0.1), 10.0 ** -e) for e in range(4)]):
            self.check(lambda: pathops.to_ops(G.Path([c])), k)
            self.check(lambda: pathops.to_ops(G.Path([c]), close_open=True), k)
            self.check(lambda: dump(c), k)

    @natif
    def test_native_is_used(self):
        c = CASES[0]
        self.assertIsNotNone(GN.KIT.transform(c.segments, 1, 0, 0, 1, 1.5, 0.5))
        self.assertIsNotNone(GN.KIT.bbox(c.segments))
        self.assertIsNotNone(GN.KIT.flatten(c.segments, 0.01))
        self.assertIsNotNone(GN.qpath_bytes(G.Path([c])))
        self.assertIsNotNone(GN.warped(c.segments, EN.mapping(EN.EnvelopeSpec(), (-50, -50, 50, 50)), 0.01))

    @natif
    def test_hypot(self):
        r = random.Random(4)
        ps = [(r.uniform(-1, 1) * 10 ** r.uniform(-300, 300), 0.0) for _ in range(500)]
        ps += [(x, x * r.uniform(-2, 2)) for x, _ in ps] + [(5e-324, 5e-324), (1.7e308, 1.7e308), (nan, 1.0), (inf, nan), (0.0, -0.0)]
        ps += [(r.uniform(-9, 9), r.uniform(-9, 9)) for _ in range(20000)]
        self.assertEqual([bits(v) for v in GN._mod.geom_hypot(ps)], [bits(math.hypot(*p)) for p in ps])

    def test_objects_are_released(self):
        import sys
        m, c = G.Affine.translation(1.0, 2.0), G.rect(0.5, 0.5, 2.0, 2.0)
        s = c.segments[0]
        before = sys.getrefcount(s), sys.getrefcount(s.p0), sys.getrefcount(s.p1), sys.getrefcount(G.Line)
        for _ in range(100):
            c.transformed(m), G.Contour(c.segments, True).bbox(), c.flatten()
        self.assertEqual(before, (sys.getrefcount(s), sys.getrefcount(s.p0), sys.getrefcount(s.p1), sys.getrefcount(G.Line)))


class Commands(unittest.TestCase):
    def test_distances_are_those_of_geos(self):
        r = random.Random(7)
        for n in (2, 3, 40, 700):
            q = np.array([(r.uniform(0, 50), r.uniform(0, 50)) for _ in range(n)])
            q = np.vstack([q, q[-1:]])                   # un segment nul
            P = np.array([(r.uniform(-20, 70), r.uniform(-20, 70)) for _ in range(300)] + [tuple(q[0])])
            want = shapely.distance(shapely.LineString(q), shapely.points(P)).tolist()
            for kit in (GN.KIT, None):
                with mock.patch.object(GN, 'KIT', kit):
                    self.assertEqual(parallel._Track(q).distances(P).tolist(), want)

    def test_nib_as_one_by_one(self):
        from shapely.geometry import MultiPoint
        c = drawing(3)
        pen, pts = VS.nib(3.0, 30.0, 0.1), c.flatten(0.02)
        if c.closed and math.dist(pts[0], pts[-1]) > 1e-9:
            pts.append(pts[0])
        hulls = [MultiPoint([(p[0] + x, p[1] + y) for p in ab for x, y in pen]).convex_hull for ab in zip(pts, pts[1:])]
        want = pathops._from_shapely(shapely.union_all([h for h in hulls if h.geom_type == 'Polygon' and h.area > 0]))
        self.assertEqual(bits(VS.nib_stroke(G.Path([c]), 3.0)), bits(want))
        self.assertEqual(VS.nib_stroke(G.Path([]), 3.0).contours, [])

    def test_nib_is_quick(self):
        wave = G.Path([G.polyline([(k * 0.05, math.sin(k / 60)) for k in range(4000)])])
        with mock.patch('shapely.geometry.MultiPoint', side_effect=AssertionError('un objet par point')):
            self.assertTrue(VS.nib_stroke(wave, 3.0).contours)

    def test_dims_hold_the_collector(self):
        seen = []
        with mock.patch.object(dims, 'build', side_effect=lambda d: seen.append(memory.collecting())):
            dims.groups([None])
        self.assertEqual(seen, [False])
        self.assertTrue(memory.collecting())


class Undo(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self.close)
        d = Document()
        for k in range(30):
            d.add(Shape(path=G.Path([G.circle((k * 10.0, 0.5), 3.3)])))
        w.canvas.set_document(d)
        w.canvas.select(list(d.iter_leaves()))
        self.states = [self.state()]
        for k in range(9):
            w.canvas.transform_selection(G.Affine.translation(1.1, 0.3))
            self.states.append(self.state())

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def state(self):
        return [bits(x.path) for x in self.w.canvas.doc.iter_leaves()]

    def wait(self):
        end = time.monotonic() + 20
        while self.w._settling is not None and time.monotonic() < end:
            app.processEvents()
        self.assertIsNone(self.w._settling)

    def folded(self, stack):
        from vectordrive.core.document import _own_paths
        return [any(type(p) is not G.Path for p in _own_paths(s[0])) for s in stack]

    def test_next_steps_are_ready(self):
        w = self.w
        self.assertTrue(any(self.folded(w._undo)))
        for k in range(8, -1, -1):
            w.undo()
            self.wait()
            self.assertFalse(any(self.folded(w._undo[-2:])), k)
            self.assertEqual(self.state(), self.states[k])
        self.assertTrue(any(self.folded(w._redo)))        # et le rangement est fait
        for k in range(1, 10):
            w.redo()
            self.wait()
            self.assertFalse(any(self.folded(w._redo[-2:])), k)
            self.assertEqual(self.state(), self.states[k])

    def test_without_waiting(self):
        w = self.w
        w.undo_steps(7)
        self.assertEqual(self.state(), self.states[2])
        w.redo_steps(5)
        self.assertEqual(self.state(), self.states[7])
        w.canvas.select(list(w.canvas.doc.iter_leaves()))
        w.canvas.transform_selection(G.Affine.translation(0.5, 0.0))      # une modification pendant le rangement
        self.assertNotEqual(self.state(), self.states[7])
        self.wait()
        w.undo()
        self.assertEqual(self.state(), self.states[7])

    def test_with_operation_steps(self):
        """Pas du dessin et pas d'opération mêlés : les étapes préparées rendent aussi les parcours, sans calcul."""
        from vectordrive.cam import model, strategies
        w, cp = self.w, self.w.cam_panel
        s = cp.setup()
        s.tools = [model.CamTool(name='F2', diameter=2.0, number=1)]
        model.store(w.canvas.doc, s)
        cp.refresh()
        w.canvas.select(list(w.canvas.doc.iter_leaves())[:1])
        cp.new_operation('gravure', exec_dialog=False)
        w.canvas.select([])

        def now():
            return self.state(), [(o.id, o.depth) for o in cp.setup().operations], [t.op_id for t in cp.toolpaths]
        seen = [now()]
        for k in range(6):
            if k % 2:
                w.canvas.select(list(w.canvas.doc.iter_leaves())[1:])
                w.canvas.transform_selection(G.Affine.translation(1.1, 0.3))
            else:
                cp._select_row(cp.ops, 0)
                dlg = cp.edit_op(exec_dialog=False, take_selection=False)
                apply = dlg.apply
                dlg.apply = lambda dlg=dlg, apply=apply, k=k: (apply(), setattr(dlg.obj, 'depth', 0.3 + k / 10))
                dlg.accept()
                app.processEvents()
            seen.append(now())
        pushes = w._undo_pushes
        with mock.patch.object(strategies, 'compute', side_effect=AssertionError('recalcul')):
            for wait in (self.wait, lambda: None):
                for k in range(5, -1, -1):
                    w.undo()
                    wait()
                    self.assertEqual(now(), seen[k], k)
                for k in range(1, 7):
                    w.redo()
                    wait()
                    self.assertEqual(now(), seen[k], k)
        self.wait()
        self.assertEqual((w._undo_pushes, len(w._redo)), (pushes, 0))      # ranger ne pose pas de pas

    def test_kept_paths_are_capped_at_once(self):
        from vectordrive.ui.mainwin import undo
        with mock.patch.object(self.w, '_cap_paths', wraps=self.w._cap_paths) as cap:
            self.w.undo()
            self.assertIs(cap.call_args.args[0], self.w._redo)
            self.w.redo()
            self.assertIs(cap.call_args.args[0], self.w._undo)
        self.assertGreater(undo.PATHS_MOVES, 0)

    def test_kept_objects_are_frozen(self):
        self.addCleanup(gc.unfreeze)
        gc.unfreeze()
        with memory.bulk(1000):
            keep = [[k] for k in range(5000)]
        self.assertGreaterEqual(gc.get_freeze_count(), len(keep))
        gc.unfreeze()
        with memory.bulk(1000):
            pass
        self.assertEqual(gc.get_freeze_count(), 0)
        self.assertTrue(memory.collecting())


if __name__ == '__main__':
    unittest.main()
