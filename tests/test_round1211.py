"""Round 1211 (essais) : l'essai de l'onglet glissé du round 1206 ne dépend plus d'un bouton de la souris laissé noté
enfoncé par un essai d'avant."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'r1211.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


class LeftoverButton(unittest.TestCase):
    def test_dragged_tab_test_with_a_button_left_pressed(self):
        from tests import test_round1206 as t
        suite = unittest.TestSuite([t.Dragged('test_dragged_tab_order_kept')])
        res = unittest.TestResult()
        with mock.patch.object(QApplication, 'mouseButtons', return_value=Qt.MouseButton.LeftButton):
            suite.run(res)                               # (un appui sans relâchement laissé par un essai d'avant)
        self.assertEqual((res.testsRun, res.failures, res.errors), (1, [], []))


if __name__ == '__main__':
    unittest.main()
