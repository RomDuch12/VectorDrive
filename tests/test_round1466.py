"""Round « vfao » (demande du 24/12 : vitesse de la FAO hors trochoïdal) : les mêmes parcours, au bit près, en moins de
calcul — régions rentrées une fois par opération, morceaux voisins seulement, zones vidées qui servent, parcours gardés
pour toutes les opérations du dessin, distances et cartes par le moteur natif (`cam/usin_native.py`)."""
import copy
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import advanced as A, model as M, strategies as S, usin_native as U  # noqa: E402
from vectordrive.core import geom, progress  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

NATIF = 'moteur natif sans ces fonctions : repli Python seul'


def python():
    """Le code Python, comme sans moteur natif."""
    return mock.patch.object(U, 'NATIVE', None)


def etoile(r, x, y, R, n=40):
    pts = [(x + R * (.7 + .3 * math.sin(5 * t) + r.uniform(-.02, .02)) * math.cos(t),
            y + R * (.7 + .3 * math.sin(5 * t)) * math.sin(t)) for t in (2 * math.pi * k / n for k in range(n))]
    c = [geom.Contour([geom.Line(a, b) for a, b in zip(pts, pts[1:] + pts[:1])], closed=True)]
    return geom.Path(c + [geom.circle((x, y), R * .2)])


def job(n=6, *ops):
    r = random.Random(n)
    d, s = Document(), M.CamSetup()
    for k in range(n):
        d.add(Shape(path=etoile(r, (k % 4) * 11.0, (k // 4) * 11.0, 5.0), tool=1))
    s.tools = [M.CamTool(id='f', name='F', number=1, diameter=1.0, step_down=.5, stepover=.4, cut_length=8),
               M.CamTool(id='c', name='C', number=2, kind='conique', diameter=6.0, angle=60.0, tip=.1, step_down=1.0,
                         cut_length=8)]
    s.operations = [M.Operation(name=f'o{k}', **o) for k, o in enumerate(ops)]
    d.extra['fao'] = s.to_dict()
    return d, s


def suite(tps):
    return [[(m.kind, m.x, m.y, m.z, m.cx, m.cy, m.fin) for m in t.moves] for t in tps]


def calcul(d, s):
    d.extra['fao'] = s.to_dict()
    return S.compute_all(d, s)


def regions():
    """Régions à trous, à sommets et bords posés sur les lignes de la grille, loin de l'origine."""
    r = random.Random(4)
    out = [shapely.box(0, 0, 4, 3), shapely.Polygon([(0, 0), (4, 0), (4, 4), (2, 2), (0, 4)]),
           shapely.box(0, 0, 9, 9) - shapely.box(2, 2, 5, 7),
           shapely.MultiPolygon([shapely.box(0, 0, 2, 2), shapely.box(3, 1, 6, 5)])]
    for _ in range(12):
        x, y = r.uniform(-9, 9), r.uniform(-9, 9)
        g = shapely.Point(x, y).buffer(r.uniform(1, 5), quad_segs=r.randrange(1, 9))
        out.append(g - shapely.Point(x + .5, y).buffer(.8))
    return out + [shapely.transform(g, lambda c: c + 1e5) for g in out[:6]]


class Natif(unittest.TestCase):
    def setUp(self):
        if not U.ready():
            self.skipTest(NATIF)

    def test_distance_aux_parois(self):
        r = np.random.default_rng(3)
        for g in regions():
            x0, y0, x1, y1 = g.bounds
            P = np.column_stack((r.uniform(x0 - 3, x1 + 3, 500), r.uniform(y0 - 3, y1 + 3, 500)))
            P = np.concatenate([P, shapely.get_coordinates(g), [[x0 - 400.0, y0]]])
            self.assertTrue(np.array_equal(U.distances(P, g), shapely.distance(shapely.points(P), g.boundary)))

    def test_points_d_une_grille(self):
        for g in regions():
            x0, y0, x1, y1 = g.bounds
            for pas in (1.0, .5, .13):                   # 1 et 0,5 : des points juste sur les bords et les sommets
                xs, ys = np.arange(x0 - 1, x1 + 1, pas), np.arange(y0 - 1, y1 + 1, pas)
                X, Y = np.meshgrid(xs, ys)
                self.assertTrue(np.array_equal(U.inside(g, xs, ys), shapely.contains_xy(g, X, Y)))

    def test_compensation(self):
        r = np.random.default_rng(5)
        for kind in ('fraise', 'boule', 'conique'):
            t = M.CamTool(kind=kind, diameter=1.4, angle=60.0, tip=.1)
            H = np.where(r.random((41, 57)) < .3, 0.0, -r.random((41, 57)))
            H[3:6] = -0.0
            a = A.compensate(H, .1, t)
            with python():
                b = A.compensate(H, .1, t)
            self.assertEqual(a.tobytes(), b.tobytes(), kind)                     # signe des zéros compris

    def test_compensation_annulable(self):
        with mock.patch.object(U, 'BAND', 1), mock.patch.object(progress, 'step', side_effect=KeyError):
            with self.assertRaises(KeyError):
                A.compensate(np.zeros((9, 9)), .1, M.CamTool(kind='boule', diameter=.5))

    def test_laisse_au_python(self):
        self.assertIsNone(U.distances(np.array([[math.nan, 0.0]]), shapely.box(0, 0, 1, 1)))
        self.assertIsNone(U.distances(np.array([[0.0, 0.0]]), shapely.LineString([(0, 0), (1, 1)])))
        self.assertIsNone(U.compensate(np.full((5, 5), math.nan), 1, .1, lambda d: d))
        self.assertIsNone(U.inside(shapely.box(0, 0, 1, 1), np.array([1.0, 0.0]), np.array([0.0])))

    def test_memes_parcours_que_le_repli(self):
        ops = [dict(kind='vcarve', tool_id='c', depth=.8, vcarve_mode='axe'),
               dict(kind='finition25d', tool_id='c', ref_tool_id='c', depth=.5, resolution=.2)]
        d, s = job(3, *ops)
        a = suite(calcul(d, s))
        S.clear_toolpath_cache()
        with python():
            b = suite(calcul(d, s))
        self.assertTrue(all(a))
        self.assertEqual(a, b)


class Morceaux(unittest.TestCase):
    def test_retraits_coupes_par_forme(self):
        """Mêmes anneaux, partant des mêmes points, que l'intersection avec tout le dessin ; collections comprises."""
        r = random.Random(8)
        vus = set()
        for _ in range(25):
            reg = shapely.union_all([shapely.Point(r.uniform(0, 40), r.uniform(0, 40)).buffer(r.uniform(2, 5), 5)
                                     for _ in range(9)])
            parts = [p for p in getattr(reg, 'geoms', [reg])]
            shells = [reg.buffer(-.4), reg.buffer(-1.1)]
            restes = [shapely.LineString(p.exterior.coords[:5]) for p in parts[:2]]
            shells.append(shapely.geometrycollections([*shapely.get_parts(shells[0]), *restes]))
            cut = S._shell_cuts(shells)
            for k, s in enumerate(shells):
                vus.add(s.geom_type)
                for p in parts:
                    got, want = ([q for q in getattr(g, 'geoms', [g]) if q.geom_type == 'Polygon' and not q.is_empty]
                                 for g in (cut(k, p), s.intersection(p)))
                    self.assertEqual([q.wkb for q in got], [q.wkb for q in want])
        self.assertIn('GeometryCollection', vus)

    def test_reperes_voisins(self):
        r = random.Random(2)
        marks = [(r.uniform(0, 100), r.uniform(0, 100)) for _ in range(300)]
        pts = [(20, 20), (45, 22), (40, 50), (20, 20)]
        got = S.manual_tab_intervals(pts, marks, 2.0, 1.5)
        with mock.patch.object(S, '_marks_around', lambda ring, m, near: m):
            self.assertEqual(got, S.manual_tab_intervals(pts, marks, 2.0, 1.5))
        self.assertTrue(got)

    def test_trous_au_plus_proche(self):
        r = random.Random(6)
        for grille in (True, False):                     # une grille : beaucoup de distances égales
            holes = [(k % 15 * 5.0, k // 15 * 5.0, 1.0) if grille else (r.uniform(0, 90), r.uniform(0, 90), 1.0)
                     for k in range(200)]
            holes += holes[:3]                           # trous superposés
            rest, pos, want = list(holes), (12.0, 7.0), []
            while rest:
                h = min(rest, key=lambda c: math.dist(c[:2], pos[:2]))
                rest.remove(h)
                want.append(h)
                pos = h
            self.assertEqual(list(S._near_order(holes, (12.0, 7.0))), want)

    def test_region_rentree_une_fois(self):
        d, s = job(8, dict(kind='contour', tool_id='f', depth=1.0, lead_in=.5, lead_out=.5))
        ids = []
        vrai = S._lead_sides

        def compte(region):
            got = vrai(region)
            ids.append(id(got[1]))
            return got
        with mock.patch.object(S, '_lead_sides', compte):
            calcul(d, s)
        self.assertGreater(len(ids), 8)
        self.assertLess(len(set(ids)), len(ids) / 4)
        self.assertIsNone(S._SIDES.get())                # rien n'est gardé après le calcul


class Zones(unittest.TestCase):
    POCHE = dict(kind='poche', tool_id='f', depth=1.0)
    CONTOUR = dict(kind='contour', tool_id='f', depth=1.0, safe_z_faced=.5)

    def zones(self, *ops, **k):
        d, s = job(3, *ops)
        S.clear_toolpath_cache()
        with mock.patch.object(S, 'faced_zone', wraps=S.faced_zone) as f:
            tps = calcul(d, s)
        return f.call_count, suite(tps), d, s

    def test_seulement_celles_qui_servent(self):
        self.assertEqual(self.zones(self.POCHE)[0], 0)                           # une poche seule
        self.assertEqual(self.zones(dict(self.CONTOUR), self.POCHE)[0], 0)       # rien après elle
        self.assertGreater(self.zones(self.POCHE, self.CONTOUR)[0], 0)

    def test_memes_liaisons(self):
        tout = lambda setup, tps: set(range(len(tps)))   # noqa: E731 — l'ancien calcul : toutes les zones
        for ops in ([self.POCHE, self.CONTOUR], [self.POCHE, dict(kind='instruction'), self.CONTOUR],
                    [self.CONTOUR, self.POCHE, dict(self.POCHE, safe_z_faced=.5), self.CONTOUR],
                    [self.POCHE, dict(self.CONTOUR, enabled=False), dict(self.CONTOUR, safe_z_faced=0.0)]):
            a = self.zones(*ops)[1]
            with mock.patch.object(S, '_useful_zones', tout):
                self.assertEqual(a, self.zones(*ops)[1])


class Memoire(unittest.TestCase):
    def ops(self, n=60):
        return [dict(kind=('contour', 'poche', 'gravure')[k % 3], tool_id='f', depth=.3 + k / 100) for k in range(n)]

    def test_toutes_les_operations_gardees(self):
        d, s = job(2, *self.ops())
        S.clear_toolpath_cache()
        calcul(d, s)
        calcul(d, s)
        self.assertEqual((S.LAST_RUN['reused'], S.LAST_RUN['computed']), (60, 0))

    def test_jamais_de_parcours_perime(self):
        """Après chaque changement, le même résultat qu'une mémoire vide."""
        d, s = job(2, *self.ops(40))
        calcul(d, s)

        def outil():
            s.tools[0].diameter = .8

        def forme():
            sh = d.layers[0].items[0]
            sh.path = geom.Path([geom.circle((3.0, 3.0), 4.0)])

        def ordre():
            s.operations.insert(1, s.operations.pop(30))
        for change in (lambda: setattr(s.operations[7], 'depth', .9),
                       lambda: setattr(s.operations[4], 'enabled', False),
                       lambda: setattr(s.operations[9], 'safe_z_faced', .5), outil, forme, ordre):
            change()
            a = suite(calcul(d, s))
            S.clear_toolpath_cache()
            self.assertEqual(a, suite(calcul(d, s)))

    def test_borne(self):
        d, s = job(1, *self.ops(50))
        S.clear_toolpath_cache()
        calcul(d, s)
        s.operations = s.operations[:5]
        for k in range(8):
            for o in s.operations:
                o.depth += .01
            calcul(d, s)
        self.assertLessEqual(len(S._TP_CACHE), S.TP_CACHE_MAX)
        with mock.patch.object(S, 'TP_CACHE_MOVES', 1000):
            calcul(*job(2, *self.ops(12)))
            self.assertLessEqual(sum(len(t.moves) for t in S._TP_CACHE.values()), 1000)
        S.clear_toolpath_cache()


class Copies(unittest.TestCase):
    def test_multicopie(self):
        base = [M.Move('rapid', 0.0, 0.0, 5.0), M.Move('feed', 1.0, 2.0, -1.0, 9.0, 9.0),
                M.Move('arc_cw', 3.0, 2.0, -1.0, 2.0, 2.0), M.Move('feed', 4.0, 2.0, -1.0, fin=True)]
        base[1].passe = 4                                # une marque posée sur un mouvement reste sur ses copies
        tp = M.Toolpath(op_id='o', tool_id='f')
        tp.moves = copy.deepcopy(base)
        d, s = job(1, dict(kind='gravure', tool_id='f', copies_x=3, copies_y=2, copies_dx=20.0, copies_dy=30.0))
        S._multicopy(d, s.operations[0], tp, 5.0)
        self.assertEqual(len(tp.moves), 6 * 4 + 5 * 2)
        got = tp.moves[6:10]                             # la deuxième copie, à 20 mm
        self.assertEqual([(m.kind, m.x, m.y, m.z, m.cx, m.cy, m.fin, getattr(m, 'passe', None)) for m in got],
                         [('rapid', 20.0, 0.0, 5.0, 0.0, 0.0, False, None),
                          ('feed', 21.0, 2.0, -1.0, 9.0, 9.0, False, 4),
                          ('arc_cw', 23.0, 2.0, -1.0, 22.0, 2.0, False, None),
                          ('feed', 24.0, 2.0, -1.0, 0.0, 0.0, True, None)])
        self.assertEqual(len(vars(base[0])), 7)          # (un champ de plus à `Move` : à recopier dans `_multicopy`)


if __name__ == '__main__':
    unittest.main()
