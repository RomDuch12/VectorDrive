"""Round « vdecal » (24/12) : Décaler, points minimaux, croisements, motifs de hachures et balayages plus vite. Les
résultats sont ceux du code Python resté en place, au bit près, avec le moteur natif et sans lui."""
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
import shapely  # noqa: E402

from vectordrive.core import curvefit, geom, hatch, intersect, parallel, pathops, sweep, trim, workers  # noqa: E402
from vectordrive.core import decal_native as DN  # noqa: E402
from vectordrive.core import hatch_patterns as HP  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.core.geom import Conic, Contour, Cubic, Line, Path  # noqa: E402

natif = unittest.skipIf(DN.NATIVE is None, 'moteur natif sans ces fonctions : repli Python')
SEEDS = int(os.environ.get('RVDECAL_TIRAGES', '40'))


def python():
    """Tout en Python le temps du bloc."""
    return mock.patch.object(DN, 'NATIVE', None)


def cs(contours) -> str:
    return repr([(c.segments, c.closed) for c in contours])


def contour(rnd) -> Contour:
    """Un contour au hasard : droites, coniques, cubiques ; ouvert ou fermé, tordu, minuscule ou grand."""
    size = 10 ** rnd.uniform(-2, 2.3)
    at = (rnd.uniform(-300, 300), rnd.uniform(-300, 300))
    grid = rnd.random() < 0.25                           # sur une grille : alignements et contacts exacts

    def pt():
        x, y = rnd.uniform(-1, 1) * size, rnd.uniform(-1, 1) * size
        return (float(round(x)), float(round(y))) if grid else (at[0] + x, at[1] + y)
    n = rnd.randint(1, 9)
    round_shape = rnd.random() < 0.5                     # autour d'un centre : peu de boucles ; sinon n'importe où
    nodes = [(at[0] + size * rnd.uniform(0.6, 1) * math.cos(6.283 * k / n),
              at[1] + size * rnd.uniform(0.6, 1) * math.sin(6.283 * k / n)) if round_shape else pt()
             for k in range(n + 1)]
    closed = rnd.random() < 0.6
    if closed:
        nodes[-1] = nodes[0]
    segs = []
    for a, b in zip(nodes, nodes[1:]):
        k = rnd.random()

        def near(t):
            q = pt()
            return (a[0] + (b[0] - a[0]) * t + (q[0] - at[0]) * 0.3, a[1] + (b[1] - a[1]) * t + (q[1] - at[1]) * 0.3)
        if k < 0.4:
            segs.append(Line(a, b))
        elif k < 0.7:
            segs.append(Cubic(a, near(0.33), near(0.67), b))
        else:
            segs.append(Conic(a, near(0.5), b, rnd.choice((1.0, rnd.uniform(0.2, 2.5)))))
    return Contour(segs, closed)


def shape(rnd) -> Contour:
    k = rnd.random()
    if k < 0.15:
        return geom.circle((rnd.uniform(-50, 50), rnd.uniform(-50, 50)), 10 ** rnd.uniform(-1.5, 2))
    if k < 0.3:
        return geom.rect(rnd.uniform(-50, 50), 3.0, rnd.uniform(1, 60), rnd.uniform(1, 40),
                         rnd.choice((0.0, rnd.uniform(0, 9))))
    return contour(rnd)


def outcome(fn, *args) -> str:
    """Le résultat, ou l'erreur : les deux doivent être les mêmes."""
    try:
        return repr(fn(*args))
    except Exception as e:                               # noqa: BLE001 — l'erreur est comparée
        return type(e).__name__


@natif
class SameNumbers(unittest.TestCase):
    """Moteur natif et code Python : mêmes nombres."""

    def both(self, fn, *args, seed=None):
        got = outcome(fn, *args)
        with python():
            self.assertEqual(got, outcome(fn, *args), seed)
        return got

    def test_probe(self):
        self.assertTrue(DN._ready())

    def test_parallel(self):
        used = 0
        for seed in range(SEEDS):
            rnd = random.Random(seed)
            c = shape(rnd)
            d = rnd.choice((-1, 1)) * 10 ** rnd.uniform(-2, 1.3)
            used += DN.loops(c, [d], parallel.TOL) is not None
            self.both(lambda: cs(parallel.parallel(c, d)), seed=(seed, d))
        self.assertGreater(used, SEEDS * 0.7)            # le moteur natif répond presque toujours

    def test_other_joins_stay(self):
        c = geom.rect(0, 0, 20, 10, 1.0)
        for join in ('miter', 'bevel'):
            self.both(lambda: cs(parallel.parallel(c, 2.0, join=join)))

    def test_offset(self):
        for seed in range(SEEDS // 2):
            rnd = random.Random(1000 + seed)
            p = Path([shape(rnd) for _ in range(rnd.randint(1, 3))])
            d = rnd.choice((-1, 1)) * 10 ** rnd.uniform(-1.5, 1)
            self.both(lambda: [cs(q.contours) for q in parallel.offset_job(p, [d, 2 * d], 'round')[0]], seed=(seed, d))

    def test_minimal(self):
        for seed in range(SEEDS):
            rnd = random.Random(2000 + seed)
            c = shape(rnd)
            tol = rnd.choice((0.01, 0.002, 0.05))
            out = parallel.parallel(c, rnd.choice((-1, 1)) * 10 ** rnd.uniform(-1, 1))
            for x in [c, *out[:3]]:
                self.both(lambda: cs([curvefit.minimal_contour(x, tol)]), seed=(seed, tol))

    def test_crossings(self):
        found = 0
        for seed in range(SEEDS):
            rnd = random.Random(3000 + seed)
            c = shape(rnd)
            found += self.both(trim.self_crossings, c, seed=seed) != '[]'
            self.both(lambda: [getattr(intersect._Flat(c), k).tolist() for k in ('P', 'S', 'starts')], seed=seed)
        self.assertGreater(found, SEEDS // 10)           # des boucles aussi, pas seulement des contours simples

    def test_find(self):
        for seed in range(max(2, SEEDS // 10)):
            rnd = random.Random(4000 + seed)
            items = [Shape(path=Path([shape(rnd) for _ in range(rnd.randint(1, 3))]), tool=1) for _ in range(12)]
            self.both(lambda: [(x.x, x.y, x.kind, x.loop) for x in intersect.find(items).crossings], seed=seed)

    def test_odd_values(self):
        """Des valeurs que le moteur natif refuse : le code Python répond, comme avant."""
        nan, inf = math.nan, math.inf
        for segs in ([], [Line((0, 0), (10, 0)), Line((10, 0), (10, 10)), Line((10, 10), (0, 0))],
                     [Line((0.0, 0.0), (nan, 1.0))], [Line((0.0, 0.0), (inf, 1.0)), Line((inf, 1.0), (0.0, 0.0))],
                     [Line((1.0, 1.0), (1.0, 1.0))] * 3,
                     [Line((0.0, 0.0), (1e300, 1.0)), Line((1e300, 1.0), (0.0, 5.0))],
                     [Conic((0.0, 0.0), (1.0, 1.0), (2.0, 0.0), 0.0)],
                     [Conic((0.0, 0.0), (1.0, 1.0), (2.0, 0.0), -1.0)],
                     [Line((np.float64(0), 0.0), (np.float64(9), 3.0))], [Line((0.0, 0.0), (0.0, 5e-324))]):
            for closed in (True, False):
                c = Contour(list(segs), closed)
                with np.errstate(all='ignore'):
                    self.both(lambda: cs(parallel.parallel(c, 0.5)), seed=repr(segs))
                    self.both(trim.self_crossings, c, seed=repr(segs))

    def test_edited_in_place(self):
        """Rien n'est gardé d'un appel à l'autre : un contour modifié sur place donne le nouveau résultat."""
        c = geom.rect(0, 0, 20, 10)
        before = cs(parallel.parallel(c, 1.0))
        c.segments[0] = Line(c.segments[0].p0, (c.segments[0].p1[0] + 7.0, c.segments[0].p1[1]))
        c.segments[1] = Line(c.segments[0].p1, c.segments[1].p1)
        self.assertNotEqual(self.both(lambda: cs(parallel.parallel(c, 1.0))), repr(before))


class Hatches(unittest.TestCase):
    """Régions et motifs de hachures : mêmes polygones, mêmes traits."""

    def region(self, n: int) -> Path:
        rnd = random.Random(7)
        out = []
        for k in range(n):
            at = (12.0 * (k % 12), 12.0 * (k // 12))
            out += [geom.circle(at, rnd.uniform(3, 7)), geom.circle((at[0] + rnd.uniform(-1, 1), at[1]), 1.5)]
        return Path(out)

    def test_threads_same_polygon(self):
        for n in (1, 2, 7, 40):
            p = self.region(n)
            want = pathops._to_shapely(p)
            with mock.patch.object(pathops, 'THREADED', 1):
                got = pathops._to_shapely(p)
            self.assertEqual(shapely.to_wkb(got), shapely.to_wkb(want), n)

    def test_threaded_from_many(self):
        with mock.patch.object(pathops, '_xor_threads', side_effect=pathops._xor_threads) as fn:
            pathops._to_shapely(self.region(10))
            self.assertFalse(fn.called)
            pathops._to_shapely(self.region(pathops.THREADED // 2))
            self.assertTrue(fn.called)
        self.assertTrue(pathops._to_shapely(Path()).is_empty)

    def test_motifs(self):
        """Chaque motif couvre la zone : traits dedans, hexagones de côté juste."""
        p = Path([geom.rect(0, 0, 40, 30)])
        for name in ('briques', 'pointilles', 'ondules', 'nid'):
            out = hatch.hatch_path(p, hatch.HatchSpec(pattern=name, spacing=3.0, angle=0.0))
            self.assertGreater(len(out.contours), 5, name)
            x0, y0, x1, y1 = out.bbox()
            bx = p.bbox()
            self.assertTrue(x0 >= bx[0] - 1e-9 and y0 >= bx[1] - 1e-9, name)
            self.assertTrue(x1 <= bx[2] + 1e-9 and y1 <= bx[3] + 1e-9, name)
        sides = [s.length() for c in out.contours for s in c.segments]
        self.assertAlmostEqual(max(sides), 3.0, 9)

    def test_nid_motif(self):
        s = 1.3
        got = hatch._motif((0.1, 0.2, 9.0, 8.0), s, 'nid')
        h = math.sqrt(3) * s
        at = 0
        for i in range(-1, int(math.ceil(8.9 / (1.5 * s))) + 3):
            for j in range(-1, int(math.ceil(7.8 / h)) + 3):
                cx, cy = 0.1 + i * 1.5 * s, 0.2 + j * h + (i % 2) * h / 2
                self.assertEqual(got[at], [(cx + s * math.cos(math.radians(60 * a)),
                                            cy + s * math.sin(math.radians(60 * a))) for a in range(4)])
                at += 1
        self.assertEqual(at, len(got))

    def test_cuts_line_by_line(self):
        """Toutes les coupures d'un coup, ou trait par trait (au-delà de `BULK_CUTS`) : les mêmes traits et points."""
        polys = [np.asarray(c.flatten(0.01), float) for c in self.region(20).contours]
        polys += [np.array([(0.0, 0.0), (30.0, 0.0), (30.0, 20.0), (0.0, 20.0)])]        # arêtes posées sur des traits
        for name, pat in HP.standard().items():
            for scale, angle in ((1.0, 0.0), (0.4, 33.0)):
                got = HP.segments(polys, pat.lines, scale, angle)
                with mock.patch.object(HP, 'BULK_CUTS', -1):
                    self.assertEqual(got, HP.segments(polys, pat.lines, scale, angle), name)
                self.assertTrue(got[0] or got[1], name)
        with mock.patch.object(HP, 'MAX_RUNS', 50):
            got = HP.segments(polys, pat.lines, 1.0, 0.0)
            with mock.patch.object(HP, 'BULK_CUTS', -1):
                self.assertEqual(got, HP.segments(polys, pat.lines, 1.0, 0.0))


class Sweeps(unittest.TestCase):
    """Balayages : les mêmes hauteurs, avec un ou plusieurs fils."""
    PROFILE = [(0.0, 0.0), (1.0, 1.5), (3.0, 2.0), (6.0, 0.0)]

    def grid(self):
        return np.meshgrid(np.arange(-12, 40, 0.11), np.arange(-12, 30, 0.11))

    def test_inside(self):
        X, Y = self.grid()
        g = shapely.Point(3, 3).buffer(9).difference(shapely.Point(4, 3).buffer(2))
        want = shapely.contains_xy(g, X.ravel(), Y.ravel())
        self.assertGreater(X.size, 40000)                # plusieurs tranches
        self.assertTrue(np.array_equal(sweep._inside(g, X.ravel(), Y.ravel()), want))

    def test_tube_side_only_near(self):
        X, Y = self.grid()
        line = shapely.LineString([(0, 0), (10, 3), (14, 12), (2, 9)])
        d, s = sweep.tube_distance(line, X, Y)
        dn, sn = sweep.tube_distance(line, X, Y, 3.0)
        self.assertTrue(np.array_equal(d, dn) and np.array_equal(sn, np.where(d <= 3.0, s, 0.0)))
        self.assertTrue(np.array_equal(d.ravel(), shapely.distance(shapely.points(X.ravel(), Y.ravel()), line)))
        self.assertEqual(set(np.unique(s)), {-1.0, 1.0})

    def test_tube_heights_as_whole(self):
        """Le tube : mêmes hauteurs que si le côté était cherché partout."""
        pts = [(0.0, 0.0), (10.0, 3.0), (14.0, 12.0), (2.0, 9.0)]
        got = []
        whole = sweep.tube_distance

        def heights(_bounds, _spec, field, *_a):
            got.append(field(*self.grid()))
        with mock.patch('vectordrive.core.typeart._apply', side_effect=heights):
            sweep.sweep(pts, False, self.PROFILE, sweep.SweepSpec(kind='tube'))
            with mock.patch.object(sweep, 'tube_distance', lambda line, X, Y, _reach: whole(line, X, Y)):
                sweep.sweep(pts, False, self.PROFILE, sweep.SweepSpec(kind='tube'))
        (h, ok), (h2, ok2) = got
        self.assertTrue(ok.any() and not ok.all())
        self.assertTrue(np.array_equal(h, h2) and np.array_equal(ok, ok2))

    def test_one_thread(self):
        X, Y = self.grid()
        poly = shapely.Polygon([(0, 0), (25, 0), (25, 14), (12, 9), (0, 14)])
        for side in ('interieur', 'exterieur'):
            for corners in ('aigu', 'chanfrein', 'arrondi'):
                got = sweep.simple_distance(poly, X, Y, side, corners, 4.0, 0.3)
                with mock.patch.object(workers, '_COUNT', 1):
                    one = sweep.simple_distance(poly, X, Y, side, corners, 4.0, 0.3)
                self.assertTrue(np.array_equal(got, one, equal_nan=True), (side, corners))
                self.assertTrue(np.isfinite(got).any() and np.isnan(got).any())


if __name__ == '__main__':
    unittest.main()
