"""Round rgel3d (demande du 15/12 : « invest debug improve […] en ciblant les lags de certaines fonctions qui donnent
l'impression que vd ne répond pas ») : la 3D sur de grandes pièces sans geler l'interface — la vue 3D lit la pièce et
fait ses calculs (corps, faces, corps des arêtes) dans le fil de travail, premier clic du sélecteur, entrée dans la
mesure 3D, Faces → calques 2D, lecture des parcours ; sommets confondus et test « dans la matière » du lecteur STEP
plus rapides, mêmes résultats ; pendant un calcul suivi, le GIL rendu vite à l'interface. Chaque essai qui touche
l'interface prouve qu'elle reste vivante (un minuteur de 50 ms, retard maximal sous 1,5 s même chargé) et que le
résultat est le même qu'un calcul direct."""
import contextlib
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgel3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import faces3d  # noqa: E402
from vectordrive.io import model3d  # noqa: E402

app = QApplication.instance() or QApplication([])
DATA = pathlib.Path(__file__).resolve().parent / 'sc3d'                 # pièces de SolidCraft (round 1353)
BEFORE = 'avant le round rgel3d'
#: retard maximal admis du minuteur de 50 ms (le fil de l'interface bloqué) : large, la machine peut être chargée
MAX_LAG = 1.5


class Lag:
    """Retard maximal d'un minuteur de 50 ms pendant fn() : le temps où le fil de l'interface n'a pas répondu."""

    def __init__(self):
        self.t = QTimer()
        self.t.setInterval(50)
        self.t.timeout.connect(self.tick)
        self.gaps, self.last = [], 0.0

    def tick(self):
        now = time.perf_counter()
        self.gaps.append(now - self.last)
        self.last = now

    def run(self, fn):
        self.gaps, self.last = [], time.perf_counter()
        self.t.start()
        try:
            r = fn()
        finally:
            app.processEvents()
            self.tick()
            self.t.stop()
        return r, max(self.gaps)


@contextlib.contextmanager
def threads_of(mod, *names):
    """{nom: [fil de chaque appel]} des fonctions `names` du module `mod`, le temps du bloc."""
    seen = {n: [] for n in names}
    orig = {n: getattr(mod, n) for n in names}

    def wrap(n):
        f = orig[n]

        def g(*a, **k):
            seen[n].append(threading.get_ident())
            return f(*a, **k)
        return g
    for n in names:
        setattr(mod, n, wrap(n))
    try:
        yield seen
    finally:
        for n in names:
            setattr(mod, n, orig[n])


def subdivide(T):
    """Chaque triangle en quatre (milieux des côtés) : même surface, maillage plus fin, sans fente."""
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
    return np.concatenate([np.stack(x, axis=1) for x in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))])


def plates(tiles: int = 8, times: int = 2):
    """La plaque du corpus (STEP de SolidCraft, congés et trous) maillée finement, `tiles` fois côte à côte."""
    T = np.asarray(model3d.load(str(DATA / 'plaque.step')).triangles, dtype=np.float64)
    for _ in range(times):
        T = subdivide(T)
    return np.concatenate([T + np.array([90.0 * (k % 4), 60.0 * (k // 4), 0.0]) for k in range(tiles)])


# --- les calculs d'avant, recopiés : l'étalon des résultats ----------------------------------------------------------
def old_merged(tris, step=faces3d.MERGE):
    t = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    key = np.round(t.reshape(-1, 3) / step).astype(np.int64)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    return uniq * step, inv.reshape(-1, 3)


def old_inside(triangles, points):
    from vectordrive.io.neostep.step3d import _RAYON
    T = np.asarray(triangles, dtype=float)
    P = np.atleast_2d(np.asarray(points, dtype=float))
    d = _RAYON
    v0 = T[:, 0]
    e1, e2 = T[:, 1] - v0, T[:, 2] - v0
    h = np.cross(d, e2)
    a = (e1 * h).sum(axis=1)
    ok = np.abs(a) > 1e-14
    f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
    out = np.zeros(len(P), dtype=bool)
    for i, p in enumerate(P):
        s_ = p - v0
        u = f * (s_ * h).sum(axis=1)
        q = np.cross(s_, e1)
        v = f * (q @ d)
        t = f * (e2 * q).sum(axis=1)
        out[i] = int((ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-9)).sum()) % 2 == 1
    return out


class Vertices(unittest.TestCase):
    """Sommets confondus : un seul entier par ligne, même résultat que le tri de lignes de numpy."""

    def setUp(self):
        self.assertTrue(hasattr(faces3d, 'unique_rows'), BEFORE + ' : np.unique(axis=0), lent et gardant le GIL')

    def check(self, key):
        u, inv = faces3d.unique_rows(key)
        u2, i2, inv2 = np.unique(key, axis=0, return_index=True, return_inverse=True)
        self.assertTrue(np.array_equal(u, u2))
        self.assertTrue(np.array_equal(inv.reshape(-1), inv2.reshape(-1)))
        u3, inv3, first = faces3d.unique_rows(key, first=True)
        self.assertTrue(np.array_equal(u3, u2) and np.array_equal(inv3, inv.reshape(-1)))
        self.assertTrue(np.array_equal(first, i2))

    def test_same_rows_order_and_indices(self):
        rng = np.random.default_rng(15)
        self.check(rng.integers(-1_000_000, 1_000_000, (40_000, 3)))                  # négatifs compris
        self.check(rng.integers(-3, 4, (20_000, 3)))                                  # beaucoup de doublons
        self.check(np.round(plates(2, 1).reshape(-1, 3) / faces3d.MERGE).astype(np.int64))   # une vraie pièce
        big = rng.integers(-4 * 10 ** 18, 4 * 10 ** 18, (5_000, 3))                   # trop large : numpy, tel quel
        big[::7] = big[3]
        self.check(big)
        self.check(np.zeros((1, 3), dtype=np.int64))

    def test_bodies_faces_edges_unchanged(self):
        T = plates(3, 1)
        u, inv = faces3d.merged_vertices(T)
        u2, inv2 = old_merged(T)
        self.assertTrue(np.array_equal(u, u2) and np.array_equal(inv, inv2))
        b = faces3d.bodies(T)
        self.assertEqual(int(b.max()) + 1, 3)                                        # trois plaques, trois corps
        f = faces3d.segment(T)
        self.assertTrue(np.array_equal(f, faces3d.segment(T, groups=b)))            # un corps par face, toujours
        segs = model3d.sharp_edges(T)
        own = faces3d.segment_owner(T, b, segs)
        self.assertTrue((own >= 0).all() and set(own.tolist()) == {0, 1, 2})


class Inside(unittest.TestCase):
    """Le test « dans la matière » du lecteur STEP (côté matière des plans, trous) : mêmes réponses, bien plus vite."""

    def test_same_answers_much_faster(self):
        from vectordrive.io.neostep import step3d
        T = np.asarray(model3d.load(str(DATA / 'boitier.step')).triangles, dtype=np.float64)
        T = np.concatenate([T + np.array([70.0 * (k % 8), 50.0 * (k // 8), 0.0]) for k in range(40)])
        rng = np.random.default_rng(3)
        lo, hi = T.reshape(-1, 3).min(axis=0), T.reshape(-1, 3).max(axis=0)
        P = np.concatenate([rng.uniform(lo, hi, (250, 3)),                             # au hasard
                            T[rng.integers(0, len(T), 150)].mean(axis=1)               # sur les faces même
                            + rng.normal(0, 1e-3, (150, 3))])
        took = []
        for _ in range(3):                               # mesure courte : le meilleur de 3
            t0 = time.perf_counter()
            new = step3d.dans_la_matiere(T, P)
            took.append(time.perf_counter() - t0)
        t0 = time.perf_counter()
        ref = old_inside(T, P)
        old = time.perf_counter() - t0
        self.assertTrue(np.array_equal(new, ref))
        self.assertTrue(new.any() and not new.all())
        self.assertLess(min(took), 0.5 * old, f'{BEFORE} : {min(took):.2f} s contre {old:.2f} s')


class Progress(unittest.TestCase):
    """Pendant un calcul suivi (`ui.progress.run`), le GIL est rendu vite au fil de l'interface."""

    def test_switch_interval_during_run_then_restored(self):
        from vectordrive.ui import progress
        old = sys.getswitchinterval()
        inner = progress.run(None, 'essai', sys.getswitchinterval)
        self.assertLessEqual(inner, 0.0005 + 1e-9, BEFORE + ' : 5 ms d\'office (15,6 ms sous Windows)')
        self.assertEqual(sys.getswitchinterval(), old)
        seen: dict = {}                                  # imbriqués : le second lancé par l'interface (un minuteur)

        def inner():
            seen['inner'] = progress.run(None, 'dedans', sys.getswitchinterval)

        def outer():
            t0 = time.monotonic()
            while 'inner' not in seen and time.monotonic() - t0 < 10:
                time.sleep(0.01)
            return sys.getswitchinterval()                       # le second fini : toujours court
        QTimer.singleShot(0, lambda: inner())
        nested = progress.run(None, 'essai', outer)
        self.assertIn('inner', seen)
        self.assertLessEqual(seen['inner'], 0.0005 + 1e-9)
        self.assertLessEqual(nested, 0.0005 + 1e-9)
        self.assertEqual(sys.getswitchinterval(), old)                               # rendu après le dernier
        with self.assertRaises(ZeroDivisionError):                                   # calcul en erreur : rendu aussi
            progress.run(None, 'essai', lambda: 1 / 0)
        self.assertEqual(sys.getswitchinterval(), old)
        with unittest.mock.patch.object(threading.Thread, 'start', side_effect=RuntimeError('fil')):
            with self.assertRaises(RuntimeError):                                    # fil qui ne part pas : rendu
                progress.run(None, 'essai', lambda: None)
        while QApplication.overrideCursor() is not None:                             # (le curseur d'attente : hors
            QApplication.restoreOverrideCursor()                                     # de ce round)
        self.assertEqual(sys.getswitchinterval(), old)
        self.assertEqual(progress._SWITCH, [])


class Big3D(unittest.TestCase):
    """Une fenêtre principale jamais montrée, sa vue 3D sur huit plaques maillées finement (plus de 120 000
    triangles, huit corps) — la pièce du dessin, comme ouverte."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.io.stl_write import write_stl
        from vectordrive.ui.main_window import MainWindow
        cls.T = plates(8, 2)
        cls.path = os.path.join(tempfile.mkdtemp(), 'plaques.stl')
        write_stl(cls.path, cls.T)
        cls.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        w.canvas.doc.source_path = cls.path                                      # la pièce 3D du dessin
        w.set_view_mode('3d')
        cls.p = w.panel3d
        cls.v = cls.p.view
        cls.v.resize(800, 600)

    @classmethod
    def tearDownClass(cls):
        cls.p.measure_distance(False)
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def show(self):
        """La pièce relue (caches perdus), comme au premier affichage ; rend (fait ?, retard, fils des calculs)."""
        self.p.model, self.p._model_key = None, None
        with threads_of(faces3d, 'bodies', 'segment', 'segment_owner') as seen:
            done, lag = Lag().run(self.p.refresh)
        return done, lag, seen

    def test_1_part_read_and_prepared_off_the_interface(self):
        done, lag, seen = self.show()
        self.assertTrue(done)
        m = self.v.model
        self.assertEqual(len(m.triangles), len(self.T))
        main = threading.main_thread().ident
        for name in ('bodies', 'segment', 'segment_owner'):
            self.assertTrue(seen[name], name)
            self.assertNotIn(main, seen[name], f'{BEFORE} : {name} dans le fil de l\'interface')
        self.assertLess(lag, MAX_LAG)
        tris = np.asarray(m.triangles, dtype=np.float64)                         # mêmes valeurs qu'un calcul direct
        b = faces3d.bodies(tris)
        self.assertTrue(np.array_equal(m.body_ids(), b))
        self.assertEqual(m.body_count(), 8)
        self.assertTrue(np.array_equal(m.face_ids(), faces3d.segment(tris, groups=b)))
        self.assertTrue(np.array_equal(m.segment_bodies(), faces3d.segment_owner(tris, b, m.segments)))
        with unittest.mock.patch.object(model3d.Model3D, 'bounds', autospec=True,
                                        side_effect=model3d.Model3D.bounds) as bounds:
            b1 = self.v.bounds()
            self.v.camera()
            self.v.ray_at(QPointF(400, 300))
            self.assertEqual(self.v.bounds(), b1)
        self.assertLessEqual(bounds.call_count, 1, BEFORE + ' : les bornes refaites à chaque image et chaque clic')

    def test_2_selector_first_click(self):
        self.show()
        p, v = self.p, self.v
        p.measure_distance(False)
        p.set_pick('filtre')
        v._selector_reset(False)
        self.addCleanup(v.clear_selection)
        from vectordrive.ui import measure3d_mode as MM
        self.assertTrue(hasattr(MM, 'scene_of'), BEFORE + ' : la scène du sélecteur faite dans l\'interface')
        from vectordrive.ui import progress
        frames: list = []                                # la vue repeinte pendant le calcul (paintGL : tracé du sélecteur)
        tick = QTimer()
        tick.setInterval(30)
        tick.timeout.connect(lambda: frames.append(progress.busy()) or v.selector_scene(lazy=True))
        with threads_of(faces3d, 'bodies', 'segment', 'segment_owner', 'merged_vertices') as seen, \
                threads_of(MM, 'scene_of') as made:
            tick.start()
            try:
                item, lag = Lag().run(lambda: v.select_filtered(QPointF(400, 300)))
            finally:
                tick.stop()
        self.assertTrue(any(frames), 'des images pendant le calcul')
        self.assertIsNotNone(item)
        self.assertEqual(sum(len(x) for x in seen.values()), 0, BEFORE + ' : corps des arêtes faits au premier clic')
        self.assertTrue(made['scene_of'])
        self.assertNotIn(threading.main_thread().ident, made['scene_of'])
        self.assertLess(lag, MAX_LAG)
        sc, _loops = v.selector_scene()                                          # gardée : la même, refaite à part
        keep, v.show_paths = v.show_paths, False
        try:
            ref, _drawn = MM.build_scene(v, None)
        finally:
            v.show_paths = keep
        self.assertEqual((len(sc.point_els), len(sc.curve_els)), (len(ref.point_els), len(ref.curve_els)))
        self.assertTrue(np.array_equal(sc.arrays()[0], ref.arrays()[0]))
        again, lag = Lag().run(lambda: v.select_filtered(QPointF(400, 300), toggle=True))     # Ctrl : retiré
        self.assertEqual(v.sel_items, [])
        self.assertLess(lag, MAX_LAG)

    def test_2b_selector_result_dropped_when_the_view_changed(self):
        """La pièce changée pendant le calcul de la scène (`_scene_rev`) : le résultat, périmé, n'est ni gardé ni
        utilisé, la sélection reste telle quelle ; recliqué, la scène d'à présent."""
        self.show()
        p, v = self.p, self.v
        p.measure_distance(False)
        p.set_pick('filtre')
        v._selector_reset(False)
        self.addCleanup(v.clear_selection)
        from vectordrive.ui import progress
        rev = v._scene_rev

        def change():
            if progress.busy() and v._scene_rev == rev:
                v._scene_rev += 1
        tick = QTimer()
        tick.setInterval(30)
        tick.timeout.connect(lambda: change())
        tick.start()
        try:
            item = v.select_filtered(QPointF(400, 300))
        finally:
            tick.stop()
        self.assertEqual(v._scene_rev, rev + 1, 'pièce changée pendant le calcul')
        self.assertIsNone(item, BEFORE + ' : la scène d\'avant le changement utilisée')
        self.assertEqual(v.sel_items, [])
        self.assertTrue(v._sel_scene is None or v._sel_scene[0][0] == rev + 1)
        item = v.select_filtered(QPointF(400, 300))                              # recliqué : la scène d'à présent
        self.assertIsNotNone(item)
        self.assertEqual(v._sel_scene[0][0], rev + 1)

    def test_3_measure_mode_scene_made_in_a_worker(self):
        from vectordrive.ui import measure3d_mode as MM
        self.assertTrue(hasattr(MM, 'scene_of'), BEFORE + ' : la scène de la mesure faite au premier survol')
        self.show()
        p, v = self.p, self.v
        from PySide6.QtGui import QImage, QPainter
        from vectordrive.ui import progress
        img = QImage(800, 600, QImage.Format.Format_ARGB32)
        frames: list = []

        def frame():                                     # une image de la vue (paintGL ne tourne pas hors écran)
            m = v.measure3d
            if m is None:
                return
            frames.append(progress.busy())
            pa = QPainter(img)
            try:
                m.paint(pa)
            finally:
                pa.end()
            m.scene()
        tick = QTimer()
        tick.setInterval(30)
        tick.timeout.connect(lambda: frame())
        with threads_of(MM, 'scene_of', 'build_scene') as seen:
            tick.start()
            try:
                mode, lag = Lag().run(lambda: p.measure_distance(True))
            finally:
                tick.stop()
            self.addCleanup(p.measure_distance, False)
            hit, lag2 = Lag().run(lambda: mode.hover(QPointF(400, 300)))
        self.assertTrue(any(frames), 'des images pendant le calcul')
        self.assertEqual(len(seen['scene_of']), 1, 'faite une fois, pas refaite par une image')
        self.assertTrue(seen['scene_of'])
        self.assertNotIn(threading.main_thread().ident, seen['scene_of'])
        self.assertEqual(seen['build_scene'], [], 'le survol n\'a rien refait')
        self.assertIsNotNone(hit)
        self.assertLess(max(lag, lag2), MAX_LAG)
        ref, _drawn = MM.build_scene(v, mode.doc())                              # la même scène, faite directement
        sc = mode.scene()
        self.assertEqual((len(sc.point_els), len(sc.curve_els), len(sc.tris)),
                         (len(ref.point_els), len(ref.curve_els), len(ref.tris)))
        self.assertTrue(np.array_equal(sc.arrays()[0], ref.arrays()[0]))
        self.assertTrue(np.array_equal(sc.arrays()[1], ref.arrays()[1]))

    def test_3b_measure_mode_survives_a_failed_scene(self):
        """La scène en erreur dans le fil de travail : écrite au journal, le mode est pris quand même (volet, curseur,
        boutons) ; la scène est refaite au premier survol."""
        from vectordrive.ui import measure3d_mode as MM
        self.assertTrue(hasattr(MM, 'scene_of'), BEFORE + ' : la scène de la mesure faite au premier survol')
        self.show()
        p, v = self.p, self.v
        p.measure_distance(False)

        real = MM.scene_of

        def boom(parts):                                 # en erreur dans le fil de travail seulement
            if threading.current_thread() is not threading.main_thread():
                raise RuntimeError('essai : scène en erreur')
            return real(parts)
        with unittest.mock.patch.object(MM, 'scene_of', boom), self.assertLogs(MM.__name__, 'ERROR'):
            mode = p.measure_distance(True)
        self.addCleanup(p.measure_distance, False)
        self.assertIsNotNone(mode)
        self.assertIs(v.measure3d, mode)
        self.assertFalse(mode._priming)
        self.assertTrue(p.measure_bar.isVisibleTo(p))
        self.assertTrue(v.hasMouseTracking())
        self.assertIsNotNone(mode.hover(QPointF(400, 300)))                      # faite au premier besoin

    def test_4_faces_to_layers_in_a_worker(self):
        from vectordrive.core import face2d as F
        self.show()
        w, v = self.w, self.v
        p = self.p
        p.measure_distance(False)
        m = v.model
        v.sel_items = []
        v.sel_faces = set(range(m.face_count()))
        self.addCleanup(v.clear_selection)
        flats, _left = F.extract(m, sorted(v.sel_faces), by_plane=True)
        want = [F.layer_name(fl) for fl in flats if fl['paths']]
        n = len(w.canvas.doc.layers)
        with threads_of(F, 'extract') as seen:
            layers, lag = Lag().run(lambda: w._faces2d(by_plane=True))
        self.addCleanup(w.undo)
        self.assertTrue(seen['extract'])
        self.assertNotIn(threading.main_thread().ident, seen['extract'], BEFORE + ' : mise à plat dans l\'interface')
        self.assertEqual([L.name for L in layers], want)
        self.assertEqual(len(w.canvas.doc.layers), n + len(want))
        self.assertLess(lag, MAX_LAG)

    def test_5_player_times_on_demand(self):
        from vectordrive.cam import ncread, timing
        from vectordrive.cam import model as CM
        from vectordrive.ui import view3d
        self.assertTrue(hasattr(view3d, 'MoveList'), BEFORE + ' : mouvements recopiés, temps refaits à chaque vue')
        iso = 'G0 X0 Y0 Z5\nG1 Z-1 F600\n' + ''.join(f'G1 X{k % 50} Y{k // 50}\n' for k in range(3000)) + 'G0 Z5\n'
        a, b = ncread.read(iso, 'a.nc'), ncread.read(iso, 'b.nc')
        pl = self.p.player
        with unittest.mock.patch.object(timing, 'cumulative', wraps=timing.cumulative) as cum:
            pl.load([a, b])
            self.assertEqual(cum.call_count, 0)                                  # rien à la vue refaite
            ref = [(tp, mv) for tp in (a, b) for mv in tp.moves]
            self.assertEqual(len(pl.moves), len(ref))
            self.assertTrue(pl.moves)
            for k in (0, 1, len(a.moves) - 1, len(a.moves), len(ref) - 1, -1):
                self.assertIs(pl.moves[k][0], ref[k][0])
                self.assertIs(pl.moves[k][1], ref[k][1])
            self.assertEqual([(id(x), id(y)) for x, y in pl.moves], [(id(x), id(y)) for x, y in ref])
            with self.assertRaises(IndexError):
                pl.moves[len(ref)]
            setup = getattr(self.v, 'setup', None) or CM.CamSetup()
            self.assertEqual(pl.times, timing.cumulative([a, b], setup))            # au premier besoin, les mêmes
            pl.times
            self.assertEqual(cum.call_count, 2)                                  # gardés ensuite (+1 : l'étalon)
        pl.slider.setValue(5)
        self.assertIn('/', pl.label.text())
        pl.load([])
        self.assertEqual((len(pl.moves), pl.times), (0, []))


if __name__ == '__main__':
    unittest.main()
