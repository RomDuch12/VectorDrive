"""Round « nfao » (26/12) : gammes liées, enroulées ou multicopiées, fond plat d'une gravure 2,5D, panneaux d'un
parcours d'arcs. La matière est comptée ici, sur une carte de hauteurs à part, sans le code de `cam/` qui a tracé."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402

from vectordrive.cam import model as M, panels, strategies as S, wrap as WR  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

TAN = math.tan(math.radians(30))


def tools():
    return [M.CamTool(id='f', name='F2', number=2, diameter=2.0, stepover=0.5, step_down=1.0),
            M.CamTool(id='p', name='F1', number=3, diameter=1.0, stepover=0.5, step_down=1.0),
            M.CamTool(id='c', name='C', kind='conique', number=1, diameter=6.0, tip=0.2, angle=60.0, stepover=0.4,
                      step_down=1.0)]


def job(rects, *ops, together=False):
    """Un dessin de rectangles et ses opérations (chacune sur tous, `items` : les siens)."""
    d = Document()
    d.plate = Plate(width=70, height=50, x=0, y=0, thickness=10)
    shapes = [Shape(path=geom.Path([geom.rect(*r) for r in rects]))] if together else \
        [Shape(path=geom.Path([geom.rect(*r)])) for r in rects]
    for it in shapes:
        d.add(it)
    s = M.CamSetup()
    s.tools = tools()
    s.operations = [M.Operation(id=f'o{i}', items=[it.id for it in shapes], **o) for i, o in enumerate(ops)]
    S.clear_toolpath_cache()
    return d, s


class Matter:
    """La matière d'une fenêtre : ses hauteurs, creusées par l'outil à chaque avance."""

    def __init__(self, x0, y0, x1, y1, pas=0.1):
        self.X, self.Y = np.meshgrid(np.arange(x0, x1 + 1e-9, pas), np.arange(y0, y1 + 1e-9, pas))
        self.H, self.pas = np.zeros(self.X.shape), pas

    def cut(self, tp, tool):
        prev = None
        for m in tp.moves:
            assert not m.is_arc
            here = np.array((m.x, m.y, m.z))
            if prev is not None and m.kind != 'rapid':
                n = max(1, math.ceil(math.dist(prev[:2], here[:2]) / (self.pas / 2)))
                for k in range(n + 1):
                    self._stamp(prev + (here - prev) * k / n, tool)
            prev = here
        return self

    def _stamp(self, at, tool):
        r = tool.diameter / 2
        i = np.searchsorted(self.X[0], (at[0] - r, at[0] + r))
        j = np.searchsorted(self.Y[:, 0], (at[1] - r, at[1] + r))
        if i[0] == i[1] or j[0] == j[1]:
            return
        w = slice(*j), slice(*i)
        d = np.hypot(self.X[w] - at[0], self.Y[w] - at[1])
        z = at[2] + (np.maximum(0.0, d - tool.tip / 2) / TAN if tool.kind == 'conique' else 0.0)
        self.H[w] = np.where(d <= r + 1e-9, np.minimum(self.H[w], z), self.H[w])

    def play(self, setup, toolpaths):
        for tp in toolpaths:
            self.cut(tp, setup.tool(tp.tool_id))
        return self


POCKET = dict(kind='poche', tool_id='f', depth=0.8)
ENGRAVE = dict(kind='vcarve', tool_id='c', stepover_mm=0.15)


class Copies(unittest.TestCase):
    """Une opération multicopiée après une autre qui ne l'est pas : sa 2e copie est de la matière pleine."""

    def second(self, *ops):
        """Hauteurs de la 2e copie : le fond loin des bords, le pied de son bord gauche ; et les parcours."""
        d, s = job([(8, 8, 8, 6)], *ops)
        tps = S.compute_all(d, s)
        self.foot = Matter(38.3, 10, 38.8, 12).play(s, tps).H   # la copie : x 38 à 46, y 8 à 14
        return Matter(40, 10, 42, 12).play(s, tps).H, tps

    def test_gravures_liees(self):
        for more in ({}, {'vcarve_mode': 'contour'}, {'vcarve_edges_only': True, 'finish_rule': 877,
                                                      'finish_3d_only': True, 'depth': 0.8}):
            depth = more.get('depth', 0.4)
            with self.subTest(more):
                last = dict(ENGRAVE, copies_x=2, copies_dx=30.0, link_previous=True, **{'depth': 0.4, **more})
                H, _tps = self.second(POCKET, last)
                if 'finish_rule' not in more:            # (avant : 0, le brut intact)
                    self.assertLess(H.max(), -depth + 0.05)
                self.assertLess(self.foot.min(axis=1).max(), -depth + 0.05)   # le tour le long de ses bords

    def test_seulement_le_reste(self):
        """« Seulement le reste » d'une poche qui n'a pas ces copies : la 2e gardait tout son fond, sans un mot."""
        H, tps = self.second(POCKET, dict(POCKET, tool_id='p', rest_previous=True, copies_x=2, copies_dx=30.0))
        self.assertLess(H.max(), -0.79)
        self.assertTrue(any('non comptée' in w for w in tps[1].warnings), tps[1].warnings)

    def test_memes_copies(self):
        """Les mêmes copies aux deux : rien de plus qu'avant (le reste seul, aucun avis)."""
        two = dict(copies_x=2, copies_dx=30.0)
        _H, one = self.second(dict(POCKET), dict(POCKET, tool_id='p', rest_previous=True))
        H, tps = self.second(dict(POCKET, **two), dict(POCKET, tool_id='p', rest_previous=True, **two))
        self.assertLess(H.max(), -0.79)
        self.assertFalse(any('non comptée' in w for w in tps[1].warnings), tps[1].warnings)
        self.assertLessEqual(len(tps[1].moves), 2 * len(one[1].moves) + 4)

    def test_memoire(self):
        """Les copies de l'opération d'avant changent : la suivante suit, sans vider la mémoire des parcours."""
        d, s = job([(8, 8, 8, 6)], POCKET, dict(POCKET, tool_id='p', rest_previous=True, copies_x=2, copies_dx=30.0))
        S.compute_all(d, s)
        s.operations[0].copies_x, s.operations[0].copies_dx = 2, 30.0
        warm = S.compute_all(d, s)
        S.clear_toolpath_cache()
        cold = S.compute_all(d, s)
        self.assertEqual([(m.kind, m.x, m.y, m.z) for tp in warm for m in tp.moves],
                         [(m.kind, m.x, m.y, m.z) for tp in cold for m in tp.moves])


class Wrapped(unittest.TestCase):
    """Des opérations liées, enroulées sur la même pièce ronde (R 25, axe selon X à y = 25)."""
    R, Y0 = 25.0, 25.0

    def left(self, *ops, top=0.0):
        """Ce qui reste au plus au-dessus du fond demandé, au milieu de la forme enroulée (à 12 mm de côté). `top` : le
        Z de départ des opérations, le dessus du brut."""
        round_ = dict(wrap='cylindre_x', wrap_radius=self.R, wrap_origin=self.Y0, z_start=top)
        d, s = job([(12, 33, 6, 8)], *(dict(o, **round_) for o in ops))
        m = Matter(14, 34, 16, 39)
        sag = self.R - np.sqrt(self.R ** 2 - (m.Y - self.Y0) ** 2) - top
        m.H = -sag                                       # le brut est rond
        m.play(s, S.compute_all(d, s))
        v = self.Y0 + self.R * np.arcsin((m.Y - self.Y0) / self.R)   # la cote développée de chaque point
        far = (v > 34.5) & (v < 39.5)
        return float((m.H + sag)[far].max()) + ops[-1]['depth']

    def test_gravure_liee_a_une_plus_haute(self):
        """Avant : les parcours d'avant, lus enroulés donc plus bas que leur vraie profondeur, semblaient au fond."""
        for more in ({}, {'vcarve_mode': 'contour'}):
            with self.subTest(more):
                left = self.left(dict(ENGRAVE, depth=0.1), dict(ENGRAVE, depth=0.4, link_previous=True, **more))
                self.assertLess(left, 0.05)

    def test_finition_apres_une_poche_moins_profonde(self):
        for top in (0.0, 1.0, -1.0):
            with self.subTest(top):
                last = dict(ENGRAVE, depth=0.5, vcarve_edges_only=True, finish_rule=877, link_previous=True)
                self.assertLess(self.left(dict(POCKET, depth=0.3), last, top=top), 0.05)

    def test_z_de_depart(self):
        """Un dessus du brut à +1 ou −1 mm : la même reprise qu'à zéro (les parcours remis à plat, au Z réel)."""
        for top in (1.0, -1.0):
            with self.subTest(top):
                left = self.left(dict(ENGRAVE, depth=0.1), dict(ENGRAVE, depth=0.4, link_previous=True), top=top)
                self.assertLess(left, 0.05)


class Projected(unittest.TestCase):
    """Des opérations liées, projetées sur une pièce modelée dont le dessus est plat : ces parcours ne se remettent pas
    à plat ; le fond qu'ils ont fait doit rester repris comme avant la remise à plat des autres."""

    def play(self, rects, *ops):
        q = [(-9, -9, 0), (90, -9, 0), (90, 90, 0), (-9, 90, 0)]
        tris = np.array([[q[0], q[1], q[2]], [q[0], q[2], q[3]]], dtype=float)
        d, s = job(rects, *(dict(o, wrap='surface', wrap_model='x.stl') for o in ops))
        with mock.patch.object(WR, 'part_triangles', lambda _op: tris):
            return s, S.compute_all(d, s)

    def test_fond_repris(self):
        for more in ({}, {'finish_3d_only': True}):
            with self.subTest(more):
                s, tps = self.play([(8, 8, 8, 6)], dict(POCKET, depth=0.2), dict(
                    ENGRAVE, depth=0.4, vcarve_edges_only=True, finish_rule=877, link_previous=True, **more))
                self.assertLess(Matter(10, 10, 14, 12).play(s, tps).H.max(), -0.35)

    def test_reste_prismatique(self):
        rects = [(8, 10, 1.5, 4), (10.3, 10, 1.5, 4)]        # deux lettres, un écart où le premier cône n'entre pas
        relief = dict(kind='prismatique', depth=0.5)
        s, tps = self.play(rects, dict(relief, tool_id='c'), dict(relief, tool_id='c', prism_rest=True))
        self.assertFalse(any('rien à reprendre' in w for w in tps[1].warnings), tps[1].warnings)


class Floor(unittest.TestCase):
    """Le fond plat d'une gravure 2,5D, vidé à la pointe par anneaux."""

    def ridge(self, width, **more):
        d, s = job([(20, 15, width, 9)], dict(kind='vcarve', tool_id='c', depth=0.4, **more))
        tps = S.compute_all(d, s)
        m = Matter(20.4, 18.5, 19.6 + width, 19.5, pas=0.05).play(s, tps)   # loin des bouts, le pied des flancs exclu
        return float(m.H.max()) + 0.4, tps

    def test_pas_de_crete_au_milieu(self):
        """Avant : jusqu'à 0,19 mm au milieu, selon la largeur, là où le pas promet 0,02."""
        for width in (2.0, 2.4, 3.2, 3.3, 3.5):
            for more in ({}, {'vcarve_mode': 'contour'}, {'gravure_rule': 878}):
                with self.subTest(width=width, **more):
                    self.assertLess(self.ridge(width, **more)[0], 0.03)

    def test_fond_deja_plat(self):
        """Une largeur que les anneaux vident juste : aucune passe de plus que ses retraits."""
        from vectordrive.cam import advanced
        import shapely
        for width in (2.5, 3.1, 3.5):
            base = shapely.box(0, 0, width, 9).buffer(-0.33)
            fs = 2 * (0.1 + 0.02 * TAN)
            deep = (width - 0.66) / 2                    # la demi-largeur du fond
            self.assertLess(deep % fs, fs / 2)           # (au plus un demi-pas après le dernier retrait)
            self.assertEqual(len(advanced._floor_shells(base, fs, 8, 0.01)), len(S.concentric(base, fs, 0.01)))

    def test_coins(self):
        """Les coins des anneaux ne sont pas des bandes : pas de petite boucle à chacun."""
        from vectordrive.cam import advanced
        import shapely
        base = shapely.Polygon([(0, 0), (20, 0), (10, 14)])
        got = advanced._floor_shells(base, 0.22, 8, 0.01)
        self.assertTrue(all(len(shapely.get_parts(g)) == 1 for g in got))
        two = shapely.union_all([shapely.box(0, 0, 10, 10), shapely.box(9, 4, 20, 4.7)])   # une bande de 0,7 au bord
        got = advanced._floor_shells(two, 0.22, 8, 0.01)
        self.assertTrue(any(g.distance(shapely.Point(15, 4.35)) < 0.1 for g in got))


class Panels(unittest.TestCase):
    def test_cadre_des_arcs(self):
        """Un cercle entier, en quatre arcs partis de travers : son vrai cadre (avant : celui de ses cordes)."""
        a = [math.radians(20 + 90 * k) for k in range(5)]
        at = [(30 + 7 * math.cos(t), 20 + 7 * math.sin(t)) for t in a]
        for way in (1, -1):
            pts = at[::way]
            moves = [M.Move('rapid', *pts[0], 5.0), M.Move('plunge', *pts[0], -1.0)] + \
                [M.Move('arc_ccw' if way > 0 else 'arc_cw', *p, -1.0, 30.0, 20.0) for p in pts[1:]]
            self.assertTrue(moves[2].is_arc)
            tp = M.Toolpath(op_id='o', tool_id='f', moves=moves)
            for got, want in zip(panels.path_bounds([tp]), (23.0, 13.0, 37.0, 27.0)):
                self.assertAlmostEqual(got, want, 6)

    def test_trochoidal_en_un_seul_panneau(self):
        """Un seul panneau, au cadre d'office : le programme garde ses descentes (avant : une par boucle)."""
        d, s = job([(20, 15, 30, 20)], dict(kind='trochoidal', troch_geom='detourage', troch_rule=1, tool_id='f',
                                            side='exterieur', depth=2.0))
        tps = S.compute_all(d, s)
        plates = panels.plan(panels.path_bounds(tps), 1000.0, 1000.0)
        self.assertEqual(len(plates), 1)
        cut = panels.split(tps, plates, 0.0, s.tolerance)
        down = [sum(m.kind == 'plunge' for tp in got for m in tp.moves) for got in
                (tps, [tp for got in cut.values() for tp in got])]
        self.assertGreater(sum(m.is_arc for tp in tps for m in tp.moves), 100)
        self.assertLessEqual(down[1], 2 * down[0] + 2)


if __name__ == '__main__':
    unittest.main()
