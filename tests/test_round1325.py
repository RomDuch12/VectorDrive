"""Round « rnat2d » : le lissage en arcs des programmes machine (`cam.arcfit.fit_points`, donc `fit_moves`,
`fit_toolpaths` et le post Robocut) passe par le moteur natif (`vdpathops`, Rust, module `arcfit`) — même découpe au
bit près que le code Python, donc mêmes programmes caractère pour caractère ; le code Python reste le repli (moteur
absent, d'une version sans ces fonctions, sonde en écart, entrée hors du domaine, VECTORDRIVE_ARCS_PYTHON=1).
Et le contrôle du programme relu (`cam.postcheck.samples`, `deviation`) passe par le module `segdist` du même moteur :
mêmes points, même écart et même point le plus loin, mêmes avis ; repli Python de même
(VECTORDRIVE_CONTROLE_PYTHON=1)."""
import importlib
import math
import os
import pathlib
import random
import re
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rnat2d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.pop('VECTORDRIVE_ARCS_PYTHON', None)

import numpy as np  # noqa: E402

from vectordrive.cam import arcfit as A  # noqa: E402
from vectordrive.cam import arcfit_native as AN  # noqa: E402
from vectordrive.cam import model, post, strategies  # noqa: E402
from vectordrive.cam import postcheck as PC  # noqa: E402
from vectordrive.cam import segdist_native as SN  # noqa: E402
from vectordrive.cam.model import Move, Toolpath  # noqa: E402
from vectordrive.cam.post import robocut  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
ENGINE = AN.NATIVE                               # le moteur natif livré (None : plate-forme sans lui)
TOLS = (0.001, 0.005, 0.01, 0.05, 0.1)
needs_engine = unittest.skipIf(ENGINE is None, 'moteur natif absent : seul le repli Python est essayé')


def python_only():
    """Le code Python d'avant (repli)."""
    return mock.patch.object(AN, 'NATIVE', None)


class native_only:
    """Preuve que le moteur natif a fait le travail comparé : chaque découpe demandée (`AN._points`) doit être
    rendue par lui (jamais None, qui la laisserait au code Python), et il y en a au moins une."""

    def __init__(self, test):
        self.test, self.calls = test, 0

    def __enter__(self):
        self.test.assertIsNotNone(AN.NATIVE)
        real = AN._points

        def call(nat, P, tol):
            out = real(nat, P, tol)
            self.test.assertIsNotNone(out, 'découpe rendue au code Python')
            self.calls += 1
            return out
        self.patch = mock.patch.object(AN, '_points', call)
        self.patch.start()
        self.whole = mock.patch('vectordrive.cam.post_native.fit_moves', lambda *_a: None)     # suite par suite
        self.whole.start()
        return self

    def __exit__(self, kind, *_):
        self.patch.stop()
        self.whole.stop()
        if kind is None:
            self.test.assertGreater(self.calls, 0, 'moteur natif jamais appelé')
        return False


def bits(out):
    """Découpe comparable au bit près (centres en octets : +0 et −0 distingués)."""
    return [(j, None if f is None else (struct.pack('<dd', f[0], f[1]), f[2])) for j, f in out]


def piece(rng, start, tol):
    """Un morceau de polyligne depuis `start` : arc à facettes (fines ou grosses, bruité ou non), droite, ou S."""
    x, y = start
    kind = rng.choice(['arc', 'arc', 'arc', 'droite', 's', 'bruit'])
    if kind == 'droite':
        n, dx, dy = rng.randint(1, 12), rng.uniform(-2, 2), rng.uniform(-2, 2)
        return [(x + dx * k, y + dy * k) for k in range(1, n + 1)]
    if kind == 'bruit':
        return [(x + rng.uniform(-1, 1), y + rng.uniform(-1, 1)) for _ in range(rng.randint(1, 8))]
    r = 10 ** rng.uniform(-1.3, 2.9)                                  # 0,05 à 800 mm (au-delà de MAX_RADIUS)
    sag = tol * rng.choice([0.02, 0.2, 0.6, 0.95, 1.05, 3.0])         # flèche des facettes, autour de l'écart
    step = 2 * math.acos(max(-1.0, 1 - min(sag / r, 2.0)))
    sweep = rng.choice([-1, 1]) * rng.choice([0.2, 1.0, 3.0, 5.9, 5.98, 6.5, 13.0])
    n = max(1, min(900, int(abs(sweep) / max(step, 1e-9))))
    a0 = rng.uniform(-math.pi, math.pi)
    cx, cy = x - r * math.cos(a0), y - r * math.sin(a0)
    noise = tol * rng.choice([0.0, 0.0, 1e-3, 0.3, 0.9, 2.5])
    out = []
    for k in range(1, n + 1):
        a = a0 + sweep * k / n
        if kind == 's' and k > n // 2:                                 # S : le sens s'inverse à mi-chemin
            a = a0 + sweep * (n // 2) / n - sweep * (k - n // 2) / n
        rr = r + rng.uniform(-noise, noise)
        out.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return out


def polyline(rng, tol, pieces=None):
    pts = [(rng.uniform(-50, 50), rng.uniform(-50, 50))]
    for _ in range(pieces or rng.randint(1, 6)):
        pts += piece(rng, pts[-1], tol)
        if rng.random() < 0.15:
            pts.append(pts[-1])                                        # point doublé
    return np.array(pts, dtype=float)


def circle_pts(cx, cy, r, n, sweep=2 * math.pi, start=0.0):
    return np.array([(cx + r * math.cos(start + sweep * k / n), cy + r * math.sin(start + sweep * k / n))
                     for k in range(n + 1)], dtype=float)


def job_moves(rng, runs=40, tol=0.01):
    """Un parcours fabriqué : rapides, plongées, suites d'avances à Z constant (arcs et droites), rampes, passes de
    finition, arcs déjà présents."""
    out = []
    for r in range(runs):
        P = polyline(rng, tol)
        z = -0.1 * rng.randint(1, 9)
        out += [Move('rapid', float(P[0, 0]), float(P[0, 1]), 5.0), Move('plunge', float(P[0, 0]), float(P[0, 1]), z)]
        fin = False
        for k, (x, y) in enumerate(P[1:]):
            if rng.random() < 0.01:
                fin = not fin                                          # une passe de finition : sa propre suite
            if rng.random() < 0.01:
                z -= 0.05                                              # rampe : Z qui varie
            if rng.random() < 0.005:
                out.append(Move('arc_cw', float(x), float(y), z, float(x) - 1.0, float(y)))   # arc déjà présent
            else:
                out.append(Move('feed', float(x), float(y), z, fin=fin))
    return out


def flat(moves):
    return [(m.kind, m.x, m.y, m.z, m.cx, m.cy, m.fin) for m in moves]


def gcode(toolpaths, setup, *, title='', machine=None, stem='', box_mm=None):
    """Post d'essai qui écrit des arcs : G0 / G1 / G2 / G3 au micron, I J depuis le départ."""
    lines, pos = [], (0.0, 0.0, 0.0)
    for tp in toolpaths:
        for m in tp.moves:
            if m.is_arc:
                lines.append('%s X%.4f Y%.4f I%.4f J%.4f' % ('G2' if m.kind == 'arc_cw' else 'G3', m.x, m.y,
                                                             m.cx - pos[0], m.cy - pos[1]))
            else:
                lines.append('%s X%.4f Y%.4f Z%.4f' % ('G0' if m.kind == 'rapid' else 'G1', m.x, m.y, m.z))
            pos = (m.x, m.y, m.z)
    return post.PostResult('\n'.join(lines), [], '.nc')


gcode.arcs = True


class Identical(unittest.TestCase):
    """Le moteur natif contre le code Python : la même découpe, au bit près."""

    def both(self, P, tol):
        """Découpe par le moteur natif (prouvé : jamais rendue au code Python) et par le code Python ; égales."""
        nat = AN.fit_points(P, tol)
        self.assertIsNotNone(nat, 'rendu au code Python')
        with python_only():
            py = A.fit_points(P, tol)
        self.assertEqual(bits(nat), bits(py))
        self.assertEqual([(type(j), type(f)) for j, f in nat], [(type(j), type(f)) for j, f in py])
        self.assertEqual(bits(A.fit_points(P, tol)), bits(py))                      # le chemin de l'application
        return nat

    @needs_engine
    def test_engine_delivered_and_used(self):
        self.assertGreaterEqual(getattr(AN._mod, 'ARCFIT_API', 0), 1)               # avant : pas d'ARCFIT_API
        for name in ('arcfit_points', 'arcfit_arc', 'arcfit_probe', 'stamp_many', 'boolean', 'offset', 'TileMap'):
            self.assertTrue(hasattr(AN._mod, name), name)                           # et les fonctions d'avant
        self.assertIs(AN._native(), AN._mod)                                        # la sonde a réussi
        lib = (ROOT / 'natif' / 'vdpathops' / 'src' / 'lib.rs').read_text(encoding='utf-8')
        self.assertIn('mod arcfit;', lib)
        self.assertIn('arcfit::register(m)?', lib)
        self.assertTrue((ROOT / 'natif' / 'vdpathops' / 'src' / 'arcfit.rs').is_file())
        P = circle_pts(10, 5, 6, 120)
        with mock.patch.object(AN, 'fit_points', wraps=AN.fit_points) as spy, \
                mock.patch.object(A, 'arc_of', side_effect=AssertionError):         # le code Python n'est pas appelé
            out = A.fit_points(P, 0.01)
        self.assertEqual(spy.call_count, 1)
        self.assertTrue(all(f is not None for _j, f in out) and 2 <= len(out) <= 3, out)

    @unittest.skipUnless(sys.platform == 'win32' and (ROOT / 'vectordrive' / 'vdpathops.pyd').is_file(),
                         'pas de .pyd dans cet arbre')
    def test_delivered_pyd_has_both_engines(self):
        self.assertIsNotNone(ENGINE)                                                # le .pyd livré offre les arcs
        self.assertIsNotNone(SN.NATIVE)                                             # et les distances
        data = (ROOT / 'vectordrive' / 'vdpathops.pyd').read_bytes()
        self.assertIsNone(re.search(rb'(?i)[a-z]:[\\/](users|documents)[\\/]', data))   # aucun chemin du poste
        for word in (b'Users', b'AppData', b'scratchpad', b'Temp\\claude'):
            self.assertNotIn(word, data)

    @needs_engine
    def test_bricks_same_as_numpy(self):
        X = AN._probe_points()
        x, y = np.ascontiguousarray(X[:, 0]), np.ascontiguousarray(X[:, 1])
        h, a, c, m, total = ENGINE.arcfit_probe(X)
        for got, want in ((h, np.hypot(x, y)), (a, np.arctan2(y, x)), (c, np.cos(np.abs(x) / 2.0)),
                          (m, (x + math.pi) % (2 * math.pi) - math.pi)):
            self.assertEqual(np.asarray(got).tobytes(), want.tobytes())
        self.assertEqual(struct.pack('<d', total), struct.pack('<d', float(x.sum())))
        rng = np.random.default_rng(20261212)                                       # sommes de toutes longueurs
        for n in (1, 7, 8, 9, 127, 128, 129, 255, 1000, 8191, 8192, 8193, 20000):
            Y = np.ascontiguousarray(np.column_stack([rng.uniform(-3, 3, n), np.zeros(n)]))
            self.assertEqual(struct.pack('<d', ENGINE.arcfit_probe(Y)[4]),
                             struct.pack('<d', float(np.ascontiguousarray(Y[:, 0]).sum())), n)

    @needs_engine
    def test_arc_of_identical_on_random_slices(self):
        rng = random.Random(1212)
        seen = {'arc': 0, 'rien': 0}
        for _ in range(300):
            tol = rng.choice(TOLS)
            P = polyline(rng, tol, pieces=2)
            for _k in range(12):
                i = rng.randrange(len(P))
                Q = P[i:i + rng.choice([2, 3, 4, 5, 8, 17, 40, 200])]
                nat = AN.arc_of(Q, tol)
                self.assertIsNot(nat, AN.SKIP)
                py = A.arc_of(Q, tol)
                self.assertEqual(bits([(0, nat)]), bits([(0, py)]))
                seen['arc' if py else 'rien'] += 1
        self.assertGreater(seen['arc'], 100, seen)
        self.assertGreater(seen['rien'], 100, seen)

    @needs_engine
    def test_fit_points_identical_on_random_polylines(self):
        rng = random.Random(20261212)
        arcs = lines = 0
        for _ in range(400):
            tol = rng.choice(TOLS)
            out = self.both(polyline(rng, tol), tol)
            arcs += sum(f is not None for _j, f in out)
            lines += sum(f is None for _j, f in out)
        self.assertGreater(arcs, 300)
        self.assertGreater(lines, 300)

    @needs_engine
    def test_fit_points_identical_on_made_shapes(self):
        for tol in TOLS:
            for P in (circle_pts(10, 5, 6, 120), circle_pts(0, 0, 0.3, 40, -2 * math.pi),       # cercles entiers
                      circle_pts(3, 3, 499.9, 60, 0.4), circle_pts(3, 3, 500.1, 60, 0.4),        # autour du rayon max.
                      circle_pts(0, 0, 4 * tol, 24), circle_pts(0, 0, 4.2 * tol, 24),            # autour de 4 × l'écart
                      circle_pts(0, 0, 20, 200, 1.9 * math.pi), circle_pts(0, 0, 20, 200, 1.91 * math.pi),
                      circle_pts(1, 2, 8, 3), circle_pts(1, 2, 8, 2, 1.0),                        # 4 et 3 points
                      np.array([(k * 0.5, 0.0) for k in range(30)]),                             # droite
                      np.array([(k * 0.5, 1e-13 * k * k) for k in range(30)]),                   # presque droite
                      np.vstack([circle_pts(0, 0, 5, 50, 3.0), circle_pts(0, 0, 5, 50, 3.0)[::-1]])):   # aller-retour
                self.both(P, tol)
        P = circle_pts(0, 0, 100.0, 9000, 5.0)                       # arc de plus de 8192 segments (somme par tranches)
        out = self.both(P, 0.01)
        self.assertEqual(len(out), 1, out[:3])

    @needs_engine
    def test_limits(self):
        for P in (np.zeros((0, 2)), np.array([[1.0, 2.0]]), np.array([[1.0, 2.0], [3.0, 4.0]]),
                  np.zeros((12, 2)), np.full((12, 2), 7.25),                               # points confondus
                  np.array([(0.0, 0.0)] * 5 + [(1.0, 0.0)] * 5 + [(1.0, 1.0)] * 5)):
            for tol in (0.01, 0.0, -1.0, 1e9, float('inf'), float('nan'), 1, True):
                self.both(P, tol)
        good = circle_pts(0, 0, 5, 40, 3.0)
        with np.errstate(all='ignore'):
            for bad in (float('nan'), float('inf'), -float('inf'), 1e40):                  # hors domaine : code Python
                P = good.copy()
                P[7, 1] = bad
                self.assertIsNone(AN.fit_points(P, 0.01))
                self.assertIs(AN.arc_of(P, 0.01), AN.SKIP)
                with python_only():
                    want = A.fit_points(P, 0.01)
                self.assertEqual(bits(A.fit_points(P, 0.01)), bits(want))
        self.assertIsNone(AN.fit_points(good.astype(np.float32), 0.01))                    # calcul en simple : Python
        self.assertIsNone(AN.fit_points(good.tolist(), 0.01))
        self.assertIsNone(AN.fit_points(np.column_stack([good, good[:, 0]]), 0.01))        # (n, 3)
        self.assertIsNone(AN.fit_points(good, np.float32(0.01)))
        self.assertIsNone(AN.fit_points(good, '0.01'))
        with python_only():
            want = A.fit_points(good.astype(np.float32), 0.01)
        self.assertEqual(bits(A.fit_points(good.astype(np.float32), 0.01)), bits(want))
        wide = np.column_stack([good[:, 0], np.zeros(len(good)), good[:, 1]])
        view = wide[:, ::2]                                                                # vue à pas : recopiée
        self.assertFalse(view.flags.c_contiguous)
        self.assertEqual(bits(self.both(view, 0.01)), bits(self.both(good, 0.01)))
        self.both(good[::-1], 0.01)

    @needs_engine
    def test_module_settings_followed(self):
        P = np.vstack([circle_pts(0, 0, 30, 90, 4.0), circle_pts(60, 0, 80, 40, 1.0)])
        base = bits(self.both(P, 0.01))
        with mock.patch.object(A, 'MIN_SEGMENTS', 7):
            self.both(P[:9], 0.01)
            self.both(P, 0.01)
        with mock.patch.object(A, 'MAX_RADIUS', 50.0):
            self.assertNotEqual(bits(self.both(P, 0.01)), base)
        with mock.patch.object(A, 'MAX_SWEEP', 1.0):
            self.assertNotEqual(bits(self.both(P, 0.01)), base)
        with mock.patch.object(A, 'MIN_SEGMENTS', 0):                                      # hors domaine du moteur
            self.assertIsNone(AN.fit_points(P, 0.01))

    @needs_engine
    def test_fit_moves_identical(self):
        rng = random.Random(628)
        for tol in (0.002, 0.01, 0.05):
            moves = job_moves(rng, tol=tol)
            with native_only(self) as spy:
                nat = A.fit_moves(moves, tol)
            self.assertGreater(spy.calls, 10)
            with python_only():
                py = A.fit_moves(moves, tol)
            self.assertEqual(flat(nat), flat(py))
            self.assertTrue(any(m.is_arc for m in nat) and len(nat) < len(moves))

    @needs_engine
    def test_program_text_identical(self):
        from vectordrive.plugins import REGISTRY
        rng = random.Random(827)
        tool = model.CamTool(name='F2', diameter=2, number=1)
        s = model.CamSetup(tools=[tool])
        tps = [Toolpath(op_id='a%d' % k, tool_id=tool.id, moves=job_moves(rng, runs=25)) for k in range(3)]
        REGISTRY.posts['essai_rnat2d'] = ('Essai', gcode)
        self.addCleanup(REGISTRY.posts.pop, 'essai_rnat2d', None)
        for tol in (0.01, 0.003, 0.05):
            s.arc_fit = tol
            with native_only(self):
                nat = post.run('essai_rnat2d', tps, s).text
            with python_only():
                py = post.run('essai_rnat2d', tps, s).text
            self.assertEqual(nat, py)                                               # caractère pour caractère
            self.assertIn('G2 ', nat)
            self.assertIn('G3 ', nat)
        s.arc_fit = 0.0
        self.assertNotIn('G3 ', post.run('essai_rnat2d', tps, s).text)             # réglé à 0 : aucun arc ajusté

    @needs_engine
    def test_robocut_program_identical(self):
        C = geom.Cubic
        for c in (geom.circle((50, 25), 5), geom.rect(5, 5, 30, 20, 4),
                  geom.Contour([C((60, 10), (70, 0), (80, 30), (95, 15)), C((95, 15), (98, 40), (70, 45), (60, 40)),
                                geom.Line((60, 40), (60, 10))], True)):
            d = Document()
            d.plate = Plate(width=100.0, height=50.0, thickness=10.0)
            d.layers[0].items.append(Shape(path=geom.Path([c])))
            op = model.Operation(name='Fil', kind='fil_edm', side='interieur', params={})
            s = model.CamSetup(operations=[op])
            tp = strategies.compute(d, s, op)
            for tol in (0.01, 0.002):
                s.arc_fit = tol
                with native_only(self):
                    nat = robocut.write([tp], s).text
                with python_only():
                    py = robocut.write([tp], s).text
                self.assertEqual(nat, py)                                           # caractère pour caractère
                if tol == 0.01:                                                     # plus fin que les facettes : G01
                    self.assertIn('\nG03 ', nat)

    @needs_engine
    def test_faster_than_python(self):
        """Deux mesures du même poste (rapport, pas de durée absolue) : le moteur natif va au moins deux fois plus
        vite que le code Python sur un parcours de 20 000 mouvements (mesuré : bien plus)."""
        rng = random.Random(3)
        moves = job_moves(rng, runs=1, tol=0.01)
        while len(moves) < 20000:
            moves += job_moves(rng, runs=20, tol=0.01)
        A.fit_moves(moves[:200], 0.01)                                              # échauffement (sonde)

        def best(n=3):
            t = []
            for _ in range(n):
                t0 = time.perf_counter()
                A.fit_moves(moves, 0.01)
                t.append(time.perf_counter() - t0)
            return min(t)
        fast = best()
        with python_only():
            slow = best(1)
        self.assertLess(fast * 2, slow, (fast, slow))


def cut_pairs(rng, m, box=(60.0, 40.0), shift=(0.0, 0.0)):
    """(A, B) : m segments de coupe fabriqués — chaînes de petits segments à Z constant, longues droites, plongées
    verticales, segments de longueur nulle."""
    a, b = [], []
    while len(a) < m:
        x, y, z = rng.uniform(0, box[0]) + shift[0], rng.uniform(0, box[1]) + shift[1], -0.1 * rng.randint(0, 12)
        kind = rng.choice(['chaine', 'chaine', 'chaine', 'longue', 'plongee', 'nulle'])
        if kind == 'plongee':
            a.append((x, y, z + 2.0))
            b.append((x, y, z))
        elif kind == 'nulle':
            a.append((x, y, z))
            b.append((x, y, z))
        elif kind == 'longue':
            a.append((x, y, z))
            b.append((x + rng.uniform(-30, 30), y + rng.uniform(-30, 30), z + rng.choice([0.0, 0.0, -0.4])))
        else:
            ang = rng.uniform(-math.pi, math.pi)
            for _ in range(rng.randint(3, 40)):
                ang += rng.uniform(-0.3, 0.3)
                step = rng.choice([0.03, 0.1, 0.5, 2.0])
                q = (x + step * math.cos(ang), y + step * math.sin(ang), z)
                a.append((x, y, z))
                b.append(q)
                x, y = q[0], q[1]
    return np.array(a[:m], dtype=float), np.array(b[:m], dtype=float)


def probe_points(rng, A, B, n, far=True):
    """n points autour des segments : dessus, à quelques centièmes, à mi-distance, à une autre cote, et (`far`) loin
    de tout."""
    out = []
    for _ in range(n):
        k = rng.randrange(len(A))
        t = rng.random()
        p = A[k] + (B[k] - A[k]) * t
        d = rng.choice([0.0, 0.0, 0.004, 0.03, 0.2, 0.7, 0.99] + ([1.2, 4.0, 300.0] if far else []))
        ang = rng.uniform(-math.pi, math.pi)
        out.append((p[0] + d * math.cos(ang), p[1] + d * math.sin(ang), p[2] + rng.choice([0.0, 0.0, 0.01, -0.5, 3.0])))
    return np.array(out, dtype=float)


def control_only():
    """Le contrôle relu par le code Python d'avant (repli)."""
    return mock.patch.object(SN, 'NATIVE', None)


needs_control = unittest.skipIf(SN.NATIVE is None, 'moteur natif absent : seul le repli Python est essayé')


class Control(unittest.TestCase):
    """Contrôle du programme relu : le moteur natif contre le code Python (shapely + numpy)."""

    def same_deviation(self, P, A, B, r):
        nat = SN.deviation(P, A, B, r)
        self.assertIsNotNone(nat, 'rendu au code Python')
        with control_only():
            py = PC.deviation(P, A, B, r)
        app = PC.deviation(P, A, B, r)                                              # le chemin de l'application
        for got in (nat, app):
            self.assertEqual(struct.pack('<d', got[0]), struct.pack('<d', py[0]))  # même écart, au bit près
            self.assertTrue(np.array_equal(got[1], py[1]), (got, py))               # même point
            self.assertIs(type(got[0]), float)
        return py

    @needs_control
    def test_engine_delivered(self):
        self.assertGreaterEqual(getattr(SN._mod, 'SEGDIST_API', 0), 1)              # avant : pas de SEGDIST_API
        lib = (ROOT / 'natif' / 'vdpathops' / 'src' / 'lib.rs').read_text(encoding='utf-8')
        self.assertIn('mod segdist;', lib)
        self.assertIn('segdist::register(m)?', lib)
        self.assertTrue((ROOT / 'natif' / 'vdpathops' / 'src' / 'segdist.rs').is_file())
        notice = (ROOT / 'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8')
        self.assertIn('natif/vdpathops/src/segdist.rs', notice)                     # code repris : cité

    @needs_control
    def test_samples_identical(self):
        rng = random.Random(632)
        for m in (1, 2, 50, 3000):
            A, B = cut_pairs(rng, m)
            for step in (0.5, 0.1, 3.0, 1):
                nat = SN.samples(A, B, step, PC.MAX_POINTS)
                self.assertIsNotNone(nat)
                with control_only():
                    py = PC.samples(A, B, step)
                app = PC.samples(A, B, step)
                for got in (nat, app):
                    self.assertEqual((got.dtype, got.shape), (py.dtype, py.shape))
                    self.assertEqual(got.tobytes(), py.tobytes())                   # mêmes points, au bit près
                    self.assertTrue(got.flags.writeable and got.flags.c_contiguous)
        A, B = cut_pairs(rng, 4000)
        for cap in (1, 7, 1000, 4001, 9999):                                        # un point sur k au-delà du plafond
            with mock.patch.object(PC, 'MAX_POINTS', cap):
                with control_only():
                    py = PC.samples(A, B)
                self.assertEqual(PC.samples(A, B).tobytes(), py.tobytes(), cap)
                self.assertEqual(SN.samples(A, B, PC.STEP, cap).tobytes(), py.tobytes(), cap)
        self.assertEqual(PC.samples(np.zeros((0, 3)), np.zeros((0, 3))).shape, (0, 3))

    @needs_control
    def test_deviation_identical_on_random_cuts(self):
        rng = random.Random(1294)
        seen = {'fin': 0, 'loin': 0, 'entre': 0}
        for trial in range(36):
            m = rng.choice([1, 3, 40, 400, 2500])
            shift = (0.0, 0.0) if trial % 3 else (rng.uniform(-1e5, 1e5), rng.uniform(-1e5, 1e5))
            A, B = cut_pairs(rng, m, shift=shift)
            P = probe_points(rng, A, B, rng.choice([1, 5, 300, 2000]), far=trial % 2 == 0)
            if trial % 4 == 0:                                                      # un tracé tenu : tout près
                P = PC.samples(A, B) + rng.uniform(-0.01, 0.01)
            for r in (1.0, 0.3, 2.5):
                d, _p = self.same_deviation(P, A, B, r)
                seen['loin' if math.isinf(d) else 'fin' if d < 0.05 else 'entre'] += 1
        self.assertTrue(all(v >= 8 for v in seen.values()), seen)

    @needs_control
    def test_deviation_identical_on_many_points(self):
        rng = random.Random(7)
        A, B = cut_pairs(rng, 30000, box=(40.0, 30.0))                              # serré : beaucoup de voisins
        P = probe_points(rng, A, B, 45000)                                          # plusieurs fils de calcul
        d, _p = self.same_deviation(P, A, B, 1.0)
        self.assertGreater(d, 0.5)
        Q = PC.samples(A, B)[:40000]                                                # sur les segments : écart nul
        self.assertLess(self.same_deviation(Q, A, B, 1.0)[0], 1e-9)
        far = np.vstack([Q[:20000], [[500.0, 500.0, 0.0]], Q[20000:], [[-500.0, 0.0, 0.0]]])
        d, p = self.same_deviation(far, A, B, 1.0)                                  # le premier point loin de tout
        self.assertTrue(math.isinf(d) and tuple(p) == (500.0, 500.0, 0.0), (d, p))

    @needs_control
    def test_verify_messages_identical(self):
        from tests.test_round632 import gcode as program, paths
        s, tps = paths()
        good = program(tps)
        lines = good.splitlines()
        k = next(i for i, ln in enumerate(lines) if ln.startswith('G1 ') and i > 20)
        cases = [(good, None), (program(tps, (10.0, -3.0)), (10.0, -3.0)), (program(tps, (10.0, -3.0)), None),
                 (good.replace('G2 ', 'G3 ', 2), None), ('\n'.join(lines[:k] + lines[k + 1:]), None),
                 (good.replace('Z-1.000', 'Z-1.300'), None)]
        found = 0
        for text, origin in cases:
            with mock.patch.object(SN, 'deviation', wraps=SN.deviation) as spy:
                nat = PC.verify([('p.nc', text)], tps, s, origin=origin)
            self.assertEqual(spy.call_count, 2)
            with control_only():
                py = PC.verify([('p.nc', text)], tps, s, origin=origin)
            self.assertEqual(nat, py)                                               # mêmes avis, mot pour mot
            found += bool(py)
        self.assertEqual(PC.verify([('p.nc', good)], tps, s), [])
        self.assertGreaterEqual(found, 4)

    @needs_control
    def test_limits_go_to_python(self):
        rng = random.Random(5)
        A, B = cut_pairs(rng, 200)
        P = probe_points(rng, A, B, 300)
        P = P[np.hypot(P[:, 0] - 30, P[:, 1] - 20) < 100]
        with control_only():
            want = PC.deviation(P, A, B, 1.0)
        for bad in (float('nan'), float('inf'), 1e40):
            Q = P.copy()
            Q[3, 0] = bad
            self.assertIsNone(SN.deviation(Q, A, B, 1.0))
            A2 = A.copy()
            A2[5, 2] = bad
            self.assertIsNone(SN.deviation(P, A2, B, 1.0))
            self.assertIsNone(SN.samples(A2, B, 0.5, 1000))
        for r in (float('nan'), float('inf'), 0.0, -1.0, 1e-9, '1'):
            self.assertIsNone(SN.deviation(P, A, B, r))
        self.assertIsNone(SN.deviation(P.astype(np.float32), A, B, 1.0))
        self.assertIsNone(SN.deviation(P[:, :2], A, B, 1.0))
        self.assertIsNone(SN.deviation(P.tolist(), A, B, 1.0))
        self.assertIsNone(SN.deviation(P, A, B[:-1], 1.0))
        self.assertIsNone(SN.deviation(P[:0], A, B, 1.0))
        self.assertIsNone(SN.deviation(P, A[:0], B[:0], 1.0))
        for step in (0.0, -1.0, float('nan'), float('inf'), 1e-12):
            self.assertIsNone(SN.samples(A, B, step, 1000))
        self.assertIsNone(SN.samples(A, B, 0.5, 0))
        self.assertEqual(PC.deviation(P[:0], A, B, 1.0), (0.0, None))                # les cas d'avant, inchangés
        d, p = PC.deviation(P, A[:0], B[:0], 1.0)
        self.assertTrue(math.isinf(d) and np.array_equal(p, P[0]))
        with np.errstate(all='ignore'):
            Q = P.copy()
            Q[3, 2] = float('nan')                                                  # non fini : le code Python répond
            with control_only():
                py = PC.deviation(Q, A, B, 1.0)
            got = PC.deviation(Q, A, B, 1.0)
        self.assertTrue(np.array_equal(got[1], py[1], equal_nan=True))
        A1, B1 = np.array([[0.0, 0.0, 0.0]]), np.array([[10.0, 0.0, 0.0]])          # pile au rayon : compté, des deux
        for y, want_d in ((1.0, 1.0), (1.0000001, math.inf), (0.999999, 0.999999)):  # côtés ; juste au-delà : non
            d, _p = self.same_deviation(np.array([[5.0, y, 0.0]]), A1, B1, 1.0)
            self.assertEqual(d, want_d)
        wide = np.column_stack([P[:, 0], np.zeros(len(P)), P[:, 1], np.zeros(len(P)), P[:, 2]])[:, ::2]
        self.assertFalse(wide.flags.c_contiguous)                                   # vue à pas : recopiée
        d, p = self.same_deviation(wide, A, B, 1.0)
        self.assertEqual(struct.pack('<d', d), struct.pack('<d', want[0]))

    @needs_control
    def test_faster_than_python(self):
        """Deux mesures du même poste (rapport) : sur des passes serrées (tous les 0,02 mm), le moteur natif va au
        moins cinq fois plus vite que l'arbre de shapely et ses tableaux de couples (mesuré : des centaines)."""
        a = [(0.1 * k, 0.02 * j, -0.3) for j in range(30) for k in range(40)]
        b = [(0.1 * (k + 1), 0.02 * j, -0.3) for j in range(30) for k in range(40)]
        A, B = np.array(a, dtype=float), np.array(b, dtype=float)
        P = PC.samples(A, B)
        PC.deviation(P[:50], A, B, 1.0)                                             # échauffement
        t0 = time.perf_counter()
        fast = PC.deviation(P, A, B, 1.0)
        t1 = time.perf_counter()
        with control_only():
            slow = PC.deviation(P, A, B, 1.0)
        t2 = time.perf_counter()
        self.assertEqual(fast[0], slow[0])
        self.assertLess((t1 - t0) * 5, t2 - t1, (t1 - t0, t2 - t1))


class ControlFallback(unittest.TestCase):
    """Sans moteur natif : le contrôle relu par shapely et numpy, comme avant."""

    def reload(self):
        self.addCleanup(importlib.reload, SN)
        return importlib.reload(SN)

    def test_python_path_alone(self):
        from tests.test_round632 import gcode as program, paths
        s, tps = paths()
        good = program(tps)
        with control_only(), mock.patch.object(SN, 'deviation', side_effect=AssertionError), \
                mock.patch.object(SN, 'samples', side_effect=AssertionError):
            self.assertEqual(PC.verify([('p.nc', good)], tps, s), [])
            w = PC.verify([('p.nc', good.replace('G2 ', 'G3 ', 2))], tps, s)
        self.assertTrue(w and all('CONTRÔLE' in x for x in w))
        with control_only():
            self.assertIsNone(SN.samples(np.zeros((2, 3)), np.ones((2, 3)), 0.5, 100))
            self.assertIsNone(SN.deviation(np.zeros((2, 3)), np.zeros((2, 3)), np.ones((2, 3)), 1.0))

    def test_old_engine_without_distance_functions(self):
        old = types.ModuleType('vectordrive.vdpathops')
        old.STAMP_API = 1                                                # moteur d'avant : booléens et empreinte seuls
        with mock.patch.dict(sys.modules, {'vectordrive.vdpathops': old}), \
                mock.patch('vectordrive.vdpathops', old, create=True):
            self.assertIsNone(self.reload().NATIVE)
            P = PC.samples(np.zeros((1, 3)), np.array([[2.0, 0.0, 0.0]]))
        self.assertEqual(P.tolist(), [[0.0, 0.0, 0.0], [0.5, 0.0, 0.0], [1.0, 0.0, 0.0], [1.5, 0.0, 0.0],
                                      [2.0, 0.0, 0.0]])

    def test_forced_by_environment(self):
        engine = SN.NATIVE
        with mock.patch.dict(os.environ, {'VECTORDRIVE_CONTROLE_PYTHON': '1'}):
            self.assertIsNone(self.reload().NATIVE)
        with mock.patch.dict(os.environ, {'VECTORDRIVE_CONTROLE_PYTHON': ''}):
            self.assertIs(self.reload().NATIVE, engine)

    def test_engine_error_goes_to_python(self):
        class Broken:
            def segdist_samples(self, *args):
                raise TypeError('tableau illisible')

            def segdist_deviation(self, *args):
                raise BufferError('tableau illisible')

        A, B = np.zeros((1, 3)), np.array([[2.0, 0.0, 0.0]])
        P = np.array([[1.0, 0.25, 0.0], [1.0, 0.5, 0.0]])
        with mock.patch.object(SN, 'NATIVE', Broken()):
            self.assertIsNone(SN.samples(A, B, 0.5, 100))
            self.assertIsNone(SN.deviation(P, A, B, 1.0))
            self.assertEqual(len(PC.samples(A, B)), 5)
            d, p = PC.deviation(P, A, B, 1.0)
        self.assertEqual((d, tuple(p)), (0.5, (1.0, 0.5, 0.0)))


class Fallback(unittest.TestCase):
    """Sans moteur natif (flux macOS, vieux .pyd, variable d'environnement, sonde en écart) : le code Python."""

    def reload(self):
        self.addCleanup(importlib.reload, AN)
        return importlib.reload(AN)

    def test_python_path_alone(self):
        P = circle_pts(10, 5, 6, 120)
        moves = [Move('rapid', 16.0, 5.0, 5.0), Move('plunge', 16.0, 5.0, -1.0)] + \
            [Move('feed', float(x), float(y), -1.0) for x, y in P[1:]]
        with python_only(), mock.patch.object(AN, '_points', side_effect=AssertionError):
            self.assertIsNone(AN.fit_points(P, 0.01))
            self.assertIs(AN.arc_of(P, 0.01), AN.SKIP)
            out = A.fit_points(P, 0.01)
            fitted = A.fit_moves(moves, 0.01)
        self.assertTrue(all(f is not None for _j, f in out) and 2 <= len(out) <= 3, out)
        self.assertEqual([m.kind for m in fitted[:3]], ['rapid', 'plunge', 'arc_ccw'])
        self.assertLess(len(fitted), 6)
        for _j, (cx, cy, cw) in out:
            self.assertAlmostEqual(cx, 10.0, places=9)
            self.assertAlmostEqual(cy, 5.0, places=9)
            self.assertIs(cw, False)

    def test_old_engine_without_arc_functions(self):
        old = types.ModuleType('vectordrive.vdpathops')
        old.STAMP_API = 1                                                # moteur d'avant : booléens et empreinte seuls
        with mock.patch.dict(sys.modules, {'vectordrive.vdpathops': old}), \
                mock.patch('vectordrive.vdpathops', old, create=True):
            mod = self.reload()
            self.assertIsNone(mod.NATIVE)
            out = A.fit_points(circle_pts(0, 0, 5, 60), 0.01)
        self.assertTrue(all(f is not None for _j, f in out), out)

    def test_forced_by_environment(self):
        with mock.patch.dict(os.environ, {'VECTORDRIVE_ARCS_PYTHON': '1'}):
            self.assertIsNone(self.reload().NATIVE)
        with mock.patch.dict(os.environ, {'VECTORDRIVE_ARCS_PYTHON': '0'}):
            self.assertIs(self.reload().NATIVE, ENGINE)

    @needs_engine
    def test_probe_mismatch_keeps_python(self):
        class Off:
            """Un moteur dont le cosinus s'écarte de numpy d'un rien (autre bibliothèque C)."""
            ARCFIT_API = 1
            calls = 0

            def arcfit_probe(self, X):
                h, a, c, m, total = ENGINE.arcfit_probe(X)
                c[5] = math.nextafter(c[5], 2.0)
                return h, a, c, m, total

            def arcfit_points(self, *args):
                Off.calls += 1
                return ENGINE.arcfit_points(*args)

        mod = self.reload()
        P = circle_pts(10, 5, 6, 120)
        with python_only():
            want = A.fit_points(P, 0.01)
        mod.NATIVE = Off()
        self.assertEqual(bits(A.fit_points(P, 0.01)), bits(want))                   # le code Python a répondu
        self.assertIsNone(mod.NATIVE)                                               # moteur écarté pour de bon
        self.assertEqual(Off.calls, 0)

        class Other(Off):
            """Un moteur aux briques justes mais qui découpe autrement."""

            def arcfit_probe(self, X):
                return ENGINE.arcfit_probe(X)

            def arcfit_points(self, P, tol, *rest):
                return [(j, None) for j in range(1, len(P))]

        mod.NATIVE = Other()
        self.assertEqual(bits(A.fit_points(P, 0.01)), bits(want))
        self.assertIsNone(mod.NATIVE)

    @needs_engine
    def test_probe_runs_once_and_python_meanwhile(self):
        mod = self.reload()
        self.assertIsNone(mod._SURE)
        with mock.patch.object(mod, '_probe', wraps=mod._probe) as spy:
            for _ in range(3):
                self.assertIsNotNone(mod.fit_points(circle_pts(0, 0, 5, 60), 0.01))
        self.assertEqual(spy.call_count, 1)
        self.assertIs(mod._SURE, ENGINE)
        self.assertIs(mod.NATIVE, ENGINE)

    @needs_engine
    def test_first_calls_from_several_threads(self):
        """La sonde du premier appel pendant que d'autres fils ajustent : tous rendent la découpe du code Python."""
        import threading
        P = np.vstack([circle_pts(10, 5, 6, 120), circle_pts(40, 5, 3, 50, -4.0)])
        with python_only():
            want = bits(A.fit_points(P, 0.01))
        mod = self.reload()
        got, gate = [], threading.Barrier(8)

        def work():
            gate.wait()
            for _ in range(20):
                got.append(bits(A.fit_points(P, 0.01)))
        threads = [threading.Thread(target=work) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(got), 160)
        self.assertTrue(all(g == want for g in got))
        self.assertIs(mod.NATIVE, ENGINE)                                           # sonde réussie, moteur gardé

    def test_engine_error_goes_to_python(self):
        class Broken:
            ARCFIT_API = 1

            def arcfit_points(self, *args):
                raise TypeError('tableau illisible')

            def arcfit_arc(self, *args):
                raise BufferError('tableau illisible')

        P = circle_pts(10, 5, 6, 120)
        with python_only():
            want = A.fit_points(P, 0.01)
        broken = Broken()
        with mock.patch.object(AN, 'NATIVE', broken), mock.patch.object(AN, '_SURE', broken):   # sonde tenue pour faite
            self.assertIsNone(AN.fit_points(P, 0.01))
            self.assertIs(AN.arc_of(P, 0.01), AN.SKIP)
            self.assertEqual(bits(A.fit_points(P, 0.01)), bits(want))


if __name__ == '__main__':
    unittest.main()
