"""Round rgeldes (demande du 15/12 : « les lags de certaines fonctions qui donnent l'impression que VD ne répond pas et
Windows propose de tuer ou d'attendre ») : grands dessins. Déplacer 20 000 formes, hachures sur 3 000 formes,
Ctrl+A et le tracé d'un gros parcours laissent l'interface vivante (un minuteur de 50 ms n'attend jamais plus d'un
instant), avec les mêmes résultats qu'avant ; la bascule de thème redessine les icônes juste après ; points minimaux
d'une union sur plusieurs processus, le même tracé."""
import math
import os
import random
import tempfile
import threading
import time
import unittest
import unittest.mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgeldes.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtCore import QElapsedTimer, QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import curvefit, geom  # noqa: E402
from vectordrive.core import hatch as HT  # noqa: E402
from vectordrive.core import memory  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
#: blocage le plus long toléré du fil de l'interface (ms) : large (machine chargée) ; avant, 2 à 4 s
ALIVE_MS = 1500


def letter(x, y, s, k):
    """Une forme « lettre » fabriquée : rectangle arrondi à trou, anneau, étoile ou courbe lissée."""
    r = k % 4
    if r == 0:
        return geom.Path([geom.rect(x, y, s, s * 1.3, s * 0.2), geom.rect(x + s * 0.3, y + s * 0.3, s * 0.4, s * 0.6)])
    if r == 1:
        return geom.Path([geom.circle((x + s / 2, y + s / 2), s / 2), geom.circle((x + s / 2, y + s / 2), s / 4)])
    if r == 2:
        return geom.Path([geom.star((x + s / 2, y + s / 2), s / 2, s / 4, 7)])
    pts = [(x + s / 2 + s / 2 * math.cos(a) * (0.7 + 0.3 * math.sin(3 * a)),
            y + s / 2 + s / 2 * math.sin(a) * (0.7 + 0.3 * math.sin(3 * a)))
           for a in [i * 2 * math.pi / 12 for i in range(12)]]
    return geom.Path([geom.through_points(pts, closed=True)])


def shapes(n, step=6.0, s=4.0):
    cols = max(1, int(math.sqrt(n)))
    return [Shape(path=letter((i % cols) * step, (i // cols) * step, s, i), tool=1 + i % 3) for i in range(n)]


def worst_gap(fn):
    """fn() lancée depuis la boucle d'évènements ; rend (son résultat, le plus long retard en ms d'un minuteur de 50 ms
    pendant qu'elle tourne) — le blocage le plus long du fil de l'interface."""
    clock = QElapsedTimer()
    clock.start()
    box = {'last': 0, 'worst': 0}

    def tick():
        now = clock.elapsed()
        box['worst'] = max(box['worst'], now - box['last'])
        box['last'] = now

    def go():
        box['last'] = clock.elapsed()
        try:
            box['result'] = fn()
        except BaseException as ex:                      # rendue après la mesure
            box['error'] = ex
        box['done'] = clock.elapsed()

    t = QTimer()
    t.setInterval(50)
    t.timeout.connect(lambda: tick())
    t.start()
    QTimer.singleShot(0, lambda: go())
    while 'done' not in box or clock.elapsed() < box['done'] + 300:      # le retard d'après la fin se voit aussi
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    t.stop()
    if 'error' in box:
        raise box['error']
    return box.get('result'), box['worst']


def _lines_before(polys, spacing, angle):
    """`hatch._lines` d'avant (un trait après l'autre, toutes les arêtes relues) : la référence."""
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    edges = []
    for P in polys:
        if len(P) < 3:
            continue
        x = P[:, 0] * ca + P[:, 1] * sa
        y = -P[:, 0] * sa + P[:, 1] * ca
        q = np.stack([x, y], 1)
        edges.append(np.concatenate([q, np.roll(q, -1, axis=0)], 1))
    if not edges:
        return []
    E = np.concatenate(edges)
    y0, y1 = E[:, 1], E[:, 3]
    lo, hi = float(min(y0.min(), y1.min())), float(max(y0.max(), y1.max()))
    out = []
    k0 = math.floor(lo / spacing) + 1
    flip = False
    for k in range(k0, int(math.ceil(hi / spacing))):
        y = k * spacing
        m = ((y0 <= y) & (y1 > y)) | ((y1 <= y) & (y0 > y))
        if not m.any():
            continue
        e = E[m]
        t = (y - e[:, 1]) / (e[:, 3] - e[:, 1])
        xs = np.sort(e[:, 0] + t * (e[:, 2] - e[:, 0]))
        segs = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2) if xs[i + 1] - xs[i] > 1e-9]
        if flip:
            segs = [(b, a_) for a_, b in reversed(segs)]
        flip = not flip
        for xa, xb in segs:
            out.append(((xa * ca - y * sa, xa * sa + y * ca), (xb * ca - y * sa, xb * sa + y * ca)))
    return out


class Same(unittest.TestCase):
    """Les calculs accélérés rendent exactement ce que rendaient ceux d'avant."""

    def test_hatch_lines_same_as_before(self):
        self.assertTrue(hasattr(HT, 'build_from'), 'avant : les hachures calculées dans le fil de l’interface')
        rnd = random.Random(15)
        for case in range(400):
            polys = []
            for _ in range(rnd.randint(0, 6)):
                n = rnd.randint(1, 12)
                if case % 3 == 0:                        # sommets entiers : sur les traits mêmes, arêtes horizontales
                    pts = [(rnd.randint(-5, 5), rnd.randint(-5, 5)) for _ in range(n)]
                else:
                    pts = [(rnd.uniform(-20, 20), rnd.uniform(-20, 20)) for _ in range(n)]
                polys.append(np.array(pts, dtype=float).reshape(-1, 2))
            spacing = rnd.choice([1.0, 0.5, 0.37, 2.5])
            angle = rnd.choice([0.0, 45.0, 90.0, 30.0, -12.5, 180.0])
            self.assertEqual(HT._lines(polys, spacing, angle), _lines_before(polys, spacing, angle), case)
        src = HT.closed_path(shapes(300))
        polys = [np.array(c.flatten(0.01)) for c in src.contours]
        self.assertEqual(HT._lines(polys, 0.3, 45.0), _lines_before(polys, 0.3, 45.0))

    def test_transformed_segments_same(self):
        self.assertTrue(hasattr(geom, '_SET'), 'avant : chaque segment construit par le __init__ de sa dataclass')
        c = geom.Contour([geom.Line((0, 0), (10, 0)), geom.Cubic((10, 0), (12, 3), (8, 7), (5, 5)),
                          geom.Conic((5, 5), (2, 8), (0, 0), 0.7)], True)
        m = geom.Affine.rotation(33, (2, 1)) @ geom.Affine.scaling(1.5, -0.5) @ geom.Affine.translation(3, -4)
        t = c.transformed(m)
        ref = [type(s)(*[m.apply(p) for p in ((s.p0, s.p1) if type(s) is geom.Line else
                                               (s.p0, s.p1, s.p2, s.p3) if type(s) is geom.Cubic else
                                               (s.p0, s.p1, s.p2))], *(() if type(s) is not geom.Conic else (s.w,)))
               for s in c.segments]
        self.assertEqual(t.segments, ref)
        self.assertTrue(t.closed)
        self.assertEqual([type(s) for s in t.segments], [geom.Line, geom.Cubic, geom.Conic])
        self.assertEqual(hash(t.segments[1]), hash(ref[1]))
        with self.assertRaises(Exception):
            t.segments[0].p0 = (1, 1)                    # toujours figés

    def test_bbox_same_and_kept(self):
        self.assertTrue(hasattr(geom, '_SET'), 'avant : l’encombrement recalculé par un générateur par coordonnée')
        p = geom.Path([geom.circle((3, 4), 2), geom.rect(-5, 1, 2, 30), geom.star((9, 9), 4, 2, 5)])
        bs = [c.bbox() for c in p.contours]
        ref = (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))
        self.assertEqual(p.bbox(), ref)
        self.assertIs(p.bbox(), p.bbox())                # gardé
        self.assertEqual(geom.bbox_union([(0, 0, 1, 1), None, (-1, 2, 0.5, 3)]), (-1, 0, 1, 3))
        self.assertIsNone(geom.bbox_union([None]))
        q = geom.Path(list(p.contours))
        q.contours.append(geom.circle((100, 100), 1))      # liste changée : relu
        self.assertEqual(q.bbox()[2], q.contours[-1].bbox()[2])

    def test_lengths_computed_once_same_values(self):
        self.assertTrue(hasattr(geom.Path, '_segment_lengths'), 'avant : longueur et périmètre calculés chacun à part')
        p = geom.Path([geom.circle((3, 4), 2), geom.rect(-5, 1, 2, 30, 0.5), geom.star((9, 9), 4, 2, 5),
                       geom.through_points([(0, 0), (5, 3), (9, -2), (12, 4)]),
                       geom.Contour([geom.Conic((0, 0), (5, 9), (10, 0), 0.3)], False)])
        segs = [sg for c in p.contours for sg in c.segments]
        gaps = sum(c.closing_gap() for c in p.contours if c.closed)
        self.assertEqual(p.length(), sum(geom.batch_lengths(segs)) + gaps)          # le calcul d'avant
        closed, opened = gaps, 0.0
        for v, c in zip(geom.batch_lengths(segs), [c for c in p.contours for _ in c.segments]):
            if c.closed:
                closed += v
            else:
                opened += v
        self.assertEqual(p.lengths(), (closed, opened))
        with unittest.mock.patch.object(geom, 'batch_lengths', side_effect=AssertionError('recalculé')):
            q = geom.Path(p.contours)
            q.__dict__['_memo'] = {'seglens': p.__dict__['_memo']['seglens']}
            q.__dict__['_memo']['seglens'] = (q._key(), q.__dict__['_memo']['seglens'][1])
            self.assertEqual(q.length(), p.length())
            self.assertEqual(q.lengths(), p.lengths())

    def test_minimal_path_split_same(self):
        self.assertTrue(hasattr(curvefit, 'minimal_path_split'), 'avant : une union de milliers d’objets, une minute '
                                                                 'sur un seul cœur')
        from vectordrive.core import workers
        path = geom.Path([c for s in shapes(40) for c in s.path.contours])
        old = workers.SWITCH_S, workers.PARALLEL_MIN
        workers.SWITCH_S, workers.PARALLEL_MIN = 0.0, 2                          # les processus d'office
        try:
            for tol in (0.01, 0.05):
                ref = curvefit.minimal_path(path, tol)
                with unittest.mock.patch.object(workers, 'run_pool', wraps=workers.run_pool) as pool:
                    got = curvefit.minimal_path_split(path, tol)
                self.assertTrue(pool.called)
                self.assertEqual(got.contours, ref.contours)
        finally:
            workers.SWITCH_S, workers.PARALLEL_MIN = old
        self.assertIs(curvefit.minimal_path_split(path, 0.0), path)

    def test_bulk_restores_the_collector(self):
        self.assertTrue(hasattr(memory, 'bulk'), 'avant : trois collectes complètes pendant Déplacer 20 000 formes')
        self.assertTrue(memory.collecting())
        with memory.bulk():
            self.assertFalse(memory.collecting())
            with memory.bulk():
                self.assertFalse(memory.collecting())
            self.assertFalse(memory.collecting())
        self.assertTrue(memory.collecting())
        go, out = threading.Event(), threading.Event()

        def other():
            with memory.bulk():
                go.set()
                out.wait(5)
        th = threading.Thread(target=other)
        th.start()
        go.wait(5)
        with memory.bulk():
            pass
        self.assertFalse(memory.collecting())                 # l'autre fil y est encore
        out.set()
        th.join(5)
        self.assertTrue(memory.collecting())
        memory.hold()
        try:
            with memory.bulk():
                pass
            self.assertFalse(memory.collecting())             # coupé avant : coupé après
        finally:
            memory.resume()
        with self.assertRaises(ValueError):
            with memory.bulk():
                raise ValueError
        self.assertTrue(memory.collecting())


class Window(unittest.TestCase):
    """Les commandes de la fenêtre sur de grands dessins : l'interface reste vivante, le résultat est le même."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        cls.w.resize(1200, 800)
        cls.w.settings.setValue('dessin/points_minimaux', False)

    @classmethod
    def tearDownClass(cls):
        cls.w.settings.remove('dessin/points_minimaux')
        for k in ('pas', 'angle', 'croisees', 'retrait', 'contour', 'motif', 'echelle', 'point'):
            cls.w.settings.remove(f'hachures/{k}')
        cls.w.modified = False
        cls.w.close()

    def fill(self, items):
        w = self.w
        L = w.canvas.doc.active_layer
        L.items[:] = list(items)
        w.canvas.select([])
        w._on_doc_changed()
        w.canvas.invalidate()
        w.canvas.fit()
        w.canvas.repaint()
        return L

    def test_hatch_on_3000_shapes_keeps_ui_alive_same_lines(self):
        from vectordrive.ui import progress
        w = self.w
        items = shapes(3000)
        L = self.fill(items)
        w.canvas.select(list(items))
        spec = HT.HatchSpec(spacing=0.3, pattern='lignes')
        ref = HT.build(list(items), spec, items[0].tool)
        progress.AUTO_CANCEL_AFTER_MS = None
        with unittest.mock.patch.object(w, '_hatch_dialog', return_value=spec):
            _r, gap = worst_gap(lambda: (w.new_hatch(), w.canvas.repaint()))
        self.assertLess(gap, ALIVE_MS, f'interface figée {gap} ms')
        g = w.canvas.selection[0]
        self.assertIn(g, L.items)
        lines = next(ch for ch in g.children if not ch.extra.get('hatch_source'))
        ref_lines = next(ch for ch in ref.children if not ch.extra.get('hatch_source'))
        self.assertEqual(lines.path.contours, ref_lines.path.contours)
        self.assertEqual(len(g.children), len(ref.children))
        w.undo()
        self.assertEqual(len(w.canvas.doc.active_layer.items), 3000)

    def test_move_20000_shapes_keeps_ui_alive_same_result(self):
        from vectordrive.ui import progress
        w, c = self.w, self.w.canvas
        items = shapes(20000)
        m = geom.Affine.translation(1, 0)
        progress.AUTO_CANCEL_AFTER_MS = None
        self.fill(shapes(20000))                         # la référence : le même déplacement, tout dans ce fil (avant)
        w.select_all()
        with unittest.mock.patch.object(c, '_transform_big', return_value=None):
            _r, before = worst_gap(lambda: (c.transform_selection(m), c.repaint()))
        L = self.fill(items)
        w.select_all()
        self.assertEqual(len(c.selection), 20000)
        undo = len(w._undo)
        _r, gap = worst_gap(lambda: (c.transform_selection(m), c.repaint()))
        self.assertLess(gap, 0.75 * before, f'interface figée {gap} ms contre {before}')     # 0,4 à 0,5 ; avant : 1
        self.assertEqual(len(w._undo), undo + 1)
        self.assertEqual(c.last_transform, m)
        self.assertEqual(len(L.items), 20000)
        self.assertEqual(len(c.selection), 20000)
        self.assertTrue(all(a is b for a, b in zip(c.selection, L.items)))
        for k in (0, 1, 2, 3, 4999, 19999):
            self.assertEqual(L.items[k].path.contours, items[k].transformed(m).path.contours)
            self.assertIs(c._cache[id(L.items[k].path)][0], L.items[k].path)      # chemin d'affichage tout prêt
        self.assertEqual(c.selection_bbox(), geom.bbox_union(it.bbox() for it in L.items))
        w.undo()                                         # (le dessin d'avant : des calques copiés)
        self.assertEqual(c.doc.active_layer.items[7].path.contours, items[7].path.contours)

    def test_move_cancelled_changes_nothing(self):
        from vectordrive.ui import progress
        w, c = self.w, self.w.canvas
        items = shapes(20000)
        L = self.fill(items)
        w.select_all()
        undo = len(w._undo)
        c.last_transform = None
        progress.AUTO_CANCEL_AFTER_MS = 1
        try:
            c.transform_selection(geom.Affine.translation(5, 5))
        finally:
            progress.AUTO_CANCEL_AFTER_MS = None
        self.assertTrue(all(a is b for a, b in zip(L.items, items)), 'avant : déplacé d’un bloc, sans Annuler')
        self.assertEqual(len(w._undo), undo)
        self.assertIsNone(c.last_transform)
        self.assertTrue(all(a is b for a, b in zip(c.selection, items)))

    def test_lengths_of_a_big_selection_come_from_a_worker(self):
        w, c = self.w, self.w.canvas
        self.assertTrue(hasattr(w, '_lengths_later'), 'avant : Ctrl+A calculait toutes les longueurs dans le fil de '
                                                      'l’interface')
        items = shapes(12000)                            # 138 000 segments : sous la limite du calcul en direct
        self.fill(items)
        _r, gap = worst_gap(lambda: (w.select_all(), c.repaint()))
        self.assertLess(gap, ALIVE_MS, f'interface figée {gap} ms')
        t0 = time.monotonic()
        while w._lengths_job is not None and time.monotonic() - t0 < 60:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        self.assertIsNone(w._lengths_job)
        closed = 0.0
        for it in items:                                 # comme `selection_lengths` (pas `sum` : compensée)
            closed += it.path.lengths()[0]
        self.assertIn(f'{closed:.3f} mm', w.lbl_sel.text())
        self.assertEqual(w.dims.perim.text(), f'{sum(it.path.length() for it in items):.3f} mm')
        self.assertEqual(w.selection_lengths(limit=10), (closed, 0.0))           # gardées : sans limite qui tienne
        c.select(items[:3])                                                       # petite sélection : tout de suite
        self.assertIn(f'{sum(it.path.lengths()[0] for it in items[:3]):.3f} mm', w.lbl_sel.text())
        self.assertIsNone(w._lengths_job)

    def test_big_toolpath_drawn_from_a_worker(self):
        from vectordrive.cam.model import Move, Toolpath
        from vectordrive.ui import canvas as CV
        c = self.w.canvas
        self.assertTrue(hasattr(c, 'TP_THREAD_MOVES'), 'avant : les tracés d’un gros parcours bâtis au premier rendu, '
                                                       'la fenêtre figée')
        self.fill(shapes(10))
        moves, k = [], 0
        while len(moves) <= c.TP_THREAD_MOVES + 1000:   # cercles à plusieurs profondeurs, arcs, rapides
            x0, y0, z = (k % 100) * 3.0, (k // 100) * 3.0, -0.1 * (1 + k % 5)
            moves += [Move('rapid', x0, y0, 1.0), Move('plunge', x0, y0, z)]
            moves += [Move('feed', x0 + 1 + math.cos(a), y0 + 1 + math.sin(a), z)
                      for a in [i * 2 * math.pi / 60 for i in range(60)]]
            if k % 7 == 0:
                moves.append(Move('arc_cw', x0 + 2, y0 + 1, z, x0 + 1, y0 + 1))
            k += 1
        tp = Toolpath('op', 't', moves=moves)
        small = Toolpath('op2', 't', moves=moves[:500])
        try:
            c.set_toolpaths([(tp, '#ff0000'), (small, '#0000ff')])
            _r, gap = worst_gap(lambda: (c.heavy_toolpaths(), [c._toolpath_bands(t) for t in (tp, small)]))  # (rendu)
            self.assertLess(gap, ALIVE_MS, f'interface figée {gap} ms')
            self.assertIn(id(small), c._tp_cache)                                 # un petit parcours : tout de suite
            t0 = time.monotonic()
            while id(tp) in c._tp_pending and time.monotonic() - t0 < 60:
                app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            self.assertNotIn(id(tp), c._tp_pending)
            e = c._tp_cache[id(tp)]
            from PySide6.QtGui import QPainterPath
            bands, rapid = CV._bands_of(tp, e[5], c.DEPTH_BANDS, e[7], QPainterPath(), QPainterPath())   # les mêmes
                                                                       # tracés qu'en direct (rapides dans la
                                                                       # matière à part : cam.travel)
            self.assertEqual(e[1], bands)
            self.assertEqual(e[2], rapid)
            self.assertGreater(sum(b.elementCount() for b in e[1]), c.TP_THREAD_MOVES // 2)
            feed, _rap = c._toolpath_paths(tp)                                    # toujours d'un coup (essais)
            self.assertEqual(feed.elementCount(), sum(b.elementCount() for b in bands))
            c.set_toolpaths([(small, '#0000ff')])                                 # parcours retiré pendant le calcul :
            c.set_toolpaths([(tp, '#ff0000'), (small, '#0000ff')])                # repris (mis de côté), pas refait
            c._tp_old.clear()
            c._tp_cache.clear()
            c._toolpath_bands(tp)
            c.set_toolpaths([(small, '#0000ff')])
            while id(tp) in c._tp_pending and time.monotonic() - t0 < 120:
                app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            self.assertNotIn(id(tp), c._tp_cache)                                 # plus montré : pas gardé
        finally:
            c.set_toolpaths([])
            app.processEvents()

    # --- appelants qui tiennent leur pas d'annulation (`record=False`) : calcul annulé, rien ne reste -------------
    def cancelled(self, fn):
        """fn(), chaque calcul d'une grosse sélection annulé par l'utilisateur (`progress.run` : Annuler)."""
        from vectordrive.core import progress as P
        from vectordrive.ui import canvas as CV
        from vectordrive.ui import progress

        def slow(*_a):                                   # le calcul dure jusqu'à Annuler
            while True:
                P.check()
                time.sleep(0.005)
        progress.AUTO_CANCEL_AFTER_MS = 1
        try:
            with unittest.mock.patch.object(CV, '_transformed_shapes', slow, create=True):
                return fn()
        finally:
            progress.AUTO_CANCEL_AFTER_MS = None

    def big_and_small(self):
        """Une forme de 120 000 segments (au-delà de `TRANSFORM_THREAD_SEGMENTS`) et deux petites, placées loin."""
        pts = [(50 + 10 * math.cos(a), 60 + 10 * math.sin(a))
               for a in [i * 2 * math.pi / 120000 for i in range(120000)]]
        big = Shape(path=geom.Path([geom.polyline(pts, True)]), tool=1)
        a = Shape(path=geom.Path([geom.rect(20, 30, 4, 4)]), tool=1)
        b = Shape(path=geom.Path([geom.rect(70, 10, 4, 4)]), tool=1)
        self.fill([a, b, big])
        return a, b, big

    def unchanged(self, items, undo):
        L = self.w.canvas.doc.active_layer
        self.assertEqual(len(L.items), len(items))
        self.assertEqual([it.bbox() for it in L.items], [it.bbox() for it in items])
        self.assertEqual(len(self.w._undo), undo)

    def test_transform_again_copy_cancelled(self):
        w, c = self.w, self.w.canvas
        items = shapes(20000)
        self.fill(items)
        w.select_all()
        c.last_transform = geom.Affine.translation(1, 0)
        undo = len(w._undo)
        self.assertFalse(self.cancelled(lambda: w.transform_again(copy=True)))
        self.unchanged(items, undo)                     # avant : 20 000 copies superposées, une gravure en double
        self.assertEqual(len(c.selection), 20000)

    def test_align_to_plate_cancelled(self):
        from vectordrive.core.document import Plate
        w, c = self.w, self.w.canvas
        a, b, big = self.big_and_small()
        c.doc.plate = Plate(width=200, height=200)
        try:
            c.select([a, big])
            undo = len(w._undo)
            self.cancelled(lambda: w.align_to_plate('left'))
            self.unchanged([a, b, big], undo)            # avant : la petite déjà contre le bord, pas laissé
        finally:
            c.doc.plate = None

    def test_align_cancelled(self):
        w, c = self.w, self.w.canvas
        a, b, big = self.big_and_small()
        c.select([a, b, big])                            # contre `a`
        undo = len(w._undo)
        self.cancelled(lambda: w.align('left_out'))
        self.unchanged([a, b, big], undo)

    def test_scale_and_rotate_by_reference_cancelled(self):
        from vectordrive.ui.tools import RotateRefTool, ScaleRefTool
        w, c = self.w, self.w.canvas
        a, b, big = self.big_and_small()
        said = []
        c.measured.connect(said.append)
        try:
            for tool, go in ((ScaleRefTool(c), lambda t: t.apply(2.0)), (RotateRefTool(c), lambda t: t.rotate(30.0))):
                c.select([big])
                undo = len(w._undo)
                tool.pts = [(50.0, 60.0), (60.0, 60.0)]
                self.cancelled(lambda: go(tool))
                self.unchanged([a, b, big], undo)
            self.assertFalse([m for m in said if 'Échelle' in m or 'Rotation' in m], said)
        finally:
            c.measured.disconnect(said.append)

    def test_small_move_unchanged(self):
        w, c = self.w, self.w.canvas
        self.assertTrue(hasattr(c, 'TRANSFORM_THREAD_SEGMENTS'), 'avant : toute sélection transformée d’un bloc')
        items = shapes(50)
        L = self.fill(items)
        c.select(items[:10])
        m = geom.Affine.rotation(10, (3, 3))
        c.transform_selection(m)
        self.assertEqual([it.path.contours for it in L.items[:10]], [it.transformed(m).path.contours
                                                                     for it in items[:10]])
        self.assertTrue(all(a is b for a, b in zip(L.items[10:], items[10:])))
        w.undo()

    def test_selection_bbox_follows_the_shapes(self):
        c = self.w.canvas
        self.assertTrue(hasattr(c, 'BBOX_MEMO_MIN'), 'avant : l’encombrement relu trois fois par survol')
        items = shapes(400)
        L = self.fill(items)
        c.select(list(items))
        ref = geom.bbox_union(it.bbox() for it in items)
        self.assertEqual(c.selection_bbox(), ref)
        self.assertIsNotNone(c._bb_memo)
        far = items[5].transformed(geom.Affine.translation(1000, 0))
        L.items[5] = far
        c.selection = [far if it is items[5] else it for it in c.selection]
        self.assertEqual(c.selection_bbox(), geom.bbox_union(it.bbox() for it in L.items))
        self.assertGreater(c.selection_bbox()[2], 1000)

    def test_thin_highlight_on_huge_selection(self):
        c = self.w.canvas
        self.assertTrue(hasattr(c, '_highlight_px'), 'avant : 20 000 objets choisis tracés au trait épais')
        items = shapes(c.HIGHLIGHT_MAX + 1)
        self.fill(items)
        c.select(items[:3])
        self.assertEqual(c._highlight_px(3), max(1, int(c.highlight_px)))
        c.select(list(items))
        self.assertEqual(c._highlight_px(len(items)), 0)
        c.select([])

    def test_theme_icons_redrawn_right_after(self):
        from vectordrive.ui import icons
        w = self.w
        self.assertTrue(hasattr(w, '_refresh_theme_icons'), 'avant : les icônes redessinées dans le même gel')
        try:
            w.set_theme('minuit')
            app.processEvents()
            acts = [a for a in w.findChildren(QAction) if a.property('vd_icon')]
            self.assertTrue(acts)
            for a in acts[:20]:
                self.assertEqual(a.icon().cacheKey(), icons.icon(a.property('vd_icon')).cacheKey())
        finally:
            w.set_theme('clair')
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
