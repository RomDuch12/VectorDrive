"""Round rbranch (demande du 12/12 : « Récupérer leur meilleurs codes en rust pour les implémenter. Permettre en 3d de
mesurer distances… ») : les cinq fonctions du noyau de la mesure 3D (`core.measure3d`) passent par le moteur natif des
maillages (`core.mesh_native`) quand il les offre, sinon par leur numpy d'avant — mêmes résultats, mêmes cas « rien »,
même format ; l'essai du round de mesure passe des deux façons."""
import importlib
import io
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rbranch.ini'))

import numpy as np  # noqa: E402

from vectordrive.core import measure3d as M3  # noqa: E402
from vectordrive.core import mesh_native as MN  # noqa: E402

FIVE = ('ray_tris', 'dist_point_tris', 'dist_segs_segs', 'dist_segs_tris', 'dist_tris_tris')
#: l'essai du round de mesure, rejoué en entier avec le moteur natif puis sans
MEASURE_ROUND = 'tests.test_round1327'
FLOOR = np.array([[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 0.0]]])


def numpy_only():
    """Le numpy du noyau seul (drapeau du module)."""
    return mock.patch.object(M3, 'USE_NATIVE', False)


class counted:
    """Les appels du moteur natif, comptés par nom."""

    def __enter__(self):
        self.calls = {}

        def wrap(n, f):
            def g(*a):
                self.calls[n] = self.calls.get(n, 0) + 1
                return f(*a)
            return g
        self.p = mock.patch.dict(MN.NATIVE, {n: wrap(n, f) for n, f in MN.NATIVE.items()})
        self.p.start()
        return self

    def __exit__(self, *_):
        self.p.stop()


def sheet(n, z, seed):
    """Nappe de 2·n² triangles au-dessus du carré [0, n]², bosselée."""
    rng = np.random.default_rng(seed)
    g = np.arange(n + 1.0)
    x, y = np.meshgrid(g, g, indexing='ij')
    p = np.stack([x, y, z + 0.2 * rng.uniform(-1.0, 1.0, x.shape)], axis=-1)
    a, b, c, d = p[:-1, :-1], p[1:, :-1], p[1:, 1:], p[:-1, 1:]
    return np.concatenate([np.stack([a, b, c], axis=-2).reshape(-1, 3, 3),
                           np.stack([a, c, d], axis=-2).reshape(-1, 3, 3)])


class Base(unittest.TestCase):
    def setUp(self):
        self.assertTrue(M3.USE_NATIVE)                # le noyau est branché (absent de l'arbre d'avant)

    def both(self, name, *args):
        """(résultat avec le moteur natif s'il est là, résultat du numpy du noyau)."""
        got = getattr(M3, name)(*args)
        with numpy_only():
            want = getattr(M3, name)(*args)
        return got, want

    def same(self, name, *args, size=1.0):
        """Les deux moteurs rendent la même chose, au même format : distance et « rien » ; les deux points de chacun
        sont à la distance dite l'un de l'autre (à distance égale, la paire choisie peut différer)."""
        got, want = self.both(name, *args)
        eps = 1e-9 * size
        if name == 'ray_tris':
            self.assertEqual(got is None, want is None, (got, want))
            if got is not None:
                self.assertIs(type(got[0]), float)
                self.assertIs(type(got[1]), int)
                self.assertLessEqual(abs(got[0] - want[0]), eps)
            return got, want
        for r in (got, want):
            self.assertIs(type(r[0]), float)
            for q in r[1:]:
                self.assertIsInstance(q, np.ndarray)
                self.assertEqual((q.shape, q.dtype), ((3,), np.float64))
        self.assertEqual(len(got), len(want))
        if math.isinf(want[0]):
            self.assertTrue(math.isinf(got[0]) and all(np.isnan(q).all() for q in got[1:]), got)
            self.assertTrue(all(np.isnan(q).all() for q in want[1:]), want)
            return got, want
        self.assertLessEqual(abs(got[0] - want[0]), eps, (got, want))
        if len(got) == 3:
            for r in (got, want):
                self.assertLessEqual(abs(float(np.linalg.norm(r[1] - r[2])) - r[0]), eps)
        return got, want


class Branche(Base):
    def test_kernel_calls_native(self):
        """Chacune des cinq fonctions du noyau appelle une fois le moteur natif ; pas du tout avec le drapeau."""
        if not MN.available():
            self.skipTest('moteur natif absent : le noyau garde son numpy')
        seg = np.array([[[1.0, 1.0, 3.0], [2.0, 2.0, 7.0]]])

        def five():
            self.assertEqual(M3.ray_tris(FLOOR, [1.0, 1.0, 5.0], [0.0, 0.0, -1.0]), (5.0, 0))
            self.assertAlmostEqual(M3.dist_point_tris([1.0, 1.0, 3.0], FLOOR)[0], 3.0, delta=1e-12)
            cross = np.array([[[2.0, -3.0, 5.0], [2.0, 3.0, 5.0]]])
            self.assertAlmostEqual(M3.dist_segs_segs(FLOOR[:, :2], cross)[0], 5.0, delta=1e-12)
            self.assertAlmostEqual(M3.dist_segs_tris(seg, FLOOR)[0], 3.0, delta=1e-12)
            self.assertAlmostEqual(M3.dist_tris_tris(FLOOR, FLOOR + [0.0, 0.0, 2.0])[0], 2.0, delta=1e-12)
        with counted() as c:
            five()
        self.assertEqual(c.calls, {n: 1 for n in FIVE})
        with counted() as c, numpy_only():
            five()
        self.assertEqual(c.calls, {})

    def test_engine_missing_or_partial(self):
        """Moteur absent (ou VECTORDRIVE_MESH_PYTHON=1), ou n'offrant qu'une fonction : le reste au numpy du noyau."""
        with mock.patch.dict(MN.NATIVE, clear=True):
            self.assertEqual(M3.ray_tris(FLOOR, [1.0, 1.0, 5.0], [0.0, 0.0, -1.0]), (5.0, 0))
            self.assertAlmostEqual(M3.dist_tris_tris(FLOOR, FLOOR + [0.0, 0.0, 2.0])[0], 2.0, delta=1e-12)

        def fake(*_a):
            return (7.0, np.array([1.0, 2.0, 3.0]))
        with mock.patch.dict(MN.NATIVE, {'dist_point_tris': fake}, clear=True):
            d, q = M3.dist_point_tris([1.0, 1.0, 3.0], FLOOR)
            self.assertEqual((d, q.tolist()), (7.0, [1.0, 2.0, 3.0]))
            self.assertEqual(M3.ray_tris(FLOOR, [1.0, 1.0, 5.0], [0.0, 0.0, -1.0]), (5.0, 0))

    def test_measure_round_both_ways(self):
        """L'essai du round de mesure passe en entier avec le moteur natif (qui est appelé) et avec le numpy seul
        (le moteur natif n'est pas appelé)."""
        try:
            mod = importlib.import_module(MEASURE_ROUND)
        except ImportError:
            self.skipTest(MEASURE_ROUND + ' absent')

        def run():
            suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
            res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
            self.assertGreaterEqual(res.testsRun, 30)
            self.assertTrue(res.wasSuccessful(), [str(t) for t, _ in res.failures + res.errors])
        with counted() as c:
            run()
        if MN.available():
            self.assertGreater(sum(c.calls.values()), 0)
        with counted() as c, numpy_only():
            run()
        self.assertEqual(c.calls, {})


class Tirages(Base):
    """Moteur natif contre numpy du noyau, graines fixes : écart ≤ 1e-9 × taille."""

    def soup(self, rng, n, m, scale):
        return (rng.uniform(-5.0, 5.0, (n, 1, 3)) + rng.uniform(-1.5, 1.5, (n, m, 3))) * scale

    def test_sets(self):
        rng = np.random.default_rng(3271)
        for name, ma, mb in (('dist_segs_segs', 2, 2), ('dist_segs_tris', 2, 3), ('dist_tris_tris', 3, 3)):
            zero = 0
            for turn in range(60):
                scale = 10.0 ** int(rng.integers(-3, 4))
                A = self.soup(rng, int(rng.integers(1, 40)), ma, scale)
                B = self.soup(rng, int(rng.integers(1, 40)), mb, scale)
                if turn % 3 == 0:
                    B = B + [12.0 * scale, 0.0, 0.0]                    # deux amas séparés
                with self.subTest(f=name, tour=turn):
                    got, _ = self.same(name, A, B, size=10.0 * scale)
                    zero += got[0] == 0.0
            if mb == 3:
                self.assertGreater(zero, 3, name)                       # des cas qui se traversent, des deux façons

    def test_big_sheets(self):
        A, B = sheet(40, 0.0, 1), sheet(40, 3.0, 2) + [0.3, 0.2, 0.0]
        self.same('dist_tris_tris', A, B, size=40.0)
        E = np.concatenate([A[:, [0, 1]], A[:, [1, 2]]])
        self.same('dist_segs_tris', E, B, size=40.0)
        self.same('dist_segs_segs', E, np.concatenate([B[:, [0, 1]], B[:, [2, 0]]]), size=40.0)
        self.same('dist_tris_tris', A, sheet(40, 0.1, 3)[:, :, [1, 0, 2]] * [1.0, 1.0, -1.0] + [0.0, 0.0, 0.1],
                  size=40.0)                                           # deux nappes qui se traversent : 0

    def test_point(self):
        rng = np.random.default_rng(3272)
        for turn in range(200):
            scale = 10.0 ** int(rng.integers(-3, 4))
            T = self.soup(rng, int(rng.integers(1, 60)), 3, scale)
            with self.subTest(tour=turn):
                got, want = self.same('dist_point_tris', rng.uniform(-6.0, 6.0, 3) * scale, T, size=10.0 * scale)
                self.assertLessEqual(float(np.abs(got[1] - want[1]).max()), 1e-6 * scale)

    def test_rays(self):
        rng = np.random.default_rng(3273)
        hits = 0
        for turn in range(300):
            scale = 10.0 ** int(rng.integers(-3, 4))
            T = self.soup(rng, int(rng.integers(1, 60)), 3, scale)
            o = rng.uniform(-8.0, 8.0, 3) * scale
            w = rng.dirichlet([1.0, 1.0, 1.0])
            aim = w @ T[int(rng.integers(0, len(T)))] if turn % 2 else rng.uniform(-6.0, 6.0, 3) * scale
            with self.subTest(tour=turn):
                got, want = self.same('ray_tris', T, o, (aim - o) * rng.uniform(0.2, 3.0), size=1.0)
                if got is not None:
                    hits += 1
                    self.assertEqual(got[1], want[1])
        self.assertGreater(hits, 120)

    def test_rays_on_a_sheet(self):
        """Nappe aux arêtes communes : même t, et un triangle qui porte bien le point touché."""
        rng = np.random.default_rng(3274)
        T = sheet(12, 0.0, 4)
        for turn in range(200):
            o = np.array([rng.uniform(-3.0, 15.0), rng.uniform(-3.0, 15.0), rng.uniform(4.0, 9.0)])
            aim = np.array([rng.uniform(0.5, 11.5), rng.uniform(0.5, 11.5), 0.0])
            d = (aim - o) * 2.0
            with self.subTest(tour=turn):
                got, want = self.same('ray_tris', T, o, d, size=1.0)
                self.assertIsNotNone(got)
                for t, i in (got, want):
                    self.assertLessEqual(M3.dist_point_tris(o + t * d, T[i:i + 1])[0], 1e-9 * 12.0)


class Limites(Base):
    def test_nothing(self):
        """Mêmes cas « rien » : None pour le rayon, (inf, nan, nan) pour les distances, jamais d'exception."""
        nan = np.full((2, 3, 3), np.nan)
        seg = np.array([[[1.0, 1.0, 3.0], [2.0, 2.0, 7.0]]])
        for T in (np.zeros((0, 3, 3)), nan, [], None, 'abc', np.zeros((2, 2))):
            self.assertIsNone(self.same('ray_tris', T, [1.0, 1.0, 5.0], [0.0, 0.0, -1.0])[0])
            self.assertTrue(math.isinf(self.same('dist_point_tris', [1.0, 1.0, 5.0], T)[0][0]))
            self.assertTrue(math.isinf(self.same('dist_segs_tris', seg, T)[0][0]))
            self.assertTrue(math.isinf(self.same('dist_tris_tris', T, FLOOR)[0][0]))
            self.assertTrue(math.isinf(self.same('dist_tris_tris', FLOOR, T)[0][0]))
        for S in (np.zeros((0, 2, 3)), np.full((1, 2, 3), np.inf), None):
            self.assertTrue(math.isinf(self.same('dist_segs_segs', S, seg)[0][0]))
            self.assertTrue(math.isinf(self.same('dist_segs_tris', S, FLOOR)[0][0]))
        for bad in ([np.nan, 0.0, 0.0], [1.0, 2.0], None, [np.inf, 0.0, 0.0]):
            self.assertIsNone(self.same('ray_tris', FLOOR, bad, [0.0, 0.0, -1.0])[0])
            self.assertIsNone(self.same('ray_tris', FLOOR, [1.0, 1.0, 5.0], bad)[0])
            self.assertTrue(math.isinf(self.same('dist_point_tris', bad, FLOOR)[0][0]))
        self.assertIsNone(self.same('ray_tris', FLOOR, [1.0, 1.0, 5.0], [0.0, 0.0, 0.0])[0])
        self.assertIsNone(self.same('ray_tris', FLOOR, [1.0, 1.0, 5.0], [0.0, 0.0, 1.0])[0])     # il s'en éloigne
        self.assertIsNone(self.same('ray_tris', FLOOR, [20.0, 20.0, 5.0], [0.0, 0.0, -1.0])[0])  # à côté

    def test_non_finite_elements_are_skipped(self):
        """Un triangle à coordonnée non finie est ignoré ; l'indice du rayon reste celui du tableau donné."""
        T = np.concatenate([np.full((1, 3, 3), np.nan), FLOOR + [0.0, 0.0, 1.0], FLOOR])
        T[0, 0] = [0.0, 0.0, 9.0]
        got, want = self.same('ray_tris', T, [1.0, 1.0, 5.0], [0.0, 0.0, -1.0])
        self.assertEqual((got, want), ((4.0, 1), (4.0, 1)))
        got, _ = self.same('dist_point_tris', [1.0, 1.0, 5.0], T)
        self.assertAlmostEqual(got[0], 4.0, delta=1e-12)
        S = np.array([[[1.0, 1.0, 3.0], [2.0, 2.0, 7.0]], [[np.nan, 0.0, 0.0], [0.0, 0.0, 0.0]]])
        got, _ = self.same('dist_segs_tris', S, T)
        self.assertAlmostEqual(got[0], 2.0, delta=1e-12)
        got, _ = self.same('dist_tris_tris', T, FLOOR - [0.0, 0.0, 3.0])
        self.assertAlmostEqual(got[0], 3.0, delta=1e-12)

    def test_ray_starting_on_a_triangle(self):
        """Le noyau veut t > 0 : un rayon parti d'un triangle touche le suivant, ou rien (le moteur natif rend t = 0
        pour ce triangle ; le cas revient alors au numpy)."""
        T = np.concatenate([FLOOR, FLOOR - [0.0, 0.0, 4.0]])
        got, want = self.same('ray_tris', T, [1.0, 1.0, 0.0], [0.0, 0.0, -1.0])
        self.assertEqual((got, want), ((4.0, 1), (4.0, 1)))
        self.assertIsNone(self.same('ray_tris', T, [1.0, 1.0, 0.0], [0.0, 0.0, 1.0])[0])
        self.assertIsNone(self.same('ray_tris', FLOOR, [1.0, 1.0, 0.0], [0.0, 0.0, -1.0])[0])

    def test_refused_by_the_engine(self):
        """Rien que des coordonnées au-delà de 1e60 (le moteur natif refuse : « aucun élément valide ») ou un point
        au-delà : le numpy du noyau répond, sans exception."""
        far = FLOOR * 1e61 + [0.0, 0.0, 1e61]
        got, want = self.same('dist_point_tris', [0.0, 0.0, 0.0], far, size=1e61)
        self.assertAlmostEqual(got[0] / 1e61, 1.0, delta=1e-9)
        got, _ = self.same('dist_tris_tris', FLOOR, far, size=1e61)
        self.assertAlmostEqual(got[0] / 1e61, 1.0, delta=1e-9)
        got, _ = self.same('dist_point_tris', [0.0, 0.0, 1e61], FLOOR, size=1e61)
        self.assertAlmostEqual(got[0] / 1e61, 1.0, delta=1e-9)
        got, _ = self.same('ray_tris', FLOOR, [1.0, 1.0, 1e61], [0.0, 0.0, -1e61], size=1.0)
        self.assertAlmostEqual(got[0], 1.0, delta=1e-9)

    def test_degenerate(self):
        """Segment réduit à un point, triangle réduit à un segment ou à un point : mêmes distances."""
        dot = np.array([[[1.0, 2.0, 3.0], [1.0, 2.0, 3.0]]])
        line = np.array([[[0.0, 0.0, 0.0], [4.0, 0.0, 0.0], [8.0, 0.0, 0.0]]])
        spot = np.full((1, 3, 3), 2.0)
        got, _ = self.same('dist_segs_tris', dot, FLOOR)
        self.assertAlmostEqual(got[0], 3.0, delta=1e-12)
        got, _ = self.same('dist_segs_segs', dot, dot + [0.0, 3.0, 4.0])
        self.assertAlmostEqual(got[0], 5.0, delta=1e-12)
        got, _ = self.same('dist_point_tris', [4.0, 3.0, 0.0], line)
        self.assertAlmostEqual(got[0], 3.0, delta=1e-9)
        got, _ = self.same('dist_tris_tris', line + [0.0, 0.0, 5.0], FLOOR)
        self.assertAlmostEqual(got[0], 5.0, delta=1e-9)
        got, _ = self.same('dist_tris_tris', spot + [0.0, 0.0, 5.0], FLOOR)
        self.assertAlmostEqual(got[0], 7.0, delta=1e-9)
        got, _ = self.same('dist_point_tris', [2.0, 2.0, 9.0], spot)
        self.assertAlmostEqual(got[0], 7.0, delta=1e-9)
        self.assertIsNone(self.same('ray_tris', line, [4.0, 0.0, 5.0], [0.0, 0.0, -1.0])[0])


if __name__ == '__main__':
    unittest.main()
