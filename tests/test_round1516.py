"""Round vsaisie (26/12 : « invest debug improve ») — les restes notés de la saisie et du dessin : un calcul tapé sans
la touche =, un clic sur OK sur un nombre qui n'est pas pris, les listes de nombres ; « Corriger » et les objets
verrouillés, les pas de Défaire vides, un calque renommé, les colonnes de texte d'un document d'avant, les petits
contours des effets ; une archive abîmée, « Mes outils » illisible dans une version neuve."""
import json
import os
import pathlib
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vsaisie.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QLocale, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,  # noqa: E402
                               QInputDialog, QLabel, QSpinBox, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout)
from shiboken6 import isValid  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive import app_update, portable  # noqa: E402
from vectordrive.cam import model, preflight, strategies as S, toollib  # noqa: E402
from vectordrive.core import calc, check, distort, geom as G, nesting, table, text as TX  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape, Text  # noqa: E402
from vectordrive.io import native  # noqa: E402
from vectordrive.ui import dialogs, fields  # noqa: E402

K = Qt.Key
FR = QLocale(QLocale.Language.French, QLocale.Country.France)
R = QDialogButtonBox.StandardButton


def line(*pts, **k) -> Shape:
    return Shape(path=G.Path([G.polyline(list(pts))]), **k)


def rect(x=0.0, y=0.0, w=20.0, h=10.0, **k) -> Shape:
    return Shape(path=G.Path([G.rect(x, y, w, h)]), **k)


# --- 1. ce qui est tapé dans un champ de nombre ---------------------------------------------------------------------
class Champs(unittest.TestCase):
    """De vraies touches et de vrais clics dans une vraie fenêtre."""

    def setUp(self):
        fields.install(app)
        self.said = []
        p = mock.patch.object(QToolTip, 'showText', lambda _pos, text, *_a: self.said.append(text))
        p.start()
        self.addCleanup(p.stop)
        st = portable.settings()
        for k in ('calcul/historique', 'calcul/ans'):
            if st.contains(k):
                self.addCleanup(st.setValue, k, st.value(k))
            else:
                self.addCleanup(st.remove, k)
        st.setValue('calcul/historique', ['1/25', '25,4*3/2'])

    def box(self, cls=QDoubleSpinBox, lo=0, hi=1000, val=7, suffix=''):
        dlg = self.dlg = QDialog()
        b = cls(dlg)
        b.setLocale(FR)
        b.setRange(lo, hi)
        b.setSuffix(suffix)
        b.setValue(val)
        self.buttons = QDialogButtonBox(R.Ok | R.Cancel, dlg)
        self.buttons.accepted.connect(dlg.accept)
        self.buttons.rejected.connect(dlg.reject)
        self.ends = []
        dlg.finished.connect(self.ends.append)
        lay = QVBoxLayout(dlg)
        lay.addWidget(b)
        lay.addWidget(self.buttons)
        dlg.show()
        b.setFocus()
        b.selectAll()
        app.processEvents()
        self.addCleanup(dlg.deleteLater)
        return b

    def type_(self, b, keys, key=K.Key_Return):
        """Les touches une à une, comme au clavier : la fenêtre de calcul ouverte par l'une reçoit les suivantes."""
        opened, tries = [], [0]
        for i, ch in enumerate(keys):
            def rest(after=keys[i + 1:]):
                w = app.activeModalWidget()
                tries[0] += 1
                if w is None or tries[0] > 2000:
                    return
                if not w.isAncestorOf(app.focusWidget() or self.dlg):
                    QTimer.singleShot(5, rest)
                    return
                QTest.keyClicks(app.focusWidget(), after)
                combo = w.findChild(QComboBox)
                opened.append(combo.lineEdit().text())
                QTest.keyClick(combo.lineEdit(), key)
                if w.isVisible():                        # (une liste de complétion a pris la touche)
                    w.accept()
            QTimer.singleShot(0, rest)
            QTest.keyClicks(b, ch)
            if opened:
                return opened[0]
            app.processEvents()
        QTest.keyClick(b, key)
        return None

    def test_calculation_without_the_equal_key(self):
        """« 1/2 » donnait 12, « 25,4*2 » 25,42, « 3x4 » 34, « 2cm » 2 : le signe se perdait, le reste s'ajoutait."""
        for keys, want in (('1/2', 0.5), ('25,4*2', 50.8), ('3x4', 12), ('10-3', 7), ('10+3', 13), ('(1+2)*3', 9),
                           ('5^2', 25), ('2cm', 20), ('1in', 25.4)):
            b = self.box()
            self.assertEqual(self.type_(b, keys), keys)
            self.assertAlmostEqual(b.value(), want, msg=keys)
        b = self.box()
        self.assertEqual((self.type_(b, '*2'), b.value()), ('7,00*2', 14))       # toute la valeur choisie : son double
        b = self.box(suffix=' mm')
        self.assertEqual((self.type_(b, '1/2'), b.value()), ('1/2', 0.5))

    def test_a_plain_number_opens_nothing(self):
        for cls, lo, keys, want in ((QDoubleSpinBox, -100, '-5', -5), (QDoubleSpinBox, 0, '12,5', 12.5),
                                    (QSpinBox, 0, '40', 40), (QDoubleSpinBox, 0, '+5', 5)):
            b = self.box(cls, lo)
            self.assertIsNone(self.type_(b, keys))
            self.assertEqual(b.value(), want, keys)

    def test_a_calculation_in_a_table_cell(self):
        """Une cellule de tableau (crans de la trochoïdale) : le tableau fermait son champ quand la fenêtre de calcul
        s'ouvrait, et le résultat n'arrivait nulle part."""
        from vectordrive.ui.trochoidal_notches import _Percent
        dlg = self.dlg = QDialog()
        self.addCleanup(dlg.deleteLater)
        table = QTableWidget(1, 2)
        table.setItemDelegate(_Percent(table))
        QVBoxLayout(dlg).addWidget(table)
        cell = QTableWidgetItem()
        cell.setData(Qt.ItemDataRole.EditRole, 5.0)
        table.setItem(0, 1, cell)
        dlg.show()
        table.setCurrentCell(0, 1)
        table.editItem(cell)
        app.processEvents()
        box = app.focusWidget()
        self.assertIsInstance(box, QDoubleSpinBox)
        self.assertEqual(self.type_(box, '1/2'), '1/2')
        self.assertTrue(isValid(box) and box.isVisible())
        QTest.keyClick(box, K.Key_Return)
        app.processEvents()
        self.assertEqual(cell.data(Qt.ItemDataRole.EditRole), 0.5)

    def test_the_history_completes_nothing(self):
        """« 1/25 » déjà calculé : « 1/2 » validé dans la fenêtre de calcul valait 0,04."""
        for keys, want in (('=1/2', 0.5), ('=25,4*3', 76.2)):
            b = self.box()
            self.type_(b, keys)
            self.assertAlmostEqual(b.value(), want, msg=keys)

    def click(self, which=R.Ok):
        btn = self.buttons.button(which)
        QTest.mouseClick(self.dlg.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         btn.mapTo(self.dlg, btn.rect().center()))
        app.processEvents()

    def test_ok_stops_once_on_a_number_not_taken(self):
        """« 1200 » (1000 au plus) puis un clic sur OK : 120 partait, la fenêtre fermée."""
        for keys, lo, kept in (('1200', 0, 120), ('0,05', 0.1, 7)):
            b = self.box(lo=lo)
            QTest.keyClicks(b, keys)
            self.said.clear()
            self.click()
            self.assertEqual((self.ends, b.value(), len(self.said)), ([], kept, 1), keys)
            self.assertTrue(b.lineEdit().hasSelectedText())
            self.click()
            self.assertEqual(self.ends, [QDialog.DialogCode.Accepted], keys)

    def test_ok_and_cancel_otherwise_at_once(self):
        b = self.box()
        QTest.keyClicks(b, '500')
        self.click()
        self.assertEqual((self.ends, b.value()), ([QDialog.DialogCode.Accepted], 500))
        b = self.box()
        QTest.keyClicks(b, '1200')
        self.click(R.Cancel)
        self.assertEqual(self.ends, [QDialog.DialogCode.Rejected])


# --- 2. plusieurs nombres sur une ligne -----------------------------------------------------------------------------
class Listes(unittest.TestCase):
    def test_numbers(self):
        for text, want in (('0,6 0,5 0.4', [0.6, 0.5, 0.4]), ('0,6, 0,5', [0.6, 0.5]), ('30 mm 50mm', [30, 50]),
                           ('0;90;180', [0, 90, 180]), ('0° ; 90°', [0, 90]), ('', []), ('-3 ; 12,5', [-3, 12.5])):
            self.assertEqual(calc.numbers(text), (want, []), text)
        self.assertEqual(calc.numbers('0,3,0,2'), ([], ['0,3,0,2']))
        self.assertEqual(calc.numbers('0,3 abc'), ([0.3], ['abc']))

    def test_readers(self):
        """« 0,6, 0,5, 0,4 » : une seule passe à 0,4 ; « 30 mm 50 mm » : aucune largeur."""
        op = model.Operation(kind='contour', depth=1.5, pass_depths='0,6, 0,5, 0,4')
        self.assertEqual([round(-z, 3) for z in S.op_levels(op, model.CamTool())], [0.6, 1.1, 1.5])
        self.assertEqual(nesting.parse_angles('0° 90°, 180'), [0, 90, 180])
        self.assertEqual(table.column_widths(table.TableSpec(widths='30 mm 50 mm'), 2), [30, 50])

    def test_a_depth_that_does_not_read_is_said_before_writing(self):
        """« 0,3,0,2 » : des passes égales, sans un mot."""
        t = model.CamTool(step_down=0.4)
        for text, bad in (('0,3,0,2', '0,3,0,2'), ('0,3 -0,2', '-0,2'), ('0,3 0,2', '')):
            o = model.Operation(kind='contour', depth=1.0, tool_id=t.id, pass_depths=text)
            s = model.CamSetup(tools=[t], operations=[o])
            r = preflight.inspect(Document(), s, [model.Toolpath(op_id=o.id, tool_id=t.id)])
            got = [n for _lv, n in r.notes if 'Profondeurs des passes' in n and 'n’est pas une profondeur' in n]
            self.assertEqual(len(got), 1 if bad else 0, text)
            if bad:
                self.assertIn(f'« {bad} »', got[0])

    def test_only_where_it_is_read(self):
        """Vinyle, laser, relief… ne lisent pas « Profondeurs des passes » : rien à en dire."""
        for kind in ('vinyle', 'percage_fraise', 'relief', 'laser', 'contour'):
            t = model.CamTool(step_down=0.4, kind='laser' if kind == 'laser' else 'fraise')
            o = model.Operation(kind=kind, depth=1.0, tool_id=t.id, pass_depths='0,3,0,2')
            got = preflight.unread_passes(model.CamSetup(tools=[t], operations=[o]),
                                          [model.Toolpath(op_id=o.id, tool_id=t.id)])
            self.assertEqual(len(got), int(kind == 'contour'), kind)

    def test_the_operation_form(self):
        """OK s'arrête sur la profondeur illisible, là où elle se voit : le laser cache ce champ, OK restait muet."""
        from vectordrive.ui.cam_panel import FieldsDialog
        said = []
        with mock.patch.object(QToolTip, 'showText', lambda _p, text, *_a: said.append(text)):
            for kind, done in (('contour', False), ('laser', True), ('laser_decoupe', True)):
                t = model.CamTool(name='x', diameter=1.0, kind='laser' if kind != 'contour' else 'fraise')
                o = model.Operation(name='P', kind=kind, tool_id=t.id, depth=1.0, pass_depths='0,3,0,2')
                dlg = FieldsDialog(None, 'Opération', o, tools=[t], library=[])
                self.addCleanup(dlg.deleteLater)
                self.assertEqual((dlg.accept_checked(), bool(said)), (done, not done), kind)
                said.clear()

    def test_a_form_stays_open(self):
        """La fenêtre d'un tableau, d'un volume lissé : le mot qui ne se lit pas est montré, choisi."""
        from dataclasses import dataclass

        @dataclass
        class P:
            widths: fields.NumberList = '30 5O'
            note: str = 'a b'
        said = []
        with mock.patch.object(QToolTip, 'showText', lambda _p, text, *_a: said.append(text)):
            dlg = dialogs.ParamsDialog(None, 'x', P(), {'widths': 'Largeurs', 'note': 'Note'})
            self.addCleanup(dlg.deleteLater)
            dlg.show()
            ends = []
            dlg.finished.connect(ends.append)
            dlg.accept()
            self.assertEqual((ends, dlg.fields['widths'].selectedText()), ([], '5O'))
            self.assertIn('5O', said[-1])
            dlg.fields['widths'].setText('30 50')
            dlg.accept()
        self.assertEqual(ends, [QDialog.DialogCode.Accepted])


# --- 3. dans la vraie fenêtre ---------------------------------------------------------------------------------------
class Win(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.w.deleteLater)
        self.w.new_document()
        self.doc = self.w.canvas.doc

    def layer(self, *items, **flags) -> Layer:
        L = Layer(name='Calque', items=list(items))
        for k, v in flags.items():
            setattr(L, k, v)
        self.doc.layers.append(L)
        return L

    def ready(self):
        self.w.canvas.invalidate()
        self.w._on_doc_changed()
        self.w._undo.clear()
        self.w._redo.clear()

    def text(self, s='Bonjour') -> Text:
        t = Text(text=s, font='Arial', size=5.0, matrix=G.Affine.translation(10, 10))
        t.outline = TX.outline_for(t)
        return t


class Corriger(Win):
    """« Vérifier le dessin », Corriger."""

    def fix(self, *items, **flags):
        from vectordrive.ui.checkdlg import CheckDialog
        L = self.layer(*items, **flags)
        self.ready()
        dlg = CheckDialog(self.w)
        self.addCleanup(dlg.deleteLater)
        dlg.list.setCurrentRow(next(i for i, x in enumerate(dlg.issues) if x.code == 'presque_ferme'))
        dlg.fix()
        return L

    @staticmethod
    def almost(x=0.0, **k) -> Shape:
        return line((x, 0), (x + 10, 0), (x + 10, 10), (x, 0.05), **k)

    def test_locked_objects_stay(self):
        free, held, inside, other = self.almost(), self.almost(20, locked=True), self.almost(40, locked=True), \
            self.almost(60)
        group = Group(children=[inside, other])
        L = self.fix(free, held, group)
        self.assertTrue(L.items[0].path.contours[0].closed)
        self.assertIs(L.items[1], held)
        self.assertFalse(held.path.contours[0].closed)
        self.assertEqual([c.path.contours[0].closed for c in L.items[2].children], [False, True])
        self.assertEqual(len(self.w._undo), 1)
        self.assertIn('verrouillé', self.w.statusBar().currentMessage())

    def test_locked_layer(self):
        """Rien ne peut changer : pas de pas de Défaire, et c'est dit."""
        it = self.almost()
        L = self.fix(it, locked=True)
        self.assertIs(L.items[0], it)
        self.assertEqual((len(self.w._undo), it.path.contours[0].closed), (0, False))
        self.assertIn('verrouillé', self.w.statusBar().currentMessage())

    def test_fix_item(self):
        it = self.almost(locked=True)
        self.assertIs(check.fix_item(it, 'presque_ferme'), it)


class PasVides(Win):
    """Une commande qui n'a rien changé : pas de pas de Défaire, et Refaire garde les siens."""

    def nothing(self, run, *items, tools=None):
        L = self.layer(*items)
        self.ready()
        self.w.push_undo('avant')
        L.items.append(line((0, 0), (5, 0)))
        self.w._on_doc_changed()
        self.w.undo()
        self.assertEqual((len(self.w._undo), len(self.w._redo)), (0, 1))
        self.w.canvas.select(list(self.doc.layers[-1].items))
        was = native.dumps(native.to_dict(self.doc))
        run()
        self.assertEqual(native.dumps(native.to_dict(self.doc)), was)
        self.assertEqual((len(self.w._undo), len(self.w._redo)), (0, 1))
        self.w.redo()
        self.assertEqual(len(self.doc.layers[-1].items), len(items) + 1)

    def test_commands(self):
        for key in ('text_on_baseline', 'spacing_typo', 'close_contour', 'to_circles'):
            with self.subTest(key):
                self.nothing(self.w.A[key].trigger, self.text())

    def test_same_layer(self):
        def send():
            self.w.layers_panel.current_layer = lambda: self.doc.layers[-1]
            self.w.layers_panel.selection_to_layer()
        self.nothing(send, rect(), rect(30))

    def test_tools_table(self):
        from vectordrive.ui.layers import ToolsDialog
        with mock.patch.object(ToolsDialog, 'exec', lambda s: QDialog.DialogCode.Accepted):
            self.nothing(self.w.A['tools_table'].trigger, rect())

    def test_transform_each(self):
        same = {'dx': 0.0, 'dy': 0.0, 'sx': 100.0, 'sy': 100.0, 'angle': 0.0, 'anchor': '0.5,0.5'}
        with mock.patch.object(type(self.w), '_ask', lambda *a, **k: dict(same)):
            self.nothing(self.w.A['transform_each'].trigger, rect(0.0, 0.0, 20.0, 10.0))

    def test_same_leads(self):
        """Entrée et sortie d'un contour, validées sans rien changer."""
        self.addCleanup(self.w.settings.remove, 'cad/contour_lead')
        self.layer(rect(0.0, 0.0, 20.0, 10.0))
        self.ready()
        self.w.canvas.scale = 20.0
        self.w.contour_lead((2.0, 0.0), params={'lead_in': 1.0})
        self.w.contour_lead((8.0, 0.0), params={'lead_in': 2.0})
        self.w.undo()
        self.w.contour_lead((2.0, 0.0), params={'lead_in': 1.0})
        self.assertEqual((len(self.w._undo), len(self.w._redo)), (1, 1))
        self.w.redo()
        self.assertEqual([m[2] for m in self.doc.layers[-1].items[0].extra['lead_xy']], [1.0, 2.0])

    def test_a_real_change_keeps_its_step(self):
        t = self.text()
        t.extra['baseline'] = {'side': 'under', 'offset': 0.0}
        t.outline = TX.outline_for(t)
        self.layer(t)
        self.ready()
        self.w.canvas.select([t])
        self.w.A['text_on_baseline'].trigger()
        self.assertEqual(len(self.w._undo), 1)
        self.w.undo()
        self.assertIn('baseline', self.doc.layers[-1].items[0].extra)


class Dessin(Win):
    def setup_op(self, *ids):
        cam = self.w.cam_panel
        s = cam.setup()
        t = model.CamTool(name='Fraise', kind='fraise', diameter=0.5, step_down=1.0, number=61)
        s.tools.append(t)
        s.operations = [model.Operation(kind='gravure', tool_id=t.id, items=list(ids), depth=0.2)]
        cam.save(s)
        return cam

    def test_a_renamed_layer_outdates_nothing(self):
        """Le nom du calque n'entre dans aucun parcours : ils étaient dits « à refaire »."""
        a = rect()
        L = self.layer(a)
        self.ready()
        cam = self.setup_op(a.id)
        self.w.canvas.select([])
        cam.compute()
        self.assertTrue(cam.inputs_current())
        L.name = 'Contour'
        self.assertTrue(cam.inputs_current())
        L.visible = False
        self.assertFalse(cam.inputs_current())

    def test_from_a_point_asks_again(self):
        """Un décalage illisible arrêtait la commande, sans un mot ; ce qui est tapé reste."""
        asked, answers = [], [('12,5 ; -3x', True), ('12,5', True), ('12,5 mm ; -3', True)]

        def get(_p, _t, label, text=''):
            asked.append((label, text))
            return answers[len(asked) - 1]
        with mock.patch.object(QInputDialog, 'getText', get):
            self.assertEqual(self.w._ask_offset(), (12.5, -3.0))
        self.assertEqual([t for _l, t in asked], ['0 ; 0', '12,5 ; -3x', '12,5'])
        self.assertIn('12,5 ; -3x', asked[1][0])
        with mock.patch.object(QInputDialog, 'getText', lambda *a, **k: ('x', False)):
            self.assertIsNone(self.w._ask_offset())

    def test_removed_contours_leave_no_ghost(self):
        """Toute la forme retirée : elle restait, sans tracé, invisible et choisie."""
        a, b = rect(), rect(40)
        L = self.layer(a, b)
        self.ready()
        self.w.canvas.select([a])
        with mock.patch.object(dialogs.ParamsDialog, 'exec', lambda s: QDialog.DialogCode.Accepted), \
                mock.patch.object(dialogs.ParamsDialog, 'result_params',
                                  lambda s: type('V', (), {'mode': 'outer', 'min_size': 1.0})()):
            self.w.remove_contours_dialog()
        self.assertEqual([x.id for x in L.items], [b.id])
        self.w.undo()
        self.assertEqual([x.id for x in self.doc.layers[-1].items], [a.id, b.id])

    def test_an_operation_keeps_its_other_contours(self):
        """Poche ou détourage faits sur deux formes : l'une retirée en entier, l'opération garde l'autre (groupée ou
        non), à vérifier ; faite sur la seule forme retirée, elle est à rechoisir."""
        from vectordrive.cam import strategies
        from vectordrive.core.document import Group
        for grouped, both in ((False, True), (True, True), (False, False)):
            a, b = rect(), rect(40, w=0.2, h=0.2)
            top = [Group(children=[a, b])] if grouped else [a, b]
            self.layer(*top)
            t = model.CamTool(name='f', diameter=1)
            o = model.Operation(name='P', kind='poche', tool_id=t.id, depth=1.0,
                                items=[x.id for x in (top if both else [b])])
            self.doc.extra['fao'] = model.CamSetup(tools=[t], operations=[o]).to_dict()
            self.ready()
            self.w.canvas.select(top)
            with mock.patch.object(dialogs.ParamsDialog, 'exec', lambda s: QDialog.DialogCode.Accepted), \
                    mock.patch.object(dialogs.ParamsDialog, 'result_params',
                                      lambda s: type('V', (), {'mode': 'small', 'min_size': 1.0})()):
                self.w.remove_contours_dialog()
            got = model.Operation.from_dict(self.doc.extra['fao']['operations'][0])
            self.assertEqual(len(strategies.source_items(self.doc, got)), int(both), (grouped, both))
            self.assertEqual((self.w._ops_lost, self.w._ops_check), ([], ['P']) if both else (['P'], []))

    def test_scope_is_said(self):
        """Un onglet de calque choisi : « Superposés » et « Raccorder » disaient « tout le dessin »."""
        L = self.layer(rect())
        self.ready()
        heads = []

        def shown(dlg):
            heads.append(' '.join(x.text() for x in dlg.findChildren(QLabel)))
            return QDialog.DialogCode.Rejected
        for solo in (None, L.id):
            self.w.canvas.solo_layer = solo
            with mock.patch.object(QDialog, 'exec', shown), \
                    mock.patch.object(type(self.w), '_ctrl_held', lambda s: True):
                self.w.chain_dialog()
                self.w.dedupe_dialog()
        self.w.canvas.solo_layer = None
        self.assertEqual(['tout le dessin' in h for h in heads], [True, True, False, False])
        self.assertTrue(all('« Calque »' in h for h in heads[2:]))


# --- 4. sans fenêtre ------------------------------------------------------------------------------------------------
class Colonnes(unittest.TestCase):
    """Un texte mis en colonnes avant le 26/12 : le même identifiant partout, l'opération d'une colonne gravait tout."""

    def test_old_document(self):
        t = Text(text='AA\nBB\nCC', font='Arial', size=10.0)
        t.outline = TX.outline_for(t)
        d = Document()
        d.layers[0].items = [Group(children=TX.columns(t, 3, 5.0))]
        for c in d.layers[0].items[0].children:
            c.id = t.id
        tool = model.CamTool(name='F', kind='fraise', diameter=0.5, step_down=1.0, number=1)
        s = model.CamSetup(tools=[tool], operations=[
            model.Operation(kind='gravure', tool_id=tool.id, items=[t.id], depth=0.2)])
        d.extra['fao'] = s.to_dict()
        raw = native.dumps(native.to_dict(d))
        r, again = native.from_dict(json.loads(raw)), native.from_dict(json.loads(raw))
        cols = r.layers[0].items[0].children
        self.assertEqual(len({c.id for c in cols}), 3)
        self.assertEqual([c.id for c in cols], [c.id for c in again.layers[0].items[0].children])
        self.assertEqual(cols[0].id, t.id)

        def span(op):
            S.clear_toolpath_cache()
            xs = [m.x for m in S.compute(r, s, op).moves if m.kind != 'rapid']
            return min(xs), max(xs)
        old = model.CamSetup.from_dict(r.extra['fao']).operations[0]            # faite sur le texte : tout, comme avant
        a, b = span(old)
        self.assertAlmostEqual(a, cols[0].outline.bbox()[0], delta=0.2)
        self.assertAlmostEqual(b, cols[2].outline.bbox()[2], delta=0.2)
        a, b = span(model.Operation(kind='gravure', tool_id=tool.id, items=[cols[1].id], depth=0.2))
        self.assertAlmostEqual(a, cols[1].outline.bbox()[0], delta=0.2)
        self.assertAlmostEqual(b, cols[1].outline.bbox()[2], delta=0.2)


class Effets(unittest.TestCase):
    """Le point d'un « i », plus petit que le pas de l'effet : il disparaissait, ou s'aplatissait en un trait."""

    @staticmethod
    def dot(r) -> G.Path:
        return G.Path([G.circle((0, 0), r)])

    @staticmethod
    def area(p) -> float:
        return sum(abs(c.signed_area()) for c in p.contours)

    def test_scallop_keeps_a_small_contour(self):
        for step in (0.5, 3, 6, 7, 50):
            self.assertGreater(self.area(distort.scallop(self.dot(1), step)), 1.0, step)

    def test_scallop_of_a_point(self):
        p = G.Path([G.Contour([G.Line((1, 1), (1, 1))], True)])
        self.assertEqual(distort.scallop(p, 2).contours, p.contours)

    def test_the_others(self):
        self.assertGreater(self.area(distort.zigzag(self.dot(1), 0.1, 50)), 1.5)
        self.assertGreater(self.area(distort.roughen(self.dot(0.2), 0.01, 1, 1)), 0.06)
        self.assertGreater(self.area(distort.twist(self.dot(0.15), 45)), 0.06)

    def test_large_contours_as_before(self):
        self.assertEqual(len(distort.zigzag(self.dot(10), 1, 4).contours[0].segments), 32)
        self.assertEqual(len(distort.twist(self.dot(10), 45).contours[0].segments), 126)


class Reprise(unittest.TestCase):
    def setUp(self):
        self.d = pathlib.Path(tempfile.mkdtemp())

    def archive(self) -> pathlib.Path:
        p = self.d / 'VectorDrive-9.9.9-portable.zip'
        with zipfile.ZipFile(p, 'w', zipfile.ZIP_DEFLATED) as z:
            for n in ('VectorDrive.exe', '_internal/a.py', '_internal/b.py'):
                z.writestr(f'VectorDrive/{n}', ' '.join(f'{n} {k * k % 997}' for k in range(900)))
        return p

    def test_damaged_portable_archive(self):
        """Un octet changé au milieu : une erreur en anglais (« Error -3 while decompressing data »), ou rien."""
        good, target = self.archive(), self.d / 'app'
        target.mkdir()
        data, tmp = good.read_bytes(), self.d / 'tmp'
        tmp.mkdir()
        seen = 0
        with mock.patch.object(tempfile, 'tempdir', str(tmp)):
            for k in range(60, len(data) - 400, max(1, len(data) // 60)):
                good.write_bytes(data[:k] + bytes([data[k] ^ 0x55]) + data[k + 1:])
                try:
                    script = portable.launch_portable_update(good, pid=1, target=target, start=False)
                except ValueError as ex:
                    seen += 1
                    self.assertIn('Rien n’a été changé' if zipfile.is_zipfile(good) else 'rien n’a été changé', str(ex))
                    self.assertIn(good.name, str(ex))
                    self.assertEqual(list(tmp.iterdir()), [])
                else:                                    # (un octet que rien ne lit : la date d'un fichier…)
                    import shutil
                    shutil.rmtree(script.parent)
        self.assertGreater(seen, 40)
        self.assertEqual(list(target.iterdir()), [])

    def tools(self, name, tools, blob=None) -> pathlib.Path:
        root = self.d / name
        f = root.joinpath(app_update.DATA, *app_update.TOOLS_REL)
        f.parent.mkdir(parents=True)
        if blob is None:
            toollib.save(tools, f, [])
        else:
            f.write_bytes(blob)
        return f

    def test_unreadable_tools_of_the_new_version(self):
        """Un `tools.json` vide dans la version neuve (coupure de courant) : aucun outil de l'ancienne n'arrivait."""
        mine = [model.CamTool(name='Ma fraise', number=7, diameter=3.0)]
        self.tools('avant', mine)
        for k, blob in enumerate((b'', b'{"outils": [')):
            f = self.tools(f'neuve{k}', [], blob)
            done, moved, failed = app_update.merge_tools(self.d / 'avant', self.d / f'neuve{k}')
            self.assertEqual((done, failed, len(moved)), (True, [], 1))
            self.assertEqual([t.name for t in toollib.load(f)], ['Ma fraise'])
            aside = [p for p in f.parent.iterdir() if '.illisible' in p.name]
            self.assertEqual([p.read_bytes() for p in aside], [blob])

    def test_unreadable_tools_of_the_old_version(self):
        """Là, rien n'est touché dans la version neuve, et c'est dit."""
        self.tools('avant', [], b'')
        f = self.tools('neuve', [model.CamTool(name='A', number=1)])
        was = f.read_bytes()
        done, moved, failed = app_update.merge_tools(self.d / 'avant', self.d / 'neuve')
        self.assertEqual((done, moved, len(failed), f.read_bytes()), (False, [], 1, was))


if __name__ == '__main__':
    unittest.main()
