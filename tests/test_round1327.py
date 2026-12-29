"""Round rmes3d (demande du 12/12) : « Permettre en 3d de mesurer distances entre points de controle, lignes, courbes
et faces (selectionnables à la souris) » — noyau pur `core/measure3d.py`, mode de la vue 3D, commande."""
import inspect
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmes3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : la vue 3D ne mesurait qu’entre deux sommets de trajectoire ou d’arête'


def M():
    from vectordrive.core import measure3d
    return measure3d


def square(z=0.0, x0=0.0, y0=0.0, side=1.0, n=1):
    """Un carré horizontal à la cote z, en 2·n² triangles (n, 3, 3)."""
    out = []
    s = side / n
    for i in range(n):
        for j in range(n):
            a = (x0 + i * s, y0 + j * s, z)
            b = (x0 + (i + 1) * s, y0 + j * s, z)
            c = (x0 + (i + 1) * s, y0 + (j + 1) * s, z)
            d = (x0 + i * s, y0 + (j + 1) * s, z)
            out += [(a, b, c), (a, c, d)]
    return np.array(out, dtype=np.float64)


def grid(n, z=0.0, x0=0.0, y0=0.0, side=1.0, bump=0.0):
    """Une nappe de 2·n² triangles, vectorisée (n grand) ; `bump` : bosse en cosinus, sommet au centre."""
    u = np.linspace(0.0, side, n + 1)
    X, Y = np.meshgrid(x0 + u, y0 + u, indexing='ij')
    r2 = (X - x0 - side / 2) ** 2 + (Y - y0 - side / 2) ** 2
    Z = z + bump * np.cos(np.sqrt(r2) * (math.pi / side))
    P = np.stack([X, Y, Z], axis=-1)
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    return np.ascontiguousarray(np.concatenate([np.stack([a, b, c], axis=2).reshape(-1, 3, 3),
                                                np.stack([a, c, d], axis=2).reshape(-1, 3, 3)]))


def box(x0, y0, z0, x1, y1, z1):
    """Un pavé : (triangles (12, 3, 3), face de chacun, arêtes (12, 2, 3))."""
    v = np.array([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                  (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], dtype=np.float64)
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    tris, face = [], []
    for f, (a, b, c, d) in enumerate(quads):
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
        face += [f, f]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
    return np.array(tris), np.array(face), np.array([(v[a], v[b]) for a, b in edges])


class Pairs(unittest.TestCase):
    """Toutes les paires de natures, sur des cas analytiques, à 1e-9."""

    def near(self, a, b):
        self.assertTrue(np.allclose(np.asarray(a, dtype=float), np.asarray(b, dtype=float), rtol=0, atol=1e-9), (a, b))

    def check(self, m, d, pa=None, pb=None):
        self.assertTrue(m.ok)
        self.assertAlmostEqual(m.distance, d, delta=1e-9)
        if pa is not None:
            self.near(m.pa, pa)
        if pb is not None:
            self.near(m.pb, pb)
        self.near((m.dx, m.dy, m.dz), np.asarray(m.pb) - np.asarray(m.pa))
        self.assertAlmostEqual(math.sqrt(m.dx ** 2 + m.dy ** 2 + m.dz ** 2), m.distance, delta=1e-9)

    def test_point_point(self):
        m = M().distance(M().point((1, 2, 3)), M().point((4, 6, 15)))
        self.check(m, 13.0, (1, 2, 3), (4, 6, 15))
        self.near((m.dx, m.dy, m.dz), (3, 4, 12))
        self.assertIsNone(m.angle)
        self.assertIsNone(m.parallel)

    def test_point_line(self):
        L = M().line((0, 0, 0), (10, 0, 0))
        self.check(M().distance(M().point((1, 2, 3)), L), math.sqrt(13), (1, 2, 3), (1, 0, 0))
        self.check(M().distance(L, M().point((12, 0, 5))), math.sqrt(29), (10, 0, 0), (12, 0, 5))   # au-delà du bout

    def test_point_curve(self):
        C = M().curve([(0, 0, 0), (4, 0, 0), (4, 3, 0), (4, 3, 5)])
        self.assertEqual(C.kind, 'courbe')
        self.check(M().distance(M().point((5, 1, 0)), C), 1.0, (5, 1, 0), (4, 1, 0))
        self.check(M().distance(M().point((4, 5, 7)), C), math.sqrt(8), (4, 5, 7), (4, 3, 5))
        self.assertAlmostEqual(C.length(), 12.0, delta=1e-12)

    def test_point_face(self):
        F = M().face(square())
        self.check(M().distance(M().point((0.25, 0.5, 2)), F), 2.0, (0.25, 0.5, 2), (0.25, 0.5, 0))   # dedans
        self.check(M().distance(M().point((2, 2, 0)), F), math.sqrt(2), (2, 2, 0), (1, 1, 0))          # un coin
        self.check(M().distance(F, M().point((0.5, -3, 4)), ), 5.0, (0.5, 0, 0), (0.5, -3, 4))         # un côté
        self.assertAlmostEqual(F.area(), 1.0, delta=1e-12)

    def test_line_line(self):
        a = M().line((0, 0, 0), (1, 0, 0))
        m = M().distance(a, M().line((0.5, -1, 3), (0.5, 1, 3)))                       # gauches, perpendiculaires
        self.check(m, 3.0, (0.5, 0, 0), (0.5, 0, 3))
        self.assertAlmostEqual(m.angle, 90.0, delta=1e-9)
        self.assertFalse(m.parallel)
        self.assertIsNone(m.gap)
        m = M().distance(a, M().line((5, 3, 4), (7, 3, 4)))                            # parallèles, décalées
        self.check(m, math.sqrt(41), (1, 0, 0), (5, 3, 4))
        self.assertAlmostEqual(m.angle, 0.0, delta=1e-9)
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 5.0, delta=1e-9)                                  # entre les deux droites
        m = M().distance(a, M().line((0, 0, 0), (1, 1, 0)))                            # 45°, un bout commun
        self.check(m, 0.0, (0, 0, 0), (0, 0, 0))
        self.assertAlmostEqual(m.angle, 45.0, delta=1e-9)
        m = M().distance(a, M().line((2, 5, 0), (-1, 5, 0)))                           # sens contraires : parallèles
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 5.0, delta=1e-9)
        self.check(m, 5.0)

    def test_line_curve_and_curve_curve(self):
        C = M().curve([(0, 0, 2), (4, 0, 2), (4, 3, 2), (4, 3, 5)])
        m = M().distance(M().line((2, -1, 0), (2, 5, 0)), C)
        self.check(m, 2.0, (2, 0, 0), (2, 0, 2))
        self.assertIsNone(m.angle)                                                     # une courbe : pas d'angle
        D = M().curve([(10, 3, 9), (6, 3, 9), (6, 3, 7), (6, 10, 7)])
        self.check(M().distance(C, D), math.sqrt(8), (4, 3, 5), (6, 3, 7))
        self.check(M().distance(D, C), math.sqrt(8), (6, 3, 7), (4, 3, 5))             # dans l'autre sens : pareil
        X = M().curve([(1, -1, 2), (1, 1, 2), (1, 1, 8)])                              # qui croise C
        self.check(M().distance(C, X), 0.0, (1, 0, 2), (1, 0, 2))

    def test_line_face_and_curve_face(self):
        F = M().face(square(n=2))
        m = M().distance(M().line((-1, 0.5, 1), (2, 0.5, 1)), F)                       # parallèle, au-dessus
        self.check(m, 1.0)
        self.assertAlmostEqual(m.angle, 0.0, delta=1e-9)
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 1.0, delta=1e-9)
        m = M().distance(M().line((0.3, 0.6, -1), (0.3, 0.6, 2)), F)                   # traverse : 0, au point percé
        self.check(m, 0.0, (0.3, 0.6, 0), (0.3, 0.6, 0))
        self.assertAlmostEqual(m.angle, 90.0, delta=1e-9)
        self.assertFalse(m.parallel)
        h = math.tan(math.radians(30.0))
        m = M().distance(F, M().line((2, 0.5, 1), (3, 0.5, 1 + h)))                    # 30° sur le plan, à côté
        self.check(m, math.sqrt(2), (1, 0.5, 0), (2, 0.5, 1))
        self.assertAlmostEqual(m.angle, 30.0, delta=1e-9)
        C = M().curve([(0.5, 0.5, 3), (0.5, 0.5, 0.25), (5, 0.5, 0.25)])
        self.check(M().distance(C, F), 0.25, None, None)
        self.assertAlmostEqual(M().distance(C, F).pb[2], 0.0, delta=1e-12)
        self.check(M().distance(F, M().curve([(3, 0, 4), (3, -1, 4), (9, -1, 4)])), math.sqrt(20), (1, 0, 0), (3, 0, 4))

    def test_face_face(self):
        A = M().face(square(n=3))
        m = M().distance(A, M().face(square(z=2.5, n=2)))                              # parallèles, en regard
        self.check(m, 2.5)
        self.assertAlmostEqual(m.angle, 0.0, delta=1e-9)
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 2.5, delta=1e-9)
        m = M().distance(A, M().face(square(z=4.0, x0=4.0, y0=1.0)))                   # parallèles, décalées
        self.check(m, 5.0, (1, 1, 0), (4, 1, 4))
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 4.0, delta=1e-9)                                  # entre les deux plans
        wall = np.array([[(3, 0, 0), (3, 1, 0), (3, 1, 2)], [(3, 0, 0), (3, 1, 2), (3, 0, 2)]], dtype=float)
        m = M().distance(A, M().face(wall))                                            # perpendiculaires
        self.check(m, 2.0)
        self.assertAlmostEqual(m.angle, 90.0, delta=1e-9)
        self.assertFalse(m.parallel)
        cut = np.array([[(0.5, 0.5, -1), (0.5, 0.6, 1), (0.6, 0.5, 1)]], dtype=float)  # traverse A
        self.check(M().distance(A, M().face(cut)), 0.0)
        tilt = np.array([[(0, 0, 1), (1, 0, 1), (1, 1, 2)], [(0, 0, 1), (1, 1, 2), (0, 1, 2)]], dtype=float)
        m = M().distance(A, M().face(tilt))                                            # 45° entre les plans
        self.check(m, 1.0)
        self.assertAlmostEqual(m.angle, 45.0, delta=1e-9)
        bent = np.array([[(0, 0, 3), (1, 0, 3), (1, 1, 3)], [(0, 0, 3), (1, 1, 3), (0, 1, 4)]], dtype=float)
        m = M().distance(A, M().face(bent))                                            # pas plane : pas d'angle
        self.check(m, 3.0)
        self.assertIsNone(M().face(bent).plane())
        self.assertIsNone(m.angle)

    def test_nan_empty_and_same(self):
        p, L, F = M().point((1, 2, 3)), M().line((0, 0, 0), (1, 0, 0)), M().face(square())
        bad = [M().point((math.nan, 0, 0)), M().line((0, 0, 0), (math.inf, 0, 0)), M().curve([]),
               M().curve([(0, 0, 0)]), M().face(np.zeros((0, 3, 3))), M().face(np.full((2, 3, 3), math.nan)),
               M().face('rien'), M().point(None)]
        for b in bad:
            self.assertTrue(b.is_empty())
            for good in (p, L, F):
                for m in (M().distance(good, b), M().distance(b, good), M().distance(b, b)):
                    self.assertFalse(m.ok)
                    self.assertTrue(math.isnan(m.distance))
        for e in (p, L, F, M().curve([(0, 0, 0), (1, 0, 0), (1, 1, 1)])):                # confondus : 0
            m = M().distance(e, e)
            self.assertTrue(m.ok)
            self.assertEqual(m.distance, 0.0)
        half = np.array([[(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(math.nan, 0, 0), (1, 0, 0), (0, 1, 0)]], dtype=float)
        self.check(M().distance(M().point((0, 0, 2)), M().face(half)), 2.0)             # le triangle nan ignoré
        flat = np.array([[(0, 0, 0), (2, 0, 0), (1, 0, 0)]], dtype=float)               # triangle aplati
        self.check(M().distance(M().point((1, 3, 0)), M().face(flat)), 3.0, None, (1, 0, 0))
        self.check(M().distance(M().line((0, 0, 0), (0, 0, 0)), M().point((0, 3, 4))), 5.0)   # ligne nulle


class Heavy(unittest.TestCase):
    """Les cinq fonctions numpy à signature fixe."""

    def test_signatures(self):
        want = {'ray_tris': ['tris', 'o', 'd'], 'dist_point_tris': ['p', 'tris'], 'dist_segs_segs': ['a', 'b'],
                'dist_segs_tris': ['segs', 'tris'], 'dist_tris_tris': ['a', 'b']}
        for name, args in want.items():
            self.assertEqual(list(inspect.signature(getattr(M(), name)).parameters), args, name)
        src = inspect.getsource(M())
        self.assertNotIn('PySide6', src)
        self.assertNotIn('OpenGL', src.split('"""', 2)[2])
        mods = {ln.split()[1].split('.')[0] for ln in src.splitlines() if ln.startswith(('import ', 'from '))}
        self.assertEqual(mods, {'__future__', 'math', 'dataclasses', 'numpy'})

    def test_ray_tris(self):
        T = np.concatenate([square(z=1.0), square(z=3.0), square(z=-2.0)])
        t, i = M().ray_tris(T, np.array([0.75, 0.25, 10.0]), np.array([0.0, 0.0, -1.0]))
        self.assertAlmostEqual(t, 7.0, delta=1e-12)
        self.assertIn(i, (2, 3))
        t, i = M().ray_tris(T, np.array([0.75, 0.25, 0.0]), np.array([0.0, 0.0, -2.0]))     # d pas unitaire : t·d
        self.assertAlmostEqual(t, 1.0, delta=1e-12)
        self.assertIn(i, (4, 5))
        self.assertIsNone(M().ray_tris(T, np.array([5.0, 5.0, 10.0]), np.array([0.0, 0.0, -1.0])))
        self.assertIsNone(M().ray_tris(np.zeros((0, 3, 3)), np.zeros(3), np.array([0.0, 0.0, 1.0])))
        self.assertIsNone(M().ray_tris(T, np.zeros(3), np.zeros(3)))
        self.assertIsNone(M().ray_tris(T, np.array([math.nan, 0, 0]), np.array([0.0, 0.0, 1.0])))
        T[0] = math.nan                                                 # un triangle nan : ignoré
        self.assertEqual(M().ray_tris(T, np.array([0.25, 0.75, 0.0]), np.array([0.0, 0.0, 1.0]))[1], 1)
        self.assertEqual(M().ray_tris(T, np.array([0.75, 0.25, 0.0]), np.array([0.0, 0.0, 1.0]))[1], 2)

    def test_point_and_empty(self):
        d, q = M().dist_point_tris(np.array([0.5, 0.5, 4.0]), square())
        self.assertAlmostEqual(d, 4.0, delta=1e-12)
        self.assertTrue(np.allclose(q, (0.5, 0.5, 0.0), atol=1e-12))
        for r in (M().dist_point_tris(np.zeros(3), np.zeros((0, 3, 3))),
                  M().dist_segs_segs(np.zeros((0, 2, 3)), np.zeros((4, 2, 3))),
                  M().dist_segs_tris(np.zeros((2, 2, 3)), np.zeros((0, 3, 3))),
                  M().dist_tris_tris(np.full((2, 3, 3), math.nan), square())):
            self.assertEqual(r[0], math.inf)
            self.assertTrue(all(np.isnan(x).all() for x in r[1:]))

    def brute(self, f, a, b):
        ia, ib = np.divmod(np.arange(len(a) * len(b)), len(b))
        return math.sqrt(float(f(a[ia], b[ib])[0].min()))

    def test_blocks_match_brute_force(self):
        rng = np.random.default_rng(12)
        m = M()
        for shift in (0.0, 3.0, 40.0):                                 # mêlés, proches, loin
            a = rng.normal(size=(260, 3, 3)) * 0.4 + rng.normal(size=(260, 1, 3)) * 5
            b = rng.normal(size=(310, 3, 3)) * 0.4 + rng.normal(size=(310, 1, 3)) * 5 + (shift, 0, 0)
            self.assertGreater(len(a) * len(b), m.DIRECT)               # par blocs, pas d'un coup
            d, pa, pb = m.dist_tris_tris(a, b)
            self.assertAlmostEqual(d, self.brute(m._tri_tri, a, b), delta=1e-9)
            self.assertAlmostEqual(float(np.linalg.norm(pa - pb)), d, delta=1e-9)
            sa, sb = np.ascontiguousarray(a[:, :2]), np.ascontiguousarray(b[:, :2])
            d, pa, pb = m.dist_segs_segs(sa, sb)
            ref = self.brute(lambda s, t: m._best([m._seg_seg(s[:, 0], s[:, 1], t[:, 0], t[:, 1])]), sa, sb)
            self.assertAlmostEqual(d, ref, delta=1e-9)
            d, pa, pb = m.dist_segs_tris(sa, b)
            ref = self.brute(lambda s, t: m._seg_tri(s[:, 0], s[:, 1], t[:, 0], t[:, 1], t[:, 2]), sa, b)
            self.assertAlmostEqual(d, ref, delta=1e-9)
            self.assertAlmostEqual(float(np.linalg.norm(pa - pb)), d, delta=1e-9)

    def test_two_big_faces(self):
        """Deux faces de 20 000 triangles : le résultat exact (nappes en regard, puis une bosse vers un plan)."""
        a, b = grid(100, z=0.0), grid(100, z=1.75, x0=0.25, y0=-0.5)
        self.assertEqual((len(a), len(b)), (20000, 20000))
        d, pa, pb = M().dist_tris_tris(a, b)
        self.assertAlmostEqual(d, 1.75, delta=1e-9)
        self.assertAlmostEqual(float(np.linalg.norm(pa - pb)), 1.75, delta=1e-9)
        c = grid(100, z=0.0, bump=0.5)                                  # sommet de la bosse : (0,5 ; 0,5 ; 0,5)
        d, pa, pb = M().dist_tris_tris(c, grid(100, z=2.0, x0=-3.0, y0=-3.0, side=7.0))
        self.assertAlmostEqual(d, 1.5, delta=1e-9)
        self.assertTrue(np.allclose(pa, (0.5, 0.5, 0.5), atol=1e-9))
        self.assertTrue(np.allclose(pb, (0.5, 0.5, 2.0), atol=1e-9))


class Memory(unittest.TestCase):
    """M2 : la table des écarts de blocs n'est jamais tenue entière."""

    def test_bounded_memory_same_result(self):
        import tracemalloc
        m = M()
        a, b = grid(100, z=0.0), grid(100, z=1.75, x0=0.25, y0=-0.5)                # 20 000 triangles chacune
        tracemalloc.start()
        try:
            d, pa, pb = m.dist_tris_tris(a, b)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertAlmostEqual(d, 1.75, delta=1e-9)
        self.assertLess(peak, 48e6, f'{peak / 1e6:.0f} Mo')                         # 125 Mo avant
        self.assertLessEqual(m.TABLE, 1 << 18)
        old = m.TABLE
        try:                                                                        # table minuscule : même résultat
            m.TABLE = 64
            rng = np.random.default_rng(7)
            ta = rng.uniform(0, 4, (700, 3, 3)) * (0.2, 0.2, 0.2) + rng.uniform(0, 6, (700, 1, 3))
            tb = rng.uniform(0, 4, (900, 3, 3)) * (0.2, 0.2, 0.2) + rng.uniform(0, 6, (900, 1, 3)) + (0, 0, 7.5)
            small = m.dist_tris_tris(ta, tb)[0]
            m.TABLE = 1 << 17
            self.assertAlmostEqual(small, m.dist_tris_tris(ta, tb)[0], delta=1e-12)
            segs = np.stack([ta[:, 0], ta[:, 1]], axis=1)
            m.TABLE = 64
            small = m.dist_segs_tris(segs, tb)[0]
            m.TABLE = 1 << 17
            self.assertAlmostEqual(small, m.dist_segs_tris(segs, tb)[0], delta=1e-12)
        finally:
            m.TABLE = old


class Drawing(unittest.TestCase):
    """Les contours du dessin en éléments mesurables (sans fenêtre)."""

    def test_whole_circle_whole_arc(self):
        """Un cercle est UN élément (pas quatre quarts), un arc de 200° aussi ; la longueur est la sienne."""
        from vectordrive.core.geom import Contour, arc_conics, circle
        from vectordrive.ui import measure3d_mode as MM
        m = M()
        sc = m.Scene()
        arc = Contour(arc_conics((500.0, 0.0), 40.0, 40.0, 10.0, 200.0), False)
        lines, src, nseg, offered = MM.add_drawing(sc, [(circle((0.0, 0.0), 250.0), True), (arc, True)], 0.0)
        self.assertEqual((nseg, offered, len(sc.curve_els), len(lines)), (7, 'tout', 2, 2))
        mode = MM.Measure3D(None, None)
        mode._draw_src = src
        whole, part = mode.fine(sc.curve_els[0]), mode.fine(sc.curve_els[1])
        r = m.distance(m.point((300.0, 100.0, 0.0)), whole)
        self.assertAlmostEqual(r.distance, math.hypot(300, 100) - 250, delta=MM.FINE_TOL)   # 66,228 de partout
        self.assertAlmostEqual(whole.length(), 2 * math.pi * 250, delta=0.01)
        self.assertAlmostEqual(part.length(), math.radians(200) * 40, delta=0.001)
        self.assertEqual(sum(e.what == 'centre' for e in sc.point_els), 2)

    def test_ellipse_is_not_a_circle(self):
        """Un arc d'ellipse (cercle étiré, conique de poids quelconque) n'est PAS pris pour un arc de cercle : il
        est échantillonné sur sa vraie géométrie ; un cercle tourné, en miroir, à échelle uniforme reste UN cercle."""
        from vectordrive.core.geom import Affine, Conic, Contour, arc_conics, circle
        from vectordrive.ui import measure3d_mode as MM
        m = M()
        turned = circle((0.0, 0.0), 10.0).transformed(Affine.rotation(45.0))
        cases = [turned.transformed(Affine.scaling(2.0, 1.0)),                      # ellipse 40 × 20
                 turned.transformed(Affine.scaling(1.02, 1.0)),                     # à peine étiré
                 Contour(arc_conics((0.0, 0.0), 10.0, 10.0, -30.0, 60.0), False).transformed(Affine.scaling(1.0, 1.5)),
                 Contour([Conic((0.0, 0.0), (5.0, 5.0), (10.0, 0.0), 0.5)], False)]     # isocèle, poids quelconque
        u = np.linspace(0.0, 1.0, 20001)
        for k, c in enumerate(cases):
            self.assertTrue(all(MM.true_arc(s) is None for s in c.segments), k)
            sc = m.Scene()
            _lines, src, _n, _o = MM.add_drawing(sc, [(c, True)], 0.0)
            self.assertEqual(len(sc.curve_els), len(c.segments), k)                 # une courbe par conique
            self.assertFalse(any(e.what == 'centre' for e in sc.point_els), k)      # pas de centre inventé
            mode = MM.Measure3D(None, None)
            mode._draw_src = src
            for s, el in zip(c.segments, sc.curve_els):
                true = np.array([s.point(float(t)) for t in u[::40]])               # la vraie conique
                dense = np.array([s.point(float(t)) for t in u])
                fine = mode.fine(el)
                for q in true[::25]:
                    self.assertLess(m.distance(m.point((q[0], q[1], 0.0)), fine).distance, 0.001, k)
                    self.assertLess(m.distance(m.point((q[0], q[1], 0.0)), el).distance, MM.DRAW_TOL + 1e-3, k)
                exact = float(np.linalg.norm(np.diff(dense, axis=0), axis=1).sum())
                self.assertAlmostEqual(fine.length(), exact, delta=0.001, msg=k)
        for T in (Affine.rotation(33.0), Affine.mirror_x(2.0), Affine.scaling(1.7), Affine.translation(5.0, -3.0)):
            c = circle((4.0, 7.0), 10.0).transformed(T)                              # toujours un cercle
            self.assertTrue(all(MM.true_arc(s) is not None for s in c.segments))
            sc = m.Scene()
            _lines, src, _n, _o = MM.add_drawing(sc, [(c, True)], 0.0)
            self.assertEqual(len(sc.curve_els), 1)
            mode = MM.Measure3D(None, None)
            mode._draw_src = src
            r = 10.0 * abs(T.scale_factor)
            self.assertAlmostEqual(mode.fine(sc.curve_els[0]).length(), 2 * math.pi * r, delta=0.002)

    def test_two_thousand_circles(self):
        """Gros dessin : entrée rapide (tracé grossier), mesure toujours fine (points 4 et 5)."""
        import time
        from PySide6.QtGui import QPolygonF
        from vectordrive.core.geom import circle
        from vectordrive.ui import measure3d_mode as MM
        m = M()
        contours = [(circle((25.0 * i, 25.0 * j), 10.0), True) for i in range(50) for j in range(40)]
        sc = m.Scene()
        t = time.perf_counter()
        lines, src, nseg, offered = MM.add_drawing(sc, contours, 0.0)
        took = time.perf_counter() - t
        self.assertEqual((nseg, offered, len(sc.curve_els)), (8000, 'tout', 2000))
        self.assertLess(took, 2.0, f'{took:.2f} s')                                 # 3,2 s avant
        mode = MM.Measure3D(None, None)
        mode._draw_src = src
        a, b = mode.fine(sc.curve_els[0]), mode.fine(sc.curve_els[1])               # deux cercles voisins
        self.assertAlmostEqual(m.distance(a, b).distance, 5.0, delta=0.001)
        self.assertAlmostEqual(m.distance(m.point((12.5, 0.0, 0.0)), a).distance, 2.5, delta=0.001)
        mid = (sc.curve_els[0].pts[0] + sc.curve_els[0].pts[1])[:2] / 2             # face au milieu d'une corde
        far = m.point(tuple((mid / np.linalg.norm(mid) * 30.0).tolist()) + (0.0,))
        self.assertGreater(abs(m.distance(far, sc.curve_els[0]).distance - 20.0), 0.005)    # le tracé n'y suffirait pas
        self.assertAlmostEqual(m.distance(far, a).distance, 20.0, delta=0.001)
        xy = np.concatenate(lines)[:, :2]
        parts = np.split(xy, np.cumsum([len(ln) for ln in lines[:-1]]))
        took = before = math.inf
        for _ in range(3):                                                          # tour à tour, le meilleur de 3
            t = time.perf_counter()
            polys = [MM.polygon(p) for p in parts]
            took = min(took, time.perf_counter() - t)
            t = time.perf_counter()
            for p in parts:                                                         # avant : un objet Python par point
                QPolygonF([QPointF(x, y) for x, y in p.tolist()])
            before = min(before, time.perf_counter() - t)
        self.assertLess(took, before / 2)                                           # seul : 0,025 s contre 0,12 s
        self.assertEqual((len(polys), polys[0].size()), (2000, len(lines[0])))
        self.assertAlmostEqual(polys[3][2].x(), float(lines[3][2][0]), delta=1e-12)


class Picking(unittest.TestCase):
    """Le choix à la souris, par un rayon fabriqué."""

    def scene(self):
        tris, face, edges = box(0, 0, 0, 4, 3, 2)
        return M().Scene.from_model(tris, face, edges)

    def down(self, x, y):
        return np.array([x, y, 10.0]), np.array([0.0, 0.0, -1.0])

    def test_scene_of_a_box(self):
        sc = self.scene()
        self.assertEqual(len(sc.curve_els), 12)
        self.assertTrue(all(e.kind == 'ligne' for e in sc.curve_els))
        what = sorted(e.what for e in sc.point_els)
        self.assertEqual(what.count('sommet'), 8)
        self.assertEqual(what.count('milieu'), 12)

    def test_priorities(self):
        sc, m = self.scene(), M()
        ortho = dict(scale=(0.01, 0.0), tol_px=10.0)                    # 0,01 mm par pixel : 10 px = 0,1 mm
        h = m.pick(*self.down(3.95, 2.96), sc, **ortho)                 # près d'un coin du dessus : le sommet
        self.assertEqual((h.element.kind, h.element.what), ('point', 'sommet'))
        self.assertTrue(np.allclose(h.point, (4, 3, 2)))
        self.assertAlmostEqual(h.px, math.hypot(5, 4), delta=1e-6)
        h = m.pick(*self.down(3.0, 2.95), sc, **ortho)                  # près d'une arête, loin des sommets : la ligne
        self.assertEqual(h.element.kind, 'ligne')
        self.assertTrue(np.allclose(h.point, (3.0, 3.0, 2.0)))
        h = m.pick(*self.down(1.3, 1.7), sc, **ortho)                   # en pleine face : la face du dessus
        self.assertEqual(h.element.kind, 'face')
        self.assertTrue(np.allclose(h.point, (1.3, 1.7, 2.0)))
        self.assertIsNotNone(h.element.plane())
        self.assertAlmostEqual(h.element.area(), 12.0, delta=1e-9)
        self.assertIsNone(m.pick(*self.down(9, 9), sc, **ortho))        # dans le vide
        h = m.pick(*self.down(2.0, 2.97), sc, **ortho)                  # milieu d'une arête
        self.assertEqual(h.element.what, 'milieu')

    def test_hidden_is_not_picked(self):
        sc, m = self.scene(), M()
        ortho = dict(scale=(0.01, 0.0), tol_px=10.0)
        h = m.pick(*self.down(3.97, 2.97), sc, **ortho)                 # deux sommets sur la visée : celui de devant
        self.assertTrue(np.allclose(h.point, (4, 3, 2)))
        d = -np.array([0.3, -0.5, 0.8])
        d = d / np.linalg.norm(d)
        back = np.array([0.0, 3.0, 0.0])                                # le coin caché derrière le pavé
        o = back - 25 * d
        h = m.pick(o, d, sc, **ortho)
        self.assertEqual(h.element.kind, 'face')                        # la face du dessus, devant lui
        self.assertAlmostEqual(float(h.point[2]), 2.0, delta=1e-9)
        h = m.pick(o, d, sc, through=True, **ortho)                     # filaire : visé au travers
        self.assertTrue(h.element.kind == 'point' and np.allclose(h.point, back))

    def test_filter(self):
        sc, m = self.scene(), M()
        ortho = dict(scale=(0.01, 0.0), tol_px=10.0)
        ray = self.down(3.95, 2.96)
        self.assertEqual(m.pick(*ray, sc, kinds=('ligne', 'courbe', 'face'), **ortho).element.kind, 'ligne')
        self.assertEqual(m.pick(*ray, sc, kinds=('face',), **ortho).element.kind, 'face')
        self.assertEqual(m.pick(*ray, sc, kinds=('point',), **ortho).element.kind, 'point')
        self.assertIsNone(m.pick(*self.down(1.3, 1.7), sc, kinds=('point', 'ligne', 'courbe'), **ortho))
        self.assertIsNone(m.pick(*ray, sc, kinds=('courbe',), **ortho))  # les arêtes du pavé sont des lignes
        self.assertIsNone(m.pick(*ray, sc, kinds=(), **ortho))

    def test_big_mesh(self):
        """Au-delà de 4 096 triangles, seuls ceux autour du rayon sont essayés : mêmes réponses."""
        m = M()
        low, top = grid(60, z=0.0, side=6.0), square(z=1.0, x0=2.0, y0=2.0)
        low[7] = math.nan                                               # un triangle nan ne gêne pas
        sc = m.Scene()
        sc.set_mesh(np.concatenate([low, top]), np.r_[np.zeros(len(low)), np.ones(len(top))])
        self.assertGreater(len(sc.tris), 4096)
        sc.add(m.point((2.5, 2.5, 0.0)))                                # sous le carré : caché
        sc.add(m.point((4.5, 4.5, 0.0)))                                # sur la nappe : vu
        ortho = dict(scale=(0.01, 0.0), tol_px=10.0)
        h = m.pick(*self.down(2.5, 2.5), sc, **ortho)
        self.assertEqual((h.element.kind, h.element.ref), ('face', ('face', 1)))
        self.assertAlmostEqual(float(h.point[2]), 1.0, delta=1e-12)
        self.assertEqual(m.pick(*self.down(2.5, 2.5), sc, through=True, **ortho).element.kind, 'point')
        h = m.pick(*self.down(4.53, 4.5), sc, **ortho)
        self.assertEqual(h.element.kind, 'point')
        self.assertAlmostEqual(h.px, 3.0, delta=1e-6)
        h = m.pick(*self.down(1.03, 1.01), sc, **ortho)
        self.assertEqual(h.element.ref, ('face', 0))
        self.assertEqual(len(h.element.tris), 7200)                     # toute la face, triangle nan compris
        self.assertTrue(m.distance(h.element, sc.face(1)).ok)
        self.assertAlmostEqual(m.distance(h.element, sc.face(1)).distance, 1.0, delta=1e-12)
        cone = dict(scale=(0.0, 1e-4), tol_px=10.0)                     # perspective : pareil
        o = np.array([2.5, 2.5, 50.0])
        self.assertEqual(m.pick(o, np.array([0.5, 0.5, 1.0]) - o, sc, **cone).element.ref, ('face', 0))
        self.assertEqual(m.pick(o, np.array([2.4, 2.6, 1.0]) - o, sc, **cone).element.ref, ('face', 1))

    def test_path_under_a_sheet_is_hidden(self):
        """M3 : tôle 300 × 200 × 1,5, trajectoire 0,2 mm sous la tôle, vue de dessus — la face, pas la trajectoire.
        La marge de visibilité suit la taille du pixel dans le modèle, pas la taille de la pièce."""
        m = M()
        tris, face, edges = box(0, 0, 0, 300, 200, 1.5)
        sc = m.Scene.from_model(tris, face, edges)
        sc.add_curve([(50, 100, -0.2), (250, 100, -0.2)], 'parcours')               # sous la tôle
        sc.add_curve([(50, 50, 1.47), (250, 50, 1.47)], 'parcours')                 # posée dessus, sous les facettes
        sc.add_curve([(50, 150, 1.3), (250, 150, 1.3)], 'parcours')                 # 0,2 mm sous le dessus
        ortho = dict(scale=(0.5, 0.0), tol_px=10.0)                                 # 0,5 mm par pixel
        h = m.pick(*self.down(150.0, 100.0), sc, **ortho)
        self.assertEqual(h.element.kind, 'face')
        self.assertAlmostEqual(float(h.point[2]), 1.5, delta=1e-9)
        self.assertEqual(m.pick(*self.down(150.0, 100.0), sc, through=True, **ortho).element.what, 'parcours')
        self.assertEqual(m.pick(*self.down(150.0, 50.0), sc, **ortho).element.what, 'parcours')
        fine = dict(scale=(0.005, 0.0), tol_px=10.0)                                # de très près : pareil
        self.assertEqual(m.pick(*self.down(150.0, 50.0), sc, **fine).element.what, 'parcours')
        self.assertEqual(m.pick(*self.down(150.0, 100.0), sc, **fine).element.kind, 'face')
        self.assertEqual(m.pick(*self.down(150.0, 150.0), sc, **fine).element.kind, 'face')
        self.assertLess(m.VIS_PX, 1.0 + 1e-12)
        self.assertLessEqual(m.SAG, 0.05)

    def test_hidden_points_do_not_mask_a_visible_one(self):
        """m1 : neuf points cachés à 1-2 px et un point visible à 6 px — le point visible, pas la face."""
        m = M()
        sc = m.Scene()
        sc.add(m.face(square(z=1.0, x0=0.0, y0=0.0, side=4.0)))
        for k in range(9):
            a = 2 * math.pi * k / 9
            sc.add(m.point((2 + 0.015 * math.cos(a), 2 + 0.015 * math.sin(a), 0.0)))   # sous la face
        seen = sc.add(m.point((2.06, 2.0, 1.0)))                                    # sur la face
        ortho = dict(scale=(0.01, 0.0), tol_px=10.0)
        h = m.pick(*self.down(2.0, 2.0), sc, **ortho)
        self.assertIs(h.element, seen)
        self.assertAlmostEqual(h.px, 6.0, delta=1e-6)
        many = m.Scene()                                                            # des milliers de cachés : pareil
        many.add(m.face(square(z=1.0, x0=0.0, y0=0.0, side=4.0)))
        rng = np.random.default_rng(3)
        for q in rng.uniform(1.96, 2.04, (3000, 2)):
            many.add(m.point((q[0], q[1], 0.0)))
        seen = many.add(m.point((2.09, 2.0, 1.0)))
        self.assertIs(m.pick(*self.down(2.0, 2.0), many, **ortho).element, seen)

    def test_line_going_away_in_perspective(self):
        """m2 : en perspective, l'écart à une ligne est celui de l'écran, pas celui du point 3D le plus proche."""
        m = M()
        ln = m.line((0.2, 0.0, 10.0), (2.0, 0.0, 1000.0))
        o, d = np.zeros(3), np.array([0.0, 0.0, 1.0])
        h = m.pick(o, d, [ln], scale=(0.0, 1e-3), tol_px=10.0)                      # 1 mrad par pixel
        self.assertIsNotNone(h)                                                     # 20 px au bout proche, 2 au loin
        self.assertIs(h.element, ln)
        self.assertAlmostEqual(h.px, 2.0, delta=1e-9)
        self.assertTrue(np.allclose(h.point, (2.0, 0.0, 1000.0), atol=1e-9))
        self.assertIsNone(m.pick(o, d, [ln], scale=(0.0, 1e-4), tol_px=10.0))       # 20 px au mieux : rien
        mid = m.line((-5.0, 0.3, 50.0), (5.0, 0.3, 50.0))                           # de face : le pied de la normale
        h = m.pick(o, d, [mid], scale=(0.0, 1e-3), tol_px=10.0)
        self.assertAlmostEqual(h.px, 6.0, delta=1e-9)
        self.assertTrue(np.allclose(h.point, (0.0, 0.3, 50.0), atol=1e-9))
        back = m.line((0.0, 0.01, -5.0), (0.0, 0.01, -1.0))                         # derrière l'œil : jamais
        self.assertIsNone(m.pick(o, d, [back], scale=(0.0, 1e-3), tol_px=10.0))
        cross = m.line((0.0, 0.01, -5.0), (0.0, 0.01, 5.0))                         # traverse l'œil : sa part devant
        self.assertIsNotNone(m.pick(o, d, [cross], scale=(0.0, 1e-3), tol_px=10.0))
        px, q, t = m._seg_screen(o, d, np.array([[1.0, 0.0, 10.0]]), np.array([[1.0, 4.0, 10.0]]), (0.25, 0.0))
        self.assertAlmostEqual(float(px[0]), 4.0, delta=1e-12)                      # orthogonale : 1 mm à 0,25 mm/px
        self.assertTrue(np.allclose(q[0], (1.0, 0.0, 10.0)))

    def test_step_part(self):
        """Une plaque percée écrite en STEP puis relue : entraxe par les centres, faces, arêtes."""
        import os
        import tempfile
        from vectordrive.core import brep as B
        from vectordrive.io import model3d
        m = M()
        body = B.Body('plaque', [B.Slab(0, 8, [B.Poly([(0, 0), (60, 0), (60, 40), (0, 40)]), B.Circle(10, 10, 3),
                                              B.Circle(50, 30, 3)])])
        path = os.path.join(tempfile.mkdtemp(), 'plaque.step')
        B.write(path, [body], 'plaque')
        mod = model3d.from_step(path)
        sc = m.Scene.from_model(mod.triangles, mod.face_ids(), mod.segments)
        cs = sorted({tuple(np.round(e.pts[0], 3).tolist()) for e in sc.point_els if e.what == 'centre'})
        self.assertEqual(cs, [(10.0, 10.0, 0.0), (10.0, 10.0, 8.0), (50.0, 30.0, 0.0), (50.0, 30.0, 8.0)])
        top = [e for e in sc.point_els if e.what == 'centre' and abs(float(e.pts[0][2]) - 8.0) < 1e-3]
        r = m.distance(top[0], top[1])
        self.assertAlmostEqual(r.distance, math.hypot(40.0, 20.0), delta=1e-4)          # l'entraxe
        self.assertAlmostEqual(abs(r.dx), 40.0, delta=1e-4)
        self.assertAlmostEqual(abs(r.dy), 20.0, delta=1e-4)
        self.assertEqual(sum(e.kind == 'ligne' and abs(e.length() - 60.0) < 1e-3 for e in sc.curve_els), 4)
        h = m.pick(*self.down(30.0, 20.0), sc, scale=(0.01, 0.0))                       # le dessus
        self.assertEqual(h.element.kind, 'face')
        self.assertAlmostEqual(float(h.point[2]), 8.0, delta=1e-4)
        low = m.pick(np.array([30.0, 20.0, -50.0]), np.array([0.0, 0.0, 1.0]), sc, scale=(0.01, 0.0))
        r = m.distance(h.element, low.element)
        self.assertTrue(r.parallel)
        self.assertAlmostEqual(r.gap, 8.0, delta=1e-4)                                  # l'épaisseur
        holes = [f for f, k in enumerate(mod.face_kinds) if k.get('genre') == 'cylindre' and k.get('creux')]
        near = [f for f in holes if abs(mod.face_kinds[f]['centre'][0] - 10.0) < 1e-3]
        far = [f for f in holes if abs(mod.face_kinds[f]['centre'][0] - 50.0) < 1e-3]
        self.assertTrue(near and far)
        d = min(m.distance(sc.face(a), sc.face(b)).distance for a in near for b in far)
        self.assertAlmostEqual(d, math.hypot(40.0, 20.0) - 6.0, delta=0.02)             # bord à bord (facettes)
        h = m.pick(*self.down(10.0, 10.0), sc, scale=(0.01, 0.0))                       # dans le trou : le centre
        self.assertEqual((h.element.kind, h.element.what), ('point', 'centre'))

    def test_cone_and_elements_list(self):
        m = M()
        els = [m.point((0, 0, 0)), m.line((1, -1, 0), (1, 1, 0)), m.face(square(z=-1.0, x0=-2, y0=-2, side=4))]
        o = np.array([0.0, 0.0, 100.0])
        cone = dict(scale=(0.0, 1e-3), tol_px=10.0)                     # 10 px : 1 mm à 100 mm de l'œil
        aim = lambda x, y: (o, np.array([x, y, 0.0]) - o)               # noqa: E731
        self.assertEqual(m.pick(*aim(0.6, 0.0), els, **cone).element.kind, 'point')      # 6 px du point, 4 de la ligne
        self.assertEqual(m.pick(*aim(1.4, 0.5), els, **cone).element.kind, 'ligne')
        self.assertEqual(m.pick(*aim(-1.5, 1.5), els, **cone).element.kind, 'face')
        self.assertIsNone(m.pick(o, np.zeros(3), els, **cone))
        self.assertIsNone(m.pick(o, (math.nan, 0, 1), els, **cone))
        self.assertIsNone(m.pick(*aim(0, 0), [], **cone))

    def test_chains_and_circle(self):
        m = M()
        a = np.linspace(0.0, 2 * math.pi, 25)
        ring = np.c_[5 + 2 * np.cos(a), 1 + 2 * np.sin(a), np.full(25, 3.0)]
        segs = np.stack([ring[:-1], ring[1:]], axis=1)
        sq = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 0)], dtype=float)
        segs = np.concatenate([segs, np.stack([sq[:-1], sq[1:]], axis=1)])
        ch = m.chains(segs[np.random.default_rng(3).permutation(len(segs))])
        self.assertEqual(sorted(len(c) for c in ch), [2, 2, 2, 2, 25])               # un cercle, quatre côtés
        c, axis, r = m.fit_circle(max(ch, key=len), 1e-9)
        self.assertTrue(np.allclose(c, (5, 1, 3), atol=1e-9))
        self.assertAlmostEqual(r, 2.0, delta=1e-9)
        self.assertAlmostEqual(abs(float(axis[2])), 1.0, delta=1e-9)
        self.assertIsNone(m.fit_circle([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 2, 0), (-1, 1, 0)], 1e-9))
        self.assertIsNone(m.fit_circle([(0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 0, 0), (4, 0, 0)], 1e-9))
        sc = m.Scene.from_model(np.zeros((0, 3, 3)), np.zeros(0), segs)
        self.assertEqual(sorted(e.kind for e in sc.curve_els), ['courbe'] + ['ligne'] * 4)
        centre = [e for e in sc.point_els if e.what == 'centre']
        self.assertEqual(len(centre), 1)
        hole = next(e for e in sc.curve_els if e.kind == 'courbe')
        d = m.distance(centre[0], sc.point_els[0] if sc.point_els[0].what == 'sommet' else sc.point_els[1])
        self.assertTrue(d.ok)
        self.assertAlmostEqual(m.distance(centre[0], hole).distance, 2.0 * math.cos(math.pi / 24), delta=1e-9)
        b = np.linspace(-math.pi / 2, math.pi / 2, 13)              # un oblong : deux côtés droits, deux demi-cercles
        right = np.c_[10 + 2 * np.cos(b), 2 * np.sin(b), np.zeros(13)]
        left = np.c_[-2 * np.cos(b), -2 * np.sin(b), np.zeros(13)]
        slot = np.concatenate([right, left, right[:1]])
        ssegs = np.stack([slot[:-1], slot[1:]], axis=1)
        self.assertEqual([len(c) for c in m.chains(ssegs)], [27])                   # vraies arêtes : une boucle
        self.assertEqual(sorted(len(c) for c in m.chains(ssegs, ratio=m.LEN_RATIO)), [2, 2, 13, 13])
        sc = m.Scene.from_model(np.zeros((0, 3, 3)), np.zeros(0), ssegs, ratio=m.LEN_RATIO)
        self.assertEqual(sorted(e.kind for e in sc.curve_els), ['courbe', 'courbe', 'ligne', 'ligne'])
        cs = sorted(tuple(np.round(e.pts[0], 9).tolist()) for e in sc.point_els if e.what == 'centre')
        self.assertEqual(cs, [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0)])                   # l'entraxe se mesure
        self.assertEqual(m.chains(np.zeros((0, 2, 3))), [])
        self.assertEqual(m.chains(np.full((3, 2, 3), math.nan)), [])


def screen(v, pt) -> QPointF:
    """Où le point 3D `pt` tombe dans la vue (même caméra que la vue)."""
    m = np.array(v.camera().data(), dtype=np.float64).reshape(4, 4)
    h = np.r_[np.asarray(pt, dtype=float), 1.0] @ m
    return QPointF(float((h[0] / h[3] + 1) * 0.5 * v.width()), float((1 - h[1] / h[3]) * 0.5 * v.height()))


def mouse(kind, pos, button=Qt.MouseButton.LeftButton):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    kinds = {'press': QEvent.Type.MouseButtonPress, 'release': QEvent.Type.MouseButtonRelease,
             'move': QEvent.Type.MouseMove, 'double': QEvent.Type.MouseButtonDblClick}
    held = Qt.MouseButton.NoButton if kind in ('move', 'release') else button
    return QMouseEvent(kinds[kind], pos, pos, Qt.MouseButton.NoButton if kind == 'move' else button, held,
                       Qt.KeyboardModifier.NoModifier)


class Window(unittest.TestCase):
    """Une fenêtre principale jamais montrée, sa vue 3D sur un pavé fabriqué de 40 × 30 × 20."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.io.model3d import Model3D
        from vectordrive.ui.main_window import MainWindow
        cls.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        w.set_view_mode('3d')
        cls.p = w.panel3d
        cls.v = v = cls.p.view
        tris, _face, edges = box(0, 0, 0, 40, 30, 20)
        cls.model = Model3D(tris, np.full((len(tris), 3), 0.7), edges, 'pave')
        v.resize(640, 480)
        v.set_model(cls.model)
        v.display = 'aretes'

    @classmethod
    def tearDownClass(cls):
        cls.p.measure_distance(False)
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.assertTrue(hasattr(self.p, 'measure_distance'), BEFORE)
        self.p.measure_distance(False)
        for b in self.p.measure_bar.boxes.values():
            b.setChecked(True)
        self.v.display = 'aretes'
        self.v.set_ortho(False)
        self.v.set_view('dessus')
        self.assertGreater(self.v.width(), 100)

    def click(self, pt, button=Qt.MouseButton.LeftButton):
        pos = screen(self.v, pt)
        self.v.mousePressEvent(mouse('press', pos, button))
        self.v.mouseReleaseEvent(mouse('release', pos, button))


class Mode(Window):
    def test_enter_hover_two_clicks_and_restart(self):
        p, v = self.p, self.v
        self.assertIsNone(v.measure3d)
        self.assertTrue(p.measure_bar.isHidden())
        mode = p.measure_distance(True)
        self.assertIs(v.measure3d, mode)
        self.assertFalse(p.measure_bar.isHidden())
        self.assertTrue(v.hasMouseTracking())
        self.assertTrue(p.measure_btn.isChecked())
        self.assertFalse(p.measure_bar.copy_btn.isEnabled())
        self.assertIn('premier', p.measure_bar.text.text())
        v.mouseMoveEvent(mouse('move', screen(v, (40, 30, 20)) + QPointF(3, 2)))     # survol, sans bouton
        self.assertEqual((mode.hovered.element.kind, mode.hovered.element.what), ('point', 'sommet'))
        self.assertIsNone(mode.first)
        self.click((40, 30, 20))                                                    # premier élément
        self.assertEqual(mode.first.element.kind, 'point')
        self.assertIsNone(mode.result)
        self.assertIn('sommet', p.measure_bar.text.text())
        self.assertEqual(mode.text(), '')
        self.click((0, 0, 20))                                                      # second : la mesure
        r = mode.result
        self.assertTrue(r.ok)
        self.assertAlmostEqual(r.distance, 50.0, delta=1e-9)
        self.assertTrue(np.allclose((r.dx, r.dy, r.dz), (-40, -30, 0), atol=1e-9))
        lines = mode.lines()
        self.assertEqual(lines[0], 'Distance 50 mm (ΔX -40 ; ΔY -30 ; ΔZ 0)')
        self.assertEqual(len(lines), 3)                                         # deux points : ni angle ni parallèle
        self.assertIn('Distance 50 mm', p.measure_bar.text.text())
        self.assertIn('Distance 50 mm', self.w.statusBar().currentMessage())
        self.assertTrue(p.measure_bar.copy_btn.isEnabled())
        copied = p.measure_bar.copy()                                               # « Copier »
        self.assertEqual(copied, '\n'.join(lines))
        self.assertEqual(QApplication.clipboard().text(), copied)
        self.click((300, 300, 0))                                                   # dans le vide : rien ne change
        self.assertIs(mode.result, r)
        self.click((40, 0, 20))                                                     # troisième clic : on recommence
        self.assertIsNone(mode.second)
        self.assertIsNone(mode.result)
        self.assertTrue(np.allclose(mode.first.point, (40, 0, 20)))
        self.assertFalse(p.measure_bar.copy_btn.isEnabled())

    def test_lines_faces_angle_and_parallel(self):
        p, v = self.p, self.v
        mode = p.measure_distance(True)
        self.click((10, 30, 20))                                                    # deux arêtes du dessus
        self.click((10, 0, 20))
        self.assertEqual([h.element.kind for h in (mode.first, mode.second)], ['ligne', 'ligne'])
        self.assertAlmostEqual(mode.result.distance, 30.0, delta=1e-9)
        self.assertTrue(mode.result.parallel)
        self.assertIn('Parallèles ; écart 30 mm', mode.lines())
        self.assertIn('longueur 40 mm', mode.text())
        self.click((20, 15, 20))                                                    # la face du dessus…
        self.assertEqual(mode.first.element.kind, 'face')
        v.set_view('face')                                                          # … puis la face de devant
        self.click((20, 0, 10))
        self.assertEqual(mode.second.element.kind, 'face')
        self.assertAlmostEqual(mode.result.distance, 0.0, delta=1e-9)               # elles se touchent
        self.assertIn('Angle 90°', mode.lines())
        self.assertIn('1200 mm²', mode.text())
        v.set_ortho(True)                                                           # orthogonale : pareil
        self.click((40, 0, 20))
        self.click((0, 0, 0))
        self.assertAlmostEqual(mode.result.distance, math.hypot(40, 20), delta=1e-9)

    def test_filter_boxes(self):
        p, v = self.p, self.v
        mode = p.measure_distance(True)
        pos = screen(v, (40, 30, 20)) + QPointF(-2, 2)
        self.assertEqual(mode.hover(pos).element.kind, 'point')
        p.measure_bar.boxes['point'].setChecked(False)                               # plus de points : l'arête
        self.assertEqual(mode.kinds, {'ligne', 'courbe', 'face'})
        self.assertIsNone(mode.hovered)
        self.assertEqual(mode.hover(pos).element.kind, 'ligne')
        p.measure_bar.boxes['ligne'].setChecked(False)                               # plus de lignes : la face
        self.assertEqual(mode.hover(pos).element.kind, 'face')
        p.measure_bar.boxes['face'].setChecked(False)
        self.assertIsNone(mode.hover(pos))
        p.measure_distance(False)                                                   # les cases sont gardées
        self.assertEqual(p.measure_distance(True).kinds, {'courbe'})

    def test_quit_by_right_click_and_escape(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        p, v, act = self.p, self.v, self.w.A['cam3d_measure']
        p.measure_distance(True)
        self.assertTrue(act.isChecked())
        yaw = (v.yaw, v.pitch)
        v.mouseDoubleClickEvent(mouse('double', screen(v, (40, 30, 20))))           # double clic : la vue reste
        v.mouseReleaseEvent(mouse('release', screen(v, (40, 30, 20))))
        self.assertEqual((v.yaw, v.pitch), yaw)
        self.assertIsNotNone(v.measure3d.first)
        self.click((20, 15, 20), Qt.MouseButton.RightButton)                        # clic droit : quitté
        self.assertIsNone(v.measure3d)
        self.assertTrue(p.measure_bar.isHidden())
        self.assertFalse(v.hasMouseTracking())
        self.assertFalse(act.isChecked())
        self.assertFalse(p.measure_btn.isChecked())
        p.measure_btn.click()                                                       # le bouton de la barre
        self.assertIsNotNone(v.measure3d)
        self.assertTrue(act.isChecked())
        v.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertIsNone(v.measure3d)                                              # Échap : quitté
        self.assertFalse(act.isChecked())
        v.picks = []
        self.click((40, 30, 20))                                                    # hors du mode : comme avant
        self.assertEqual(len(v.picks), 1)
        v.picks = []

    def test_paint_without_opengl_and_hidden_things(self):
        from PySide6.QtGui import QImage, QPainter
        p, v = self.p, self.v
        mode = p.measure_distance(True)
        img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
        img.fill(0)
        blank = img.copy()
        self.click((10, 30, 20))
        self.click((20, 15, 20))
        mode.hover(screen(v, (40, 0, 20)))
        q = QPainter(img)
        mode.paint(q)                                                           # ligne, face, point, trait, étiquette
        q.end()
        self.assertNotEqual(img, blank)
        import inspect
        from vectordrive.ui.view3d import View3D
        self.assertIn('measure3d.paint', inspect.getsource(View3D.paintGL))
        self.assertIn('measure3d.paint', inspect.getsource(View3D._paint_fallback))
        v.set_clip(0.5)                                                             # coupe : le dessus n'est plus visé
        try:
            self.assertFalse(any(e.what == 'sommet' and e.pts[0][2] > 10 for e in mode.scene().point_els))
            hit = mode.hover(screen(v, (20, 15, 20)))
            self.assertTrue(hit is None or float(hit.point[2]) <= 10.0 + 1e-9)
        finally:
            v.set_clip(None)
        self.assertEqual(len(mode.scene().curve_els), 12)

    def test_toolpaths_are_curves_with_nodes(self):
        from vectordrive.cam.model import Move, Toolpath
        p, v = self.p, self.v
        tp = Toolpath(op_id='', tool_id='', name='a')
        tp.moves = [Move('rapid', 5, 5, 5), Move('plunge', 5, 5, 0), Move('feed', 35, 5, 0), Move('feed', 35, 25, 0)]
        mode = p.measure_distance(True)
        self.assertEqual(len(mode.scene().curve_els), 12)
        self.assertEqual(mode.lines()[0][:7], 'Cliquer')
        try:
            v.model_paths, v.model_dz = [tp], 25.0                                  # tracé 5 mm au-dessus du pavé
            v._path_arr, v._pick_pts = None, None
            sc = mode.scene()
            self.assertEqual([e.what for e in sc.curve_els[12:]], ['parcours'])     # l'avance ; le rapide est masqué
            self.assertEqual(sum(e.what == 'noeud' for e in sc.point_els), 4)
            self.click((20, 5, 25))                                                 # sur le parcours
            self.assertEqual((mode.first.element.kind, mode.first.element.what), ('courbe', 'parcours'))
            self.click((20, 15, 20))                                                # la face du dessus
            self.assertAlmostEqual(mode.result.distance, 5.0, delta=1e-5)
            self.click((35, 25, 25))                                                # un nœud du parcours
            self.assertEqual((mode.first.element.kind, mode.first.element.what), ('point', 'noeud'))
            v.show_paths = False                                                    # masquées : plus visées
            self.assertEqual(len(mode.scene().curve_els), 12)
        finally:
            v.show_paths = True
            v.model_paths, v.model_dz = [], 0.0
            v._path_arr, v._pick_pts = None, None
        v.set_model(None)                                                       # rien dans la vue : dit, sans erreur
        try:
            self.assertTrue(mode.scene().is_empty())
            self.assertIn('Rien à mesurer', mode.lines()[0])
            self.assertIsNone(mode.hover(QPointF(50, 50)))
            self.assertIsNone(mode.click(QPointF(50, 50)))
        finally:
            v.set_model(self.model)
            v.display = 'aretes'

    def test_other_model_resets(self):
        """M4 : une autre pièce pendant la mesure — plus rien de l'ancienne, tout de suite, sans survol."""
        import gc
        import weakref
        from PySide6.QtGui import QHideEvent, QImage, QPainter
        from vectordrive.io.model3d import Model3D
        p, v = self.p, self.v
        mode = p.measure_distance(True)
        self.click((40, 30, 20))
        self.click((20, 15, 20))                                                    # un sommet, la face du dessus
        self.assertTrue(mode.result.ok)
        self.assertTrue(p.measure_bar.copy_btn.isEnabled())
        mode.hover(screen(v, (0, 0, 20)))
        old = weakref.ref(mode.scene())
        tris, _f, edges = box(0, 0, 0, 10, 10, 10)
        try:
            v.set_model(Model3D(tris, np.full((len(tris), 3), 0.7), edges, 'cube'))
            v.display = 'aretes'
            self.assertEqual((mode.first, mode.second, mode.result, mode.hovered), (None, None, None, None))
            self.assertEqual(mode._outlines, {})
            self.assertFalse(p.measure_bar.copy_btn.isEnabled())                    # « Copier » éteint
            self.assertIn('premier', p.measure_bar.text.text())                     # le volet rafraîchi
            self.assertNotIn('Distance', p.measure_bar.text.toolTip())
            self.assertEqual(p.measure_bar.copy(), '')
            self.assertEqual(len(mode.scene().tris), 12)                            # les candidats : le cube
            gc.collect()
            self.assertIsNone(old())                                                # l'ancien maillage est lâché
            img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
            img.fill(0)
            blank = img.copy()
            q = QPainter(img)
            mode.paint(q)                                                           # plus rien de tracé
            q.end()
            self.assertEqual(img, blank)
            self.click((10, 10, 10))
            self.assertIsNone(mode.second)
            self.assertTrue(np.allclose(mode.first.point, (10, 10, 10)))
            v.set_relief(None)                                                      # plus de pièce : pareil
            self.assertIsNone(mode.first)
            self.assertIn('Rien à mesurer', p.measure_bar.text.text())
        finally:
            v.set_model(self.model)
            v.display = 'aretes'
        self.assertIsNotNone(v.measure3d)
        v.hideEvent(QHideEvent())                                                   # vue masquée : mode quitté
        self.assertIsNone(v.measure3d)
        self.assertFalse(p.measure_btn.isChecked())
        self.assertFalse(self.w.A['cam3d_measure'].isChecked())
        self.assertTrue(p.measure_bar.isHidden())

    def test_click_modes_are_exclusive(self):
        """M1 : la mesure est un mode de clic comme « Faces » et « Contours fermés », jamais deux à la fois."""
        p, v, A = self.p, self.v, self.w.A
        try:
            p.set_pick('faces')
            self.click((20, 15, 20))                                                # une face choisie
            self.assertEqual(len(v.sel_faces), 1)
            mode = p.measure_distance(True)                 # la mesure : « Faces » mis de côté, la face reste choisie
            self.assertEqual((v.select_mode, p.select.currentData()), ('off', 'off'))
            self.assertFalse(A['cam3d_pick_faces'].isChecked())
            self.assertTrue(A['cam3d_measure'].isChecked())
            self.click((40, 30, 20))                                                # le clic va à la mesure seule
            self.assertIsNotNone(mode.first)
            self.assertEqual(len(v.sel_faces), 1)
            p.measure_distance(False)                                               # quittée : « Faces » rendu
            self.assertEqual((v.select_mode, p.select.currentData()), ('faces', 'faces'))
            self.assertTrue(A['cam3d_pick_faces'].isChecked())
            self.assertFalse(A['cam3d_measure'].isChecked())
            self.assertEqual(len(v.sel_faces), 1)
            p.measure_distance(True)
            p.set_pick('faces')                                                     # « Faces » pendant la mesure
            self.assertIsNone(v.measure3d)                                          # … la quitte
            self.assertFalse(A['cam3d_measure'].isChecked())
            self.assertFalse(p.measure_btn.isChecked())
            self.assertTrue(p.measure_bar.isHidden())
            self.assertEqual(v.select_mode, 'faces')
            self.assertTrue(A['cam3d_pick_faces'].isChecked())
            v.clear_selection()
            self.click((20, 15, 20))                                                # et le clic choisit une face
            self.assertEqual(len(v.sel_faces), 1)
            p.measure_distance(True)
            p.select.setCurrentIndex(p.select.findData('contours'))                 # la liste « Clic » du panneau
            self.assertIsNone(v.measure3d)
            self.assertEqual(v.select_mode, 'contours')
            self.assertTrue(A['cam3d_pick_contours'].isChecked())
            p.set_pick('off')
            p.measure_distance(True)
            p.set_pick('off')                                                       # « Points et cotes » aussi
            self.assertIsNone(v.measure3d)
            self.assertEqual(v.select_mode, 'off')
            picks = ('cam3d_pick_faces', 'cam3d_pick_contours', 'cam3d_pick_off')
            for name, wanted in zip(picks, ('faces', 'contours', 'off')):           # les trois boutons du ruban
                for start in ('off', 'faces'):                                      # d'où que l'on vienne
                    p.set_pick(start)
                    p.measure_distance(True)
                    self.assertEqual([A[k].isChecked() for k in picks], [False] * 3, (name, start))
                    self.assertTrue(A['cam3d_measure'].isChecked())
                    A[name].trigger()                                               # le clic du ruban
                    self.assertIsNone(v.measure3d, (name, start))
                    self.assertFalse(A['cam3d_measure'].isChecked())
                    self.assertFalse(p.measure_btn.isChecked())
                    self.assertEqual((v.select_mode, p.select.currentData()), (wanted, wanted), (name, start))
                    self.assertEqual([k for k in picks if A[k].isChecked()], [name], (name, start))
            p.set_pick('off')
            p.measure_distance(True)
            p.select.activated.emit(p.select.currentIndex())                        # la liste : le mode déjà affiché
            self.assertIsNone(v.measure3d)
            self.assertEqual(v.select_mode, 'off')
            self.assertEqual([k for k in picks if A[k].isChecked()], ['cam3d_pick_off'])
        finally:
            p.measure_distance(False)
            p.set_pick('off')
            v.clear_selection()

    def test_drawing_contours(self):
        """A1 : les contours du dessin se choisissent — nœuds et poignées (points de contrôle), segments droits
        (lignes), segments courbes (courbes), centre des arcs — dans le plan du dessin."""
        from PySide6.QtGui import QImage, QPainter
        from vectordrive.core.document import Shape
        from vectordrive.core.geom import Contour, Cubic, Path, circle, polyline
        from vectordrive.ui import measure3d_mode as MM
        p, v, doc = self.p, self.v, self.w.canvas.doc
        bez = Cubic((0.0, 0.0), (10.0, 20.0), (30.0, 20.0), (40.0, 0.0))
        items = [Shape(path=Path([polyline([(28, 22), (38, 22), (38, 28), (28, 28)], closed=True)])),
                 Shape(path=Path([Contour([bez])])), Shape(path=Path([circle((10.0, 24.0), 3.0)]))]
        layers = {id(L): len(L.items) for L in doc.layers}
        for it in items:
            doc.add(it)
        v.model_dz = 20.0                                                           # plan du dessin : le dessus du pavé
        try:
            mode = p.measure_distance(True)
            sc = mode.scene()
            drawn = [e for e in sc.curve_els if e.what == 'dessin']
            self.assertEqual(sum(e.kind == 'ligne' for e in drawn), 4)              # les côtés du rectangle
            self.assertEqual(sum(e.kind == 'courbe' for e in drawn), 2)             # la Bézier, le cercle entier
            self.assertTrue(all(abs(float(z) - 20.0) < 1e-12 for e in drawn for z in e.pts[:, 2]))
            pts = [e for e in sc.point_els if e.ref and e.ref[0] == 'dessin']
            self.assertEqual(sorted({e.what for e in pts}), ['centre', 'noeud', 'poignee'])
            self.assertEqual(sum(e.what == 'noeud' for e in pts), 4 + 2 + 4)
            handles = sorted(tuple(np.round(e.pts[0], 6).tolist()) for e in pts if e.what == 'poignee')
            self.assertIn((10.0, 20.0, 20.0), handles)                              # poignées hors courbe de la Bézier
            self.assertIn((30.0, 20.0, 20.0), handles)
            centre = [e for e in pts if e.what == 'centre']
            self.assertEqual(len(centre), 1)
            self.assertTrue(np.allclose(centre[0].pts[0], (10, 24, 20), atol=1e-9))
            self.assertIsNone(mode.draw_tol)
            self.click((28, 22, 20))                                                # un nœud du dessin…
            self.assertEqual((mode.first.element.kind, mode.first.element.what), ('point', 'noeud'))
            v.set_view('face')
            self.click((20, 0, 10))                                                 # … et la face de devant de la pièce
            self.assertEqual(mode.second.element.kind, 'face')
            self.assertAlmostEqual(mode.result.distance, 22.0, delta=1e-9)
            v.set_view('dessus')
            self.click((30, 20, 20))                                                # une poignée hors courbe
            self.assertEqual(mode.first.element.what, 'poignee')
            self.assertIn('poignée', p.measure_bar.text.text())
            mode.reset()
            p.measure_bar.boxes['point'].setChecked(False)
            self.click((33, 22, 20))                                                # un côté du rectangle : une ligne
            self.assertEqual((mode.first.element.kind, mode.first.element.what), ('ligne', 'dessin'))
            self.click((20, 15, 20))                                                # la Bézier : une courbe
            self.assertEqual((mode.second.element.kind, mode.second.element.what), ('courbe', 'dessin'))
            u = np.linspace(0.0, 1.0, 20001)[:, None]                               # la Bézier exacte, très finement
            C = ((1 - u) ** 3 * np.array(bez.p0) + 3 * (1 - u) ** 2 * u * np.array(bez.p1)
                 + 3 * (1 - u) * u ** 2 * np.array(bez.p2) + u ** 3 * np.array(bez.p3))
            exact = float(np.hypot(np.clip(C[:, 0], 28.0, 38.0) - C[:, 0], 22.0 - C[:, 1]).min())
            self.assertEqual(mode.draw_tol, MM.FINE_TOL)                            # rééchantillonnée pour la mesure
            self.assertAlmostEqual(mode.result.distance, exact, delta=MM.FINE_TOL + 2e-5)
            a = 3.0 * math.cos(math.radians(45))
            self.click((10 - a, 24 + a, 20))                                        # le cercle, par son quart opposé
            self.assertEqual((mode.first.element.kind, mode.first.element.what), ('courbe', 'dessin'))
            self.assertAlmostEqual(mode.first.element.length(), 2 * math.pi * 3.0, delta=1e-3)   # le cercle entier
            self.click((20, 15, 20))                                                # deux courbes du dessin
            exact = float(np.linalg.norm(C - (10.0, 24.0), axis=1).min()) - 3.0
            self.assertAlmostEqual(mode.result.distance, exact, delta=2 * MM.FINE_TOL + 2e-5)
            self.assertIn('flèche 0,0001 mm', mode.text())                          # l'erreur est dite
            self.assertIn('courbe du dessin', mode.text())
            img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
            img.fill(0)
            blank = img.copy()
            mode.reset()
            q = QPainter(img)
            mode.paint(q)                                                           # le dessin est tracé par le mode
            q.end()
            self.assertNotEqual(img, blank)
            self.click((28, 22, 20))
            self.click((38, 28, 20))                                                # une mesure dans le dessin
            self.assertTrue(mode.result.ok)
            p.measure_bar.draw_box.setChecked(False)                                # case « Dessin » : plus offert…
            self.assertFalse(any(e.what == 'dessin' for e in mode.scene().curve_els))
            self.assertEqual((mode.first, mode.second, mode.result), (None, None, None))    # … ni tracé
            self.assertFalse(p.measure_bar.copy_btn.isEnabled())
            p.measure_bar.draw_box.setChecked(True)
            self.assertEqual(sum(e.what == 'dessin' for e in mode.scene().curve_els), 6)

            def nodes():
                return sorted(tuple(np.round(e.pts[0][:2], 6).tolist()) for e in mode.scene().point_els
                              if e.what == 'noeud' and e.ref[0] == 'dessin')
            # le dessin change pendant la mesure : la scène suit, la mesure qui portait sur lui est oubliée
            self.click((28, 22, 20))
            self.click((38, 28, 20))
            home = next(L for L in doc.layers if any(it is items[0] for it in L.items))
            moved = Shape(path=Path([polyline([(128, 22), (138, 22), (138, 28), (128, 28)], closed=True)]))
            home.items[[it is items[0] for it in home.items].index(True)] = moved   # objet remplacé (déplacé)
            items.append(moved)
            self.assertIn((128.0, 22.0), nodes())
            self.assertNotIn((28.0, 22.0), nodes())
            self.assertIsNone(mode.first)
            self.assertNotIn('Distance', p.measure_bar.text.text())
            moved.visible = False                                                   # objet masqué
            self.assertNotIn((128.0, 22.0), nodes())
            moved.visible = True
            from vectordrive.core.document import Group
            g = Group(children=[Shape(path=Path([polyline([(1, 1), (3, 1)])]))])
            doc.add(g)
            items.append(g)
            self.assertIn((3.0, 1.0), nodes())
            g.children.append(Shape(path=Path([polyline([(1, 2), (3, 2)])])))       # enfant ajouté à un groupe
            self.assertIn((3.0, 2.0), nodes())
            old_segs = MM.MAX_DRAW_SEGS, MM.MAX_DRAW_HARD
            try:                                                                    # dessin trop gros : dit en clair
                MM.MAX_DRAW_SEGS = 5
                mode.changed()
                sc = mode.scene()
                self.assertTrue(all(e.kind == 'ligne' for e in sc.curve_els if e.what == 'dessin'))
                self.assertTrue(any(e.what == 'dessin' for e in sc.curve_els))      # nœuds et segments droits
                self.assertIn((128.0, 22.0), nodes())
                self.assertIn('Dessin trop gros', p.measure_bar.text.text())
                self.assertIn('segments droits', p.measure_bar.text.text())
                MM.MAX_DRAW_HARD = 5
                mode.changed()
                self.assertFalse(any(e.ref and e.ref[0] == 'dessin' for e in mode.scene().point_els))
                self.assertIn('Dessin trop gros pour être accroché ici', p.measure_bar.text.text())
            finally:
                MM.MAX_DRAW_SEGS, MM.MAX_DRAW_HARD = old_segs
            mode.changed()
            for L in doc.layers:                                                    # calque masqué : plus offert
                if len(L.items) != layers.get(id(L), 0):
                    L.visible = False
            self.assertFalse(any(e.what == 'dessin' for e in mode.scene().curve_els))
        finally:
            v.model_dz = 0.0
            p.measure_bar.draw_box.setChecked(True)
            for L in doc.layers:
                L.visible = True
                L.items[:] = [it for it in L.items if not any(it is x for x in items)]


class Command(Window):
    def test_registered_with_its_icon_and_in_the_ribbon(self):
        from vectordrive.ui import icons
        from vectordrive.ui.main_window import MainWindow
        w = self.w
        self.assertIn('cam3d_measure', w.A, BEFORE)
        a = w.A['cam3d_measure']
        self.assertEqual(a.text(), 'Mesurer une distance (3D)')
        self.assertTrue(a.isCheckable())
        self.assertEqual(a.property('vd_key'), 'cam3d_measure')
        self.assertEqual(a.property('vd_icon'), 'cam3d_measure')                    # son icône à elle
        self.assertIn('cam3d_measure', icons.ICONS)
        self.assertEqual(icons.VARIANTES['cam3d_measure'][0], 'measure')
        self.assertFalse(a.icon().isNull())
        self.assertIn('Échap', a.toolTip())
        r = w.ribbon
        where = [r.tabText(t) for t in range(r.count()) if r.page(t) is not None
                 for g in r.page(t).groups() for b in g.buttons() if b.defaultAction() is a]
        self.assertEqual(where, ['Vue 3D', 'FAO 3D'])                              # 20/12
        import inspect
        self.assertIn("tr('Mesurer une distance (3D)')", inspect.getsource(MainWindow._cam3d_actions))
        self.assertEqual(self.p.measure_btn.property('vd_icon'), 'cam3d_measure')
        self.assertFalse(self.p.measure_btn.icon().isNull())

    def test_action_enters_and_leaves_the_mode(self):
        w, v = self.w, self.v
        w.set_view_mode('2d')
        w.A['cam3d_measure'].trigger()                                              # cochée : la vue 3D, le mode
        self.assertEqual(w.view_mode(), '3d')
        self.assertIsNotNone(v.measure3d)
        self.assertTrue(self.p.measure_btn.isChecked())
        w.A['cam3d_measure'].trigger()                                              # décochée : quitté
        self.assertIsNone(v.measure3d)
        self.assertFalse(self.p.measure_btn.isChecked())

    def test_texts_go_through_tr(self):
        from unittest import mock
        from vectordrive import i18n
        from vectordrive.ui import measure3d_mode as MM
        en = {'Distance {0} mm (ΔX {1} ; ΔY {2} ; ΔZ {3})': 'Distance {0} mm (ΔX {1}; ΔY {2}; ΔZ {3})',
              'Parallèles ; écart {0} mm': 'Parallel; {0} mm apart', 'Angle {0}°': 'Angle {0}°', 'sommet': 'vertex',
              'ligne': 'line', 'De : {0}': 'From: {0}', 'À : {0}': 'To: {0}',
              '{0} (longueur {1} mm)': '{0} (length {1} mm)'}
        a, b = M().line((0, 0, 0), (2, 0, 0)), M().line((0, 3, 0), (2, 3, 0))
        with mock.patch.object(i18n, '_table', en):
            lines = MM.measure_lines(M().distance(a, b), a, b)
        self.assertEqual(lines, ['Distance 3 mm (ΔX 0; ΔY 3; ΔZ 0)', 'Parallel; 3 mm apart',
                                 'From: line (length 2 mm)', 'To: line (length 2 mm)'])
        # texte copié (m3) : la virgule n'est que la décimale, les valeurs sont séparées par des points-virgules
        c = M().point((1.5, 2.25, 0.125))
        first = MM.measure_lines(M().distance(M().point((0, 0, 0)), c))[0]
        self.assertEqual(first, 'Distance 2,707 mm (ΔX 1,5 ; ΔY 2,25 ; ΔZ 0,125)')
        self.assertNotIn(', ', first)
        self.assertEqual(MM.fmt(-0.0001), '0')
        self.assertEqual(MM.fmt(12.3456), '12,346')
        self.assertEqual(len(MM.measure_lines(M().distance(a, M().curve([])))), 1)   # élément vide : dit, sans erreur


if __name__ == '__main__':
    unittest.main()
