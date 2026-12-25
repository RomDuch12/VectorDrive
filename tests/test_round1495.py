"""Round « rlisse2 » (25/12) : Courbe lisse et points minimaux plus rapides, mêmes tracés ; reliefs et volumes posés sur
beaucoup d'objets sans figer la fenêtre, avec Annuler."""
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import (curvefit, decal_native, galbe as GB, geom, primitives3d as P3, progress,  # noqa: E402
                              smoothcurve, solids as SO, typeart as TA, workers)
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.ui import progress as UP  # noqa: E402
from vectordrive.ui.main_window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


def wave(n=60, a=.2, closed=True, r=12.0):
    turn = 2 * math.pi if closed else 4.0
    return geom.Path([geom.polyline([(r * (1 + a * math.sin(5 * t)) * math.cos(t) + 31.7, r * math.sin(t) - 8.3)
                                     for t in (turn * i / n for i in range(n))], closed=closed)])


def values(p):
    return [(c.closed, [(type(s).__name__, s.controls(), getattr(s, 'w', None)) for s in c.segments]) for c in p.contours]


def direct_circle(P, tol):
    """`_fit_circle` tel qu'il était (25/12) : la référence des mêmes nombres."""
    if len(P) < 3:
        return None
    m = P.mean(axis=0)
    X = P - m
    A = np.column_stack([X[:, 0], X[:, 1], np.ones(len(X))])
    sol, *_ = np.linalg.lstsq(A, (X ** 2).sum(axis=1), rcond=None)
    c = np.array([sol[0] / 2, sol[1] / 2]) + m
    if not np.isfinite(c).all():
        return None
    S, E = P[0], P[-1]
    chord = E - S
    L = float(np.hypot(*chord))
    if L > 1e-9:
        n = np.array([-chord[1], chord[0]]) / L
        mid = (S + E) / 2
        c = mid + n * float((c - mid) @ n)
    r = float(np.hypot(*(S - c)))
    if not 1e-6 < r < curvefit.R_MAX or float(np.abs(np.hypot(*(P - c).T) - r).max()) > tol:
        return None
    a = np.unwrap(np.arctan2(P[:, 1] - c[1], P[:, 0] - c[0]))
    d = np.diff(a)
    sweep = float(a[-1] - a[0])
    sign = 1.0 if sweep >= 0 else -1.0
    if (d * sign < -1e-6).any():
        return None
    if L <= 1e-9:
        if abs(abs(sweep) - 2 * math.pi) > 1e-3:
            return None
        sweep = 2 * math.pi * sign
    elif abs(sweep) >= 2 * math.pi:
        return None
    return (float(c[0]), float(c[1])), r, math.degrees(float(a[0])), math.degrees(sweep)


class Lisse(unittest.TestCase):
    def test_plain_numbers(self):
        """La courbe lisse rend des nombres de Python : le moteur natif refuse ceux de numpy."""
        for closed in (True, False):
            for s in smoothcurve.smooth(wave(closed=closed)).contours[0].segments:
                self.assertTrue(all(type(v) is float for q in s.controls() for v in q))

    @unittest.skipUnless(decal_native.NATIVE is not None, 'moteur natif absent')
    def test_native_takes_it(self):
        self.assertTrue(decal_native._ready())
        self.assertIsNotNone(decal_native.run_points(smoothcurve.smooth(wave()).contours[0].segments, .01))

    def test_circle_same_numbers(self):
        r = random.Random(5)
        found = 0
        for k in range(600):
            R, n = 10 ** r.uniform(-1, 3), r.choice((3, 4, 9, 40))
            a0, sweep = r.uniform(-7, 7), r.choice((-1, 1)) * r.choice((.01, .4, 3.0, 5.9, 2 * math.pi))
            P = np.array([(R * math.cos(a0 + sweep * i / (n - 1)) + 100 + r.uniform(-.004, .004),
                           R * math.sin(a0 + sweep * i / (n - 1)) - 40) for i in range(n)])
            if sweep > 6:
                P[-1] = P[0]
            want = direct_circle(P, .01)
            found += want is not None
            self.assertEqual(curvefit._fit_circle(P, .01), want)
        self.assertGreater(found, 100)

    def test_each_circle_once(self):
        """Un même morceau de la boucle n'est ajusté qu'une fois, d'où que parte la boucle ; un segment seul, jamais."""
        with mock.patch.object(curvefit, '_fit_circle', wraps=curvefit._fit_circle) as fit:
            curvefit.smooth(wave(), 2.0, 1.0, .01, .01)
        seen = [(c.args[0].tobytes(), c.args[1]) for c in fit.call_args_list]
        self.assertGreater(len(seen), 0)
        self.assertEqual(len(seen), len(set(seen)))

    def test_ends_not_exactly_shared(self):
        """Des bouts communs à 5e-10 près : rien n'est repris d'un départ à l'autre, le tracé reste dans l'écart."""
        c = smoothcurve.smooth(wave()).contours[0]
        segs = [geom.Cubic((s.p0[0] + 5e-10, s.p0[1]), s.p1, s.p2, s.p3) for s in c.segments]
        runs = []
        real = curvefit._Run

        def spy(*a):
            runs.append(real(*a))
            return runs[-1]
        with mock.patch.object(curvefit, '_Run', spy):
            out = curvefit._ring(segs, .01)
        self.assertLess(len(out), len(segs))
        self.assertGreater(len(runs), 1)
        self.assertEqual(len({id(r.known) for r in runs}), len(runs))

    def test_smooth_paths(self):
        paths = [wave(), wave(40, .1, False), wave(90, .3)]
        rep, all_ = {}, {}
        want = [curvefit.smooth(p, 2.0, 1.0, .01, .01, rep) for p in paths]
        got = curvefit.smooth_paths(paths, 2.0, 1.0, .01, .01, all_)
        self.assertEqual([values(p) for p in got], [values(p) for p in want])
        self.assertEqual(all_, rep)

    def test_window_command_many(self):
        """La commande confie tous les tracés d'un coup à `adaptive_map` (processus quand c'est long)."""
        w = Fenetre.window(self, [Shape(path=wave()), Shape(path=wave(50, .1))])
        want = [values(curvefit.smooth(s.path, 2.0, 1.0, .01, .01)) for s in w.canvas.selection]
        with mock.patch.object(workers, 'adaptive_map', wraps=workers.adaptive_map) as many:
            w.smooth_curve_dialog({'length': 2.0, 'sharpness': 1.0, 'tolerance': .01})
        self.assertEqual(len(many.call_args_list[0].args[1]), 2)
        self.assertEqual([values(s.path) for s in w.canvas.selection], want)


class Fenetre(unittest.TestCase):
    def window(self, items):
        w = MainWindow()

        def close():
            w.modified = False
            w.close()
            w.deleteLater()
        self.addCleanup(close)
        d = Document()
        for it in items:
            d.add(it)
        w._open_in_tab(d, None, modified=False)
        w.canvas.select(list(w.canvas.doc.layers[0].items))
        return w

    @staticmethod
    def squares(n):
        return [Shape(path=geom.Path([geom.rect(6.0 * (i % 10), 6.0 * (i // 10), 4, 3)]), tool=1) for i in range(n)]

    def acts(self, w):
        return {'dôme': lambda: w.typeart_dome(TA.DomeSpec()),
                'sphère': lambda: w.relief_primitive(P3.PrimitiveSpec(kind='sphere')),
                'extrudé': lambda: w.typeart_extrude(TA.ExtrudeSpec()),
                'volume': lambda: w.solid_primitive('sphere', {'r': 3.0, 'z': 3.0}),
                'extrusion': lambda: w.solid_extrude({
                    'height': 4.0, 'direction': 'plus', 'height2': 5.0, 'through': False, 'taper': 0.0, 'z0': 0.0,
                    'operation': 'nouveau', 'delete': True}),
                'révolution': lambda: w.solid_revolve({'angle': 360.0, 'start': 0.0, 'delete': True})}

    def test_done_and_cancelled(self):
        """Chaque commande passe par le calcul suivi : elle pose son résultat ; annulée, le dessin ne change pas."""
        w = self.window(self.squares(3))
        for name in self.acts(w):
            with self.subTest(name):
                w.canvas.select(list(w.canvas.doc.layers[0].items)[:3])
                items = list(w.canvas.doc.layers[0].items)
                with mock.patch.object(UP, 'run', side_effect=progress.Cancelled) as run:
                    self.assertFalse(self.acts(w)[name]())
                self.assertEqual(run.call_count, 1)
                self.assertEqual(list(w.canvas.doc.layers[0].items), items)
                with mock.patch.object(UP, 'run', wraps=UP.run) as run:
                    self.assertTrue(self.acts(w)[name]())
                self.assertEqual(run.call_count, 1)
                w.undo()

    def test_relief_stops_between_two(self):
        """Annuler est vu entre deux solides d'un relief."""
        spots = [(3.0 * i, 0.0) for i in range(8)]
        for build in (lambda: TA.dome(spots, TA.DomeSpec()), lambda: P3.primitive_relief(P3.PrimitiveSpec(), spots)):
            task = progress.Task('x')
            seen = []

            def report(f, text=None):
                seen.append(f)
                if len(seen) == 3:
                    task.cancel()
            task.report = report
            token = progress.attach(task)
            try:
                with self.assertRaises(progress.Cancelled):
                    build()
            finally:
                progress.detach(token)
            self.assertEqual(len(seen), 3)

    def test_solids_same(self):
        jobs = [('sphere', (1.0, 2.0, 3.0, 4.0), 'Boule', 2), ('box', (0, 0, 0, 5, 6, 7), 'Pavé', 1),
                ('cone', (1, 1, 0, 4, 5, 1), 'Cône', 1)]
        for (kind, args, name, tool), it in zip(jobs, SO.made_shapes(jobs)):
            s, got = getattr(SO, kind)(*args), SO.of_item(it)
            self.assertTrue(np.array_equal(s.verts, got.verts) and np.array_equal(s.tris, got.tris))
            self.assertEqual((it.name, it.tool, got.name), (name, tool, name))

    def test_solid_error_said(self):
        w = self.window(self.squares(2))
        self.assertEqual(w.solid_primitive('sphere', {'r': 0.0, 'z': 3.0}), [])
        self.assertIn('rayon nul', w.statusBar().currentMessage())
        self.assertEqual(len(w.canvas.doc.layers[0].items), 2)

    def test_relief_same_map(self):
        spots = [(3.0, 2.0), (9.0, 4.0), (5.5, 3.0)]
        H, *_ = GB.decode(P3.primitive_relief(P3.PrimitiveSpec(kind='sphere', size_x=6.0, height=0.0), spots))
        self.assertAlmostEqual(float(H.max()), 3.0, places=2)


if __name__ == '__main__':
    unittest.main()
