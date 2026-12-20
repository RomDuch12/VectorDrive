"""Round rsegments : les très longs segments découpés par paquets (demande du 19/12, « Segments très long découpe »).
L'étape liée (`cam/linkprev.remaining_only`) ne garde que les segments ; leurs morceaux de 0,5 mm sont coupés par
paquets comptés en morceaux, un long segment à cheval sur plusieurs : mêmes morceaux au bit près que `_pieces`, mêmes
tuiles, mêmes mouvements, et une pointe de mémoire qui ne suit plus la longueur. Même chose pour les points du contrôle
des boucles intérieures (`strategies._Prints`) et du repli Python de la relecture (`postcheck.samples`)."""
import gc
import math
import os
import random
import tempfile
import tracemalloc
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsegments.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np  # noqa: E402
from shapely.geometry import Point  # noqa: E402

from vectordrive.cam import linkprev as L  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import postcheck as PC  # noqa: E402
from vectordrive.cam import segdist_native as SN  # noqa: E402
from vectordrive.cam import stamp_native as NS  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import progress  # noqa: E402

F2 = M.CamTool(name='f2', kind='fraise', diameter=2.0, step_down=0.3)
CONE = M.CamTool(name='k', kind='conique', diameter=6.0, tip=0.6, angle=30.0, step_down=0.5)
SETUP = M.CamSetup(tools=[F2, CONE])


def path(tool, moves):
    start = [M.Move('rapid', 0, 0, 2.0), M.Move('plunge', 0, 0, -0.1)]
    return M.Toolpath(op_id='p', tool_id=tool.id, moves=start + moves)


def passes(tool, n, w, z=-0.2, pitch=0.1):
    """n passes droites de w mm sur une bande étroite."""
    mv = []
    for k in range(n):
        y, (a, b) = (k % 20) * pitch, ((w, 0.0) if k % 2 else (0.0, w))
        mv += [M.Move('feed', a, y, z), M.Move('feed', b, y, z)]
    return path(tool, mv)


def mixed(seed, tool=CONE, n=60, big=400.0):
    """Petits segments, plongées droites, passes de finition, arcs, et de très longs segments en biais ou droits."""
    rnd = random.Random(seed)
    mv, x, y, z = [], 0.0, 0.0, -0.1
    for _ in range(n):
        kind = rnd.random()
        if kind < 0.1:
            x, y = rnd.uniform(-big, big), rnd.choice((y, rnd.uniform(-20, 20)))
        elif kind < 0.2:
            z = -rnd.uniform(0.01, 0.4)
        elif kind < 0.25:
            mv.append(M.Move('arc_ccw', x + 2.0, y, z, x + 1.0, y))
            x += 2.0
            continue
        elif kind < 0.3:
            mv.append(M.Move('rapid', x, y, 2.0))
            continue
        else:
            x, y = x + rnd.uniform(-0.6, 0.6), y + rnd.choice((0.0, -0.0, rnd.uniform(-0.6, 0.6)))
        mv.append(M.Move('feed', x, y, z, fin=rnd.random() < 0.2))
    return path(tool, mv)


def print_of(tp):
    return [(m.kind, repr(m.x), repr(m.y), repr(m.z), m.fin) for m in tp.moves], tp.warnings


def peak_of(fn):
    gc.collect()
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        out = fn()
        return tracemalloc.get_traced_memory()[1] - base, out
    finally:
        tracemalloc.stop()


class Cuts(unittest.TestCase):
    """Les morceaux coupés par paquets : ceux de `_pieces`, au bit près, quelle que soit la taille des paquets."""

    def test_same_pieces_whatever_the_packet(self):
        for seed in range(12):
            tp = mixed(seed)
            ref = L._pieces(tp, 0.005)
            P = np.array([a + b for a, b, _k in ref], dtype=float).reshape(-1, 6)
            K = [(1 if k.startswith('plunge') else 0) | (2 if k.endswith('+') else 0) for _a, _b, k in ref]
            cuts = L._cuts(tp, 0.005)
            self.assertEqual(len(cuts), len(ref))
            self.assertLess(len(cuts.S) * 3, len(ref), 'de longs segments')
            for size in (7, 64, 1000, 10 ** 7):
                parts = list(cuts.packets(size))
                self.assertLessEqual(max(len(p) for _c, p in parts), size)
                self.assertEqual([c for c, _p in parts], list(range(0, len(ref), size)))
                self.assertEqual(np.concatenate([p.P for _c, p in parts]).tobytes(), P.tobytes(), (seed, size))
                self.assertEqual(np.concatenate([p.K for _c, p in parts]).tolist(), K)

    def test_one_segment_over_many_packets(self):
        cuts = L._cuts(path(CONE, [M.Move('feed', 3000.0, 1.0, -0.2)]), 0.005)
        self.assertEqual(len(cuts.S), 2)                 # la plongée et un segment de 3 m
        self.assertEqual(len(cuts), 6002)
        self.assertEqual([len(p) for _c, p in cuts.packets(2500)], [2500, 2500, 1002])

    def test_empty(self):
        cuts = L._cuts(M.Toolpath(op_id='v', tool_id='x'), 0.005)
        self.assertEqual((len(cuts), list(cuts.packets()), cuts.part(0, 5).P.shape), (0, [], (0, 6)))

    def test_same_tiles(self):
        """Mêmes tuiles, même origine, même pas que morceau par morceau (segments droits, en biais, pas qui grandit)."""
        for seed in range(12):
            tp = mixed(seed, big=60.0)
            ref = L._pieces(tp, 0.005)
            for cells in (L.MAX_TILE_CELLS, 40 * L.TILE * L.TILE):
                with mock.patch.object(L, 'MAX_TILE_CELLS', cells), mock.patch.object(L, 'ROWS', 50):
                    a, b = L._Tiles(ref, CONE, 0.0375), L._Tiles(L._cuts(tp, 0.005), CONE, 0.0375)
                self.assertEqual((a.x0, a.y0, a.res, a.coarse), (b.x0, b.y0, b.res, b.coarse))
                self.assertEqual(list(a.tiles), list(b.tiles))

    def test_cancel_between_packets(self):
        cuts = L._cuts(passes(CONE, 4, 100.0), 0.005)
        with mock.patch.object(progress, 'check', side_effect=progress.Cancelled):
            with self.assertRaises(progress.Cancelled):
                list(cuts.packets(100))


class Aberrant(unittest.TestCase):
    """Une coordonnée impossible : le calcul s'arrête et le panneau FAO dit quoi chercher."""

    @staticmethod
    def far(*xs):
        return path(CONE, [M.Move('feed', x, 0.0, -0.2) for x in xs])

    def test_refused(self):
        op = M.Operation(kind='vcarve', name='V', tool_id=CONE.id, depth=0.4, safe_z=2.0, clear_z=0.5)
        for xs in ((5, 1e20, 10), (5, 1e20, 5, 10), (5, 1e12, 10), (5, 1e308, 10)):
            with self.assertRaisesRegex(ValueError, 'coordonnée aberrante'):
                L.remaining_only(self.far(*xs), [passes(F2, 2, 10.0)], SETUP, op)

    def test_not_finite_as_before(self):
        for v in (math.nan, math.inf, -math.inf):
            with self.assertRaisesRegex(ValueError, 'coordonnée non finie') as got:
                L._cuts(self.far(5, v, 10), 0.005)
            self.assertIs(type(got.exception), ValueError)

    def test_limit(self):
        self.assertEqual(len(L._cuts(self.far(499e6), 0.005)), 998_000_001)      # (la plongée et 499 km)
        with self.assertRaises(L.AberrantCoordinate):
            L._cuts(self.far(501e6), 0.005)

    def test_said_in_the_panel(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()

        def clean():
            w.modified = False
            w.close()
            w.deleteLater()
            app.processEvents()
        self.addCleanup(clean)
        doc = w.canvas.doc
        square = geom.polyline([(0, 0), (20, 0), (20, 20), (0, 20)], closed=True)
        doc.active_layer.items.append(Shape(path=geom.Path([square])))
        f2, k = (M.CamTool(name=t.name, kind=t.kind, diameter=t.diameter, tip=t.tip, angle=t.angle) for t in (F2, CONE))
        setup = M.CamSetup(tools=[f2, k], operations=[
            M.Operation(kind='poche', name='P', tool_id=f2.id, depth=0.4),
            M.Operation(kind='gravure', name='G', tool_id=k.id, depth=0.2, link_previous=True)])
        M.store(doc, setup)
        panel = w.cam_panel
        real = S.compute

        def wrong(d, s, op, *a, **kw):
            tp = real(d, s, op, *a, **kw)
            if op.link_previous:
                tp.moves.append(M.Move('feed', 1e20, 0.0, -0.2))
            return tp
        self.addCleanup(S._TP_CACHE.clear)
        S._TP_CACHE.clear()
        with mock.patch.object(S, 'compute', wrong):
            for run in (panel.compute, lambda: panel.compute_op(panel.setup().operations[1]),
                        lambda: panel._whole_again([], {panel.setup().operations[1].id})):
                panel.info.setText('')
                with self.assertRaises(L.AberrantCoordinate):
                    run()
                self.assertIn('distance impossible', panel.info.text())
                self.assertFalse(panel._computing)
        self.assertEqual(panel.toolpaths, [])
        self.assertEqual(len(panel.compute()), 2)        # la coordonnée corrigée : calculé
        panel.info.setText('')
        S._TP_CACHE.clear()
        with mock.patch.object(S, 'compute', wrong), self.assertRaises(L.AberrantCoordinate):
            panel.compute_op(panel.setup().operations[0])    # la liée d'après, refaite avec elle
        self.assertIn('distance impossible', panel.info.text())


class Linked(unittest.TestCase):
    """`remaining_only` : mêmes mouvements avec de petits paquets et d'un seul tenant ; pointe bornée."""

    def run_one(self, tp, prev, rows=None):
        op = M.Operation(kind='vcarve', name='V', tool_id=CONE.id, depth=0.4, safe_z=2.0, clear_z=0.5)
        with mock.patch.object(L, 'ROWS', rows or L.ROWS), mock.patch.object(L, 'NATIVE_CHUNK', rows or L.NATIVE_CHUNK):
            return L.remaining_only(tp, prev, SETUP, op)

    def same_moves(self, seeds, big):
        for seed in seeds:
            tp, prev = mixed(seed, big=big), [passes(F2, 20, big / 2, -0.15, 0.8)]
            whole = self.run_one(tp, prev, 10 ** 7)      # tous les morceaux d'un coup
            self.assertIn('% du parcours gardé', ' '.join(whole.warnings))
            for rows in (37, 5000):
                self.assertEqual(print_of(self.run_one(tp, prev, rows)), print_of(whole), (seed, rows))

    def test_same_moves_native(self):
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent')
        self.same_moves(range(4), 200.0)

    def test_same_moves_numpy(self):
        with mock.patch.object(NS, 'NATIVE', None):
            self.same_moves((1,), 10.0)

    def test_memory_does_not_follow_the_length(self):
        """Autant de segments, huit fois plus longs : la même pointe (avant : 160 octets de plus par morceau)."""
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent : trop long')
        peaks, sizes = [], []
        with mock.patch.object(L, 'ROWS', 4096), mock.patch.object(L, 'NATIVE_CHUNK', 4096):
            for n, w in ((40, 250.0), (320, 250.0)):     # même carte, huit fois plus de morceaux
                tp, prev = passes(CONE, n, w), [passes(F2, 40, w, -0.5)]
                op = M.Operation(kind='vcarve', name='V', tool_id=CONE.id, depth=0.4, safe_z=2.0, clear_z=0.5)
                peak, _out = peak_of(lambda: L.remaining_only(tp, prev, SETUP, op))
                peaks.append(peak)
                sizes.append(len(L._cuts(tp, 0.005)))
        self.assertGreater(sizes[1], 7 * sizes[0])
        self.assertLess(peaks[1] - peaks[0], 16 * (sizes[1] - sizes[0]), (peaks, sizes))


def old_samples(A, B, step, most):
    """`postcheck.samples` (Python) d'avant ce round : la référence."""
    n = np.maximum(1, np.ceil(np.linalg.norm(B - A, axis=1) / step).astype(int))
    idx = np.repeat(np.arange(len(A)), n + 1)
    t = np.concatenate([np.linspace(0.0, 1.0, k + 1) for k in n])
    P = A[idx] + (B[idx] - A[idx]) * t[:, None]
    return P[::int(math.ceil(len(P) / most))] if len(P) > most else P


class Samples(unittest.TestCase):
    """Le repli Python de la relecture : seuls les points gardés sont calculés."""

    def test_same_points(self):
        rng = np.random.default_rng(3)
        with mock.patch.object(SN, 'NATIVE', None):
            for most in (10 ** 6, 1000, 37):
                A = rng.uniform(-50, 50, (60, 3))
                B = A + rng.uniform(-1, 1, (60, 3)) * rng.choice((0.0, 0.3, 80.0), (60, 1))
                with mock.patch.object(PC, 'MAX_POINTS', most):
                    self.assertEqual(PC.samples(A, B).tobytes(), old_samples(A, B, PC.STEP, most).tobytes(), most)

    def test_memory_bounded(self):
        A = np.zeros((200, 3))
        B = A + (3000.0, 0.0, 0.0)                       # 1,2 million de points, 1 000 gardés
        with mock.patch.object(SN, 'NATIVE', None), mock.patch.object(PC, 'MAX_POINTS', 1000):
            peak, P = peak_of(lambda: PC.samples(A, B))
        self.assertLessEqual(len(P), 1000)
        self.assertLess(peak, 2_000_000)


class Prints(unittest.TestCase):
    """Le contrôle des boucles intérieures : mêmes réponses, les points des longs segments pris à la demande."""

    def answers(self, tps, long, chunk=500_000):
        with mock.patch.object(S, 'PRINT_LONG', long), mock.patch.object(S, 'PRINT_CHUNK', chunk):
            p = S._Prints(SETUP, tps, 0.05, 3.0)
            out = []
            for x, y, r in ((0, 0, 3), (40, 1, 2), (-30, 5, 4), (90, -12, 1), (500, 500, 2)):
                q = Point(x, y).buffer(r)
                pts = [P for P in p.points(q.bounds, -0.05)]
                pts = sorted(map(tuple, np.vstack(pts).tolist())) if pts else []
                out.append((pts, p.touches(q, -0.01, 3.0), p.covers(x, y, -0.1), p.deepest_in(q),
                            p.left_full(-0.1, Point(x, y).buffer(0.6), 0.05)))
            return out

    def test_same_answers(self):
        seen = set()
        for seed in range(6):
            tps = [mixed(seed, big=100.0), passes(F2, 3, 100.0)]
            whole = self.answers(tps, 10 ** 9)           # tous les points gardés, comme avant
            self.assertEqual(self.answers(tps, 1), whole, seed)
            self.assertEqual(self.answers(tps, 64, 50), whole, seed)
            seen.update(a[1] for a in whole)
        self.assertEqual(seen, {True, False})

    def test_long_segments_not_spread(self):
        peak, p = peak_of(lambda: S._Prints(SETUP, [passes(F2, 10, 3000.0)], 0.01, 3.0))   # 6 millions de points
        self.assertLess(peak, 1_000_000)
        self.assertLess(len(p.P), 200)
        self.assertEqual(p.deepest_in(Point(1500, 1).buffer(0.5)), -0.2)


if __name__ == '__main__':
    unittest.main()
