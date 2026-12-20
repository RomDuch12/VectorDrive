"""Round rf2pt (demandes du 09/12, vers 14 h 40 et 14 h 45) — Mode Point :
1. « F2 position décrit les coordonnées du point sélectionné » : X et Y du panneau Dimensions et positionnement donnent
   la position des points choisis (en et hors courbe), depuis l'origine des coordonnées ; plusieurs points : le point
   de référence de leur encadrement ; X ou Y tapé déplace les points en un pas d'annulation ; L, H, rotation, échelle
   grisées ; la forme revient en sortant du Mode Point ; F2 va à X.
2. « supprimer un point en courbe ne supprime pas les hors courbe voisins » : un point en courbe supprimé emporte ses
   points hors courbe voisins (coniques de TypeEdit, cubiques, mélanges, bouts de contour), plusieurs à la fois en un
   pas d'annulation, un contour réduit à un seul point s'en va (sauf le dernier de la forme)."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rf2pt.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import geom, nodes as N  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.core.geom import Conic, Contour, Cubic, Line  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement


def te_circle(r_mm: float = 10.0) -> Contour:
    """Un cercle comme TypeEdit l'écrit dans un VND : quatre points en courbe, quatre hors courbe de poids cos 45°
    (coordonnées homogènes, en mètres), lu par l'import VND."""
    from vectordrive.io import vnd
    r, w = r_mm / 1000.0, math.cos(math.radians(45))
    on = [(r, 0), (0, r), (-r, 0), (0, -r)]
    off = [(r, r), (-r, r), (-r, -r), (r, -r)]
    pts = []
    for (x, y), (u, v) in zip(on, off):
        pts.append((x, y, 0.0, 1.0, 1))
        pts.append((u * w, v * w, 0.0, w, 0))
    return Contour(vnd.contour_segments(pts, True), True)


def lens() -> Contour:
    """Fermé, deux points en courbe, deux coniques."""
    return Contour([Conic((0, 0), (5, 5), (10, 0), 1.0), Conic((10, 0), (5, -5), (0, 0), 1.0)], True)


def chained(c: Contour) -> bool:
    """Les segments se suivent (et se referment pour un contour fermé)."""
    segs = list(c.segments)
    pairs = zip(segs, segs[1:] + (segs[:1] if c.closed else []))
    return all(geom.dist(a.end, b.start) < 1e-9 for a, b in pairs)


def handle_count(c: Contour) -> int:
    return len(N.handles(c))


# --- 2. la règle seule (core.nodes) --------------------------------------------------------------------------------
class DeleteRule(unittest.TestCase):

    def test_te_conics_neighbours_go_with_the_node(self):
        c = te_circle()
        self.assertEqual([type(s) for s in c.segments], [Conic] * 4)
        self.assertEqual(handle_count(c), 4)
        before, after = N.node_point(c, 3), N.node_point(c, 1)
        d = N.delete_node(c, 0)
        self.assertEqual(len(d.segments), 3)
        self.assertEqual(handle_count(d), 2, 'avant : les deux contrôles voisins restaient (cubique)')
        line = next(s for s in d.segments if isinstance(s, Line))
        self.assertEqual((line.start, line.end), (before, after))
        self.assertTrue(chained(d))
        # le départ d'un contour fermé (nœud n - 1 : le segment qui le suit est le premier)
        d = N.delete_node(c, 3)
        self.assertEqual(handle_count(d), 2)
        self.assertIsInstance(d.segments[0], Line)
        self.assertEqual(d.segments[0].start, N.node_point(c, 2))
        self.assertTrue(chained(d))

    def test_cubic_and_line_mixes(self):
        c = Contour([Line((0, 0), (10, 0)), Cubic((10, 0), (15, 0), (20, 5), (20, 10)),
                     Cubic((20, 10), (20, 15), (25, 20), (30, 20))], False)
        d = N.delete_node(c, 1)                          # droite + cubique : la poignée du nœud suivant reste
        self.assertEqual(len(d.segments), 2)
        s = d.segments[0]
        self.assertIsInstance(s, Conic, 'avant : une cubique avec une poignée ajoutée au tiers de la droite')
        self.assertEqual((s.p0, s.p1, s.p2, s.w), ((0, 0), (20, 5), (20, 10), 1.0))
        self.assertTrue(chained(d))
        d = N.delete_node(c, 2)                          # cubique + cubique : les poignées des deux voisins
        self.assertEqual(d.segments[1], Cubic((10, 0), (15, 0), (25, 20), (30, 20)))
        # cubique + conique : la poignée du nœud d'avant seule → conique
        m = Contour([Cubic((0, 0), (0, 5), (5, 10), (10, 10)), Conic((10, 10), (15, 10), (20, 0), 0.7)], False)
        d = N.delete_node(m, 1)
        self.assertEqual(len(d.segments), 1)
        self.assertEqual((d.segments[0].p0, d.segments[0].p1, d.segments[0].p2), ((0, 0), (0, 5), (20, 0)))
        # une poignée confondue avec son nœud ne compte pas
        z = Contour([Cubic((0, 0), (0, 0), (5, 10), (10, 10)), Line((10, 10), (20, 10))], False)
        self.assertEqual(N.delete_node(z, 1).segments, [Line((0, 0), (20, 10))])

    def test_ends_of_open_contour_take_their_segment(self):
        c = Contour([Cubic((0, 0), (0, 5), (5, 10), (10, 10)), Line((10, 10), (20, 10)),
                     Conic((20, 10), (25, 10), (30, 0), 1.0)], False)
        first = N.delete_node(c, 0)
        self.assertEqual(first.segments, c.segments[1:])
        last = N.delete_node(c, 3)
        self.assertEqual(last.segments, c.segments[:-1])
        self.assertEqual(handle_count(last), 2)
        self.assertEqual(handle_count(N.delete_node(c, 2)), 2, 'avant : 4 (le contrôle de la conique gardé, une '
                                                              'poignée ajoutée sur la droite)')


class DeleteRuns(unittest.TestCase):
    """Plusieurs nœuds supprimés ensemble : par séries de nœuds consécutifs, chacune remplacée par un segment qui
    garde la poignée du nœud d'avant et celle du nœud d'après (relecture B2) ; l'ordre ne compte pas."""
    A, N1, N2, B = (0, 0), (10, 0), (20, 0), (30, 10)
    H1, H2, H3, H4, H5, H6 = (2, 5), (8, 5), (12, 5), (18, 5), (22, 5), (28, 15)

    def test_two_lines_before_a_curve(self):
        c = Contour([Line(self.A, self.N1), Line(self.N1, self.N2), Cubic(self.N2, self.H5, self.H6, self.B)], False)
        self.assertEqual(N.delete_nodes(c, {1, 2}).segments, [Conic(self.A, self.H6, self.B, 1.0)],
                         'un par un, du dernier au premier : Line(A, B), la poignée de B perdue')
        self.assertEqual(N.delete_nodes(c, [2, 1]), N.delete_nodes(c, [1, 2]))

    def test_cubic_chain(self):
        c = Contour([Cubic(self.A, self.H1, self.H2, self.N1), Cubic(self.N1, self.H3, self.H4, self.N2),
                     Cubic(self.N2, self.H5, self.H6, self.B)], False)
        self.assertEqual(N.delete_nodes(c, {1, 2}).segments, [Cubic(self.A, self.H1, self.H6, self.B)])

    def test_te_conic_chains(self):
        c = Contour([Conic(self.A, self.H1, self.N1, 0.7), Conic(self.N1, self.H3, self.N2, 0.7),
                     Conic(self.N2, self.H5, self.B, 0.7)], False)
        self.assertEqual(N.delete_nodes(c, {1, 2}).segments, [Line(self.A, self.B)])
        m = Contour([Conic(self.A, self.H1, self.N1, 1.0), Conic(self.N1, self.H3, self.N2, 1.0),
                     Cubic(self.N2, self.H5, self.H6, self.B)], False)
        self.assertEqual(N.delete_nodes(m, {1, 2}).segments, [Conic(self.A, self.H6, self.B, 1.0)])
        circle = te_circle()                             # cercle TypeEdit : deux nœuds voisins → une droite
        d = N.delete_nodes(circle, {0, 1})
        self.assertEqual(len(d.segments), 2)
        self.assertEqual(d.segments[0], Line(N.node_point(circle, 3), N.node_point(circle, 2)))
        self.assertTrue(chained(d))

    def test_closed_start_node_and_its_predecessor(self):
        p = [(0, 0), (10, 0), (20, 0), (20, 10), (0, 10)]     # nœuds 0 à 4 (le nœud k termine le segment k)
        hk = (5, 15)
        segs = [Line(p[4], p[0]), Line(p[0], p[1]), Line(p[1], p[2]), Line(p[2], p[3]),
                Cubic(p[3], hk, (2, 12), p[4])]
        c = Contour(segs, True)
        d = N.delete_nodes(c, {4, 0})
        self.assertEqual(d.segments[0], Conic(p[3], hk, p[1], 1.0), 'la poignée du nœud 3, qui reste, est gardée')
        self.assertEqual(d.segments[1:], segs[2:4])
        self.assertTrue(chained(d))

    def test_two_separate_runs(self):
        q = [(0, 0), (10, 0), (20, 0), (30, 0), (40, 0), (50, 0), (60, 0)]
        segs = [Cubic(q[0], (2, 3), (8, 3), q[1]), Line(q[1], q[2]), Cubic(q[2], (22, 3), (28, 3), q[3]),
                Line(q[3], q[4]), Line(q[4], q[5]), Cubic(q[5], (52, 3), (58, 3), q[6])]
        c = Contour(segs, False)
        d = N.delete_nodes(c, {1, 4, 5})
        self.assertEqual(d.segments, [Conic(q[0], (2, 3), q[2], 1.0), segs[2], Conic(q[3], (58, 3), q[6], 1.0)])
        self.assertTrue(chained(d))

    def test_two_runs_on_a_closed_contour(self):
        """Garde-fou (3e relecture) : deux séries séparées sur un contour fermé, l'une passant par le départ."""
        p = [(0, 0), (10, 0), (20, 0), (20, 10), (10, 10), (0, 10)]
        a1, a2, b1, b2, c1, c2 = (3, -3), (7, -3), (23, 3), (23, 7), (7, 13), (3, 13)
        segs = [Line(p[5], p[0]), Cubic(p[0], a1, a2, p[1]), Line(p[1], p[2]), Cubic(p[2], b1, b2, p[3]),
                Line(p[3], p[4]), Cubic(p[4], c1, c2, p[5])]
        d = N.delete_nodes(Contour(segs, True), {5, 0, 3})
        self.assertEqual(d.segments, [Cubic(p[4], c1, a2, p[1]), segs[2], Conic(p[2], b1, p[4], 1.0)])
        self.assertTrue(d.closed and chained(d))

    def test_one_node_same_as_delete_node(self):
        shapes = [te_circle(), geom.rect(0, 0, 20, 10),
                  Contour([Line((0, 0), (10, 0)), Cubic((10, 0), (15, 0), (20, 5), (20, 10)),
                           Conic((20, 10), (25, 15), (30, 10), 0.8)], False)]
        for c in shapes:
            for k in range(N.node_count(c)):
                self.assertEqual(N.delete_nodes(c, {k}), N.delete_node(c, k))
        self.assertEqual(N.delete_nodes(lens(), {0}), lens(), 'moins de deux nœuds restants : tel quel')


# --- fenêtre d'essai ------------------------------------------------------------------------------------------------
class Win(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.c = self.w.canvas
        self.d = self.w.dims

    def tearDown(self):
        self.w.modified = False
        self.w.close()

    def put(self, *contours) -> Shape:
        sh = Shape(path=geom.Path(list(contours)))
        self.c.doc.add(sh)
        self.c.select([sh])
        self.w.set_tool('node')
        self.t = self.c.tool_obj
        return sh

    def pick(self, sel=(), hsel=()):
        self.t.sel, self.t.hsel = set(sel), set(hsel)
        self.c.selectionChanged.emit()

    def xy(self):
        return round(self.d.fields['x'].value(), 6), round(self.d.fields['y'].value(), 6)

    def shape(self) -> Shape:
        (sh,) = [it for it in self.c.doc.iter_leaves() if isinstance(it, Shape)]
        return sh


# --- 1. F2 en Mode Point --------------------------------------------------------------------------------------------
class F2Points(Win):

    def test_one_node_read_from_the_origin(self):
        self.put(geom.rect(0, 0, 20, 10))
        self.c.set_origin(5, 2)                          # origine des coordonnées (règles, barre d'état, F2)
        self.pick({(0, 1)})                              # nœud 1 : (20, 10)
        self.assertEqual(self.xy(), (15, 8), 'avant : le centre de la forme (5, 3)')
        self.assertTrue(self.d.fields['x'].isEnabled() and self.d.fields['y'].isEnabled())
        for sb in (self.d.fields['w'], self.d.fields['h'], self.d.pct['w'], self.d.rot, self.d.scale):
            self.assertFalse(sb.isEnabled())
        self.assertFalse(self.d.pts_note.isHidden())

    def test_several_points_reference_of_their_frame(self):
        self.put(geom.rect(0, 0, 20, 10))
        self.pick({(0, 0), (0, 1)})                      # (20, 0) et (20, 10)
        self.assertEqual(self.xy(), (20, 5), 'centre de leur encadrement (référence au centre)')
        self.assertEqual((self.d.fields['w'].value(), self.d.fields['h'].value()), (0, 10))
        self.addCleanup(self.w.settings.remove, 'f2/reference')
        self.d.anchor.set_point((0.0, 0.0))
        self.d._set_reference((0.0, 0.0))
        self.assertEqual(self.xy(), (20, 0))

    def test_tangent_handle_position_and_move(self):
        self.put(Contour([Line((0, 0), (10, 0)), Cubic((10, 0), (15, 0), (20, 5), (20, 10))], False))
        self.pick(hsel={(0, 1, 1)})
        self.assertEqual(self.xy(), (15, 0))
        self.d.fields['x'].setValue(17)
        self.d.apply()
        s = self.shape().path.contours[0].segments[1]
        self.assertEqual((s.p0, s.p1, s.p2, s.p3), ((10, 0), (17, 0), (20, 5), (20, 10)))

    def test_typing_moves_the_points_in_one_undo_step(self):
        self.put(geom.rect(0, 0, 20, 10))
        self.c.set_origin(5, 2)
        self.pick({(0, 1)})
        steps = len(self.w._undo)
        self.d.fields['x'].setValue(25)                  # 30 dans le dessin ; Y laissé tel quel
        self.d.apply()
        c = self.shape().path.contours[0]
        self.assertEqual(N.node_point(c, 1), (30, 10), 'avant : toute la forme déplacée ou étirée')
        self.assertEqual([N.node_point(c, k) for k in (0, 2, 3)], [(20, 0), (0, 10), (0, 0)])
        self.assertEqual(len(self.w._undo), steps + 1)
        self.assertEqual(self.xy(), (25, 8))
        self.d.apply()                                   # rien de changé : rien de plus
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.assertEqual(self.shape().path.contours[0], geom.rect(0, 0, 20, 10))

    def test_value_left_as_shown_does_not_move(self):
        """Une valeur laissée telle qu'affichée (arrondie à 3 décimales par le champ) ne déplace rien (relecture m1)."""
        self.put(Contour([Line((1.0005, 2.0004), (10, 0)), Line((10, 0), (1.0005, 2.0004))], True))
        self.pick({(0, 1)})                              # (1.0005, 2.0004) : affiché arrondi
        steps = len(self.w._undo)
        self.d.apply()
        self.assertEqual(len(self.w._undo), steps)
        self.d.fields['y'].setValue(3)                   # Y tapé : X reste exact
        self.d.apply()
        self.assertEqual(N.node_point(self.shape().path.contours[0], 1), (1.0005, 3.0))
        self.assertEqual(len(self.w._undo), steps + 1)

    def dock(self):
        from PySide6.QtWidgets import QDockWidget
        d = self.d.parentWidget()
        while d is not None and not isinstance(d, QDockWidget):
            d = d.parentWidget()
        return d

    def test_hidden_panel_waits_until_shown(self):
        """Panneau caché : pas de mise à jour à chaque mouvement (relecture M1) ; montré, il est à jour."""
        self.w.show()
        self.put(geom.rect(0, 0, 20, 10))
        self.pick({(0, 1)})
        self.dock().hide()
        app.processEvents()
        self.assertFalse(self.d.isVisible())
        with mock.patch.object(self.d, 'refresh', wraps=self.d.refresh) as spy:
            self.t._translate_selected(1.0, 0.0)
        spy.assert_not_called()
        self.w.focus_dimensions()
        app.processEvents()
        self.assertTrue(self.d.isVisible())
        self.assertEqual(self.xy(), (21, 10))

    def test_follows_arrow_moves_and_comes_back_outside(self):
        self.w.show()
        self.w.focus_dimensions()                        # le panneau montré : il suit chaque mouvement
        app.processEvents()
        self.assertTrue(self.d.isVisible())
        self.put(geom.rect(0, 0, 20, 10))
        self.pick({(0, 1)})
        ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
        self.assertTrue(self.t.key(ev))
        x = N.node_point(self.shape().path.contours[0], 1)[0]
        self.assertGreater(x, 20)
        self.assertEqual(self.xy(), (round(x, 6), 10), 'avant : la position d’avant le déplacement')
        nav = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
        self.assertTrue(self.t.key(nav))                 # Maj + → : le point suivant
        self.assertEqual(self.xy(), (0, 10))
        self.w.set_tool('select')                        # en sortant : la forme entière
        bb = self.shape().bbox()
        self.assertEqual(self.xy(), (round((bb[0] + bb[2]) / 2, 6), 5))
        self.assertTrue(self.d.fields['w'].isEnabled())
        self.assertTrue(self.d.pts_note.isHidden())

    def test_f2_goes_to_x_not_to_the_form(self):
        sh = self.put(geom.rect(0, 0, 20, 10))
        self.pick({(0, 1)})
        with mock.patch.object(self.w, '_selected_form', return_value=sh), \
                mock.patch.object(self.w, 'edit_form') as form, \
                mock.patch.object(self.w, 'focus_dimensions') as focus:
            self.w.f2()
        form.assert_not_called()
        focus.assert_called_once()
        self.w.show()
        app.processEvents()
        self.w.focus_dimensions()
        app.processEvents()
        self.assertIs(app.focusWidget(), self.d.fields['x'])


# --- 2. suppression dans la fenêtre ---------------------------------------------------------------------------------
class DeletePoints(Win):
    """Règle du 09/12 : case « garde ses points hors courbe voisins » décochée (F10 › Dessin ; d'office cochée depuis
    le 16/12, voir l'essai du round de ce jour)."""

    def setUp(self):
        super().setUp()
        self.w.settings.setValue('dessin/garder_hors_courbe', False)
        self.addCleanup(self.w.settings.remove, 'dessin/garder_hors_courbe')
        self.w.apply_options()

    def test_several_nodes_menu_one_undo_step(self):
        self.put(te_circle())
        before = self.shape().path
        self.pick({(0, 0), (0, 1)})
        steps = len(self.w._undo)
        self.w.node_delete()                             # menu « Supprimer point »
        c = self.shape().path.contours[0]
        self.assertEqual(len(c.segments), 2)
        self.assertEqual(handle_count(c), 1, 'avant : quatre hors courbe gardés')
        self.assertTrue(chained(c))
        self.assertEqual(len(self.w._undo), steps + 1)
        self.assertEqual((self.t.sel, self.t.hsel), (set(), set()))
        self.w.undo()
        self.assertEqual(self.shape().path, before)
        # un point hors courbe seul (Suppr) : son segment devient droit, les points en courbe restent
        self.w.set_tool('select')
        self.c.select([self.shape()])
        self.w.set_tool('node')
        self.t = self.c.tool_obj
        self.pick(hsel={(0, 2, 1)})
        ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
        self.assertTrue(self.t.wants_key(ev))
        self.assertTrue(self.t.key(ev))
        c = self.shape().path.contours[0]
        self.assertEqual([type(s) for s in c.segments], [Conic, Conic, Line, Conic])

    def test_contour_reduced_to_one_point(self):
        self.put(lens(), geom.rect(20, 0, 10, 10))
        self.pick({(0, 0)})
        steps = len(self.w._undo)
        self.t.delete_selected()
        cs = self.shape().path.contours
        self.assertEqual(cs, [geom.rect(20, 0, 10, 10)], 'avant : la lentille restait telle quelle')
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.assertEqual(len(self.shape().path.contours), 2)

    def test_last_contour_of_the_shape_stays(self):
        """Le seul contour de la forme : il reste tel quel, un message le dit."""
        seen = []
        self.c.measured.connect(seen.append)
        one = self.put(Contour([Line((0, 0), (10, 0))], False))
        self.pick({(0, 0), (0, 1)})
        steps = len(self.w._undo)
        self.t.delete_selected()
        self.assertEqual(one.path.contours, [Contour([Line((0, 0), (10, 0))], False)])
        self.assertEqual(len(self.w._undo), steps)
        self.assertTrue(any('deux points' in s for s in seen))
        # avec une poignée choisie aussi : rien n'est enlevé, ni point ni poignée
        self.w.set_tool('select')
        sh = self.put(lens())
        self.pick({(0, 0)}, {(0, 1, 1)})
        seen.clear()
        self.t.delete_selected()
        self.assertEqual(sh.path.contours, [lens()])
        self.assertEqual(len(self.w._undo), steps)
        self.assertTrue(seen)

    def test_node_chosen_with_its_handles_keeps_the_neighbours(self):
        """Un rectangle de sélection autour de N prend aussi ses poignées : celles de A et B restent (relecture B1)."""
        a, h1, h2, n, h3, h4, b = (0, 0), (0, 5), (5, 10), (10, 10), (15, 10), (20, 5), (20, 0)
        self.put(Contour([Cubic(a, h1, h2, n), Cubic(n, h3, h4, b)], False))
        self.pick({(0, 1)}, {(0, 0, 2), (0, 1, 1)})
        self.t.delete_selected()
        self.assertEqual(self.shape().path.contours[0].segments, [Cubic(a, h1, h4, b)])
        self.w.undo()
        self.w.set_tool('select')
        self.c.select([self.shape()])
        self.w.set_tool('node')
        self.t = self.c.tool_obj
        self.pick({(0, 1)}, {(0, 0, 2)})                 # Maj + clic : N et une de ses poignées
        self.t.delete_selected()
        self.assertEqual(self.shape().path.contours[0].segments, [Cubic(a, h1, h4, b)])
        self.w.undo()
        self.w.set_tool('select')
        self.c.select([self.shape()])
        self.w.set_tool('node')
        self.t = self.c.tool_obj
        self.pick({(0, 1)}, {(0, 0, 1)})                 # N et la poignée de A, choisie exprès : elle part aussi
        self.t.delete_selected()
        self.assertEqual(self.shape().path.contours[0].segments, [Conic(a, h4, b, 1.0)])

    def test_neighbour_nodes_in_a_band_keep_the_curve_handle(self):
        """Deux coins droits avant une courbe, pris dans un rectangle de sélection (relecture B2)."""
        a, n1, n2, b, h5, h6 = (0, 0), (10, 0), (20, 0), (30, 10), (22, 5), (28, 15)
        self.put(Contour([Line(a, n1), Line(n1, n2), Cubic(n2, h5, h6, b)], False))
        self.pick({(0, 1), (0, 2)}, {(0, 2, 1)})          # h5, poignée de N2, part avec lui
        steps = len(self.w._undo)
        self.t.delete_selected()
        self.assertEqual(self.shape().path.contours[0].segments, [Conic(a, h6, b, 1.0)])
        self.assertEqual(len(self.w._undo), steps + 1)

    def test_run_and_a_handle_of_a_remaining_node(self):
        """Garde-fou (3e relecture) : une série et, dans la même suppression, une poignée d'un nœud qui reste choisie
        exprès — seule cette poignée part en plus, celle de B côté série reste."""
        a, n1, n2, b, c = (0, 0), (10, 0), (20, 0), (30, 10), (40, 0)
        h5, h6, k1, k2 = (22, 5), (28, 15), (32, 15), (38, 5)
        self.put(Contour([Line(a, n1), Line(n1, n2), Cubic(n2, h5, h6, b), Cubic(b, k1, k2, c)], False))
        self.pick({(0, 1), (0, 2)}, {(0, 3, 1)})          # k1 : poignée de B vers C
        steps = len(self.w._undo)
        self.t.delete_selected()
        self.assertEqual(self.shape().path.contours[0].segments, [Conic(a, h6, b, 1.0), Conic(b, k2, c, 1.0)])
        self.assertEqual(len(self.w._undo), steps + 1)

    def test_several_contours_at_once(self):
        """Garde-fou (3e relecture) : un contour vidé, un ponté, un intact, en un pas Défaire."""
        a, n1, n2, b, h5, h6 = (40, 0), (50, 0), (60, 0), (70, 10), (62, 5), (68, 15)
        rect = geom.rect(0, 20, 10, 10)
        self.put(lens(), Contour([Line(a, n1), Line(n1, n2), Cubic(n2, h5, h6, b)], False), rect)
        before = self.shape().path
        self.pick({(0, 0), (1, 1), (1, 2)})
        steps = len(self.w._undo)
        self.t.delete_selected()
        self.assertEqual(self.shape().path.contours, [Contour([Conic(a, h6, b, 1.0)], False), rect])
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.assertEqual(self.shape().path, before)

    def test_node_chosen_with_conic_controls(self):
        """Coniques : N et les contrôles qui le touchent → droite ; un contrôle d'un autre segment choisi part aussi."""
        c = te_circle()
        self.put(c)
        self.pick({(0, 0)}, {(0, 0, 1), (0, 1, 1)})
        self.t.delete_selected()
        d = self.shape().path.contours[0]
        self.assertEqual(len(d.segments), 3)
        self.assertEqual(handle_count(d), 2)
        self.assertTrue(chained(d))
        self.w.undo()
        self.w.set_tool('select')
        self.c.select([self.shape()])
        self.w.set_tool('node')
        self.t = self.c.tool_obj
        self.pick({(0, 0)}, {(0, 2, 1)})                 # le contrôle d'un segment qui ne touche pas N
        self.t.delete_selected()
        d = self.shape().path.contours[0]
        self.assertEqual(handle_count(d), 1)
        self.assertEqual([type(s) for s in d.segments].count(Line), 2)


if __name__ == '__main__':
    unittest.main()
