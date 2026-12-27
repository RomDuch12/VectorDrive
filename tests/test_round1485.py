"""Round « vreste » (24/12) : reste de matière, axe en V, perçage à la fraise, premier calcul de beaucoup d'opérations,
balayage entre deux chemins, étirer et gestes sur un grand dessin, plus vite. Les résultats sont ceux du code d'avant, au
bit près, avec le moteur natif et sans lui."""
import math
import os
import random
import tempfile
import unittest
from dataclasses import replace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from shapely.geometry import MultiPolygon, Point, box  # noqa: E402

from vectordrive.cam import advanced as A, model as M, strategies as S, usin_native  # noqa: E402
from vectordrive.core import geom, memory, stretch, sweep, workers  # noqa: E402
from vectordrive.core import reste_native as RN  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.core.geom import Contour, Cubic, Line, Path, RunCubic  # noqa: E402

natif = unittest.skipIf(RN.NATIVE is None, 'moteur natif sans ces fonctions : repli Python')
SEEDS = int(os.environ.get('RVRESTE_TIRAGES', '30'))


class Moteur(unittest.TestCase):
    def test_present(self):
        self.assertIsNotNone(RN.NATIVE, 'moteur natif à reconstruire (module `reste`)')
        self.assertTrue(RN._probe_chains())
        self.assertTrue(RN._probe_rails())

    @natif
    def test_chains(self):
        """Carrefours, boucles, bouts libres, doublons, arêtes nulles ; coordonnées à la demi-unité du dernier chiffre."""
        for seed in range(SEEDS):
            r = np.random.default_rng(seed)
            n, step = int(r.integers(1, 400)), r.choice((1.0, 1 / 64, 1e-5, 5e-6))
            a = r.integers(-9, 10, (n, 2)) * step
            b = a + r.integers(-1, 2, (n, 2)) * step
            self.assertEqual(repr(RN.chains(a, b)), repr(A._chain_edges(a, b)), seed)

    @natif
    def test_strange_values_go_back_to_python(self):
        a, b = np.zeros((3, 2)), np.ones((3, 2))
        for bad in (math.nan, math.inf, 1e300):
            c = b.copy()
            c[1, 0] = bad
            self.assertIsNone(RN.chains(a, c), bad)

    def test_without_the_engine(self):
        reg = shapely.union_all([box(0, 0, 20, 3), box(8, -9, 11, 9), Point(4, 5).buffer(3)])
        here = A._medial_axis(reg, 0.2)
        with mock.patch.object(RN, 'NATIVE', None):
            self.assertEqual(repr(here), repr(A._medial_axis(reg, 0.2)))
        self.assertGreater(len(here), 4)


class DeuxChemins(unittest.TestCase):
    def draw(self, rnd):
        n = rnd.randint(3, 40)
        t = np.linspace(0, 1, n)
        a = np.column_stack([80 * t, 9 * np.sin(t * rnd.uniform(0, 9))])
        b = np.column_stack([80 * t + rnd.uniform(-4, 4), 30 + 7 * np.cos(t * rnd.uniform(0, 9))])
        prof = [(np.linspace(0, rnd.uniform(3, 20), k), np.array([rnd.uniform(0, 4) for _ in range(k)]))
                for k in (rnd.randint(2, 30), rnd.randint(2, 9))]
        xs, ys = np.arange(rnd.randint(2, 90)) * .9 - 3, 42 - np.arange(rnd.randint(2, 60)) * .9
        return a, b, prof[0], prof[1] if rnd.random() < .5 else None, rnd.random() < .5, xs, ys

    @natif
    def test_same_relief(self):
        rnd, seen = random.Random(3), 0
        for k in range(SEEDS):
            a, b, p1, p2, prop, xs, ys = self.draw(rnd)
            X, Y = np.meshgrid(xs, ys)
            H, ok = sweep.two_rails_field(a, b, p1, p2, prop)(X, Y)
            H2, ok2 = sweep.two_rails_python(a, b, p1, p2, prop)(X, Y)
            self.assertEqual(H.tobytes(), H2.tobytes(), k)
            self.assertTrue(np.array_equal(ok, ok2), k)
            self.assertIsNotNone(RN.rails(a, b, p1, p2, prop, xs, ys), k)
            seen += int(ok.sum())
        self.assertGreater(seen, 1000)

    def test_scattered_points(self):
        """Des points qui ne forment pas une grille : le code Python, pas la première ligne répétée."""
        a, b, p1, p2, prop, xs, ys = self.draw(random.Random(5))
        X, Y = np.meshgrid(xs, ys)
        X = X + Y / 7
        H, ok = sweep.two_rails_field(a, b, p1, p2, prop)(X, Y)
        H2, ok2 = sweep.two_rails_python(a, b, p1, p2, prop)(X, Y)
        self.assertTrue(np.array_equal(H, H2) and np.array_equal(ok, ok2))


def slivers(rnd, n):
    """Une surface de `n` morceaux séparés : pavés, disques, anneaux, lamelles plus minces que 0,01 mm."""
    out = []
    for k in range(n):
        x, y = (k % 20) * 5.0, (k // 20) * 5.0
        j = rnd.randrange(4)
        if j == 0:
            out.append(box(x, y, x + rnd.choice((.004, .0099, .0101, 3)), y + 4))
        elif j == 1:
            out.append(Point(x + 2, y + 2).buffer(rnd.uniform(.003, 1.9), quad_segs=6))
        elif j == 2:
            out.append(Point(x + 2, y + 2).buffer(1.9).difference(Point(x + 2, y + 2).buffer(rnd.choice((1.0, 1.893)))))
        else:
            out.append(box(x, y, x + 2, y + 2).union(box(x + 1, y + 1, x + 1.006, y + 4)))
    return MultiPolygon([p for g in out for p in getattr(g, 'geoms', [g])])


class Reste(unittest.TestCase):
    def test_same_opening(self):
        rnd = random.Random(8)
        for k in range(SEEDS):
            g, qs = slivers(rnd, rnd.choice((3, 40, 300))), rnd.choice((4, 16))
            self.assertTrue(g.is_valid)
            self.assertEqual(S.without_slivers(g, quad_segs=qs).wkb,
                             g.buffer(-.005, quad_segs=qs).buffer(.005, quad_segs=qs).wkb, k)

    def test_nothing_left(self):
        g = MultiPolygon([box(k, 0, k + .004, 1) for k in range(60)])
        self.assertTrue(S.without_slivers(g).is_empty)
        self.assertTrue(S.without_slivers(MultiPolygon()).is_empty)

    def test_same_area(self):
        rnd = random.Random(9)
        for k in range(SEEDS):
            g = slivers(rnd, rnd.choice((3, 40, 300)))
            cover = shapely.union_all([Point(rnd.uniform(0, 100), rnd.uniform(0, 60)).buffer(rnd.uniform(1, 9))
                                       for _ in range(rnd.choice((0, 1, 30)))])
            self.assertAlmostEqual(S.area_outside(g, cover), g.difference(cover).area, delta=1e-9, msg=str(k))

    def test_slices(self):
        for sizes in ([], [5], [1] * 7, [9000, 1, 1, 9000], list(range(1, 900))):
            cuts = S._slices(np.array(sizes, dtype=int), 100)
            self.assertEqual([k for a, b in cuts for k in range(a, b)], list(range(len(sizes))))
            self.assertTrue(all(a < b for a, b in cuts))

    def test_large_rest_pocket(self):
        """La fraise de 3 puis celle de 1 : l'ouverture faite partie par partie, le même parcours qu'en un appel."""
        d, s = Document(), M.CamSetup()
        s.tools = [M.CamTool(id='g', name='G', kind='fraise', diameter=3.0, number=1, cut_length=9),
                   M.CamTool(id='p', name='P', kind='fraise', diameter=1.0, number=2, cut_length=9)]
        ids = []
        for k in range(60):
            it = Shape(path=Path([geom.polygon((k % 10 * 12, k // 10 * 12), 5, 3 + k % 4)]))
            d.add(it)
            ids.append(it.id)
        s.operations = [M.Operation(name='1', kind='poche', tool_id='g', depth=1.0, items=ids),
                        M.Operation(name='2', kind='poche', tool_id='p', depth=1.0, items=ids, rest_previous=True),
                        M.Operation(name='3', kind='reste', tool_id='p', ref_tool_id='g', depth=1.0, items=ids)]

        def moves():
            S.clear_toolpath_cache()
            return [[repr(m) for m in tp.moves] for tp in S.compute_all(d, s)]
        with mock.patch.object(S, 'without_slivers', wraps=S.without_slivers) as f:
            now = moves()
        self.assertGreaterEqual(f.call_count, 2)
        whole = lambda g, d=.005, quad_segs=16: g.buffer(-d, quad_segs=quad_segs).buffer(   # noqa: E731
            d, quad_segs=quad_segs)
        with mock.patch.object(S, 'without_slivers', whole):
            self.assertEqual(now, moves())
        self.assertTrue(all(now))

    def test_small_region_stays_here(self):
        """Les retraits d'une petite région ne passent pas aux fils ; ceux d'une grande, si ; mêmes surfaces."""
        small, large = box(0, 0, 9, 9), Point(0, 0).buffer(30, quad_segs=900)
        for g, more in ((small, False), (large, True)):
            with mock.patch.object(workers, 'pmap', wraps=workers.pmap) as f:
                got = S.erosions(g, [1.0, 2.0, 3.0, 50.0, 60.0], 8)
            self.assertEqual(any(len(list(c.args[1])) > 1 for c in f.call_args_list), more)
            self.assertEqual([x.wkb for x in got][:3], [S.erode(g, x, 8).wkb for x in (1.0, 2.0, 3.0)])


class Tours(unittest.TestCase):
    def emitter(self, x, y, z, fin):
        em = S.Emitter(M.Operation(name='o', kind='percage_fraise'), M.CamTool(name='F', diameter=1.0))
        em.feed(x, y, z)
        em.fin = fin
        return em

    def test_circle(self):
        rnd = random.Random(2)
        for k in range(SEEDS * 3):
            cx, cy = rnd.uniform(-300, 300), rnd.choice((0.0, 55.5, 2e6))
            r, a = rnd.choice((.4, 3.0, 1e-7, 0.0)), rnd.uniform(-4, 4)
            ccw, step, fin = rnd.random() < .5, rnd.choice((6.0, 7.3, 90.0)), rnd.random() < .5
            one, two = (self.emitter(cx + r * math.cos(a), cy + r * math.sin(a), -1.0, fin) for _ in 'ab')
            S._circle_at(one, cx, cy, r, -1.0, ccw, step)
            a0 = math.atan2(two.pos[1] - cy, two.pos[0] - cx)
            n = int(math.ceil(360.0 / step))
            for i in range(1, n + 1):
                b = a0 + (1.0 if ccw else -1.0) * 2 * math.pi * i / n
                two.feed(cx + r * math.cos(b), cy + r * math.sin(b), -1.0)
            self.same(one, two, k)

    def test_helix(self):
        rnd = random.Random(4)
        for k in range(SEEDS * 3):
            cx, cy = rnd.uniform(-300, 300), rnd.uniform(-300, 300)
            r, a0, pitch = rnd.choice((.4, 3.0, 1e-7)), rnd.uniform(-4, 4), rnd.choice((.1, .7))
            z0, z1, ccw, step = 0.3, rnd.choice((-1.0, -.05, 0.3)), rnd.random() < .5, rnd.choice((6.0, 11.0))
            one, two = (self.emitter(cx, cy, z0, False) for _ in 'ab')
            end = S._helix(one, cx, cy, r, z0, z1, pitch, ccw, step, a0)
            turns = abs(z1 - z0) / max(pitch, 1e-6)
            n, b = max(1, int(math.ceil(turns * 360.0 / step))), a0
            for i in range(1, n + 1):
                t = i / n
                b = a0 + (1.0 if ccw else -1.0) * math.radians(turns * 360.0 * t)
                two.feed(cx + r * math.cos(b), cy + r * math.sin(b), z0 + (z1 - z0) * t)
            self.assertEqual(end, b)
            self.same(one, two, k)

    def same(self, one, two, k):
        self.assertEqual([(repr(m), m.fin) for m in one.moves], [(repr(m), m.fin) for m in two.moves], k)
        self.assertEqual(one.pos, two.pos, k)

    def test_same_angles_once(self):
        """Cent trous de même rayon : les sinus et cosinus du tour calculés une fois."""
        S._circle_steps.cache_clear()
        em = self.emitter(1.0, 0.0, 0.0, False)
        for k in range(100):
            em.feed(k + 1.0, 0.0, 0.0)
            S._circle_at(em, k, 0.0, 1.0, 0.0, True, 6.0)
        self.assertLess(S._circle_steps.cache_info().misses, 20)


def job(apart: bool):
    """Deux poches, puis une gravure à dégagement bas : loin des poches, ou d'un bord à l'autre de la première."""
    d, s = Document(), M.CamSetup()
    s.tools = [M.CamTool(id='f', name='F', kind='fraise', diameter=1.0, number=1, cut_length=9)]
    s.operations = []
    lines = [Path([Contour([Line((x, y), (x + 1, y))], False)]) for x, y in (
        ((200, 0), (210, 0)) if apart else ((4, 10), (24, 10)))]
    for paths, kind in (([Path([geom.rect(0, 0, 30, 20)])], 'poche'), ([Path([geom.rect(0, 60, 30, 20)])], 'poche'),
                        (lines, 'gravure')):
        its = [Shape(path=p) for p in paths]
        for it in its:
            d.add(it)
        s.operations.append(M.Operation(name=kind, kind=kind, tool_id='f', depth=2.0 if kind == 'poche' else 1.0,
                                        items=[it.id for it in its], safe_z_faced=0.5))
    return d, s


class Zones(unittest.TestCase):
    def run_job(self, apart):
        d, s = job(apart)
        S.clear_toolpath_cache()
        with mock.patch.object(S, 'faced_zone', wraps=S.faced_zone) as f:
            tps = S.compute_all(d, s)
        return tps, f.call_count, s

    def test_not_made_for_nothing(self):
        tps, n, _s = self.run_job(True)
        self.assertEqual(n, 0, 'surfaces faites pour rien')
        self.assertIsNone(tps[2].unfaced)

    def test_made_when_crossed(self):
        tps, n, _s = self.run_job(False)
        self.assertEqual(n, 1)                           # la seule poche survolée
        self.assertIsNotNone(tps[2].unfaced)

    def test_box_and_surface(self):
        tps, _n, s = self.run_job(True)
        for tp in tps[:2]:
            zone = S.low_zone_of(tp, s)
            real, floor = S.faced_zone(tp, s)
            a, b = zone.box, real.bounds
            self.assertTrue(a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3])
            self.assertLess(max(abs(x - y) for x, y in zip(a, b)), .05)
            self.assertEqual((zone.solid().wkb, zone.floor), (real.wkb, floor))
            self.assertIs(zone.solid(), zone.solid())

    def test_later_changes_do_not_count(self):
        """La surface faite plus tard est celle du parcours et de l'outil du calcul, pas de ce qu'ils sont devenus."""
        tps, _n, s = self.run_job(True)
        tp = tps[0]
        real = S.faced_zone(tp, s)[0].wkb
        tp.__dict__.pop('_low_zone', None)
        zone = S.low_zone_of(tp, s)
        self.assertIsNone(zone.geom)
        s.tools[0].diameter = 7.0
        tp.moves[:] = [M.Move(m.kind, m.x + 500, m.y, m.z) for m in tp.moves]
        self.assertEqual(zone.solid().wkb, real)


class AxeEnV(unittest.TestCase):
    def test_same_distances_as_the_tree(self):
        """Points à une distance ronde des parois : le même tri, au bord compris."""
        reg = shapely.union_all([box(0, 0, 20, 10), box(5, 5, 9, 30)]).difference(box(2, 2, 4, 4))
        walls = shapely.boundary(reg)
        r = np.random.default_rng(1)
        pts = np.concatenate([r.integers(0, 120, (3000, 2)) / 4.0, r.uniform(0, 30, (3000, 2))])
        far = usin_native.distances(pts, reg)
        if far is None:
            self.skipTest('moteur natif absent')
        for limit in (.25, .5, 1.0, .3):
            self.assertTrue(np.array_equal(far <= limit, shapely.dwithin(shapely.points(pts), walls, limit)), limit)

    def test_inside(self):
        reg = Point(0, 0).buffer(9).difference(box(-1, -1, 1, 1))
        xy = np.random.default_rng(2).uniform(-10, 10, (90_000, 2))
        want = shapely.contains_xy(reg, xy[:, 0], xy[:, 1])
        self.assertTrue(np.array_equal(A._inside(reg, xy), want))               # (26/12 : par le moteur natif)
        with mock.patch.object(usin_native, 'NATIVE', None), \
                mock.patch.object(sweep, '_inside', wraps=sweep._inside) as f:  # sans lui : entre les fils
            got = A._inside(reg, xy)
            A._inside(reg, xy[:50])
        self.assertEqual(f.call_count, 1)
        self.assertTrue(np.array_equal(got, want))


def stretched_before(c, rect, dx, dy):
    """`stretch_contour` telle qu'avant."""
    def mv(p):
        return (p[0] + dx, p[1] + dy)

    def inside(p):
        return min(rect[0], rect[2]) <= p[0] <= max(rect[0], rect[2]) and \
            min(rect[1], rect[3]) <= p[1] <= max(rect[1], rect[3])
    out, n = [], 0
    for s in c.segments:
        a, b = inside(s.start), inside(s.end)
        n += a
        if isinstance(s, Line):
            out.append(Line(mv(s.p0) if a else s.p0, mv(s.p1) if b else s.p1))
        elif isinstance(s, Cubic):
            out.append(Cubic(mv(s.p0) if a else s.p0, mv(s.p1) if a else s.p1, mv(s.p2) if b else s.p2,
                             mv(s.p3) if b else s.p3))
        else:
            out.append(replace(s, p0=mv(s.p0) if a else s.p0, p1=mv(s.p1) if a and b else s.p1,
                               p2=mv(s.p2) if b else s.p2))
    if not c.closed and c.segments and inside(c.segments[-1].end):
        n += 1
    return Contour(out, c.closed), n


class Etirer(unittest.TestCase):
    def test_same_as_before(self):
        rnd = random.Random(6)
        for k in range(SEEDS * 4):
            p = [(rnd.randint(0, 20), rnd.randint(0, 20)) for _ in range(7)]
            run = RunCubic(p[3], p[4], p[5], p[6], (p[4], p[5], p[0]), 1)
            cs = [Contour([Line(p[0], p[1]), Cubic(p[1], p[2], p[4], p[3]), run], rnd.random() < .5),
                  geom.circle((rnd.randint(0, 40), 5), 3), geom.rect(60, 60, 3, 3)]
            rect = [rnd.randint(-5, 25) for _ in range(4)]
            got, n = stretch.stretch_path(Path(cs), rect, 1.5, -2)
            want = [stretched_before(c, rect, 1.5, -2) for c in cs]
            self.assertEqual(n, sum(m for _c, m in want))
            if n:
                self.assertEqual(repr(got.contours), repr([c for c, _m in want]), k)

    def test_far_paths_are_not_read(self):
        path = Path([geom.rect(50, 50, 9, 9)])
        path.bbox()
        with mock.patch.object(stretch, 'stretch_contour') as f:
            self.assertIs(stretch.stretch_path(path, (0, 0, 10, 10), 1, 1)[0], path)
            f.assert_not_called()
        self.assertEqual(stretch.stretch_path(path, (0, 0, 50, 50), 1, 1)[1], 1)         # un coin, au bord juste


class GrandDessin(unittest.TestCase):
    def test_one_pause_for_all(self):
        """Aligner des milliers d'objets : le ramasse-miettes mis au repos une fois, pas une fois par objet."""
        from vectordrive.core.geom import Affine
        from vectordrive.ui import canvas
        its = [Shape(path=Path([geom.rect(k, 0, 1, 1)])) for k in range(50)]
        jobs = [(it, Affine.translation(1.0, 2.0 * k), None) for k, it in enumerate(its)]
        depth, real = [], canvas._transformed_shapes

        def spy(*a):
            depth.append(memory._BULK[0])
            return real(*a)
        with mock.patch.object(canvas, '_transformed_shapes', spy):
            out = canvas._transformed_each(jobs)
        self.assertEqual(set(depth), {1})
        self.assertEqual(len(out), 50)
        self.assertEqual(memory._BULK[0], 0)

    def test_big_copy(self):
        """La copie d'un gros dessin s'écrit ramasse-miettes au repos, et il repart ; une petite, comme avant."""
        from vectordrive.ui.mainwin.clipboard import ClipboardMixin

        class Win(ClipboardMixin):
            _clipboard = [Shape(path=Path([geom.rect(0, 0, 1, 1)]))]

            def _tracked(self, _label, fn):
                return fn()
        self.assertTrue(memory.collecting())
        self.assertTrue(Win()._clip_data(memory.collecting))
        with mock.patch.object(ClipboardMixin, 'CLIP_THREAD_SEGMENTS', 1):
            self.assertFalse(Win()._clip_data(memory.collecting))
        self.assertTrue(memory.collecting())


if __name__ == '__main__':
    unittest.main()
