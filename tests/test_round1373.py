"""Round « rgelfao » (demande du 15/12 : « en ciblant les lags de certaines fonctions qui donnent l'impression que vd
ne répond pas et windows propose de kill or wait ») — FAO 2D : les liaisons basses au-dessus des zones vidées
(`apply_faced_all`) gardées et faites d'avance dans le fil de calcul, la vérification avant l'écriture et les
contours de la simulation dans le fil de calcul, le fil de l'interface servi plus souvent pendant un calcul Python, la fenêtre
Programme qui retrouve les opérations dans le texte entier et ne se met à jour qu'une fois quand elle est montrée.
Toujours les mêmes parcours, le même programme."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgelfao.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _posts  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.cam.model import CamSetup, CamTool, Operation  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : les liaisons basses refaites à chaque fois dans le fil de l’interface (rgelfao)'
LOOSE = 1.5                                              # retard toléré du minuteur de 50 ms (machine chargée)


def square(x, y, w=5.0):
    return Shape(path=geom.Path([geom.rect(x, y, w, w)]), tool=0)


def snap(tps) -> list:
    """Les mouvements de chaque parcours, comparables."""
    return [[(m.kind, round(m.x, 9), round(m.y, 9), round(m.z, 9)) for m in tp.moves] for tp in tps]


class Ticks:
    """Minuteur de 50 ms : le plus grand écart entre deux tops pendant `fn()` (le fil de l'interface bloqué)."""

    def __init__(self):
        self.timer = QTimer()
        self.timer.setInterval(50)
        self.timer.timeout.connect(lambda: self.stamps.append(time.perf_counter()))
        self.stamps = []

    def gap(self, fn):
        done = {}

        def go():
            try:
                done['r'] = fn()
            finally:
                done['t'] = time.perf_counter()
        self.stamps = [time.perf_counter()]
        self.timer.start()
        QTimer.singleShot(0, go)
        while 't' not in done:
            app.processEvents()
            time.sleep(0.001)
        while time.perf_counter() - done['t'] < 0.12:
            app.processEvents()
            time.sleep(0.001)
        self.timer.stop()
        st = [s for s in self.stamps if s <= done['t']] + [next((s for s in self.stamps if s > done['t']), done['t'])]
        return max((b - a for a, b in zip(st, st[1:])), default=0.0), done.get('r')


class Faced(unittest.TestCase):
    """Plaque 100 × 100 : deux poches (fraise de 10), puis des gravures dedans et dehors, au fond des poches."""

    def setUp(self):
        self.assertTrue(hasattr(S, 'faced_warm'), BEFORE)
        S.faced_clear()
        self.addCleanup(S.faced_clear)
        self.z1, self.z2 = square(0, 0, 40), square(50, 0, 40)
        self.items = [square(5, 5), square(25, 25), square(55, 5), square(75, 25), square(85, 85)]
        doc = Document()
        doc.plate = Plate(100, 100)
        doc.layers = [Layer(name='A', items=[self.z1, self.z2] + self.items)]
        self.doc = doc
        self.setup = CamSetup(tools=[CamTool(id='p', name='P', kind='fraise', diameter=10.0, step_down=1.0),
                                     CamTool(id='g', name='G', kind='fraise', diameter=2.0)])
        k = {'safe_z': 3.0, 'safe_z_faced': 0.2, 'z_start': -2.0}
        self.setup.operations = [
            Operation(name='poche 1', kind='poche', tool_id='p', depth=2.0, items=[self.z1.id]),
            Operation(name='poche 2', kind='poche', tool_id='p', depth=2.0, items=[self.z2.id]),
            Operation(name='g1', kind='gravure', tool_id='g', depth=0.2, items=[i.id for i in self.items[:3]], **k),
            Operation(name='g2', kind='gravure', tool_id='g', depth=0.2, items=[i.id for i in self.items[2:]], **k)]

    def fresh(self) -> list:
        """Les parcours calculés un à un, sans leurs liaisons basses (des objets neufs à chaque fois)."""
        return [S.compute(self.doc, self.setup, o) for o in self.setup.operations]

    def test_low_clearances_same_with_the_cache_and_made_once(self):
        tps = self.fresh()
        S.apply_faced_all(self.setup, tps)
        first = snap(tps)
        lows = {round(m.z, 3) for tp in tps[2:] for m in tp.moves if m.kind == 'rapid'}
        self.assertIn(0.2, lows)                                             # des liaisons basses ont bien été faites
        made = dict(S.FACED_MADE)
        for _ in range(3):                                                   # refaites : rien de neuf, les mêmes
            S.apply_faced_all(self.setup, tps)
            self.assertEqual(snap(tps), first)
        self.assertEqual(S.FACED_MADE, made)
        S.faced_clear()                                                      # sans le cache : les mêmes
        S.apply_faced_all(self.setup, tps)
        self.assertEqual(snap(tps), first)
        with mock.patch.object(S, 'FACED_COORDS', 1):                        # cache borné : un seul gardé, les mêmes
            S.faced_clear()
            S.apply_faced_all(self.setup, tps)
            self.assertLessEqual(len(S._FACED), 1)
            self.assertEqual(snap(tps), first)

    def test_warmed_in_a_thread_then_nothing_left_to_make(self):
        ref = self.fresh()
        S.apply_faced_all(self.setup, ref)
        S.faced_clear()
        tps = self.fresh()
        self.assertTrue(S.faced_due(self.setup, tps))
        self.assertEqual(S.faced_warm(self.setup, tps, dry=True), 1)        # il en manque : un fil à lancer
        got = {}
        th = threading.Thread(target=lambda: got.setdefault('n', S.faced_warm(self.setup, tps)))
        th.start()
        th.join()
        self.assertGreaterEqual(got['n'], 1)
        self.assertEqual(S.faced_warm(self.setup, tps, dry=True), 0)        # tout est prêt : rien à lancer
        made = dict(S.FACED_MADE)
        S.apply_faced_all(self.setup, tps)
        self.assertEqual(S.FACED_MADE, made)                                 # rien de refait dans l'interface
        self.assertEqual(snap(tps), snap(ref))                               # les mêmes parcours
        self.assertEqual([tp.warnings for tp in tps], [tp.warnings for tp in ref])

    def test_nothing_due_without_a_low_clearance(self):
        for o in self.setup.operations:
            o.safe_z_faced = 0.0
        self.assertFalse(S.faced_due(self.setup, self.fresh()))


def old_path_seconds(tp, setup, spec=None) -> float:
    """`timing.path_seconds` d'avant (v1.224.0), pour comparer au bit près."""
    import math
    from vectordrive.cam import timing as TM
    from vectordrive.cam.model import arc_points
    spec = spec or TM.TimingSpec()
    op = next((o for o in setup.operations if o.id == tp.op_id), None)
    tool = setup.tool(tp.tool_id)
    total = 0.0
    run_len, run_speed, run_dir = 0.0, 0.0, None
    cos_lim = math.cos(math.radians(spec.corner))
    prev = None
    feeds = getattr(tp, 'feeds', None)
    feeds = feeds if feeds and len(feeds) == len(tp.moves) else None
    for k, m in enumerate(tp.moves):
        here = (m.x, m.y, m.z)
        if prev is None:
            prev = here
            continue
        if feeds is not None and m.kind != 'rapid' and feeds[k] > 0:
            speed = feeds[k] / 60.0
        else:
            speed = TM._speeds(m, prev, op, tool, spec) / 60.0
        pts = [prev] + (arc_points(prev, m, 0.05) if getattr(m, 'is_arc', False) else [here])
        for a, b in zip(pts, pts[1:]):
            d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            L = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)
            if L < 1e-9:
                continue
            u = (d[0] / L, d[1] / L, d[2] / L)
            smooth = run_dir is not None and abs(speed - run_speed) < 1e-9 and \
                u[0] * run_dir[0] + u[1] * run_dir[1] + u[2] * run_dir[2] >= cos_lim
            if smooth:
                run_len += L
            else:
                total += TM.run_time(run_len, run_speed, spec.accel)
                run_len, run_speed = L, speed
            run_dir = u
        prev = here
    return total + TM.run_time(run_len, run_speed, spec.accel)


def old_polylines(tp, tol: float = 0.02) -> list:
    """`Toolpath.polylines` d'avant (v1.224.0)."""
    from vectordrive.cam.model import arc_points
    out, prev = [], None
    for m in tp.moves:
        kind = 'rapid' if m.kind == 'rapid' else 'feed'
        if prev is None:
            prev = (m.x, m.y, m.z)
            continue
        pts = arc_points(prev, m, tol) if m.is_arc else [(m.x, m.y, m.z)]
        if out and out[-1][0] == kind:
            out[-1][1].extend(pts)
        else:
            out.append((kind, [prev] + pts))
        prev = (m.x, m.y, m.z)
    return out


class Timing(unittest.TestCase):
    """Le temps estimé et les tracés d'affichage, refaits plus vite : les mêmes, au bit près."""

    def paths(self):
        import random
        from vectordrive.cam.model import Move, Toolpath
        rnd = random.Random(15)
        setup = CamSetup(tools=[CamTool(id='a', name='A', diameter=2.0, feed=900.0, plunge=150.0, finish_feed=300.0),
                                CamTool(id='b', name='B', diameter=1.0)])
        setup.operations = [Operation(id='o1', name='o1', kind='contour', tool_id='a', feed=0.0),
                            Operation(id='o2', name='o2', kind='poche', tool_id='b', feed=700.0, plunge=0.0,
                                      feed_frame='finition', finish_feed=250.0)]
        out = []
        for op_id, tool_id in (('o1', 'a'), ('o2', 'b'), ('o2', 'a'), ('nul', 'b')):
            moves, x, y, z = [Move('rapid', 0.0, 0.0, 5.0)], 0.0, 0.0, 5.0
            for _ in range(3000):
                r = rnd.random()
                if r < 0.08:
                    z = 5.0
                    moves.append(Move('rapid', x, y, z))
                elif r < 0.16:
                    z = -rnd.choice((0.2, 0.5, 1.0))
                    moves.append(Move('plunge', x, y, z))
                elif r < 0.22:
                    z -= 0.1
                    moves.append(Move('feed', x, y, z))                     # plongée sans en avoir le nom
                elif r < 0.34:
                    cx, cy = x + rnd.uniform(-3, 3), y + rnd.uniform(-3, 3)
                    x, y = x + rnd.uniform(-2, 2), y + rnd.uniform(-2, 2)
                    moves.append(Move(rnd.choice(('arc_cw', 'arc_ccw')), x, y, z, cx, cy))
                elif r < 0.40:
                    moves.append(Move('feed', x, y, z))                     # nul
                else:
                    step = rnd.choice((0.001, 0.3, 2.0))
                    a = rnd.choice((0.0, 0.05, 0.4, 1.6))
                    x, y = x + step * (1 - a), y + step * a
                    moves.append(Move('feed', x, y, z, fin=rnd.random() < 0.3))
            tp = Toolpath(op_id, tool_id, moves=moves, name=op_id)
            out.append(tp)
        read = Toolpath('o1', 'a', moves=list(out[0].moves), name='lu')
        read.feeds = [rnd.choice((0.0, 500.0, 1300.0)) for _ in read.moves]    # programme relu : ses avances
        return setup, out + [read]

    def test_same_seconds_to_the_bit(self):
        from vectordrive.cam import timing as TM
        self.assertTrue(hasattr(TM, '_ARCS'), BEFORE)
        setup, tps = self.paths()
        for spec in (TM.TimingSpec(), TM.TimingSpec(rapid=4000.0, accel=0.0, corner=40.0)):
            for tp in tps:
                self.assertEqual(TM.path_seconds(tp, setup, spec), old_path_seconds(tp, setup, spec), tp.name)
            self.assertEqual(TM.estimate(tps, setup, spec)['total'],
                             TM.estimate(tps, setup, spec, seconds=old_path_seconds)['total'])

    def test_same_polylines(self):
        from vectordrive.cam import model
        self.assertTrue(hasattr(model, '_ARC_KINDS'), BEFORE)
        _setup, tps = self.paths()
        for tp in tps:
            for tol in (0.005, 0.02, 0.5):
                self.assertEqual(tp.polylines(tol), old_polylines(tp, tol))


class Base(unittest.TestCase):
    """Le panneau FAO : deux poches, puis deux gravures au fond des poches (liaisons basses), post d'essai ISO."""

    def setUp(self):
        from vectordrive.cam import model
        from vectordrive.ui.main_window import MainWindow
        self.assertTrue(hasattr(S, 'faced_warm'), BEFORE)
        S.faced_clear()
        self.addCleanup(S.faced_clear)
        cm = _posts.registered('essai_iso')
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        self.w = MainWindow()
        self.w.resize(1400, 900)
        self.w.show()
        app.processEvents()
        self.addCleanup(self.close)
        self.p, self.prog = self.w.cam_panel, self.w.program_panel
        doc = self.w.canvas.doc
        zones = [Shape(path=geom.Path([geom.rect(x, 0, 30, 30)]), tool=0) for x in (0, 40)]
        marks = [Shape(path=geom.Path([geom.rect(x + 4, y + 4, 4, 4)]), tool=0) for x in (0, 40) for y in (0, 15)]
        for sh in zones + marks:
            doc.add(sh)
        s = self.p.setup()
        p = model.CamTool(name='Fraise 10', diameter=10.0, number=1, cut_length=10, step_down=1.0)
        g = model.CamTool(name='Cyl 1', diameter=1.0, number=2, cut_length=6, step_down=0.5)
        s.tools = [p, g]
        s.post = 'essai_iso'
        k = {'safe_z': 3.0, 'safe_z_faced': 0.2, 'z_start': -2.0}
        s.operations = [model.Operation(name='Poche A', kind='poche', tool_id=p.id, depth=2.0, items=[zones[0].id]),
                        model.Operation(name='Poche B', kind='poche', tool_id=p.id, depth=2.0, items=[zones[1].id]),
                        model.Operation(name='Gravé é', kind='gravure', tool_id=g.id, depth=0.2,
                                        items=[m.id for m in marks[:2]], **k),
                        model.Operation(name='Gravé 2', kind='gravure', tool_id=g.id, depth=0.2,
                                        items=[m.id for m in marks], **k)]
        self.p._fill_posts()
        self.p.save(s)
        self.p.compute()
        app.processEvents()

    def close(self):
        for t in (getattr(self.prog, 'rapid_timer', None), getattr(self.prog, 'timer', None)):
            if t is not None:
                t.stop()
        box = getattr(self.p, 'done_box', None)
        if box is not None:
            box.close()
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def runs(self):
        """`progress.run` suivi : (fonction lancée, `_computing` du panneau pendant ce temps)."""
        from vectordrive.ui import progress
        real, calls = progress.run, []

        def spy(parent, title, fn, *a, **k):
            calls.append((getattr(fn, '__name__', ''), getattr(self.p, '_computing', False),
                          threading.current_thread() is threading.main_thread()))
            return real(parent, title, fn, *a, **k)
        return mock.patch.object(progress, 'run', side_effect=spy), calls

    def program(self) -> list:
        return [(n, t) for n, t in self.p.program_preview()['files']]


class Panel(Base):

    def test_program_same_low_clearances_made_in_a_thread_once(self):
        S.faced_clear()
        patch, calls = self.runs()
        with patch:
            first = self.program()
        self.assertTrue(first and first[0][1])
        self.assertIn(('faced_warm', True, True), calls)                     # dans le fil de calcul, aperçu en attente
        self.assertFalse(getattr(self.p, '_computing', False))               # rendu après
        patch, calls = self.runs()
        with patch:
            again = self.program()
        self.assertEqual(again, first)
        self.assertNotIn('faced_warm', [c[0] for c in calls])                # tout gardé : pas de fil, pas d'attente
        S.faced_clear()                                                      # sans rien d'avance ni de gardé
        with mock.patch.object(S, 'faced_due', return_value=False):
            self.assertEqual(self.program(), first)

    def test_compute_op_keeps_the_interface_alive_and_same_paths(self):
        ops = self.p.setup().operations
        S.faced_clear()
        patch, calls = self.runs()
        with patch:
            gap, _r = Ticks().gap(lambda: self.p.compute_op(ops[3]))
        self.assertIn('faced_warm', [c[0] for c in calls])
        self.assertLess(gap, LOOSE)
        got = snap(self.p.toolpaths)
        self.assertIn(0.2, {round(m.z, 3) for tp in self.p.toolpaths[2:] for m in tp.moves if m.kind == 'rapid'})
        S.faced_clear()                                                      # sans rien d'avance ni de gardé
        with mock.patch.object(S, 'faced_due', return_value=False):
            self.p.compute_op(ops[3])
        self.assertEqual(snap(self.p.toolpaths), got)

    def test_simulation_outlines_in_a_thread_the_same(self):
        tps = self.p.sim_paths(self.p.current_paths(dates=False))
        patch, calls = self.runs()
        with patch:
            got = self.p._theory_lines_bg(tps)
        self.assertEqual(got, self.p._theory_lines(tps))
        self.assertIn('_theory_lines', [c[0] for c in calls])

    def test_check_before_writing_in_a_thread(self):
        from vectordrive.cam import preflight as PF
        from vectordrive.ui.preflight_dialog import PreflightDialog
        real, where = PF.inspect, []

        def inspect(*a, **k):
            where.append(threading.current_thread() is threading.main_thread())
            return real(*a, **k)
        tps = self.p._writable(self.p.checked_paths())
        with mock.patch.object(PF, 'inspect', side_effect=inspect), \
                mock.patch.object(PreflightDialog, 'exec', return_value=1):
            self.p.preflight(tps, exec_dialog=False)
        self.assertEqual(where, [False])

    def test_cancelled_check_before_writing_writes_nothing(self):
        from vectordrive.cam import preflight as PF
        from vectordrive.core.progress import Cancelled
        from vectordrive.ui import progress
        real = progress.run

        def cancel_check(parent, title, fn, *a, **k):                        # Annuler dans la vérification
            if fn is PF.inspect:
                raise Cancelled()
            return real(parent, title, fn, *a, **k)
        tps = self.p._writable(self.p.checked_paths())
        with mock.patch.object(progress, 'run', side_effect=cancel_check), \
                mock.patch.object(PF, 'inspect', wraps=PF.inspect) as inspect:
            self.assertFalse(self.p.preflight(tps, exec_dialog=False))       # on renonce à écrire
        self.assertEqual(inspect.call_count, 0)                              # pas refaite ici (pas de gel)

    def test_off_the_interface_thread_no_progress_window(self):
        """Une extension qui lit les parcours écrits dans son propre fil : rien ne passe par `progress.run`, le
        résultat est le même."""
        from vectordrive.cam import timing as TM
        checked = self.p.checked_paths()
        S.faced_clear()
        want = snap(self.p._writable(list(checked)))
        S.faced_clear()
        self.p._moves_memo = {}
        s = self.p.setup()
        patch, calls = self.runs()
        got = {}

        def work():
            got['tps'] = snap(self.p._writable(list(checked)))
            self.p._time_missing(self.p.toolpaths, s, TM.TimingSpec())
        with patch, mock.patch.object(type(self.p), 'TIME_BG_MOVES', 1):
            th = threading.Thread(target=work)
            th.start()
            while th.is_alive():
                app.processEvents()
                th.join(0.01)
        self.assertEqual(calls, [])
        self.assertEqual(got['tps'], want)

    def test_times_of_many_moves_in_a_thread_the_same(self):
        from vectordrive.cam import timing as TM
        p = self.p
        self.assertTrue(hasattr(p, '_time_missing'), BEFORE)
        s, spec = p.setup(), TM.spec_from_settings(self.w.settings)
        want = TM.estimate([tp for tp in p.toolpaths if p.path_state(tp) is True], s, spec)
        p._moves_memo = {}                                                   # rien de gardé : tout à parcourir
        patch, calls = self.runs()
        with patch, mock.patch.object(type(p), 'TIME_BG_MOVES', 1):
            p._report()
        self.assertIn(('work', True, True), calls)                           # dans le fil de calcul
        self.assertEqual(p.last_estimate['total'], want['total'])
        self.assertEqual([s for _tp, s in p.last_estimate['paths']], [s for _tp, s in want['paths']])
        patch, calls = self.runs()
        with patch, mock.patch.object(type(p), 'TIME_BG_MOVES', 1), \
                mock.patch.object(TM, 'path_seconds', side_effect=AssertionError('refait')):
            p._report()                                                      # gardés : rien de refait, pas de fil
        self.assertEqual(calls, [])
        self.assertEqual(p.last_estimate['total'], want['total'])
        p._moves_memo = {}
        patch, calls = self.runs()
        with patch:                                                          # peu de mouvements : comme avant
            p._report()
        self.assertEqual(calls, [])
        self.assertEqual(p.last_estimate['total'], want['total'])

    def test_eye_of_many_rows_reads_the_operations_once(self):
        real, n = self.p.setup, []

        def setup():
            n.append(1)
            return real()
        with mock.patch.object(self.p, 'setup', side_effect=setup):
            state = self.p.rows_eye(range(4))
        self.assertEqual(len(n), 1)
        self.assertIs(state, True)

    def test_written_only_same_paths_without_low_clearances(self):
        tps = list(self.p.toolpaths)
        made = dict(S.FACED_MADE)
        names = [tp.name for tp in self.p.written_only(tps)]
        self.assertEqual(S.FACED_MADE, made)
        self.assertEqual(names, [tp.name for tp in self.p._writable(tps)])


class Program(Base):

    def test_find_lines_same_lines_in_the_whole_text(self):
        from vectordrive.ui.program_window import _fold
        text = '\n'.join(['%', '(Gravé é)', 'G0 X0', '(GRAVE E) bis', '', 'gravé égal', '(Poche A)', 'gravé é',
                          'M30 (Gravé é)'])
        self.prog.files = [('a.nc', text), ('b.nc', '(Gravé é)\nM30')]
        self.prog._folded = {}
        for name in ('Gravé é', 'Poche A', 'M30', 'é', 'absent', ' gravé '):
            want = _fold(name).strip()
            ref = [(i, k) for i in range(2) for t in [self.prog.files[i][1]]
                   for k, line in enumerate(_fold(t).split('\n')) if want in line]   # ligne à ligne, comme avant
            self.assertEqual(self.prog.find_lines(name), ref, name)
        self.assertEqual(self.prog._lines_text(0)[0], _fold(text))
        self.assertEqual(_fold('ABC (x)'), 'abc (x)')
        self.assertEqual(_fold('Gravé É'), 'grave e')

    def test_shown_twice_refreshed_once(self):
        self.assertTrue(hasattr(self.prog, '_shown_later'), BEFORE)
        with mock.patch.object(self.prog, '_shown') as shown:
            self.prog._shown_later()
            self.prog._shown_later()
            for _ in range(3):
                app.processEvents()
        self.assertEqual(shown.call_count, 1)
        self.prog._shown_due = False


if __name__ == '__main__':
    unittest.main()
