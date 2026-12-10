"""Round rfen (correctif du round 1254, vérification finale des rounds 1235-1271) : le bouton « Rapides » du pied de
la fenêtre Programme n'impose plus son libellé entier comme largeur minimale — élidé (« Rap… », au moins « R… »)
quand le pied est serré, entier quand la place revient. Une fenêtre de 1700 px (écran de 1920 px), la colonne Datron
seule à gauche (la palette FAO passée en face : depuis le 07/12, elle y prendrait son onglet avec elle), le texte du
programme en colonne à part : le dessin garde `DATRON_DRAWING_MIN`, le plan replié d'office (round rcolfix).

Les menus ne sont jamais ouverts (`QMenu.exec`) ; la disposition est lue telle que Qt la fait."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfen.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)
from tests import test_round1206 as r1206  # noqa: E402  (la fenêtre de 1919 px du round 1206, sans ses essais)

pump = r1204.pump
BEFORE = 'avant : le bouton « Rapides » gardait son libellé entier comme largeur minimale (le dessin sous son minimum)'


class Squeezed(r1204.Base):
    """Une fenêtre de 1919 px puis 1700 px, la machine d'essai à parties de plugin (la colonne Datron à gauche)."""
    plugin = True
    size = (1919, 1000)
    datron = r1204.DatronColumn.datron
    forget_plan = r1206.Room.forget_plan
    wait = r1206.Room.wait
    opened = r1206.Room.opened
    fits = r1206.Room.fits

    def setUp(self):
        super().setUp()
        self.addCleanup(self.forget_plan)

    def squeeze(self, width=1700):
        self.fao(True)
        self.c.show_in(self.dock('fao'), 'droite', True)   # la colonne de gauche libérée (la palette FAO en
        pump()                                           # face, comme avant le 07/12) : la colonne Datron seule
        self.opened('gauche')
        self.w.resize(width, 1000)
        self.wait()

    def test_drawing_keeps_its_minimum(self):
        """1700 px : la somme des largeurs minimales tient, le dessin garde au moins `DATRON_DRAWING_MIN`."""
        self.squeeze()
        self.fits(f'{BEFORE} (1700 px)')

    def test_button_elided_then_whole(self):
        """Le pied serré : « Rapides » élidé (« R… » au plus serré), sa largeur minimale celle de « R… », sa largeur
        souhaitée celle du libellé entier ; la place revenue (2900 px) : le libellé entier ; un clic vérifie encore."""
        from vectordrive.i18n import tr
        self.squeeze()
        b = self.w.program_panel.buttons['rapids']
        full = tr('Rapides')
        fm = b.fontMetrics()
        self.assertLess(b.minimumWidth(), fm.horizontalAdvance(full), BEFORE)
        self.assertLessEqual(b.minimumWidth(), fm.horizontalAdvance(full[:1] + '…') + 8, BEFORE)
        self.assertNotEqual(b.text(), full, 'le pied serré : élidé')
        self.assertTrue(b.text().startswith(full[:1]) and b.text().endswith('…'), b.text())
        squeezed_hint = b.sizeHint().width()
        self.w.resize(2900, 1000)
        self.wait()
        self.assertEqual(b.text(), full, 'la place revenue : le libellé entier')
        self.assertEqual(b.sizeHint().width(), squeezed_hint, 'la largeur souhaitée : celle du libellé entier')
        b.setEnabled(True)                              # (sans programme écrit, le bouton est grisé)
        with mock.patch.object(self.w.program_panel, 'check_rapids') as check:
            b.click()
        check.assert_called_once_with(force=True, show=True)


class Button(unittest.TestCase):
    """`ElidedButton` seul : entier s'il a la place, élidé sinon, jamais moins que sa première lettre et « … »."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_widths(self):
        from vectordrive.ui import program_window as PW
        b = PW.ElidedButton('Rapides')
        self.addCleanup(b.deleteLater)
        from PySide6.QtCore import Qt
        b.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        b.show()                                        # (montré : les redimensionnements arrivent)
        self.addCleanup(b.hide)
        fm = b.fontMetrics()
        hint = b.sizeHint().width()
        self.assertEqual(b.minimumSizeHint().width(), fm.horizontalAdvance('R…') + 8)
        b.resize(hint, b.sizeHint().height())
        pump(2)
        self.assertEqual(b.text(), 'Rapides')
        b.resize(fm.horizontalAdvance('Rap…') + 8, b.height())
        pump(2)
        self.assertTrue(b.text().endswith('…') and len(b.text()) < len('Rapides'), b.text())
        self.assertEqual(b.sizeHint().width(), hint, 'élidé : la largeur souhaitée reste celle du libellé entier')
        b.resize(4, b.height())                         # plus serré que tout : « R… »
        pump(2)
        self.assertEqual(b.text(), 'R…')
        b.resize(hint + 40, b.height())
        pump(2)
        self.assertEqual(b.text(), 'Rapides')


if __name__ == '__main__':
    unittest.main()
