"""Round raligne (demande du 19/12) :
1. « Alt+V et Alt+H répartition equidist entre 1er et dernier : option espaces de x mm » : Répartir H et V à un espace
   retenu, pour des objets (entre bords) et pour des points (Mode Point) ; équidistant reste le réglage d'office.
2. « Mode point : New fonction aligner les points : 2 premiers selectionnés donnent la direction les suivants sont
   alignés par projection orthogonale ».
3. « Après avoir utilisé un alignement/centrage H V C, déselectionner l'objet réf et garder sel l'objet qui vient d'être
   déplacé » : la référence sert encore à l'alignement suivant tant que la sélection ne change pas."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'raligne.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QToolButton  # noqa: E402

from vectordrive.core import geom, nodes as N  # noqa: E402
from vectordrive.core.document import Plate, Shape  # noqa: E402
from vectordrive.core.geom import Contour, Cubic, Line  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement

SHIFT, NONE = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier


def poly(*pts) -> Contour:
    return Contour([Line(a, b) for a, b in zip(pts, pts[1:])], False)


def pts_of(c) -> list:
    return [N.node_point(c, k) for k in range(N.node_count(c))]


class Near(unittest.TestCase):
    def near(self, got, want, places=9):
        self.assertEqual(len(got), len(want))
        for g, w in zip(got, want):
            for a, b in zip(g, w):
                self.assertAlmostEqual(a, b, places=places, msg=f'{got} / {want}')


class PointsGeometry(Near):
    LINE = ((0, 0), (1, 5), (7, 1), (12, 3))

    def test_equal_steps_between_first_and_last(self):
        c = poly(*self.LINE)
        (got,), stuck = N.distribute_points([c], {(0, k) for k in range(4)}, set(), 'h')
        self.near(pts_of(got), [(0, 0), (4, 5), (8, 1), (12, 3)])
        self.assertEqual(stuck, 0)
        (got,), _ = N.distribute_points([c], {(0, k) for k in range(4)}, set(), 'v')         # de bas en haut
        self.near(pts_of(got), [(0, 0), (1, 5), (7, 5 / 3), (12, 10 / 3)])

    def test_fixed_step_from_the_first(self):
        c = poly(*self.LINE)
        (got,), _ = N.distribute_points([c], {(0, k) for k in range(4)}, set(), 'h', 2.5)
        self.near(pts_of(got), [(0, 0), (2.5, 5), (5, 1), (7.5, 3)])
        (got,), _ = N.distribute_points([c], {(0, 1), (0, 3)}, set(), 'h', 2.5)               # deux suffisent
        self.near(pts_of(got), [(0, 0), (1, 5), (7, 1), (3.5, 3)])

    def test_not_enough_points(self):
        c = poly(*self.LINE)
        self.assertEqual(N.distribute_points([c], {(0, 0), (0, 2)}, set(), 'h'), ([c], 0))
        self.assertEqual(N.distribute_points([c], {(0, 2)}, set(), 'h', 4.0), ([c], 0))

    def test_twice_changes_nothing_more(self):
        c = poly((0, 0), (0.1, 1), (0.7, 2), (1.3, 1), (2.9, 0))
        sel = {(0, k) for k in range(5)}
        for gap in (None, 0.3):
            once, _ = N.distribute_points([c], sel, set(), 'h', gap)
            self.assertEqual(N.distribute_points(once, sel, set(), 'h', gap)[0], once)

    def test_off_curve_points(self):
        c = Contour([Cubic((0, 0), (1, 4), (9, 4), (12, 0))], False)
        (got,), _ = N.distribute_points([c], {(0, 0), (0, 1)}, {(0, 0, 1), (0, 0, 2)}, 'h')
        self.assertEqual(got.segments[0].p0, (0, 0))
        self.near([got.segments[0].p1, got.segments[0].p2, got.segments[0].p3], [(4, 4), (8, 4), (12, 0)])

    def test_projection_on_the_line_of_two_points(self):
        c = poly((0, 0), (10, 10), (4, 0), (20, 0), (-3, 1))
        (got,), stuck = N.project_on_line([c], {(0, k) for k in range(5)}, set(), (0, 0), (0, 1))
        self.assertEqual(stuck, 0)
        self.near(pts_of(got), [(0, 0), (10, 10), (2, 2), (10, 10), (-1, -1)])                # au-delà aussi
        self.assertEqual(pts_of(got)[:2], [(0, 0), (10, 10)], 'les deux premiers ne bougent pas')

    def test_projection_order_gives_the_direction(self):
        c = poly((0, 0), (10, 10), (4, 0))
        sel = {(0, 0), (0, 1), (0, 2)}
        (got,), _ = N.project_on_line([c], sel, set(), (0, 2), (0, 0))                        # l'axe X
        self.near(pts_of(got), [(0, 0), (10, 0), (4, 0)])

    def test_projection_same_first_points(self):
        c = poly((0, 0), (5, 5), (0, 0), (9, 1))
        self.assertIsNone(N.project_on_line([c], {(0, 0), (0, 2), (0, 3)}, set(), (0, 0), (0, 2)))

    def test_projection_takes_handles_along(self):
        a, m, b = (0, 0), (10, 4), (20, 0)
        c = Contour([Cubic(a, (2, 3), (8, 4), m), Cubic(m, (12, 4), (18, 3), b)], False)
        (got,), _ = N.project_on_line([c], {(0, 0), (0, 1), (0, 2)}, set(), (0, 0), (0, 2))
        s, t = got.segments
        self.near([s.p3, s.p2, t.p1], [(10, 0), (8, 0), (12, 0)])                             # ses poignées suivent
        self.near([s.p1, t.p2], [(2, 3), (18, 3)])                                            # les autres restent
        (got,), _ = N.project_on_line([c], {(0, 0), (0, 2)}, {(0, 0, 2)}, (0, 0), (0, 2))     # une poignée choisie
        s, t = got.segments
        self.near([s.p2, s.p3], [(8, 0), (10, 4)])
        self.assertTrue(N.is_smooth(got, 1), 'la poignée d’en face tourne avec elle')
        self.assertAlmostEqual(math.dist(t.p1, m), 2)

    def test_a_handle_may_give_the_direction(self):
        c = Contour([Cubic((0, 0), (3, 0), (8, 4), (10, 7))], False)
        (got,), _ = N.project_on_line([c], {(0, 0), (0, 1)}, {(0, 0, 1)}, (0, 0), (0, 0, 1))
        self.near([got.segments[0].p0, got.segments[0].p1, got.segments[0].p3], [(0, 0), (3, 0), (10, 0)])


class Win(Near):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.c = self.w.canvas
        self.addCleanup(self.clean)
        self.shift = False
        p = mock.patch.object(type(self.w), '_shift_held', staticmethod(lambda: self.shift))
        p.start()
        self.addCleanup(p.stop)
        self.box = mock.patch.object(QMessageBox, 'information').start()
        self.addCleanup(mock.patch.stopall)

    def clean(self):
        self.w.fao_guard.close_box()
        for k in ('repartir/mode', 'espacer/ecart', 'cad/repartir'):
            self.w.settings.remove(k)
        self.w.modified = False
        self.w.close()

    def said(self) -> str:
        return self.w.statusBar().currentMessage()

    # objets
    def rects(self, *boxes) -> list:
        out = [Shape(path=geom.Path([geom.rect(*b)])) for b in boxes]
        for s in out:
            self.c.doc.add(s)
        return out

    def now(self, it):
        return next(x for x in self.c.doc.iter_leaves() if x.id == it.id).bbox()

    def select(self, *items):
        ids = {x.id: x for x in self.c.doc.iter_leaves()}
        self.c.select([ids[i.id] for i in items])

    def chosen(self) -> list:
        return [x.id for x in self.c.selection]

    # points
    def put(self, *contours) -> Shape:
        sh = Shape(path=geom.Path(list(contours)))
        self.c.doc.add(sh)
        self.w.set_tool('select')
        self.c.select([sh])
        self.w.set_tool('node')
        self.t = self.c.tool_obj
        self.c.fit((-20, -20, 40, 40))                   # des points bien séparés à l'écran
        return sh

    def click(self, at, mods=NONE):
        self.band(at, at, mods)

    def band(self, a, b, mods=NONE):
        ev = mock.Mock()
        ev.modifiers.return_value = mods
        self.t.press(self.c.to_screen(*a), a, ev)
        if a != b:
            self.t.move(self.c.to_screen(*b), b, ev)
        self.t.release(self.c.to_screen(*b), b, ev)

    def points(self) -> list:
        return pts_of(next(it for it in self.c.doc.iter_leaves() if isinstance(it, Shape)).path.contours[0])


class Distribute(Win):
    BOXES = ((0, 0, 10, 10), (12, 3, 4, 4), (40, 0, 10, 10))

    def test_equal_by_default(self):
        a, b, d = self.rects(*self.BOXES)
        self.select(a, b, d)
        self.w.A['distribute_h'].trigger()
        self.near([self.now(x)[:1] for x in (a, b, d)], [(0,), (23,), (40,)])
        self.assertIn('entre le premier et le dernier', self.said())

    def test_fixed_gap_between_edges(self):
        a, b, d = self.rects(*self.BOXES)
        self.w.distribute_settings(params={'mode': 'espace', 'gap': 2.5})
        self.assertEqual(self.w.distribute_gap(), 2.5)
        self.select(a, b, d)
        steps = len(self.w._undo)
        self.w.A['distribute_h'].trigger()
        self.near([self.now(x)[:1] for x in (a, b, d)], [(0,), (12.5,), (19,)])
        self.assertEqual(len(self.w._undo), steps + 1)
        self.assertIn('2.5 mm', self.said())
        self.w.undo()
        self.near([self.now(x)[:1] for x in (a, b, d)], [(0,), (12,), (40,)])
        self.select(a, d)                                # deux objets suffisent
        self.w.A['distribute_h'].trigger()
        self.assertAlmostEqual(self.now(d)[0], 12.5)
        self.box.assert_not_called()

    def test_centres_stay_equal(self):
        a, b, d = self.rects(*self.BOXES)
        self.w.distribute_settings(params={'mode': 'espace', 'gap': 2.5})
        self.select(a, b, d)
        self.w.A['distribute_hc'].trigger()
        self.near([self.now(x)[:1] for x in (a, b, d)], [(0,), (23,), (40,)])

    def test_the_setting_is_kept_and_shared(self):
        from vectordrive.ui import option_cards
        from vectordrive.ui.options import option_of, value
        self.assertEqual(option_of('repartir/mode').default, 'egal')
        self.assertIsNone(self.w.distribute_gap())
        self.w.distribute_settings(params={'mode': 'espace', 'gap': 7.0})
        self.assertEqual(value(self.w.settings, 'espacer/ecart'), 7.0, 'celui d’Espacer H et V')
        self.w.distribute_settings(params={'mode': 'egal'})                                   # la valeur reste
        self.assertIsNone(self.w.distribute_gap())
        self.assertEqual(value(self.w.settings, 'espacer/ecart'), 7.0)
        keys = [k for _t, _i, ks in option_cards.CARDS['Dessin'] for k in ks]
        self.assertIn('repartir/mode', keys)
        self.assertIn('espacer/ecart', keys)
        for k in ('distribute_h', 'distribute_v'):
            self.assertIsNotNone(self.w._tool_settings(self.w.A[k]), 'clic droit sur le bouton')

    def test_alt_h_outside_point_mode_distributes(self):
        a, b, d = self.rects(*self.BOXES)
        self.select(a, b, d)
        self.w.A['node_align_h'].trigger()               # Alt+H (jeux TypeEdit) ; avant : un refus
        self.assertAlmostEqual(self.now(b)[0], 23)
        self.box.assert_not_called()
        self.select(a, b, d)
        self.w.A['node_align_v'].trigger()
        self.assertEqual([self.now(x)[0] for x in (a, d)], [0, 40])
        self.c.select([])
        self.w.A['node_align_h'].trigger()
        self.box.assert_called_once()                    # rien de choisi : le message d'avant

    def test_points_in_point_mode(self):
        self.put(poly((0, 0), (1, 5), (7, 1), (12, 3)))
        self.t.select_all_nodes()
        steps = len(self.w._undo)
        self.w.A['distribute_h'].trigger()
        self.near(self.points(), [(0, 0), (4, 5), (8, 1), (12, 3)])
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.A['distribute_h'].trigger()               # déjà répartis : pas de pas vide
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.distribute_settings(params={'mode': 'espace', 'gap': 3})
        self.w.A['distribute_h'].trigger()
        self.near(self.points(), [(0, 0), (3, 5), (6, 1), (9, 3)])
        self.box.assert_not_called()

    def test_too_few_points_says_it(self):
        self.put(poly((0, 0), (1, 5), (7, 1)))
        self.t.sel = {(0, 0), (0, 1)}
        self.w.A['distribute_h'].trigger()
        self.assertIn('trois points', self.said())
        self.near(self.points(), [(0, 0), (1, 5), (7, 1)])

    def test_space_command_on_points(self):
        from vectordrive.ui import dialogs
        self.put(poly((0, 0), (1, 5), (7, 1)))
        self.t.select_all_nodes()
        with mock.patch.object(dialogs.ParamsDialog, 'exec', lambda dlg: dlg.fields['gap'].setValue(4.0) or 1):
            self.w.space_items('h')
        self.near(self.points(), [(0, 0), (4, 5), (8, 1)])


class AlignOnTwoPoints(Win):
    P = ((0, 0), (10, 10), (4, 0), (20, 4))

    def test_click_order_gives_the_direction(self):
        self.put(poly(*self.P))
        self.click(self.P[2])                            # (4, 0) puis (0, 0) : l'axe X
        self.click(self.P[0], SHIFT)
        self.click(self.P[1], SHIFT)
        self.click(self.P[3], SHIFT)
        steps = len(self.w._undo)
        self.w.A['node_align_line'].trigger()
        self.near(self.points(), [(0, 0), (10, 0), (4, 0), (20, 0)])
        self.assertEqual(len(self.w._undo), steps + 1, 'un seul pas')
        self.assertIn('2 point', self.said())
        self.w.A['node_align_line'].trigger()            # déjà alignés : pas de pas vide
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.near(self.points(), self.P)

    def test_two_clicks_then_a_rectangle(self):
        self.put(poly(*self.P))
        self.click(self.P[0])
        self.click(self.P[1], SHIFT)
        self.band((2, -3), (25, 6), SHIFT)
        self.w.node_align_line()
        self.near(self.points(), [(0, 0), (10, 10), (2, 2), (12, 12)])

    def test_the_order_follows_a_deselection(self):
        self.put(poly(*self.P))
        for k, mods in ((0, NONE), (1, SHIFT), (2, SHIFT), (0, SHIFT), (3, SHIFT), (0, SHIFT)):
            self.click(self.P[k], mods)                  # 0 ôté puis repris : 1 et 2 sont les premiers
        self.assertEqual(self.t.leading_pair(), ((0, 1), (0, 2)))
        self.click(self.P[3])                            # (déjà choisi : la sélection reste, comme avant)
        self.t.key(mock.Mock(**{'key.return_value': Qt.Key.Key_Right, 'modifiers.return_value': SHIFT}))
        self.click(self.P[2], SHIFT)                     # le point pris au clavier est le premier
        first = next(iter(self.t.batches[0]))
        self.assertEqual(self.t.leading_pair(), (first, (0, 2)))

    def test_messages(self):
        self.put(poly((0, 0), (10, 10), (0, 0), (20, 4)))
        before, steps = self.points(), len(self.w._undo)
        self.click((10, 10))
        self.click((20, 4), SHIFT)
        self.w.node_align_line()
        self.assertIn('au moins trois points', self.said())
        self.t.select_all_nodes()                        # pris d'un coup : pas de premiers
        self.t.batches = []
        self.w.node_align_line()
        self.assertIn('cliquez d’abord', self.said())
        self.t.sel, self.t.hsel, self.t.batches = {(0, 0), (0, 2), (0, 3)}, set(), [{(0, 0)}, {(0, 2)}, {(0, 3)}]
        self.w.node_align_line()
        self.assertIn('confondus', self.said())
        self.assertEqual((self.points(), len(self.w._undo)), (before, steps))
        self.w.set_tool('select')
        self.w.node_align_line()
        self.assertIn('en Mode Point', self.said())
        self.box.assert_not_called()

    def test_button_key_and_free_shortcut(self):
        from vectordrive.ui import icons, shortcuts as S
        self.assertIn('node_align_line', icons.ICONS)
        self.assertEqual([s.toString() for s in self.w.A['node_align_line'].shortcuts()], ['Alt+J'])
        eff = S.effective(self.w._default_shortcuts, 'typeedit_classique', None, {})
        self.assertEqual([k for k, v in eff.items() if 'Alt+J' in v], ['node_align_line'])
        self.assertTrue([b for b in self.w.findChildren(QToolButton)
                         if b.defaultAction() is self.w.A['node_align_line'] and self.w._in_ribbon(b)])


class Reference(Win):
    BOXES = ((0, 0, 10, 10), (50, 30, 4, 4), (80, 80, 20, 2))

    def test_the_reference_is_deselected(self):
        for kind in ('left', 'hcenter', 'right', 'top', 'vcenter', 'bottom', 'center', 'left_out', 'right_out',
                     'top_out', 'bottom_out'):
            a, b, d = self.rects(*self.BOXES)
            self.select(a, b, d)
            self.w.A[f'align_{kind}'].trigger()
            self.assertEqual(self.chosen(), [b.id, d.id], kind)
            self.assertEqual(self.now(a), (0, 0, 10, 10), kind)

    def test_h_then_v_keep_the_same_reference(self):
        a, b, d = self.rects(*self.BOXES)
        self.c.doc.plate = Plate(x=-200, y=-200, width=400, height=400)
        self.select(a, b)
        self.w.align('vcenter')
        self.w.align('hcenter')                          # seul choisi : avant, la plaque aurait servi
        self.near([self.now(b)], [(3, 3, 7, 7)])
        self.assertEqual(self.chosen(), [b.id])
        self.select(a, b, d)
        self.w.align('left')
        self.w.align('bottom')                           # sur `a`, pas sur le premier des deux restants
        self.near([self.now(b)[:2], self.now(d)[:2]], [(0, 0), (0, 0)])
        self.w.align('left_out')
        self.near([self.now(b)[2:3], self.now(d)[2:3]], [(0,), (0,)])

    def test_a_move_keeps_it_a_new_selection_forgets_it(self):
        a, b, d = self.rects(*self.BOXES)
        self.c.doc.plate = Plate(x=100, y=100, width=100, height=100)
        self.select(a, b)
        self.w.align('left')
        self.c.transform_selection(geom.Affine.translation(5, 5))                             # les mêmes objets
        self.w.align('left')
        self.assertAlmostEqual(self.now(b)[0], 0)
        self.c.select([])
        self.select(b)                                   # choisi de nouveau : la plaque
        self.w.align('left')
        self.assertAlmostEqual(self.now(b)[0], 100)
        self.assertEqual(self.chosen(), [b.id])
        self.select(d, b)                                # une autre référence
        self.w.align('left')
        self.assertAlmostEqual(self.now(b)[0], 80)

    def test_undo_gives_back_the_selection(self):
        a, b, d = self.rects(*self.BOXES)
        self.select(a, d, b)
        steps = len(self.w._undo)
        self.w.align('left')
        self.w.align('bottom')
        self.assertEqual(len(self.w._undo), steps + 2)
        self.w.undo()
        self.assertEqual(self.chosen(), [d.id, b.id])
        self.assertAlmostEqual(self.now(b)[1], 30)
        self.w.align('top')                              # la référence est revenue aussi
        self.assertAlmostEqual(self.now(b)[3], 10)
        self.w.undo()
        self.w.undo()
        self.assertEqual(self.chosen(), [a.id, d.id, b.id])                                   # dans leur ordre
        self.near([self.now(b)], [(50, 30, 54, 34)])
        self.w.redo()
        self.assertAlmostEqual(self.now(b)[0], 0)

    def test_the_message_is_seen(self):
        bar = self.w.statusBar()
        self.w.resize(3000, 900)                         # (sans police, les textes des essais sont très larges)
        self.w.show()
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        bar.clearMessage()
        app.processEvents()
        self.w.align('left')
        app.processEvents()
        self.assertIn('référence', self.said())
        self.assertTrue(self.w.lbl_sel.isVisible(), 'la taille et le périmètre, toujours (15/11)')
        self.assertIn('Périmètre', self.w.lbl_sel.text())
        left = min(x.x() for x in bar.findChildren(QLabel) if x.isVisible() and x.text())     # la place du message
        self.assertGreater(left, 100)                    # avant : 2 px, aucun message ne se voyait

    def test_the_message_survives_the_pointer(self):
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QEnterEvent
        self.w.resize(1600, 900)
        self.w.show()
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        act = self.w.A['align_left']
        button = next(x for x in self.w.findChildren(QToolButton) if x.defaultAction() is act and self.w._in_ribbon(x))
        act.trigger()
        said = self.said()
        at = QPointF(3, 3)
        app.sendEvent(button, QEnterEvent(at, at, at))   # la bulle d'état du bouton, puis la souris s'en va
        self.assertTrue(self.w.lbl_sel.isVisible())
        app.sendEvent(button, QEvent(QEvent.Type.Leave))
        app.processEvents()
        self.assertIn('référence', said)
        self.assertEqual(self.said(), said)
        self.c.select([])                                # oubliée : le message aussi
        app.processEvents()
        self.assertEqual(self.said(), '')

    def test_nothing_changes_without_a_reference(self):
        self.c.doc.plate = None
        a, b, _d = self.rects(*self.BOXES)
        self.select(b)
        steps = len(self.w._undo)
        self.w.align('left')                             # ni autre objet, ni plaque : avant, un pas vide
        self.assertEqual((self.chosen(), len(self.w._undo)), ([b.id], steps))
        self.w.align('left_out')
        self.assertEqual((self.chosen(), len(self.w._undo)), ([b.id], steps))
        self.assertIn('référence', self.said())
        self.assertEqual(self.now(a), (0, 0, 10, 10))

    def test_plate_commands_keep_the_selection(self):
        self.c.doc.plate = Plate(x=0, y=0, width=200, height=200)
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align_to_plate('left')
        self.assertEqual(self.chosen(), [a.id, b.id])
        self.w.center_on_plate()
        self.assertEqual(set(self.chosen()), {a.id, b.id})

    def test_reference_hidden_or_gone(self):
        self.c.doc.plate = None
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align('left')
        next(x for x in self.c.doc.iter_leaves() if x.id == a.id).visible = False
        self.w.align('bottom')                           # un objet caché ne sert plus de référence
        self.assertAlmostEqual(self.now(b)[1], 30)

    def test_shift_copies_without_the_reference(self):
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        self.shift = True
        self.w.A['align_left'].trigger()
        leaves = list(self.c.doc.iter_leaves())
        self.assertEqual(len(leaves), 4, 'une copie de l’objet placé, aucune de la référence')
        self.assertEqual(self.now(b), (50, 30, 54, 34))
        self.near([self.c.selection_bbox()], [(0, 30, 4, 34)])
        self.w.A['align_bottom'].trigger()               # la même référence pour la copie suivante
        self.near([self.c.selection_bbox()], [(0, 0, 4, 4)])
        self.w.undo()
        self.w.undo()
        self.assertEqual(len(list(self.c.doc.iter_leaves())), 3)
        self.assertEqual(self.chosen(), [a.id, b.id])

    def test_redo_then_undo_gives_back_the_selection_again(self):
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align('left')
        self.w.undo()
        self.w.redo()
        self.w.undo()
        self.assertEqual(self.chosen(), [a.id, b.id])


class ReferenceInOtherCommands(Win):
    """Relecture du 19/12 : la référence gardée devant Répartir, Espacer, Même taille, et Maj."""
    BOXES = ((0, 0, 10, 10), (12, 3, 4, 4), (40, 5, 10, 2))

    def aligned(self) -> list:
        out = self.rects(*self.BOXES)
        self.select(*out)
        self.w.A['align_vcenter'].trigger()
        self.assertEqual(self.chosen(), [x.id for x in out[1:]])
        return out

    def test_distribute_counts_the_reference(self):
        a, b, d = self.aligned()
        self.w.A['distribute_h'].trigger()
        self.box.assert_not_called()
        self.near([self.now(x)[:1] for x in (a, b, d)], [(0,), (23,), (40,)])
        self.assertEqual(set(self.chosen()), {a.id, b.id, d.id}, 'on voit ce qui a été réparti')

    def test_space_counts_the_reference(self):
        from vectordrive.ui import dialogs
        a, b, d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align('bottom')                           # un seul objet reste choisi
        with mock.patch.object(dialogs.ParamsDialog, 'exec', lambda dlg: dlg.fields['gap'].setValue(5.0) or 1):
            self.w.space_items('h')
        self.box.assert_not_called()
        self.near([self.now(x)[:1] for x in (a, b, d)], [(0,), (15,), (40,)])
        self.assertEqual(set(self.chosen()), {a.id, b.id})

    def test_a_locked_reference_is_not_moved(self):
        a, b, d = self.rects((0, 0, 10, 10), (-30, 3, 4, 4), (40, 5, 10, 2))
        self.select(a, b, d)
        self.w.align('bottom')
        next(x for x in self.c.doc.iter_leaves() if x.id == a.id).locked = True
        self.w.A['distribute_h'].trigger()
        self.assertEqual(self.now(a), (0, 0, 10, 10))
        self.box.assert_called_once()                    # deux objets : pas assez

    def test_same_size_takes_the_reference_as_model(self):
        a, b, d = self.aligned()
        self.w.same_size_items('both')
        self.near([self.now(x) for x in (a, b, d)], [(0, 0, 10, 10), (9, 0, 19, 10), (40, 0, 50, 10)])
        self.assertEqual(self.chosen(), [b.id, d.id])
        self.w.align('left')                             # elle sert toujours
        self.assertEqual(self.now(d)[0], 0)
        self.select(a, b)
        self.w.align('top')
        self.w.same_size_items('h')                      # un seul objet choisi : la référence suffit
        self.box.assert_not_called()

    def test_shift_on_distribute_and_same_size(self):
        a, b, d = self.aligned()
        self.shift = True
        self.w.A['distribute_hc'].trigger()
        self.box.assert_not_called()
        self.assertEqual(len(self.c.selection), 3)
        self.assertEqual(sorted(round(x.bbox()[0], 3) for x in self.c.selection), [0, 23, 40])
        self.w.undo()
        self.assertEqual(len(list(self.c.doc.iter_leaves())), 3)
        self.select(a, b, d)
        self.shift = False
        self.w.align('vcenter')
        self.shift = True
        self.w.A['same_both'].trigger()                  # le modèle n'est pas copié
        self.assertEqual(len(list(self.c.doc.iter_leaves())), 5)
        self.assertEqual([self.now(x) for x in (a, b)], [(0, 0, 10, 10), (12, 3, 16, 7)])
        self.assertEqual(self.c.selection_bbox(), (9, 0, 50, 10))

    def test_shift_alt_h_outside_point_mode_does_not_copy(self):
        a, b, d = self.rects(*self.BOXES)
        self.select(a, b, d)
        self.shift = True
        self.w.A['node_align_h'].trigger()
        self.assertEqual(len(list(self.c.doc.iter_leaves())), 3, 'le premier et le dernier seraient gravés deux fois')
        self.assertAlmostEqual(self.now(b)[0], 23)
        self.put(poly((0, 0), (1, 5), (7, 1)))           # en Mode Point : la copie, comme avant
        self.t.select_all_nodes()
        self.w.A['node_align_h'].trigger()
        self.assertEqual(len(list(self.c.doc.iter_leaves())), 5)


class ReferenceForgotten(Win):
    BOXES = ((0, 0, 10, 10), (50, 30, 20, 20), (80, 80, 20, 2))

    def mouse(self, a, b=None, mods=NONE):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        p, q = (QPoint(*(round(v) for v in self.c.to_screen(*at).toTuple())) for at in (a, b or a))
        left = Qt.MouseButton.LeftButton
        QTest.mousePress(self.c, left, mods, p)
        if b is not None:
            QTest.mouseMove(self.c, (p + q) / 2)
            QTest.mouseMove(self.c, q)
        QTest.mouseRelease(self.c, left, mods, q)

    def ready(self) -> list:
        self.w.resize(1400, 800)
        self.w.show()
        out = self.rects(*self.BOXES)
        self.c.doc.plate = Plate(x=-10, y=-10, width=120, height=120)
        self.w.set_tool('select')
        self.c.fit((-20, -20, 120, 120))
        app.processEvents()
        return out

    def test_a_click_on_the_aligned_object_forgets_it(self):
        a, b, _d = self.ready()
        self.select(a, b)
        self.w.align('left')
        self.mouse((0, 35))                              # sur son bord : déjà choisi, la sélection ne change pas
        self.assertEqual(self.chosen(), [b.id])
        self.assertNotIn('référence', self.said())
        self.w.align('bottom')
        self.assertAlmostEqual(self.now(b)[1], -10, msg='sur la plaque, plus sur la référence')

    def test_a_rectangle_around_it_forgets_it(self):
        a, b, _d = self.ready()
        self.select(a, b)
        self.w.align('left')
        self.mouse((-5, 25), (25, 55))
        self.assertEqual(self.chosen(), [b.id])
        self.w.align('bottom')
        self.assertAlmostEqual(self.now(b)[1], -10)

    def test_dragging_it_does_not(self):
        a, b, _d = self.ready()
        self.c.move_delay_ms = 0                         # (un glisser plus bref compte pour un clic)
        self.select(a, b)
        self.w.align('left')
        self.mouse((0, 35), (30, 65))
        self.assertEqual(self.chosen(), [b.id])
        self.assertGreater(self.now(b)[0], 10)
        self.w.align('bottom')
        self.assertAlmostEqual(self.now(b)[1], 0)

    def test_a_new_rectangle_of_points_has_no_first_pair(self):
        pts = ((0, 0), (10, 10), (4, 0), (20, 4), (30, 30))
        self.put(poly(*pts))
        self.click(pts[2])
        self.click(pts[3], SHIFT)
        self.assertEqual(self.t.leading_pair(), ((0, 2), (0, 3)))
        self.band((-10, -10), (35, 35))                  # neuf, sans Maj : la sélection d'avant est vidée
        self.assertEqual(len(self.t.sel), 5)
        self.assertIsNone(self.t.leading_pair())
        self.w.node_align_line()
        self.near(self.points(), pts)
        self.assertIn('cliquez d’abord', self.said())

    def test_each_tab_has_its_own(self):
        from vectordrive.core.document import Document
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align('left')
        self.w.modified = True                           # (un onglet vide et intact serait remplacé)
        first = self.w.docs[self.w.doc_index]
        self.w._open_in_tab(Document(), None)
        self.assertIsNone(self.w._align_ref)
        e, f, _g = self.rects(*self.BOXES)
        self.select(e, f)
        self.w.align('left')
        self.w.switch_tab(next(i for i, t in enumerate(self.w.docs) if t is first))
        self.assertIsNone(self.w._align_ref)
        self.w.undo()
        self.assertEqual(self.chosen(), [a.id, b.id])

    def test_the_assistant_keeps_the_reference_of_the_user(self):
        from vectordrive.core.document import Document
        self.w.modified = True
        self.w.docs[self.w.doc_index].modified = True
        mine = self.w.docs[self.w.doc_index]             # l'onglet de l'assistant
        e, f, g = self.rects(*self.BOXES)
        self.w._open_in_tab(Document(), None)
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align('left')
        with self.w.agent_visit(mine):
            self.select(e, f, g)
            self.w.align('left')
        with self.w.agent_visit(mine):                   # l'outil suivant : sa référence à lui
            self.assertEqual(self.chosen(), [f.id, g.id])
            self.w.align('bottom')
            self.near([self.now(f)[:2], self.now(g)[:2]], [(0, 0), (0, 0)])
        self.assertEqual(self.chosen(), [b.id])
        self.w.align('bottom')
        self.near([self.now(b)[:2]], [(0, 0)])

    def test_a_closed_tab_frees_its_undo_steps(self):
        import gc
        import weakref
        from vectordrive.core.document import Document
        self.w.modified = True
        self.w._open_in_tab(Document(), None)
        a, b, _d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align('left')
        layer = weakref.ref(self.w._undo[-1][0][0])      # un calque de l'état d'avant
        self.w.modified = False
        self.assertTrue(self.w.close_tab(answer='no'))
        gc.collect()
        self.assertIsNone(layer(), 'l’état complet du dessin part avec l’onglet')


class BrushAndUndo(Win):
    """Reproduire les propriétés, pinceau chargé, puis Défaire : aucun objet ne doit se perdre."""
    BOXES = ((0, 0, 10, 10), (50, 30, 4, 4), (80, 80, 20, 2))

    def ids(self) -> set:
        return {x.id for x in self.c.doc.iter_leaves()}

    def test_undoing_an_alignment_paints_nothing(self):
        a, b, d = self.rects(*self.BOXES)
        self.select(a, b)
        self.w.align('left')
        self.select(d)
        self.w.match_properties()
        self.w.undo()
        self.assertEqual(self.ids(), {a.id, b.id, d.id})
        self.assertEqual(len(self.w._redo), 1, 'Refaire reste')
        self.assertIsNotNone(self.w._props_brush, 'le pinceau reste chargé')
        self.w.redo()
        self.assertAlmostEqual(self.now(b)[0], 0)

    def test_the_format_brush_neither(self):
        from vectordrive.core.document import Text
        one, two, three = (Text(text=k, size=s) for k, s in (('a', 5.0), ('b', 9.0), ('c', 12.0)))
        for t in (one, two, three):
            self.c.doc.add(t)
        two.transform = geom.Affine.translation(40, 30)
        self.select(one, two)
        self.w.align('right')
        self.select(three)
        self.w.copy_text_format()
        self.w.undo()
        self.assertEqual([x.size for x in self.c.doc.iter_leaves()], [5.0, 9.0, 12.0])
        self.assertIsNotNone(self.w._format_brush)

    def test_a_click_after_undo_keeps_the_object(self):
        from vectordrive.core.document import Layer
        a, b, d = self.rects(*self.BOXES)
        doc = self.c.doc
        doc.layers.append(Layer(name='Autre', items=[d]))
        doc.layers[0].items.remove(d)
        self.w.push_undo()                               # une modification quelconque
        self.select(d)
        self.w.match_properties()
        self.w.undo()                                    # les calques du dessin sont remplacés
        self.select(a)
        self.assertEqual(self.ids(), {a.id, b.id, d.id})
        self.assertEqual({x.id for x in self.c.doc.layers[1].items}, {a.id, d.id}, 'le même calque, dans ce dessin')

    def test_a_layer_gone_leaves_the_object_where_it_is(self):
        from vectordrive.core.document import Layer
        a, b = self.rects(*self.BOXES[:2])
        self.w.push_undo()
        self.c.doc.layers.append(Layer(name='Neuf'))
        d = Shape(path=geom.Path([geom.rect(*self.BOXES[2])]), tool=3)
        self.c.doc.layers[-1].items.append(d)
        self.select(d)
        self.w.match_properties()
        self.w.undo()                                    # le calque pris n'existe plus, ni son objet
        self.select(a)
        self.assertEqual(self.ids(), {a.id, b.id})
        self.assertEqual([x.tool for x in self.c.selection], [3], 'l’outil, lui, est reproduit')


if __name__ == '__main__':
    unittest.main()
