"""Round « rbatlibre » (demande du 19/12 : « pouvoir travailler dans un autre onglet pendant que le BAT est ouvert »).
Le BAT appartient à l'onglet de son dessin : masqué avec lui, rendu tel quel ; son dessin ne change pas ; sa suite (PDF,
impression, mail) se fait dans son onglet, même si un autre est affiché ; fermer avec un BAT commencé le demande.

Aucune fenêtre n'est attendue ici : le BAT ne l'est plus, les autres sont remplacées."""
import contextlib
import json
import os
import pathlib
import shutil
import tempfile
import time
import types
import unittest
from unittest import mock

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rbatlibre.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog, QLabel,  # noqa: E402
                               QWidget)

app = QApplication.instance() or QApplication([])

from vectordrive import portable  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.io import proof  # noqa: E402

OK = QDialog.DialogCode.Accepted


def square(x, y, side=10):
    return Shape(path=geom.Path([geom.rect(x, y, side, side)]), tool=1)


def spin(seconds=0.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.batdialog import BatDialog
        from vectordrive.ui.main_window import MainWindow
        stop = mock.patch.object(BatDialog, 'exec', side_effect=AssertionError('avant : le BAT arrête tout'))
        stop.start()
        self.addCleanup(stop.stop)
        self.w = w = MainWindow()
        self.addCleanup(self.clean)
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        w.settings.setValue('bat/after_pdf', 'rien')
        self.addCleanup(w.settings.remove, 'bat/after_pdf')
        if not w.docs:
            w.new_document()
        self.a, self.a1 = self.drawing(20)
        w.new_document()
        self.b, self.b1 = self.drawing(40)
        self.asked = []

    def drawing(self, side):
        w = self.w
        it = square(5, 5, side)
        w.canvas.doc.add(it)
        w.canvas.doc.add(square(60, 5, 10))
        w.canvas.invalidate()
        w.canvas.select([it])
        w.modified = True
        return w.docs[w.doc_index], it

    def clean(self):
        w = self.w
        for t in w.docs:
            if getattr(t, 'bat', None) is not None:
                w._bat_drop(t)
            t.modified = False
        w.modified = False
        w.close()
        w.deleteLater()
        app.processEvents()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def go(self, tab):
        self.w.switch_tab(next(i for i, t in enumerate(self.w.docs) if t is tab))

    def open(self, tab, item, **texts):
        """Le BAT de `item` ouvert dans l'onglet `tab`, `texts` saisis."""
        self.go(tab)
        self.w.canvas.select([item])
        self.w.export_proof()
        self.assertIsNotNone(tab.bat)
        for k, v in texts.items():
            tab.bat.edits[k].setText(v)
        return tab.bat

    def answer(self, *answers):
        """Les réponses à « Fermer sans le BAT ? », dans l'ordre (vrai : fermer)."""
        left = list(answers)

        def ask(_w, text):
            self.asked.append(text)
            return left.pop(0)
        p = mock.patch.object(type(self.w), '_ask_bat', ask)
        p.start()
        self.addCleanup(p.stop)


class OneBatPerTab(Base):

    def test_two_tabs_two_bats(self):
        """Chacun le sien ; l'autre onglet affiché, il est masqué ; revenu, il est tel quel, même en pleine saisie."""
        w = self.w
        bat_a = self.open(self.a, self.a1, client='Client A')
        self.assertTrue(bat_a.isVisible())
        self.assertFalse(bat_a.isModal())
        self.assertIsNone(QApplication.activeModalWidget())
        bat_a.move(QPoint(37, 41))
        bat_a.edits['designation'].setText('une saisie en cours')
        bat_a.edits['designation'].setFocus()
        at = bat_a.pos()
        bat_b = self.open(self.b, self.b1, client='Client B')
        self.assertIsNot(bat_a, bat_b)
        self.assertFalse(bat_a.isVisible(), 'il flotte sur le travail de l’autre onglet')
        self.assertTrue(bat_b.isVisible())
        self.assertIs(bat_b.doc, self.b.doc)
        labels = [w.doc_bar.tabs.tabText(i) for i in range(2)]
        self.assertTrue(all('BAT · ' in x for x in labels), labels)
        w.canvas.select([])
        self.go(self.a)
        self.assertTrue(bat_a.isVisible())
        self.assertFalse(bat_b.isVisible())
        self.assertEqual((bat_a.edits['client'].text(), bat_a.edits['designation'].text()),
                         ('Client A', 'une saisie en cours'))
        self.assertEqual(bat_a.pos(), at)
        self.assertIs(bat_a.focusWidget(), bat_a.edits['designation'])
        self.assertEqual(w.canvas.selection, [self.a1], 'la sélection que montre le BAT, à l’écran aussi')
        w.export_proof()                                                    # déjà ouvert : pas un second
        self.assertIs(self.a.bat, bat_a)
        bat_a.reject()
        self.assertIsNone(self.a.bat)
        self.assertNotIn('BAT · ', w.doc_bar.tabs.tabText(0))
        self.assertIs(self.b.bat, bat_b)

    def test_work_elsewhere(self):
        """Un BAT ouvert : ailleurs on dessine, on annule, on calcule, on crée un onglet ; son dessin reste."""
        from vectordrive.ui import progress
        w = self.w
        bat = self.open(self.a, self.a1, client='Client A')
        self.go(self.b)
        self.assertFalse(w.tab_locked())
        self.assertTrue(w.ribbon.widget(0).isEnabled())
        w.canvas.select([self.b1])
        w.A['rot90'].trigger()
        self.assertEqual(len(w._undo), 1, 'une commande, dans l’autre onglet')
        w.A['undo'].trigger()
        seen = []

        def work():
            time.sleep(0.1)
            return 42
        self.assertEqual(progress.run(w, 'Calcul', work), 42)
        seen.append(bat.isVisible())
        w.new_document()
        self.assertEqual(len(w.docs), 3)
        seen.append(bat.isVisible())
        self.assertEqual(seen, [False, False])
        self.go(self.a)
        self.assertTrue(bat.isVisible())
        self.assertEqual(bat.edits['client'].text(), 'Client A')
        self.assertIs(bat.doc, w.canvas.doc)

    def test_embedded_program_hides_it(self):
        w = self.w
        bat = self.open(self.a, self.a1)
        w.add_workspace('Autre logiciel', QLabel('x'))
        self.assertFalse(bat.isVisible())
        w._bat_banner.show_bat.click()
        self.assertTrue(bat.isVisible())
        self.assertEqual(w.workspaces.currentIndex(), 0)

    def test_other_tabs_from_the_bat(self):
        """Le BAT couvre la barre des onglets d'un petit écran : son bouton y mène, et Ctrl+F6."""
        bat = self.open(self.a, self.a1)
        menu = bat.tabs_btn.menu()
        menu.aboutToShow.emit()
        acts = [x for x in menu.actions() if not x.isSeparator()]
        self.assertEqual(len(acts), 3, [x.text() for x in acts])            # l'autre dessin, nouveau, ouvrir
        acts[0].trigger()
        self.assertIs(self.w.docs[self.w.doc_index], self.b)
        self.go(self.a)
        app.setActiveWindow(bat)
        QTest.keyClick(bat, Qt.Key.Key_F6, Qt.KeyboardModifier.ControlModifier)
        self.assertIs(self.w.docs[self.w.doc_index], self.b)


class Protected(Base):

    def test_its_drawing_does_not_change(self):
        w = self.w
        bat = self.open(self.a, self.a1)
        before = [id(x) for x in w.canvas.doc.iter_items()]
        for key in ('delete', 'rot90', 'undo', 'paste', 'reverse'):
            w.A[key].trigger()
        self.assertIn('BAT de ce dessin est ouvert', w.statusBar().currentMessage())
        w.show()
        QTest.mouseClick(w.canvas, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
        self.assertEqual(w.canvas.selection, [self.a1], 'un clic sur le dessin ne change pas la sélection du BAT')
        self.assertEqual([id(x) for x in w.canvas.doc.iter_items()], before)
        self.assertFalse(w.ribbon.widget(0).isEnabled())
        self.assertFalse(w._bat_banner.isHidden())
        self.assertTrue(w._agent_banner.isHidden())
        with mock.patch.object(w, 'save') as save:                          # enregistrer ne change pas le dessin
            act = w.A['save']
            self.assertFalse(w._lock_refuses(act))
            save.assert_not_called()
        bat.reject()
        self.assertTrue(w.ribbon.widget(0).isEnabled())
        self.assertTrue(w._bat_banner.isHidden())
        w.A['rot90'].trigger()
        self.assertEqual(len(w._undo), 1)

    def test_from_a_protected_tab_to_another(self):
        """D'un dessin protégé à un autre : rien ne reste grisé à la fin."""
        w = self.w
        a, b = self.open(self.a, self.a1), self.open(self.b, self.b1)
        self.go(self.a)
        a.reject()
        self.assertTrue(w.ribbon.widget(0).isEnabled())
        self.go(self.b)
        self.assertFalse(w.ribbon.widget(0).isEnabled())
        b.reject()
        self.assertTrue(w.ribbon.widget(0).isEnabled())

    def test_neither_reloaded_nor_replaced(self):
        """Ni relu du disque, ni remplacé par un dessin ouvert, ni complété par le brouillon d'un mail."""
        from vectordrive.core.document import Document
        from vectordrive.io import native
        w = self.w
        self.go(self.a)
        path = self.dir / 'a.vdz'
        native.write(w.canvas.doc, path)
        w.path, w.modified = str(path), False
        self.open(self.a, self.a1)
        doc = w.canvas.doc
        self.assertFalse(w.reload_tab(confirm=False))
        i = w._open_in_tab(Document(), str(path), at=0)
        self.assertEqual((i, len(w.docs)), (2, 3), 'relu à côté, pas sous le BAT')
        self.assertIs(self.a.doc, doc)
        w.new_document()                                                    # un dessin vide, son BAT ouvert
        empty = w.docs[w.doc_index]
        w.export_proof()
        w.new_document()
        self.assertTrue(any(t is empty for t in w.docs))
        self.go(empty)
        from vectordrive.ui import mail_bat_dialog as MB
        req = types.SimpleNamespace(path='', name='m.eml')
        with mock.patch.object(w, 'new_document', side_effect=RuntimeError('nouvel onglet')):
            with self.assertRaisesRegex(RuntimeError, 'nouvel onglet'):
                MB.apply_draft(w, req, {'nouvel_onglet': False})

    def test_a_change_that_slips_through_is_shown(self):
        """Filet : Défaire remplace tous les objets ; l'aperçu se refait sur ceux d'aujourd'hui."""
        w = self.w
        self.go(self.a)
        w.push_undo('essai')
        bat = self.open(self.a, self.a1)
        w.undo()                                                            # appelé par du code, pas par la commande
        self.assertTrue(bat._timer.isActive())
        here = {id(x) for x in w.canvas.doc.iter_items()}
        self.assertEqual(len(bat.items), 1)
        self.assertIn(id(bat.items[0]), here, 'un objet du dessin de maintenant')


    def test_windows_left_open(self):
        """Vérifier le dessin, Réglages FAO, Images, Liste des caractères, bibliothèque : déjà ouvertes, elles
        changeaient encore le dessin. Leur contenu est grisé devant lui, rendu avec lui ; ailleurs elles servent."""
        from vectordrive.ui.cam_settings_window import CamSettingsWindow
        w = self.w
        w.show()
        w.check_drawing()
        cam = CamSettingsWindow(w.cam_panel)
        cam.show()
        self.addCleanup(cam.close)
        wins = [w._check_dlg, cam, w.image_window(), w.char_map_dialog(), w.library_window()]
        for x in wins:
            self.addCleanup(x.close)

        def usable():
            return [any(c.isEnabled() for c in x.children() if isinstance(c, QWidget) and not c.isHidden())
                    for x in wins]
        self.assertEqual(usable(), [True] * 5)
        a = self.open(self.a, self.a1)
        self.assertEqual(usable(), [False] * 5)
        self.assertTrue(all(x.isEnabled() for x in wins), 'elles se ferment encore')
        self.assertTrue(a.isEnabled() and a.edits['client'].isEnabled())
        self.go(self.b)
        self.assertEqual(usable(), [True] * 5)
        self.go(self.a)
        self.assertEqual(usable(), [False] * 5)
        a.reject()
        self.assertEqual(usable(), [True] * 5)

    def test_refused_at_the_root(self):
        """Ce qui passerait à côté des commandes : pas d'annulation refusé avant de commencer, réglage FAO non gardé."""
        from vectordrive import journal
        w = self.w
        self.open(self.a, self.a1)
        steps, fao = len(w._undo), w.canvas.doc.extra.get('fao')
        with self.assertRaises(RuntimeError) as got:
            w.push_undo('essai')
        self.assertEqual(len(w._undo), steps)
        self.assertIn('BAT de ce dessin est ouvert', w.statusBar().currentMessage())
        with mock.patch.object(journal, 'record') as rec:                   # déjà dit : pas une erreur au journal
            journal._hook(type(got.exception), got.exception, None)
        rec.assert_not_called()
        s = w.cam_panel.setup()
        s.name = 'changé'
        w.cam_panel.save(s)
        self.assertEqual(w.canvas.doc.extra.get('fao'), fao)
        self.go(self.b)
        w.push_undo('essai')
        w.cam_panel.save(w.cam_panel.setup())
        self.a.bat.reject()

    def test_lost_object_blocks_the_proof(self):
        """Un objet du BAT n'est plus dans le dessin : dit, rien ne s'écrit, jamais tout le dessin à la place."""
        from PySide6.QtWidgets import QDialogButtonBox
        w = self.w
        self.go(self.a)
        bat = self.open(self.a, self.a1)
        layer = next(x for x in w.canvas.doc.layers if self.a1 in x.items)
        layer.items.remove(self.a1)
        w._on_doc_changed()
        ok = bat.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.assertFalse(ok.isEnabled() or bat.print_btn.isEnabled())
        self.assertFalse(bat.lost_note.isHidden())
        self.assertEqual(bat.items, [self.a1])
        with mock.patch.object(type(w), '_proof_ready') as ready:
            bat.accept()
            ready.assert_not_called()
            self.assertIs(self.a.bat, bat)
            layer.items.append(self.a1)                                     # rendu : le BAT aussi
            w._on_doc_changed()
            self.assertTrue(ok.isEnabled() and bat.lost_note.isHidden())

    def test_embedded_program_in_front(self):
        """Demandé devant un logiciel encastré : le BAT se montre, avec son dessin."""
        w = self.w
        self.go(self.a)
        w.canvas.select([self.a1])
        w.add_workspace('Autre logiciel', QLabel('x'))
        self.assertGreater(w.workspaces.currentIndex(), 0)
        w.export_proof()
        self.assertTrue(self.a.bat.isVisible())
        self.assertEqual(w.workspaces.currentIndex(), 0)

    def test_copy_stays_possible(self):
        w = self.w
        self.open(self.a, self.a1)
        self.assertFalse(w._lock_refuses(w.A['copy']))
        self.assertTrue(w._lock_refuses(w.A['cut']))

    def width_field(self):
        """Le champ « Largeur » du panneau des dimensions, affiché, avec le focus."""
        w = self.w
        w.show()
        w.activateWindow()
        p = w.dims
        while p is not None and p is not w:
            p.show()
            p = p.parentWidget()
        sb = w.dims.fields['w']
        sb.setFocus()
        spin()
        self.assertIs(QApplication.focusWidget().window(), sb.window())
        sb.lineEdit().selectAll()
        QTest.keyClicks(sb.lineEdit(), '30')
        return sb

    def test_field_being_typed_is_in_the_proof(self):
        """Une cote tapée, puis « BAT » dans le ruban, qui ne prend pas le focus : elle est dans le dessin du BAT."""
        w = self.w
        self.go(self.a)
        w.canvas.select([self.a1])
        self.width_field()
        w.A['proof'].trigger()
        spin()
        bb = self.a.bat.items[0].bbox()
        self.assertAlmostEqual(bb[2] - bb[0], 30, 3)
        self.assertFalse(self.a.bat.buttons.button(QDialogButtonBox.StandardButton.Ok).isHidden())

    def test_refused_dimension_is_read_again(self):
        """Refusée, la cote tapée ne reste pas affichée : le panneau dit celle du dessin."""
        w = self.w
        self.open(self.a, self.a1)
        sb = w.dims.fields['w']
        w.dims.refresh()
        self.assertAlmostEqual(sb.value(), 20, 3)
        sb.setValue(30)
        with self.assertRaises(RuntimeError):
            w.dims.apply()
        spin()
        self.assertAlmostEqual(sb.value(), 20, 3)
        bb = self.a1.bbox()
        self.assertAlmostEqual(bb[2] - bb[0], 20, 3)

    def test_digit_shortcuts_are_the_bats(self):
        """Ctrl+chiffre tapé dans le BAT : pas une commande du dessin."""
        from PySide6.QtGui import QKeyEvent
        w = self.w
        bat = self.open(self.a, self.a1)
        act = mock.Mock()
        ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Ampersand.value, Qt.KeyboardModifier.ControlModifier,
                       2, 0x31, 0, '&')
        seq = next(a for a in w.A.values() if a.isEnabled())
        seq.setShortcut('Ctrl+1')
        with mock.patch.object(QApplication, 'activeWindow', return_value=w), \
                mock.patch('vectordrive.ui.main_window.QTimer.singleShot', act):
            if not w._digit_row(ev):
                self.skipTest('touches virtuelles de Windows')
        ev.ignore()
        with mock.patch.object(QApplication, 'activeWindow', return_value=bat), \
                mock.patch('vectordrive.ui.main_window.QTimer.singleShot', act):
            self.assertFalse(w._digit_row(ev))


class OwnQuote(Base):
    """Les réglages du devis sont ceux du poste : chaque BAT garde les siens."""

    KEY = 'devis/reglages'

    def setUp(self):
        super().setUp()
        from vectordrive.plugins import REGISTRY
        w, self.shown = self.w, []

        def price(objs):
            self.shown.append(str(portable.settings().value(self.KEY)))
            return self.shown[-1] + ' €'
        self.quoted = []

        def quote(doc, eng, info):
            self.quoted.append(str(portable.settings().value(self.KEY)))
            return {'lignes': [{'designation': 'x', 'quantite': 1, 'total': float(self.quoted[-1])}]}
        for name, val in (('bat_prices', [price]), ('bat_pages', []), ('quotes', [quote]),
                          ('quote_ready', {quote: lambda: True}), ('quote_pages', [])):
            p = mock.patch.object(REGISTRY, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.post(10)
        for k in (self.KEY, 'bat/quote_page'):
            self.addCleanup(w.settings.remove, k)

    def post(self, v):
        self.w.settings.setValue(self.KEY, v)
        self.w.settings.sync()

    def poste(self):
        return str(portable.settings().value(self.KEY))

    def written(self, bat):
        """(prix, prix du devis) du PDF écrit en validant `bat`."""
        self.shown.clear()
        self.quoted.clear()
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.dir / 'x.pdf'), '')):
            bat.accept()
        self.assertTrue((self.dir / 'x.pdf').exists())
        return set(self.shown), set(self.quoted)

    def test_a_quote_made_elsewhere_does_not_change_this_one(self):
        bat = self.open(self.a, self.a1)
        bat.checks['prices'].setChecked(True)
        bat.checks['quote_page'].setChecked(True)
        self.go(self.b)
        self.post(500)                                                      # le devis de l'autre onglet
        self.shown.clear()
        self.go(self.a)
        spin(0.6)
        self.assertEqual(set(self.shown), {'10'}, 'l’aperçu, refait au retour')
        self.go(self.b)
        self.assertEqual(self.written(bat), ({'10'}, {'10'}))
        self.assertEqual(self.poste(), '500', 'le devis du poste reste celui de l’autre')
        b = self.open(self.b, self.b1)                                      # un BAT ouvert après : celui du poste
        b.checks['quote_page'].setChecked(True)
        self.assertEqual(self.written(b)[1], {'500'})

    def test_preview_of_a_big_drawing(self):
        """Aperçu calculé dans son fil : le même devis."""
        from vectordrive.ui import batdialog
        with mock.patch.object(batdialog, 'ASYNC_ITEMS', 0):
            bat = self.open(self.a, self.a1)
            bat.checks['prices'].setChecked(True)
            self.post(500)
            spin(0.3)
            self.shown.clear()
            bat.refresh()
            spin(0.5)
            self.assertEqual(set(self.shown), {'10'})

    def test_changed_from_this_bat(self):
        """La fenêtre du devis ouverte depuis le BAT montre son devis, et ce qu'elle change y reste."""
        from vectordrive.io import quote_page as QP
        seen = []

        def layout(win, dlg, eng, exec_dialog):
            seen.append(str(win.settings.value(self.KEY)))
            win.settings.setValue(self.KEY, 20)
            return object()
        page = {'name': 'Offres', 'chosen': lambda: True, 'choose': lambda on: None, 'note': None, 'layout': layout,
                'prepare': None}
        with mock.patch.object(QP, 'page_choices', return_value=[page]):
            bat = self.open(self.a, self.a1)
            bat.checks['prices'].setChecked(True)
            bat.checks['quote_page'].setChecked(True)
            real = self.w.settings
            self.post(500)
            bat.quote_layout()
            self.assertIs(self.w.settings, real)
            self.assertEqual((seen, self.poste()), (['10'], '500'), 'rien n’est écrit sur le poste')
            self.post(700)
            self.assertEqual(self.written(bat), ({'20'}, {'20'}))

    # --- rien n'est écrit sur le poste ---
    def octets(self):
        """Les lignes du fichier des réglages où sont les tarifs du devis, telles quelles ; de la mise en page, ses
        seuls champs qui comptent dans un prix."""
        from vectordrive.io import quote_hold as H, quote_page as QP
        s = self.w.settings
        s.sync()
        out, group = [], b''
        for line in pathlib.Path(s.fileName()).read_bytes().splitlines():
            if line.startswith(b'['):
                group = line
            elif group.startswith(b'[devis') and not line.startswith(b'mise_en_page'):
                out.append((group, line))
        page = json.loads(s.value(QP.LAYOUT_KEY) or '{}')
        return out, {k: v for k, v in page.items() if k not in H.PAGE_OPTIONS}

    def test_nothing_written_whatever_is_done(self):
        """Au hasard : n'importe quelle suite d'actions dans un BAT, jusqu'au PDF, sans « Garder » : les tarifs du
        poste sont les mêmes à l'octet."""
        import random
        from vectordrive.io import blackbox, quote_page as QP
        from vectordrive.ui.quote_page_dialog import QuotePageDialog
        w = self.w
        for k in (QP.LAYOUT_KEY, QP.TEMPLATES_KEY, 'devis/reglages2', 'devis/simple'):
            self.addCleanup(w.settings.remove, k)
        w.settings.setValue(QP.LAYOUT_KEY, json.dumps(dict(QP.QuoteLayout().to_dict(), tva=19.9999, title='Poste')))
        w.settings.setValue(QP.TEMPLATES_KEY, json.dumps({'T': {'title': 'Poste'}}))
        w.settings.setValue('devis/reglages2', json.dumps({'prep': 40.005, 'outils': [{'name': 'a', 'tip': 0.125}]}))
        w.settings.setValue('devis/simple', 'A')
        for seed in range(4):
            rnd = random.Random(seed)
            bat = self.open(self.a, self.a1)
            bat.checks['quote_page'].setChecked(True)
            before = self.octets()
            self.assertTrue(any(b'reglages2' in line for _g, line in before[0]))
            self.assertEqual(set(before[1]), {'tva', 'show_tva', 'discount', 'delays', 'decimals', 'currency'})

            def window():
                d = bat.quote_layout(exec_dialog=False)
                self.assertIsInstance(d, QuotePageDialog)
                d.title.setText(f'Titre {rnd.random()}')
                d.tva.setValue(rnd.uniform(0, 30))
                rnd.choice([lambda: d.save_template(rnd.choice('TU')), lambda: d.load_template('T'), d.refresh,
                            lambda: d.delete_template('T', ask=lambda _q: True)])()
                rnd.choice([d.accept, d.reject])()
                d.deleteLater()

            def grouped():
                st = portable.settings()
                st.beginGroup('devis')
                st.setValue('simple', 'C')
                st.remove('')
                st.endGroup()

            def direct():
                with bat.quote_held(windows=True):
                    s = rnd.choice([w.settings, portable.settings()])
                    rnd.choice([lambda: s.setValue('devis/reglages2', json.dumps({'prep': rnd.random()})),
                                lambda: s.setValue('devis/neuf', rnd.random()), lambda: s.remove('devis/simple'),
                                lambda: s.remove('devis'), lambda: s.remove('bat/quote_page'),
                                lambda: s.setValue('/devis//simple', 'B'), grouped,
                                lambda: s.setValue('bat/quote_page', rnd.random() < 0.5),
                                lambda: s.setValue(blackbox.PIN_KEY, '{"cle": "x"}'), s.sync])()

            def direction():
                with bat.quote_held(windows=True), self.assertRaises(blackbox.BlackBoxError):
                    rnd.choice([lambda: blackbox.create(self.dir, 'x' * 20, {}, w.settings),
                                lambda: blackbox.unlock('x'), lambda: blackbox.join(self.dir),
                                lambda: blackbox.program({'a': 1}), lambda: blackbox.forget(password='x')])()
            for _step in range(12):
                rnd.choice([window, direct, direction, bat.refresh, bat.check_quote,
                            lambda: bat.keep_quote(lambda *_: []),
                            lambda: (self.go(self.b), self.go(self.a))])()
                self.assertEqual(self.octets(), before)
            self.written(bat)
            self.assertEqual(self.octets(), before)

    def test_rounding_of_the_page_window_is_not_a_change(self):
        """La mise en page du devis arrondit ses valeurs en s'ouvrant : seul ce qui est touché ensuite est proposé."""
        from vectordrive.io import quote_page as QP
        s = self.w.settings
        for k in (QP.LAYOUT_KEY, QP.CHOICES_KEY):
            self.addCleanup(s.remove, k)
        s.setValue(QP.LAYOUT_KEY, json.dumps(dict(QP.QuoteLayout().to_dict(), tva=19.99999)))
        bat = self.open(self.a, self.a1)
        bat.checks['quote_page'].setChecked(True)
        for title in ('', 'Neuf'):
            d = bat.quote_layout(exec_dialog=False)
            if title:
                d.title.setText(title)
                d.refresh()
            d.reject()
            d.deleteLater()
            self.assertEqual(bat.quote.changes(), [])
            page = json.loads(s.value(QP.LAYOUT_KEY))
            self.assertEqual((page['title'], page['tva']), (title, 19.99999), 'seul le titre touché est retenu')

    def test_display_settings_are_remembered(self):
        """24/11 : les réglages du BAT gardés d'une fois sur l'autre ; 19/12 : sauf un tarif, et un réglage inconnu."""
        from vectordrive.io import quote_page as QP
        s = self.w.settings
        for k in (QP.LAYOUT_KEY, 'bat/quote_page', 'devis_page/inconnu'):
            self.addCleanup(s.remove, k)
        s.setValue(QP.LAYOUT_KEY, json.dumps(dict(QP.QuoteLayout().to_dict(), title='Avant', footer='Avant')))
        a, b = self.open(self.a, self.a1), self.open(self.b, self.b1)
        self.go(self.a)

        def change(bat, **kw):
            with bat.quote_held(windows=True):
                QP.save_layout(QP.QuoteLayout.from_dict(dict(QP.saved_layout(self.w.settings).to_dict(), **kw)),
                               self.w.settings)
        change(b, footer='Autre BAT')
        change(a, title='Neuf', zebra=True, tva=5.5, discount=10.0, show_tva=False, decimals=0)
        page = json.loads(s.value(QP.LAYOUT_KEY))
        self.assertEqual([page[k] for k in ('title', 'zebra', 'footer', 'tva', 'discount', 'show_tva', 'decimals')],
                         ['Neuf', True, 'Autre BAT', 20.0, 0.0, True, 2])
        with a.quote_held(windows=True):
            self.w.settings.setValue('devis_page/inconnu', 3)
        self.assertFalse(s.contains('devis_page/inconnu'), 'inconnu : comme un prix')
        self.assertEqual({(c.key, c.path) for c in a.quote.changes()},
                         {(QP.LAYOUT_KEY, (k,)) for k in ('tva', 'discount', 'show_tva', 'decimals')}
                         | {('devis_page/inconnu', ())})
        a.checks['quote_page'].setChecked(True)
        self.written(a)
        self.assertEqual(str(s.value('bat/quote_page')).lower(), 'true', 'la page 2 aussi')
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.dir / 'y.pdf'), '')):
            b.accept()                                                  # rien de changé ici : le choix d'à côté reste
        self.assertEqual(str(s.value('bat/quote_page')).lower(), 'true')

    def test_no_display_setting_changes_an_amount(self):
        """Chaque champ retenu d'office, changé : ni les totaux ni les délais ne bougent ; les autres sont des prix."""
        import dataclasses
        from vectordrive.io import quote_hold as H, quote_page as QP
        data = {'lignes': [{'designation': 'a', 'quantite': 3, 'prix_unitaire': 12.345, 'remise': 5},
                           {'designation': 'b', 'quantite': 1, 'total': 99.996}],
                'delais': [{'cle': 'long', 'majoration': -10}, {'cle': 'court', 'total': 151.555}, {'cle': 'x'}]}

        def amounts(L):
            return QP.totals(data, L), [(r['cle'], r['ht'], r['ttc']) for r in QP.delay_rows(data, L)]

        def others(v):
            if isinstance(v, bool):
                return [not v]
            if isinstance(v, (int, float)):
                return [0, 1, v + 1, v * 2]
            if isinstance(v, str):
                return ['', 'autre', 'A3', 'paysage', 'droite', '#123456']
            return [[], ['total'], ['quantite', 'remise', 'total']] if isinstance(v, list) else [{}, {'total': 'Z'}]
        names = {f.name for f in dataclasses.fields(QP.QuoteLayout)}
        self.assertLessEqual(set(H.PAGE_OPTIONS), names)
        self.assertEqual(H.OPTIONS[QP.CHOICES_KEY], H.OPTIONS[QP.LAYOUT_KEY])
        seen = 0
        for base in ({}, {'show_tva': False}, {'tva': 5.5, 'discount': 12.5, 'decimals': 1}):
            ref = QP.QuoteLayout.from_dict(base)
            want = amounts(ref)
            self.assertEqual(len(want[1]), 3)
            for name in H.PAGE_OPTIONS:
                for v in others(getattr(ref, name)):
                    L = QP.QuoteLayout.from_dict(dict(ref.to_dict(), **{name: v}))
                    seen += getattr(L, name) != getattr(ref, name)
                    got = amounts(L)
                    self.assertEqual(got[0], want[0], (name, v))
                    self.assertEqual(got[1], want[1] if L.show_delays else [], (name, v))
        self.assertGreater(seen, 3 * len(H.PAGE_OPTIONS) - 1, 'chaque champ a bien changé')
        self.assertEqual(names - set(H.PAGE_OPTIONS), {'tva', 'show_tva', 'discount', 'delays', 'decimals', 'currency'},
                         'un champ neuf : à classer')

    def test_page_2_of_a_plugin_that_says_nothing(self):
        """Plugin d'avant, qui ne dit pas où il garde son choix : sa page n'est pas retenue ; les autres, si."""
        from vectordrive.io import quote_page as QP
        from vectordrive.plugins import REGISTRY
        s, key = self.w.settings, 'devis/essai_page2'
        for k in ('bat/quote_page', key):
            self.addCleanup(s.remove, k)

        def choose(v):                                   # « Joindre le devis » d'abord, son choix après
            st = portable.settings()
            if v:
                st.setValue('bat/quote_page', True)
            st.setValue(key, 1 if v else '')
        page = {'name': 'Offres', 'chosen': lambda: bool(portable.settings().value(key)), 'choose': choose,
                'note': None, 'layout': None, 'prepare': None}
        with mock.patch.object(QP, 'page_choices', return_value=[page]), \
                mock.patch.dict(REGISTRY.quote_options, clear=True):
            for name, kept in (('Offres', None), ('Devis détaillé', 'true'), ('Offres', 'true'), ('Aucune', 'false')):
                bat = self.open(self.a, self.a1)
                bat.page2.combo.setCurrentIndex(bat.page2.combo.findText(name))
                bat.page2.picked()
                self.assertEqual(bat.page2.combo.currentText(), name)
                got = s.value('bat/quote_page')
                self.assertEqual(None if got is None else str(got).lower(), kept, name)
                self.assertFalse(s.contains(key))
                bat.reject()

    def test_forgotten_rates_are_said(self):
        """Fermé avec un tarif changé pas gardé : une ligne dans la barre d'état, après ce qui y est dit."""
        bar = self.w.statusBar()
        for how in ('reject', 'accept', 'keep', 'nothing'):
            bat, change = self.keeping({'prep': 40.0})
            bar.clearMessage()
            if how != 'nothing':
                change({'prep': 41.0})
            if how == 'keep':
                self.assertTrue(bat.keep_quote(lambda rows, _why: rows))
            if how == 'accept':
                self.written(bat)
                self.assertIn('x.pdf', bar.currentMessage())
            else:
                bat.reject()
            said = 'pas gardés pour les prochains devis : ' + self.KEY in bar.currentMessage()
            self.assertEqual(said, how in ('reject', 'accept'), (how, bar.currentMessage()))

    def keeping(self, old):
        """Un BAT ouvert sur le réglage `old`, et `change(valeur)` depuis lui."""
        self.post(json.dumps(old))
        bat = self.open(self.a, self.a1)

        def change(v, opening=False):
            with bat.quote_held(windows=True), (bat.quote.opening() if opening else contextlib.nullcontext()):
                self.w.settings.setValue(self.KEY, json.dumps(v))
            bat.check_quote()
        return bat, change

    def test_keep_for_the_next_quotes(self):
        """« Garder » : la liste avant → après, le poste s'il a changé, et seules les valeurs confirmées écrites."""
        from vectordrive.ui.quote_keep import KeepQuote
        bat, change = self.keeping({'prep': 40.005, 'quantite': 1, 'taux': {'a': 1, 'b': 2}, 'outils': [1, 2]})
        self.assertTrue(bat.keep_btn.isHidden())
        change({'prep': 40.0, 'quantite': 1, 'taux': {'a': 1, 'b': 2}, 'outils': [1, 2], 'coef': 8}, opening=True)
        self.assertEqual(bat.quote.changes(), [], 'la fenêtre a arrondi et complété en s’ouvrant')
        self.assertTrue(bat.keep_btn.isHidden())
        change({'prep': 40.0, 'quantite': 12, 'taux': {'a': 7, 'b': 2}, 'outils': [1, 2], 'coef': 8})
        change({'prep': 40.0, 'quantite': 12, 'taux': {'a': 7, 'b': 2}, 'outils': [1, 2], 'coef': 8}, opening=True)
        self.assertFalse(bat.keep_btn.isHidden())
        self.assertIn('(2)', bat.keep_btn.text())
        self.post(json.dumps({'prep': 75.0, 'quantite': 3, 'taux': {'a': 1, 'b': 9}, 'outils': [5]}))     # ailleurs
        seen = []

        def some(rows, why):
            dlg = KeepQuote(bat, rows, why)
            self.addCleanup(dlg.deleteLater)
            t = dlg.table
            seen.append([[t.item(r, c).text() for c in range(4)] for r in range(t.rowCount())])
            self.assertEqual(dlg.chosen(), rows)
            t.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
            return dlg.chosen()
        self.assertTrue(bat.keep_quote(some))
        self.assertEqual(seen, [[[self.KEY + ' › quantite', '1', '12', 'remplace 3'],
                                 [self.KEY + ' › taux › a', '1', '7', '']]])
        self.assertEqual(json.loads(self.poste()), {'prep': 75.0, 'quantite': 12, 'taux': {'a': 1, 'b': 9},
                                                    'outils': [5]})
        self.assertIn('(1)', bat.keep_btn.text())
        self.assertTrue(bat.keep_quote(lambda rows, _why: rows))
        self.assertEqual(json.loads(self.poste())['taux'], {'a': 7, 'b': 9})
        self.assertTrue(bat.keep_btn.isHidden())

    def test_keep_refused_rather_than_wrong(self):
        """Le poste change pendant que la liste est montrée : elle revient, et le dit ; illisible : rien n'est écrit."""
        bat, change = self.keeping({'prep': 40.0, 'q': 1})
        change({'prep': 41.0, 'q': 1})
        said = []

        def answer(rows, why):
            said.append((rows[0].now, why))
            if len(said) == 1:
                self.post(json.dumps({'prep': 75.0, 'q': 1}))               # un autre VectorDrive
                return rows
            self.post('{"prep": 75')
            return rows if len(said) < 4 else []
        self.assertFalse(bat.keep_quote(answer))
        self.assertEqual(said[0], (40.0, ''))
        self.assertEqual(said[1][0], 75.0)
        self.assertIn('viennent de changer', said[1][1])
        self.assertIn('illisibles', said[3][1])
        self.assertEqual(self.poste(), '{"prep": 75')

    def test_models_are_kept_whole(self):
        """Un modèle enregistré depuis le BAT sous un nom pris ailleurs entre-temps : montré, jamais mélangé."""
        from vectordrive.io import quote_page as QP
        from vectordrive.io.quote_hold import label_of
        s = self.w.settings
        self.addCleanup(s.remove, QP.TEMPLATES_KEY)
        bat = self.open(self.a, self.a1)
        QP.save_template('T', QP.QuoteLayout(title='ailleurs', footer='ailleurs'), s)
        with bat.quote_held(windows=True):
            QP.save_template('T', QP.QuoteLayout(title='ici'), self.w.settings)
            self.assertEqual(QP.templates(self.w.settings)['T']['title'], 'ici')
        self.assertEqual(QP.templates(s)['T']['title'], 'ailleurs')
        (c,) = bat.quote.changes()
        self.assertTrue(c.moved)
        self.assertIn('« T »', label_of(c))
        self.assertTrue(bat.keep_quote(lambda rows, _why: rows))
        self.assertEqual(QP.templates(s)['T'], QP.QuoteLayout(title='ici').to_dict())

    def test_first_gesture_ends_the_opening(self):
        """Fenêtre du devis attendue : ce qu'elle écrit avant le premier geste est d'elle, après, de l'utilisateur."""
        from vectordrive.io import quote_page as QP

        def layout(win, dlg, _eng, _exec):
            win.settings.setValue(self.KEY, 11)
            box = QWidget()
            QTest.keyClick(box, Qt.Key.Key_A)
            box.deleteLater()
            win.settings.setValue(self.KEY, 12)
            return object()
        page = {'name': 'Offres', 'chosen': lambda: True, 'choose': lambda on: None, 'note': None, 'layout': layout,
                'prepare': None}
        with mock.patch.object(QP, 'page_choices', return_value=[page]):
            bat = self.open(self.a, self.a1)
            bat.checks['quote_page'].setChecked(True)
            bat.quote_layout()
        (c,) = [c for c in bat.quote.changes() if c.key == self.KEY]
        self.assertEqual((c.before, c.after, c.now, c.moved), (11, 12, 10, False))

    def test_direction_is_refused_from_a_bat(self):
        """Mode direction : refusé depuis un BAT, en disant où aller ; ouvert ailleurs, il n'y vaut pas."""
        from vectordrive.io import blackbox
        from vectordrive.ui.blackbox_dialog import open_blackbox
        bat = self.open(self.a, self.a1)
        real = self.w.settings
        with mock.patch('PySide6.QtWidgets.QMessageBox.information') as said, bat.quote_held(windows=True), \
                mock.patch.dict(blackbox._SESSION, {'cle': 'x'}), \
                mock.patch.object(blackbox, '_pin', lambda _s=None: {'cle': 'x'}):
            self.assertIsNone(open_blackbox(bat, self.w.settings, exec_dialog=False))
            self.assertTrue(blackbox.is_direction(real))
            self.assertFalse(blackbox.is_direction() or blackbox.is_direction(self.w.settings))
            with self.assertRaises(blackbox.BlackBoxError) as no:
                blackbox.set_policy({'devis': {'a': blackbox.FREE}}, self.w.settings)
        self.assertIn('sur un dessin sans BAT ouvert', said.call_args[0][2])
        self.assertIn('sur un dessin sans BAT ouvert', str(no.exception))

    def test_groups_in_the_view(self):
        """Le reste de la fenêtre lit ses propres réglages par groupes pendant qu'une fenêtre du devis est ouverte."""
        s = self.w.settings
        self.addCleanup(s.remove, 'essai_groupe')
        s.setValue('essai_groupe/a', 1)
        s.setValue('essai_groupe/b/c', 2)
        self.post(10)
        bat = self.open(self.a, self.a1)
        with bat.quote_held(windows=True):
            v = self.w.settings
            v.beginGroup('essai_groupe')
            self.assertEqual((v.childKeys(), v.childGroups(), str(v.value('a')), v.group()),
                             (['a'], ['b'], '1', 'essai_groupe'))
            self.assertEqual((s.group(), portable.settings().contains('essai_groupe/a')), ('', True))
            v.endGroup()
            v.beginGroup('devis')
            v.setValue('reglages', 77)
            self.assertIn('reglages', v.childKeys())
            v.endGroup()
        self.assertEqual((self.poste(), str(bat.quote.kept[self.KEY])), ('10', '77'))

    def test_direction_is_reached_outside(self):
        """Là où le refus envoie : la commande, sans plugin ni BAT ; elle suit les réglages du poste."""
        from vectordrive.agent import tools
        from vectordrive.ui.quote_page_dialog import QuotePageDialog
        w = self.w
        shown = []
        with mock.patch.object(QuotePageDialog, 'exec', lambda dlg: shown.append(dlg) or 0):
            w.A['quote_page_layout'].trigger()
        (dlg,) = shown
        self.assertIs(dlg.settings, w.settings)
        box = dlg.open_direction(exec_dialog=False)
        self.assertIsNotNone(box)
        for d in (box, dlg):
            d.deleteLater()
        self.assertTrue(tools.denied('quote_page_layout'), 'pas pour l’assistant')
        self.open(self.a, self.a1)
        with mock.patch.object(QuotePageDialog, 'exec', lambda dlg: shown.append(dlg) or 0):
            w.A['quote_page_layout'].trigger()
        self.assertEqual(len(shown), 1, 'le dessin de ce BAT est tenu')

    def test_each_bat_has_its_own_box_key(self):
        """Un plugin retient ses lectures de la boîte selon la clé du poste : jamais la même pour deux BAT."""
        from vectordrive.io import blackbox
        self.addCleanup(self.w.settings.remove, blackbox.PIN_KEY)
        self.w.settings.setValue(blackbox.PIN_KEY, '{"cle": "x"}')
        a, b = self.open(self.a, self.a1), self.open(self.b, self.b1)
        seen = {portable.settings().value(blackbox.PIN_KEY)}
        for bat in (a, b):
            with bat.quote_held():
                seen.add(portable.settings().value(blackbox.PIN_KEY))
                self.assertEqual(blackbox._pin(), {'cle': 'x'})
        self.assertEqual(len(seen), 3)

    def test_black_box_arrived_meanwhile(self):
        """Boîte noire posée sur le poste après l'ouverture du BAT : il la suit, à son contenu d'arrivée."""
        from vectordrive.io import blackbox
        for k in (blackbox.LOCATION_KEY, blackbox.PIN_KEY):
            self.addCleanup(self.w.settings.remove, k)
        box = {'devis': {'prix': 10}}
        with mock.patch.object(blackbox, '_load', lambda p, s=None: ({}, box)):
            bat = self.open(self.a, self.a1)
            with bat.quote_held():
                self.assertIsNone(blackbox.sections())
            self.w.settings.setValue(blackbox.LOCATION_KEY, str(self.dir / 'boite'))
            with bat.quote_held():
                self.assertEqual(blackbox.sections(), {'devis': {'prix': 10}})
            box['devis'] = {'prix': 500}
            with bat.quote_held():
                self.assertEqual(blackbox.sections(), {'devis': {'prix': 10}})
        self.w.settings.remove(blackbox.LOCATION_KEY)
        self.w.settings.setValue(blackbox.PIN_KEY, '{"cle": "x"}')          # effacée : refusée, ici comme ailleurs
        with bat.quote_held(), self.assertRaises(blackbox.BlackBoxError):
            blackbox.sections()

    def test_black_box_programmed_elsewhere(self):
        """Boîte noire de la direction reprogrammée depuis un autre onglet : toujours vérifiée, contenu d'ouverture."""
        from vectordrive.io import blackbox
        box = {'devis': {'prix': 10}}
        with mock.patch.object(blackbox, 'location', return_value=self.dir), \
                mock.patch.object(blackbox, '_load', lambda p, s=None: ({}, box)) as _load:
            bat = self.open(self.a, self.a1)
            box['devis'] = {'prix': 500}
            with bat.quote_held():
                self.assertEqual(blackbox.sections(), {'devis': {'prix': 10}})
                with mock.patch.object(blackbox, '_load', side_effect=blackbox.BlackBoxError('altérée')):
                    with self.assertRaises(blackbox.BlackBoxError):
                        blackbox.sections()
            self.assertEqual(blackbox.sections(), {'devis': {'prix': 500}})
            self.assertTrue(_load)

    def test_number_typed_marks_its_own_tab(self):
        """Numéro du devis changé depuis le BAT : c'est son dessin qui est à enregistrer, pas celui affiché."""
        w = self.w
        bat = self.open(self.a, self.a1)
        self.go(self.b)
        for t in (self.a, self.b):
            t.modified = False
        w.modified = False
        bat.quote_kept(types.SimpleNamespace(doc_changed=True))
        self.assertTrue(self.a.modified)
        self.assertFalse(w.modified or self.b.modified)


class WhatFollows(Base):

    def test_asked_again_while_open(self):
        """Demandé pour une réponse par mail alors qu'il est déjà ouvert : il revient devant, la réponse aussi."""
        bat, back = self.open(self.a, self.a1), []
        self.assertIs(self.w.open_bat(lambda info: back.append('suite'), cancelled=lambda: back.append('annulé')), bat)
        self.assertEqual(back, ['annulé'])
        self.assertIs(self.a.bat, bat)

    def pdf(self, name):
        return mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.dir / name), ''))

    def test_pdf_written_in_its_tab_while_another_is_shown(self):
        w = self.w
        bat = self.open(self.a, self.a1, client='Client A', reference='RA')
        self.go(self.b)
        w.canvas.select([self.b1])
        undo, sel = list(w._undo), list(w.canvas.selection)
        got, real = {}, proof.write

        def write(doc, path, info, items=None, **kw):
            got.update(doc=doc, items=list(items or []), client=info.client)
            return real(doc, path, info, items=items, **kw)
        with self.pdf('a.pdf'), mock.patch.object(proof, 'write', write):
            bat.accept()
        self.assertIs(got['doc'], self.a.doc)
        self.assertEqual((got['items'], got['client']), ([self.a1], 'Client A'))
        self.assertGreater((self.dir / 'a.pdf').stat().st_size, 500)
        self.assertEqual(proof.doc_fields(self.a.doc).get('reference'), 'RA')
        self.assertFalse(proof.doc_fields(self.b.doc).get('client'))
        self.assertIs(w.docs[w.doc_index], self.b, 'l’utilisateur reste où il est')
        self.assertIs(w.canvas.doc, self.b.doc)
        self.assertEqual((w._undo, w.canvas.selection), (undo, sel))
        self.assertIsNone(self.a.bat)
        self.assertTrue(self.a.modified)

    def test_accepted_during_a_calculation(self):
        """Validé au milieu d'un calcul d'un autre onglet (par programme) : sa suite attend la fin du calcul."""
        from vectordrive.ui import progress
        w, order = self.w, []
        stop = mock.patch.object(type(w), '_proof_ready', lambda _w, info: order.append('suite'))
        stop.start()
        self.addCleanup(stop.stop)
        bat = self.open(self.a, self.a1)
        self.go(self.b)
        with mock.patch.object(progress, 'busy', return_value=True):
            bat.accept()
            spin(0.5)
            self.assertEqual(order, [])
            self.go(self.a)
            self.assertFalse(bat.isVisible(), 'validé : il ne revient pas')
            self.go(self.b)
        spin(0.5)
        self.assertEqual(order, ['suite'])
        self.assertIs(w.docs[w.doc_index], self.b)

    def test_print(self):
        w = self.w
        self.go(self.a)
        w.canvas.select([self.a1])
        self.assertFalse(w.print_dialog(what='bat'))
        self.a.bat.edits['client'].setText('Client A')
        real, calls = type(w).print_dialog, []
        with mock.patch.object(type(w), 'print_dialog', lambda s, **kw: calls.append(kw)):
            self.a.bat.accept()
        self.assertEqual(real.__name__, 'print_dialog')
        self.assertEqual([(c['what'], c['info'].client) for c in calls], [('bat', 'Client A')])
        self.go(self.b)
        self.open(self.b, self.b1)
        with mock.patch.object(type(w), 'print_dialog', lambda s, **kw: calls.append(kw)), \
                mock.patch.object(QFileDialog, 'getSaveFileName', side_effect=AssertionError('pas de PDF')):
            self.b.bat.print_btn.click()                                    # « Imprimer… » du BAT
        self.assertEqual(len(calls), 2)

    def test_mail_reply_comes_back_with_the_bat(self):
        """« Écrire le BAT… » dans la réponse par mail : elle attend de côté, saisie intacte, et revient avec lui."""
        from vectordrive.ui import mailcraft_dialog as MD
        w = self.w
        self.go(self.a)
        w.canvas.select([self.a1])
        w.settings.setValue('fichiers/dossier_bat', str(self.dir))
        self.addCleanup(w.settings.remove, 'fichiers/dossier_bat')
        steps, wrote = [], []

        def reply(dlg):
            steps.append(dlg)
            if len(steps) == 1:
                dlg.to.setText('client@exemple.fr')
                dlg._write_bat()
                return dlg.result()
            return OK
        with mock.patch.object(MD.ReplyDialog, 'exec', reply), \
                mock.patch.object(MD, 'write_reply', lambda _w, v, *a, **k: wrote.append(v)), \
                mock.patch.object(w, '_last_dir', return_value=str(self.dir)):
            w.mail_reply()
            self.assertIsNotNone(self.a.bat, 'le BAT s’ouvre dans son onglet, la réponse n’attend pas devant')
            self.assertTrue(self.a.bat.unsaved(), 'le mail commencé serait perdu avec lui')
            self.go(self.b)
            spin(0.1)                                                       # (une fenêtre finie est détruite d'office)
            self.go(self.a)
            self.a.bat.edits['reference'].setText('RA')
            self.a.bat.accept()
        self.assertIs(steps[0], steps[1])
        self.assertEqual(wrote[0]['a'], 'client@exemple.fr')
        self.assertEqual([pathlib.Path(p).name for p in wrote[0]['pieces']], ['BAT RA n1.pdf'])

    def test_page_2_shown_is_the_one_written(self):
        """La page 2 choisie est celle de ce BAT ; la dernière choisie est retenue pour le suivant."""
        from vectordrive.plugins import REGISTRY
        from vectordrive.io import quote_page as QP
        w, key = self.w, 'devis/essai_page2'
        for k in ('bat/quote_page', key):
            self.addCleanup(w.settings.remove, k)

        def on():
            return bool(portable.settings().value(key))
        page = {'name': 'Offres', 'chosen': on, 'choose': lambda v: portable.settings().setValue(key, 1 if v else ''),
                'note': None, 'layout': None, 'prepare': None}
        with mock.patch.object(QP, 'page_choices', return_value=[page]), \
                mock.patch.dict(REGISTRY.quote_options, {key: None}), \
                mock.patch.object(type(w), '_proof_ready') as ready:
            a = self.open(self.a, self.a1)
            a.page2.combo.setCurrentIndex(a.page2.combo.findData(0))
            a.page2.picked()
            b = self.open(self.b, self.b1)
            b.page2.combo.setCurrentIndex(b.page2.combo.findData(-1))
            b.page2.picked()
            self.go(self.a)
            self.assertEqual((a.page2.combo.currentText(), b.page2.combo.currentText()), ('Offres', 'Devis détaillé'))
            self.assertFalse(on(), 'la dernière choisie : celle de b, en entier')
            self.assertEqual(str(w.settings.value('bat/quote_page')).lower(), 'true')
            self.assertTrue(a.keep_btn.isHidden() and b.keep_btn.isHidden(), 'pas un tarif')
            self.go(self.b)
            ready.side_effect = lambda info: seen.append((info.quote_page, on()))
            seen = []
            a.accept()                                                      # l'onglet b affiché
            self.assertEqual(seen, [(True, True)])
            self.assertFalse(on())


class Closing(Base):

    def test_tab(self):
        w = self.w
        self.open(self.a, self.a1)
        self.assertTrue(w._bat_leave(w.docs), 'rien de saisi : rien à demander')
        self.a.bat.edits['client'].setText('Client A')
        self.go(self.b)
        self.answer(False, True)
        with mock.patch.object(w, '_keeps_closed', return_value=True):
            self.assertFalse(w.close_tab(0))
            self.assertEqual(len(w.docs), 2)
            self.assertIs(w.docs[w.doc_index], self.a, '« Revenir au BAT »')
            self.assertTrue(self.a.bat.isVisible())
            self.assertEqual(self.a.bat.edits['client'].text(), 'Client A')
            bat = self.a.bat
            self.assertTrue(w.close_tab(0))
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(len(w.docs), 1)
        self.assertIsNone(self.a.bat)
        self.assertFalse(bat.isVisible())
        self.assertTrue(w.ribbon.widget(0).isEnabled())
        spin()

    def test_window(self):
        """Fermer VectorDrive : une seule question ; refusée, tout reste ; la session silencieuse n'y change rien."""
        w = self.w
        w.show()
        self.open(self.a, self.a1, client='Client A')
        self.open(self.b, self.b1, client='Client B')
        self.answer(False, True, True)
        w.session_dir = self.dir / 'session'
        w.session_dir.mkdir()
        self.assertFalse(w.close())
        self.assertTrue(w.isVisible())
        self.assertIn('\n• ', self.asked[0])
        self.assertTrue(self.a.bat.isVisible() and self.b.bat is not None)
        with mock.patch.object(type(w), '_close_window', lambda s, ev: ev.ignore()):     # refusée plus loin
            self.assertFalse(w.close())
        self.assertEqual(self.a.bat.edits['client'].text(), 'Client A', 'le BAT est toujours là')
        self.assertTrue(w.close())
        self.assertEqual(len(self.asked), 3)
        self.assertEqual([t.bat for t in w.docs], [None, None])
        spin()

    def test_every_window_closed_by_the_application(self):
        """`QApplication.quit` ferme chaque fenêtre, le BAT d'abord s'il veut : sa saisie ne part pas si l'on reste."""
        w = self.w
        w.show()
        bat = self.open(self.a, self.a1, client='Client A')
        self.answer(False)
        bat.close()
        self.assertIs(self.a.bat, bat)
        self.assertFalse(w.close())
        self.assertTrue(bat.isVisible())
        self.assertEqual(bat.edits['client'].text(), 'Client A')

    def test_update(self):
        w = self.w
        self.open(self.a, self.a1, client='Client A')
        self.go(self.b)
        self.answer(False, True)
        w.session_dir = self.dir
        self.assertFalse(w._confirm_discard())
        self.assertTrue(w._confirm_discard())
        w.session_dir = None


class Assistant(Base):

    def test_its_rules(self):
        """Le BAT, plus modal, retient encore les outils qui changent son dessin, et seulement ceux-là."""
        from vectordrive.agent import windows
        w = self.w
        self.open(self.a, self.a1)
        with self.assertRaises(windows.Busy) as got:
            windows.check(w, self.a)
        self.assertEqual(got.exception.wait, 'fenetre')
        self.assertIn('BAT', str(got.exception))
        with self.assertRaises(windows.Busy):
            windows.check(w)                                                # le dessin affiché (serveur MCP)
        windows.check(w, self.a, changes=False)
        windows.check(w, self.b)
        self.go(self.b)
        windows.check(w, self.b)
        with self.assertRaises(windows.Busy):
            windows.check(w, self.a)

    def test_stop_stays_at_hand(self):
        """L'assistant travaille ailleurs, le BAT devant : son panneau et « Arrêter » ne sont pas bloqués."""
        w = self.w
        p = w.show_assistant_panel()
        bat = self.open(self.a, self.a1)
        self.assertTrue(p.isEnabled())
        w.agent_lock(self.b)
        self.addCleanup(w.agent_lock, None)
        self.go(self.b)
        self.assertFalse(w._agent_banner.isHidden())
        self.assertTrue(w._bat_banner.isHidden())
        with mock.patch.object(w, '_agent_stop') as _stop, mock.patch.object(p, 'stop') as stop:
            w._agent_banner.stop.click()
            self.assertTrue(stop.called or _stop.called)
        with w.agent_visit(self.a):                                         # de passage dans l'onglet du BAT
            self.assertFalse(bat.isVisible())
        w.agent_lock(self.a)
        self.go(self.a)
        self.assertFalse(w._agent_banner.isHidden() or w._bat_banner.isHidden())
        w.agent_lock(None)
        self.assertTrue(w._agent_banner.isHidden())
        self.assertFalse(w.ribbon.widget(0).isEnabled(), 'le BAT est encore ouvert')

    def test_a_command_of_the_assistant_never_leaves_it_open(self):
        """Lancé par un outil de l'assistant : la fenêtre est attendue comme avant, `agent.windows` la referme."""
        from vectordrive.ui.batdialog import BatDialog
        w, seen = self.w, []
        with mock.patch.object(BatDialog, 'exec', lambda d: seen.append(d) or 0):
            with w.agent_visit(self.a):
                w.export_proof()
        self.assertEqual(len(seen), 1)
        self.assertIsNone(self.a.bat)


if __name__ == '__main__':
    unittest.main()
