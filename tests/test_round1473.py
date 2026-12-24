"""Ce qui suit le calcul d'un parcours par le moteur natif (`cam/post_native.py`, Rust, module `post`) : arcs, temps,
longueurs, encombrement, simulation, carte d'un maillage, avances d'une passe, nombres et lignes des programmes —
identiques au code Python, au bit près ; ce que le moteur ne prend pas revient au code Python."""
import decimal
import math
import os
import random
import subprocess
import sys
import unittest
from unittest import mock

import tests  # noqa: F401
import numpy as np

from vectordrive.cam import advanced, arcfit, post_native as PN, preflight, rapid_check, simulate, strategies, timing
from vectordrive.cam.model import CamSetup, CamTool, Move, Operation, Rate, Toolpath
from vectordrive.core import progress


def setup_of(r):
    s = CamSetup()
    s.tools = [CamTool(name='F', number=1, diameter=r.choice((0.4, 2.0, 6.0)), feed=600, spindle=8000,
                       kind=r.choice(('fraise', 'boule', 'conique')), plunge=r.choice((0, 200)),
                       finish_feed=r.choice((0, 300)))]
    s.operations = [Operation(name='o', kind='gravure', tool_id=s.tools[0].id, depth=0.5)]
    return s


def path_of(r, s, n=None):
    """Un parcours au hasard : rapides, avances, plongées, arcs, tours entiers, points répétés, cotes entières."""
    out, x, y, z = [], 0.0, 0.0, 2.0
    for _ in range(r.choice((0, 1, 2, 5, 60, 300)) if n is None else n):
        kind = r.choice(('rapid', 'plunge', 'arc_cw', 'arc_ccw') + ('feed',) * 6)
        if r.random() < 0.1:
            x, y = r.uniform(-50, 50), r.uniform(-50, 50)
        elif r.random() < 0.8:
            x, y = x + r.uniform(-1, 1), y + r.uniform(-1, 1)
        if r.random() < 0.2:
            z = r.choice((2.0, 2, -0.5, -1, 0, -0.0, r.uniform(-3, 3)))
        if r.random() < 0.03:
            x, y = round(x), round(y)
        c = (x + r.uniform(-3, 3), y + r.uniform(-3, 3)) if kind[0] == 'a' else (0.0, 0.0)
        out.append(Move(kind, x, y, z, *c, fin=r.choice((False,) * 8 + (True, Rate(420.0), Rate(0.0)))))
    if r.random() < 0.5:                                 # un cercle à facettes : des arcs à retrouver
        a, k, big = r.uniform(0, 6), r.randint(8, 90), r.uniform(1, 30)
        out += [Move('feed', x + big * math.cos(a + 2 * math.pi * i / k), y + big * math.sin(a + 2 * math.pi * i / k),
                     -1.0) for i in range(k + 1)]
    return Toolpath(s.operations[0].id, s.tools[0].id, out)


def rows(moves):
    return [(m.kind, m.x, m.y, m.z, m.cx, m.cy, float(m.fin), type(m.fin).__name__) for m in moves]


class Same(unittest.TestCase):
    def both(self, fn, what=''):
        """Le résultat du moteur, le même que celui du code Python (`repr` : au bit près, types compris)."""
        out = []
        for native in (PN.NATIVE, None):
            with mock.patch.object(PN, 'NATIVE', native):
                try:
                    out.append(fn())
                except (ValueError, OverflowError, TypeError) as ex:
                    out.append(type(ex).__name__)
        self.assertEqual(repr(out[0]), repr(out[1]), what)
        return out[0]


class Moves(Same):
    def test_ready(self):
        self.assertTrue(PN.ready(), 'moteur natif construit sans le module `post` ?')

    def test_random_paths(self):
        for seed in range(120):
            r = random.Random(seed)
            s = setup_of(r)
            tp = path_of(r, s)
            if seed % 3 == 0:
                tp.feeds = [r.choice((0, 0.0, 333.0, 90)) for _ in tp.moves]
            spec = timing.TimingSpec(accel=r.choice((0, 300.0, 1000)), rapid=r.choice((15000, 9000.0)))
            self.both(lambda: timing.path_seconds(tp, s, spec), seed)
            self.both(lambda: timing.cumulative([tp, tp], s, spec), seed)
            self.both(tp.lengths, seed)
            self.both(lambda: (tp.bbox(), tp.bbox(arcs=True), preflight._extent(tp)), seed)
            self.both(lambda: rows(arcfit.fit_moves(tp.moves, 0.01)), seed)

    def test_kept_moves_are_the_same_objects(self):
        r = random.Random(5)
        tp = path_of(r, setup_of(r), 200)
        for m in arcfit.fit_moves(tp.moves, 0.01):
            if m.kind == 'feed':
                self.assertTrue(any(m is o for o in tp.moves))

    def test_settings_of_the_module_followed(self):
        r = random.Random(8)
        tp = path_of(r, setup_of(r), 5)
        tp.moves += [Move('feed', 10 * math.cos(i / 9), 10 * math.sin(i / 9), -1.0) for i in range(30)]
        with mock.patch.object(arcfit, 'MAX_RADIUS', 5.0):
            got = self.both(lambda: rows(arcfit.fit_moves(tp.moves, 0.05)))
        self.assertNotEqual(got, rows(arcfit.fit_moves(tp.moves, 0.05)))

    def test_odd_values_go_back_to_python(self):
        class Other(Move):
            pass
        for odd in (Move('feed', math.nan, 1.0, 0.0), Move('feed', math.inf, 1.0, 0.0), Move('feed', 1e200, 1.0, 0.0),
                    Move('feed', np.float32(0.1), 1.0, 0.0), Move('feed', 10 ** 400, 1.0, 0.0),
                    Other('feed', 1.0, 1.0, 0.0),
                    Move('fil', 1.0, 1.0, 0.0), Move('feed', True, 1.0, 0.0)):
            tp = Toolpath('', '', [Move('rapid', 0.0, 0.0, 2.0), odd, Move('feed', 3.0, 4.0, 0.0)])
            self.assertIsNone(PN.lengths(tp.moves), odd)
            self.both(tp.lengths, odd)
            self.both(tp.bbox, odd)
            self.both(lambda: timing.path_seconds(tp, CamSetup()), odd)
            self.both(lambda: timing.cumulative([tp], CamSetup()), odd)

    def test_nothing_to_read(self):
        for ms in ([], [Move('rapid', 1.0, 2.0, 3.0)], [Move('feed', 1, 2, 3)]):
            tp = Toolpath('', '', ms)
            self.both(lambda: (tp.lengths(), tp.bbox(), tp.bbox(arcs=True), preflight._extent(tp),
                               timing.cumulative([tp], CamSetup()), timing.path_seconds(tp, CamSetup()),
                               arcfit.fit_moves(ms, 0.01)))

    def test_speeds_asked_once_for_each_kind_of_cut(self):
        r = random.Random(2)
        s = setup_of(r)
        tp = Toolpath(s.operations[0].id, s.tools[0].id, [Move('rapid', 0.0, 0.0, 2.0), Move('plunge', 0.0, 0.0, -1.0)]
                      + [Move('feed', float(k), 0.0, -1.0, fin=k > 200) for k in range(1, 400)])
        with mock.patch.object(timing, '_speeds', side_effect=timing._speeds) as asked:
            timing.path_seconds(tp, s)
        self.assertEqual(asked.call_count, 3)

    def test_box_of_checked_steps(self):
        steps = [('rapid', 1.0, 2.0, 3.0, 0.0, 0.0, 0), ('feed', -1.0, 5.0, 0.0, 0.0, 0.0, 0)]
        run = mock.Mock(steps=steps)
        self.assertEqual(rapid_check._extent([run]), (-1.0, 2.0, 1.0, 5.0))
        area = mock.Mock(bounds=(-9.0, 0.0, 0.0, 9.0))
        self.assertEqual(rapid_check._extent([run, mock.Mock(steps=steps + [('area', area, 0.0)])]),
                         (-9.0, 0.0, 1.0, 9.0))
        self.assertIsNone(rapid_check._extent([mock.Mock(steps=[])]))


class Simulation(Same):
    def test_same_matter(self):
        for seed in range(25):
            r = random.Random(seed)
            s = setup_of(r)
            tp = path_of(r, s, 120)

            def run():
                simulate._SIM_CACHE.clear()
                a = simulate.simulate([tp], s, max_cells=20000)
                b = simulate.simulate_range([tp], s, simulate.blank(a), 30, 110)
                return a.H.tobytes(), a.warnings, a.rapid_hits, a.removed, b.H.tobytes(), b.removed
            self.both(run, seed)
        simulate._SIM_CACHE.clear()

    def test_runs_printed_at_once(self):
        s = setup_of(random.Random(1))
        tp = Toolpath(s.operations[0].id, s.tools[0].id, [Move('rapid', 0.0, 0.0, 2.0), Move('plunge', 0.0, 0.0, -1.0)]
                      + [Move('feed', k / 50, 0.0, -1.0) for k in range(1, 2500)])
        simulate._SIM_CACHE.clear()
        with mock.patch.object(PN, 'cut_rows', side_effect=PN.cut_rows) as runs, \
                mock.patch.object(progress, 'step') as said:
            simulate.simulate([tp], s, max_cells=20000)
        self.assertEqual(runs.call_count, 3)
        self.assertGreaterEqual(said.call_count, 2)      # l'avancement (et Annuler) entre deux paquets
        self.assertTrue(all(c.args[0] < c.args[1] for c in said.call_args_list))
        simulate._SIM_CACHE.clear()

    def test_merged_moves_one_by_one(self):
        m = Move('feed', 1.0, 0.0, -1.0)
        m.cut = ((0.0, 0.0, 0.0, 1.0, 0.0, -1.0), 4, 0, 4, 0.0)
        reach = simulate.cut_radius_of(CamTool(diameter=2.0), 1.0, 0.1)
        self.assertFalse(simulate._in_rows([m] * 20, reach))
        self.assertTrue(simulate._in_rows([Move('feed', 1.0, 0.0, -1.0)], reach))


class Cam(Same):
    def test_rings_and_feeds(self):
        for seed in range(200):
            r = random.Random(seed)
            s = setup_of(r)
            ring = [(r.uniform(-9, 9), r.uniform(-9, 9)) for _ in range(r.randint(2, 40))]
            if seed % 4 == 0:
                ring = [(round(a), round(b)) for a, b in ring]
            if seed % 5 == 0:
                ring.insert(1, ring[0])
            if seed % 7 == 0:
                ring = [(a, b, 0.0) for a, b in ring]
            ring.append(ring[0])
            for m in ((r.uniform(-9, 9), r.uniform(-9, 9)), ring[1][:2]):
                self.both(lambda: strategies.begin_at(ring, m), seed)

            def cut():
                em = strategies.Emitter(s.operations[0], s.tools[0])
                em.fin = seed % 3 == 0
                em.travel(*ring[0][:2])
                PN.feed_along(em, ring, -1)
                strategies.cut_chain(em, ring, True, [-1.0, -2.0], trace='ar' if seed % 2 else 'simple')
                strategies.cut_chain(em, ring, True, [-1.0], tabs=[(0.5, 1.5)], tab_z=-0.5)
                return rows(em.moves), em.pos
            self.both(cut, seed)

    def test_other_emitters_called_point_by_point(self):
        em = mock.Mock(spec=['feed'])
        PN.feed_along(em, [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5)], -1.0)
        self.assertEqual(em.feed.call_count, 5)

    def test_map_of_a_mesh(self):
        for seed in range(60):
            r = random.Random(seed)
            flat = r.random() < 0.3
            t = np.array([[[r.uniform(-5, 15), r.uniform(-5, 15), r.choice((0.0, -0.0)) if flat else r.uniform(-3, 3)]
                           for _ in range(3)] for _ in range(r.choice((0, 1, 40)))]).reshape(-1, 3, 3)
            if len(t) and seed % 2:                      # petits triangles, dont un debout
                t = t * np.array([0.1, 0.1, 1.0]) + 3.0
                t[0, :, 0] = 4.0
            got = self.both(lambda: advanced.heightmap_from_triangles(t, 0.0, 0.5, 70, 60, 0.15).tobytes(), seed)
            self.assertEqual(len(got), 70 * 60 * 8)
        t[0, 0, 0] = math.nan
        self.assertIsNone(PN.heightmap(t, 0.0, 0.5, 70, 60, 0.15))

    def test_map_can_be_cancelled(self):
        t = np.array([[[0.0, 0.0, 0.0], [9.0, 0.0, 0.0], [0.0, 9.0, 0.0]]] * 3)
        with mock.patch.object(progress, 'check', side_effect=progress.Cancelled()):
            self.assertRaises(progress.Cancelled, advanced.heightmap_from_triangles, t, 0.0, 0.0, 20, 20, 0.5)


class Numbers(unittest.TestCase):
    def test_numbers_of_programs(self):
        r = random.Random(4)
        for _ in range(30000):
            v = r.choice((r.uniform(-1, 1) * 10.0 ** r.randint(-9, 5), r.randint(-10 ** 6, 10 ** 6) / 10 ** 5 + 5e-6,
                          round(r.uniform(-9, 9), r.randint(0, 7)), 0.0, -0.0))
            n = r.randint(1, 5)
            s = f'{v:.{n}f}'.rstrip('0')
            self.assertEqual(PN.NATIVE.post_number(v, n), '0.' if s in ('0.', '-0.') else s, (v, n))
            m = r.choice((1.0, 1000.0))
            q = decimal.Decimal(repr(v * m)).quantize(decimal.Decimal(1).scaleb(-n), rounding=decimal.ROUND_HALF_EVEN)
            s = format(q, 'f').rstrip('0').rstrip('.')
            self.assertEqual(PN.number_format()(v, m, n), '0' if s in ('0', '-0', '') else s, (v, m, n))

    def test_out_of_range(self):
        for v in (math.nan, math.inf, -math.inf, 1e300, 1e12):
            self.assertIsNone(PN.NATIVE.post_nb(v, 1.0, 5), v)
            self.assertIsNone(PN.NATIVE.post_number(v, 3), v)
        self.assertIsNone(PN.NATIVE.post_nb('1', 1.0, 5))
        self.assertIsNone(PN.NATIVE.post_nb(np.float64(1.0), 1.0, 5))
        self.assertIsNone(PN.NATIVE.post_nb(1.0, 1.0, 50))


class Fallback(unittest.TestCase):
    def test_forced_python_and_other_version(self):
        env = {**os.environ, 'VECTORDRIVE_POST_PYTHON': '1'}
        out = subprocess.run([sys.executable, '-c', 'from vectordrive.cam import post_native as P; '
                              'print(P.ready(), P.lengths([]), P.number_format(), P.simpl_lines("v7"))'],
                             env=env, capture_output=True, text=True, timeout=60, cwd=os.getcwd())
        self.assertEqual(out.stdout.split(), ['False', 'None', 'None', 'None'], out.stderr)

    def test_engine_with_other_bits_not_used(self):
        fake = mock.Mock(post_math=lambda x, y, z: (0.0, 0.0, 0.0))
        with mock.patch.object(PN, 'NATIVE', fake), mock.patch.object(PN, '_SAME_MATH', None):
            self.assertFalse(PN.ready())
            self.assertIsNone(PN.lengths([Move('rapid', 0.0, 0.0, 0.0)]))
        self.assertTrue(PN.ready())


if __name__ == '__main__':
    unittest.main()
