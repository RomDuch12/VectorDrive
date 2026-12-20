"""Round rrect (demande du 19/12 : « Rectangle de selection : en cours de maintien click notif de bascule idem
vectorcraft (objets touchés E: entièrement inclus)) qui remplace l'actuel "commencé par le bas ou le haut) ») : le sens
du glisser ne compte plus ; bouton tenu, une notification près du pointeur dit ce que le rectangle prend, E le change ;
le choix est gardé d'un glisser à l'autre et d'une session à l'autre."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrect.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import QEvent, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QFocusEvent, QHideEvent, QImage, QKeyEvent, QMouseEvent, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Image, Shape  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement

KEY = 'dessin/rectangle_selection'
NO = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
T = QEvent.Type


class Place(unittest.TestCase):
    """La notification : près du pointeur, jamais dessous, jamais hors de la vue."""

    def test_never_under_the_pointer_nor_outside(self):
        from vectordrive.ui.band_note import note_rect
        W, H, w, h = 600, 400, 260, 24
        view = QRectF(0, 0, W, H)
        for x in range(0, W + 1, 20):
            for y in range(0, H + 1, 20):
                r = note_rect(x, y, w, h, W, H)
                self.assertTrue(view.contains(r), (x, y, r))
                self.assertFalse(r.intersects(QRectF(x, y, 12, 19)), (x, y, r))     # la flèche, sous sa pointe
                near = max(r.left() - x, x - r.right(), r.top() - y, y - r.bottom())
                self.assertLessEqual(near, 24, (x, y, r))

    def test_pointer_outside_the_view(self):
        from vectordrive.ui.band_note import note_rect
        for x, y in ((-80, 50), (900, 50), (300, -90), (300, 700), (-50, -50), (900, 900)):
            self.assertTrue(QRectF(0, 0, 600, 400).contains(note_rect(x, y, 260, 24, 600, 400)), (x, y))


class Win(unittest.TestCase):
    """Un trait et un petit carré : le rectangle (40, -5) … (62, 12) contient le carré et coupe le trait."""

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.settings.remove(KEY)
        self.addCleanup(self.clean)
        self.c = self.w.canvas
        self.c.resize(800, 600)
        self.c.band_touch = True
        self.line = Shape(path=geom.Path([geom.polyline([(0, 0), (50, 0)])]))
        self.box = Shape(path=geom.Path([geom.rect(52, 4, 4, 4)]))
        for it in (self.line, self.box):
            self.c.doc.add(it)
        self.c.invalidate()
        self.c.scale, self.c.ox, self.c.oy = 6.0, 100.0, 300.0

    def clean(self):
        self.w.settings.remove(KEY)
        self.w.modified = False
        self.w.close()

    def mouse(self, typ, x, y, mods=NO):
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        p = self.c.to_screen(x, y)
        app.sendEvent(self.c, QMouseEvent(typ, p, p, none if typ == T.MouseMove else left,
                                          none if typ == T.MouseButtonRelease else left, mods))

    def press(self, a=(40, -5), b=(62, 12), mods=NO):
        self.mouse(T.MouseButtonPress, *a, mods)
        self.mouse(T.MouseMove, *b, mods)

    def release(self, b=(62, 12), mods=NO):
        self.mouse(T.MouseButtonRelease, *b, mods)
        return [n for n, it in (('trait', self.line), ('carré', self.box))
                if any(s is it for s in self.c.selection)]

    def key(self, typ, auto=False, key=Qt.Key.Key_E, mods=NO):
        """L'événement, et s'il est pris par le plan de travail."""
        ev = QKeyEvent(typ, key, mods, 'e', auto)
        ev.ignore()
        app.sendEvent(self.c, ev)
        return ev.isAccepted()

    def tap_e(self, mods=NO):
        got = self.key(T.ShortcutOverride, mods=mods)
        self.key(T.KeyPress, mods=mods)
        self.key(T.KeyRelease, mods=mods)
        return got

    def notes(self):
        """Les textes de la notification à ce moment du geste (None : pas montrée)."""
        from vectordrive.ui import band_note
        got = []
        real = band_note.paint_note

        def spy(p, widget, at, color, touch, boxes=False):
            got.append(band_note.note_texts(touch, boxes))
            return real(p, widget, at, color, touch, boxes)
        img = QImage(800, 600, QImage.Format.Format_ARGB32)
        p = QPainter(img)
        with mock.patch.object(band_note, 'paint_note', spy):
            self.c._paint_gesture(p)
        p.end()
        return got[0] if got else None


class Modes(Win):

    def test_direction_does_not_matter(self):
        corners = [((40, -5), (62, 12)), ((62, 12), (40, -5)), ((40, 12), (62, -5)), ((62, -5), (40, 12))]
        for touch, want in ((True, ['trait', 'carré']), (False, ['carré'])):
            self.c.band_touch = touch
            for a, b in corners:
                self.press(a, b)
                self.assertEqual(self.release(b), want, (touch, a, b))

    def test_e_switches_during_the_drag_and_stays(self):
        self.press()
        self.assertTrue(self.tap_e())
        self.assertEqual(self.release(), ['carré'])
        self.press()                                     # le glisser suivant garde le mode
        self.assertEqual(self.release(), ['carré'])
        self.press()
        self.tap_e()
        self.assertEqual(self.release(), ['trait', 'carré'])
        self.press()
        self.tap_e()
        self.tap_e()
        self.assertEqual(self.release(), ['trait', 'carré'])

    def test_kept_from_a_session_to_the_next(self):
        from vectordrive.ui.main_window import MainWindow
        self.press()
        self.tap_e()
        self.release()
        self.assertEqual(self.w.settings.value(KEY), 'inclus')
        self.w.settings.sync()
        other = MainWindow()
        try:
            self.assertFalse(other.canvas.band_touch)
        finally:
            other.modified = False
            other.close()

    def test_option_in_f10(self):
        from vectordrive.ui import options as O
        opt = next(o for _t, opts in O.SPEC for o in opts if getattr(o, 'key', '') == KEY)
        self.assertEqual(([v for v, _l in opt.choices], opt.default), (['touche', 'inclus'], 'touche'))
        for v in ('inclus', 'touche'):
            self.w.settings.setValue(KEY, v)
            self.w.apply_options()
            self.assertEqual(self.c.band_touch, v == 'touche')


class KeyE(Win):

    def test_free_outside_the_drag(self):
        self.assertFalse(self.key(T.ShortcutOverride))   # E garde son raccourci
        self.assertTrue(self.c.band_touch)

    def test_the_shortcut_does_not_fire(self):
        """E est « Cadre englobant » dans le jeu façon TypeEdit : il ne part pas pendant le rectangle, ni par la
        répétition d'une touche encore tenue après lui."""
        self.press()
        self.assertTrue(self.key(T.ShortcutOverride))
        self.key(T.KeyPress)
        for _ in range(3):                               # touche tenue : une seule bascule
            self.assertTrue(self.key(T.ShortcutOverride, auto=True))
            self.key(T.KeyPress, auto=True)
        self.assertFalse(self.c.band_touch)
        self.release()
        self.assertTrue(self.key(T.ShortcutOverride, auto=True))
        self.key(T.KeyRelease)
        self.assertFalse(self.key(T.ShortcutOverride))

    def test_with_control_held(self):
        ctrl = Qt.KeyboardModifier.ControlModifier       # Ctrl : ajouter à la sélection ; Ctrl+E ne part pas non plus
        self.press(mods=ctrl)
        self.assertTrue(self.tap_e(ctrl))
        self.assertFalse(self.c.band_touch)
        self.assertEqual(self.release(mods=ctrl), ['carré'])

    def test_point_mode_rectangle(self):
        """Le rectangle des points n'a pas de mode (un point est dedans ou dehors) : E y est prise, sans effet."""
        self.c.select([self.box])
        self.w.set_tool('node')
        self.press((45, -8), (70, 20))
        self.assertIsNotNone(self.c.tool_obj.band)
        self.assertTrue(self.tap_e())
        self.assertTrue(self.c.band_touch)
        self.mouse(T.MouseButtonRelease, 70, 20)
        self.assertEqual(len(self.c.tool_obj.sel), 4)
        self.assertFalse(self.key(T.ShortcutOverride))


class Note(Win):

    def test_text_follows_the_mode(self):
        self.press()
        self.assertEqual(self.notes(), ('Objets touchés', 'E : entièrement inclus'))
        self.tap_e()
        self.assertEqual(self.notes(), ('Objets entièrement inclus', 'E : objets touchés'))
        self.release()
        self.assertIsNone(self.notes())

    def test_a_plain_click_shows_nothing(self):
        self.mouse(T.MouseButtonPress, 40, -5)
        self.assertIsNone(self.notes())
        self.tap_e()                                     # bouton tenu sans bouger : E le dit quand même
        self.assertEqual(self.notes()[0], 'Objets entièrement inclus')

    def test_shift_takes_the_bounding_boxes(self):
        self.press(mods=SHIFT)
        self.assertEqual(self.notes(), ('Cadres englobants touchés', 'Maj'))
        self.assertTrue(self.tap_e(SHIFT))
        self.assertTrue(self.c.band_touch, 'pas de bascule muette')
        self.assertEqual(self.release(mods=SHIFT), ['trait', 'carré'])


class Interrupted(Win):
    """Le geste interrompu : ni rectangle, ni notification, ni choix au relâcher ; E retrouve son raccourci."""

    def gone(self, why):
        self.assertIsNone(self.c._drag, why)
        self.assertIsNone(self.notes(), why)
        self.assertFalse(self.key(T.ShortcutOverride), why)
        self.assertEqual(self.release(), [], why)

    def test_focus_lost_window_left_view_hidden(self):
        for ev in (QFocusEvent(T.FocusOut, Qt.FocusReason.ActiveWindowFocusReason), QEvent(T.WindowDeactivate),
                   QHideEvent()):
            self.press()
            app.sendEvent(self.c, ev)
            self.gone(ev.type())

    def test_button_released_elsewhere(self):
        self.press()
        p = self.c.to_screen(50, 5)
        none = Qt.MouseButton.NoButton
        app.sendEvent(self.c, QMouseEvent(T.MouseMove, p, p, none, none, NO))
        self.gone('survol sans bouton')

    def test_tool_changed(self):
        for key in ('rect', 'node', 'polygon'):          # à la main du plan de travail, des points, d'un outil
            self.press()
            self.w.set_tool(key)
            self.assertIsNone(self.c._drag, key)
            self.assertFalse(self.key(T.ShortcutOverride), key)
            self.w.set_tool('select')
            self.gone(key)

    def test_tab_changed(self):
        from vectordrive.core.document import Document
        self.press()
        self.w._open_in_tab(Document(), None)
        self.gone('autre onglet')

    def test_rectangle_of_points(self):
        self.c.select([self.box])
        self.w.set_tool('node')
        self.press((45, -8), (70, 20))
        app.sendEvent(self.c, QEvent(T.WindowDeactivate))
        self.assertIsNone(self.c.tool_obj.band)
        self.assertFalse(self.key(T.ShortcutOverride))
        self.mouse(T.MouseButtonRelease, 70, 20)
        self.assertEqual(self.c.tool_obj.sel, set())

    def test_the_same_tool_again_keeps_the_rectangle(self):
        self.press()
        self.c.tool = 'select'
        self.assertEqual(self.release(), ['trait', 'carré'])


class Turned(Win):

    def test_turned_image_its_frame_not_its_box(self):
        im = Image(data=b'', matrix=Affine.rotation(45) @ Affine.scaling(40))     # losange (0, 0) … (0, 56.6)
        self.c.doc.add(im)
        for rect, want in (((-28, 1, -20, 5), False), ((20, 50, 28, 56), False),         # coins vides de son cadre
                           ((-2, 20, 2, 24), True), ((-40, 26, -20, 30), True), ((-40, -5, 40, 70), True)):
            x0, y0, x1, y1 = rect
            got = self.c.band_items(self.c.to_screen(x0, y1), self.c.to_screen(x1, y0))
            self.assertEqual(any(it is im for it in got), want, rect)
        got = self.c.band_items(self.c.to_screen(-28, 5), self.c.to_screen(-20, 1), boxes=True)
        self.assertTrue(any(it is im for it in got), 'Maj : le cadre englobant')


if __name__ == '__main__':
    unittest.main()
