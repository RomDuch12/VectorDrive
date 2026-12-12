"""Round « rnat3d » : maillages 3D dans le moteur natif (`vdpathops`, Rust, module `mesh3d`, d'après SolidCraft) —
lancer de rayon sur des triangles, distances point / segments / triangles — et leur jumeau numpy de
`core/mesh_native.py` (repli). Cas calculés à la main, tirages à graine fixe (moteur natif contre numpy), entrées
limites ; tout passe aussi quand le moteur natif manque (le repli fait alors les deux côtés)."""
import math
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rnat3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.pop('VECTORDRIVE_MESH_PYTHON', None)

import numpy as np  # noqa: E402

from vectordrive.core import mesh_native as MN  # noqa: E402

EPS = 1e-9
FLOOR = [[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 0.0]]


def python_only():
    """Le repli numpy seul : le moteur natif n'offre plus rien."""
    return mock.patch.dict(MN.NATIVE, clear=True)


class native_only:
    """Preuve que le moteur natif a fait le travail : ses fonctions sont comptées et il y a au moins un appel à la
    sortie. Sans moteur natif (poste sans le module), le repli fait le travail et rien n'est exigé."""

    def __init__(self, need=True):
        self.need, self.calls, self.p = need, 0, None

    def __enter__(self):
        def counted(f):
            def g(*a):
                self.calls += 1
                return f(*a)
            return g
        if MN.NATIVE:
            self.p = mock.patch.dict(MN.NATIVE, {n: counted(f) for n, f in MN.NATIVE.items()})
            self.p.start()
        return self

    def __exit__(self, kind, *_):
        if self.p is not None:
            self.p.stop()
            if kind is None and self.need:
                assert self.calls > 0, 'le moteur natif n’a pas été appelé'


def engines():
    return (('natif', native_only), ('numpy', python_only))


def cube(at, size):
    """Cube de côté `size` au coin `at` : 12 triangles."""
    c = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=float)
    f = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6],
         [3, 0, 4], [3, 4, 7]]
    return (np.asarray(at, dtype=float) + c * size)[np.array(f)]


def sheet(n, z, step=1.0, x0=0.0, y0=0.0):
    """Nappe de n × n carreaux (2 n² triangles) à la cote z(x, y)."""
    xs = x0 + step * np.arange(n + 1)
    ys = y0 + step * np.arange(n + 1)
    X, Y = np.meshgrid(xs, ys, indexing='ij')
    P = np.stack([X, Y, z(X, Y)], axis=-1)
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    return np.concatenate([np.stack([a, b, c], axis=-2).reshape(-1, 3, 3),
                           np.stack([a, c, d], axis=-2).reshape(-1, 3, 3)])


def edges_of(T):
    T = np.asarray(T, dtype=float)
    return np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])


def to_tris(p, T):
    """Distance du point p aux triangles T (référence numpy)."""
    return MN._dist_point_tris(np.asarray(p, dtype=float), np.asarray(T, dtype=float))[0]


def to_segs(p, S):
    S = np.asarray(S, dtype=float)
    Q = MN._on_segment(np.broadcast_to(np.asarray(p, dtype=float), (len(S), 3)), S[:, 0], S[:, 1])
    return float(np.sqrt(((Q - p) ** 2).sum(axis=1).min()))


def on_tris(rng, T, n):
    """n points tirés sur les triangles T."""
    T = np.asarray(T, dtype=float)
    k = rng.integers(0, len(T), n)
    u, v = rng.random(n), rng.random(n)
    flip = u + v > 1.0
    u, v = np.where(flip, 1.0 - u, u), np.where(flip, 1.0 - v, v)
    return T[k, 0] + (T[k, 1] - T[k, 0]) * u[:, None] + (T[k, 2] - T[k, 0]) * v[:, None]


def on_segs(rng, S, n):
    S = np.asarray(S, dtype=float)
    k = rng.integers(0, len(S), n)
    return S[k, 0] + (S[k, 1] - S[k, 0]) * rng.random(n)[:, None]


def nearest_of(P, Q):
    """Plus petite distance entre deux nuages de points."""
    return float(np.sqrt(((P[:, None, :] - Q[None, :, :]) ** 2).sum(axis=2).min()))


def moller(T, o, d):
    """Rayon contre triangles par une autre formule (Möller-Trumbore) : (t, i) ou None."""
    T = np.asarray(T, dtype=float)
    e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    h = np.cross(d, e2)
    det = (e1 * h).sum(axis=1)
    with np.errstate(divide='ignore', invalid='ignore'):
        s = o - T[:, 0]
        u = (s * h).sum(axis=1) / det
        q = np.cross(s, e1)
        v = (q @ d) / det
        t = (e2 * q).sum(axis=1) / det
    ok = (np.abs(det) > 1e-12) & (u >= 0) & (v >= 0) & (u + v <= 1) & (t >= 0)
    if not ok.any():
        return None
    t = np.where(ok, t, np.inf)
    return float(t.min()), int(t.argmin())


class Base(unittest.TestCase):
    def near(self, got, want, eps=EPS):
        self.assertEqual(np.shape(got), np.shape(want))
        self.assertLessEqual(float(np.max(np.abs(np.asarray(got, dtype=float) - np.asarray(want, dtype=float)))), eps,
                             (got, want))

    def each(self, body, need=True):
        """`body(nom)` sous chaque moteur, chacun dans son sous-essai (need=False : rien n'arrive au moteur natif,
        l'enveloppe refuse avant)."""
        for name, ctx in engines():
            with self.subTest(moteur=name), (ctx() if need or name != 'natif' else ctx(need=False)):
                body(name)


class TestMoteur(Base):
    @unittest.skipUnless(sys.platform == 'win32', 'le binaire versionné est celui de Windows')
    def test_native_engine_offers_the_five_functions(self):
        from vectordrive import vdpathops
        self.assertGreaterEqual(vdpathops.MESH3D_API, MN.API)
        self.assertTrue(MN.available())
        for n in MN.NAMES:
            self.assertTrue(MN.available(n), n)
            self.assertTrue(callable(getattr(vdpathops, n)), n)
            self.assertTrue(getattr(vdpathops, n).__doc__, n)

    @unittest.skipUnless(sys.platform == 'win32', 'le binaire versionné est celui de Windows')
    def test_earlier_native_functions_still_there(self):
        from vectordrive import vdpathops
        sq = [(0, [0.0, 0.0]), (1, [2.0, 0.0]), (1, [2.0, 2.0]), (1, [0.0, 2.0]), (4, [])]
        sq2 = [(0, [1.0, 1.0]), (1, [3.0, 1.0]), (1, [3.0, 3.0]), (1, [1.0, 3.0]), (4, [])]
        self.assertAlmostEqual(vdpathops.area(sq), 4.0, places=9)
        self.assertAlmostEqual(vdpathops.area(vdpathops.boolean(sq, sq2, 'union')), 7.0, places=6)
        self.assertAlmostEqual(vdpathops.area(vdpathops.boolean(sq, sq2, 'intersect')), 1.0, places=6)
        self.assertGreater(vdpathops.area(vdpathops.offset(sq, 0.5, 'miter')), 8.9)
        self.assertTrue(vdpathops.normalize(sq))
        self.assertTrue(vdpathops.outline_stroke(sq, 0.2))
        self.assertGreaterEqual(vdpathops.STAMP_API, 1)
        H = np.zeros((40, 40))
        vdpathops.stamp_segment(H, 1.0, 2.0, -1.0, 3.0, 2.0, -1.0, 0.5, vdpathops.StampTool(0, 0.5), 0.0, 0.0, 0.1)
        self.assertEqual(float(H.min()), -1.0)
        self.assertTrue(hasattr(vdpathops, 'stamp_many') and hasattr(vdpathops, 'TileMap'))

    def test_native_does_the_work_when_present(self):
        with native_only() as n:
            MN.ray_tris([FLOOR], [1, 1, 5], [0, 0, -1])
            MN.dist_point_tris([1, 1, 3], [FLOOR])
            MN.dist_segs_segs([[[0, 0, 0], [1, 0, 0]]], [[[0, 1, 0], [1, 1, 0]]])
            MN.dist_segs_tris([[[1, 1, 3], [2, 2, 7]]], [FLOOR])
            MN.dist_tris_tris([FLOOR], cube([0, 0, 2], 1.0))
        self.assertEqual(n.calls, 5 if MN.available() else 0)


class TestAnalytique(Base):
    """Valeurs calculées à la main, exactes à 1e-9, par les deux moteurs."""

    def test_ray(self):
        up = [[0.0, 0.0, 2.0], [10.0, 0.0, 2.0], [0.0, 10.0, 2.0]]
        def body(_name):
            self.assertEqual(MN.ray_tris([FLOOR], [1, 1, 5], [0, 0, -1]), (5.0, 0))
            self.assertEqual(MN.ray_tris([FLOOR], [1, 1, 5], [0, 0, -2]), (2.5, 0))       # t en longueurs de d
            self.assertEqual(MN.ray_tris([FLOOR, up], [1, 1, 5], [0, 0, -1]), (3.0, 1))   # le plus proche d'abord
            self.assertEqual(MN.ray_tris([up, FLOOR], [1, 1, -5], [0, 0, 1]), (5.0, 1))   # par-dessous aussi
            self.assertIsNone(MN.ray_tris([FLOOR, up], [1, 1, 5], [0, 0, 1]))             # derrière : rien
            self.assertIsNone(MN.ray_tris([FLOOR], [20, 20, 5], [0, 0, -1]))              # à côté
            self.assertEqual(MN.ray_tris([FLOOR], [1, 1, 0], [0, 0, -1]), (0.0, 0))       # départ sur le triangle
            self.assertEqual(MN.ray_tris([FLOOR, FLOOR], [1, 1, 5], [0, 0, -1]), (5.0, 0))  # égalité : petit indice
            t, i = MN.ray_tris([FLOOR], [0, 0, 10], [1, 1, -5])                           # rayon oblique
            self.near(t, 2.0)
            self.assertEqual(i, 0)
            self.assertIsNone(MN.ray_tris([FLOOR], [-5, 1, 0], [1, 0, 0]))                # rayon dans le plan
            # deux triangles d'un carré : le rayon qui tombe sur la diagonale commune n'est pas perdu
            sq = [[[0, 0, 0], [4, 0, 0], [4, 4, 0]], [[0, 0, 0], [4, 4, 0], [0, 4, 0]]]
            self.assertEqual(MN.ray_tris(sq, [2, 2, 3], [0, 0, -1]), (3.0, 0))
            self.assertEqual(MN.ray_tris(sq, [4, 4, 3], [0, 0, -1]), (3.0, 0))            # sur un sommet
            self.assertEqual(MN.ray_tris(sq, [1, 3, 3], [0, 0, -1]), (3.0, 1))
        self.each(body)

    def test_ray_never_leaks_between_neighbours(self):
        """Rayons obliques visés sur les sommets et les milieux d'arêtes d'une nappe : toujours un triangle touché."""
        T = sheet(6, lambda x, y: 0.2 * np.sin(x) * np.cos(0.7 * y))
        o = np.array([0.3, 0.7, 5.0])
        inner = [p for p in np.concatenate([T.reshape(-1, 3), edges_of(T).mean(axis=1)])
                 if 0.5 < p[0] < 5.5 and 0.5 < p[1] < 5.5]
        self.assertGreater(len(inner), 200)

        def body(_name):
            for p in inner:
                r = MN.ray_tris(T, o, (p - o) * 0.5)
                self.assertIsNotNone(r, p)
                self.near(r[0], 2.0, 1e-9)
                self.assertLessEqual(to_tris(p, T[r[1]:r[1] + 1]), EPS)
        self.each(body)

    def test_thin_triangles(self):
        """Triangle effilé (hauteur 1e-6 fois sa longueur), posé à plat puis tourné dans l'espace : mêmes valeurs à
        1e-9 (les coordonnées barycentriques s'y dégradent : jusqu'à 2e-6 fois la longueur, mesuré)."""
        thin = np.array([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [5.0, 1e-5, 0.0]])
        k = np.array([1.0, 2.0, 3.0]) / math.sqrt(14.0)
        K = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
        rot = np.eye(3) + math.sin(0.7) * K + (1.0 - math.cos(0.7)) * (K @ K)
        side = (35.0 - 2e-5) / math.hypot(5.0, 1e-5)                   # de (2, 7, 0) au côté (0,0)–(5,1e-5)
        cases = (([5.0, 5e-6, 3.0], 3.0, [5.0, 5e-6, 0.0]),            # au-dessus de l'intérieur
                 ([4.0, 2e-6, -7.0], 7.0, [4.0, 2e-6, 0.0]),
                 ([2.0, 7.0, 0.0], side, None),                        # dans le plan, face à un côté long
                 ([5.0, -4.0, 3.0], 5.0, [5.0, 0.0, 0.0]),             # face au grand côté
                 ([13.0, 0.0, 4.0], 5.0, [10.0, 0.0, 0.0]))            # au-delà d'un bout

        def body(_name):
            for M, shift in ((np.eye(3), np.zeros(3)), (rot, np.array([3.0, -2.0, 1.0]))):
                T = thin @ M.T + shift
                for p, d, q in cases:
                    got, gq = MN.dist_point_tris(np.array(p) @ M.T + shift, [T])
                    self.near(got, d)
                    if q is not None:
                        self.near(gq, np.array(q) @ M.T + shift)
                    self.assertLessEqual(to_tris(gq, [T]), EPS)
                # un autre triangle 2 au-dessus, un segment qui le traverse, un rayon qui le touche
                up = np.array([[4.0, -1.0, 2.0], [6.0, -1.0, 2.0], [5.0, 1.0, 2.0]]) @ M.T + shift
                self.near(MN.dist_tris_tris([T], [up])[0], 2.0)
                self.near(MN.dist_tris_tris([up], [T])[0], 2.0)
                seg = np.array([[5.0, 5e-6, -1.0], [5.0, 5e-6, 1.0]]) @ M.T + shift
                d, pa, pb = MN.dist_segs_tris([seg], [T])
                self.near(d, 0.0)
                self.near(pa, np.array([5.0, 5e-6, 0.0]) @ M.T + shift)
                r = MN.ray_tris([T], np.array([5.0, 5e-6, 4.0]) @ M.T + shift, np.array([0.0, 0.0, -2.0]) @ M.T)
                self.assertIsNotNone(r)
                self.near(r[0], 2.0)
        self.each(body)

    def test_point_to_triangles(self):
        def body(_name):
            for p, d, q in (([1, 1, 3], 3.0, [1, 1, 0]),                   # au-dessus de l'intérieur
                            ([-3, -4, 0], 5.0, [0, 0, 0]),                 # sommet
                            ([5, -2, 0], 2.0, [5, 0, 0]),                  # côté
                            ([10, 10, 0], 5.0 * math.sqrt(2.0), [5, 5, 0]),  # hypoténuse
                            ([2, 3, 0], 0.0, [2, 3, 0]),                   # dessus
                            ([12, -1, 2], 3.0, [10, 0, 0])):
                got, gq = MN.dist_point_tris(p, [FLOOR])
                self.near(got, d)
                self.near(gq, q)
                self.assertIsInstance(got, float)
                self.assertEqual((type(gq), gq.shape, gq.dtype), (np.ndarray, (3,), np.float64))
            # le plus proche de plusieurs
            d, q = MN.dist_point_tris([1, 1, 3], [FLOOR, [[0, 0, 2.5], [10, 0, 2.5], [0, 10, 2.5]]])
            self.near(d, 0.5)
            self.near(q, [1, 1, 2.5])
        self.each(body)

    def test_segments_to_segments(self):
        def body(_name):
            cases = (
                ([[0, 0, 0], [4, 0, 0]], [[2, -3, 2], [2, 3, 2]], 2.0, [2, 0, 0], [2, 0, 2]),      # gauches
                ([[0, 0, 0], [2, 2, 0]], [[0, 2, 0], [2, 0, 0]], 0.0, [1, 1, 0], [1, 1, 0]),       # se coupent
                ([[0, 0, 0], [1, 0, 0]], [[3, 0, 0], [5, 0, 0]], 2.0, [1, 0, 0], [3, 0, 0]),       # bout à bout
                ([[0, 0, 0], [0, 0, 0]], [[3, 4, 0], [3, 4, 0]], 5.0, [0, 0, 0], [3, 4, 0]),       # deux points
                ([[0, 0, 0], [0, 0, 0]], [[-5, 0, 2], [5, 0, 2]], 2.0, [0, 0, 0], [0, 0, 2]),      # point et segment
                ([[0, 0, 0], [4, 0, 0]], [[5, 1, 0], [9, 1, 0]], math.sqrt(2.0), [4, 0, 0], [5, 1, 0]))  # parallèles
            for a, b, d, pa, pb in cases:
                got, ga, gb = MN.dist_segs_segs([a], [b])
                self.near(got, d)
                self.near(ga, pa)
                self.near(gb, pb)
                got, ga, gb = MN.dist_segs_segs([b], [a])              # dans l'autre sens
                self.near(got, d)
                self.near(ga, pb)
                self.near(gb, pa)
            # parallèles qui se recouvrent : distance 1, les points l'un en face de l'autre
            d, pa, pb = MN.dist_segs_segs([[[0, 0, 0], [4, 0, 0]]], [[[2, 1, 0], [6, 1, 0]]])
            self.near(d, 1.0)
            self.near(pb - pa, [0, 1, 0])
            # le plus proche de plusieurs, avec les points sur les bons ensembles
            a = [[[0, 0, 0], [1, 0, 0]], [[0, 0, 9], [1, 0, 9]]]
            b = [[[0, 5, 0], [1, 5, 0]], [[0.5, -1, 8.5], [0.5, 1, 8.5]]]
            d, pa, pb = MN.dist_segs_segs(a, b)
            self.near(d, 0.5)
            self.near(pa, [0.5, 0, 9])
            self.near(pb, [0.5, 0, 8.5])
        self.each(body)

    def test_segments_to_triangles(self):
        def body(_name):
            cases = (([[1, 1, 3], [2, 2, 7]], 3.0, [1, 1, 3], [1, 1, 0]),          # un bout au-dessus de l'intérieur
                     ([[2, 2, -1], [2, 2, 1]], 0.0, [2, 2, 0], [2, 2, 0]),         # traverse
                     ([[2, 2, 0], [2, 2, 5]], 0.0, [2, 2, 0], [2, 2, 0]),          # touche par un bout
                     ([[5, -3, 4], [5, 3, 4]], 4.0, None, None),                  # passe au-dessus du bord
                     ([[-2, -1, 0], [12, -1, 0]], 1.0, None, None),               # dans le plan, le long d'un côté
                     ([[-4, -3, 0], [-4, -3, 9]], 5.0, [-4, -3, 0], [0, 0, 0]))   # face à un sommet
            for s, d, pa, pb in cases:
                got, ga, gb = MN.dist_segs_tris([s], [FLOOR])
                self.near(got, d)
                if pa is not None:
                    self.near(ga, pa)
                    self.near(gb, pb)
                self.near(np.linalg.norm(ga - gb), d)
                self.assertLessEqual(to_segs(ga, [s]), EPS)
                self.assertLessEqual(to_tris(gb, [FLOOR]), EPS)
            d, pa, pb = MN.dist_segs_tris([[[1, 1, 0], [3, 2, 0]]], [FLOOR])       # couché dans le triangle
            self.near(d, 0.0)
        self.each(body)

    def test_triangles_to_triangles(self):
        def body(_name):
            # cas de SolidCraft : sommet au-dessus de l'intérieur, deux côtés gauches, traversée
            d, pa, pb = MN.dist_tris_tris([FLOOR], [[[1, 1, 3], [1, 1, 9], [2, 1, 9]]])
            self.near(d, 3.0)
            self.near(pa, [1, 1, 0])
            self.near(pb, [1, 1, 3])
            d, pa, pb = MN.dist_tris_tris([FLOOR], [[[5, -1, 2], [5, -9, 2], [5, -5, 9]]])
            self.near(d, math.sqrt(5.0))
            self.near(pa, [5, 0, 0])
            self.near(pb, [5, -1, 2])
            d, pa, pb = MN.dist_tris_tris([FLOOR], [[[2, 2, -1], [2, 2, 1], [3, 2, 1]]])
            self.assertEqual(d, 0.0)
            self.near(pa, pb, 0.0)
            self.assertLessEqual(to_tris(pa, [FLOOR]), EPS)
            # parallèles l'un au-dessus de l'autre ; dans le même plan et qui se recouvrent ; l'un dans l'autre
            self.near(MN.dist_tris_tris([FLOOR], [[[1, 1, 0.25], [3, 1, 0.25], [1, 3, 0.25]]])[0], 0.25)
            self.near(MN.dist_tris_tris([FLOOR], [[[5, 5, 0], [15, 5, 0], [5, 15, 0]]])[0], 0.0)
            self.near(MN.dist_tris_tris([FLOOR], [[[1, 1, 0], [2, 1, 0], [1, 2, 0]]])[0], 0.0)
            # deux cubes écartés en diagonale : les arêtes verticales en regard, à 5
            a, b = cube([0, 0, 0], 10.0), cube([13, 14, 0], 10.0)
            d, pa, pb = MN.dist_tris_tris(a, b)
            self.near(d, 5.0)
            self.near(pa[:2], [10, 10])
            self.near(pb[:2], [13, 14])
            self.near(pa[2], pb[2])
            d, pb2, pa2 = MN.dist_tris_tris(b, a)
            self.near(d, 5.0)
            self.near(pa2[:2], [10, 10])
            self.near(MN.dist_tris_tris(a, cube([5, 5, 5], 10.0))[0], 0.0)         # cubes qui se pénètrent
            self.near(MN.dist_tris_tris(a, cube([10, 0, 0], 4.0))[0], 0.0)         # face contre face
            self.near(MN.dist_tris_tris(a, cube([2, 2, 12.5], 3.0))[0], 2.5)       # posé au-dessus
            # un petit cube dans un grand, sans contact : la distance entre les peaux
            self.near(MN.dist_tris_tris(a, cube([4, 4, 3], 2.0))[0], 3.0)
            # arêtes d'un cube contre l'autre
            d, pa, pb = MN.dist_segs_tris(edges_of(a), b)
            self.near(d, 5.0)
            d, pa, pb = MN.dist_segs_segs(edges_of(a), edges_of(b))
            self.near(d, 5.0)
        self.each(body)


class TestTirages(Base):
    """Tirages à graine fixe : moteur natif contre numpy (écart ≤ 1e-9), points sur leurs éléments, et aucune
    paire de points tirés sur les deux ensembles n'est plus proche que la distance rendue."""

    def sets(self, rng, kind, n, shift, scale):
        m = 3 if kind == 't' else 2
        c = rng.uniform(-10.0, 10.0, (n, 1, 3))
        return (c + rng.uniform(-2.0, 2.0, (n, m, 3)) + np.array(shift)) * scale

    def check(self, f, A, B, ka, kb, rng, scale):
        with native_only():
            d1, a1, b1 = f(A, B)
        with python_only():
            d2, a2, b2 = f(A, B)
        eps = EPS * max(1.0, scale)
        self.assertLessEqual(abs(d1 - d2), eps)
        for d, pa, pb in ((d1, a1, b1), (d2, a2, b2)):
            self.assertLessEqual(abs(float(np.linalg.norm(pa - pb)) - d), eps)
            self.assertLessEqual((to_tris if ka == 't' else to_segs)(pa, A), eps)
            self.assertLessEqual((to_tris if kb == 't' else to_segs)(pb, B), eps)
        P = (on_tris if ka == 't' else on_segs)(rng, A, 300)
        Q = (on_tris if kb == 't' else on_segs)(rng, B, 300)
        self.assertGreaterEqual(nearest_of(P, Q), d1 - eps)
        return d1

    def run_kind(self, f, ka, kb, seed):
        rng = np.random.default_rng(seed)
        apart = 0
        for k in range(60):
            n, m = int(rng.integers(1, 40)), int(rng.integers(1, 40))
            shift = (0, 0, 0) if k % 3 == 0 else (rng.uniform(8, 30), rng.uniform(-5, 5), rng.uniform(-5, 5))
            scale = (1.0, 100.0, 0.01)[k % 3]
            A = self.sets(rng, ka, n, (0, 0, 0), scale)
            B = self.sets(rng, kb, m, shift, scale)
            apart += self.check(f, A, B, ka, kb, rng, scale) > 0.0
        self.assertGreater(apart, 20)                                   # des cas écartés et des cas qui se coupent

    def test_segments_segments(self):
        self.run_kind(MN.dist_segs_segs, 's', 's', 11)

    def test_segments_triangles(self):
        self.run_kind(MN.dist_segs_tris, 's', 't', 12)

    def test_triangles_triangles(self):
        self.run_kind(MN.dist_tris_tris, 't', 't', 13)

    def test_point_triangles(self):
        rng = np.random.default_rng(14)
        for k in range(80):
            T = self.sets(rng, 't', int(rng.integers(1, 60)), (0, 0, 0), 1.0)
            p = rng.uniform(-14.0, 14.0, 3)
            with native_only():
                d1, q1 = MN.dist_point_tris(p, T)
            with python_only():
                d2, q2 = MN.dist_point_tris(p, T)
            self.assertLessEqual(abs(d1 - d2), EPS)
            self.near(q1, q2)
            self.assertLessEqual(to_tris(q1, T), EPS)
            self.assertLessEqual(abs(float(np.linalg.norm(q1 - p)) - d1), EPS)
            self.assertGreaterEqual(nearest_of(p[None, :], on_tris(rng, T, 400)), d1 - EPS)

    def test_rays(self):
        rng = np.random.default_rng(15)
        hits = 0
        for k in range(120):
            T = self.sets(rng, 't', int(rng.integers(1, 200)), (0, 0, 0), 1.0)
            o = rng.uniform(-14.0, 14.0, 3)
            d = rng.normal(size=3) * rng.uniform(0.2, 5.0)
            if k % 2:                                                   # une fois sur deux, visé sur un triangle
                d = (on_tris(rng, T, 1)[0] - o) * rng.uniform(0.2, 5.0)
            with native_only():
                r1 = MN.ray_tris(T, o, d)
            with python_only():
                r2 = MN.ray_tris(T, o, d)
            ref = moller(T, o, d)
            self.assertEqual(r1 is None, ref is None)
            self.assertEqual(r2 is None, ref is None)
            if r1 is not None:
                hits += 1
                self.assertEqual(r1[1], r2[1])
                self.assertEqual(r1[1], ref[1])
                self.assertLessEqual(abs(r1[0] - r2[0]), EPS)
                self.assertLessEqual(abs(r1[0] - ref[0]), EPS)
                self.assertLessEqual(to_tris(o + r1[0] * d, T[r1[1]:r1[1] + 1]), EPS)
        self.assertGreater(hits, 30)

    def test_large_sets_shared_between_cores(self):
        """Deux nappes bosselées de 5 000 triangles (au-delà du seuil de partage entre les cœurs) : même distance
        que numpy, et toujours les mêmes points d'un appel à l'autre."""
        A = sheet(50, lambda x, y: 0.3 * np.sin(0.7 * x) * np.cos(0.5 * y))
        B = sheet(50, lambda x, y: 2.0 + 0.3 * np.cos(0.6 * x + 1.0) * np.sin(0.8 * y), x0=0.37, y0=-0.21)
        with python_only():
            ref = MN.dist_tris_tris(A, B)
        with native_only():
            got = [MN.dist_tris_tris(A, B) for _ in range(4)]
        for d, pa, pb in got:
            self.assertLessEqual(abs(d - ref[0]), EPS)
            self.assertLessEqual(to_tris(pa, A), EPS)
            self.assertLessEqual(to_tris(pb, B), EPS)
            self.near(pa, got[0][1], 0.0)
            self.near(pb, got[0][2], 0.0)
        self.assertGreater(ref[0], 1.0)
        S = edges_of(A)[::3]
        with python_only():
            ref = MN.dist_segs_tris(S, B)
        with native_only():
            got = MN.dist_segs_tris(S, B)
        self.assertLessEqual(abs(got[0] - ref[0]), EPS)
        with python_only():
            ref = MN.dist_segs_segs(S, edges_of(B)[::2])
        with native_only():
            got = MN.dist_segs_segs(S, edges_of(B)[::2])
        self.assertLessEqual(abs(got[0] - ref[0]), EPS)

    def test_flat_parallel_sheets_many_equal_pairs(self):
        """Deux nappes planes parallèles : toutes les paires en regard sont à la même distance ; elle est exacte,
        et le résultat du moteur natif ne dépend pas de l'ordre de ses fils."""
        A = sheet(48, lambda x, y: 0.0 * x)
        B = sheet(48, lambda x, y: 0.0 * x + 1.75, x0=0.25, y0=0.5)
        C = sheet(48, lambda x, y: 0.05 * (x - 20.0))                   # une nappe qui traverse la première

        def body(name):
            got = [MN.dist_tris_tris(A, B) for _ in range(3 if name == 'natif' else 1)]
            for d, pa, pb in got:
                self.assertEqual(d, 1.75)
                self.near(pb - pa, [0, 0, 1.75], 1e-12)
                self.near(pa, got[0][1], 0.0)
            d, pa, pb = MN.dist_tris_tris(A, C)
            self.assertEqual(d, 0.0)
            self.near(pa, pb, 0.0)
            self.assertLessEqual(to_tris(pa, A), EPS)
            self.assertLessEqual(to_tris(pa, C), EPS)
        self.each(body)


class TestLimites(Base):
    def test_empty_sets(self):
        T0, S0 = np.zeros((0, 3, 3)), np.zeros((0, 2, 3))
        def body(_name):
            self.assertIsNone(MN.ray_tris(T0, [0, 0, 1], [0, 0, -1]))
            for f, a, b in ((MN.dist_point_tris, [0, 0, 0], T0), (MN.dist_segs_segs, S0, [[[0, 0, 0], [1, 0, 0]]]),
                            (MN.dist_segs_segs, [[[0, 0, 0], [1, 0, 0]]], S0), (MN.dist_segs_tris, S0, [FLOOR]),
                            (MN.dist_segs_tris, [[[0, 0, 0], [1, 0, 0]]], T0), (MN.dist_tris_tris, T0, [FLOOR]),
                            (MN.dist_tris_tris, [FLOOR], T0), (MN.dist_tris_tris, T0, T0)):
                with self.assertRaises(ValueError):
                    f(a, b)
        self.each(body)

    def test_wrong_shapes(self):
        seg = [[[0, 0, 0], [1, 0, 0]]]
        def body(_name):
            for bad in (FLOOR, [[FLOOR]], np.zeros((2, 3, 2)), np.zeros((2, 2, 3)), np.zeros(9), 'abc', None, [[1, 2]]):
                with self.assertRaises(ValueError):
                    MN.ray_tris(bad, [0, 0, 1], [0, 0, -1])
                with self.assertRaises(ValueError):
                    MN.dist_point_tris([0, 0, 0], bad)
                with self.assertRaises(ValueError):
                    MN.dist_tris_tris(bad, [FLOOR])
                with self.assertRaises(ValueError):
                    MN.dist_tris_tris([FLOOR], bad)
                with self.assertRaises(ValueError):
                    MN.dist_segs_tris(seg, bad)
            for bad in (FLOOR, np.zeros((2, 3, 3)), np.zeros((2, 2, 2)), np.zeros(6), [0, 0, 0]):
                with self.assertRaises(ValueError):
                    MN.dist_segs_segs(bad, seg)
                with self.assertRaises(ValueError):
                    MN.dist_segs_segs(seg, bad)
                with self.assertRaises(ValueError):
                    MN.dist_segs_tris(bad, [FLOOR])
            for bad in ([0, 0], [0, 0, 0, 0], [[0, 0, 0]], 3.0, 'abc', None):
                with self.assertRaises(ValueError):
                    MN.dist_point_tris(bad, [FLOOR])
                with self.assertRaises(ValueError):
                    MN.ray_tris([FLOOR], bad, [0, 0, -1])
                with self.assertRaises(ValueError):
                    MN.ray_tris([FLOOR], [0, 0, 1], bad)
        self.each(body, need=False)

    def test_not_finite(self):
        nan, inf = float('nan'), float('inf')
        bad_t = [[0.0, 0.0, 1.0], [nan, 0.0, 1.0], [0.0, 10.0, 1.0]]
        far_t = [[0.0, 0.0, 1.0], [1e61, 0.0, 1.0], [0.0, 10.0, 1.0]]
        bad_s = [[1.0, 1.0, 1.0], [inf, 1.0, 1.0]]
        def body(_name):
            # un élément non fini (ou démesuré) est ignoré : le reste répond, l'indice reste celui du tableau reçu
            for bt in (bad_t, far_t):
                self.assertEqual(MN.ray_tris([bt, FLOOR], [1, 1, 5], [0, 0, -1]), (5.0, 1))
                self.near(MN.dist_point_tris([1, 1, 3], [bt, FLOOR])[0], 3.0)
                self.near(MN.dist_tris_tris([bt, FLOOR], [bt, [[1, 1, 3], [1, 1, 9], [2, 1, 9]]])[0], 3.0)
                self.assertIsNone(MN.ray_tris([bt], [1, 1, 5], [0, 0, -1]))
                with self.assertRaises(ValueError):
                    MN.dist_point_tris([1, 1, 3], [bt, bt])
                with self.assertRaises(ValueError):
                    MN.dist_tris_tris([FLOOR], [bt])
                with self.assertRaises(ValueError):
                    MN.dist_segs_tris([[[1, 1, 3], [2, 2, 7]]], [bt])
            self.near(MN.dist_segs_tris([bad_s, [[1, 1, 3], [2, 2, 7]]], [FLOOR])[0], 3.0)
            self.near(MN.dist_segs_segs([bad_s, [[0, 0, 0], [1, 0, 0]]], [[[0, 2, 0], [1, 2, 0]], bad_s])[0], 2.0)
            with self.assertRaises(ValueError):
                MN.dist_segs_segs([bad_s], [[[0, 2, 0], [1, 2, 0]]])
            # point ou rayon non fini, direction nulle : erreur
            for v in ([nan, 0, 0], [0, inf, 0], [0, 0, -inf], [1e61, 0, 0]):
                with self.assertRaises(ValueError):
                    MN.dist_point_tris(v, [FLOOR])
                with self.assertRaises(ValueError):
                    MN.ray_tris([FLOOR], v, [0, 0, -1])
                with self.assertRaises(ValueError):
                    MN.ray_tris([FLOOR], [1, 1, 5], v)
            with self.assertRaises(ValueError):
                MN.ray_tris([FLOOR], [1, 1, 5], [0, 0, 0])
        self.each(body)

    def test_flat_triangles(self):
        line = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [3.0, 0.0, 0.0]]      # sommets alignés : le segment 0–3
        line2 = [[1.0, 0.0, 0.0], [0.0, 0.0, 0.0], [3.0, 0.0, 0.0]]
        dot = [[2.0, 2.0, 2.0]] * 3                                     # sommets confondus : un point
        skew = [[0.0, 0.0, 0.0], [1.0, 2.0, 3.0], [2.0, 4.0, 6.0 + 1e-14]]   # presque aligné, hors des axes
        def body(_name):
            for t in (line, line2):
                d, q = MN.dist_point_tris([2, 1, 0], [t])
                self.near(d, 1.0)
                self.near(q, [2, 0, 0])
                self.near(MN.dist_point_tris([5, 0, 0], [t])[0], 2.0)
                self.near(MN.dist_point_tris([-1, 0, 0], [t])[0], 1.0)
                self.assertIsNone(MN.ray_tris([t], [2, 0, 5], [0, 0, -1]))        # un rayon ne le touche jamais
                self.assertEqual(MN.ray_tris([t, FLOOR], [2, 0, 5], [0, 0, -1]), (5.0, 1))
                d, pa, pb = MN.dist_tris_tris([t], [[[0, -5, 2], [9, -5, 2], [0, 5, 2]]])
                self.near(d, 2.0)
                self.near(pb - pa, [0, 0, 2])
                self.near(MN.dist_tris_tris([[[2, -1, -1], [2, 1, -1], [2, 0, 1]]], [t])[0], 0.0)   # il le traverse
                self.near(MN.dist_segs_tris([[[2, -4, 1], [2, 4, 1]]], [t])[0], 1.0)
                self.near(MN.dist_tris_tris([t], [t])[0], 0.0)
            d, q = MN.dist_point_tris([2, 2, 7], [dot])
            self.near(d, 5.0)
            self.near(q, [2, 2, 2])
            self.near(MN.dist_tris_tris([dot], [FLOOR])[0], 2.0)
            self.near(MN.dist_tris_tris([dot], [dot])[0], 0.0)
            self.near(MN.dist_segs_tris([[[2, 2, 4], [2, 9, 4]]], [dot])[0], 2.0)
            self.assertIsNone(MN.ray_tris([dot], [2, 2, 5], [0, 0, -1]))
            d, q = MN.dist_point_tris([1, 2, 3], [skew])
            self.near(d, 0.0, 1e-9)
            d, q = MN.dist_point_tris([4, 8, 12], [skew])                         # au-delà du bout
            self.near(d, math.sqrt(4 + 16 + 36), 1e-9)
        self.each(body)

    def test_any_numbers_numpy_reads(self):
        """Listes, entiers, float32, vues non contiguës : tout est lu ; les sorties sont des float et des tableaux."""
        T = np.asarray([FLOOR, [[0, 0, 2], [10, 0, 2], [0, 10, 2]]], dtype=np.float32)
        wide = np.zeros((2, 3, 6))
        wide[:, :, ::2] = T
        def body(_name):
            for tris in (T, T.tolist(), T.astype(int), wide[:, :, ::2], np.asfortranarray(T.astype(float))):
                self.assertEqual(MN.ray_tris(tris, (1, 1, 5), np.array([0, 0, -1])), (3.0, 1))
                d, q = MN.dist_point_tris((1, 1, 5), tris)
                self.assertEqual((d, q.tolist()), (3.0, [1.0, 1.0, 2.0]))
                d, pa, pb = MN.dist_tris_tris(tris, tris[::-1])
                self.assertEqual(d, 0.0)
                self.assertEqual((type(d), pa.shape, pb.shape, pa.dtype), (float, (3,), (3,), np.float64))
            r = MN.ray_tris(T, [1, 1, 5], [0, 0, -1])
            self.assertEqual((type(r[0]), type(r[1])), (float, int))
        self.each(body)

    @unittest.skipUnless(MN.available(), 'moteur natif absent')
    def test_native_called_directly(self):
        """Le module natif appelé sans l'enveloppe : erreurs Python ordinaires, jamais de panique."""
        from vectordrive import vdpathops as V
        T = np.asarray([FLOOR], dtype=float)
        o, d = np.array([1.0, 1.0, 5.0]), np.array([0.0, 0.0, -1.0])
        self.assertEqual(V.ray_tris(T, o, d), (5.0, 0))
        self.assertEqual(V.dist_point_tris(o, T), (5.0, (1.0, 1.0, 0.0)))
        swapped = T.astype('>f8' if sys.byteorder == 'little' else '<f8')       # l'autre ordre des octets : refusé
        for bad in (T.tolist(), T.astype(np.float32), T.astype(int), np.zeros((1, 3, 6))[:, :, ::2], T[0], 'abc', None,
                    np.zeros((2, 2, 3)), swapped):
            with self.assertRaises(ValueError):
                V.ray_tris(bad, o, d)
            with self.assertRaises(ValueError):
                V.dist_point_tris(o, bad)
            with self.assertRaises(ValueError):
                V.dist_tris_tris(bad, T)
            with self.assertRaises(ValueError):
                V.dist_segs_tris(np.zeros((1, 2, 3)), bad)
        for bad in ([1.0, 1.0, 5.0], np.zeros(2), np.zeros((1, 3)), np.array([np.nan, 0.0, 0.0]),
                    np.zeros(3, dtype=int)):
            with self.assertRaises(ValueError):
                V.ray_tris(T, bad, d)
            with self.assertRaises(ValueError):
                V.dist_point_tris(bad, T)
        with self.assertRaises(ValueError):
            V.ray_tris(T, o, np.zeros(3))
        with self.assertRaises(ValueError):
            V.dist_segs_segs(np.zeros((0, 2, 3)), np.zeros((1, 2, 3)))
        with self.assertRaises(ValueError):
            V.dist_tris_tris(np.full((2, 3, 3), np.nan), T)
        self.assertIsNone(V.ray_tris(np.zeros((0, 3, 3)), o, d))
        ro = np.asarray([FLOOR], dtype=float)
        ro.setflags(write=False)                                       # tableau en lecture seule : lu quand même
        self.assertEqual(V.ray_tris(ro, o, d), (5.0, 0))


class TestRepli(Base):
    def test_fallback_alone(self):
        with python_only():
            self.assertFalse(MN.available())
            for n in MN.NAMES:
                self.assertFalse(MN.available(n))
            self.assertEqual(MN.ray_tris([FLOOR], [1, 1, 5], [0, 0, -1]), (5.0, 0))
            self.near(MN.dist_point_tris([1, 1, 3], [FLOOR])[0], 3.0)
            self.near(MN.dist_segs_segs([[[0, 0, 0], [4, 0, 0]]], [[[2, -3, 2], [2, 3, 2]]])[0], 2.0)
            self.near(MN.dist_segs_tris([[[1, 1, 3], [2, 2, 7]]], [FLOOR])[0], 3.0)
            self.near(MN.dist_tris_tris(cube([0, 0, 0], 10.0), cube([13, 14, 0], 10.0))[0], 5.0)

    def test_fallback_near_contact(self):
        """Repli seul : deux éléments presque en contact loin de l'origine (x ≈ 100, écart de 1e-13 à 1e-7 fois la
        coordonnée), seuls puis parmi 40 éléments lointains de chaque côté. Le bout d'un segment, recalculé à un
        arrondi près, donne une distance sous l'écart des boîtes : le repli écartait alors toutes les paires, celle
        de sa borne de départ comprise, et levait « aucun élément valide »."""
        rng = np.random.default_rng(1212)

        def unit():
            v = rng.normal(size=3)
            return v / np.linalg.norm(v)

        def element(m, tip, away):
            """m sommets : `tip`, et les autres du côté `away` (à 45° au plus), `tip` à une place tirée."""
            E = np.array([tip + away * rng.uniform(1.0, 3.0) + np.cross(away, unit()) * rng.uniform(0.0, 1.0)
                          for _ in range(m)])
            E[rng.integers(0, m)] = tip
            return E

        def far(m, n, c, side):
            return c + [0.0, side, 0.0] + rng.uniform(-40.0, 40.0, (n, 1, 3)) + rng.uniform(-1.0, 1.0, (n, m, 3))

        cases = ((MN.dist_segs_segs, 2, 2), (MN.dist_segs_tris, 2, 3), (MN.dist_tris_tris, 3, 3))
        for f, ma, mb in cases:
            for crowd in (0, 40):
                for turn in range(150):
                    c = np.array([100.0, 0.0, 0.0]) + rng.uniform(-1.0, 1.0, 3) * [1.0, 5.0, 5.0]
                    u = unit()
                    tip = c + u * (100.0 * 10.0 ** rng.uniform(-13.0, -7.0))
                    A, B = far(ma, crowd, c, 200.0), far(mb, crowd, c, -200.0)
                    ia, ib = int(rng.integers(0, crowd + 1)), int(rng.integers(0, crowd + 1))
                    A = np.insert(A, ia, element(ma, c, -u), axis=0)
                    B = np.insert(B, ib, element(mb, tip, u), axis=0)
                    want = float(np.linalg.norm(tip - c))              # entre les deux sommets en regard
                    with self.subTest(f=f.__name__, autres=crowd, tour=turn):
                        with python_only():
                            d, pa, pb = f(A, B)
                        self.assertLessEqual(abs(d - want), 1e-12)
                        self.near(pa, c, 1e-12)
                        self.near(pb, tip, 1e-12)
                        self.assertLessEqual(abs(f(A, B)[0] - want), 1e-12)      # le moteur du poste aussi

    def test_engine_choice(self):
        def f(*_a):
            return (7.0, 0)
        self.assertEqual(MN._load(None), {})                                        # pas de module
        self.assertEqual(MN._load(types.SimpleNamespace(ray_tris=f)), {})           # module d'avant ces fonctions
        self.assertEqual(MN._load(types.SimpleNamespace(MESH3D_API=0, ray_tris=f)), {})
        part = MN._load(types.SimpleNamespace(MESH3D_API=MN.API, ray_tris=f, dist_point_tris=None))
        self.assertEqual(part, {'ray_tris': f})                                     # il n'offre qu'une fonction
        full = types.SimpleNamespace(MESH3D_API=MN.API, **{n: f for n in MN.NAMES})
        self.assertEqual(sorted(MN._load(full)), sorted(MN.NAMES))
        with mock.patch.object(MN, 'FORCE_PYTHON', True):                           # VECTORDRIVE_MESH_PYTHON=1
            self.assertEqual(MN._load(full), {})
        with mock.patch.dict(MN.NATIVE, part, clear=True):
            self.assertFalse(MN.available())
            self.assertTrue(MN.available('ray_tris'))
            self.assertFalse(MN.available('dist_point_tris'))
            self.assertEqual(MN.ray_tris([FLOOR], [1, 1, 5], [0, 0, -1]), (7.0, 0))   # la fonction offerte est prise
            self.near(MN.dist_point_tris([1, 1, 3], [FLOOR])[0], 3.0)               # les autres : numpy
            self.near(MN.dist_tris_tris([FLOOR], cube([0, 0, 2], 1.0))[0], 2.0)

    def test_one_function_masked(self):
        """Chaque fonction masquée à son tour dans le moteur natif : le repli la remplace, mêmes réponses."""
        A, B = cube([0, 0, 0], 10.0), cube([13, 14, 0], 10.0)
        calls = (('ray_tris', lambda: MN.ray_tris(A, [5, 5, 30], [0, 0, -1])),
                 ('dist_point_tris', lambda: MN.dist_point_tris([5, 5, 13], A)[0]),
                 ('dist_segs_segs', lambda: MN.dist_segs_segs(edges_of(A), edges_of(B))[0]),
                 ('dist_segs_tris', lambda: MN.dist_segs_tris(edges_of(A), B)[0]),
                 ('dist_tris_tris', lambda: MN.dist_tris_tris(A, B)[0]))
        want = ((20.0, 2), 3.0, 5.0, 5.0, 5.0)
        for (name, call), w in zip(calls, want):
            keep = {n: f for n, f in MN.NATIVE.items() if n != name}
            with mock.patch.dict(MN.NATIVE, keep, clear=True):
                self.assertFalse(MN.available(name))
                got = call()
            if name == 'ray_tris':
                self.assertEqual(got, w)
            else:
                self.near(got, w)


if __name__ == '__main__':
    unittest.main()
