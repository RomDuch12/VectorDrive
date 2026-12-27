"""Round « vtouche » (27/12) : une touche tapée pendant le calcul de l'aperçu du reste attend sa fin. « 0,25 » tapé
lentement sur une grande plaque donnait 0,2, et « 1/2 » donnait 12."""
import os
import threading
import time
import unittest
from unittest import mock

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import MultiPolygon, box  # noqa: E402

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.ui import progress  # noqa: E402
from vectordrive.ui import rest_preview_dialog as R  # noqa: E402

app = QApplication.instance() or QApplication([])
GUARD_S = 60                                             # garde-fou : jamais atteint quand tout va bien


class Touches(unittest.TestCase):

    def setUp(self):
        region = MultiPolygon([box(12 * i, 0, 12 * i + 10, 10) for i in range(R.BIG_PARTS + 5)])
        self.dlg = R.RestPreviewDialog(None, region, [M.CamTool(name='F3', kind='droite', diameter=3.0)])
        self.addCleanup(self.dlg.deleteLater)
        self.dlg.show()
        self.dlg.flush()
        self.dlg.activateWindow()
        self.dlg.stock.setFocus()
        self.dlg.stock.selectAll()
        app.processEvents()

    def key(self, ch: str) -> None:
        """Une touche remise à la fenêtre, comme le fait Windows."""
        QTest.keyClick(self.dlg.windowHandle(), ch)

    def during(self, act) -> list:
        """Lance le calcul en attente ; `act()` est fait par l'interface une fois le fil de calcul au travail."""
        zones, free, seen = R.S.rest_zones, threading.Event(), []

        def slow(*args):
            free.wait(GUARD_S)
            return zones(*args)

        def there():
            act()
            seen.append(len(progress.KEEP))
            free.set()
        with mock.patch.object(R.S, 'rest_zones', slow):
            QTimer.singleShot(0, there)
            self.dlg.refresh()
        return seen

    def test_key_waits_for_the_end(self):
        comma = self.dlg.stock.locale().decimalPoint()
        for ch in '0' + comma + '2':
            self.key(ch)
        kept = len(progress.KEEP)
        self.assertEqual(self.during(lambda: self.key('5')), [kept + 1])
        self.assertEqual(len(progress.KEEP), kept)       # la garde est partie avec le calcul
        end = time.monotonic() + GUARD_S
        while self.dlg.stock.value() != .25 and time.monotonic() < end:
            app.processEvents()
        self.assertEqual(self.dlg.stock.value(), .25)
        self.dlg.flush()
        self.assertAlmostEqual(self.dlg.radius, 1.5 + .25)

    def test_other_guards_still_answer(self):
        """L'assistant garde aussi des événements pendant ses calculs : son avis reste demandé pour les autres."""
        asked = []

        def other(obj, ev):
            asked.append(obj)
        progress.KEEP.append(other)
        self.addCleanup(lambda: other in progress.KEEP and progress.KEEP.remove(other))
        self.during(lambda: QTest.mouseMove(self.dlg.windowHandle()) or QTest.keyClick(self.dlg.stock, 'x'))
        self.assertIn(self.dlg.stock, asked)
        self.assertEqual(progress.KEEP[-1], other)

    def test_nothing_starts_under_the_calculation_window(self):
        """« 1/ » a ouvert la fenêtre de calcul : l'aperçu attend qu'elle se ferme, sinon il mangerait ses touches."""
        from PySide6.QtWidgets import QDialog
        with mock.patch.object(self.dlg, 'refresh') as refresh:
            with mock.patch.object(QApplication, 'activeModalWidget', return_value=QDialog(self.dlg)):
                self.dlg._due()
                refresh.assert_not_called()
                self.assertTrue(self.dlg._timer.isActive())
            with mock.patch.object(QApplication, 'activeModalWidget', return_value=None), \
                    mock.patch.object(QApplication, 'mouseButtons', return_value=Qt.MouseButton.NoButton):
                self.dlg._due()
                refresh.assert_called_once()


if __name__ == '__main__':
    unittest.main()
