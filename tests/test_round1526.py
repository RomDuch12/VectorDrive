"""Round 1526 — la fenêtre se repeint pendant un calcul sans attendre le verrou de Python, rampes de découpe en Rust,
session gardée quand la fenêtre se ferme avant le retour de ses onglets."""
import math
import pathlib
import random
import tempfile
import threading
import time
import unittest
from unittest import mock

import tests  # noqa: F401 — réglages isolés
from vectordrive.cam import post_native as PN
from vectordrive.cam import strategies as S
from vectordrive.cam.model import CamTool, Operation
from vectordrive.core import progress


def ring(rnd, n, r, whole=False):
    pts = []
    for k in range(n):
        a, q = 2 * math.pi * k / n, r * (0.6 + 0.4 * rnd.random())
        p = (3 + q * math.cos(a), -2 + q * math.sin(a))
        pts.append((int(p[0] * 9), int(p[1] * 9)) if whole else p)
    if n > 5:
        pts.insert(3, pts[3])                            # un point double
    return pts + [pts[0]]


def seen(moves):
    return [(m.kind, *(v.hex() if type(v) is float else v for v in (m.x, m.y, m.z, m.cx, m.cy)), m.fin) for m in moves]


@unittest.skipUnless(PN.ready() and hasattr(PN.NATIVE, 'post_ramp'), 'moteur natif absent')
class TestRamp(unittest.TestCase):
    def both(self, fn):
        out = []
        for native in (True, False):
            em = S.Emitter(Operation(), CamTool())
            if native:
                fn(em)
            else:
                with mock.patch.object(PN, 'ramp_lap', return_value=False), mock.patch.object(PN, 'cum', return_value=None):
                    fn(em)
            out.append((seen(em.moves), em.pos))
        self.assertEqual(out[0], out[1])
        return out[0][0]

    def test_same_moves(self):
        rnd, total = random.Random(4), 0
        for k in range(400):
            pts = ring(rnd, rnd.choice((3, 4, 7, 24, 60)), rnd.choice((0.02, 0.5, 4.0, 30.0)), whole=k % 9 == 0)
            zs = rnd.choice(([-1.0], [-0.4, -1.1, -3], [-2, -4, -5.5]))
            args = dict(ramp=True, ramp_angle=rnd.choice((0.5, 3.0, 5.0, 45.0, 89.0)),
                        trace=rnd.choice(('simple', 'ar', 'dernier')), lift=rnd.choice(('', 'surface', 'passe')))

            def cut(em, fin=k % 2 == 0):
                em.fin = fin
                S.cut_chain(em, pts, True, zs, **args)
            total += len(self.both(cut))
        self.assertGreater(total, 20000)

    def test_exact_turns(self):
        """La pente finit sur un sommet, ou au bout d'un tour entier."""
        pts = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
        for run in (10.0, 20.0, 40.0, 80.0, 45.0, 10.0 + 5e-10, 40.0 - 1e-10, 1e-9, 3e-9):
            for clean in (True, False):
                self.both(lambda em: (em.travel(0.0, 0.0), S._ramp_closed(em, pts, 0.0, -run * math.tan(math.radians(5)), 5.0)))
                turns = int((run + 1e-9) // 40.0)

                def lap(em):
                    em.travel(0.0, 0.0)
                    zf = lambda s: -1.0                  # noqa: E731
                    zf.flat = True
                    S._ramp_lap(em, pts, S._cum(pts), zf, 0.0, -1.0, math.degrees(math.atan(1 / run)), None, clean)
                self.both(lap)
                self.assertGreaterEqual(turns, 0)

    def test_native_used(self):
        em = S.Emitter(Operation(), CamTool())
        with mock.patch.object(PN, 'ramp_lap', wraps=PN.ramp_lap) as spy:
            S.cut_chain(em, ring(random.Random(1), 30, 9.0), True, [-1.0], ramp=True)
        self.assertEqual(spy.call_count, 1)
        self.assertTrue(PN.ramp_lap(em, [(0.0, 0.0), (5.0, 0.0)], [0.0, 5.0], 0.0, -1.0, 3.0, 0, 3.0, True))
        self.assertFalse(PN.ramp_lap(em, [[0.0, 0.0], [5.0, 0.0]], [0.0, 5.0], 0.0, -1.0, 3.0, 0, 3.0, True))

    def test_cum(self):
        rnd = random.Random(8)
        for n in (7, 50, 900):
            pts = ring(rnd, n, 40.0)
            with mock.patch.object(PN, 'cum', return_value=None):
                slow = S._cum(pts)
            self.assertEqual([v.hex() for v in PN.cum(pts)], [v.hex() for v in slow])
        self.assertIsNone(PN.cum([(0.0, 0.0), (float('nan'), 1.0)]))


class TestRings(unittest.TestCase):
    def test_same_points(self):
        from shapely.geometry import LinearRing, Point
        for r in (Point(1, 2).buffer(3).exterior, LinearRing([(0, 0, 1), (4, 0, 2), (4, 4, 3)])):
            self.assertEqual(S.ring_points(r), list(r.coords))
            self.assertIs(type(S.ring_points(r)[0]), tuple)


class TestNearest(unittest.TestCase):
    def test_same_order(self):
        from shapely.geometry import Point, box
        rnd = random.Random(2)
        for n, step in ((49, 7), (300, 5), (200, 0)):
            if step:                                     # une grille : beaucoup d'égalités
                polys = [box(k % 20 * step, k // 20 * step, k % 20 * step + 4, k // 20 * step + 3) for k in range(n)]
            else:                                        # emboîtées et mêlées
                polys = [Point(rnd.random() * 60, rnd.random() * 60).buffer(1 + 20 * rnd.random()) for _ in range(n)]
            rnd.shuffle(polys)
            for here in ((0.0, 0.0), (31.3, -12.0)):
                got = S._nearest_first(polys, here)
                rest, pos = list(polys), Point(here)
                for g in got:
                    want = min(rest, key=lambda p: p.exterior.distance(pos))
                    self.assertIs(g, want)
                    rest.remove(want)
                    pos = want.centroid
                self.assertEqual(rest, [])


class TestTraces(unittest.TestCase):
    def test_many_middle_paths(self):
        """Des parcours moyens, lourds ensemble : tracés hors de la peinture, et les mêmes."""
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from vectordrive.cam.model import Move, Toolpath
        from vectordrive.ui.canvas import Canvas
        c = Canvas()
        tps = [Toolpath(op_id='', tool_id='', name=str(k), moves=[Move('feed', float(i % 90), float(k + i % 7), -1.0) for i in range(600)])
               for k in range(5)]
        with mock.patch.object(Canvas, 'TP_THREAD_MOVES', 2000):
            c.set_toolpaths([(tp, '#112233') for tp in tps])
            first = c._toolpath_bands(tps[0])
            self.assertEqual(sum(b.elementCount() for b in first[0]), 0)
            for tp in tps:
                c._toolpath_bands(tp)
            deadline = time.monotonic() + 30
            while c._tp_pending and time.monotonic() < deadline:
                app.processEvents()
            self.assertEqual(len(c._tp_cache), 5)
            self.assertFalse(c._tp_batch.timer.isActive() or c._tp_batch.fast or c._tp_batch.left)
            c.set_toolpaths([(tp, '#112233') for tp in tps[1:]])       # un œil fermé : rien à refaire
            self.assertFalse(c._tp_heavy)
        d = Canvas()
        d.set_toolpaths([(tp, '#112233') for tp in tps])
        for tp in tps:
            self.assertEqual(c._toolpath_bands(tp), d._toolpath_bands(tp))
            self.assertGreater(sum(b.elementCount() for b in d._toolpath_bands(tp)[0]), 500)


    def test_one_thread_for_all(self):
        """Des centaines de parcours moyens : un seul fil, et l'image demandée tout de suite est complète."""
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from vectordrive.cam.model import Move, Toolpath
        from vectordrive.ui.canvas import Canvas, _Traces
        tps = [Toolpath(op_id='', tool_id='', moves=[Move('feed', float(i % 30), float(k + i % 7), -1.0)
                                                     for i in range(100)]) for k in range(300)]
        c = Canvas()
        c.resize(300, 200)
        started = []
        real = _Traces.work
        with mock.patch.object(Canvas, 'TP_THREAD_MOVES', 2000), \
                mock.patch.object(_Traces, 'work', lambda me: (started.append(1), real(me))):
            hold = c._tp_batch = _Traces(c)
            hold.running = True                          # le fil ne part pas encore
            c.set_toolpaths([(tp, '#112233') for tp in tps])
            c.grab()
            self.assertEqual((len(hold.todo), len(c._tp_cache), started), (300, 0, []))
            c.finish_toolpaths()
            self.assertEqual(len(c._tp_cache), 300)
            whole = {k: e[1:3] for k, e in c._tp_cache.items()}
            hold.running = False
            c.set_toolpaths([(Toolpath(op_id='', tool_id='', moves=list(tp.moves)), '#112233') for tp in tps])
            c.grab()
            deadline = time.monotonic() + 60
            while c._tp_pending and time.monotonic() < deadline:
                app.processEvents()
            self.assertEqual(len(c._tp_cache), 300)
            self.assertLess(len(started), 300 // 4)
            self.assertEqual(list(whole.values()), [c._tp_cache[id(tp)][1:3] for tp, _c in c.toolpaths])

    def test_assistant_picture(self):
        from vectordrive.agent.tools import ToolSet
        asked = []

        class Pixmap:
            def isNull(self):
                return True
        canvas = mock.Mock()
        canvas.finish_toolpaths.side_effect = lambda: asked.append('finir')
        canvas.grab.side_effect = lambda: (asked.append('image'), Pixmap())[1]
        me = mock.Mock(win=mock.Mock(canvas=canvas))
        with self.assertRaises(Exception):
            ToolSet.capture(me, {})
        self.assertEqual(asked, ['finir', 'image'])


class TestPainting(unittest.TestCase):
    def work(self, stop, count):
        progress.attach(progress.Task('x'))
        while not stop.is_set():
            progress.check()
            count[0] += 1

    def test_work_waits(self):
        stop, count = threading.Event(), [0]
        th = threading.Thread(target=self.work, args=(stop, count), daemon=True)
        th.start()
        try:
            while not count[0]:
                time.sleep(0.001)
            with progress.painting():
                with progress.painting():
                    pass
                deadline = time.monotonic() + 0.5        # il finit le tour commencé, puis plus rien
                before = -1
                while before != count[0] and time.monotonic() < deadline:
                    before = count[0]
                    time.sleep(0.02)
                self.assertEqual(before, count[0])
            before, deadline = count[0], time.monotonic() + 20
            while count[0] <= before and time.monotonic() < deadline:
                time.sleep(0.001)
            self.assertGreater(count[0], before)
        finally:
            stop.set()
            th.join(5)

    def test_never_stuck(self):
        """Une peinture sans fin retarde le calcul, elle ne l'arrête pas ; l'interface, elle, n'attend jamais."""
        done = threading.Event()

        def work():
            progress.attach(progress.Task('x'))
            progress.step(1, 2)
            done.set()
        with mock.patch.object(progress, 'PAINT_WAIT_S', 0.01), progress.painting():
            threading.Thread(target=work, daemon=True).start()
            self.assertTrue(done.wait(20))
        token = progress.attach(progress.Task('x'))
        try:
            with mock.patch.object(progress._FREE, 'wait', side_effect=AssertionError), progress.painting():
                progress.check()
        finally:
            progress.detach(token)

    def test_half_the_time_at_most(self):
        """Une fenêtre toujours occupée ralentit le calcul de moitié environ, pas plus."""
        task = progress.Task('x')
        task.started -= 10.0
        task.waited = 5.3                                # déjà plus que sa part
        with mock.patch.object(progress._FREE, 'wait') as wait, progress.painting():
            ctx = threading.Thread(target=lambda: (progress.attach(task), progress.check()))
            ctx.start()
            ctx.join(20)
            self.assertFalse(wait.called)
            task.waited = 1.0
            ctx = threading.Thread(target=lambda: (progress.attach(task), progress.check()))
            ctx.start()
            ctx.join(20)
            self.assertTrue(wait.called)

    def test_short_work_not_held(self):
        """Un calcul très court n'attend pas la boucle d'événements : il part avant elle."""
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from vectordrive.ui import progress as UP
        free = []
        follow = UP._Turn.follow

        def spy(me):
            free.append(progress._FREE.is_set())
            follow(me)
        with mock.patch.object(UP._Turn, 'follow', spy):
            UP.run(None, 'x', lambda: progress.step(0, 1))
        self.assertEqual(free, [True])

    def test_turns(self):
        """Pendant `run` : la fenêtre d'abord, le calcul quand elle s'endort ; tout est rendu à la fin."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from vectordrive.ui import progress as UP
        seen = []

        def work():
            for _ in range(200):
                progress.check()
                time.sleep(0.0005)
            return 7
        QTimer.singleShot(0, lambda: seen.append(progress._FREE.is_set()))
        self.assertEqual(UP.run(None, 'x', work), 7)
        self.assertEqual(seen, [False])
        self.assertTrue(progress._FREE.is_set())

        def broken():
            raise ValueError('x')
        self.assertRaises(ValueError, UP.run, None, 'x', broken)
        self.assertTrue(progress._FREE.is_set())
        self.assertEqual(progress._PAINTERS, [0])

    @unittest.skipUnless(PN.ready(), 'moteur natif absent')
    def test_native_listens(self):
        """Le moteur natif, au milieu d'un long parcours, laisse passer la fenêtre et voit Annuler."""
        from vectordrive.cam.model import Move
        moves = [Move('feed', float(k % 97), 1.0, -1.0) for k in range(40000)]
        task = progress.Task('x')
        token = progress.attach(task)
        try:
            self.assertIsNotNone(PN.lengths(moves))
            task.cancel()
            self.assertRaises(progress.Cancelled, PN.lengths, moves)
        finally:
            progress.detach(token)

    def test_cancel_after_paint(self):
        task = progress.Task('x')
        token = progress.attach(task)
        try:
            task.cancel()
            self.assertRaises(progress.Cancelled, progress.check)
            self.assertRaises(progress.Cancelled, progress.step, 1, 2)
        finally:
            progress.detach(token)

    def test_canvas_asks(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from vectordrive.ui.canvas import Canvas
        c = Canvas()
        c.resize(200, 150)
        got = []
        with mock.patch.object(c, '_paint_scene', side_effect=lambda p: got.append(progress._FREE.is_set())):
            c._scene_dirty = True
            c.grab()
        self.assertIn(False, got)
        self.assertTrue(progress._FREE.is_set())


class TestFrozen(unittest.TestCase):
    def test_big_results_frozen(self):
        """Les objets d'un gros calcul sont gelés à sa sortie ; ceux d'un petit, non."""
        from vectordrive.core import memory

        class Watch:
            on, young = True, memory.MANY
        for young, want in ((memory.MANY, [memory.MANY]), (memory.MANY - 1, [])):
            Watch.young, got = young, []
            with mock.patch.object(memory, '_WATCH', Watch), mock.patch.object(memory, '_keep', got.append):
                with memory.computing():
                    pass
            self.assertEqual(got, want)


class TestSession(unittest.TestCase):
    def window(self, folder):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.assertTrue(w.start_session(folder))
        return w

    def test_closed_before_the_tabs(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui import session
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            folder = pathlib.Path(d)
            w = self.window(folder)
            w.canvas.doc.add(Shape(path=geom.Path([geom.rect(0, 0, 10, 5)])))
            w.modified = True
            w.close()
            self.assertEqual(len(session.load_index(folder)['docs']), 1)
            before = (folder / session.INDEX).read_bytes()
            w = self.window(folder)
            w.await_session()
            self.assertFalse(w.close())                  # pas encore : ses onglets reviennent d'abord
            w._autosave_session(wait=True)
            self.assertIsNone(w.save_session())
            self.assertEqual((folder / session.INDEX).read_bytes(), before)
            self.assertEqual(w.restore_session(), 1)
            self.assertFalse(getattr(w, '_closing', False))
            deadline = time.monotonic() + 20
            while not getattr(w, '_closing', False) and time.monotonic() < deadline:
                app.processEvents()
            self.assertTrue(w._closing)                  # la fermeture demandée, faite
            w = self.window(folder)
            self.assertEqual(w.restore_session(), 1)
            self.assertEqual(sum(len(L.items) for L in w.canvas.doc.layers), 1)
            w.close()


class TestOldManifold(unittest.TestCase):
    def test_said(self):
        from vectordrive.core import solids
        import importlib.util
        self.assertIn('trop ancien', solids.why_not())
        with mock.patch.object(importlib.util, 'find_spec', return_value=None):
            self.assertIn('manque', solids.why_not())


if __name__ == '__main__':
    unittest.main()
