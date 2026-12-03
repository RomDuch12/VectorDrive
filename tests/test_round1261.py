"""Round rsurz3 (suite de rsurz2) : la bulle de l'approche dit quel programme suit l'approche de la fiche (Zg).

Seul le programme DATRON (SimPL) arrête la descente rapide à Zg ; le programme ISO des fiches ne lit pas Zg, seule sa
hauteur entre contours (Zp), comptée au-dessus du dessus de la matière, relève les traversées. Formulaire d'opération et
F10. Le post SimPL du plugin (avertissement juste quand Zp dépasse aussi le Z haut, mode cylindrique) a ses propres
essais (`tests/test_datron_surz.py` du plugin)."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam.model import Operation  # noqa: E402

app = QApplication.instance() or QApplication([])


def check(case, tip):
    case.assertIn('Programme DATRON (SimPL) : plus basse que', tip)
    case.assertIn('la plongée continue en avance', tip)
    case.assertIn('Le programme ISO ne lit pas Zg', tip)
    case.assertIn('comptée au-dessus du dessus de la matière', tip)


class ApproachTips(unittest.TestCase):
    def test_operation_form(self):
        from vectordrive.ui import cam_panel as CP
        check(self, CP.HEIGHT_TIPS['clear_z'])
        self.assertIn('ne sert jamais aux traversées', CP.HEIGHT_TIPS['clear_z'])
        d = CP.FieldsDialog(None, 'essai', Operation(kind='gravure'))
        self.addCleanup(d.deleteLater)
        self.assertEqual(d.widgets['clear_z'].toolTip(), CP.HEIGHT_TIPS['clear_z'])

    def test_f10(self):
        from vectordrive.ui.options import BY_KEY
        appr = BY_KEY['fao/z_approche']
        check(self, appr.tip)
        self.assertIn('Jamais pour les traversées', appr.tip)
        self.assertEqual(appr.default, 0.5)


if __name__ == '__main__':
    unittest.main()
