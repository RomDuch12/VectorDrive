"""Round « rrust » : l'empreinte de l'outil dans la carte des hauteurs (simulation, « seulement le reste » et finitions
liées, contrôle des rapides) passe par le moteur natif (`vdpathops`, Rust) — mêmes cartes au bit près que le code
numpy, qui reste le repli (moteur absent, d'une version sans ces fonctions, VECTORDRIVE_TAMPON_PYTHON=1)."""
import copy
import importlib
import math
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrust.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.pop('VECTORDRIVE_TAMPON_PYTHON', None)

import numpy as np  # noqa: E402

from vectordrive import vdpathops  # noqa: E402
from vectordrive.cam import gamme  # noqa: E402
from vectordrive.cam import linkprev as LP  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import rapid_check as RC  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import stamp_native as NS  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.cam.advanced import tool_profile  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]


def tools():
    """Toutes les formes que gère `tool_profile` (et ce que la simulation en fait)."""
    return [M.CamTool(name='F1', kind='fraise', diameter=1.0),
            M.CamTool(name='B12', kind='boule', diameter=1.2),
            M.CamTool(name='V60', kind='conique', diameter=2.0, tip=0.1, angle=60.0),
            M.CamTool(name='Pointe02', kind='conique', diameter=0.2, tip=0.0, angle=30.0,
                      geometry={'D2': 3.0}),                                            # pointe 0,2 bornée
            M.CamTool(name='V0', kind='conique', diameter=1.0, tip=0.1, angle=0.0),       # sans angle : plat
            M.CamTool(name='P', kind='profil', diameter=1.0, profile=[[0.1, 0.0], [0.3, 0.2], [0.5, 1.0]]),
            M.CamTool(name='P0', kind='profil', diameter=0.8),                              # profil vide : plat
            SIM.drill_cone(M.CamTool(name='D', kind='foret', diameter=1.5, angle=118.0))]


def python_only():
    """Le calcul numpy d'avant (repli)."""
    return mock.patch.object(NS, 'NATIVE', None)


class native_only:
    """Preuve que le moteur natif a fait le travail comparé : chaque `NS.stamp_segment` / `NS.stamp_many` doit rendre
    True (jamais rendu à numpy) et il y en a au moins un — à chaque sortie, ou avec need=False en fin d'essai, sur
    `calls` (un segment au-dessus de la matière ne demande rien, ni à numpy ni au moteur natif)."""

    def __init__(self, test, need=True):
        self.test, self.calls, self.need = test, 0, need

    def spy(self, real, name):
        def call(*args, **kwargs):
            ok = real(*args, **kwargs)
            self.test.assertTrue(ok, name + ' rendu à numpy')
            self.calls += 1
            return ok
        return call

    def __enter__(self):
        self.test.assertIsNotNone(NS.NATIVE)
        self.patch = mock.patch.multiple(NS, stamp_segment=self.spy(NS.stamp_segment, 'stamp_segment'),
                                         stamp_many=self.spy(NS.stamp_many, 'stamp_many'))
        self.patch.start()
        return self

    def __exit__(self, kind, *_):
        self.patch.stop()
        if kind is None and self.need:
            self.test.assertGreater(self.calls, 0, 'moteur natif jamais appelé')
        return False


def same(a, b) -> bool:
    return a.dtype == b.dtype and a.shape == b.shape and np.array_equal(a, b, equal_nan=True)


def random_segments(rng, n, lo=-1.0, hi=11.0):
    out = []
    for _ in range(n):
        a = (float(rng.uniform(lo, hi)), float(rng.uniform(lo, hi)), float(rng.uniform(-1.5, 0.3)))
        L = float(rng.choice([0.0, 1e-10, 0.01, 0.3, 3.0, 14.0]))
        b = (a[0] + float(rng.uniform(-L, L)), a[1] + float(rng.uniform(-L, L)), float(rng.uniform(-1.5, 0.3)))
        out.append((a, b))
    out += [((5.0, 5.0, 0.2), (5.0, 5.0, -1.0)), ((5.0, 5.0, -1.0), (5.0, 5.0, 0.2)),     # plongée, remontée
            ((3.0, 3.0, -0.5), (3.0, 3.0, -0.5)),                                       # longueur nulle
            ((-30.0, -30.0, -1.0), (-25.0, -20.0, -1.0)), ((40.0, 5.0, -1.0), (60.0, 5.0, -1.0)),   # hors carte
            ((-5.0, 5.0, -0.7), (20.0, 6.0, -0.2)), ((1.0, 1.0, 0.5), (2.0, 2.0, 0.4))]   # traverse, au-dessus
    return out


class Native(unittest.TestCase):

    def test_engine_present_and_used(self):
        self.assertGreaterEqual(getattr(vdpathops, 'STAMP_API', 0), 1)              # avant : pas de STAMP_API
        for name in ('StampTool', 'TileMap', 'stamp_segment', 'stamp_many'):
            self.assertTrue(hasattr(vdpathops, name), name)
        self.assertIs(NS.NATIVE, vdpathops)
        cargo = (ROOT / 'natif' / 'vdpathops' / 'Cargo.toml').read_text(encoding='utf-8')
        self.assertIn('abi3-py311', cargo)
        lib = (ROOT / 'natif' / 'vdpathops' / 'src' / 'lib.rs').read_text(encoding='utf-8')
        self.assertIn('stamp::register(m)?', lib)
        self.assertTrue((ROOT / 'natif' / 'vdpathops' / 'src' / 'stamp.rs').is_file())

    def test_profiles_identical(self):
        rng = np.random.default_rng(11)
        for t in tools():
            r = (t.body_diameter() if hasattr(t, 'body_diameter') else t.diameter) / 2
            d = np.concatenate([rng.uniform(0, 2 * r + 0.5, 4000),
                                [0.0, t.tip / 2, r, r + 1e-12, r + 2e-12, np.nextafter(r + 1e-12, 9), np.nan, np.inf]])
            nt = NS.tool_of(t)
            got = np.array([nt.profile(float(x)) for x in d])
            self.assertTrue(np.array_equal(tool_profile(t, d), got, equal_nan=True), t.name)

    def test_segments_identical(self):
        rng = np.random.default_rng(2026)
        segs = random_segments(rng, 70)
        for t in tools():
            r = t.body_diameter() / 2
            for dtype in (np.float64, np.float32):
                nat = native_only(self, need=False)
                for a, b in segs:
                    rc = float(rng.uniform(0.02, r)) if rng.random() < 0.7 else r
                    top = float(rng.choice([0.0, 0.0, -0.4, 0.25]))
                    H0 = rng.uniform(-1.2, 0.3, (210, 230)).astype(dtype)
                    H1, H2 = H0.copy(), H0.copy()
                    with python_only():
                        SIM._stamp_segment(H1, a, b, t, rc, 0.0, 0.0, 0.05, top)
                    with nat:
                        SIM._stamp_segment(H2, a, b, t, rc, 0.0, 0.0, 0.05, top)
                    self.assertTrue(same(H1, H2), (t.name, dtype, a, b, rc, top))
                self.assertGreater(nat.calls, len(segs) // 2, (t.name, dtype))   # par le moteur natif

    def test_views_tiny_grids_and_offsets(self):
        t = tools()[2]
        rng = np.random.default_rng(5)
        for shape in ((1, 1), (1, 7), (9, 1), (3, 4)):
            tiny = native_only(self, need=False)
            for a, b in random_segments(rng, 12, -0.3, 0.5):
                H1 = np.zeros(shape)
                H2 = H1.copy()
                with python_only():
                    SIM._stamp_segment(H1, a, b, t, 1.0, -0.1, 0.05, 0.1)
                with tiny:
                    SIM._stamp_segment(H2, a, b, t, 1.0, -0.1, 0.05, 0.1)
                self.assertTrue(same(H1, H2), (shape, a, b))
            self.assertGreater(tiny.calls, 0, shape)
        base1, base2 = np.zeros((300, 260)), np.zeros((300, 260))
        strided, transposed = native_only(self, need=False), native_only(self, need=False)
        for a, b in random_segments(rng, 30):                       # vues non contiguës, transposée
            with python_only():
                SIM._stamp_segment(base1[::2, 3:], a, b, t, 0.8, 0.3, 0.2, 0.07)
                SIM._stamp_segment(base1.T, a, b, t, 0.8, 0.3, 0.2, 0.07)
            with strided:
                SIM._stamp_segment(base2[::2, 3:], a, b, t, 0.8, 0.3, 0.2, 0.07)
            with transposed:
                SIM._stamp_segment(base2.T, a, b, t, 0.8, 0.3, 0.2, 0.07)
        self.assertGreater(min(strided.calls, transposed.calls), 15)                # par le moteur natif
        self.assertTrue(same(base1, base2))

    def test_nan_inf_conventions(self):
        t = tools()[0]
        for dtype in (np.float64, np.float32):
            H1, H2 = np.zeros((60, 60), dtype=dtype), np.zeros((60, 60), dtype=dtype)
            with python_only():
                SIM._stamp_segment(H1, (1.0, 1.0, np.nan), (2.0, 1.5, -0.5), t, 0.5, 0.0, 0.0, 0.05)
            with native_only(self):
                SIM._stamp_segment(H2, (1.0, 1.0, np.nan), (2.0, 1.5, -0.5), t, 0.5, 0.0, 0.0, 0.05)
            self.assertTrue(np.isnan(H2).any() and same(H1, H2))       # NaN recopié comme numpy
            H1[:], H2[:] = 0.0, 0.0
            seg = [(1.0, 1.0, np.nan, 2.0, 1.5, -0.5), (1.0, 2.0, -0.3, 1.5, 2.2, -np.inf),
                   (2.0, 2.0, -0.4, 2.1, 2.0, -0.2)]
            with python_only(), np.errstate(invalid='ignore'):
                SIM._stamp_batch(H1, seg, t, 0.5, 0.0, 0.0, 0.05)
            with native_only(self):
                SIM._stamp_batch(H2, seg, t, 0.5, 0.0, 0.0, 0.05)
            self.assertFalse(np.isnan(H2).any())                       # lot : valeurs non finies ignorées
            self.assertTrue(same(H1, H2))
        for bad, err in (((np.nan, 1.0, -0.5), ValueError), ((np.inf, 1.0, -0.5), OverflowError)):
            for engine in (None, NS.NATIVE):
                with mock.patch.object(NS, 'NATIVE', engine), self.assertRaises(err):
                    SIM._stamp_segment(np.zeros((20, 20)), bad, (1.0, 1.0, -0.5), t, 0.5, 0.0, 0.0, 0.05)

    def test_batches_identical(self):
        rng = np.random.default_rng(7)
        for t in tools():
            segs = []
            for _ in range(600):
                a = (float(rng.uniform(0, 10)), float(rng.uniform(0, 10)), float(rng.uniform(-1.5, 0.3)))
                dx, dy = rng.uniform(-0.2, 0.2, 2)
                b = (a[0] + float(dx), a[1] + float(dy), float(rng.uniform(-1.5, 0.3)))
                segs.append(a + b + (float(rng.uniform(0.02, 0.4)),))
            for cols in (6, 7):
                H1, H2 = np.zeros((210, 230)), np.zeros((210, 230))
                rows = [s[:cols] for s in segs]
                with python_only():
                    SIM._stamp_batch(H1, rows, t, 0.3, 0.0, 0.0, 0.05)
                with native_only(self):
                    SIM._stamp_batch(H2, rows, t, 0.3, 0.0, 0.0, 0.05)
                self.assertTrue(same(H1, H2), (t.name, cols))

    def test_big_packets_shared_between_cores_identical(self):
        rng = np.random.default_rng(13)
        for t in (tools()[0], tools()[3]):
            segs = [a + b + (1.2,) for a, b in random_segments(rng, 400, 0.0, 30.0)]
            H1, H2 = np.zeros((3100, 3000)), np.zeros((3100, 3000))
            with python_only():
                for s in segs:
                    SIM._stamp_segment(H1, s[:3], s[3:6], t, s[6], 0.0, 0.0, 0.01)
            self.assertTrue(NS.stamp_many(H2, segs, t, 0.0, 0.0, 0.0, 0.01, NS.SEGMENT))   # bandes entre les cœurs
            self.assertTrue(same(H1, H2), t.name)

    def test_unreadable_grid_numpy_does_it(self):
        t = tools()[1]
        H1, H2 = np.zeros((80, 80), dtype=np.float16), np.zeros((80, 80), dtype=np.float16)
        with python_only():
            SIM._stamp_segment(H1, (1.0, 1.0, -0.4), (3.0, 2.0, -0.6), t, 0.6, 0.0, 0.0, 0.05)
        self.assertFalse(NS.stamp_segment(H2, (1.0, 1.0, -0.4), (3.0, 2.0, -0.6), t, 0.6, 0.0, 0.0, 0.05, 0.0))
        SIM._stamp_segment(H2, (1.0, 1.0, -0.4), (3.0, 2.0, -0.6), t, 0.6, 0.0, 0.0, 0.05)
        self.assertTrue(same(H1, H2) and H2.min() < 0)

    def test_reach_many_same_as_scalar(self):
        for t in tools():
            r = max(t.body_diameter() / 2, 0.01)
            reach = SIM.cut_radius_of(t, r, 0.02)
            depths = np.concatenate([np.linspace(-0.5, 4.0, 301), [np.inf]])
            self.assertTrue(np.array_equal(reach.many(depths), np.array([reach(float(x)) for x in depths])), t.name)


def job_moves():
    """Parcours inventé : plongée, petits pas (cercle aplati), long trait, rampe, arc, remontée, rapides dans la
    matière."""
    moves = [M.Move('rapid', 0, 0, 5), M.Move('plunge', 0, 0, -0.4)]
    for i in range(1, 80):
        a = i * 0.05
        moves.append(M.Move('feed', 3 * math.cos(a), 3 * math.sin(a), -0.4))
    moves += [M.Move('feed', 30.0, 2.0, -0.4), M.Move('feed', 32.0, 6.0, -0.9),
              M.Move('arc_ccw', 28.0, 10.0, -0.9, 30.0, 8.0), M.Move('arc_cw', 20.0, 10.0, -0.6, 24.0, 10.0),
              M.Move('feed', 20.0, 10.0, 1.0), M.Move('rapid', 10.0, 4.0, -0.2), M.Move('rapid', 0, 0, 5)]
    return moves


class Simulation(unittest.TestCase):

    def setUp(self):
        SIM._SIM_CACHE.clear()
        self.addCleanup(SIM._SIM_CACHE.clear)

    def test_simulate_identical(self):
        for t in tools():
            t.stickout, t.holder_diameter = 0.6, 8.0                    # porte-outil contrôlé : vidages à chaque pas
            st = M.CamSetup(tools=[t, M.CamTool(name='G', kind='fraise', diameter=6.0)])
            tps = [M.Toolpath(op_id='a', tool_id=st.tools[1].id, moves=job_moves()[:40]),
                   M.Toolpath(op_id='b', tool_id=t.id, moves=job_moves())]
            with python_only():
                ref = SIM._simulate(tps, st, res=0.05, margin=2.0)
            with native_only(self):
                got = SIM._simulate(tps, st, res=0.05, margin=2.0)
            self.assertTrue(same(ref.H, got.H), t.name)
            self.assertEqual((ref.removed, ref.deepest), (got.removed, got.deepest))
            self.assertEqual(got.removed, float((0.0 - got.H).sum() * 0.05 * 0.05))   # formule d'avant, au bit près
            for name in ('collisions', 'rapid_hits', 'warnings'):
                self.assertEqual(getattr(ref, name), getattr(got, name), (t.name, name))

    def test_long_segments_wait_for_flush(self):
        t = tools()[3]
        st = M.CamSetup(tools=[t])
        tps = [M.Toolpath(op_id='a', tool_id=t.id, moves=job_moves())]
        with mock.patch.object(SIM, 'MAX_WINDOW', 0), mock.patch.object(SIM, 'LONG_BATCH', 7):   # tout « long »
            with python_only():
                ref = SIM._simulate(tps, st, res=0.05)
            with mock.patch.object(SIM, '_stamp_segment') as one, native_only(self):
                got = SIM._simulate(tps, st, res=0.05)
        self.assertEqual(one.call_count, 0)                             # par paquets, pas un appel par segment
        self.assertTrue(same(ref.H, got.H))

    def test_simulate_range_identical(self):
        t = tools()[1]
        st = M.CamSetup(tools=[t])
        tps = [M.Toolpath(op_id='a', tool_id=t.id, moves=job_moves())]
        full = SIM._simulate(tps, st, res=0.05)
        with python_only():
            ref = SIM.simulate_range(tps, st, SIM.blank(full), 3, 70)
        with native_only(self):
            got = SIM.simulate_range(tps, st, SIM.blank(full), 3, 70)
        self.assertTrue(same(ref.H, got.H))
        self.assertEqual(ref.removed, got.removed)

    def test_rapid_check_identical(self):
        st = M.CamSetup(tools=[tools()[2], tools()[0]])
        second = [M.Move('rapid', 5, 5, 5), M.Move('plunge', 5, 5, -0.3), M.Move('feed', 15, 5, -0.3),
                  M.Move('rapid', 2, 1, -0.1), M.Move('rapid', 2, 1, 5)]                # rapide dans la matière
        tps = [M.Toolpath(op_id='a', tool_id=st.tools[1].id, moves=job_moves()),
               M.Toolpath(op_id='b', tool_id=st.tools[0].id, moves=second)]
        with python_only():
            ref = RC.check_toolpaths(tps, st)
        with native_only(self):
            got = RC.check_toolpaths(tps, st)
        self.assertTrue(ref)
        self.assertEqual(ref, got)


#: une croix et une fente plus étroite que la grosse fraise (comme le round 987)
CROSS = [(10, 0), (16, 0), (16, 10), (26, 10), (26, 16), (16, 16), (16, 26), (10, 26), (10, 16), (0, 16), (0, 10),
         (10, 10)]
SLOT = [(34, 0), (36.2, 0), (36.2, 22), (34, 22)]


def linked_job():
    doc = Document()
    ids = [doc.add(Shape(path=geom.Path([geom.polyline(pts, closed=True)]))).id for pts in (CROSS, SLOT)]
    big = M.CamTool(name='F3', kind='fraise', diameter=3.0, number=1)
    fine = M.CamTool(name='F1', kind='fraise', diameter=1.0, number=2)
    cone = M.CamTool(name='V30', kind='conique', diameter=6.0, tip=0.2, angle=30.0, number=3)
    setup = M.CamSetup(tools=[big, fine, cone])
    steps = [gamme.Step(big.id, 'contournage'), gamme.Step(fine.id, 'contournage'), gamme.Step(cone.id)]
    setup.operations = gamme.build(setup, steps, 1.0, items=ids)
    for op in setup.operations[1:]:
        op.link_previous = True
    return doc, setup


class Linked(unittest.TestCase):

    def setUp(self):
        S.clear_toolpath_cache()
        self.addCleanup(S.clear_toolpath_cache)

    def test_remaining_only_identical(self):
        doc, setup = linked_job()
        tps = S.compute_all(doc, setup)
        for i in (1, 2):
            with python_only():
                ref = LP.remaining_only(copy.deepcopy(tps[i]), tps[:i], setup, setup.operations[i])
            got = LP.remaining_only(copy.deepcopy(tps[i]), tps[:i], setup, setup.operations[i])
            key = [(m.kind, m.x, m.y, m.z, m.fin) for m in ref.moves]
            self.assertTrue(key)
            self.assertEqual(key, [(m.kind, m.x, m.y, m.z, m.fin) for m in got.moves])
            self.assertEqual(ref.warnings, got.warnings)

    def test_whole_gamme_identical(self):
        doc, setup = linked_job()
        got = S.compute_all(doc, setup)
        S.clear_toolpath_cache()
        with python_only():
            ref = S.compute_all(doc, setup)
        self.assertEqual([[(m.kind, m.x, m.y, m.z) for m in tp.moves] for tp in ref],
                         [[(m.kind, m.x, m.y, m.z) for m in tp.moves] for tp in got])

    def test_tiles_stamp_gain_apply_identical(self):
        rng = np.random.default_rng(31)
        cone, flat = tools()[3], tools()[0]
        moves = [M.Move('rapid', 1, 1, 5), M.Move('plunge', 1, 1, -0.6)]
        for _ in range(3000):                                       # parcours d'avant : plus de 2048 segments
            p = moves[-1]
            moves.append(M.Move('feed', float(np.clip(p.x + rng.uniform(-0.4, 0.4), 0, 20)),
                                float(np.clip(p.y + rng.uniform(-0.4, 0.4), 0, 9)), float(rng.uniform(-0.8, 0.1))))
        prev = M.Toolpath(op_id='a', tool_id=flat.id, moves=moves)
        pieces = [((0.0, 0.0, -0.5), (20.0, 9.0, -0.5), 'feed'), ((0.0, 9.0, -0.5), (20.0, 0.0, -0.5), 'feed')]
        res = 0.01
        H1, H2 = LP._Tiles(pieces, cone, res), LP._Tiles(pieces, cone, res)
        self.assertGreater(len(H1.tiles), 4)
        r = max(flat.body_diameter() / 2, res / 2)
        reach = SIM.cut_radius_of(flat, r, res)
        with python_only():
            p0 = None
            for m in moves:
                here = (m.x, m.y, m.z)
                if p0 is not None and min(p0[2], m.z) < 0:
                    if p0[2] < 0 or m.z < 0:
                        H1.stamp(p0, here, flat, reach(-min(p0[2], m.z)))
                p0 = here
        LP._stamp_native(H2.native(), prev, flat, reach, res)        # tuiles entre les cœurs
        self.assertTrue(same(H1.block, H2.block) and H1.block.min() < -0.5)
        nt = NS.tool_of(cone)
        for a, b in random_segments(rng, 120, -2.0, 24.0):
            rc = float(rng.uniform(0.02, 1.5))
            with python_only():
                g1 = LP._gain_on(H1, a, b, cone, rc, 0.0, 0.0, res)
                surfs = H1.surfaces(a, b, cone, rc)
                ref = max((LP._gain(s) for s in surfs), default=0.0)
                for s in surfs:
                    np.minimum(s[0], s[1], out=s[0])
            self.assertEqual(g1, LP._gain_on(H2, a, b, cone, rc, 0.0, 0.0, res), (a, b))      # inf si une tuile manque
            self.assertEqual(ref, H2.native().gain(a[0], a[1], a[2], b[0], b[1], b[2], rc, nt)[0])
            H2.native().apply(a[0], a[1], a[2], b[0], b[1], b[2], rc, nt)
            self.assertTrue(same(H1.block, H2.block), (a, b))

    def test_tiles_are_views_of_one_block(self):
        pieces = [((0.0, 0.0, -0.5), (30.0, 12.0, -0.5), 'feed'), ((50.0, 3.0, -0.2), (51.0, 3.0, -0.2), 'feed')]
        tiles = LP._Tiles(pieces, tools()[0], 0.02)
        self.assertEqual(tiles.block.dtype, np.float32)
        self.assertEqual(len(tiles.tiles), len(tiles.block))
        self.assertTrue(all(np.shares_memory(t, tiles.block) for t in tiles.tiles.values()))
        self.assertIsNotNone(tiles.native())
        with python_only():
            self.assertIsNone(LP._Tiles(pieces, tools()[0], 0.02).native())


class Fallback(unittest.TestCase):

    def reload(self):
        self.addCleanup(importlib.reload, NS)
        return importlib.reload(NS)

    def test_old_engine_without_stamp_functions(self):
        old = types.ModuleType('vectordrive.vdpathops')
        old.boolean = vdpathops.boolean                                  # moteur d'avant : booléens seuls
        with mock.patch.dict(sys.modules, {'vectordrive.vdpathops': old}), mock.patch('vectordrive.vdpathops', old):
            self.assertIsNone(self.reload().NATIVE)

    def test_forced_by_environment(self):
        with mock.patch.dict(os.environ, {'VECTORDRIVE_TAMPON_PYTHON': '1'}):
            self.assertIsNone(self.reload().NATIVE)
        with mock.patch.dict(os.environ, {'VECTORDRIVE_TAMPON_PYTHON': '0'}):
            self.assertIs(self.reload().NATIVE, vdpathops)

    def test_waiting_long_segments_without_engine(self):
        t = tools()[0]
        segs = [(0.5, 0.5, -0.3, 3.5, 2.0, -0.6, 0.4), (1.0, 3.0, -0.2, 3.0, 0.2, -0.5, 0.3)]
        H1, H2 = np.zeros((80, 80)), np.zeros((80, 80))
        with python_only():
            for s in segs:
                SIM._stamp_segment(H1, s[:3], s[3:6], t, s[6], 0.0, 0.0, 0.05)
            with mock.patch.object(NS, 'stamp_many', side_effect=AssertionError):   # moteur parti : numpy
                SIM._stamp_longs(H2, segs, t, 0.0, 0.0, 0.05)
        self.assertTrue(same(H1, H2) and H2.min() < -0.5)

    def test_numpy_path_still_works_alone(self):
        t = tools()[2]
        st = M.CamSetup(tools=[t])
        tps = [M.Toolpath(op_id='a', tool_id=t.id, moves=job_moves())]
        with python_only(), mock.patch.object(NS, 'stamp_segment', side_effect=AssertionError), \
                mock.patch.object(NS, 'stamp_many', side_effect=AssertionError):
            sim = SIM._simulate(tps, st, res=0.05)
        self.assertLess(sim.deepest, -0.8)


if __name__ == '__main__':
    unittest.main()
