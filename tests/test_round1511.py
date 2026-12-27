"""Round nreste (26/12 : « invest debug improve ») — les restes notés : ce qui est tapé, collé ou calculé dans un champ
de nombre n'est jamais changé en silence ; traits de plusieurs couleurs qui se touchent (DXF, IGES, Raccorder) ; lamage
dans une plaque mince ; pied des parois sur un fond plat entre deux passes ; fichiers vides, tenus, ou d'une autre
sorte."""
import ctypes
import math
import os
import pathlib
import random
import re
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'nreste.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtCore import QLocale, QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QDoubleSpinBox, QGroupBox,  # noqa: E402
                               QInputDialog, QLineEdit, QMessageBox, QSpinBox, QToolTip, QVBoxLayout)

app = QApplication.instance() or QApplication([])

from vectordrive import portable  # noqa: E402
from vectordrive.agent import credits  # noqa: E402
from vectordrive.cam import toollib  # noqa: E402
from vectordrive.core import calc, chain, check, equation, geom as G, stepgen  # noqa: E402
from vectordrive.core.document import Document, Group, Shape, Tool  # noqa: E402
from vectordrive.io import companion, registry  # noqa: E402
from vectordrive.ui import fields, tiles  # noqa: E402

WINDOWS = os.name == 'nt'
K = Qt.Key
FR = QLocale(QLocale.Language.French, QLocale.Country.France)
EN = QLocale(QLocale.Language.English, QLocale.Country.UnitedStates)
CTRL = Qt.KeyboardModifier.ControlModifier


def line(*pts, **k) -> Shape:
    return Shape(path=G.Path([G.polyline(list(pts))]), **k)


def square(**k) -> Shape:
    return Shape(path=G.Path([G.rect(0, 0, 10, 10)]), **k)


def drawing(*items) -> Document:
    d = Document()
    d.layers[0].items = list(items)
    d.tools = [Tool(0, '#000000', 'noir'), Tool(1, '#ff0000', 'rouge')] + [t for t in d.tools if t.index > 1]
    return d


class Case(unittest.TestCase):
    def setUp(self):
        self.d = pathlib.Path(tempfile.mkdtemp())


# --- 1. les champs de nombres ---------------------------------------------------------------------------------------
class Champs(unittest.TestCase):
    """De vraies touches dans une vraie fenêtre ; le juge : la valeur du champ, et ce qui est dit sous lui."""

    def setUp(self):
        fields.install(app)
        self.said = []
        p = mock.patch.object(QToolTip, 'showText', lambda _pos, text, *_a: self.said.append(text))
        p.start()
        self.addCleanup(p.stop)

    def box(self, cls=QSpinBox, lo=0, hi=1000, val=7, suffix='', dec=2, loc=FR, special=''):
        """Un champ dans une fenêtre au bouton OK d'office ; `self.dlg.result()` dit si Entrée l'a validée."""
        dlg = self.dlg = QDialog()
        b = cls(dlg)
        b.setLocale(loc)
        if cls is QDoubleSpinBox:
            b.setDecimals(dec)
        b.setRange(lo, hi)
        b.setSuffix(suffix)
        b.setSpecialValueText(special)
        b.setValue(val)
        ok = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, dlg)
        ok.accepted.connect(dlg.accept)
        lay = QVBoxLayout(dlg)
        lay.addWidget(b)
        lay.addWidget(ok)
        dlg.show()
        b.setFocus()
        self.addCleanup(dlg.deleteLater)
        return b

    def type_(self, b, text):
        self.said.clear()
        b.selectAll()
        QTest.keyClicks(b.lineEdit(), text)

    def enter(self, b):
        QTest.keyClick(b.lineEdit(), K.Key_Return)

    def paste(self, b, text):
        self.said.clear()
        b.selectAll()
        app.clipboard().setText(text)
        QTest.keyClick(b.lineEdit(), K.Key_V, CTRL)
        b.interpretText()

    def test_never_another_number(self):
        """« 12,5 » dans un champ entier donnait 125 ; « 1200 » (1000 au plus) 120 ; « -3 » 3 ; « 0,05 » (0,1 au moins)
        la valeur d'avant, sans rien dire. La première Entrée montre ce qui est gardé, la seconde valide."""
        cases = ((QSpinBox, 0, '12,5', 12), (QSpinBox, 0, '12.5', 12), (QSpinBox, 0, '1200', 120),
                 (QDoubleSpinBox, 0, '1200', 120), (QSpinBox, 0, '-3', 7), (QDoubleSpinBox, 0, '-3', 7),
                 (QDoubleSpinBox, 0.1, '0,05', 7), (QSpinBox, 10, '5', 7), (QDoubleSpinBox, 0, '1200,5', 120))
        for loc in (FR, EN):
            for cls, lo, typed, kept in cases:
                with self.subTest(cls=cls.__name__, typed=typed, loc=loc.name()):
                    b = self.box(cls, lo, val=max(7, lo), loc=loc)
                    kept = max(kept, lo) if kept == 7 else kept
                    self.type_(b, typed)
                    self.enter(b)
                    self.assertEqual(self.dlg.result(), 0, 'fenêtre fermée avant que la valeur gardée soit vue')
                    self.assertIn(typed, ' '.join(self.said).replace('.', ',') if ',' in typed else ' '.join(self.said))
                    self.assertAlmostEqual(b.value(), kept)
                    self.assertEqual(b.lineEdit().selectedText().replace('.', ','), b.cleanText().replace('.', ','))
                    self.enter(b)
                    self.assertEqual((self.dlg.result(), round(b.value(), 6)), (1, kept))

    def test_what_fits_is_untouched(self):
        """Mille nombres que le champ prend : tapés, une seule Entrée, la valeur exacte, rien de dit."""
        rnd = random.Random(26)
        for k in range(300):
            whole = k % 2 == 0
            dec = 0 if whole else rnd.randint(1, 3)
            b = self.box(QSpinBox if whole else QDoubleSpinBox, -500 if k % 3 == 0 else 0, 5000, 7,
                         rnd.choice(['', ' mm', ' %']), dec, rnd.choice([FR, EN]))
            v = round(rnd.uniform(b.minimum(), b.maximum()), dec)
            text = f'{v:.{dec}f}'.replace('.', rnd.choice(',.')) + rnd.choice(['', b.suffix(), b.suffix().strip()])
            self.type_(b, text)
            self.enter(b)
            self.assertEqual((self.dlg.result(), round(b.value(), 6), self.said), (1, v, []), text)

    def test_correcting_the_typing(self):
        """Un chiffre de trop, effacé : la suite compte de nouveau ; la suite d'un nombre refusé, jamais."""
        b = self.box()
        self.type_(b, '1200')
        QTest.keyClick(b.lineEdit(), K.Key_Backspace)
        QTest.keyClicks(b.lineEdit(), '34')
        self.assertEqual((b.value(), self.said[-1]), (123, 'Maximum : 1000'))       # 12, 123, puis 1234 : refusé
        self.type_(b, '1,2,3')
        self.assertEqual(b.value(), 1)
        self.assertIn('Nombre entier', self.said)

    def test_next_field_keeps_its_arrows(self):
        """Tab et ↓ : arrêtés une fois sur une valeur non prise, puis passent au champ suivant."""
        for key in (K.Key_Tab, K.Key_Down):
            b = self.box()
            other = QSpinBox(self.dlg)
            self.dlg.layout().insertWidget(1, other)
            QDialog.setTabOrder(b, other)
            other.show()
            self.type_(b, '1200')
            QTest.keyClick(b.lineEdit(), key)
            self.assertIs(self.dlg.focusWidget(), b)
            QTest.keyClick(b.lineEdit(), key)
            self.assertIs(self.dlg.focusWidget(), other)

    def test_pasted_numbers(self):
        """Collé, un nombre est lu avec tout séparateur et avec son unité ; sinon refusé, et dit : jamais un autre."""
        nb, thin = '\u00a0', '\u202f'
        whole = {'12': 12, ' 12\n': 12, '12 mm': 12, '1 000': 1000, f'1{nb}000': 1000, f'1{thin}000': 1000, '12,5': 7,
                 '12.5': 7, '-3': 7, '1200': 7, 'abc': 7, '1.000': 7}
        deci = {'12,5': 12.5, '12.5': 12.5, '12,5 mm': 12.5, '12.5mm': 12.5, '2 cm': 20, '1 000,25': 1000.25,
                '1.000,25': 1000.25, '1,000.25': 1000.25, '0,75"': 19.05, '\u22123': -3, '1200': 7, 'abc': 7}
        for loc in (FR, EN):
            for cls, table, suffix in ((QSpinBox, whole, ''), (QDoubleSpinBox, deci, ' mm')):
                for text, v in table.items():
                    if loc is EN and text == '1.000':
                        continue
                    with self.subTest(text=text, cls=cls.__name__, loc=loc.name()):
                        lo, hi = (0, 1000) if cls is QSpinBox else (-100, 1000.5)
                        b = self.box(cls, lo, hi, 7, suffix, loc=loc)
                        self.paste(b, text)
                        self.assertAlmostEqual(b.value(), v)
                        self.assertEqual(bool(self.said), v == 7, self.said)       # refusé : dit

    def test_pasted_piece_of_a_number(self):
        """Une partie du nombre remplacée ou complétée en collant : les chiffres tels quels, zéros de tête compris. Le
        juge : le texte assemblé à la main."""
        for cls, val, a, n, text in ((QDoubleSpinBox, 12.3, 3, 2, '05'), (QDoubleSpinBox, 12.3, 2, 3, ',75'),
                                     (QDoubleSpinBox, 12.3, 2, 3, '.75'), (QDoubleSpinBox, 12.3, 0, 2, '7'),
                                     (QSpinBox, 1, 1, 0, '000'), (QSpinBox, 1, 1, 0, '007'), (QSpinBox, 1, 0, 0, '25')):
            for loc in (FR, EN):
                b = self.box(cls, 0, 100000, val, loc=loc)
                le = b.lineEdit()
                whole = (le.text()[:a] + text + le.text()[a + n:]).replace(',', '.')
                le.setSelection(a, n) if n else le.setCursorPosition(a)
                app.clipboard().setText(text)
                QTest.keyClick(le, K.Key_V, CTRL)
                b.interpretText()
                self.assertAlmostEqual(b.value(), float(whole), msg=(val, text, loc.name()))

    def test_field_of_negative_numbers(self):
        """Un champ de -100 à -0,1 : « -0,5 » s'y tape."""
        b = self.box(QDoubleSpinBox, -100, -0.1, -7)
        self.type_(b, '-0,5')
        self.enter(b)
        self.assertEqual((self.dlg.result(), b.value()), (1, -0.5))

    def test_paste_in_the_context_menu(self):
        """« Coller » du clic droit : comme Ctrl+V."""
        b = self.box(QDoubleSpinBox)
        for text, v in (('12.5 mm', 12.5), ('1 000,00', 1000.0), ('abc', 1000.0)):
            app.clipboard().setText(text)
            b.selectAll()
            menu = b.lineEdit().createStandardContextMenu()
            menu.popup(b.mapToGlobal(b.rect().center()))
            next(a for a in menu.actions() if a.objectName() == 'edit-paste').trigger()
            menu.close()
            menu.deleteLater()
            b.interpretText()
            self.assertEqual(b.value(), v, text)
        self.assertIn('abc', self.said[-1])
        plain = QLineEdit(self.dlg)                                             # une ligne de texte : à Qt
        app.clipboard().setText('12.5 mm')
        menu = plain.createStandardContextMenu()
        menu.popup(plain.mapToGlobal(plain.rect().center()))
        next(a for a in menu.actions() if a.objectName() == 'edit-paste').trigger()
        menu.close()
        menu.deleteLater()
        self.assertEqual(plain.text(), '12.5 mm')

    def test_calculator_reads_its_own_proposal(self):
        """La touche = propose la valeur du champ : validée telle quelle, elle ne change rien, avec tout suffixe."""
        for suffix in ('', ' mm', ' %', ' €', '°', ' mm/min'):
            for cls in (QSpinBox, QDoubleSpinBox):
                b = self.box(cls, val=40, suffix=suffix)
                with mock.patch.object(QInputDialog, 'getItem', lambda *a, **k: (a[3][0], True)):
                    fields.calculate(b.lineEdit())
                self.assertEqual((b.value(), self.said), (40, []), suffix)
                fields.calculate(b.lineEdit(), f'50{suffix}')
                self.assertEqual((b.value(), self.said), (50, []), suffix)

    def test_calculator_result_out_of_range(self):
        """Le résultat gardé est celui du champ ; ce qui en est perdu est dit (10**12 levait une erreur)."""
        for expr, v in (('10^12', 1000), ('2000/3', 667), ('0-5', 0), ('7/2', 4), ('1500*2', 1000)):
            b = self.box()
            self.said.clear()
            fields.calculate(b.lineEdit(), expr)
            self.assertEqual(b.value(), v, expr)
            exact = eval(expr.replace('^', '**'))                               # noqa: S307 — les calculs d'au-dessus
            self.assertEqual(bool(self.said), abs(exact - v) > 0.01 * abs(exact), expr)
        b = self.box()
        fields.calculate(b.lineEdit(), '1/0')
        self.assertEqual((b.value(), self.said[-1]), (7, 'division par zéro'))

    def test_special_text_is_not_a_number(self):
        """« libre » (0) proposé et validé : rien de figé."""
        b = self.box(QDoubleSpinBox, val=0, suffix=' mm', special='libre 3 mm')
        with mock.patch.object(QInputDialog, 'getItem', lambda *a, **k: (a[3][0], True)):
            self.assertIsNone(fields.calculate(b.lineEdit()))
        self.assertEqual((b.value(), b.text()), (0, 'libre 3 mm'))


class Calculs(unittest.TestCase):
    def test_values_of_a_function(self):
        """Contre la même fonction de `math`, les valeurs données une à une."""
        fn = {'min': min, 'max': max, 'hypot': math.hypot}
        rnd = random.Random(5)
        for _ in range(300):
            name = rnd.choice(list(fn))
            vals = [round(rnd.uniform(0, 99), rnd.choice([0, 1, 2])) for _ in range(rnd.randint(2, 4))]
            texts = [f'{v:g}' for v in vals]
            fr = [t.replace('.', ',') for t in texts]
            shown = [f'{name}({"; ".join(fr)})', f'{name}({";".join(texts)})', f'{name}({", ".join(fr)})']
            if len(vals) == 2 and not any('.' in t for t in texts):
                shown.append(f'{name}({",".join(texts)})')                      # « hypot(3,4) » valait 3,4
            for t in shown:
                self.assertAlmostEqual(calc.evaluate(t), fn[name](*vals), 9, t)
        self.assertEqual(calc.evaluate('sqrt(2,25) + 1,5'), 3.0)                # une seule valeur : décimale
        self.assertEqual(calc.evaluate('2*(1,5+2)'), 7.0)
        self.assertEqual(calc.evaluate('min(2,5;3)'), 2.5)
        self.assertEqual(calc.evaluate('1 250,5*2'), 2501.0)

    def test_unreadable_is_said_in_french(self):
        for t in ('min(1,2,3)', 'min()', 'sqrt(-1)', 'asin(2)', '1/0', '10^1000', '(-8)^0,5', 'sqrt(2;3)', 'x+2',
                  '2(3)'):
            with self.assertRaises(ValueError) as cm:
                calc.evaluate(t)
            self.assertNotRegex(str(cm.exception), r'object|argument|division by|too large|math domain|expected|Call\(',
                                t)

    def test_curve_formulas(self):
        f = equation.compile_expr('hypot(3,4) + min(2,5) + 0*t')
        self.assertAlmostEqual(float(np.ravel(f(np.array([1.0])))[0]), 7.0)

    def test_written_numbers(self):
        """Tout nombre écrit à la française, à l'anglaise ou à la suisse, relu exactement."""
        rnd = random.Random(8)
        for _ in range(500):
            v = round(rnd.choice([1, -1]) * 10 ** rnd.uniform(-2, 7), 2)
            en = f'{v:,.2f}'
            for t in (en, f'{v:.2f}', en.replace(',', ' ').replace('.', ','), en.replace(',', '\u202f'),
                      en.translate(str.maketrans(',.', '.,')), f'{v:.2f}'.replace('.', ',').replace('-', '\u2212')):
                self.assertEqual(calc.plain_number(t), v, t)
        for t in ('', 'abc', '1,2,3', '12/05', '1 25', '12,5,3', '5 mm', '1.25,0.1', '--3'):
            self.assertIsNone(calc.plain_number(t), t)


class Tableaux(unittest.TestCase):
    def cell(self, table, row, col, text):
        """La cellule tapée au clavier, validée par Entrée ; son texte ensuite."""
        table.setCurrentCell(row, col)
        table.editItem(table.item(row, col))
        ed = next(e for e in table.viewport().findChildren(QLineEdit) if e.isVisible())
        ed.selectAll()
        QTest.keyClick(ed, K.Key_Delete)
        QTest.keyClicks(ed, text)
        QTest.keyClick(ed, K.Key_Return)
        app.processEvents()
        return table.item(row, col).text()

    def test_widths_of_the_tools(self):
        """Largeur d'un outil : « 0,25 mm » valait 0 (l'outil ne découpait plus rien), sans un mot."""
        from vectordrive.ui.layers import ToolsDialog
        dlg = ToolsDialog([Tool(0, '#000000', 'noir', 1.5)])
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        for text, v in (('0,25 mm', 0.25), ('0.3', 0.3), ('2 cm', 20), ('abc', 20), ('', 20), ('0', 0)):
            self.cell(dlg.table, 0, 3, text)
            self.assertAlmostEqual(dlg.tools()[0].width, v, msg=text)
        self.assertEqual(self.cell(dlg.table, 0, 1, 'conique 30'), 'conique 30')     # le nom : du texte

    def test_guides(self):
        from vectordrive.ui.guides_dialog import GuidesDialog
        dlg = GuidesDialog(guides=[('v', 10.0)])
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        self.assertEqual(self.cell(dlg.table, 0, 1, '12,5 mm').replace(',', '.'), '12.5')
        self.assertEqual(self.cell(dlg.table, 0, 1, 'gauche').replace(',', '.'), '12.5')

    def test_forced_points_of_the_wire(self):
        """Points forcés d'un programme U01 : une rangée au nombre illisible (« 0,5 mm ») était laissée de côté."""
        from vectordrive.cam import model
        from vectordrive.ui import u01_dialog
        dlg = u01_dialog.U01Dialog(None, {**u01_dialog.current(model.CamSetup()), 'forcages': [
            {'ligne': 12, 'u': 0.0, 'v': 0.0, 'x': 1.0, 'y': 2.0}]})
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        for col, text in ((1, '0,5 mm'), (2, '-0.25'), (4, '1 250,5'), (2, 'abc')):
            self.cell(dlg.table, 0, col, text)
        f, = dlg.values()['forcages']
        self.assertEqual((f['ligne'], f['u'], f['v'], f['x'], f['y']), (12, 0.5, -0.25, 1250.5, 2.0))
        for col in (4, 5):
            self.assertEqual(self.cell(dlg.table, 0, col, ''), '')                  # X Y vides : ceux du programme
        f, = dlg.values()['forcages']
        self.assertNotIn('x', f)


# --- 2. traits de plusieurs couleurs --------------------------------------------------------------------------------
class Couleurs(Case):
    HALVES = (((0, 0), (10, 0), (10, 10)), ((10, 10), (0, 10), (0, 0)))

    def reread(self, ext, *items):
        from vectordrive.ui.mainwin.files import after_read
        p = str(self.d / ('piece' + ext))
        registry.save_document(drawing(*items), p)
        doc = registry.open_document(p)
        if ext == '.dxf':
            after_read(doc, p, 0.01)
        got = sorted((doc.tools[s.tool].color, round(sum(c.length() for c in s.path.contours), 3),
                      sum(c.closed for c in s.path.contours)) for L in doc.layers for s in L.items)
        return got, ' '.join(doc.report)

    def test_iges_keeps_each_colour(self):
        """Un trait rouge au bout d'un trait noir : relu d'un IGES, il devenait noir (son outil ne l'usinait plus)."""
        red_black = [('#000000', 20.0, 0), ('#ff0000', 20.0, 0)]
        for ext in ('.dxf', '.igs'):
            got, said = self.reread(ext, line(*self.HALVES[0]), line(*self.HALVES[1], tool=1))
            self.assertEqual(got, red_black, ext)
            self.assertRegex(said, r'1 contour\(s\) de plusieurs couleurs', ext)       # pourquoi il reste ouvert
            got, said = self.reread(ext, line(*self.HALVES[0]), line(*self.HALVES[1]))
            self.assertEqual(got, [('#000000', 40.0, 1)], ext)                         # une couleur : fermé
            self.assertNotIn('plusieurs couleurs', said, ext)
            got, said = self.reread(ext, line(*self.HALVES[0]), line((10, 10), (20, 10), tool=1))
            self.assertEqual(got, [('#000000', 20.0, 0), ('#ff0000', 10.0, 0)], ext)
            self.assertNotIn('plusieurs couleurs', said, ext)                          # rien à fermer

    def test_the_command_says_why(self):
        """Raccorder sans sélection : « 0 raccord(s) » sans dire que les couleurs diffèrent, ni quoi faire."""
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        w.settings.setValue('raccord/liaison', 0.0)
        w.settings.setValue('raccord/separement', False)
        w.canvas.doc.layers[0].items = [line(*self.HALVES[0]), line(*self.HALVES[1], tool=1)]
        with mock.patch.object(w, '_ctrl_held', return_value=False):
            w.chain_dialog()
            said = w.statusBar().currentMessage()
            self.assertIn('0 raccord', said)
            self.assertIn('1 contour(s) de plusieurs couleurs', said)
            w.canvas.select(list(w.canvas.doc.layers[0].items))                        # le conseil, suivi
            w.chain_dialog()
        self.assertNotIn('couleurs', w.statusBar().currentMessage())
        (one,) = w.canvas.doc.layers[0].items
        self.assertTrue(one.path.contours[0].closed)
        w.modified = False

    def test_counting_changes_nothing(self):
        a, b, c = line((0, 0), (5, 0)), line((5, 0), (9, 0), tool=1), line((9, 0), (9, 5), tool=1, locked=True)
        d = drawing(a, b, c)
        self.assertEqual(chain.between_colours(d.layers), (1, 0))
        self.assertEqual(d.layers[0].items, [a, b, c])
        d.layers[0].locked = True
        self.assertEqual(chain.between_colours(d.layers), (0, 0))


# --- 3. lamage dans une plaque mince --------------------------------------------------------------------------------
class Lamage(unittest.TestCase):
    #: hauteur de tête d'une vis CHC (ISO 4762) : le diamètre du filetage
    def test_head_out_of_the_part(self):
        for key, over in (('plaque', {'margin': 15.0}), ('mors_doux', {}), ('bride_ronde', {'hole': 'lamage'})):
            for size, d in (('M6', 6.0), ('M8', 8.0), ('M12', 12.0)):
                for e in (4.0, 6.5, 9.0, 10.0, 12.5, 13.6, 25.0):
                    v = stepgen.values(key, size=size, thickness=e, **over)
                    body = stepgen.build(key, v)[0]                              # le lamage, mesuré sur la pièce faite
                    r = max(c.r for s in body.slabs for c in s.loops if hasattr(c, 'r') and c.r < 11)
                    deep = sum(s.z1 - s.z0 for s in body.slabs if any(getattr(c, 'r', 0) == r for c in s.loops))
                    self.assertAlmostEqual(stepgen.head_above(key, v), max(0.0, d - deep), 6, (key, size, e))
        for over in ({'hole': 'passage'}, {'hole': 'taraude'}, {'pattern': 'aucun'}):
            v = stepgen.values('plaque', size='M12', thickness=5.0, **over)
            self.assertEqual(stepgen.head_above('plaque', v), 0)
        self.assertEqual(stepgen.head_above('chc', stepgen.values('chc')), 0)

    def test_said_in_the_window(self):
        from vectordrive.ui.stepgen_dialog import StepGenDialog
        d = StepGenDialog(None, None, 'mors_doux', tempfile.mkdtemp())
        self.addCleanup(d.deleteLater)
        for size, e, mm in (('M12', 8.0, '5'), ('M8', 20.0, None)):
            w = d.widgets['size']
            w.setCurrentIndex(w.findData(size))
            d.widgets['thickness'].setValue(e)
            d.refresh()
            self.assertEqual(d.error, '')
            got = re.search(r'tête de la vis dépassera de (\S+) mm', d.info.text())
            self.assertEqual(got and got[1], mm)

    def test_said_by_the_assistant(self):
        """Son outil le rend dans sa réponse : il peut le dire à l'utilisateur."""
        from vectordrive.agent import tools as T
        for thick, warned in ((8.0, True), (25.0, False)):
            made = mock.Mock(_step_name=lambda name, proposed: proposed, _step_out=lambda *a: {})
            out = T.ToolSet.step_generate(made, {'key': 'mors_doux', 'values': {'size': 'M12', 'thickness': thick}})
            self.assertEqual('5 mm' in out.get('warning', ''), warned, out)


# --- 4. niveaux constants : le pied des parois sur un fond plat -----------------------------------------------------
class PiedDesParois(unittest.TestCase):
    """Des pavés aux fonds plats entre deux passes, jugés par shapely : le tour au pied de leurs parois, rien d'autre.
    Avant, la surépaisseur de l'ébauche y restait, sur toute la hauteur de la dernière passe."""

    def test_flats_between_two_passes(self):
        from tests.test_round1508 import NiveauxConstants
        j = NiveauxConstants()
        R, RES = j.RADIUS, j.RES
        for base, mid, slope_min, stock in ((-2.6, -1.35, 40.0, 0.0), (-3.045, -0.5, 0.0, 0.0),
                                            (-3.4, -1.7, 40.0, 0.2)):
            boxes = [(0, 0, 60, 40, base), (5, 5, 22, 35, 0.0), (34, 5, 55, 35, 0.0), (5, 5, 55, 15, mid)]
            got = j.passes(boxes, slope_min, stock=stock)
            flats = {round(z + stock, 6) for z in (-5.0, base, mid)}
            self.assertEqual(sorted(got), sorted({-4.0, -3.0, -2.0, -1.0} | flats))
            for flat in (base, mid):
                path = got[round(flat + stock, 6)]
                floor = shapely.union_all([shapely.box(*b[:4]) for b in boxes if b[4] == flat])
                solid = shapely.union_all([shapely.box(*b[:4]) for b in boxes if b[4] > flat])
                around = solid.buffer(R + stock, quad_segs=32).boundary
                foot = around.intersection(floor.buffer(-RES))
                near = foot.intersection(path.buffer(3 * RES)).length
                self.assertGreater(near / foot.length, 0.98, (flat, stock))
                self.assertLess(path.difference(around.buffer(3 * RES)).length, 0.5, (flat, stock))
                self.assertGreater(path.distance(solid), R + stock - RES, (flat, stock))

    def test_no_lap_without_a_wall(self):
        """Un plat d'où rien ne monte (le dessus d'un bossage) : pas de passe pour lui, même loin d'autres parois."""
        from tests.test_round1508 import NiveauxConstants
        got = NiveauxConstants().passes([(0, 0, 60, 40, -4.0), (5, 10, 25, 30, -1.5), (40, 10, 55, 30, 0.0)])
        self.assertEqual(sorted(got), [-5.0, -4.0, -3.0, -2.0, -1.0])


# --- 5. fichiers ----------------------------------------------------------------------------------------------------
class Held:
    """`path` ouvert par un autre programme : lisible, ni remplaçable ni effaçable (`share` 1), ou rien du tout (0)."""

    def __init__(self, path, share):
        k = self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.CreateFileW.restype = ctypes.c_void_p
        k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                  ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        self.h = k.CreateFileW(str(path), 0x80000000, share, None, 3, 0, None)
        assert self.h not in (None, ctypes.c_void_p(-1).value), ctypes.get_last_error()

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.k.CloseHandle(self.h)


class Fichiers(Case):
    def test_damaged_tool_library_is_said(self):
        """« Mes outils » vidé ou coupé : « Expecting value: line 1 column 1 (char 0) »."""
        p = self.d / 'tools.json'
        for blob in (b'', b'\0' * 64, b'{"outils": [', b'\xff\xfe\x00'):
            p.write_bytes(blob)
            with self.assertRaises(toollib.ToolLibError) as cm:                  # un catalogue
                toollib.load(p)
            self.assertRegex(str(cm.exception), 'vide ou abîmé')
            self.assertNotIn('Bibliothèque', str(cm.exception))
            with mock.patch.object(toollib, 'default_path', return_value=p), \
                    self.assertRaises(toollib.ToolLibError) as cm:              # les siens : quoi faire
                toollib.load(p)
            self.assertRegex(str(cm.exception), 'vide ou abîmé.*Bibliothèque d’outils')
            self.assertEqual(p.read_bytes(), blob)

    def test_installer_instead_of_the_archive(self):
        """Donné à la mise à jour de l'application portable : dit, rien de lancé, rien de changé, rien qui traîne."""
        target, tmp = self.d / 'app', self.d / 'tmp'
        target.mkdir()
        tmp.mkdir()
        exe, other = self.d / 'VectorDrive-9.9.9-setup.exe', self.d / 'photos.zip'
        exe.write_bytes(b'MZ' + bytes(500))
        with zipfile.ZipFile(other, 'w') as z:
            z.writestr('a.txt', 'a')
        with mock.patch.object(tempfile, 'tempdir', str(tmp)), \
                mock.patch.object(portable.subprocess, 'Popen', side_effect=AssertionError('lancé')):
            for f in (exe, other):
                with self.assertRaises(ValueError) as cm:
                    portable.launch_portable_update(f, pid=1, target=target)
                self.assertIn(f.name, str(cm.exception))
        self.assertEqual((list(target.iterdir()), list(tmp.iterdir())), ([], []))

    def test_infinity_in_the_credits(self):
        """« Infinity » dans le compte de l'assistant d'un .vdz : la conversation s'arrêtait (OverflowError)."""
        inf = float('inf')
        for bad in ({'entree': inf, 'sortie': 5}, {'cout': inf, 'sortie': 5}, {'cout': float('nan'), 'sortie': 5},
                    {'sortie': 5, 'par_modele': {'x': {'tours': inf}}}):
            got = credits.add(bad, 'anthropic', 'inconnu', {'in': 10, 'out': 2}, {})
            self.assertEqual((got['entree'], got['sortie'], got['cout']), (10, 7, 0.0), bad)

    @unittest.skipUnless(WINDOWS, 'partage de fichiers de Windows')
    def test_stale_companion_left_behind(self):
        """Plus rien à garder à côté, et l'ancien compagnon tenu par un autre programme : il restait là, relu à
        l'ouverture suivante, sans un mot (ou l'enregistrement était dit raté)."""
        d = drawing(line((0, 0), (10, 0)))
        d.extra['notes_vd'] = {'a': 1}
        p = self.d / 'piece.vnd'
        registry.save_document(d, str(p))
        cp, _why = companion.sync(d, str(p))
        self.assertTrue(cp.is_file())
        d.extra.pop('notes_vd')
        for share in (0, 1):
            with Held(cp, share):
                got, why = companion.sync(d, str(p), mode='jamais')
            self.assertIsNone(got)
            self.assertIn('piece.vdz', ' '.join(why), share)
            self.assertTrue(cp.is_file())
        self.assertEqual(companion.sync(d, str(p), mode='jamais'), (None, []))
        self.assertFalse(cp.exists())

    def test_part_alone_never_over_the_original(self):
        """« Enregistrer la vis », « la pièce posée » : le STEP d'origine choisi à la main était remplacé."""
        from tests.test_round676 import hole_face, part
        from tests.test_round681 import plate
        from vectordrive.ui.part_hole_dialog import PartHoleDialog
        from vectordrive.ui.screw_dialog import ScrewDialog
        from vectordrive.core import brep as B
        p = str(self.d / 'plaque.step')
        for cls, r in ((ScrewDialog, stepgen.CLEARANCE['M6'] / 2), (PartHoleDialog, 3.0)):
            if cls is ScrewDialog:
                B.write(p, stepgen.build('plaque', stepgen.values('plaque', hole='passage')), 'plaque')
            else:
                plate(p)
            blob = pathlib.Path(p).read_bytes()
            _T, _fo, infos = part(p)
            d = cls(None, p, hole_face(infos, r))
            self.addCleanup(d.deleteLater)
            self.assertTrue(d.bodies())
            for name in (p, str(self.d / '.' / 'PLAQUE.step') if WINDOWS else p):
                self.assertIsNone(d.save(name), cls.__name__)
                self.assertEqual(pathlib.Path(p).read_bytes(), blob, cls.__name__)
                self.assertIn('fichier source', d.hole.text())
            out = str(self.d / f'{cls.__name__}.step')
            self.assertEqual(d.save(out), out)


# --- 6. Vérifier le dessin, cases pliées ----------------------------------------------------------------------------
class Verifier(unittest.TestCase):
    def test_locked_duplicates(self):
        """Un double verrouillé : signalé comme corrigeable, « Corriger » n'y faisait rien. Ce qui est dit corrigeable
        l'est : après Corriger, il n'en reste pas."""
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        rnd = random.Random(3)
        for k in range(25):
            items = [square(locked=rnd.random() < .4) for _ in range(rnd.randint(2, 4))]
            if k % 5 == 0:
                items.append(Group(children=[square()]))
            free = sum(not it.locked for it in items)
            doc = drawing(*items)
            got = {i.code: i for i in check.check(doc)}
            fix, stuck = got.get('doublon'), got.get('doublon_verrou')
            self.assertEqual(fix.count if fix else 0, max(0, free - 1), k)
            self.assertEqual((fix.count if fix else 0) + (stuck.count if stuck else 0), len(items) - 1, k)
            self.assertFalse(stuck and stuck.fixable)
            self.assertTrue(all(i.items for i in got.values() if i.count and i.code.startswith('doublon')))
            w.canvas.doc.layers[0].items = list(items)
            w.canvas.selection = []
            w.dedupe_report(whole=True, choice='delete')
            self.assertNotIn('doublon', {i.code for i in check.check(w.canvas.doc)}, k)
            self.assertEqual(sum(it.locked for it in w.canvas.doc.layers[0].items), len(items) - free)
        w.modified = False


class Cases(Case):
    def board(self):
        st = QSettings(str(self.d / 'cases.ini'), QSettings.Format.IniFormat)
        self.edits, boxes = {}, {}
        for name in ('A', 'B', 'C'):
            g = boxes[name] = QGroupBox(name)
            self.edits[name] = QLineEdit(g)
            QVBoxLayout(g).addWidget(self.edits[name])
        b = tiles.TileBoard(boxes, st, 'essai', 1)
        self.addCleanup(b.deleteLater)
        b.show()
        return b

    def test_open_for_a_moment_stays_folded(self):
        """Pliée, dépliée le temps d'y taper : plier une autre case l'enregistrait dépliée."""
        b = self.board()
        b.toggle('A')
        b._focus_moved(None, self.edits['A'])                                    # Tab entre dans la case pliée
        self.assertNotIn('A', b.folded)
        b.toggle('B')
        self.assertEqual(self.board().folded, {'A', 'B'})

    def test_opened_for_good(self):
        """Dépliée d'un clic, toutes dépliées, disposition d'origine : retenu tel quel."""
        b = self.board()
        b.toggle('A')
        b._focus_moved(None, self.edits['A'])
        b.toggle('A')
        b.toggle('A')                                                           # pliée puis dépliée à la main
        b.toggle('B')
        self.assertEqual(self.board().folded, {'B'})
        b._focus_moved(None, self.edits['B'])
        b.fold_all(False)
        self.assertEqual(self.board().folded, set())
        b.fold_all(True)
        b._focus_moved(None, self.edits['C'])
        b.reset()
        b.toggle('A')
        self.assertEqual(self.board().folded, {'A'})


class Fenetre(Case):
    @unittest.skipUnless(WINDOWS, 'partage de fichiers de Windows')
    def test_stale_companion_is_said_when_saving(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        w.settings.setValue('vnd/compagnon', 'toujours')
        self.addCleanup(w.settings.remove, 'vnd/compagnon')
        w.canvas.doc.layers[0].items = [line((0, 0), (10, 0))]
        p = str(self.d / 'piece.vnd')
        self.assertTrue(w._write(p))
        w.settings.setValue('vnd/compagnon', 'jamais')
        with Held(self.d / 'piece.vdz', 1), \
                mock.patch.object(QMessageBox, 'critical', side_effect=AssertionError('dit raté')):
            self.assertTrue(w._write(p))
        self.assertIn('piece.vdz, resté à côté', w.statusBar().currentMessage())
        w.modified = False


if __name__ == '__main__':
    unittest.main()
