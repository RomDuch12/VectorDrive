"""Round rsurz2 (relecture du round 1250) : les bulles des deux Z de sécurité et de l'approche disent vrai.

Une fiche machine TypeEdit (.MAH) relève les traversées à sa hauteur entre contours (Zp) et arrête la descente rapide à
son approche (Zg) quand elles sont plus hautes que celles de l'opération ; les bulles le disent (formulaire d'opération
et F10), et ne promettent plus que « tous les programmes machine » suivent le Z haut. L'entrée 1250 du journal ne cite
plus de fichier ni de numéro de cas de l'atelier. Le post SimPL du plugin (avertissement par programme, remontées sous
Zp, liaisons basses) a ses propres essais (`tests/test_datron_surz.py` du plugin)."""
import os
import pathlib
import re
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam.model import Operation  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parent.parent


class OperationTips(unittest.TestCase):
    def test_no_false_promise(self):
        from vectordrive.ui import cam_panel as CP
        high = CP.HEIGHT_TIPS['safe_z']
        self.assertNotIn('Tous les programmes machine', high)
        self.assertNotIn('toute remontée verticale s’y fait', high)
        self.assertIn('remonte en rapide avant de traverser', high)

    def test_machine_floors_said(self):
        from vectordrive.ui import cam_panel as CP
        for name in ('safe_z', 'safe_z_faced'):
            self.assertIn('hauteur entre contours (Zp)', CP.HEIGHT_TIPS[name])
            self.assertIn('relève', CP.HEIGHT_TIPS[name])
        self.assertIn('(Zg)', CP.HEIGHT_TIPS['clear_z'])
        self.assertIn('la plongée continue en avance', CP.HEIGHT_TIPS['clear_z'])
        self.assertIn('ne sert jamais aux traversées', CP.HEIGHT_TIPS['clear_z'])      # le reste, inchangé

    def test_form_shows_them(self):
        from vectordrive.ui import cam_panel as CP
        d = CP.FieldsDialog(None, 'essai', Operation(kind='gravure'))
        self.addCleanup(d.deleteLater)
        for name in ('safe_z', 'safe_z_faced', 'clear_z'):
            self.assertEqual(d.widgets[name].toolTip(), CP.HEIGHT_TIPS[name])
        self.assertIn('(Zp)', d.widgets['safe_z'].toolTip())


class F10Tips(unittest.TestCase):
    def test_floors_said(self):
        from vectordrive.ui.options import BY_KEY
        high, low, appr = BY_KEY['fao/z_degagement'], BY_KEY['fao/z_surface'], BY_KEY['fao/z_approche']
        self.assertNotIn('pour toutes les machines', high.tip)
        for f in (high, low):
            self.assertIn('hauteur entre contours (Zp)', f.tip)
        self.assertIn('Jamais pour les traversées', appr.tip)
        self.assertIn('(Zg)', appr.tip)
        self.assertIn('usinées', low.label)
        self.assertEqual((high.default, low.default, appr.default), (2.0, 0.2, 0.5))


class Journal(unittest.TestCase):
    def test_entry_1250_without_shop_files(self):
        path = ROOT / 'JOURNAL.md'
        if not path.exists():
            self.skipTest('journal absent')
        s = path.read_text(encoding='utf-8')
        i = s.find('## Round 1250 — ')
        if i < 0:
            self.skipTest('entrée 1250 absente')
        j = s.find('\n## Round ', i + 10)
        entry = s[i:j if j > 0 else len(s)]
        self.assertIn('un module de gravure de l’atelier', entry)
        self.assertIn('`Zp` de la fiche (la fiche machine : 0,5 mm)', entry)
        self.assertIn('un second module de l’atelier', entry)
        self.assertIn('Cas réel (', entry)
        self.assertIsNone(re.search(r'`[^`]*\.MAH`', entry))
        self.assertIsNone(re.search(r'`[^`]*\.simpl`', entry, re.I))
        self.assertIsNone(re.search(r'\b\d{6}\b', entry))                  # aucun numéro de cas


if __name__ == '__main__':
    unittest.main()
