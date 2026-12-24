"""Round « v3d » (demande du 24/12 : « invest debug improve réecrit en rust en autonomie ») : la 3D et les images par le
moteur natif (`core/vol_native.py`) rendent les mêmes résultats, au bit près, que le code Python : maillages, cartes de
hauteurs, distances, STEP, vectorisation ; le raccord des traits et les couleurs d'une image ne refont plus le même
travail."""
import math
import os
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402

from vectordrive.cam import advanced as A  # noqa: E402
from vectordrive.core import faces3d as F, fitcurve as FC, pick3d as PK, solids as S, trace as T  # noqa: E402
from vectordrive.core import vol_native as VN  # noqa: E402
from vectordrive.io import model3d  # noqa: E402
from vectordrive.io.neostep import step3d, stepread  # noqa: E402
from vectordrive.io.neostep.dxfimport import Cancelled  # noqa: E402

NATIF = 'moteur natif sans la 3D et les images : repli Python seul'
PIECES = pathlib.Path(__file__).resolve().parent / 'sc3d'


def python():
    """Le code Python, comme sans moteur natif."""
    return mock.patch.object(VN, 'NATIVE', None)


def plat(x):
    """Une forme comparable au bit près."""
    if isinstance(x, np.ndarray):
        return str(x.dtype), x.shape, x.tobytes()
    if isinstance(x, float):
        return x.hex()
    if isinstance(x, dict):
        return [(k, plat(v)) for k, v in x.items()]
    if isinstance(x, (list, tuple)):
        return [type(x).__name__] + [plat(v) for v in x]
    if hasattr(x, 'segments'):
        return x.closed, [(type(s).__name__, repr(s)) for s in x.segments]
    return type(x).__name__, repr(x)


def soupe(r, n=300):
    """Un maillage quelconque : triangles voisins, isolés, aplatis, verticaux, répétés."""
    V = np.round(r.uniform(-20, 20, (60, 3)), 3)
    V[:20, 2] = 0.0
    t = V[r.integers(0, 60, (n, 3))]
    t[::17, 2] = t[::17, 1]                              # aplatis
    t[5::23, :, 0] = t[5::23, :1, 0]                     # verticaux
    t[7::31] = t[0]
    return t


def tache(r, h=70, w=90, flou=2):
    g = r.random((h, w))
    for _ in range(flou):
        g = (g + np.roll(g, 1, 0) + np.roll(g, 1, 1) + np.roll(g, -1, 0)) / 4
    return g


def raccorde_avant(paths, max_turn=45.0):
    """`trace.join_straight` d'avant : tout relu à chaque raccord."""
    paths = [(np.asarray(p), c) for p, c in paths]
    lim = -math.cos(math.radians(max_turn))

    def outward(p, at_end):
        k = min(6, len(p) - 1)
        a, b = (p[-1], p[-1 - k]) if at_end else (p[0], p[k])
        n = math.hypot(*(b - a))
        return (b - a) / n if n > 0 else None
    while True:
        ends = {}
        for i, (p, closed) in enumerate(paths):
            if not closed and len(p) >= 2:
                ends.setdefault(tuple(p[0]), []).append((i, False))
                ends.setdefault(tuple(p[-1]), []).append((i, True))
        best = None
        for lst in ends.values():
            for x in range(len(lst)):
                for y in range(x + 1, len(lst)):
                    (i, ei), (j, ej) = lst[x], lst[y]
                    if i == j:
                        continue
                    da, db = outward(paths[i][0], ei), outward(paths[j][0], ej)
                    if da is None or db is None:
                        continue
                    cos = float(np.dot(da, db))
                    if cos < lim and (best is None or cos < best[0]):
                        best = (cos, i, ei, j, ej)
        if best is None:
            return paths
        _cos, i, ei, j, ej = best
        pi = paths[i][0] if ei else paths[i][0][::-1]
        pj = paths[j][0][::-1] if ej else paths[j][0]
        merged = np.vstack([pi, pj[1:]])
        closed = bool(np.allclose(merged[0], merged[-1])) and len(merged) > 3
        paths = [x for k, x in enumerate(paths) if k not in (i, j)] + [(merged[:-1] if closed else merged, closed)]


class Pareil(unittest.TestCase):
    def pareil(self, f, msg=None):
        """`f` rend la même chose avec et sans le moteur natif."""
        a = f()
        with python():
            b = f()
        self.assertEqual(plat(a), plat(b), msg)
        return a


@unittest.skipUnless(VN.NATIVE is not None, NATIF)
class Natif(Pareil):
    def test_probe(self):
        """Les fonctions de calcul du moteur donnent les bits de `math` et de `numpy` sur ce poste."""
        self.assertTrue(VN.ready())

    def test_mesh(self):
        r = np.random.default_rng(1)
        for k in range(12):
            t = soupe(r, (1, 2, 40, 300)[k % 4])
            for f in (F.merged_vertices, F.segment, F.bodies, model3d.sharp_edges,
                      lambda q: F._edge_pairs(F.merged_vertices(q)[1]),
                      lambda q: F.segment(q, groups=F.bodies(q)), lambda q: model3d.sharp_edges(q.astype(np.float32))):
                self.pareil(lambda: f(t))
        self.assertTrue(F.merged_vertices(t)[1].flags.writeable)
        self.pareil(lambda: F.segment(np.zeros((0, 3, 3))))

    def test_mesh_large(self):
        """Au-delà des petits tris : le tri par paquets de chiffres."""
        r = np.random.default_rng(2)
        t = r.integers(-9, 9, (30_000, 3, 3)) * 0.5
        self.pareil(lambda: F.segment(t))
        self.pareil(lambda: F.bodies(t + np.arange(30_000)[:, None, None] % 7 * 50))
        codes = r.integers(0, 2 ** 62, 9000)
        codes[::3] = codes[0]
        _u, first, inv = np.unique(codes, return_index=True, return_inverse=True)
        got = VN.unique(codes)
        self.assertTrue(np.array_equal(got[0], first) and np.array_equal(got[1], inv))
        self.assertIsNone(VN.unique(np.array([3, -1])))
        self.assertIsNone(VN.edges(np.array([[0, 1, 2 ** 40]])))

    def test_heights(self):
        r = np.random.default_rng(3)
        for k in range(10):
            t = soupe(r, 80) * (1.0, 0.01, 30.0)[k % 3]
            res = float(np.ptp(t)) / (40, 173, 7)[k % 3]
            lo, n = t.reshape(-1, 3).min(axis=0), (60, 200, 9)[k % 3]
            for x0, y0 in ((lo[0] - res, lo[1] - res), (lo[0] + 5 * res, lo[1] + 3 * res)):          # aussi rognée
                self.assertEqual(plat(VN.heightmap(t, x0, y0, n, n - 2, res)),
                                 plat(A.heightmap_from_triangles(t, x0, y0, n, n - 2, res)))
            self.pareil(lambda: S.heights([SimpleNamespace(triangles=lambda: t, is_empty=lambda: False)], res))
        t[3, 1, 2] = np.nan                               # au code Python de faire
        self.assertIsNone(VN.NATIVE.vol_heightmap(t, 0.0, 0.0, 9, 9, 1.0))

    def test_distance(self):
        r = np.random.default_rng(4)
        for k in range(8):
            t = soupe(r, (1, 30, 400)[k % 3])
            p = np.concatenate([r.uniform(-60, 60, (90, 3)), t[r.integers(0, len(t), 40), 0],
                                t[r.integers(0, len(t), 40)].mean(axis=1)])
            self.pareil(lambda: S.surface_distance(p, t))
        self.pareil(lambda: S.surface_distance(np.zeros((0, 3)), t))
        p[3, 1] = np.inf
        self.assertIsNone(VN.surface(p, t, np.arange(len(p)), 1.0, 32))

    def test_step_files(self):
        for f in sorted(PIECES.glob('*.step')):
            def lire():
                m = step3d.lire_modele(str(f))
                return [m.triangles, m.couleurs, m.face_de, m.aretes, m.notes, m.corps]
            self.pareil(lire, f.name)

    def test_step_text(self):
        """Chaînes, commentaires, entités complexes, nombres à trous, entités abîmées."""
        corps = """#1=CARTESIAN_POINT('l''axe (; #9',(1.,-2.5E-3,.5));#2 = ( A(1) B((),$,*) ) ;
#3=X(.T.,.F_1.,#12,NOM,NOM(3));#4=;#5=(1,2);#6=Y(1;#7=Z(;));
#8=(A(1),3);=9;#10=X(+5,-.5e+2,1e5x,..T.);#11=();#1=REPRIS(1e999);/*vu*/#13=NOM;
ENDSEC;#14=TROP();"""
        for txt in (corps, corps.replace('ENDSEC', 'SUITE'), corps[:60], "#1=A('sans fin);", "#1=A(1);é#2=B('é');",
                    '#1=' + 'A(' * 150 + ')' * 150 + ';#2=B();', '#99999999999999999999=A();', ''):
            self.pareil(lambda: stepread.lire_entites("ISO-10303-21;HEADER;x('DATA;');ENDSEC;DATA;" + txt))

    def test_step_cancel(self):
        for f in (Natif.nullcontext, python):
            with f(), self.assertRaises(Cancelled):
                stepread.lire_entites('DATA;#1=A();ENDSEC;', lambda part, texte: False)
        vus = []
        stepread.lire_entites('DATA;' + "#1=A('é');" * 60_000 + 'ENDSEC;', lambda part, texte: vus.append(part))
        self.assertTrue(len(vus) >= 3 and vus == sorted(vus) and vus[-1] <= 0.7)

    @staticmethod
    def nullcontext():
        import contextlib
        return contextlib.nullcontext()

    def test_bspline(self):
        r = np.random.default_rng(6)
        for pu, pv in ((1, 1), (3, 2), (5, 3)):
            nu, nv = pu + 3, pv + 4
            U = np.r_[np.zeros(pu), np.sort(np.r_[0, 0.4, 0.4, 1][:nu - pu + 1]), np.ones(pu)]
            V = np.r_[np.zeros(pv), np.linspace(0, 1, nv - pv + 1), np.ones(pv)]
            P, W = r.uniform(-9, 9, (nu, nv, 3)), r.uniform(0.5, 2, (nu, nv))
            uv = np.concatenate([r.uniform(-0.1, 1.1, (200, 2)), [[0, 0], [1, 1], [0.4, 0.25]]])
            self.pareil(lambda: step3d._eval_bspline_surface(pu, pv, P, W, U, V, uv))
        self.assertIsNone(VN.bspline(pu, pv, P, W, U[::-1].copy(), V, uv))

    def test_seam(self):
        """Un sommet au bord reprend le point de l'arête : couture, multiples de la période, demi-arrondis."""
        r = np.random.default_rng(7)
        for P, Pv in ((0.0, 0.0), (2 * math.pi, 0.0), (31.4159, 7.5)):
            bord = np.round(r.uniform(-9, 9, (60, 2)), 3)
            bord[:9, 0] = [0.0, P, -P, P - 4e-8, 5e-8, -5e-8, 1.00000005, 2.5e-7, 3.5e-7]
            UV = np.concatenate([bord + [P, -Pv], bord + 3e-8, r.uniform(-9, 9, (50, 2))])
            param = SimpleNamespace(periode_u=P, periode_v=Pv, uv=lambda q: q[:, :2].copy(),
                                    point=lambda q: np.c_[q, np.zeros(len(q))])
            boucles = [(np.c_[bord[:40], np.arange(40.0)], None), (np.c_[bord[30:], np.arange(30.0)], None), ([], None)]
            self.pareil(lambda: step3d._sur_le_bord(param, boucles, UV.copy()))

    def test_images(self):
        r = np.random.default_rng(8)
        for k in range(8):
            g = tache(r, 30 + 11 * k, 80 - 7 * k, k % 4)
            for q in ({}, dict(curvature=True), dict(tolerance=0.1, speckle=0.0), dict(tolerance=3.0, segment=4.0)):
                self.pareil(lambda: T.trace(g, T.TraceSpec(**q)))
            self.pareil(lambda: T.trace_centerline(g, T.TraceSpec()))
            ink = g < 0.5
            self.pareil(lambda: [T.thin(ink), T.skeleton_paths(T.thin(ink), 4.5), T.skeleton_paths(ink, 0.0)])
        for ink in (np.zeros((5, 5), bool), np.ones((5, 4), bool), np.ones((1, 1), bool), np.ones((7, 9), bool)[:, ::2]):
            self.pareil(lambda: T._trace_ink(ink, T.TraceSpec(speckle=0.0)))
            self.pareil(lambda: T.thin(ink))

    def test_too_detailed(self):
        with mock.patch.object(T, 'MAX_EDGES', 50), self.assertRaises(ValueError):
            T._trace_ink(np.indices((20, 20)).sum(0) % 2 == 0, T.TraceSpec())

    def test_rdp(self):
        r = np.random.default_rng(9)
        for k in range(30):
            p = np.cumsum(r.normal(size=(2 + 9 * k, 2)), axis=0)
            if k % 3 == 0:
                p[-1] = p[0]                             # bouts confondus
            self.pareil(lambda: T._rdp(p, 0.7))
        p[1, 0] = np.nan
        self.assertIsNone(VN.rdp(p, 0.7))

    def test_fit(self):
        r = np.random.default_rng(10)
        for k in range(60):
            n = (2, 3, 9, 140, 300)[k % 5]
            t = np.linspace(0, 5, n)
            p = np.c_[30 * np.cos(t) + r.normal(size=n) * (k % 3) * 0.2, 20 * np.sin(1.7 * t)]
            if k % 7 == 0:
                p[n // 2] = p[n // 2 - 1]
            self.pareil(lambda: FC._fit_run(p.tolist(), (0.01, 0.4)[k % 2]))
        for p in (np.zeros((5, 2)), np.full((4, 2), 1e12)):          # confondus, démesurés : au code Python
            self.assertIsNone(VN.fit(p, (1.0, 0.0), (0.0, 1.0), 0.1))


class SansRefaire(Pareil):
    def test_unique_rows(self):
        """Une étendue qui ne tient pas dans 62 bits d'un coup : même résultat que numpy, sans son tri de lignes."""
        r = np.random.default_rng(11)
        for span in ((9, 9, 9), (10 ** 8, 10 ** 8, 10 ** 7), (10 ** 9, 10 ** 9, 10 ** 12), (10 ** 11, 10 ** 11, 5)):
            k = np.stack([r.integers(-s, s, 500) for s in span], axis=1)
            k[::4] = k[1]
            want = np.unique(k, axis=0, return_index=True, return_inverse=True)
            for how in (Natif.nullcontext, python):
                with how():
                    got = F.unique_rows(k, first=True)
                self.assertTrue(np.array_equal(got[0], want[0]) and np.array_equal(got[2], want[1])
                                and np.array_equal(got[1], want[2].ravel()), span)

    def test_join_straight(self):
        """Même raccord qu'avant : égalités (droites exactes), boucles refermées, branches courtes, demi-tours."""
        r = np.random.default_rng(12)
        for k in range(60):
            noeuds = r.integers(0, 4 + k % 5, (9, 2)).astype(float) * 10
            paths = []
            for _ in range(5 + k % 25):
                a, b = noeuds[r.integers(0, 9, 2)]
                n = int(r.integers(1, 9))
                p = a + (b - a) * np.linspace(0, 1, n + 1)[:, None]
                if k % 2:
                    p[1:-1] += r.integers(-1, 2, (n - 1, 2))
                paths.append((p, bool(r.random() < 0.1)))
            self.assertEqual(plat(T.join_straight(paths, 45.0 + k % 3 * 20)),
                             plat(raccorde_avant(paths, 45.0 + k % 3 * 20)), k)
        self.assertEqual(T.join_straight([]), [])

    def test_join_is_not_quadratic(self):
        """Mille branches en croix : chaque embranchement n'est plus revu à chaque raccord."""
        paths = []
        for i in range(250):
            c = np.array([i * 20.0, 0.0])
            paths += [(c + np.outer(np.arange(8.0), d), False) for d in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        with mock.patch.object(T.np, 'dot', wraps=np.dot) as dot:
            self.assertEqual(len(T.join_straight(paths)), 500)
        self.assertLess(dot.call_count, 6000)             # il y en avait des centaines de milliers

    def test_colors(self):
        """Calculées une fois par couleur d'une image 8 bits, au lieu d'une fois par pixel : mêmes couleurs, mêmes zones."""
        r = np.random.default_rng(13)
        rgb = np.repeat(np.repeat(r.integers(0, 256, (9, 12, 3)), 7, 0), 7, 1) / 255.0
        self.assertEqual(plat(T._palette(rgb)[0][T._palette(rgb)[1]]), plat(rgb))
        masque = r.random(rgb.shape[:2]) > 0.1
        for m in (None, masque):
            a = T.find_colors(rgb, 5, m)
            with mock.patch.object(T, '_palette', return_value=None):
                b = T.find_colors(rgb, 5, m)
            self.assertEqual(plat(a), plat(b))
        for autre in (rgb + 1e-9, rgb * 1.5, rgb - 0.5):
            self.assertIsNone(T._palette(autre))

    def test_round_key(self):
        for p in ((1.5e-6, 2.5e-6, -0.5e-6), (1e9, -3.25, 0.0), np.array([[7.0, 8.0, 9.0, 1.0]])):
            q = np.round(np.asarray(p, float).reshape(-1)[:3] / 1e-6)
            got = PK._round_key(p)
            self.assertEqual(got, tuple(int(v) for v in q))
            self.assertTrue(all(type(v) is int for v in got))
        with self.assertRaises(ValueError):
            PK._round_key((math.nan, 0, 0))

    def test_deepest(self):
        """La légende relit la profondeur quand les mouvements changent, pas à chaque image."""
        from vectordrive.ui.view3d import View3D
        M = SimpleNamespace

        class Lus(list):
            fois = 0

            def __iter__(self):
                Lus.fois += 1
                return super().__iter__()
        tp = M(moves=Lus([M(z=-9.0, kind='rapid'), M(z=-2.0, kind='cut'), M(z=1.0, kind='cut')]))
        vue = M(_deep=([], [], 0.0))
        for _ in range(3):
            self.assertEqual(View3D._deepest(vue, [tp]), -2.0)
        self.assertEqual(Lus.fois, 1)
        tp.moves.append(M(z=-4.0, kind='cut'))
        self.assertEqual(View3D._deepest(vue, [tp]), -4.0)
        tp.moves = [M(z=-3.0, kind='cut')] * 4
        self.assertEqual(View3D._deepest(vue, [tp]), -3.0)
        self.assertEqual(View3D._deepest(vue, []), 0.0)


if __name__ == '__main__':
    unittest.main()
