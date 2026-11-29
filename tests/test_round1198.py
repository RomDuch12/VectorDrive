"""Round rentree (demande du 29/11) : « Dans Devis entrée valide form (n'ajoute pas un outil.); ». La fenêtre « Page
PDF du devis » : Entrée valide la fenêtre (comme son bouton Fermer, qui accepte), n'appuie plus sur un autre bouton
(« Garder au carnet » ajoutait le client au carnet) ; Échap annule ; les boutons restent cliquables."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rentree.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QPushButton  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : Entrée appuyait sur « Garder au carnet » (premier bouton de la fenêtre), sans valider'
#: un devis inventé d'une ligne
DATA = {'numero': 'D-7', 'date': '29/11/2026', 'client': 'Client essai', 'reference': 'R1',
        'lignes': [{'designation': 'Plaque gravée', 'quantite': 2, 'prix_unitaire': 10.0}]}


class EnterValidates(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.settings = QSettings(str(self.folder / 'reglages.ini'), QSettings.Format.IniFormat)
        from vectordrive.ui import quote_page_dialog as D
        keep = mock.patch.object(D.QuotePageDialog, 'keep_client', autospec=True, return_value='')
        self.keep = keep.start()                         # jamais le vrai carnet : on compte les appuis
        self.addCleanup(keep.stop)
        self.dlg = D.open_quote_page(None, DATA, self.settings, exec_dialog=False)
        self.addCleanup(self.dlg.deleteLater)
        self.addCleanup(self.dlg.hide)
        self.dlg.show()                                  # (offscreen) visible : le bouton par défaut agit
        QApplication.processEvents()

    def press(self, widget, key):
        widget.setFocus()
        QTest.keyClick(widget, key)
        QApplication.processEvents()

    def test_enter_in_a_field_accepts(self):
        self.press(self.dlg.number, Qt.Key.Key_Return)
        self.keep.assert_not_called()                    # « Garder au carnet » n'est plus appuyé
        self.assertEqual(self.dlg.result(), QDialog.DialogCode.Accepted, BEFORE)
        self.assertFalse(self.dlg.isVisible())

    def test_enter_key_of_the_keypad_too(self):
        self.press(self.dlg.reference, Qt.Key.Key_Enter)
        self.keep.assert_not_called()
        self.assertEqual(self.dlg.result(), QDialog.DialogCode.Accepted, BEFORE)

    def test_enter_in_a_spin_box_accepts_and_keeps_the_typed_value(self):
        from vectordrive.io import quote_page as QP
        self.dlg.tabs.setCurrentIndex(3)                 # Totaux
        QApplication.processEvents()
        spin = self.dlg.tva
        spin.setFocus()
        spin.selectAll()
        QTest.keyClicks(spin, '7')                       # tapé, Entrée aussitôt (avant l'aperçu différé)
        self.press(spin, Qt.Key.Key_Return)
        self.keep.assert_not_called()
        self.assertEqual(self.dlg.result(), QDialog.DialogCode.Accepted, BEFORE)
        self.assertEqual(QP.saved_layout(self.settings).tva, 7.0)       # la mise en page gardée à la validation

    def test_enter_in_the_client_box_accepts_without_adding_it(self):
        line = self.dlg.client.lineEdit()
        n = self.dlg.client.count()
        line.setText('Nouveau client')
        self.press(line, Qt.Key.Key_Return)
        self.keep.assert_not_called()                    # ni au carnet…
        self.assertEqual(self.dlg.client.count(), n)    # … ni en ligne de plus dans la liste
        self.assertEqual(self.dlg.result(), QDialog.DialogCode.Accepted, BEFORE)

    def test_only_close_is_default_buttons_still_click_escape_cancels(self):
        close = getattr(self.dlg, 'close_btn', None)
        self.assertIsNotNone(close, BEFORE)
        self.assertTrue(close.isDefault())
        others = [b for b in self.dlg.findChildren(QPushButton) if b is not close]
        self.assertTrue(others)
        self.assertFalse([b.text() for b in others if b.autoDefault() or b.isDefault()])
        self.dlg.keep_btn.click()                        # cliqué : le bouton fait toujours son travail
        self.assertEqual(self.keep.call_count, 1)
        self.assertTrue(self.dlg.isVisible())
        self.press(self.dlg.number, Qt.Key.Key_Escape)   # Échap : annule
        self.assertEqual(self.keep.call_count, 1)
        self.assertEqual(self.dlg.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(self.dlg.isVisible())


if __name__ == '__main__':
    unittest.main()
