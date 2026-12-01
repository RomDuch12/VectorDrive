"""Round ctrldc (demande du 01/12) : « Ctrl+double click calcule le parcours sans ouvrir la fenetre ». Ctrl + double
clic sur une opération (liste des opérations du panneau FAO, calque Trajectoires, liste « Usinages » de la vue 3D) :
son parcours calculé tout de suite, sans formulaire ni éditeur du nom ; le double clic simple ne change pas."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rctrldc.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QTreeWidgetItem  # noqa: E402

from tests import test_round1082 as t1082  # noqa: E402

app = QApplication.instance() or QApplication([])
POPUP = 'PySide6.QtWidgets.QInputDialog.getText'
CTRL = Qt.KeyboardModifier.ControlModifier
NONE = Qt.KeyboardModifier.NoModifier


class Base(t1082.Base):

    def setUp(self):
        super().setUp()
        from vectordrive.cam import model
        self.p = p = self.w.cam_panel
        self.sh = sh = self.put()
        s = p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.operations = [model.Operation(name='Gravure', kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.2),
                        model.Operation(name='Seconde', kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.4)]
        p.save(s)
        self.w.modified = False
        self.w.dock_paths.setVisible(True)                             # la liste montrée : de vrais clics
        self.w.dock_paths.raise_()
        app.processEvents()
        popup = mock.patch(POPUP, return_value=('Popup', True))        # (l'ancienne fenêtre « Renommer »)
        self.ask = popup.start()
        self.addCleanup(popup.stop)
        self.forms = []                                                # jamais la vraie fenêtre : elle attend
        p.edit_op = lambda *a, **k: self.forms.append('edit')
        p.toolpath_form = lambda *a, **k: self.forms.append('form')
        p.program_form = lambda *a, **k: self.forms.append('program')

    def op(self, r=0):
        return self.p.setup().operations[r]

    def computed(self) -> list:
        return [t.op_id for t in self.p.toolpaths if t.op_id]

    def editor(self, r=0):
        return self.p.ops.indexWidget(self.p.ops.model().index(r, 0))

    def name_point(self, r=0) -> QPoint:
        rect = self.p.ops.visualRect(self.p.ops.model().index(r, 0))
        return QPoint(rect.right() - 6, rect.center().y())           # le texte du nom, loin du bouton

    def real_double_click(self, pt, mods):
        vp, b = self.p.ops.viewport(), Qt.MouseButton.LeftButton
        QTest.mousePress(vp, b, mods, pt)                              # appui, relâché, puis le double clic
        QTest.mouseRelease(vp, b, mods, pt)
        QTest.mouseDClick(vp, b, mods, pt)
        app.processEvents()
        self.addCleanup(QTest.mouseClick, vp, b, NONE, pt)             # Ctrl relâché pour la suite du processus

    def plugin_op(self):
        """Une opération d'un plugin absent, ajoutée en dernier ; rend son rang."""
        from vectordrive.cam import model
        from vectordrive.cam.external import EXTERNAL
        s = self.p.setup()
        s.operations.append(model.Operation(name='Absente', kind='instruction', instruction=EXTERNAL,
                                            params={'provider': 'plugin_absent', 'ref': 'x', 'label': 'Absente'}))
        self.p.save(s)
        return len(s.operations) - 1


class OpsList(Base):

    def test_ctrl_double_click_elsewhere_computes_without_the_form(self):
        p = self.p
        p._select_row(p.ops, 0)
        with mock.patch.object(p, 'compute_op', wraps=p.compute_op) as calc:
            p._op_double_clicked(p.ops.model().index(0, 2), QPoint(5, 5), mods=CTRL)
        self.assertEqual(self.forms, [], 'avant : Ctrl + double clic ouvrait le formulaire')
        calc.assert_called_once()                                      # le chemin du formulaire validé
        self.assertEqual(calc.call_args.args[0].id, self.op(0).id)
        self.assertEqual(self.computed(), [self.op(0).id])
        self.assertTrue(p.toolpaths[0].moves)
        self.assertIsNone(self.editor(0))
        self.assertIn('parcours calculé', self.w.statusBar().currentMessage())

    def test_ctrl_double_click_on_the_name_computes_without_the_editor(self):
        p = self.p
        p._select_row(p.ops, 0)
        p._op_double_clicked(p.ops.model().index(0, 0), self.name_point(0), mods=CTRL)
        app.processEvents()
        self.assertIsNone(self.editor(0), 'avant : le nom s’ouvrait à la modification')
        self.ask.assert_not_called()
        self.assertEqual(self.forms, [])
        self.assertEqual(self.computed(), [self.op(0).id])
        self.assertEqual(self.op(0).name, 'Gravure')

    def test_a_real_ctrl_double_click(self):
        p = self.p
        p._select_row(p.ops, 1)                                        # Ctrl + clic sur une ligne choisie : la
        self.real_double_click(self.name_point(1), CTRL)               # retire de la sélection
        self.assertIsNone(self.editor(1), 'avant : le nom s’ouvrait à la modification')
        self.ask.assert_not_called()
        self.assertEqual(self.forms, [])
        self.assertEqual(self.computed(), [self.op(1).id])             # celle du double clic, seule
        self.assertEqual(p._row(p.ops), 1)                             # et choisie seule
        self.assertEqual(sorted({i.row() for i in p.ops.selectedIndexes()}), [1])

    def test_plain_double_click_unchanged(self):
        p = self.p
        p._select_row(p.ops, 0)
        p._op_double_clicked(p.ops.model().index(0, 2), QPoint(5, 5), mods=NONE)
        self.assertEqual(self.forms, ['edit'])                         # ailleurs : le formulaire, sans calcul
        self.assertEqual(self.computed(), [])
        self.forms.clear()
        self.real_double_click(self.name_point(0), NONE)               # sur le nom : l'éditeur, comme avant
        self.assertIsNotNone(self.editor(0))
        self.assertEqual(self.forms, [])
        self.assertEqual(self.computed(), [])

    def test_eye_and_refresh_columns_keep_their_own_click(self):
        p = self.p
        p._select_row(p.ops, 0)
        with mock.patch.object(p, 'compute_op') as calc:
            for c in (p.EYE_COL, p.REFRESH_COL):
                p._op_double_clicked(p.ops.model().index(0, c), QPoint(5, 5), mods=CTRL)
        calc.assert_not_called()
        self.assertEqual(self.forms, [])

    def test_a_path_without_operation_computes_nothing(self):
        from vectordrive.cam.model import Move, Toolpath
        p = self.p
        p.display([Toolpath(op_id='', tool_id='', name='Programme lu',
                            moves=[Move('rapid', 0.0, 0.0, 5.0), Move('feed', 10.0, 0.0, -0.1)])])
        n = p._n_ops
        self.assertEqual(p.ops.rowCount(), n + 1)
        p._select_row(p.ops, n)
        with mock.patch.object(p, 'compute_op') as calc:
            p._op_double_clicked(p.ops.model().index(n, 1), QPoint(5, 5), mods=CTRL)
        calc.assert_not_called()
        self.assertEqual(self.forms, [], 'avant : la fenêtre « en faire une opération » s’ouvrait')
        self.assertIn('rien à calculer', self.w.statusBar().currentMessage())

    def test_the_power_button_keeps_its_own_click(self):
        from PySide6.QtWidgets import QStyleOptionViewItem
        p = self.p
        idx = p.ops.model().index(0, 0)
        d = p.ops.itemDelegateForColumn(0)
        opt = QStyleOptionViewItem()
        p.ops.initViewItemOption(opt)
        opt.rect = p.ops.visualRect(idx)
        box = d.check_rect(opt, idx)
        self.assertFalse(box.isEmpty())
        p._select_row(p.ops, 0)
        with mock.patch.object(p, 'compute_op') as calc:
            p._op_double_clicked(idx, box.center(), mods=CTRL)
        calc.assert_not_called()                                       # ses deux clics l'ont basculé deux fois
        self.assertEqual(self.forms, [])
        self.assertIsNone(self.editor(0))

    def test_a_warning_instead_of_computed(self):
        p = self.p
        r = self.plugin_op()
        p._select_row(p.ops, r)
        p._op_double_clicked(p.ops.model().index(r, 2), QPoint(5, 5), mods=CTRL)
        msg = self.w.statusBar().currentMessage()
        self.assertIn('⚠', msg)
        self.assertIn('plugin absent', msg)
        self.assertNotIn('parcours calculé', msg)
        self.assertEqual(self.forms, [])

    def test_the_header_tip_and_f10_say_it(self):
        self.assertIn('Ctrl + double clic', self.p.ops.horizontalHeaderItem(0).toolTip())
        from vectordrive.ui import shortcuts
        where = [w for w, k, _e in shortcuts.FIXED_KEYS if k == 'Ctrl + double clic']
        self.assertEqual(len(where), 4)                                # liste FAO, Trajectoires, Usinages, palette


class Trajectories(Base):

    def item(self, i=0):
        from vectordrive.ui.layers import LayersPanel, TRAJ_PATH
        it = QTreeWidgetItem(['', 'parcours', '', ''])
        it.setData(LayersPanel.COL_NAME, Qt.ItemDataRole.UserRole, TRAJ_PATH)
        it.setData(LayersPanel.COL_NAME, Qt.ItemDataRole.UserRole + 1, i)
        return it

    def test_ctrl_double_click_recomputes_the_path(self):
        p, lp = self.p, self.w.layers_panel
        p.compute_op(self.op(1))
        old = p.toolpaths[0]
        with mock.patch.object(p, 'compute_op', wraps=p.compute_op) as calc:
            lp._double(self.item(0), lp.COL_NAME, CTRL)
        self.assertEqual(self.forms, [], 'avant : le formulaire de son opération s’ouvrait')
        calc.assert_called_once()
        self.assertEqual(calc.call_args.args[0].id, self.op(1).id)
        self.assertEqual(self.computed(), [self.op(1).id])
        self.assertIsNot(p.toolpaths[0], old)                          # refait
        self.assertEqual(p._row(p.ops), 1)

    def test_plain_double_click_opens_the_form(self):
        p, lp = self.p, self.w.layers_panel
        p.compute_op(self.op(0))
        with mock.patch.object(p, 'compute_op') as calc:
            lp._double(self.item(0), lp.COL_NAME, NONE)
        self.assertEqual(self.forms, ['form'])
        calc.assert_not_called()

    def test_a_path_read_from_a_program_computes_nothing(self):
        from vectordrive.cam.model import Move, Toolpath
        p, lp = self.p, self.w.layers_panel
        p.display([Toolpath(op_id='', tool_id='', name='Programme lu',
                            moves=[Move('rapid', 0.0, 0.0, 5.0), Move('feed', 10.0, 0.0, -0.1)])])
        with mock.patch.object(p, 'compute_op') as calc:
            lp._double(self.item(0), lp.COL_NAME, CTRL)
        calc.assert_not_called()
        self.assertEqual(self.forms, [])
        self.assertIn('rien à calculer', self.w.statusBar().currentMessage())

    def test_the_row_tip_says_it(self):
        p, lp = self.p, self.w.layers_panel
        p.compute_op(self.op(0))
        lp.refresh()
        tips = []
        root = lp.tree.invisibleRootItem()
        stack = [root.child(i) for i in range(root.childCount())]
        while stack:
            it = stack.pop()
            tips.append(it.toolTip(lp.COL_NAME))
            stack.extend(it.child(i) for i in range(it.childCount()))
        self.assertTrue(any('Ctrl + double-clic' in t for t in tips))


class Machinings3D(Base):

    def setUp(self):
        super().setUp()
        self.lst = self.w._ensure_panel3d().ops_list
        self.lst.fill()
        self.assertEqual(self.lst.tree.topLevelItemCount(), 2)
        self.edits = []
        self.lst.edit = lambda *a, **k: self.edits.append('edit')

    def test_ctrl_double_click_recomputes_without_the_form(self):
        lst, p = self.lst, self.p
        it = lst.tree.topLevelItem(1)
        lst.tree.clearSelection()                                      # (Ctrl + clic l'a retiré de la sélection)
        with mock.patch.object(p, 'compute_op', wraps=p.compute_op) as calc:
            lst._double(it, mods=CTRL)
        self.assertEqual(self.edits, [], 'avant : son formulaire s’ouvrait')
        calc.assert_called_once()
        self.assertEqual(calc.call_args.args[0].id, self.op(1).id)
        self.assertEqual(self.computed(), [self.op(1).id])
        self.assertEqual(lst.current_id(), self.op(1).id)

    def test_plain_double_click_opens_the_form(self):
        lst, p = self.lst, self.p
        with mock.patch.object(p, 'compute_op') as calc:
            lst._double(lst.tree.topLevelItem(0), mods=NONE)
        self.assertEqual(self.edits, ['edit'])
        calc.assert_not_called()

    def test_the_signal_goes_through_the_new_path(self):
        lst = self.lst
        it = lst.tree.topLevelItem(0)
        with mock.patch.object(QApplication, 'keyboardModifiers', return_value=CTRL), \
                mock.patch.object(self.p, 'compute_row') as again:
            lst.tree.itemDoubleClicked.emit(it, 0)
        again.assert_called_once_with(0)
        self.assertEqual(self.edits, [])
        self.assertIn('Ctrl + double clic', lst.title.toolTip())

    def test_a_plugin_operation_says_its_warning(self):
        lst = self.lst
        r = self.plugin_op()
        lst.fill()
        it = next(lst.tree.topLevelItem(i) for i in range(lst.tree.topLevelItemCount())
                  if lst.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == self.op(r).id)
        lst._double(it, mods=CTRL)
        msg = self.w.statusBar().currentMessage()
        self.assertIn('plugin absent', msg)
        self.assertNotIn('parcours calculé', msg)
        self.assertEqual(self.edits, [])


class Palette(Base):
    """La palette « Créer un parcours » : Ctrl + double clic, le formulaire validé aussitôt, jamais montré."""

    def setUp(self):
        super().setUp()
        self.pal = self.w.cam_palette
        self.addCleanup(self.w.settings.remove, self.p.LAST_KEY)
        self.w.canvas.select([self.sh])
        app.processEvents()

    def row(self, key='gravure'):
        return self.pal.items[f'cam_new_{key}']

    def double(self, mods, shown=1, item=None):
        """Le signal du double clic de la palette, les touches `mods` tenues ; FieldsDialog.exec simulé (`shown` :
        ce qu'il rendrait). Rend (mock de exec, opération ajoutée ou None)."""
        from vectordrive.ui import cam_panel as CP
        n = len(self.p.setup().operations)
        with mock.patch.object(QApplication, 'keyboardModifiers', return_value=mods), \
                mock.patch.object(CP.FieldsDialog, 'exec', return_value=shown) as ex:
            self.pal.tree.itemDoubleClicked.emit(item or self.row(), 0)
        ops = self.p.setup().operations
        return ex, (ops[-1] if len(ops) > n else None)

    @staticmethod
    def values(o) -> dict:
        import dataclasses
        d = dataclasses.asdict(o)
        d.pop('id')
        return d

    def test_ctrl_double_click_creates_and_computes_without_the_form(self):
        ex, o = self.double(CTRL)
        ex.assert_not_called()                                         # avant : le formulaire s'ouvrait
        self.assertIsNotNone(o)
        self.assertEqual(o.items, [self.sh.id])
        self.assertTrue(o.tool_id)
        self.assertTrue([tp for tp in self.p.toolpaths if tp.op_id == o.id and tp.moves])   # calculé

    def test_the_same_as_ok_at_once(self):
        ex, a = self.double(NONE)                                      # une première fois : ses valeurs retenues
        ex.assert_called_once()
        s = self.p.setup()
        a = next(x for x in s.operations if x.id == a.id)
        a.depth, a.step_down = 0.37, 0.12                              # « validé » avec d'autres valeurs
        self.p.remember('gravure', a, s)
        ex, b = self.double(NONE)                                      # formulaire montré puis OK
        ex.assert_called_once()
        tools = len(self.p.setup().tools)
        ex, c = self.double(CTRL)                                      # Ctrl : sans le montrer
        ex.assert_not_called()
        self.assertEqual((c.depth, c.step_down), (0.37, 0.12))         # le dernier réglage retenu
        self.assertEqual(self.values(c), self.values(b))               # tout pareil, l'outil compris
        self.assertEqual(len(self.p.setup().tools), tools)             # aucun outil ajouté d'office

    def test_without_a_known_tool_the_form_opens(self):
        p = self.p
        s = p.setup()
        s.tools = []
        for o in s.operations:
            o.tool_id = ''
        p.save(s)
        with mock.patch.object(p, 'library_tools', return_value=[]), \
                mock.patch.object(p, 'pick_library', return_value=[]):
            ex, o = self.double(CTRL, shown=0)                         # le formulaire, annulé
        ex.assert_called_once()
        self.assertIsNone(o)
        self.assertIn('Aucun outil connu', self.w.statusBar().currentMessage())

    def test_the_hidden_form_is_released_after_the_creation(self):
        import shiboken6
        from PySide6.QtCore import QCoreApplication, QEvent
        from vectordrive.ui import fit
        p, seen = self.p, {}
        follow = p._follow_tools

        def spy_follow(s, dlg, o):
            seen['dlg'] = dlg
            seen['alive'] = shiboken6.isValid(dlg)                     # après le calcul (sa boucle d'événements)
            caller = getattr(dlg, '_vd_caller', None)
            seen['caller'] = caller.f_code.co_name if caller is not None else None
            return follow(s, dlg, o)
        with mock.patch.object(p, '_follow_tools', side_effect=spy_follow):
            o = p.new_operation('gravure', form=False)
        self.assertIsNotNone(o)
        self.assertEqual(seen['caller'], 'new_operation')              # l'appelant noté pour `fit.release`
        self.assertTrue(seen['alive'], 'le formulaire caché détruit pendant le calcul')
        fit.flush()                                                    # puis libéré, comme après un exec()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(shiboken6.isValid(seen['dlg']))

    def test_the_proposed_tool_note_in_the_status_bar(self):
        from vectordrive.ui import modes
        st = self.w.settings
        old = st.value(modes.KEY)
        st.setValue(modes.KEY, 'expert')
        st.setValue('fao/outil_propose', True)
        self.addCleanup(st.remove, 'fao/outil_propose')
        self.addCleanup(lambda: st.setValue(modes.KEY, old) if old is not None else st.remove(modes.KEY))
        ex, o = self.double(CTRL, item=self.row('gravure'))
        ex.assert_not_called()
        self.assertIsNotNone(o)
        self.assertTrue(o.tool_id)                                     # l'outil conseillé, choisi par le formulaire
        self.assertIn('Outil proposé', self.w.statusBar().currentMessage())

    def test_plain_double_click_unchanged(self):
        from vectordrive.ui import cam_panel as CP
        with mock.patch.object(CP.FieldsDialog, 'exec', return_value=0) as ex:
            self.assertIsNone(self.pal._double(self.row(), mods=NONE))
        ex.assert_called_once()                                        # le formulaire, comme avant (annulé)
        ex, o = self.double(NONE, shown=1)                             # le signal : formulaire puis OK
        ex.assert_called_once()
        self.assertTrue([tp for tp in self.p.toolpaths if tp.op_id == o.id and tp.moves])

    def test_a_family_goes_the_same_way(self):
        from vectordrive.ui.cam_palette import ROLE_FAMILY, ROLE_GROUP
        t = self.pal.tree
        base = next(t.topLevelItem(i) for i in range(t.topLevelItemCount())
                    if t.topLevelItem(i).data(0, ROLE_GROUP) == 'type')
        fam = next(base.child(i) for i in range(base.childCount()) if base.child(i).data(0, ROLE_FAMILY))
        with mock.patch.object(self.p, 'new_family') as nf:
            self.pal._double(fam, mods=CTRL)
            self.pal._double(fam, mods=NONE)
        self.assertEqual(nf.call_args_list[0].kwargs, {'form': False})
        self.assertEqual(nf.call_args_list[1].kwargs, {})
        self.assertIn('Ctrl + double clic', self.pal.hint.text())


if __name__ == '__main__':
    unittest.main()
