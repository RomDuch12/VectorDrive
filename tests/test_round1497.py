"""Round « rrelief » (25/12) : copies, retouches et combinaisons de reliefs, booléens de volumes : plus vite,
sans figer la fenêtre ; Annuler arrête le calcul."""
import math
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam.model import CamTool  # noqa: E402
from vectordrive.core import (forms as F, galbe as GB, geom, primitives3d as P3, progress,  # noqa: E402
                              relief_ops as R, relief_wrap as RW, solids as SO, typeart as TA, vol_native as V, workers)
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.ui import progress as UP  # noqa: E402
from vectordrive.ui.main_window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])
NATIVE = V.NATIVE is not None and hasattr(V.NATIVE, 'vol_fill')


def bumps(ny=60, nx=80, seed=3):
    g = np.random.default_rng(seed)
    y, x = np.mgrid[:ny, :nx]
    H = np.maximum(2 * np.sin(x / 6.0) * np.cos(y / 5.0) + .1 * g.random((ny, nx)), 0.0)
    return np.where((x - nx / 2) ** 2 + (y - ny / 2) ** 2 < (ny * .45) ** 2, np.round(H, 2), 0.0)


def star(cx, cy, r, n=7, m=90):
    return geom.Path([geom.polyline([(cx + r * (1 + .3 * math.sin(n * t)) * math.cos(t),
                                      cy + r * (1 + .3 * math.sin(n * t)) * math.sin(t))
                                     for t in (2 * math.pi * i / m for i in range(m))], closed=True)])


def whole_copy(H, x0, y1, res, zone, center, placements, mode):
    """`multicopy` telle qu'elle était : toute la carte à chaque copie."""
    ny, nx = H.shape
    X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * res, y1 - (np.arange(ny) + 0.5) * res)
    out = H.copy()
    cx, cy = center
    for dx, dy, ang in placements:
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        u, v = X - dx - cx, Y - dy - cy
        i = np.floor((cx + ca * u + sa * v - x0) / res).astype(int)
        j = np.floor((y1 - (cy - sa * u + ca * v)) / res).astype(int)
        ok = (i >= 0) & (i < nx) & (j >= 0) & (j < ny)
        ii, jj = np.where(ok, i, 0), np.where(ok, j, 0)
        src_in = ok & zone[jj, ii]
        out = GB.combine(out, np.where(src_in, H[jj, ii], 0.0), src_in, mode)
    return out


class Cartes(unittest.TestCase):
    H = bumps()
    inside = np.zeros((60, 80), bool)
    inside[20:33, 30:52] = True
    band = np.zeros((60, 80), bool)
    band[12:44, 0:70] = True
    region = shapely.unary_union([shapely.box(1.0, 1.0, 4.0, 3.05), shapely.Point(5.0, 3.0).buffer(1.7)]).difference(
        shapely.box(2.0, 1.5, 2.5, 2.0))

    def calls(self):
        """Chaque calcul, sans argument : (nom, fonction)."""
        ball, cone = (CamTool(name='b', kind='boule', diameter=.8),
                      CamTool(name='c', kind='conique', diameter=1.0, angle=40.0, tip=.2))
        sphere = RW.WrapSpec(kind='spherique')
        M = bumps(20, 24)
        return {'edt': lambda: GB._edt(self.inside), 'bordure': lambda: R.border(self.H, self.inside, self.band),
                'facettes': lambda: R.edge_facets(self.H, .1, 1.0), 'trous': lambda: R.fill_holes(self.H),
                'dedans': lambda: GB._inside(self.region, 0.0, 6.0, 80, 60, .1),
                'boule': lambda: R.dilate_disc(self.H, 4.0, res=.1), 'outil': lambda: R.adapt_to_tool(self.H, .1, ball),
                'cône': lambda: R.adapt_to_tool(self.H, .1, cone),
                'enroulement': lambda: RW.wrap_heights((self.H, 0.0, 6.0, .1), (0, 0, 8.0, 6.0), (M, 0.0, 2.0, .1),
                                                       (0, 0, 2.4, 2.0), sphere)[0],
                'lissage': lambda: GB.decode(GB.smooth(GB.encode(self.H, 0.0, 6.0, .1, GB.GalbeSpec()), 3,
                                                       self.region))[0],
                'copie': lambda: R.multicopy(self.H, 0.0, 6.0, .1, self.inside, (4.0, 3.4), R.placements_circular(7))}

    @unittest.skipUnless(NATIVE, 'moteur natif absent')
    def test_native_same_as_python(self):
        with mock.patch.object(V, 'NATIVE', None):
            want = {k: f() for k, f in self.calls().items()}
        for k, f in self.calls().items():
            got = f()
            self.assertEqual((got.dtype, got.shape), (want[k].dtype, want[k].shape), k)
            self.assertTrue(np.array_equal(got, want[k]), k)

    @unittest.skipUnless(NATIVE, 'moteur natif absent')
    def test_native_is_used(self):
        for f in (lambda: V.edt(self.inside), lambda: V.fill_holes(self.H), lambda: V.mean(self.H),
                  lambda: V.border(self.H, self.inside, self.band),
                  lambda: V.inside(self.region, 0.0, 6.0, 80, 60, .1)):
            self.assertIsNotNone(f())

    def test_older_engine(self):
        """Un moteur d'avant n'a pas ces fonctions : le code Python, sans erreur."""
        want = {k: f() for k, f in self.calls().items()}
        with mock.patch.object(V, 'NATIVE', object()), mock.patch.object(V, '_SAME_MATH', True):
            for k, f in self.calls().items():
                self.assertTrue(np.array_equal(f(), want[k]), k)

    def test_odd_maps(self):
        """Valeurs non finies : rendues au code Python ; une case, une ligne, un masque vide ou plein."""
        H = self.H.copy()
        H[3, 4] = np.inf
        for f in (V.fill_holes, V.mean, lambda a: V.border(a, self.inside, self.band)):
            self.assertIsNone(f(H))
        for shape in ((1, 1), (1, 7), (7, 1), (2, 2)):
            for m in (np.zeros(shape, bool), np.ones(shape, bool)):
                with mock.patch.object(V, 'NATIVE', None):
                    want = GB._edt(m), R.fill_holes(m * 1.5), R.border(m * 1.5, m, ~m)
                for a, b in zip((GB._edt(m), R.fill_holes(m * 1.5), R.border(m * 1.5, m, ~m)), want):
                    self.assertTrue(np.array_equal(a, b))

    def test_edges_on_the_cells(self):
        """Des bords pile sur les centres des cases : la réponse de GEOS, case par case."""
        X, Y = np.meshgrid((np.arange(40) + .5) * .5, 20 - (np.arange(40) + .5) * .5)
        for g in (shapely.box(1.25, 2.25, 9.75, 7.75), shapely.Polygon([(1.25, 1.25), (15.25, 1.25), (8.25, 15.25)]),
                  shapely.MultiPolygon([shapely.box(1.25, 1.25, 4.25, 4.25), shapely.box(4.25, 4.25, 9, 9)])):
            self.assertTrue(np.array_equal(GB._inside(g, 0.0, 20.0, 40, 40, .5), shapely.contains_xy(g, X, Y)))

    def test_long_groove(self):
        """Un couloir en spirale de plus de 5 000 cases : comblé jusqu'au bout (avant, arrêt à 5 000 passes)."""
        n = 151
        H = np.full((n, n), 5.0)
        y, x, d, seen = 1, 1, 0, set()
        turn = ((0, 1), (1, 0), (0, -1), (-1, 0))
        H[0, 1] = H[1, 1] = 0.0                          # l'entrée, au bord : le fond du couloir s'y vide
        while True:
            dy, dx = turn[d]
            if 0 < y + dy < n - 1 and 0 < x + dx < n - 1 and H[min(n - 1, y + 2 * dy), min(n - 1, x + 2 * dx)] == 5.0:
                y, x = y + dy, x + dx
                H[y, x] = 0.0
                seen.clear()
            else:
                d = (d + 1) % 4
                seen.add(d)
                if len(seen) == 4:
                    break
        self.assertGreater(int((H == 0).sum()), 5000)
        self.assertTrue(np.array_equal(R.fill_holes(H), H))

    def test_copy_same(self):
        c = (4.1, 3.35)
        for places in (R.placements_linear(4, 3, 1.7, 1.3), R.placements_circular(9),
                       [(9.0, 0, 30.0), (-50.0, 0, 0), (2.0, -2.5, 77.0)]):
            for mode, _t in GB.MODES:
                args = self.H, 0.0, 6.0, .1, self.inside, c, places, mode
                self.assertTrue(np.array_equal(R.multicopy(*args), whole_copy(*args)), (mode, places))
        self.assertTrue(np.array_equal(R.multicopy(self.H, 0.0, 6.0, .1, self.inside & False, c, places), self.H))

    def test_cancel_stops_each(self):
        """Une fois annulé, chaque calcul s'arrête au lieu de finir pour rien (code Python, le plus long)."""
        task = progress.Task('x')
        task.cancel()
        calls = self.calls()
        calls['tranches'] = lambda: R.slices(self.H, 0.0, 6.0, .1, .1, .2, 5)
        calls['réunion'] = lambda: TA.extrude(self.region, TA.ExtrudeSpec())
        with mock.patch.object(V, 'NATIVE', None):
            token = progress.attach(task)
            try:
                for k, f in calls.items():
                    with self.subTest(k), self.assertRaises(progress.Cancelled):
                        f()
            finally:
                progress.detach(token)


class Volumes(unittest.TestCase):
    def test_spheres(self):
        """La sphère gardée puis déplacée : le même maillage qu'une sphère faite sur place."""
        M = SO._m()
        for c, r in (((9.0, 4.0, 3.0), 3.0), ((-.3, 1e3, 7.7), 3.0), ((0, 0, 0), 12)):
            want = SO.Solid.from_manifold(M.Manifold.sphere(r, SO.SEGMENTS).translate(c))
            got = SO.sphere(*c, r)
            self.assertTrue(np.array_equal(got.verts, want.verts) and np.array_equal(got.tris, want.tris))
        with mock.patch.object(SO, '_m', side_effect=AssertionError):
            SO.sphere(1.0, 2.0, 3.0, 3.0)                # déjà faite : rien à refaire

    def test_mesh_file(self):
        import base64
        import io
        import zipfile
        for s in (SO.sphere(1, 2, 3, 4), SO.box(0, 0, 0, 1, 2, 3)):
            raw = base64.b64decode(s.to_dict()['mesh'])
            z = zipfile.ZipFile(io.BytesIO(raw))
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), ['v.npy', 't.npy'])
            got = np.load(io.BytesIO(raw))
            self.assertEqual((got['v'].dtype, got['t'].dtype), (np.float64, np.int32))
            self.assertTrue(np.array_equal(got['v'], s.verts) and np.array_equal(got['t'], s.tris))
            self.assertEqual(s.to_dict()['mesh'], s.to_dict()['mesh'])

    def test_extruded_onto(self):
        sols, paths = [SO.sphere(6 * i, 0, 0, 4) for i in range(2)], [star(6 * i, 1, 2) for i in range(3)]
        tools = [SO.extrude_between(p, 0, 5) for p in paths]
        for op in ('union', 'subtract', 'intersect'):
            got = SO.extruded_onto(op, sols, paths, 0, 5, 0.0, 0.0)
            for s, g in zip(sols, got):
                want = SO.boolean(op, [s] + (tools if op == 'union' else [SO.boolean('union', tools)]))
                self.assertTrue(np.array_equal(g.verts, want.verts) and np.array_equal(g.tris, want.tris))

    def test_heavy_apart(self):
        s = [SO.box(0, 0, 0, 2, 2, 2), SO.box(1, 1, 1, 2, 2, 2)]
        with mock.patch.object(workers, 'run_pool', return_value=['fait']) as pool:
            self.assertNotEqual(SO.apart(SO.boolean, 'union', s, solids=s), 'fait')
            with mock.patch.object(SO, 'HEAVY_BOOLEAN', 5):
                self.assertEqual(SO.apart(SO.boolean, 'union', s, solids=s), 'fait')
        self.assertEqual(pool.call_count, 1)


class Fenetre(unittest.TestCase):
    def window(self, items):
        w = MainWindow()

        def close():
            w.modified = False
            w.close()
            w.deleteLater()
        self.addCleanup(close)
        w.settings.setValue('typeart/mode', 'ajouter')
        self.show(w, items)
        return w

    @staticmethod
    def show(w, items):
        d = Document()
        for it in items:
            d.add(it)
        w._open_in_tab(d, None, modified=False)
        w.canvas.select([x for L in w.canvas.doc.layers for x in L.items])

    @staticmethod
    def relief(seed=3):
        return GB.encode(bumps(seed=seed), 0.0, 6.0, .1, GB.GalbeSpec(), 1, 'R')

    @staticmethod
    def mark(x, y):
        return F.make(F.Marker(cx=x, cy=y), 1)

    def acts(self, w):
        """{nom : (objets choisis, commande)}."""
        zone = lambda: Shape(path=star(4, 3, 1), tool=1)                        # noqa: E731
        curve = lambda: Shape(path=geom.Path([geom.polyline([(1, 1), (4, 3), (7, 1)])]), tool=1)   # noqa: E731
        op = lambda k, **p: (lambda: [self.relief(), zone()], lambda: w.relief_op(k, p))          # noqa: E731
        vols = lambda: [SO.make_shape(SO.sphere(3 * i, 0, 0, 2), 1) for i in range(2)]             # noqa: E731
        ext = {'height': 4.0, 'direction': 'plus', 'height2': 5.0, 'through': False, 'taper': 0.0, 'z0': 0.0,
               'operation': 'subtract', 'delete': True}
        return {
            'copie': (lambda: [self.relief(), zone()], lambda: w.relief_copy('circular', {'count': 4, 'total': 360.0})),
            'perlage': (lambda: [self.relief(), zone(), curve()], lambda: w.relief_copy('curve', {'count': 4})),
            'facette': (lambda: [zone(), self.mark(0, 0), self.mark(5, 0), self.mark(0, 5)],
                        lambda: w.typeart_plane(TA.PlaneSpec())),
            'révolution': (lambda: [curve(), self.mark(0, 0), self.mark(8, 0)],
                           lambda: w.typeart_revolution(TA.RevolutionSpec())),
            'dôme par profil': (lambda: [curve()], lambda: w.relief_revolution(P3.RevolutionSpec())),
            'fusion': (lambda: [self.relief(), self.relief(5)], lambda: w.relief_merge()),
            'poser': (lambda: [self.relief(), self.relief(5)], lambda: w.relief_place('base_zmax')),
            'niveau': (lambda: [self.relief(), self.mark(1, 1), self.mark(5, 1), self.mark(3, 4)],
                       lambda: w.relief_level()),
            'tranches': (lambda: [self.relief()], lambda: w.relief_slices({'first': .1, 'step': .3, 'count': 3})),
            'effacer': (lambda: [self.relief(), zone()], lambda: w.relief_keep(False)),
            'extraire': (lambda: [self.relief(), zone()], lambda: w.relief_extract(False)),
            'lissage': (lambda: [self.relief(), zone()], lambda: w.galbe_smooth(2)),
            'trous': op('relief_fill'), 'inverser': op('relief_invert'), 'bordure': op('relief_border', width=.5),
            'facettes au bord': op('relief_facets', distance=.5),
            'matrice': op('relief_punch', kind='les_deux', offset=.2),
            'outil': op('relief_tool'), 'volume': (lambda: [self.relief()], lambda: w.relief_to_solid({})),
            'extrusion': (lambda: vols() + [zone()], lambda: w.solid_extrude(ext)),
            'soustraction': (vols, lambda: w.solid_boolean('subtract')),
            'tirer': (lambda: vols()[:1] + [Shape(path=star(0, 0, 1), tool=1)],
                      lambda: w.solid_presspull({'height': 2.0, 'top': True, 'z0': 0.0}))}

    def test_done_or_cancelled(self):
        """Annulée, une commande laisse tout tel quel ; menée au bout, un Ctrl+Z la défait."""
        w = self.window([])
        for name, (items, act) in self.acts(w).items():
            with self.subTest(name):
                self.show(w, items())
                before, depth = [list(L.items) for L in w.canvas.doc.layers], len(w.canvas.doc.undo) if hasattr(
                    w.canvas.doc, 'undo') else None
                chosen = list(w.canvas.selection)
                with mock.patch.object(UP, 'run', side_effect=progress.Cancelled) as run:
                    self.assertFalse(act())
                self.assertEqual(run.call_count, 1)
                self.assertEqual([list(L.items) for L in w.canvas.doc.layers], before)
                if depth is not None:
                    self.assertEqual(len(w.canvas.doc.undo), depth)
                self.assertFalse(w.modified)
                w.canvas.select(chosen)
                with mock.patch.object(UP, 'run', wraps=UP.run) as run:
                    self.assertTrue(act())
                self.assertGreaterEqual(run.call_count, 1)
                self.assertTrue(w.modified)
                w.undo()
                self.assertEqual([len(L.items) for L in w.canvas.doc.layers], [len(x) for x in before])

    def test_many_shapes_followed(self):
        """Des centaines de formes : leur réunion aussi est un calcul suivi."""
        items = [Shape(path=geom.Path([geom.rect(3.0 * (i % 20), 3.0 * (i // 20), 2, 2)]), tool=1) for i in range(120)]
        w = self.window(items)
        with mock.patch.object(UP, 'run', wraps=UP.run) as run:
            self.assertIsNotNone(w.typeart_extrude(TA.ExtrudeSpec()))
        self.assertEqual(run.call_count, 2)

    def test_error_still_said(self):
        w = self.window([Shape(path=star(4, 3, 1), tool=1), *(self.mark(i, i) for i in range(3))])
        self.assertIsNone(w.typeart_plane(TA.PlaneSpec()))
        self.assertIn('alignés', w.statusBar().currentMessage())
        self.assertEqual(len(w.canvas.doc.layers[0].items), 4)

    def test_really_stops(self):
        """Annuler pendant une copie : la fenêtre est rendue et le fil de calcul s'arrête."""
        import threading
        w = self.window([self.relief(), Shape(path=star(4, 3, 1), tool=1)])
        items, done = list(w.canvas.doc.layers[0].items), []
        real = GB.combine

        def slow(*a, **k):
            time.sleep(.02)
            done.append(1)
            return real(*a, **k)
        with mock.patch.object(GB, 'combine', slow), mock.patch.object(UP, 'AUTO_CANCEL_AFTER_MS', 100):
            self.assertIsNone(w.relief_copy('circular', {'count': 400, 'total': 360.0}))
            end = time.monotonic() + 5
            while any(t.name.startswith('vd-calcul') for t in threading.enumerate()) and time.monotonic() < end:
                time.sleep(.01)
        self.assertFalse(any(t.name.startswith('vd-calcul') for t in threading.enumerate()))
        self.assertLess(len(done), 200)
        self.assertEqual(w.canvas.doc.layers[0].items, items)

    def test_closing_waits(self):
        """La fenêtre fermée pendant le calcul : elle attend la fin, le résultat est posé, puis elle se ferme."""
        w = self.window([self.relief(), Shape(path=star(4, 3, 1), tool=1)])
        w.show()
        import threading
        real, seen, asked = R.multicopy, [], threading.Event()

        def slow(*a, **k):                               # le calcul dure jusqu'à la fermeture demandée
            asked.wait(20)
            return real(*a, **k)

        def close():
            w.close()
            seen.append(w.isVisible())
            asked.set()
        QTimer.singleShot(100, close)
        with mock.patch.object(R, 'multicopy', slow):
            self.assertIsNotNone(w.relief_copy('circular', {'count': 3, 'total': 360.0}))
        self.assertEqual(seen, [True])
        w.modified = False
        with mock.patch.object(w, '_confirm_discard', return_value=True):
            end = time.monotonic() + 5
            while w.isVisible() and time.monotonic() < end:
                app.processEvents()
                time.sleep(.01)
        self.assertFalse(w.isVisible())


if __name__ == '__main__':
    unittest.main()
