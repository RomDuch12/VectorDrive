"""Round « rrust3 » : la simplification des passes 3D (`cam.advanced._simplify`, et la ligne numpy des balayages de
`advanced._raster_rows` et `mill3d._raster_rows`) passe par le moteur natif (`vdpathops`, Rust, module `simplify`),
et les courbes de niveau des ébauches 3D (`cam.mill3d.iso_segments`) par le module `isoline` du même moteur — mêmes
points gardés et même tableau de segments au bit près, donc mêmes parcours de finition, d'ébauche et de reprise 3D ;
le code Python reste le repli (moteur absent, d'une version sans ces fonctions, sonde en écart, entrée hors du
domaine, VECTORDRIVE_SIMPLIFIE_PYTHON=1, VECTORDRIVE_ISOLIGNES_PYTHON=1)."""
import importlib
import math
import os
import pathlib
import random
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrust3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.pop('VECTORDRIVE_SIMPLIFIE_PYTHON', None)
os.environ.pop('VECTORDRIVE_ISOLIGNES_PYTHON', None)

import numpy as np  # noqa: E402

try:
    from vectordrive import vdpathops  # noqa: E402
except ImportError:                              # plate-forme sans moteur natif : le repli seul est essayé
    vdpathops = None
from vectordrive.cam import advanced as A  # noqa: E402
from vectordrive.cam import isoline_native as IN  # noqa: E402
from vectordrive.cam import mill3d as M3  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import simplify_native as SN  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core.document import Document  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
# le moteur natif livré, éprouvé par sa sonde (None : plate-forme sans lui, ou sonde en écart — autre Python, autre
# bibliothèque C : le repli est alors seul essayé, et c'est le comportement voulu)
ENGINE = SN._native()
ISO = IN._native()
needs_engine = unittest.skipIf(ENGINE is None or ISO is None, 'moteur natif absent ou écarté par sa sonde : seul '
                               'le repli est essayé')


class python_only:
    """Le code Python d'avant (repli), pour les deux fonctions."""

    def __enter__(self):
        self.p = [mock.patch.object(SN, 'NATIVE', None), mock.patch.object(IN, 'NATIVE', None)]
        for p in self.p:
            p.start()
        return self

    def __exit__(self, *_):
        for p in self.p:
            p.stop()
        return False


class counted:
    """Compte les appels au moteur natif (fonction `name` de `vdpathops`) et vérifie qu'il a rendu un résultat (pas
    None, qui laisserait le travail au code Python)."""

    def __init__(self, test, *names):
        self.test, self.names, self.calls = test, names, 0

    def __enter__(self):
        self.patches = []
        for name in self.names:
            real = getattr(vdpathops, name)

            def call(*a, _real=real, **k):
                out = _real(*a, **k)
                self.test.assertIsNotNone(out, 'travail rendu au code Python')
                self.calls += 1
                return out
            p = mock.patch.object(vdpathops, name, call)
            p.start()
            self.patches.append(p)
        return self

    def __exit__(self, kind, *_):
        for p in self.patches:
            p.stop()
        if kind is None:
            self.test.assertGreater(self.calls, 0, 'moteur natif jamais appelé')
        return False


def rows(seed, count=300):
    """Lignes fabriquées : marches, bruit autour de la tolérance, hélices, points confondus, retours en arrière."""
    rng = random.Random(seed)
    for k in range(count):
        n = rng.choice((3, 4, 7, 40, 300))
        kind = k % 5
        if kind == 0:
            pts = [(i * 0.1, 2.0, round(rng.gauss(0, 0.003), 4) - 1.0) for i in range(n)]
        elif kind == 1:
            pts = [(5 * math.cos(i / 7), 5 * math.sin(i / 7), -i * 0.01) for i in range(n)]
        elif kind == 2:
            pts = [(float(i // 3), 0.5, math.floor(i / 5) * -0.25) for i in range(n)]
        elif kind == 3:
            p = (rng.uniform(-1e4, 1e4), rng.uniform(-1e4, 1e4), rng.uniform(-50, 0))
            pts = [p] * rng.randint(1, 3) + [(p[0] + rng.uniform(-1, 1) * 10 ** rng.randint(-9, 2),
                                              p[1], p[2] + rng.uniform(-1e-3, 1e-3)) for _ in range(n)]
        else:
            xs = [rng.uniform(0, 30) for _ in range(n)]
            pts = [(x, -x * 1e-7, rng.choice((0.0, -0.0, 1e-300, -2.5))) for x in xs]
        yield pts, rng.choice((0.0, 1e-9, 0.001, 0.002, 0.01, 0.2, 2))


def stl_file(folder) -> str:
    """Pièce fabriquée (binaire STL) : un dôme et une cuvette sur une dalle, 40 × 30 mm, surface du dessus."""
    nx, ny = 81, 61
    x, y = np.meshgrid(np.linspace(0, 40, nx), np.linspace(0, 30, ny))
    z = 6.0 * np.exp(-((x - 12) ** 2 + (y - 15) ** 2) / 40.0) - 4.0 * np.exp(-((x - 29) ** 2 + (y - 13) ** 2) / 25.0)
    z = np.where((x > 31) & (y > 20), 2.5, z)                 # un plateau à flanc droit
    P = np.stack([x, y, z], axis=-1)
    tris = []
    for j in range(ny - 1):
        for i in range(nx - 1):
            a, b, c, d = P[j, i], P[j, i + 1], P[j + 1, i + 1], P[j + 1, i]
            tris += [(a, b, c), (a, c, d)]
    T = np.asarray(tris, dtype=np.float32)
    rec = np.zeros(len(T), dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])
    rec['v'] = T
    path = os.path.join(folder, 'piece.stl')
    with open(path, 'wb') as f:
        f.write(b'piece fabriquee'.ljust(80, b' ') + struct.pack('<I', len(T)) + rec.tobytes())
    return path


def maps(seed):
    """Cartes fabriquées : sinus, plateaux exactement à 0, cols, valeurs non finies, une seule ligne ou colonne."""
    rng = np.random.default_rng(seed)
    for k in range(25):
        ny, nx = int(rng.integers(1, 60)), int(rng.integers(1, 80))
        y, x = np.mgrid[0:ny, 0:nx].astype(float)
        F = np.sin(x / rng.uniform(1, 9)) * np.cos(y / rng.uniform(1, 9)) - rng.uniform(-0.5, 0.5)
        if k % 3 == 0:
            F = np.round(F * 3) / 3
        if k % 4 == 0:
            F[rng.random(F.shape) < 0.05] = rng.choice([np.inf, -np.inf, np.nan])
        if k % 5 == 0:
            F = np.where(rng.random(F.shape) < 0.5, -1.0, 1.0)
        g = M3.Grid(np.float64(rng.uniform(-50, 50)), float(rng.uniform(-50, 50)), nx, ny,
                    float(rng.choice([0.05, 0.1, 0.2, 0.3])))
        yield F, g


class Engine(unittest.TestCase):

    @needs_engine
    def test_delivered_pyd_has_the_new_engines(self):
        data = (ROOT / 'vectordrive' / 'vdpathops.pyd').read_bytes()
        for word in (b'SIMPLIFY_API', b'ISOLINE_API', b'ARCFIT_API', b'SEGDIST_API', b'STAMP_API', b'MESH3D_API'):
            self.assertIn(word, data)
        for word in (b'Users', b'AppData', b'scratchpad', b'DELL'):
            self.assertNotIn(word, data)
            self.assertNotIn(word.decode().encode('utf-16-le'), data)
        self.assertGreaterEqual(vdpathops.SIMPLIFY_API, 1)
        self.assertGreaterEqual(vdpathops.ISOLINE_API, 1)

    @needs_engine
    def test_probes_pass_on_this_machine(self):
        self.assertIs(SN._native(), ENGINE)
        self.assertIs(IN._native(), IN.NATIVE)
        self.assertTrue(SN._probe(ENGINE))
        self.assertTrue(IN._probe(IN.NATIVE))

    @needs_engine
    def test_sum_and_square_like_python(self):
        """`sum` compensée de Python et `** 2` (pow de la bibliothèque C, qui diffère parfois de x * x)."""
        rng = random.Random(3)
        vals = [(rng.uniform(-1, 1) * 10.0 ** rng.randint(-12, 12), rng.uniform(-1, 1) * 10.0 ** rng.randint(-12, 12),
                 rng.uniform(-1, 1)) for _ in range(20000)]
        vals += [(a, -a * (1 + 1e-13), 1e-9) for a, _b, _c in vals[:2000]]
        got = ENGINE.simplify3d_probe(vals)
        differ = 0
        for (a, b, c), (s, p) in zip(vals, got):
            self.assertEqual(struct.pack('<d', s), struct.pack('<d', sum(v for v in (a, b, c))))
            self.assertEqual(struct.pack('<d', p), struct.pack('<d', a ** 2))
            differ += a ** 2 != a * a
        if sys.platform == 'win32':                          # UCRT : pow(x, 2) ≠ x * x parfois (glibc : jamais)
            self.assertGreater(differ, 0, 'cas où pow et x * x diffèrent : non couverts')


class Simplify(unittest.TestCase):

    @needs_engine
    def test_same_points_as_python(self):
        with python_only():
            want = [A._simplify(list(p), tol) for p, tol in rows(11)]
        with counted(self, 'simplify3d') as c:
            got = [A._simplify(list(p), tol) for p, tol in rows(11)]
        self.assertGreater(c.calls, 200)
        for g, w in zip(got, want):
            self.assertEqual([tuple(struct.pack('<d', v) for v in q) for q in g],
                             [tuple(struct.pack('<d', v) for v in q) for q in w])

    @needs_engine
    def test_keeps_the_same_objects(self):
        pts = [(float(i), 0.0, float(i % 3)) for i in range(50)]
        got = A._simplify(pts, 0.01)
        self.assertIsInstance(got, list)
        self.assertIsNot(got, pts)
        for q in got:
            self.assertTrue(any(q is p for p in pts))
        short = [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0)]
        self.assertIs(A._simplify(short, 0.1), short)            # comme avant : la liste elle-même

    def test_out_of_domain_goes_to_python(self):
        """Valeurs énormes (le `** 2` de Python lève OverflowError), non finies, entiers, listes, tolérance entière ou
        bizarre : le moteur ne répond pas, le code Python fait comme avant."""
        cases = [([(0.0, 0.0, 0.0), (1e200, 0.0, 0.0), (0.5, 3.0, 0.0)], 0.1, False),
                 ([(0.0, 0.0, 0.0), (1e200, 1e200, 0.0), (0.5, 3.0, 0.0), (1.0, 0.0, 0.0)], 0.1, False),
                 ([(0.0, 0.0, 0.0), (math.nan, 1.0, 0.0), (2.0, 0.0, 0.0), (3.0, 1.0, 0.0)], 0.1, False),
                 ([(0.0, 0.0, 0.0), (math.inf, 1.0, 0.0), (2.0, 0.0, 0.0)], 0.1, False),
                 ([(0, 0, 0), (1, 1, 0), (2, 0, 0), (3, 3, 1)], 0.5, False),
                 ([[0.0, 0.0, 0.0], [1.0, 1.0, 0.0], [2.0, 0.0, 0.0]], 0.5, False),
                 ([(0.0, 0.0, 0.0), (1.0, 1.0), (2.0, 0.0, 0.0)], 0.5, False),
                 ([(0.0, 0.0, 0.0), (1.0, 1.0, 0.0), (2.0, 0.0, 0.0)], 1, True),
                 ([(0.0, 0.0, 0.0), (1.0, 1e-3, 0.0), (2.0, 0.0, 0.0)], 2 ** 60, False),
                 ([(0.0, 0.0, 0.0), (1.0, 1.0, 0.0), (2.0, 0.0, 0.0)], np.float32(0.5), False),
                 ((((0.0, 0.0, 0.0), (1.0, 1.0, 0.0), (2.0, 0.0, 0.0))), 0.5, False),
                 ([(0.0, 0.0, 0.0), (1.0, 1.0, 0.0), (2.0, 0.0, 0.0)], math.nan, True)]
        for pts, tol, native in cases:
            with python_only():
                try:
                    want = A._simplify(pts, tol)
                except (OverflowError, IndexError) as ex:
                    want = type(ex)
            if isinstance(want, type):
                self.assertRaises(want, A._simplify, pts, tol)
            else:
                self.assertEqual(A._simplify(pts, tol), want)
            if ENGINE is not None:
                got = SN.simplify(pts, tol)
                if native:
                    self.assertEqual(got, want)
                else:
                    self.assertIsNone(got, (pts, tol))

    def test_raster_rows_of_advanced(self):
        """Relief et finition 2,5D (`advanced._raster_rows`, aussi sur la carte transposée) : mêmes mouvements."""
        class Rec:
            def __init__(self):
                self.out = []

            def __getattr__(self, name):
                return lambda *a: self.out.append((name, a))
        y, x = np.mgrid[0:70, 0:90].astype(float)
        T = np.maximum(-1.2, 0.6 * np.sin(x / 7.0) * np.cos(y / 5.0) - 0.7 + np.round(x / 30.0) * 0.05)
        setup = M.CamSetup()
        tool = M.CamTool(name='B1', kind='boule', diameter=1.0)
        runs = []
        for engine in (False, True):
            em1, em2 = Rec(), Rec()
            if engine and ENGINE is not None:
                with counted(self, 'simplify3d_row'):
                    A._raster_rows(em1, setup, tool, T, -3.0, 2.0, 0.1, [-0.4, -1.2])
                    A._raster_rows(em2, setup, tool, T.T, 2.0, -3.0, 0.1, [-1.2])
            else:
                with python_only():
                    A._raster_rows(em1, setup, tool, T, -3.0, 2.0, 0.1, [-0.4, -1.2])
                    A._raster_rows(em2, setup, tool, T.T, 2.0, -3.0, 0.1, [-1.2])
            runs.append((em1.out, em2.out))
        self.assertGreater(len(runs[0][0]), 100)
        self.assertEqual(runs[0], runs[1])

    @needs_engine
    def test_row_same_as_list(self):
        rng = np.random.default_rng(5)
        xs = np.ascontiguousarray(-3.0 + np.arange(400) * 0.05)
        for k in range(60):
            zrow = np.maximum(np.round(rng.normal(0, 0.004, 400).cumsum(), 4) - 1.0, -1.02)
            a = int(rng.integers(0, 390))
            b = int(rng.integers(a + 1, 401))
            tol = float(rng.choice([0.0005, 0.002, 0.01]))
            y = float(k) * 0.1
            for idx in (range(a, b), range(b - 1, a - 1, -1)):
                want = A._simplify([(float(xs[i]), y, float(zrow[i])) for i in idx], tol)
                got = SN.row(xs, y, zrow, idx, tol)
                self.assertEqual(got, want)
                self.assertTrue(all(type(v) is float for q in got for v in q))

    @needs_engine
    def test_no_convoy_with_a_busy_python_thread(self):
        """Lignes courtes avec un autre fil Python occupé à côté (index de formes, sauvegarde…) : le moteur garde le
        verrou global pour ces appels courts. S'il le rendait à chaque ligne, il attendrait l'intervalle de bascule
        (5 ms) pour le reprendre, à chaque ligne, et deviendrait plus lent que le code Python d'avant sans voisin
        (relecture : 0,04 s → 7,7 s pour 500 lignes de 600 points)."""
        rng = np.random.default_rng(9)
        n, count = 600, 200
        xs = np.arange(n) * 0.02
        zs = [np.round(rng.normal(0, 0.004, n).cumsum(), 4) - 1.0 for _ in range(8)]

        def native():
            for k in range(count):
                self.assertIsNotNone(SN.row(xs, 1.0, zs[k % 8], range(n), 0.002))

        with python_only():
            t0 = time.perf_counter()
            for k in range(count):
                A._simplify([(float(xs[i]), 1.0, float(zs[k % 8][i])) for i in range(n)], 0.002)
            python_alone = time.perf_counter() - t0
        stop = []

        def spin():
            x = 0
            while not stop:
                x += 1
        th = threading.Thread(target=spin, daemon=True)
        th.start()
        try:
            time.sleep(0.02)
            t0 = time.perf_counter()
            native()
            busy = time.perf_counter() - t0
        finally:
            stop.append(True)
            th.join()
        self.assertLess(busy, python_alone / 3, (busy, python_alone))

    @needs_engine
    def test_row_refuses_what_python_must_do(self):
        xs = np.arange(10.0)
        z = np.zeros(10)
        for args in ((xs.astype(np.float32), 0.0, z, range(10)), (xs, 0.0, z, range(0, 10, 2)),
                     (xs, 0.0, z, range(-1, 5)), (xs, 0.0, z, range(0, 11)), (xs, 0.0, z, [0, 1, 2]),
                     (xs, np.float64(0.0), z, range(10)), (xs.reshape(2, 5), 0.0, z, range(5)),
                     (xs, 0.0, np.r_[z[:9], np.inf], range(10)), (xs.astype('>f8'), 0.0, z, range(10))):
            self.assertIsNone(SN.row(*args, 0.01), args[3])
        self.assertEqual(SN.row(xs, 1.0, z, range(5, 5), 0.01), None)
        self.assertEqual(SN.row(xs, 1.0, z, range(3, 5), 0.01), [(3.0, 1.0, 0.0), (4.0, 1.0, 0.0)])


class Isolines(unittest.TestCase):

    @needs_engine
    def test_same_array_as_numpy(self):
        with python_only():
            want = [M3.iso_segments(F, g) for F, g in maps(2)]
        with counted(self, 'isoline_segments') as c:
            got = [M3.iso_segments(F, g) for F, g in maps(2)]
        self.assertEqual(c.calls, len(want))
        for g, w in zip(got, want):
            self.assertEqual(g.shape, w.shape)
            self.assertEqual(g.dtype, w.dtype)
            self.assertEqual(g.tobytes(), w.tobytes())
            self.assertTrue(g.flags.writeable)

    @needs_engine
    def test_empty_and_odd_inputs(self):
        g = M3.Grid(0.0, 0.0, 4, 3, 0.5)
        out = M3.iso_segments(np.ones((3, 4)), g)
        self.assertEqual(out.shape, (0, 2, 2))
        F = np.sin(np.arange(48.0)).reshape(6, 8)
        with python_only():
            want = M3.iso_segments(F.T, M3.Grid(0.0, 0.0, 6, 8, 0.5))
        self.assertEqual(M3.iso_segments(F.T, M3.Grid(0.0, 0.0, 6, 8, 0.5)).tobytes(), want.tobytes())
        self.assertIsNone(IN.segments(F.astype(np.float32), M3.Grid(0.0, 0.0, 8, 6, 0.5)))
        self.assertIsNone(IN.segments(F, M3.Grid(0.0, 0.0, 8, 6, np.float32(0.5))))
        self.assertIsNone(IN.segments(F.astype('>f8'), M3.Grid(0.0, 0.0, 8, 6, 0.5)))
        with python_only():
            want = M3.iso_segments(F.astype(np.float32), M3.Grid(0.0, 0.0, 8, 6, 0.5))
        self.assertEqual(M3.iso_segments(F.astype(np.float32), M3.Grid(0.0, 0.0, 8, 6, 0.5)).tobytes(), want.tobytes())


class Toolpaths3D(unittest.TestCase):
    """Finition, ébauche et reprise 3D d'une pièce STL fabriquée : mêmes mouvements avec le moteur et sans lui."""

    def setUp(self):
        S.clear_toolpath_cache()
        self.addCleanup(S.clear_toolpath_cache)
        self.path = stl_file(tempfile.mkdtemp())

    def compute_all(self):
        doc = Document()
        s = M.CamSetup()
        b2 = M.CamTool(name='B2', kind='boule', diameter=2.0)
        f4 = M.CamTool(name='F4', kind='fraise', diameter=4.0)
        s.tools = [b2, f4]
        out = []
        for kind, tool, extra in (('surface3d', b2, {}), ('surface3d', b2, {'raster_dir': 'xy'}),
                                  ('ebauche3d', f4, {}), ('reprise3d', b2, {'ref_tool_id': f4.id})):
            op = M.Operation(kind=kind, tool_id=tool.id, depth=0.0, resolution=0.25, model_path=self.path)
            for k, v in extra.items():
                setattr(op, k, v)
            S.clear_toolpath_cache()
            tp = S.compute(doc, s, op)
            out.append(([(m.kind, m.x, m.y, m.z) for m in tp.moves], list(tp.warnings)))
        return out

    def test_same_moves_with_and_without_engine(self):
        with python_only():
            want = self.compute_all()
        self.assertTrue(all(len(mv) > 50 for mv, _w in want))
        if ENGINE is None or ISO is None:
            self.assertEqual(self.compute_all(), want)
            return
        with counted(self, 'simplify3d_row') as rowc, counted(self, 'isoline_segments') as isoc:
            got = self.compute_all()
        self.assertGreater(rowc.calls, 10)
        self.assertGreater(isoc.calls, 1)
        self.assertEqual(got, want)


class Fallback(unittest.TestCase):

    def reload(self, mod):
        self.addCleanup(importlib.reload, mod)
        return importlib.reload(mod)

    def test_environment_forces_python(self):
        with mock.patch.dict(os.environ, {'VECTORDRIVE_SIMPLIFIE_PYTHON': '1', 'VECTORDRIVE_ISOLIGNES_PYTHON': '1'}):
            self.assertIsNone(self.reload(SN).NATIVE)
            self.assertIsNone(self.reload(IN).NATIVE)
            pts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0), (3.0, 1.0, 0.0)]
            self.assertEqual(A._simplify(pts, 0.01), [pts[0], pts[2], pts[3]])
            self.assertEqual(M3.iso_segments(-np.ones((1, 1)), M3.Grid(0.0, 0.0, 1, 1, 1.0)).shape, (4, 2, 2))

    def test_old_engine_without_the_functions(self):
        old = types.SimpleNamespace(ARCFIT_API=1, STAMP_API=1)
        with mock.patch('vectordrive.vdpathops', old, create=True):
            self.assertIsNone(self.reload(SN).NATIVE)
            self.assertIsNone(self.reload(IN).NATIVE)
        pts = [(0.0, 0.0, 0.0), (1.0, 0.5, 0.0), (2.0, 0.0, 0.0)]
        with python_only():
            self.assertEqual(A._simplify(pts, 0.01), pts)

    def test_probe_mismatch_discards_engine(self):
        """Une bibliothèque C ou un Python qui calcule autrement : la sonde voit l'écart, le code Python reste."""
        bad = types.SimpleNamespace(SIMPLIFY_API=1, ISOLINE_API=1,
                                    simplify3d_probe=lambda vals: [(s + 1e-300 if s else 1.0, p) for s, p in
                                                                   ((sum(v for v in t), t[0] ** 2) for t in vals)],
                                    simplify3d=lambda pts, tol: pts[:2], simplify3d_row=lambda *a: [],
                                    isoline_segments=lambda F, x0, y0, res: bytearray(32))
        with mock.patch.object(SN, 'NATIVE', bad), mock.patch.object(SN, '_SURE', None):
            pts = [(0.0, 0.0, 0.0), (1.0, 2.0, 0.0), (2.0, 0.0, 0.0), (3.0, 0.0, 0.0), (4.0, 0.0, 0.0)]
            self.assertEqual(A._simplify(pts, 0.01), pts[:3] + pts[4:])
            self.assertIsNone(SN.NATIVE)
        with mock.patch.object(IN, 'NATIVE', bad), mock.patch.object(IN, '_SURE', None):
            F = np.array([[-1.0, 1.0], [1.0, 1.0]])
            with python_only():
                want = M3.iso_segments(F, M3.Grid(0.0, 0.0, 2, 2, 1.0))
            got = M3.iso_segments(F, M3.Grid(0.0, 0.0, 2, 2, 1.0))
            self.assertEqual(got.tobytes(), want.tobytes())
            self.assertIsNone(IN.NATIVE)

    def test_engine_error_goes_to_python(self):
        def boom(*_a, **_k):
            raise ValueError('essai')
        bad = types.SimpleNamespace(simplify3d=boom, simplify3d_row=boom, isoline_segments=boom)
        with mock.patch.object(SN, 'NATIVE', bad), mock.patch.object(SN, '_SURE', bad), \
                mock.patch.object(IN, 'NATIVE', bad), mock.patch.object(IN, '_SURE', bad):
            pts = [(0.0, 0.0, 0.0), (1.0, 2.0, 0.0), (2.0, 0.0, 0.0)]
            self.assertEqual(A._simplify(pts, 0.01), pts)
            self.assertIsNone(SN.row(np.arange(3.0), 0.0, np.zeros(3), range(3), 0.1))
            self.assertEqual(M3.iso_segments(-np.ones((1, 1)), M3.Grid(0.0, 0.0, 1, 1, 1.0)).shape, (4, 2, 2))

    def test_sources_hook_the_engine_first(self):
        adv = (ROOT / 'vectordrive/cam/advanced.py').read_text(encoding='utf-8')
        mill = (ROOT / 'vectordrive/cam/mill3d.py').read_text(encoding='utf-8')
        self.assertIn('got = _SIMP.simplify(pts, tol)', adv)
        self.assertEqual(adv.count('_SIMP.row(xs, y, zrow, idx, setup.tolerance)'), 1)
        self.assertEqual(mill.count('_SIMP.row(xs, y, zrow, idx, setup.tolerance)'), 1)
        self.assertIn('got = _ISO.segments(F, g)', mill)
        lib = (ROOT / 'natif/vdpathops/src/lib.rs').read_text(encoding='utf-8')
        for line in ('mod simplify;', 'mod isoline;', 'simplify::register(m)?;', 'isoline::register(m)?;'):
            self.assertIn(line, lib)


if __name__ == '__main__':
    unittest.main()
