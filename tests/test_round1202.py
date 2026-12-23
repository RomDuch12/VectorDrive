"""Round rrenom (demande du 29/11) : « liste opé calculées : double click renommer ne doit pas se faire en popup mais
directement dans le champ nom_opé_calculée ». Le nom d'une opération de la liste FAO se modifie dans sa cellule."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrenom.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import test_round1082 as t1082  # noqa: E402

app = QApplication.instance() or QApplication([])
POPUP = 'PySide6.QtWidgets.QInputDialog.getText'
BEFORE = 'avant : une fenêtre « Renommer » s’ouvrait au lieu de la cellule'


class InPlace(t1082.Base):

    def setUp(self):
        super().setUp()
        from vectordrive.cam import model
        self.p = self.w.cam_panel
        sh = self.put()
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.operations = [model.Operation(name='Gravure', kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.2),
                        model.Operation(name='', kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.4)]
        self.p.save(s)
        self.w.modified = False
        self.w.dock_paths.setVisible(True)                             # la liste montrée : de vrais clics (sans
        self.w.dock_paths.raise_()                                     # toucher au réglage « Panneau FAO »)
        app.processEvents()
        popup = mock.patch(POPUP, return_value=('Popup', True))
        self.ask = popup.start()
        self.addCleanup(popup.stop)

    def editor(self, r=0):
        return self.p.ops.indexWidget(self.p.ops.model().index(r, 0))

    def name_point(self, r=0) -> QPoint:
        rect = self.p.ops.visualRect(self.p.ops.model().index(r, 0))
        return QPoint(rect.right() - 6, rect.center().y())           # le texte du nom, loin du bouton

    def double_click_name(self, r=0):
        p = self.p
        p._select_row(p.ops, r)
        vp, pt, b, k = p.ops.viewport(), self.name_point(r), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        QTest.mousePress(vp, b, k, pt)                                 # appui, relâché, puis le double clic (seul,
        QTest.mouseRelease(vp, b, k, pt)                               # mouseDClick n'envoie que ce dernier)
        QTest.mouseDClick(vp, b, k, pt)
        QTest.mouseRelease(vp, b, k, pt)                               # (sinon resté enfoncé pour les essais suivants)
        app.processEvents()

    def name(self, r=0):
        return self.p.setup().operations[r].name

    def test_double_click_on_the_name_edits_it_in_its_cell(self):
        self.double_click_name(0)
        self.ask.assert_not_called()
        ed = self.editor(0)
        self.assertIsNotNone(ed, BEFORE)
        self.assertEqual(ed.text(), 'Gravure')                         # le nom seul, sans « (1 obj.) »
        self.assertIn('(1 objet)', self.p.ops.item(0, 0).text())
        self.assertEqual(ed.selectedText(), 'Gravure')                 # tout choisi : on tape le nouveau

    def test_enter_renames_through_the_usual_path(self):
        from vectordrive.cam.model import Toolpath
        p = self.p
        op = p.setup().operations[0]
        p.toolpaths = [Toolpath(op_id=op.id, tool_id=op.tool_id, name=op.name)]
        self.double_click_name(0)
        ed = self.editor(0)
        self.assertIsNotNone(ed, BEFORE)
        ed.setText('Contour   extérieur')
        QTest.keyClick(ed, Qt.Key.Key_Return)
        app.processEvents()
        self.assertIsNone(self.editor(0))
        self.assertEqual(self.name(0), 'Contour extérieur')
        self.assertTrue(p.ops.item(0, 0).text().startswith('Contour extérieur'))
        self.assertEqual(p.toolpaths[0].name, 'Contour extérieur')     # le programme suit
        self.assertTrue(self.w.modified)
        self.w.undo()
        app.processEvents()
        self.assertEqual(self.w.cam_panel.setup().operations[0].name, 'Gravure')

    def test_escape_cancels(self):
        self.double_click_name(0)
        ed = self.editor(0)
        self.assertIsNotNone(ed, BEFORE)
        n = len(self.w._undo)
        ed.setText('Autre')
        QTest.keyClick(ed, Qt.Key.Key_Escape)
        app.processEvents()
        self.assertIsNone(self.editor(0))
        self.assertEqual(self.name(0), 'Gravure')
        self.assertEqual(len(self.w._undo), n)
        self.assertFalse(self.w.modified)

    def test_an_empty_name_keeps_the_name(self):
        self.double_click_name(0)
        ed = self.editor(0)
        self.assertIsNotNone(ed, BEFORE)
        ed.setText('   ')
        QTest.keyClick(ed, Qt.Key.Key_Return)
        app.processEvents()
        self.assertEqual(self.name(0), 'Gravure')
        self.assertFalse(self.w.modified)

    def test_an_unnamed_operation_shows_the_name_of_its_kind(self):
        from vectordrive.cam import model
        from vectordrive.i18n import tr
        self.double_click_name(1)
        ed = self.editor(1)
        self.assertIsNotNone(ed, BEFORE)
        self.assertEqual(ed.text(), tr(model.op_kinds()['gravure']))
        QTest.keyClick(ed, Qt.Key.Key_Return)                          # inchangé : rien de fait
        app.processEvents()
        self.assertEqual(self.name(1), '')
        self.assertFalse(self.w.modified)

    def test_tab_validates_without_editing_the_next_cell(self):
        self.double_click_name(0)
        ed = self.editor(0)
        self.assertIsNotNone(ed, BEFORE)
        ed.setText('Fond')
        QTest.keyClick(ed, Qt.Key.Key_Tab)
        app.processEvents()
        self.assertEqual(self.name(0), 'Fond')
        for c in range(self.p.ops.columnCount()):
            self.assertIsNone(self.p.ops.indexWidget(self.p.ops.model().index(0, c)), c)

    def test_double_click_on_the_power_button_does_not_rename(self):
        p = self.p
        idx = p.ops.model().index(0, 0)
        d = p.ops.itemDelegateForColumn(0)
        from PySide6.QtWidgets import QStyleOptionViewItem
        opt = QStyleOptionViewItem()
        p.ops.initViewItemOption(opt)
        opt.rect = p.ops.visualRect(idx)
        box = d.check_rect(opt, idx)
        self.assertFalse(box.isEmpty())
        p._select_row(p.ops, 0)
        p._op_double_clicked(idx, box.center())
        app.processEvents()
        self.ask.assert_not_called()
        self.assertIsNone(self.editor(0))
        vp, b, k = p.ops.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        QTest.mousePress(vp, b, k, box.center())                       # un vrai double clic sur le bouton : le
        QTest.mouseRelease(vp, b, k, box.center())                     # point de l'appui retenu par le délégué
        QTest.mouseDClick(vp, b, k, box.center())
        app.processEvents()
        self.ask.assert_not_called()
        self.assertIsNone(self.editor(0))
        self.assertEqual(self.name(0), 'Gravure')

    def test_f2_on_the_list_edits_the_name(self):
        p = self.p
        p._select_row(p.ops, 0)
        ov = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_F2, Qt.KeyboardModifier.NoModifier)
        ov.ignore()
        QApplication.sendEvent(p.ops, ov)
        self.assertTrue(ov.isAccepted(), 'avant : F2 ouvrait Dimensions, même sur une opération')
        QApplication.sendEvent(p.ops, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F2, Qt.KeyboardModifier.NoModifier))
        app.processEvents()
        self.ask.assert_not_called()
        self.assertIsNotNone(self.editor(0))

    def test_f2_without_an_operation_is_left_to_dimensions(self):
        p = self.p
        p.ops.clearSelection()
        ov = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_F2, Qt.KeyboardModifier.NoModifier)
        ov.ignore()
        QApplication.sendEvent(p.ops, ov)
        self.assertFalse(ov.isAccepted())
        self.assertIsNotNone(self.w.A.get('dims'))                     # le raccourci F2 de Dimensions reste
        p._select_row(p.ops, 0)                                        # (garde : F2 sur une opération, voir plus
        ov = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_F2, Qt.KeyboardModifier.NoModifier)
        ov.ignore()                                                    # haut)
        QApplication.sendEvent(p.ops, ov)
        self.assertTrue(ov.isAccepted(), 'avant : F2 ouvrait Dimensions, même sur une opération')

    def test_the_menu_renames_in_place(self):
        p = self.p
        p._select_row(p.ops, 0)
        m = p.op_menu(exec_menu=False)
        a = next((a for a in m.actions() if a.text() == 'Renommer'), None)
        self.assertIsNotNone(a, 'avant : « Renommer… », qui ouvrait une fenêtre')
        self.assertEqual(a.shortcut().toString(), 'F2')
        a.trigger()
        app.processEvents()
        self.ask.assert_not_called()
        self.assertIsNotNone(self.editor(0))
        m.deleteLater()

    def test_elsewhere_on_the_row_still_opens_the_settings(self):
        p = self.p
        seen = []
        p.edit_op = lambda *a, **k: seen.append('edit')                # (jamais la vraie fenêtre : elle attend)
        p._select_row(p.ops, 0)
        p._op_double_clicked(p.ops.model().index(0, 2), QPoint(5, 5))
        self.assertEqual(seen, ['edit'])
        self.assertIsNone(self.editor(0))


class InPlacePlugin(t1082.Base):

    def test_the_plugin_renames_its_operation_from_the_cell(self):
        from vectordrive import plugins
        from vectordrive.cam import external
        pr = t1082.Provider()
        pr.name_of = lambda doc, ref: 'Op ' + ref.upper()
        plugins.Api(plugins.REGISTRY, None).add_operation_provider(t1082.KEY, pr)
        self.addCleanup(lambda: getattr(plugins.REGISTRY, 'op_providers', {}).pop(t1082.KEY, None))
        p = self.w.cam_panel
        self.w.canvas.doc.extra[t1082.KEY] = [{'id': 'a', 'label': 'Op A  (3 points)'}]
        p.refresh()
        r = next(i for i, o in enumerate(p.setup().operations) if external.is_external(o))
        p._select_row(p.ops, r)
        with mock.patch(POPUP, return_value=('Popup', True)) as ask:
            p.rename_op()
        ask.assert_not_called()
        ed = p.ops.indexWidget(p.ops.model().index(r, 0))
        self.assertIsNotNone(ed, BEFORE)
        self.assertEqual(ed.text(), 'Op A')
        QTest.keyClick(ed, Qt.Key.Key_Return)                          # inchangé : le plugin n'est pas appelé
        app.processEvents()
        self.assertEqual(pr.calls, [])
        p._select_row(p.ops, r)
        p.rename_op()
        ed = p.ops.indexWidget(p.ops.model().index(r, 0))
        ed.setText('Perçages')
        QTest.keyClick(ed, Qt.Key.Key_Return)
        app.processEvents()
        self.assertEqual(pr.calls, [('rename', 'a', 'Perçages')])


if __name__ == '__main__':
    unittest.main()
