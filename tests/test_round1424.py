"""Round rfinal24 : ce que le contrôle final du 19/12 a trouvé — le réglage FAO lu une fois de trop à chaque mise à jour
du tableau des opérations, et un bouton de souris laissé enfoncé par un essai."""
import unittest
from unittest import mock

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from tests import test_round984, test_round1202

app = QApplication.instance() or QApplication([])


class Eyes(test_round984.CamEyes):
    """Les poches non gravées (round 1420) ne relisent pas le réglage que le tableau vient de lire."""

    def test_the_rows_are_marked_with_the_setup_already_read(self):
        from vectordrive.ui import skipped_pockets
        p = self.p
        real, calls = p.setup, []

        def counted():
            calls.append(1)
            return real()
        with mock.patch.object(p, 'setup', counted):
            skipped_pockets.mark_rows(p, real().operations)
        self.assertEqual(len(calls), 0)
        p.toolpaths = []                                  # sans parcours : le tableau ne donne rien, lu ici
        with mock.patch.object(p, 'setup', counted):
            p._sync_eyes()
        self.assertGreaterEqual(len(calls), 1)


class Button(test_round1202.InPlace):
    """Un essai qui double-clique rend la souris comme il l'a trouvée."""

    def test_double_click_lets_go_of_the_mouse(self):
        self.double_click_name()
        self.assertEqual(QGuiApplication.mouseButtons(), Qt.MouseButton.NoButton)


def load_tests(loader, _standard, _pattern):
    """Les deux essais d'ici seulement, pas ceux des classes dont ils héritent."""
    return unittest.TestSuite([Eyes('test_the_rows_are_marked_with_the_setup_already_read'),
                               Eyes('test_eyes_read_the_setup_once'),
                               Button('test_double_click_lets_go_of_the_mouse')])


if __name__ == '__main__':
    unittest.main()
