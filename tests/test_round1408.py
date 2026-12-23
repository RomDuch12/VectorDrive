"""Round rmarqf11 (demande du 19/12 : « Mode F11 : user doit pouvoir choisir ses marqueurs (la pose automatique n'est
pas gérable en l'etat actuel) ») : le repérage allumé ne marque plus rien tout seul ; W pose ou retire un marqueur sur
le point accroché sous le pointeur, aussi pendant un geste, Maj+W efface tout ; le curseur ne s'aligne que sur les
marqueurs posés ; la pose automatique reste au choix (F10 › Dessin, F3, clic droit)."""
import gc
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmarqf11.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

from vectordrive.core import geom, snap as S  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.core.snap import Snap, SnapHit  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement

NOMOD, SHIFT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier
LEFT, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
KEY = 'accrochage/marqueurs'


def box(x, y, w=10, h=10):
    return Shape(path=geom.Path([geom.rect(x, y, w, h)]))


class Engine(unittest.TestCase):
    """Le moteur seul (sans Qt)."""

    def setUp(self):
        self.items = [box(0, 0)]

    def test_hovering_marks_nothing(self):
        sn = Snap(enabled=True, modes={'node'}, tracking=True)
        self.assertEqual(sn.query(10.1, 10.1, 0.5, self.items).kind, 'node')
        self.assertEqual(sn.tracked, [])                                     # avant : (10, 10) retenu au survol
        self.assertIsNone(sn.query(10.2, 40, 0.5, self.items))               # et le curseur s'y alignait

    def test_only_placed_marks_align(self):
        sn = Snap(enabled=True, modes={'node'}, tracking=True)
        self.assertEqual(sn.toggle_mark(10.0, 10.0), 'pose')
        sn.query(0.1, 0.1, 0.5, self.items)                                  # survolé, pas marqué
        h = sn.query(10.2, 40, 0.5, self.items)
        self.assertEqual((h.x, h.y, h.kind), (10.0, 40, 'tracking'))
        self.assertIsNone(sn.query(0.2, 40, 0.5, self.items))
        self.assertEqual(sn.toggle_mark(10.0, 10.0), 'retire')
        self.assertIsNone(sn.query(10.2, 40, 0.5, self.items))

    def test_limit_never_drops_a_mark(self):
        sn = Snap(enabled=True, tracking=True)
        for i in range(S.MARK_MAX):
            self.assertEqual(sn.toggle_mark(i, i), 'pose')
        self.assertEqual(sn.toggle_mark(99, 99), 'plein')
        self.assertEqual(sn.tracked, [(i, i) for i in range(S.MARK_MAX)])
        sn.anchor = (1, 2)
        self.assertEqual(sn.clear_marks(), S.MARK_MAX)
        self.assertEqual((sn.tracked, sn.anchor), ([], (1, 2)))              # le dernier point cliqué reste
        self.assertEqual(sn.clear_marks(), 0)

    def test_a_new_tool_keeps_placed_marks_only(self):
        sn = Snap(enabled=True, modes={'node'}, tracking=True)
        sn.toggle_mark(10.0, 10.0)
        sn.anchor = (1, 2)
        sn.clear_tracking()                                                  # un outil commence
        self.assertEqual((sn.tracked, sn.anchor), ([(10.0, 10.0)], None))
        sn.auto_marks = True
        sn.clear_tracking()                                                  # pose automatique : comme avant
        self.assertEqual(sn.tracked, [])

    def test_precise_points_only(self):
        sn = Snap(enabled=True, guides=[('h', 5.0), ('v', 7.0)], obliques=[(0.0, 0.0, 45.0)])
        for k in ('node', 'middle', 'center', 'grid', 'tangent'):
            self.assertTrue(sn.is_point(SnapHit(3, 3, k)), k)
        for k in ('nearest', 'extension', 'parallel'):
            self.assertFalse(sn.is_point(SnapHit(3, 3, k)), k)
        self.assertFalse(sn.is_point(None))
        self.assertTrue(sn.is_point(SnapHit(7.0, 5.0, 'guide')))             # croisement de guides
        self.assertTrue(sn.is_point(SnapHit(5.0, 5.0, 'guide')))             # … dont une ligne oblique
        self.assertFalse(sn.is_point(SnapHit(1.0, 5.0, 'guide')))            # le long d'un guide
        sn.track_lines = [(0, 0, 0, 4)]
        self.assertFalse(sn.is_point(SnapHit(0, 4, 'tracking')))             # le long d'un alignement
        sn.track_lines = [(0, 0, 0, 4), (9, 4, 0, 4)]
        self.assertTrue(sn.is_point(SnapHit(0, 4, 'tracking')))              # croisement de deux


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self.close)
        self.c = c = w.canvas
        w.resize(1300, 800)
        w.show()
        app.processEvents()
        c.move_delay_ms = 0
        for s in (box(0, 0), box(40, 0), box(80, 50)):
            c.doc.add(s)
        c.fit((-20, -20, 110, 90))
        w.A['snap_tracking'].setChecked(True)

    def close(self):
        self.w.settings.remove(KEY)
        self.w.modified = False
        for t in self.w.docs:
            t.modified = False
        self.w.close()
        app.processEvents()

    # --- souris et clavier ------------------------------------------------------------------------------------------
    def mouse(self, kind, x, y, button=NONE, buttons=NONE):
        p = QPointF(self.c.to_screen(x, y))
        ev = QMouseEvent(kind, p, self.c.mapToGlobal(p), button, buttons, NOMOD)
        {QEvent.Type.MouseMove: self.c.mouseMoveEvent, QEvent.Type.MouseButtonPress: self.c.mousePressEvent,
         QEvent.Type.MouseButtonRelease: self.c.mouseReleaseEvent}[kind](ev)

    def hover(self, x, y):
        self.mouse(QEvent.Type.MouseMove, x, y)

    def press(self, x, y):
        self.mouse(QEvent.Type.MouseButtonPress, x, y, LEFT, LEFT)

    def drag(self, x, y):
        self.mouse(QEvent.Type.MouseMove, x, y, NONE, LEFT)

    def release(self, x, y):
        self.mouse(QEvent.Type.MouseButtonRelease, x, y, LEFT, NONE)

    def marks(self):
        return [(round(x, 6), round(y, 6)) for x, y in self.c.snap.tracked]

    def said(self):
        return self.w.statusBar().currentMessage()

    # --- la pose ------------------------------------------------------------------------------------------------------
    def test_manual_by_default(self):
        self.assertFalse(self.c.snap.auto_marks)
        self.assertIn('W', self.said())                                      # F11 dit le geste
        for x, y in ((10, 10), (40, 0), (80, 50)):
            self.hover(x, y)
        self.assertEqual(self.marks(), [])
        self.hover(10, 30)
        self.assertIsNone(self.c._snap_hit)

    def test_toggle_and_align(self):
        w = self.w
        self.hover(10.1, 10.1)
        w.A['snap_mark'].trigger()
        self.assertEqual(self.marks(), [(10, 10)])
        self.assertIn('10.000', self.said())
        self.assertIn('1 marqueur', w.lbl_snap.text())
        self.hover(10.1, 30)
        self.assertEqual((self.c._snap_hit.kind, self.c._snap_hit.x), ('tracking', 10.0))
        self.hover(40, 30)                                                   # pas de marqueur en (40, …) : rien
        self.assertIsNone(self.c._snap_hit)
        self.hover(10.1, 10.1)
        w.A['snap_mark'].trigger()
        self.assertEqual(self.marks(), [])
        self.assertIn('retiré', self.said())

    def test_crossing_of_two_marks_is_a_point(self):
        for x, y in ((10, 10), (80, 60)):
            self.hover(x, y)
            self.w.snap_mark()
        self.hover(10.1, 59.9)                                               # croisement des deux alignements
        self.assertEqual(self.w.snap_mark(), 'pose')
        self.assertEqual(self.marks()[-1], (10, 60))

    def test_nothing_under_the_pointer(self):
        self.hover(25, 35)
        self.assertEqual(self.w.snap_mark(), 'aucun')
        self.w.A['snap_mark'].trigger()                                      # deux fois la même réponse : la raison
        self.assertIn('Pas de point accroché', self.said())                  # reste dite (pas « n'a rien changé »)
        self.hover(10, 10)
        self.w.snap_mark()
        self.hover(10.1, 35)                                                 # le long d'un alignement : pas un point
        self.assertEqual(self.w.snap_mark(), 'aucun')
        self.assertEqual(self.marks(), [(10, 10)])

    def test_tracking_off(self):
        self.hover(10, 10)
        self.w.A['snap_tracking'].setChecked(False)
        self.assertEqual(self.w.snap_mark(), 'eteint')
        self.assertIn('F11', self.said())
        self.assertEqual(self.marks(), [])

    def test_snap_off_with_tracking_still_on(self):
        self.w.A['snap'].setChecked(False)
        self.assertTrue(self.w.A['snap_tracking'].isChecked())
        self.hover(10, 10)
        self.w.A['snap_mark'].trigger()
        self.assertIn('Accrochage éteint : Maj+F3', self.said())             # F11 l'éteindrait
        self.assertNotIn('F11', self.said())
        self.assertEqual(self.marks(), [])

    def test_held_key_does_not_repeat(self):
        for k in ('snap_mark', 'snap_marks_clear'):
            self.assertFalse(self.w.A[k].autoRepeat(), k)

    def test_mark_removed_once_its_object_is_gone(self):
        self.hover(10, 10)
        self.w.snap_mark()
        self.c.doc.layers[0].items.pop(0)
        self.hover(10.1, 9.9)
        self.assertEqual(self.w.snap_mark(), 'retire')

    def test_corner_of_the_selection(self):
        self.c.select([self.c.doc.layers[0].items[0]])
        self.hover(10, 10)                                                   # une poignée : pas d'accroche au survol
        self.assertEqual(self.w.snap_mark(), 'pose')
        self.assertEqual(self.marks(), [(10, 10)])

    # --- pendant un geste ---------------------------------------------------------------------------------------------
    def test_keys_during_a_move(self):
        c = self.c
        self.hover(0, 0)
        self.press(0, 0)                                                     # tenu par son coin (0, 0)
        self.drag(20, 20)
        self.drag(80, 50)
        c.setFocus()
        QTest.keyClick(c, Qt.Key.Key_W)
        app.processEvents()
        self.assertEqual(self.marks(), [(80, 50)])
        self.assertIsNotNone(c._drag)                                        # le déplacement continue
        self.drag(80.1, 20)
        self.assertEqual(c._snap_hit.kind, 'tracking')
        self.release(80.1, 20)
        self.assertAlmostEqual(c.selection[0].bbox()[0], 80.0, 6)            # aligné sur le marqueur
        self.assertNotIn('arqueur', self.w.undo_labels()[0])                 # le pas d'annulation garde son nom
        self.assertEqual(self.marks(), [(80, 50)])                           # la flèche continue : il reste
        QTest.keyClick(c, Qt.Key.Key_W, SHIFT)
        app.processEvents()
        self.assertEqual(self.marks(), [])

    def test_moved_object_gives_no_mark(self):
        self.hover(0, 0)
        self.press(0, 0)
        self.drag(20, 20)
        self.drag(0, 0)                                                      # sur son propre coin d'avant
        self.assertEqual(self.w.snap_mark(), 'aucun')
        self.release(0, 0)

    def test_during_a_drawing_and_end_of_the_tool(self):
        self.w.set_tool('polyline')
        self.hover(40, 10)
        self.press(40, 10)
        self.release(40, 10)
        self.hover(80, 50)
        self.assertEqual(self.w.snap_mark(), 'pose')
        self.hover(60, 50.1)
        self.press(60, 50.1)
        self.release(60, 50.1)
        self.assertEqual([round(v, 6) for v in self.c.tool_obj.points()[-1]], [60, 50])
        self.assertEqual(len(self.marks()), 1)                               # d'un clic à l'autre, il reste
        self.w.set_tool('select')
        self.assertEqual(len(self.marks()), 1)                               # 22/12 : gardé à la fin de l'outil

    def test_marks_of_the_arrow_pass_to_the_tool(self):
        w = self.w
        self.hover(10, 10)
        w.snap_mark()
        w.set_tool('polyline')                                               # pris avec la flèche : l'outil s'en sert
        self.assertEqual(self.marks(), [(10, 10)])
        self.hover(10.1, 30)
        self.assertEqual((self.c._snap_hit.kind, self.c._snap_hit.x), ('tracking', 10.0))
        self.press(10.1, 30)
        self.release(10.1, 30)
        w.A['tool_circle'].trigger()                                         # un second sans finir le premier
        self.assertEqual((self.c.tool, self.marks()), ('circle', [(10, 10)]))
        w._array_tool('linear', 3)                                          # outil pris sans passer par le ruban
        self.assertEqual(self.marks(), [(10, 10)])
        self.assertIn('1 marqueur', w.lbl_snap.text())
        self.c.toolFinished.emit()                                           # fini : la flèche revient
        self.assertEqual((self.c.tool, self.marks()), ('select', [(10, 10)]))    # 22/12 : gardé
        self.assertIn('1 marqueur', w.lbl_snap.text())

    def test_escape_ends_the_tool_then_its_marks(self):
        self.hover(10, 10)
        self.w.snap_mark()
        self.w.set_tool('polyline')
        self.c.setFocus()
        QTest.keyClick(self.c, Qt.Key.Key_Escape)
        self.assertEqual((self.c.tool, self.marks()), ('select', [(10, 10)]))    # 22/12 : l'outil d'abord
        QTest.keyClick(self.c, Qt.Key.Key_Escape)
        self.assertEqual(self.marks(), [])

    def test_escape_with_the_arrow(self):
        self.hover(10, 10)
        self.w.snap_mark()
        self.c.setFocus()
        self.assertIn('1 marqueur', self.w.lbl_snap.text())
        QTest.keyClick(self.c, Qt.Key.Key_Escape)
        self.assertEqual(self.marks(), [])
        self.assertNotIn('1 marqueur', self.w.lbl_snap.text())               # aussitôt, sans bouger la souris

    def test_help_tells_escape(self):
        from vectordrive.ui.shortcuts import FIXED_KEYS
        effect = next(e for w, k, e in FIXED_KEYS if (w, k) == ('Repérage (F11)', 'Échap'))
        self.assertIn('marqueurs', effect)
        for k in ('snap_mark', 'snap_marks_clear'):
            self.assertIn('Échap', self.w.A[k].toolTip(), k)

    # --- réglage ------------------------------------------------------------------------------------------------------
    def test_automatic_is_still_there(self):
        from vectordrive.ui import options
        self.assertEqual(options.BY_KEY[KEY].default, 'main')
        w = self.w
        self.hover(10, 10)
        w.snap_mark()
        w.settings.setValue(KEY, 'auto')                                     # F10 › OK
        w.apply_options()
        self.assertTrue(self.c.snap.auto_marks)
        self.assertEqual(self.marks(), [])
        self.hover(40, 0)
        self.assertEqual(self.marks(), [(40, 0)])
        self.assertEqual(w.snap_mark(), 'auto')
        self.assertIn('automatique', w.lbl_snap.text())
        w.set_snap_marks('main')
        self.assertEqual((self.marks(), w.settings.value(KEY)), ([], 'main'))

    def test_automatic_exactly_as_before(self):
        c, doc = self.c, self.c.doc
        self.w.set_snap_marks('auto')
        self.hover(10, 10)
        self.hover(25, 35)
        c.setFocus()
        QTest.keyClick(c, Qt.Key.Key_Escape)                                 # la flèche : les points survolés restent
        self.assertEqual(self.marks(), [(10, 10)])
        c.set_document(Document())                                           # ni rendus ni mis de côté
        self.assertEqual(self.marks(), [(10, 10)])
        c.set_document(doc)
        self.assertEqual(self.marks(), [(10, 10)])
        self.w.set_tool('polyline')                                          # un autre outil les oublie
        self.assertEqual(self.marks(), [])

    def test_panel_and_right_click(self):
        w, sw = self.w, self.w.snap_window(show=False)
        self.assertTrue(sw.tracking.isChecked())
        sw.marks.setCurrentIndex(1)
        sw.marks.activated.emit(1)
        self.assertTrue(self.c.snap.auto_marks)
        b = next(b for b in w.ribbon.findChildren(QToolButton) if b.defaultAction() is w.A['snap_tracking'])
        m = w._ribbon_button_menu(b, None, exec_menu=False)
        by = {a.text(): a for a in m.actions()}
        self.assertTrue(by['Marqueurs : automatiques, au survol'].isChecked())
        by['Marqueurs : à la main'].trigger()
        self.assertFalse(self.c.snap.auto_marks)
        self.assertEqual(sw.marks.currentData(), 'main')                     # le panneau suit
        self.assertIn(w.A['snap_marks_clear'], m.actions())
        m.deleteLater()
        w.A['snap_tracking'].setChecked(False)
        self.assertFalse(sw.tracking.isChecked())

    def test_keys_are_free_and_follow_the_settings(self):
        from vectordrive.ui import shortcuts as SC
        w = self.w
        for scheme in ('vectordrive', 'typeedit_classique'):
            m = SC.effective(w._default_shortcuts, scheme, None, {})
            self.assertEqual((m['snap_mark'], m['snap_marks_clear']), (['W'], ['Shift+W']), scheme)
            self.assertFalse({'W', 'Shift+W'} & set(SC.conflicts(m)))
        w.A['snap_mark'].setShortcut('Ctrl+Alt+J')
        self.assertIn('Ctrl+Alt+J', w.snap_marks_help())                     # l'aide dit la touche du moment
        w.A['snap_mark'].setShortcuts([])
        self.assertIn('Marqueur de repérage', w.snap_marks_help())

    def test_marks_stay_with_their_drawing(self):
        c, doc = self.c, self.c.doc
        self.hover(10, 10)
        self.w.snap_mark()
        c.set_document(Document())                                           # un autre onglet
        self.assertEqual(self.marks(), [])
        self.assertNotIn('1 marqueur', self.w.lbl_snap.text())
        c.set_document(doc)                                                  # (aussi le passage de l'assistant)
        self.assertEqual(self.marks(), [(10, 10)])
        self.assertIn('1 marqueur', self.w.lbl_snap.text())

    def test_each_drawing_keeps_its_own_marks(self):
        c, a, b = self.c, self.c.doc, Document()
        c.snap.toggle_mark(1, 1)
        c.set_document(b)
        c.snap.toggle_mark(2, 2)
        c.snap.toggle_mark(3, 3)
        c.set_document(a)
        self.assertEqual(self.marks(), [(1, 1)])
        c.set_document(b)
        self.assertEqual(self.marks(), [(2, 2), (3, 3)])
        c.set_document(a)
        self.assertEqual(self.marks(), [(1, 1)])
        c.set_document(Document())                                           # un dessin fermé n'est pas retenu
        c.snap.toggle_mark(4, 4)
        c.set_document(a)
        gc.collect()
        c.set_document(b)
        self.assertEqual([r() for r, _m in c._mark_stash], [a])

    def test_marks_set_aside_are_forgotten_too(self):
        c, doc = self.c, self.c.doc
        c.snap.toggle_mark(1, 1)
        c.set_document(Document())
        self.w.A['snap_tracking'].setChecked(False)                          # F11 éteint dans un autre onglet
        self.w.A['snap_tracking'].setChecked(True)
        c.set_document(doc)
        self.assertEqual(self.marks(), [])
        c.snap.toggle_mark(1, 1)
        c.set_document(Document())
        self.w.set_snap_marks('auto')                                        # l'autre façon, puis celle-ci
        self.w.set_snap_marks('main')
        c.set_document(doc)
        self.assertEqual(self.marks(), [])


if __name__ == '__main__':
    unittest.main()
