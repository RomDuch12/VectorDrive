"""Round rrub3d2 (contrôle final du 12/12) : les rubans FAO 3D et FAO 2D gardent leurs libellés en 1920 px avec les
polices de Windows chargées (Calibri, Segoe UI, Arial), mesurés dans un processus à part : charger une police dans Qt
change la police de remplacement de tous les essais suivants du même processus (c'est ainsi que test_round36, avant
test_round694, l'a montré)."""
import os
import subprocess
import sys
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrub3d2.ini'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_round672 import tab_index  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROBE = r'''
import os, sys, json
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
sys.path.insert(0, sys.argv[1])
import tests  # noqa: F401  (réglages et dossiers d'essais)
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
app = QApplication.instance() or QApplication([])
from vectordrive.core import fonts as F
loaded = 0
for name in ('Calibri', 'Segoe UI', 'Arial'):           # comme test_round36 (crénage), qui l'a montré
    ff = F.find_font(name)
    if ff and QFontDatabase.addApplicationFont(ff[0]) >= 0:
        loaded += 1
if not loaded:
    print(json.dumps(None)); sys.exit(0)
from tests.test_round672 import full_hd, tab_index
from vectordrive.ui.main_window import MainWindow
w = MainWindow()
out = {}
for title in ('FAO 3D', 'FAO 2D'):
    page = w.ribbon.page(tab_index(w.ribbon, title))
    ok = page.fit(full_hd())
    out[title] = [ok, [g.title.text() for g in page.groups() if g.iconic]]
w.modified = False
w.close()
print(json.dumps(out))
'''


class TestWindowsFonts(unittest.TestCase):

    def test_fao_ribbons_keep_labels_with_windows_fonts(self):
        """Avant : FAO 3D › Usinage 3D en icônes seules (troisième colonne de petits boutons)."""
        import json
        env = dict(os.environ)
        r = subprocess.run([sys.executable, '-B', '-c', PROBE, ROOT], capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=300, env=env, cwd=ROOT)
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith(('{', 'null'))]
        self.assertTrue(lines, r.stdout[-800:] + r.stderr[-1500:])
        res = json.loads(lines[-1])
        if res is None:
            self.skipTest('polices de Windows absentes')
        for title, (ok, iconic) in res.items():
            self.assertTrue(ok, title)
            self.assertEqual(iconic, [], title)


class TestPlaces(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def test_local_projection_in_fao_2d_only(self):
        r, A = self.w.ribbon, self.w.A

        def acts(title):
            return [b.defaultAction() for g in r.page(tab_index(r, title)).groups() for b in g.buttons()]
        self.assertIn(A['cam_local_projection'], acts('FAO 2D'))
        self.assertNotIn(A['cam_local_projection'], acts('FAO 3D'))
        self.assertIn(A['cam_project'], acts('FAO 3D'))
        self.assertNotIn(A['cam_project'], acts('FAO 2D'))


if __name__ == '__main__':
    unittest.main()
