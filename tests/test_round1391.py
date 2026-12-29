"""Round rpoints (demande du 16/12) — Mode Point :
1. « Alt+H Alt+V fonctionne aussi avec les points hors courbe » : Aligner H et Aligner V sur des poignées de tangente
   et des contrôles de conique, seuls, à plusieurs ou mêlés à des points en courbe ; la tangente d'un point lisse reste
   alignée ; une poignée ne se confond jamais avec son point.
2. « Supprimer un point hors courbe ne supprime pas ses voisins hors courbe lié (si nécessaire on les lie au nouveau
   proche après suppression) » : seul le point choisi part, la forme reste valide ; réglage F10 : un point en courbe
   supprimé peut laisser ses points hors courbe voisins, liés aux points qui restent."""
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpoints.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from vectordrive.core import geom, nodes as N  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.core.geom import Conic, Contour, Cubic, Line  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement

A, H1, H2, M, H3, H4, B = (0, 0), (2, 6), (6, 9), (10, 10), (18, 12), (22, 5), (30, 0)
W45 = math.cos(math.radians(45))


def wave() -> Contour:
    """Ouvert : deux cubiques ; M (nœud 1) est lisse (H2, M, H3 alignés), ses poignées n'ont pas la même longueur."""
    return Contour([Cubic(A, H1, H2, M), Cubic(M, H3, H4, B)], False)


def blob() -> Contour:
    """Fermé : cubique, droite, conique, cubique."""
    return Contour([Cubic((0, 0), (5, -4), (15, -4), (20, 0)), Line((20, 0), (20, 20)),
                    Conic((20, 20), (10, 30), (0, 20), 1.0), Cubic((0, 20), (-5, 15), (-5, 5), (0, 0))], True)


C0 = ((0, 0), (4, 12), (22, 12), (30, 0))


def elevate(p, times: int) -> list:
    """Les contrôles de la même courbe de Bézier, élevée de `times` degrés."""
    p = list(p)
    for _i in range(times):
        n = len(p) - 1
        p = [p[0]] + [geom.lerp(p[i], p[i - 1], i / (n + 1)) for i in range(1, n + 1)] + [p[-1]]
    return p


def smooth4() -> Contour:
    """Ouvert, deux cubiques ; sans le point du milieu, ses quatre points hors courbe sont ceux de C0 élevée de deux
    degrés : une seule cubique (C0) suit exactement ce qu'ils dessinent."""
    e = elevate(C0, 2)
    p = geom.lerp(e[2], e[3], 0.5)
    return Contour([Cubic(e[0], e[1], e[2], p), Cubic(p, e[3], e[4], e[5])], False)


def ring() -> Contour:
    """Fermé, trois points en courbe (le nœud 0 est le point du milieu de `smooth4`), retour par une droite."""
    s = smooth4().segments
    return Contour([*s, Line(s[1].p3, s[0].p0)], True)


def smooth(rng, n: int, r: float, wob: float) -> Contour:
    """Fermé, n cubiques lisses (Catmull-Rom) sur des points à peu près sur un cercle de rayon r."""
    pts = [(r * (1 + wob * rng.uniform(-1, 1)) * math.cos(2 * math.pi * k / n),
            r * (1 + wob * rng.uniform(-1, 1)) * math.sin(2 * math.pi * k / n)) for k in range(n)]
    segs = []
    for k in range(n):
        a, b, pa, nb = pts[k], pts[(k + 1) % n], pts[k - 1], pts[(k + 2) % n]
        segs.append(Cubic(a, (a[0] + (b[0] - pa[0]) / 6, a[1] + (b[1] - pa[1]) / 6),
                          (b[0] - (nb[0] - a[0]) / 6, b[1] - (nb[1] - a[1]) / 6), b))
    return Contour(segs, True)


def valid(c: Contour) -> bool:
    segs = list(c.segments)
    pairs = list(zip(segs, segs[1:] + (segs[:1] if c.closed else [])))
    return bool(segs) and all(geom.dist(a.end, b.start) < 1e-9 for a, b in pairs) and \
        all(math.isfinite(v) for s in segs for q in s.controls() for v in q)


# --- 1. la règle d'alignement seule ---------------------------------------------------------------------------------
class AlignRule(unittest.TestCase):

    def at(self, c, key):
        return N.node_point(c, key[1]) if len(key) == 2 else N.handle_point(c, key[1], key[2])

    def test_one_handle_goes_level_with_its_node(self):
        (c,), stuck = N.align_points([wave()], set(), {(0, 0, 2)}, 'h')
        self.assertEqual(c.segments[0].p2, (6, 10), 'à la hauteur de son point, même abscisse')
        self.assertEqual(stuck, 0)
        # point lisse : la poignée d'en face tourne, sa longueur reste (la tangente reste alignée)
        self.assertTrue(N.is_smooth(c, 1, 0.001))
        q, r = c.segments[1].p1, geom.dist(M, H3)
        self.assertAlmostEqual(q[0], 10 + r, 9)
        self.assertAlmostEqual(q[1], 10, 9)
        (c,), _n = N.align_points([wave()], set(), {(0, 1, 2)}, 'v')      # bout du contour : rien d'autre ne bouge
        self.assertEqual(c.segments, [wave().segments[0], Cubic(M, H3, (30, 5), B)])

    def test_both_handles_of_a_node(self):
        (c,), _n = N.align_points([wave()], set(), {(0, 0, 2), (0, 1, 1)}, 'h', (0, 1, 1))
        self.assertEqual((c.segments[0].p2, c.segments[1].p1), ((6, 10), (18, 10)), 'toutes deux sur leur point')
        self.assertTrue(N.is_smooth(c, 1, 0.001))

    def test_several_handles_first_or_mean(self):
        sel = {(0, 0, 1), (0, 1, 2)}                     # H1 (2, 6) et H4 (22, 5), de deux points
        (c,), _n = N.align_points([wave()], set(), sel, 'h', (0, 1, 2))
        self.assertEqual((c.segments[0].p1, c.segments[1].p2), ((2, 5), (22, 5)))
        (c,), _n = N.align_points([wave()], set(), sel, 'h')
        self.assertEqual((c.segments[0].p1, c.segments[1].p2), ((2, 5.5), (22, 5.5)))
        (c,), _n = N.align_points([wave()], set(), sel, 'v', (0, 0, 1))
        self.assertEqual((c.segments[0].p1, c.segments[1].p2), ((2, 6), (2, 5)))

    def test_mixed_with_nodes(self):
        # le nœud B (30, 0) et la poignée H1 : H1 à la hauteur de B
        (c,), _n = N.align_points([wave()], {(0, 2)}, {(0, 0, 1)}, 'h', (0, 2))
        self.assertEqual(c.segments[0].p1, (2, 0))
        self.assertEqual(c.segments[1], wave().segments[1])
        # un point en courbe s'aligne sur une poignée cliquée en premier ; ses poignées le suivent
        (c,), _n = N.align_points([wave()], {(0, 2)}, {(0, 0, 1)}, 'h', (0, 0, 1))
        self.assertEqual(c.segments[1], Cubic(M, H3, (22, 11), (30, 6)))
        self.assertEqual(c.segments[0], wave().segments[0])
        # un point et sa poignée, tous deux choisis : à la même hauteur (tangente horizontale)
        (c,), _n = N.align_points([wave()], {(0, 1), (0, 0)}, {(0, 0, 2)}, 'h', (0, 1))
        self.assertEqual((c.segments[0].p0[1], c.segments[0].p2[1], c.segments[0].p3[1]), (10, 10, 10))
        self.assertTrue(N.is_smooth(c, 1, 0.001))

    def test_conic_controls(self):
        c = Contour([Conic((0, 0), (4, 7), (10, 1), W45), Line((10, 1), (20, 1)),
                     Conic((20, 1), (25, 9), (30, 0), 1.0)], False)
        (d,), _n = N.align_points([c], set(), {(0, 0, 1)}, 'h')          # seul : sur son bout le plus proche
        self.assertEqual(d.segments[0], Conic((0, 0), (4, 0), (10, 1), W45))
        (d,), _n = N.align_points([c], set(), {(0, 0, 1), (0, 2, 1)}, 'h', (0, 2, 1))
        self.assertEqual((d.segments[0].p1, d.segments[2].p1), ((4, 9), (25, 9)))

    def test_never_on_its_own_point(self):
        c = Contour([Cubic((0, 0), (0, 5), (5, 10), (10, 10))], False)
        (d,), stuck = N.align_points([c], set(), {(0, 0, 1)}, 'h')       # juste au-dessus de son point
        self.assertEqual((d, stuck), (c, 1), 'confondue avec son point, elle ne se reprendrait plus')

    def test_two_contours_and_wrong_handles(self):
        sq = geom.rect(40, 0, 10, 10)
        cs, _n = N.align_points([wave(), sq], {(1, 1)}, {(0, 0, 1), (0, 9, 1), (1, 0, 1), (7, 0, 1)}, 'h', (1, 1))
        self.assertEqual(cs[0].segments[0].p1, (2, 10))
        self.assertEqual(cs[1], sq)

    def test_nodes_only_as_before(self):
        sq = geom.rect(0, 0, 10, 10)
        self.assertEqual(N.align_points([sq], {(0, 0), (0, 2)}, set(), 'h', (0, 2))[0],
                         N.align_nodes([sq], {(0, 0), (0, 2)}, 'h', (0, 2)))


# --- 2. la règle de suppression seule -------------------------------------------------------------------------------
class RemoveRule(unittest.TestCase):

    def test_only_the_chosen_one_goes(self):
        c = blob()
        for si, w, kept in ((0, 1, (15, -4)), (0, 2, (5, -4)), (3, 1, (-5, 5)), (3, 2, (-5, 15))):
            d = N.remove_handles(c, [(si, w)])           # premier et dernier segment d'un contour fermé
            self.assertEqual([h for _s, _w, h in N.handles(d)],
                             [h for s, ww, h in N.handles(c) if (s, ww) != (si, w)])
            self.assertEqual(d.segments[si], Conic(c.segments[si].p0, kept, c.segments[si].p3, 1.0))
            self.assertTrue(valid(d))
        self.assertIsInstance(N.remove_handles(c, [(0, 1), (0, 2)]).segments[0], Line)

    def test_survivor_on_its_node_makes_a_line(self):
        """La poignée qui reste est rentrée dans son point : elle ne tire rien (avant : une conique dégénérée, dont le
        contrôle se cachait sous le point)."""
        for c, h in ((Cubic((0, 0), (0, 0), (5, 10), (10, 10)), (0, 2)),
                     (Cubic((0, 0), (5, 0), (10, 10), (10, 10)), (0, 1)),
                     (Cubic((0, 0), (10, 10), (5, 10), (10, 10)), (0, 2))):
            self.assertEqual(N.remove_handles(Contour([c], False), [h]).segments, [Line((0, 0), (10, 10))])

    def test_node_deleted_keeping_the_neighbours(self):
        """Deux points hors courbe ou moins entre A et B : un segment ordinaire les porte tous."""
        c1, c2 = (4, 8), (16, 8)
        conics = Contour([Conic((0, 0), c1, (10, 10), W45), Conic((10, 10), c2, (20, 0), W45)], False)
        self.assertEqual(N.delete_nodes(conics, {1}).segments, [Line((0, 0), (20, 0))], 'règle du 09/12')
        self.assertEqual(N.delete_nodes(conics, {1}, keep_off=True).segments, [Cubic((0, 0), c1, c2, (20, 0))])
        lc = Contour([Line((0, 0), (10, 10)), Cubic((10, 10), (12, 12), (18, 8), (20, 0))], False)
        self.assertEqual(N.delete_nodes(lc, {1}, True).segments, [Cubic((0, 0), (12, 12), (18, 8), (20, 0))],
                         'droite d’un côté : les deux poignées de la courbe restent')
        sq = geom.rect(0, 0, 10, 10)
        self.assertEqual(N.delete_nodes(sq, {1}, True), N.delete_nodes(sq, {1}))


# --- 3. plus de deux points hors courbe entre deux points en courbe -------------------------------------------------
def offs(c: Contour) -> list:
    return [h for _s, _w, h in N.handles(c)]


class KeepAll(unittest.TestCase):

    def owners(self, c, si=0):
        return [N.node_point(c, N.handle_node(c, s, w)) for s, w, _h in N.handles(c) if s == si]

    def test_four_points_stay_tied_to_the_nearest(self):
        e = elevate(C0, 2)
        d = N.delete_nodes(smooth4(), {1}, True)
        self.assertEqual(offs(d), e[1:5], 'tous là, à leur place, dans l’ordre du tracé')
        self.assertEqual(self.owners(d), [e[0], e[0], e[5], e[5]], 'chacun au plus proche')
        (s,) = d.segments
        self.assertIsInstance(s, Cubic, 'pour le reste de l’application, une cubique')
        for a, b in zip(s.controls(), C0):
            self.assertLess(geom.dist(a, b), 1e-6, 'la courbe que dessinent ses points, exactement')
        self.assertTrue(valid(d))
        # pas au plus proche du milieu : trois d'un côté ; à égalité, le point d'avant
        r = N.run_segment((0, 0), [(1, 5), (3, 6), (4, 7), (29, 5)], (30, 0))
        self.assertEqual(self.owners(Contour([r], False)), [(0, 0)] * 3 + [(30, 0)])
        r = N.run_segment((0, 0), [(2, 5), (10, 4), (18, 5)], (20, 0))
        self.assertEqual(self.owners(Contour([r], False)), [(0, 0), (0, 0), (20, 0)], 'à égale distance')

    def faithful(self, s):
        """Assez fidèle (`REL_TOL`), sinon au moins aussi fidèle que les poignées sur les points extrêmes et que les
        ajustées (à l'échantillonnage près de la recherche), et pas loin de la meilleure aux mêmes tangentes."""
        if isinstance(s, geom.RunCubic):
            size = N._size((s.p0, *s.off, s.p3))
            g = N.run_gap(s)
            if g <= 1.5 * N.REL_TOL * size:
                return
            simple = N._gap(s.p0, s.off, s.p3, s.off[0], s.off[-1])
            fit = N._gap(s.p0, s.off, s.p3, *N._run_handles(s.p0, s.off, s.p3))
            self.assertLessEqual(g, 1.05 * min(simple, fit) + 1e-4 * size)

    def test_all_chosen_go_even_when_one_cubic_cannot_follow(self):
        """Décision du 17/12 : la règle de l'utilisateur prime, la fidélité n'est qu'un moyen : les points choisis
        partent toujours, la courbe est la plus fidèle qu'on sache faire."""
        self.assertGreater(N.run_gap(N._bridge_all(wave().segments)), 0.5, 'la vague : une cubique ne la suit pas')
        d = N.delete_nodes(wave(), {1}, True)
        self.assertEqual((N.node_count(d), offs(d)), (2, offs(wave())), 'M part, ses quatre voisins restent')
        self.faithful(d.segments[0])
        c = Contour([*smooth4().segments, *wave().transformed(geom.Affine(1, 0, 0, 1, 30, 0)).segments], False)
        d = N.delete_nodes(c, {1, 2, 3}, True)           # trois d'un coup : tous partent
        self.assertEqual([N.node_point(d, k) for k in range(N.node_count(d))],
                         [N.node_point(c, k) for k in (0, 4)])
        self.assertEqual(offs(d), offs(c), 'aucun point hors courbe perdu')
        self.assertTrue(valid(d))
        self.faithful(d.segments[0])

    def test_near_the_best_cubic_with_the_same_tangents(self):
        """Contre-vérification du 17/12 : lettres de 10 mm, quatre points voisins retirés : l'écart au pire est près du
        plus petit qu'atteignent les mêmes tangentes en réglant les deux longueurs (grille fine, longueurs positives) ;
        avant, 0,41 mm là où 0,007 mm était atteignable."""
        import numpy as np
        from vectordrive.core import text as TX
        from vectordrive.core.document import Text
        segs = []
        for font in ('Georgia', 'Verdana'):
            p = TX.outline_for(Text(text='aBgoS', font=font, size=10))
            for c in p.contours if p else []:
                m = N.node_count(c)
                for k0 in range(m if m >= 6 else 0):
                    d = N.delete_nodes(c, {(k0 + j) % m for j in range(4)}, True)
                    segs += [s for s in d.segments if isinstance(s, geom.RunCubic)]
        if not segs:
            self.skipTest('polices absentes')
        for s in sorted(segs, key=N.run_gap, reverse=True)[:4]:
            a, b = np.asarray(s.p0), np.asarray(s.p3)
            u, v = np.subtract(s.off[0], a), np.subtract(s.off[-1], b)
            lv = np.geomspace(0.02, 2 * N._size((s.p0, *s.off, s.p3)) / min(np.hypot(*u), np.hypot(*v)), 24)
            best = min(N._gap(s.p0, s.off, s.p3, tuple(a + p * u), tuple(b + q * v)) for p in lv for q in lv)
            self.assertLessEqual(N.run_gap(s), best + 0.03, (N.run_gap(s), best))

    def test_families_never_refused_and_quick(self):
        """Les familles de la contre-vérification : formes lisses à 8 points, presque cercles à 16, tracé de 64
        points, cercle à 4, « o » : chaque point retiré seul part, rien de perdu ; 150 points de suite sur 300 en
        moins d'une demi-seconde."""
        import time
        rng = random.Random(1)
        shapes = [smooth(rng, 8, 10, .35) for _i in range(10)] + [smooth(rng, 16, 10, .1) for _i in range(10)]
        shapes += [smooth(rng, 64, 10, .05) for _i in range(3)] + [geom.circle((0, 0), 10)]
        from vectordrive.core import text as TX
        from vectordrive.core.document import Text
        o = TX.outline_for(Text(text='o', font='Times New Roman', size=20))
        shapes += list(o.contours) if o else []
        for c in shapes:
            m = N.node_count(c)
            for k in range(m):
                d = N.delete_nodes(c, {k}, True)
                self.assertEqual(N.node_count(d), m - 1, (m, k))
                self.assertEqual(set(offs(d)), set(offs(c)), (m, k))
                self.assertTrue(valid(d))
        for c in o.contours if o else []:
            m = N.node_count(c)
            for n in (3, 4):
                if m - n >= 2:
                    self.assertEqual(N.node_count(N.delete_nodes(c, set(range(1, 1 + n)), True)), m - n)
        big = smooth(rng, 300, 50, .05)
        for n in (60, 150):
            t = time.perf_counter()
            d = N.delete_nodes(big, set(range(n)), True)
            self.assertLess(time.perf_counter() - t, 0.5, n)
            self.assertEqual((N.node_count(d), set(offs(d))), (300 - n, set(offs(big))))

    def test_curve_follows_all_the_points(self):
        """La courbe est la cubique la plus proche de la courbe de Bézier que tirent tous les points hors courbe."""
        p = (0, 0), (4, 9), (16, 12), (24, 0)
        up = elevate(p, 1)[1:4]                          # une cubique élevée d'un degré rend la même cubique
        r = N.run_segment(p[0], up, p[3])
        for a, b in zip(r.controls(), p):
            self.assertLess(geom.dist(a, b), 1e-6)
        self.assertLess(N.run_gap(r), 1e-6)
        m = N.move_handle(Contour([r], False), 0, 2, (12, 14)).segments[0]
        self.assertEqual(m.off, (up[0], (12, 14), up[2]))
        self.assertGreater(m.point(0.5)[1], r.point(0.5)[1] + 0.5, 'le point du milieu tire la courbe')

    def test_one_after_another(self):
        e = elevate(C0, 4)
        p1, p2 = geom.lerp(e[2], e[3], 0.5), geom.lerp(e[4], e[5], 0.5)
        c = Contour([Cubic(e[0], e[1], e[2], p1), Cubic(p1, e[3], e[4], p2), Cubic(p2, e[5], e[6], e[7])], False)
        once = N.delete_nodes(c, {1, 2}, True)
        self.assertEqual((len(once.segments), offs(once)), (1, e[1:7]), 'six points, une courbe')
        for first in (1, 2):
            d = N.delete_nodes(c, {first}, True)         # l'un puis l'autre : rien de perdu
            d = N.delete_nodes(d, {1}, True)
            self.assertEqual((N.node_count(d), offs(d)), (2, e[1:7]), 'aucun point hors courbe perdu')
            self.assertTrue(valid(d))
            for a, b in zip(d.segments[0].controls(), C0):
                self.assertLess(geom.dist(a, b), 1e-6, 'une cubique élevée : la même courbe, dans les deux ordres')

    def test_ends_closed_and_limits(self):
        d = N.delete_nodes(wave(), {2}, True)            # bout retiré : son segment part, l'autre ne bouge pas
        self.assertEqual(d.segments, [wave().segments[0]])
        self.assertEqual(N.delete_nodes(wave(), {0}, True).segments, [wave().segments[1]])
        self.assertEqual(N.delete_nodes(wave(), {0, 1}, True), wave(), 'moins de deux points : tel quel')
        two = N.delete_nodes(ring(), {0}, True)          # fermé réduit à deux points en courbe
        self.assertEqual((len(two.segments), N.node_count(two)), (2, 2))
        self.assertEqual(offs(two), offs(ring()))
        self.assertTrue(valid(two) and two.closed)
        self.assertEqual(N.delete_nodes(two, {0}, True), two, 'un seul point : tel quel')
        d = N.delete_nodes(blob(), {3}, True)            # fermé, à cheval sur le départ : rien de perdu, fidèle
        self.assertTrue(valid(d) and d.closed and set(offs(d)) == set(offs(blob())))

    def test_the_points_live_as_handles(self):
        e = elevate(C0, 2)
        d = N.delete_nodes(smooth4(), {1}, True)
        m = N.move_node(d, 0, (1, 2))                    # ceux qui sont liés au point déplacé le suivent, eux seuls
        self.assertEqual(offs(m), [(e[1][0] + 1, e[1][1] + 2), (e[2][0] + 1, e[2][1] + 2), e[3], e[4]])
        self.assertEqual(offs(N.remove_handles(d, [(0, 2)])), [e[1], e[3], e[4]])
        self.assertEqual(N.remove_handles(d, [(0, 2), (0, 3)]).segments, [Cubic(e[0], e[1], e[4], e[5])])
        self.assertEqual(N.remove_handles(d, [(0, w) for w in (1, 2, 3, 4)]).segments, [Line(e[0], e[5])])
        on = N.handle_to_on(d, 0, 2)
        self.assertEqual([N.node_point(on, k) for k in range(3)], [e[0], e[2], e[5]])
        self.assertEqual(offs(on), [e[1], e[3], e[4]])
        (al,), _n = N.align_points([d], set(), {(0, 0, 2), (0, 0, 3)}, 'h', (0, 0, 2))
        self.assertEqual(offs(al), [e[1], e[2], (e[3][0], e[2][1]), e[4]])

    def test_moved_turned_saved_chained(self):
        from vectordrive.core import chain
        from vectordrive.core.document import Document
        from vectordrive.io import native
        e = elevate(C0, 2)
        c = N.delete_nodes(smooth4(), {1}, True)
        m = geom.Affine(0.0, 2.0, -2.0, 0.0, 5.0, 7.0)
        t = c.transformed(m)
        self.assertEqual(offs(t), [m.apply(h) for h in e[1:5]])
        again = N.run_segment(t.start, offs(t), t.end)
        for a, b in zip(t.segments[0].controls(), again.controls()):
            self.assertLess(geom.dist(a, b), 1e-7, 'tourner puis calculer, ou l’inverse : la même courbe')
        r = c.reversed()
        self.assertEqual(offs(r), e[4:0:-1])
        self.assertEqual(self.owners(r), [e[5], e[5], e[0], e[0]])
        self.assertEqual(r.reversed(), c)
        (s,) = c.segments                                # raccord automatique : ses points liés au bout suivent
        moved = chain._with_end(s, (31, 1))
        self.assertEqual(moved.off, (e[1], e[2], (e[3][0] + 1, e[3][1] + 1), (e[4][0] + 1, e[4][1] + 1)))
        self.assertEqual(chain._with_start(s, (1, 0)).off[:2], ((e[1][0] + 1, e[1][1]), (e[2][0] + 1, e[2][1])))
        doc = Document()
        doc.add(Shape(path=geom.Path([c, blob()])))
        path = os.path.join(tempfile.mkdtemp(), 'essai.vdz')
        native.write(doc, path)
        back = [it for it in native.read(path).iter_leaves() if isinstance(it, Shape)][0]
        self.assertEqual(back.path, geom.Path([c, blob()]), 'enregistré puis rouvert : les quatre points sont là')
        self.assertEqual(len(native._seg_out(wave().segments[0])), 9, 'une cubique ordinaire s’écrit comme avant')

    def test_on_vectorised_text(self):
        """Des lettres vectorisées, des points en courbe retirés au hasard (un à trois d'un coup) : tous partent,
        aucun point hors courbe perdu, chaque courbe la plus fidèle des deux représentations."""
        from vectordrive.core import text as TX
        from vectordrive.core.document import Text
        src = TX.outline_for(Text(text='Rég§Og', font='Arial', size=15))
        if not src or not src.contours:
            self.skipTest('police absente')
        rng = random.Random(17)
        runs = 0
        cs = list(src.contours)
        for _i in range(60):
            ci = rng.randrange(len(cs))
            n = N.node_count(cs[ci])
            if n <= 3:
                continue
            k0 = rng.randrange(n)
            before = cs[ci]
            ks = {(k0 + j) % n for j in range(rng.choice((1, 1, 2, 3)))}
            cs[ci] = N.delete_nodes(before, ks, True)
            self.assertEqual(N.node_count(cs[ci]), n - len(ks) if n - len(ks) >= 2 else n, 'moins de deux : tel quel')
            hidden = {h for s in before.segments for h in N.off_points(s) if min(geom.dist(h, s.start),
                                                                                 geom.dist(h, s.end)) < 1e-9}
            self.assertLessEqual(set(offs(before)) - hidden, set(offs(cs[ci])))
            self.assertTrue(valid(cs[ci]))
            for s in cs[ci].segments:
                if isinstance(s, geom.RunCubic):
                    runs += 1
                    self.faithful(s)
        self.assertGreater(runs, 5)

    def test_cut_and_offset_like_the_cubic(self):
        from vectordrive.core import parallel
        c = N.delete_nodes(ring(), {0}, True)
        plain = Contour([Cubic(*s.controls()) if isinstance(s, Cubic) else s for s in c.segments], True)
        self.assertTrue((parallel._polyline(c) == parallel._polyline(plain)).all(),
                        'avant : le décalage la prenait pour une droite')
        self.assertEqual(c.flatten(0.01), plain.flatten(0.01))
        self.assertEqual(c.bbox(), plain.bbox())

    def test_awkward_places_stay_valid(self):
        rng = random.Random(16)
        for _i in range(300):
            q = [(rng.choice((0, 5, rng.uniform(-40, 40))), rng.choice((0, 5, rng.uniform(-40, 40))))
                 for _j in range(rng.randint(5, 12))]
            s = N.run_segment(q[0], q[1:-1], q[-1])
            self.assertTrue(valid(Contour([s], False)), q)
            self.assertEqual(s.off, tuple(q[1:-1]))
            size = max(geom.dist(a, b) for a in q for b in q)
            self.assertTrue(all(geom.dist(p, q[0]) <= 4 * size + 1e-9 for p in s.controls()), q)


class Hidden(unittest.TestCase):

    def test_kept_handle_hidden_under_a_node_is_not_kept(self):
        c = Contour([Conic((0, 0), (20, 0), (10, 10), 1.0), Line((10, 10), (20, 0))], False)
        self.assertEqual(N.delete_nodes(c, {1}, True).segments, [Line((0, 0), (20, 0))])


# --- fenêtre d'essai ------------------------------------------------------------------------------------------------
class Win(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.c = self.w.canvas
        self.addCleanup(self.clean)
        p = mock.patch.object(type(self.w), '_shift_held', staticmethod(lambda: False))   # une touche d'un autre essai
        p.start()
        self.addCleanup(p.stop)

    def clean(self):
        self.w.fao_guard.close_box()
        self.w.settings.remove('dessin/garder_hors_courbe')
        self.w.modified = False
        self.w.close()

    def put(self, *contours) -> Shape:
        sh = Shape(path=geom.Path(list(contours)))
        self.c.doc.add(sh)
        return self.enter(sh)

    def enter(self, sh) -> Shape:
        self.w.set_tool('select')
        self.c.select([sh])
        self.w.set_tool('node')
        self.t = self.c.tool_obj
        return sh

    def pick(self, sel=(), hsel=(), first=None):
        self.t.shape()
        self.t.sel, self.t.hsel, self.t.first_node = set(sel), set(hsel), first
        self.c.selectionChanged.emit()

    def click(self, at, mods=Qt.KeyboardModifier.NoModifier):
        ev = mock.Mock()
        ev.modifiers.return_value = mods
        sp = self.c.to_screen(*at)
        self.t.press(sp, at, ev)
        self.t.release(sp, at, ev)

    def shape(self) -> Shape:
        return [it for it in self.c.doc.iter_leaves() if isinstance(it, Shape)][0]

    def cont(self) -> Contour:
        return self.shape().path.contours[0]


class AlignWindow(Win):

    def test_the_shortcuts_buttons_and_te_commands_are_the_same(self):
        from vectordrive.ui.shortcuts import TE_ACTIONS
        self.assertEqual((TE_ACTIONS['ID_RETOUCHE_ALIGNEHORIZONTAL'], TE_ACTIONS['ID_RETOUCHE_ALIGNEVERTICAL']),
                         ('node_align_h', 'node_align_v'))
        self.put(wave())
        with mock.patch.object(QMessageBox, 'information') as box:
            self.pick(hsel={(0, 0, 2)})
            self.w.A['node_align_h'].trigger()           # Alt+H, le bouton du ruban, la recherche de commande
            box.assert_not_called()                      # avant : « En Mode Point, sélectionnez des points. »
        self.assertEqual(self.cont().segments[0].p2, (6, 10))
        self.assertEqual(self.t.hsel, {(0, 0, 2)}, 'le point reste choisi')
        self.pick(hsel={(0, 0, 1)})
        self.w.A['node_align_v'].trigger()
        self.assertEqual(self.cont().segments[0].p1, (0, 6))

    def test_one_undo_step_undo_redo_exact(self):
        self.put(wave(), blob())
        before = self.shape().path
        self.pick({(1, 1)}, {(0, 0, 1), (0, 1, 2), (1, 2, 1)}, (1, 1))
        steps = len(self.w._undo)
        self.w.A['node_align_h'].trigger()
        after = self.shape().path
        self.assertNotEqual(before, after)
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.assertEqual(self.shape().path, before)
        self.w.redo()
        self.assertEqual(self.shape().path, after)
        self.enter(self.shape())
        self.pick({(1, 1)}, {(0, 0, 1), (0, 1, 2), (1, 2, 1)}, (1, 1))
        n = len(self.w._undo)
        self.w.A['node_align_h'].trigger()               # déjà alignés : pas de pas vide
        self.assertEqual(len(self.w._undo), n)

    def test_first_clicked_gives_the_value(self):
        self.put(wave())
        self.c.scale = 20.0                              # des points bien séparés à l'écran
        shift = Qt.KeyboardModifier.ShiftModifier
        self.click(H4)
        self.assertEqual((self.t.hsel, self.t.first_node), ({(0, 1, 2)}, (0, 1, 2)))
        self.click(H1, shift)
        self.click(M, shift)
        self.assertEqual(self.t.first_node, (0, 1, 2), 'une poignée cliquée en premier donne la valeur')
        self.w.A['node_align_h'].trigger()
        c = self.cont()
        self.assertEqual((c.segments[0].p1[1], c.segments[0].p3[1], c.segments[1].p2[1]), (5, 5, 5))
        self.click(H4, shift)                            # elle n'est plus choisie : la prochaine ajoutée la remplace
        self.click(H4, shift)
        self.assertIn(self.t.first_node, self.t.sel | self.t.hsel)

    def test_single_points_and_message(self):
        self.put(Contour([Cubic((0, 0), (0, 5), (5, 10), (10, 10))], False))
        self.pick(hsel={(0, 0, 1)})
        steps = len(self.w._undo)
        self.w.A['node_align_h'].trigger()
        self.assertEqual(len(self.w._undo), steps)
        self.assertIn('laissé(s) en place', self.w.statusBar().currentMessage())
        for sel, text in (({(0, 0)}, 'au moins deux points'), (set(), 'sélectionnez des points')):
            self.pick(sel)
            with mock.patch.object(QMessageBox, 'information') as box:
                self.w.A['node_align_h'].trigger()
            self.assertIn(text, box.call_args[0][2])     # un point en courbe seul, ou rien : comme avant

    def test_linked_toolpath_is_reported(self):
        """Un parcours lié au dessin : l'avis « mettre à jour » paraît, comme quand on déplace le point à la souris."""
        sh = self.put(blob())
        self.w.set_tool('select')
        self.c.select([sh])
        self.w.cam_panel.new_operation('decoupe', exec_dialog=False)
        app.processEvents()
        self.assertTrue(self.w.cam_panel.inputs_current())
        for what in (lambda: self.w.A['node_align_h'].trigger(), lambda: self.w.A['node_delete'].trigger()):
            self.enter(self.shape())
            self.pick(hsel={(0, 0, 1)})
            what()
            app.processEvents()
            self.assertFalse(self.w.cam_panel.inputs_current())
            self.assertIsNotNone(self.w.fao_guard.box)
            self.assertEqual(self.w.fao_guard.update_paths(self.w.fao_guard.flagged), 1)
            self.w.fao_guard.close_box()
            app.processEvents()


class DeleteWindow(Win):

    def suppr(self):
        ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
        self.assertTrue(self.t.wants_key(ev))
        self.assertTrue(self.t.key(ev))

    def test_several_off_curve_points_over_two_contours(self):
        self.put(wave(), blob())
        before = self.shape().path
        self.pick(hsel={(0, 0, 1), (0, 1, 1), (0, 1, 2), (1, 0, 2), (1, 2, 1)})
        steps = len(self.w._undo)
        self.suppr()
        a, b = self.shape().path.contours
        self.assertEqual(a.segments, [Conic(A, H2, M, 1.0), Line(M, B)])
        self.assertEqual(b.segments, [Conic((0, 0), (5, -4), (20, 0), 1.0), Line((20, 0), (20, 20)),
                                      Line((20, 20), (0, 20)), blob().segments[3]])
        after = self.shape().path
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.assertEqual(self.shape().path, before)
        self.w.redo()
        self.assertEqual(self.shape().path, after)

    def test_hidden_survivor(self):
        self.put(Contour([Cubic((0, 0), (0, 0), (5, 10), (10, 10)), Line((10, 10), (20, 0))], False))
        self.pick(hsel={(0, 0, 2)})
        self.suppr()
        self.assertEqual(self.cont().segments[0], Line((0, 0), (10, 10)), 'avant : une conique dégénérée')

    def test_on_curve_point_by_default_and_with_the_option(self):
        from vectordrive.ui.options import value
        conics = Contour([Conic((0, 0), (4, 8), (10, 10), W45), Conic((10, 10), (16, 8), (20, 0), W45),
                          Line((20, 0), (30, 0))], False)
        self.assertTrue(value(self.w.settings, 'dessin/garder_hors_courbe'), 'd’office cochée')
        self.put(conics)
        self.pick({(0, 1)})
        self.suppr()
        self.assertEqual(self.cont().segments, [Cubic((0, 0), (4, 8), (16, 8), (20, 0)), Line((20, 0), (30, 0))])
        self.w.undo()
        self.enter(self.shape())
        self.pick({(0, 1)}, {(0, 0, 1)})                 # le point et une poignée : eux seuls partent
        self.suppr()
        self.assertEqual(self.cont().segments[0], Conic((0, 0), (16, 8), (20, 0), 1.0))
        self.w.undo()
        self.w.settings.setValue('dessin/garder_hors_courbe', False)
        self.w.apply_options()
        self.enter(self.shape())
        self.pick({(0, 1)})
        self.suppr()
        self.assertEqual(self.cont().segments[0], Line((0, 0), (20, 0)), 'décochée : ses voisins partent (09/12)')

    def test_found_again_on_screen(self):
        """Ce que l'utilisateur voit et prend : les quatre points restent, se cliquent, se déplacent, s'annulent."""
        e = elevate(C0, 2)
        far = ring().transformed(geom.Affine(1, 0, 0, 1, 40, 0))
        self.put(smooth4(), far)
        self.c.scale = 20.0
        before = self.shape().path
        self.pick({(0, 1), (1, 0)})                      # un point de chaque contour, d'un coup
        steps = len(self.w._undo)
        self.suppr()
        after = self.shape().path
        self.assertEqual(len(self.w._undo), steps + 1)
        self.assertEqual([len(c.segments) for c in after.contours], [1, 2])
        self.assertEqual(offs(after.contours[0]) + offs(after.contours[1]), offs(smooth4()) + offs(far))
        for i, h in enumerate(e[1:5], 1):
            self.click(h)
            self.assertEqual((self.t.sel, self.t.hsel), (set(), {(0, 0, i)}), 'il se prend là où il était')
        self.w.grab()                                    # dessiné avec ses traits de liaison
        ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)
        self.click(e[3])
        self.assertTrue(self.t.key(ev))
        moved = offs(self.cont())
        self.assertEqual((moved[0], moved[1], moved[3]), (e[1], e[2], e[4]))
        self.assertGreater(moved[2][1], e[3][1])
        self.w.undo()
        self.assertEqual(self.shape().path, after)
        self.w.undo()
        self.assertEqual(self.shape().path, before)
        self.w.redo()
        self.assertEqual(self.shape().path, after)

    def test_chosen_point_always_goes_and_long_series_is_quick(self):
        """Décision du 17/12 : M part même si une cubique ne suit pas ses quatre voisins ; 150 points de suite sur
        300, en un pas d'annulation, en moins d'une demi-seconde ; Défaire et Refaire exacts."""
        import time
        self.put(wave())
        self.pick({(0, 1)})
        steps = len(self.w._undo)
        self.suppr()
        self.assertEqual((N.node_count(self.cont()), offs(self.cont())), (2, offs(wave())))
        self.assertEqual(len(self.w._undo), steps + 1)
        self.c.doc.layers[0].items.clear()
        big = smooth(random.Random(5), 300, 50, .05)
        self.put(big)
        took = {60: [], 150: []}
        for n, k0 in ((n, k0) for n in took for k0 in (10, 11, 12)):     # le meilleur de 3, jamais les mêmes points
            self.enter(self.shape())
            self.pick({(0, k) for k in range(k0, k0 + n)})
            t = time.perf_counter()
            self.suppr()
            took[n].append(time.perf_counter() - t)
            self.assertEqual((N.node_count(self.cont()), set(offs(self.cont()))), (300 - n, set(offs(big))))
            after = self.shape().path
            self.w.undo()
            self.assertEqual(self.shape().path, geom.Path([big]))
            self.w.redo()
            self.assertEqual(self.shape().path, after)
            self.w.undo()
        self.assertLess(max(min(t) for t in took.values()), 0.5, took)   # seul : 0,02 s ; 12,7 s pour 150 points avant

    def test_open_end_says_its_off_curve_points_go(self):
        """Contre-vérification du 17/12 : au bout d'un contour ouvert, les points hors courbe du segment de bout
        partent (plus de point en courbe pour les tenir) : la barre d'état le dit."""
        seen = []
        self.c.measured.connect(seen.append)
        self.put(wave())
        self.pick({(0, 2)})
        self.suppr()
        self.assertEqual(self.cont().segments, [wave().segments[0]])
        self.assertTrue(any(s.startswith('2 ') and 'bout' in s for s in seen), seen)
        seen.clear()
        self.w.undo()
        self.enter(self.shape())
        self.pick({(0, 1)})                              # au milieu : rien ne part, rien à dire
        self.suppr()
        self.assertFalse(any('bout' in s for s in seen), seen)

    def test_rectangle_has_no_first_point_and_nearest_wins(self):
        """Relecture du 17/12 : un rectangle neuf après un clic : la moyenne, comme annoncé ; Maj + rectangle : le
        premier cliqué, s'il reste choisi. Deux points à moins de SNAP_PX : le plus proche est pris."""
        self.put(wave())
        self.c.scale = 20.0
        self.click(H4)
        self.assertEqual(self.t.first_node, (0, 1, 2))
        ev = mock.Mock()
        ev.modifiers.return_value = Qt.KeyboardModifier.NoModifier
        far = self.c.to_screen(-5, -5)
        self.t.press(far, (-5, -5), ev)
        self.assertIsNone(self.t.first_node)
        self.t.release(self.c.to_screen(40, 20), (40, 20), ev)
        self.assertEqual(len(self.t.hsel), 4)
        self.assertIsNone(self.t.first_node)
        self.w.A['node_align_h'].trigger()
        ys = [h[1] for h in offs(self.cont())] + [N.node_point(self.cont(), k)[1] for k in range(3)]
        mean = (sum(h[1] for h in offs(wave())) + 10) / 7    # (A et B à 0, M à 10)
        self.assertTrue(all(abs(y - mean) < 1e-9 for y in ys), 'la moyenne de tous')
        self.c.doc.layers[0].items.clear()
        self.put(Contour([Cubic((0, 0), (0.3, 0), (5, 5), (10, 0))], False))
        self.c.scale = 20.0
        sp = self.c.to_screen(0.25, 0)                   # plus près de la poignée (0,3 ; 0) que du point (0 ; 0)
        self.assertEqual(self.t._hit(sp), ('handle', 0, 0, 1))
        self.assertEqual(self.t._hit(self.c.to_screen(0.05, 0)), ('node', 0, 0))
        self.c.doc.layers[0].items.clear()               # à égalité, la poignée gagne, même d'un autre contour
        self.put(Contour([Line((0, 0), (10, 0))], False), Contour([Cubic((5, 5), (0, 0), (8, 8), (10, 5))], False))
        self.c.scale = 20.0
        self.assertEqual(self.t._hit(self.c.to_screen(0, 0)), ('handle', 1, 0, 1))

    def test_closed_contour_down_to_two_points_then_one(self):
        self.put(ring(), geom.rect(40, 0, 10, 10))
        self.pick({(0, 0)})
        self.suppr()
        self.assertEqual((N.node_count(self.cont()), offs(self.cont())), (2, offs(ring())))
        path = self.shape().path
        self.enter(self.shape())
        self.pick({(0, 0)})                              # il n'en resterait qu'un : le contour part, comme avant
        self.suppr()
        self.assertEqual(self.shape().path.contours, [geom.rect(40, 0, 10, 10)])
        self.w.undo()
        self.assertEqual(self.shape().path, path)

    def test_random_bench(self):
        """Suites à graine fixe (aligner, supprimer, réglage coché ou non) : forme valide, points hors courbe qui
        restent à leur place, un pas au plus, Défaire et Refaire exacts."""
        for seed in range(12):
            rng = random.Random(seed)
            self.c.doc.layers[0].items.clear()
            self.put(wave(), blob())
            for _step in range(8):
                self.c.keep_off_points = rng.random() < 0.5
                sh = self.enter(self.shape())
                cs = sh.path.contours
                ns = [(ci, k) for ci, c in enumerate(cs) for k in range(N.node_count(c))]
                hs = [(ci, si, w) for ci, c in enumerate(cs) for si, w, _h in N.handles(c)]
                sel = set(rng.sample(ns, min(len(ns), rng.choice((0, 0, 1, 2)))))
                hsel = set(rng.sample(hs, min(len(hs), rng.choice((1, 1, 2, 3)))))
                self.pick(sel, hsel, rng.choice(sorted(sel | hsel)) if sel | hsel else None)
                act = rng.choice(('node_align_h', 'node_align_v', 'node_delete'))
                before, steps = sh.path, len(self.w._undo)
                with mock.patch.object(QMessageBox, 'information'):
                    self.w.A[act].trigger()
                after = self.shape().path
                where = f'graine {seed}, {act}, {sel}, {hsel}'
                self.assertTrue(all(valid(c) for c in after.contours), where)
                self.assertEqual(len(self.w._undo) - steps, int(after != before), where)
                if act == 'node_delete' and not sel:
                    left = {h for c in after.contours for _s, _w, h in N.handles(c)}
                    for ci, si, w in set(hs) - hsel:
                        h, s = N.handle_point(cs[ci], si, w), cs[ci].segments[si]
                        if min(geom.dist(h, s.start), geom.dist(h, s.end)) > 1e-9:
                            self.assertIn(h, left, where)
                if act == 'node_delete' and self.c.keep_off_points:     # un point en courbe part sans ses voisins
                    left = {h for c in after.contours for h in offs(c)}
                    for ci, c in enumerate(cs):
                        ks = [k for k in range(N.node_count(c)) if (ci, k) not in sel]
                        ends = {N.node_point(c, k) for k in range(N.node_count(c))}
                        for si, w, h in N.handles(c):
                            alive = len(ks) > 1 and (c.closed or ks[0] <= si < ks[-1])     # (bout d'un ouvert)
                            if alive and (ci, si, w) not in hsel and min(geom.dist(h, e) for e in ends) > 1e-9:
                                self.assertIn(h, left, where)
                if after != before:
                    self.w.undo()
                    self.assertEqual(self.shape().path, before, where)
                    self.w.redo()
                    self.assertEqual(self.shape().path, after, where)


if __name__ == '__main__':
    unittest.main()
