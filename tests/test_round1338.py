"""Round rtoutoui (« tout oui » du 12/12 soir) : « Origine (3D) » dans le ruban CAO 3D ; FAO 3D garde ses libellés
en 1920 px avec Segoe UI seule chargée (mesuré dans un processus à part : charger une police change la police de
remplacement des essais suivants du même processus) ; `Conic.circle_params` : plafond de 1 µm effectif au-delà de
r = 10 m."""
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtoutoui.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_round672 import full_hd, tab_index  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.geom import Conic, arc_conics  # noqa: E402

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
ff = F.find_font('Segoe UI')                             # Segoe UI seule, lue sur le poste (rien n'est installé)
if not ff or QFontDatabase.addApplicationFont(ff[0]) < 0:
    print(json.dumps(None)); sys.exit(0)
from tests.test_round672 import full_hd, tab_index
from vectordrive.ui.main_window import MainWindow
w = MainWindow()
out = {}
for title in ('FAO 3D', 'CAO 3D'):
    page = w.ribbon.page(tab_index(w.ribbon, title))
    ok = page.fit(full_hd())
    out[title] = [ok, [g.title.text() for g in page.groups() if g.iconic and not g.vacant]]
w.modified = False
w.close()
print(json.dumps(out))
'''


class SegoeOnly(unittest.TestCase):

    def test_fao3d_keeps_labels_with_segoe_ui_only(self):
        """Avant : 1901 px pour 1898 utiles, FAO 3D › Usinage 3D en icônes seules."""
        r = subprocess.run([sys.executable, '-B', '-c', PROBE, ROOT], capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=300, env=dict(os.environ), cwd=ROOT)
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith(('{', 'null'))]
        self.assertTrue(lines, r.stdout[-800:] + r.stderr[-1500:])
        res = json.loads(lines[-1])
        if res is None:
            self.skipTest('Segoe UI absente du poste')
        ok, iconic = res['FAO 3D']
        self.assertTrue(ok)
        self.assertEqual(iconic, [])
        self.assertTrue(res['CAO 3D'][0])                                  # CAO 3D tient (Origine (3D) en plus)


class Ribbons(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def where(self, key):
        r, a, out = self.w.ribbon, self.w.A[key], []
        for i in range(r.count()):
            p = r.page(i)
            if p is None or r.widget(i).property('te_layout') or r.widget(i).property('ribbon_custom'):
                continue
            out += [(r.tabText(i), g.title.text()) for g in p.groups() for b in g.buttons() if b.defaultAction() is a]
        return out

    def test_origin_in_cao3d_views(self):
        """Avant : « Origine (3D) » dans aucun ruban (seulement le panneau de la vue 3D)."""
        self.assertEqual(self.where('v3d_origin'), [('Vue 3D', 'Affichage'), ('CAO 3D', 'Vues 3D')])   # 20/12
        self.assertTrue(self.w.action_places()['v3d_origin'].startswith('Vue 3D (en 3D) › Affichage'))
        r = self.w.ribbon
        self.assertTrue(r.page(tab_index(r, 'CAO 3D')).fit(full_hd()))
        self.assertEqual(self.where('anim_3d'), [('Vue 3D', 'Outils'), ('CAO 3D', 'Vues 3D')])

    def test_short_ribbon_labels_same_commands(self):
        """Libellés courts dans le ruban seulement ; les deux commandes restent dans FAO 3D › Usinage 3D."""
        A = self.w.A
        for k, short, name in (('cam3d_pocket', 'Poche au fond', 'Poche jusqu\'au fond'),
                               ('cam3d_contours', 'Contours → dessin', 'Contours dans le dessin')):
            self.assertEqual(self.where(k), [('FAO 3D', 'Usinage 3D')], k)
            self.assertEqual(A[k].property('ribbon_text'), short)
            self.assertEqual(A[k].text(), name)                            # menus, recherche, F10 : le nom complet
            self.assertEqual(A[k].iconText(), short)
            page = self.w.ribbon.page(tab_index(self.w.ribbon, 'FAO 3D'))
            b = next(b for g in page.groups() for b in g.buttons() if b.defaultAction() is A[k])
            self.assertEqual(b.text(), short)
            en = A[k].isEnabled()                                          # Qt remet le texte au bouton à chaque
            A[k].setEnabled(not en)                                        # changement de l'action (relecture)
            A[k].setEnabled(en)
            self.assertEqual(b.text(), short, k)
            tip = A[k].toolTip()
            A[k].setToolTip(tip + ' ')
            A[k].setToolTip(tip)
            self.assertEqual(b.text(), short, k)
        places = self.w.action_places()
        self.assertIn('FAO 3D', places['cam3d_pocket'])
        from vectordrive.ui import fav_search as FS
        self.assertTrue(FS.places(self.w, 'cam3d_contours'))                # recherche de commande : trouvée


def deviation(s, c, r, ts=None):
    ts = ts if ts is not None else [i / 128 for i in range(129)]
    return max(abs(math.dist(c, s.point(t)) - r) for t in ts)


class CircleCapBeyond10m(unittest.TestCase):

    def test_kept_arcs_within_cap(self):
        """Arcs de 12 m à 1 km au poids arrondi : un arc gardé reste à 1 µm au plus de son cercle aux points
        contrôlés (t = 0,25, 0,5, 0,75 ; ailleurs 1,35 µm au plus). Avant : tol·r (1e-7·r) l'emportait sur le
        plafond, jusqu'à 0,1 mm d'écart admis à 1 km."""
        rnd = random.Random(1212)
        kept = refused = 0
        for _ in range(600):
            r = 10 ** rnd.uniform(4.1, 6)
            s = arc_conics((rnd.uniform(-3e3, 3e3), rnd.uniform(-3e3, 3e3)), r, r, rnd.uniform(0, 360),
                           rnd.uniform(0.2, 40))[0]
            t = Conic(s.p0, s.p1, s.p2, s.w * (1 + rnd.choice((1e-8, -1e-7, 1e-7, 1e-6))))
            got = t.circle_params()
            if got is None:
                refused += 1
                continue
            kept += 1
            c, rr = got[0], got[1]
            self.assertLessEqual(deviation(t, c, rr, (0.25, 0.5, 0.75)), geom.ARC_SHAPE_MAX * (1 + 1e-6), r)
            self.assertLess(deviation(t, c, rr), 1.35 * geom.ARC_SHAPE_MAX, r)
        self.assertGreater(kept, 300)
        self.assertGreater(refused, 0)

    def test_flat_ellipse_refused(self):
        """Arc d'ellipse de 50 m × 49,9999 m, 10° : 1,5 µm de son cercle ; avant : pris pour un arc."""
        s = arc_conics((0, 0), 50000, 49999.9, 80, 10)[0]
        self.assertIsNone(s.circle_params())

    def test_exact_big_arcs_kept(self):
        """Arcs exacts de 10 m à 1 km : toujours reconnus, même centre et même rayon."""
        rnd = random.Random(10)
        for _ in range(300):
            cx, cy, r = rnd.uniform(-5e3, 5e3), rnd.uniform(-5e3, 5e3), 10 ** rnd.uniform(4, 6)
            sweep = rnd.choice((-1, 1)) * rnd.uniform(0.05, 360)
            for s in arc_conics((cx, cy), r, r, rnd.uniform(0, 360), sweep):
                c, rr, _a0, _sw = s.circle_params()
                self.assertLess(math.dist(c, (cx, cy)), 1e-8 * r)
                self.assertLess(abs(rr - r), 1e-8 * r)

    def test_small_true_arc_kept(self):
        """Grand arc vrai au poids à peine arrondi (20 m, 1e-8) : gardé, comme avant."""
        s = arc_conics((0, 0), 20000, 20000, 30, 20)[0]
        self.assertIsNotNone(Conic(s.p0, s.p1, s.p2, s.w * (1 + 1e-8)).circle_params())


if __name__ == '__main__':
    unittest.main()
