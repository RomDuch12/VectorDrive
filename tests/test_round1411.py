"""Round rcolor (demande du 19/12 : « Coloration Ctrl+ç : Faire 2 modes : actuel=coloration incrémentale en densité de
la couleur du contour new=coloration 0-1 pair-impair (si 1 contour groupé et inclus dans un autre, sa surface intérieure
ne sera pas colorée, seulement la surface grand-petit) »). Les couleurs sont lues dans la scène peinte."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcolor.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import QBuffer, QPointF  # noqa: E402
from PySide6.QtGui import QAction, QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Image, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement

KEY = 'vue/remplissage_mode'
RED, BLUE, GREEN, YELLOW = '#d02020', '#2040d0', '#109040', '#ffff00'


def sq(half, color=RED, at=(0, 0), closed=True):
    """Un carré de demi-côté `half` autour de `at`, à sa propre couleur."""
    x, y = at
    c = geom.rect(x - half, y - half, 2 * half, 2 * half)
    s = Shape(path=geom.Path([c if closed else geom.Contour(c.segments[:3], False)]))
    s.extra['couleur'] = color
    return s


def photo(half, at=(0, 0), above=True):
    """Une image jaune unie, carré de demi-côté `half` autour de `at` ; `above` : réglée au-dessus des contours."""
    im = QImage(8, 8, QImage.Format.Format_RGB32)
    im.fill(QColor(YELLOW))
    b = QBuffer()
    b.open(QBuffer.OpenModeFlag.WriteOnly)
    im.save(b, 'PNG')
    x, y = at
    return Image(data=bytes(b.data()), fmt='png', matrix=geom.Affine(2 * half, 0, 0, -2 * half, x - half, y + half),
                 extra={'image_vue': {'dessus': True}} if above else {})


class Scene(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui.canvas import Canvas
        self.c = Canvas()
        self.addCleanup(self.c.deleteLater)
        self.c.resize(400, 400)
        self.c.show_origin = False

    def paint(self, *items, mode='pair', scale=5.0):
        """Les couleurs aux points demandés : `self.at(x, y)`, après ce repeint."""
        d = Document()
        d.plate = None
        for it in items:
            d.add(it)
        c = self.c
        c.set_document(d)
        c.scale, c.ox, c.oy = scale, 200.0, 200.0
        c.show_fill, c.fill_mode = True, mode
        c.update()
        self.img = c.grab().toImage()

    def at(self, x, y=0.0):
        p = self.c.to_screen(x, y)
        k = self.img.width() / self.c.width()
        return self.img.pixelColor(int(p.x() * k), int(p.y() * k))

    def near(self, a, b, tol=2):
        return all(abs(u - v) <= tol for u, v in zip(a.getRgb()[:3], b.getRgb()[:3]))

    def tint(self, color):
        """La teinte unie attendue : la couleur en translucide sur le fond."""
        from vectordrive.ui.parity_fill import ALPHA
        from vectordrive.ui.theme import ink
        bg, c, k = self.at(38, 38), QColor(ink(color)), ALPHA / 255
        return QColor(*(round(b + (a - b) * k) for a, b in zip(c.getRgb()[:3], bg.getRgb()[:3])))


class Modes(Scene):

    def test_grouped_inner_contour_is_a_hole(self):
        self.paint(Group(children=[sq(20), sq(10)]))
        self.assertTrue(self.near(self.at(15), self.tint(RED)), self.at(15).name())
        self.assertEqual(self.at(0), self.at(38, 38))    # la surface intérieure : le fond

    def test_not_grouped_one_single_tint(self):
        self.paint(sq(20), sq(10))
        self.assertEqual(self.at(0), self.at(15))
        self.assertTrue(self.near(self.at(0), self.tint(RED)))

    def test_density_adds_up_as_before(self):
        for items in ((sq(20), sq(10)), (Group(children=[sq(20), sq(10)]),)):
            self.paint(*items, mode='densite')
            self.assertTrue(self.near(self.at(15), self.tint(RED)))
            self.assertFalse(self.near(self.at(0), self.at(15), 8))
            self.assertNotEqual(self.at(0), self.at(38, 38))

    def test_three_levels_and_groups_in_the_group(self):
        self.paint(Group(children=[sq(30), Group(children=[sq(20), Group(children=[sq(10)])])]))
        self.assertTrue(self.near(self.at(25), self.tint(RED)))
        self.assertEqual(self.at(15), self.at(38, 38))
        self.assertTrue(self.near(self.at(0), self.tint(RED)))

    def test_several_colours_keep_their_own(self):
        self.paint(Group(children=[sq(8, GREEN), sq(30, RED), sq(20, BLUE)]))     # l'ordre du dessin ne compte pas
        self.assertTrue(self.near(self.at(25), self.tint(RED)))
        self.assertEqual(self.at(15), self.at(38, 38))
        self.assertTrue(self.near(self.at(0), self.tint(GREEN)), self.at(0).name())

    def test_the_hole_shows_what_is_under_the_group(self):
        for inner in (RED, GREEN):                       # groupe d'une couleur, puis de deux
            self.paint(sq(35, BLUE), Group(children=[sq(20, RED), sq(10, inner)]))
            self.assertTrue(self.near(self.at(0), self.tint(BLUE)), inner)
            self.assertTrue(self.near(self.at(15), self.tint(RED)), inner)

    def test_two_groups_do_not_count_together(self):
        self.paint(Group(children=[sq(20), sq(3, at=(15, 15))]), Group(children=[sq(10), sq(3)]))
        self.assertTrue(self.near(self.at(7), self.tint(RED)))
        self.assertEqual(self.at(15), self.at(7))

    def test_open_contours_are_not_filled(self):
        self.paint(Group(children=[sq(20), sq(10, closed=False)]), sq(4, at=(30, 0), closed=False))
        self.assertTrue(self.near(self.at(0), self.tint(RED)))
        self.assertEqual(self.at(30), self.at(38, 38))

    def test_zoomed_in_the_outline_outside_the_view_still_counts(self):
        """Le grand contour déborde de la vue, un troisième est tout entier dehors."""
        self.paint(Group(children=[sq(60), sq(10), sq(10, at=(200, 0))]), scale=10.0)
        self.assertNotEqual(self.at(15), self.at(0))
        self.assertTrue(self.near(self.at(15), self.at(-15)))

    def test_a_crowded_group_follows_the_same_rule(self):
        """Au-delà de `MERGE_MAX` points, l'autre façon de peindre : les mêmes couleurs."""
        from vectordrive.ui.parity_fill import MERGE_MAX
        dust = [sq(0.2, at=(-34 + 0.5 * (k % 100), -30 - 0.5 * (k // 100))) for k in range(MERGE_MAX // 4)]
        self.paint(Group(children=[sq(20), sq(10)] + dust))
        self.assertTrue(self.near(self.at(15), self.tint(RED)))
        self.assertEqual(self.at(0), self.at(38, 38))
        self.assertEqual(self.c._parity._merged, {})

    def test_off_nothing_is_filled(self):
        self.paint(Group(children=[sq(20), sq(10)]))
        self.c.show_fill = False
        self.c.update()
        self.img = self.c.grab().toImage()
        self.assertEqual(self.at(15), self.at(38, 38))


class Keeping(Scene):

    def test_one_path_per_group_kept_between_repaints(self):
        self.paint(Group(children=[sq(20), sq(10)]))
        kept = [e[2] for e in self.c._parity._merged.values()]
        self.assertEqual(len(kept), 1)
        self.c.update()
        self.c.grab()
        self.assertIs(next(iter(self.c._parity._merged.values()))[2], kept[0])

    def test_a_changed_contour_is_repainted(self):
        big, small = sq(20), sq(10)
        self.paint(Group(children=[big, small]))
        small.path = geom.Path([geom.rect(-17, -17, 34, 34)])
        self.c.invalidate([small])
        self.img = self.c.grab().toImage()
        self.assertEqual(self.at(15), self.at(38, 38))


class Images(Scene):
    """Une image peinte sous les contours ne change rien aux teintes ; réglée au-dessus, elle ne coupe la suite que si
    elle recouvre une forme d'avant elle."""

    def same_tint(self, *items):
        self.paint(*items)
        self.assertEqual(self.at(15, 3), self.at(3, 3))  # le petit carré, dans le grand : pas de teinte ajoutée
        self.assertTrue(self.near(self.at(15, 3), self.tint(RED)))

    def test_an_image_below_does_not_split(self):
        self.same_tint(sq(20), photo(4, (-28, -28), above=False), sq(10))
        self.assertEqual(self.at(-28, -28), QColor(YELLOW))
        self.paint(Group(children=[sq(20), photo(30, above=False), sq(10)]))
        self.assertEqual(self.at(3, 3), QColor(YELLOW))  # le trou montre l'image
        self.assertNotIn(self.at(15, 3), (QColor(YELLOW), self.at(38, 38)))

    def test_an_image_above_that_covers_nothing_does_not_split(self):
        self.same_tint(sq(20), photo(4, (-28, -28)), sq(10))
        self.assertEqual(self.at(-28, -28), QColor(YELLOW))

    def test_an_image_in_the_hole_of_a_ring(self):
        """Le cadre du contour l'entoure, sa surface non : elle ne recouvre rien."""
        ring = Shape(path=geom.Path([geom.rect(-20, -20, 40, 40), geom.rect(-12, -12, 24, 24)]))
        ring.extra['couleur'] = RED
        self.paint(ring, photo(4), sq(3, at=(16, 0)))
        self.assertEqual(self.at(0), QColor(YELLOW))
        self.assertEqual(self.at(16), self.at(-16))

    def test_a_shape_after_the_image_stays_above_it(self):
        self.paint(sq(5, at=(-30, 0)), photo(8, (10, 0)), sq(4, BLUE, at=(10, 0)))
        self.assertEqual(self.at(16), QColor(YELLOW))
        self.assertNotIn(self.at(10), (QColor(YELLOW), self.at(38, 38)))
        self.assertTrue(self.near(self.at(-30), self.tint(RED)))

    def test_what_covers_a_shape(self):
        from vectordrive.ui.parity_fill import ParityFill
        self.paint()
        line = Shape(path=geom.Path([geom.polyline([(-20, 0), (20, 0)])]))
        corner = Shape(path=geom.Path([geom.polyline([(-20, -20), (-20, 20), (20, 20)])]))
        turned = photo(10)
        turned.matrix = geom.Affine.rotation(45) @ turned.matrix                 # sa pointe à 14,1 sur chaque axe
        f = ParityFill(self.c)
        for im, it, want in ((photo(5), line, True), (photo(5, (0, 9)), line, False), (photo(5), sq(2), True),
                             (photo(5), sq(20), True), (photo(5), sq(5), True), (photo(5, (9, -9)), corner, False),
                             (photo(5, (-18, 0)), corner, True), (turned, sq(2, at=(12, 12)), False),
                             (turned, sq(2, at=(14, 0)), True)):
            self.assertEqual(f.covers(im, [it]), want, (im.corners(), it.bbox()))

    def test_an_image_above_hides_what_it_covers(self):
        self.paint(sq(20), photo(10))
        self.assertEqual(self.at(0), QColor(YELLOW))
        self.assertTrue(self.near(self.at(15), self.tint(RED)))

    def test_comparing_to_an_image_outlines_only(self):
        self.c.image_compare = True
        self.paint(sq(20), Group(children=[sq(10), sq(5)]))
        self.assertEqual(self.at(15, 3), self.at(38, 38))
        self.assertEqual(self.c._parity_plan(), ({}, {}))


class Plan(unittest.TestCase):
    """Quand peindre les teintes, et les images à avancer : sans fenêtre."""

    def plan(self, *items, covers=True):
        from vectordrive.ui.canvas import _leaves
        from vectordrive.ui.parity_fill import plan
        fills, early = plan(items, lambda top: _leaves([top]), lambda im, shapes: covers)
        self.assertTrue(set(early) <= set(fills), 'une image avancée sans teinte à devancer')
        return (fills, early) if not covers else fills

    def test_images_that_cover(self):
        a, b, c, d = sq(5), sq(6), sq(7), sq(8)
        i, j = Image(data=b''), Image(data=b'')
        self.assertEqual(self.plan(), {})
        self.assertEqual(self.plan(i), {})
        self.assertEqual(self.plan(a, b), {id(a): [[a], [b]]})
        self.assertEqual(self.plan(a, i, b, c), {id(a): [[a]], id(b): [[b], [c]]})
        mixed = Group(children=[a, i, b])
        self.assertEqual(self.plan(mixed, c), {id(b): [[a, b], [c]]})
        last = Group(children=[a, b, i])
        self.assertEqual(self.plan(last), {None: [[a, b]]})
        self.assertEqual(self.plan(last, c), {id(c): [[a, b], [c]]})
        self.assertEqual(self.plan(last, j, c, d), {id(j): [[a, b]], id(c): [[c], [d]]})

    def test_images_that_cover_nothing(self):
        a, b, c = sq(5), sq(6), sq(7)
        i, j = Image(data=b''), Image(data=b'')
        self.assertEqual(self.plan(i, covers=False), ({}, {}))
        self.assertEqual(self.plan(i, a, covers=False), ({id(a): [[a]]}, {}))            # déjà devant : à sa place
        self.assertEqual(self.plan(a, i, b, j, c, covers=False), ({id(a): [[a], [b], [c]]}, {id(a): [i, j]}))
        self.assertEqual(self.plan(a, i, covers=False), ({id(a): [[a]]}, {id(a): [i]}))
        mixed = Group(children=[i, a, j, b])
        self.assertEqual(self.plan(mixed, c, covers=False), ({id(a): [[a, b], [c]]}, {id(a): [j]}))


class Window(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.clean)
        self.w.settings.remove(KEY)
        self.w.A['fill'].setChecked(False)
        self.w.canvas.fill_mode = 'densite'

    def clean(self):
        self.w.A['fill'].setChecked(False)
        self.w.settings.remove(KEY)
        self.w.modified = False
        self.w.close()

    def menu(self):
        b = QToolButton(self.w.ribbon)
        b.setDefaultAction(self.w.A['fill'])
        self.addCleanup(b.deleteLater)
        m = self.w._ribbon_button_menu(b, QPointF(0, 0).toPoint(), exec_menu=False)
        self.addCleanup(m.deleteLater)
        return {k: next(a for a in m.actions() if isinstance(a, QAction) and a.text() == lb)
                for k, lb in self.w.FILL_MODES}

    def test_right_click_chooses_the_mode_and_turns_it_on(self):
        got = self.menu()
        self.assertEqual([got[k].isChecked() for k in ('densite', 'pair')], [True, False])
        got['pair'].trigger()
        self.assertEqual((self.w.canvas.fill_mode, self.w.canvas.show_fill), ('pair', True))
        self.assertEqual(self.w.settings.value(KEY), 'pair')
        got = self.menu()
        self.assertEqual([got[k].isChecked() for k in ('densite', 'pair')], [False, True])

    def test_ctrl_9_turns_on_and_off_in_the_kept_mode(self):
        self.w.set_fill_mode('pair')
        for on in (False, True):
            self.w.A['fill'].trigger()
            self.assertEqual((self.w.canvas.show_fill, self.w.canvas.fill_mode), (on, 'pair'))

    def test_kept_for_the_next_session_and_f10(self):
        from vectordrive.ui import options as O
        from vectordrive.ui.main_window import MainWindow
        self.w.set_fill_mode('pair')
        self.w.settings.sync()
        other = MainWindow()
        try:
            self.assertEqual(other.canvas.fill_mode, 'pair')
        finally:
            other.modified = False
            other.close()
        opt = next(o for _t, opts in O.SPEC for o in opts if getattr(o, 'key', '') == KEY)
        self.assertEqual(([v for v, _l in opt.choices], opt.default), (['densite', 'pair'], 'densite'))
        self.w.settings.setValue(KEY, 'densite')
        self.w.apply_options()
        self.assertEqual(self.w.canvas.fill_mode, 'densite')


if __name__ == '__main__':
    unittest.main()
