"""Round rfix (12/12) : deux essais anciens tombés au contrôle final de la série 1320-1328.

- l'écrivain d'un format écrit directement reçoit le chemin tel qu'il a été demandé (essai du round 218) ;
- « Mesurer une distance (3D) » garde son nom et prend un libellé de bouton court : l'onglet FAO 3D garde tous ses
  libellés en 1920 px, et son groupe « Clic dans la vue » n'est pas plus large qu'avant la commande (round 694)."""
import os
import pathlib
import tempfile
import types
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfix.ini'))

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core.document import Document  # noqa: E402
from vectordrive.io import registry  # noqa: E402

app = QApplication.instance() or QApplication([])


class DirectWriter(unittest.TestCase):
    """Un format hors de l'enregistrement sûr : son écrivain reçoit le chemin demandé, sans réécriture."""

    def fmt(self, got):
        return types.SimpleNamespace(key='essai_rfix', writer=lambda doc, path: got.append(path))

    def test_path_as_given(self):
        self.assertNotIn('essai_rfix', registry.SAFE_WRITE)
        for given in ('C:/b.ess', 'C:\\b.ess', 'dossier/sous/b.ess', 'b.ess', '//serveur/partage/b.ess'):
            got = []
            registry._write_safely(self.fmt(got), Document(), given)
            self.assertEqual(got, [given])
            self.assertIs(type(got[0]), str)

    def test_pathlike_becomes_str(self):
        got = []
        registry._write_safely(self.fmt(got), Document(), pathlib.Path('C:/b.ess'))
        self.assertEqual(got, [str(pathlib.Path('C:/b.ess'))])
        self.assertIs(type(got[0]), str)

    def test_safe_formats_still_written_aside(self):
        """Un format de l'enregistrement sûr écrit toujours à côté, puis est mis en place."""
        d = tempfile.mkdtemp()
        target = os.path.join(d, 'a.vdz')
        seen = []

        def writer(doc, path):
            seen.append(path)
            pathlib.Path(path).write_bytes(b'x')

        key = sorted(registry.SAFE_WRITE)[0]
        registry._write_safely(types.SimpleNamespace(key=key, writer=writer), Document(), target)
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(os.path.normcase(os.path.abspath(seen[0])), os.path.normcase(os.path.abspath(target)))
        self.assertEqual(os.path.basename(seen[0]), 'a.vdz')
        self.assertEqual(pathlib.Path(target).read_bytes(), b'x')
        self.assertEqual(os.listdir(d), ['a.vdz'])


class RibbonLabel(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()

    def tearDown(self):
        self.w.modified = False
        self.w.close()

    def group(self):
        from tests.test_round672 import tab_index
        w = self.w
        page = w.ribbon.page(tab_index(w.ribbon, 'FAO 3D'))
        return page, next(g for g in page.groups() if g.title.text() == 'Clic dans la vue')

    def test_name_kept_label_short(self):
        a = self.w.A['cam3d_measure']
        self.assertEqual(a.text(), 'Mesurer une distance (3D)')          # menus, recherche de commande, raccourcis
        self.assertEqual(a.iconText(), 'Mesurer (3D)')                    # boutons
        page, g = self.group()
        b = next(b for b in g.buttons() if b.defaultAction() is a)
        self.assertEqual(b.text().replace('\n', ' '), 'Mesurer (3D)')
        a.setChecked(True)                                               # un changement de l'action ne rend pas le long
        a.setChecked(False)
        self.assertEqual(b.text().replace('\n', ' '), 'Mesurer (3D)')

    def test_group_not_wider_than_before(self):
        """Le bouton de mesure ne fixe pas la largeur du groupe : la retirer ne le rétrécit pas."""
        from tests.test_round672 import full_hd
        page, g = self.group()
        for x in page.groups():
            x.set_compact(False)
            x.set_iconic(False)
        with_measure = g.expanded_width()
        a = self.w.A['cam3d_measure']
        b = next(b for b in g.buttons() if b.defaultAction() is a)
        others = max(x.sizeHint().width() for x in g.buttons() if x is not b)
        self.assertLessEqual(b.sizeHint().width(), others)
        self.assertGreater(with_measure, 0)
        self.assertTrue(page.fit(full_hd()))
        self.assertFalse(any(x.iconic for x in page.groups()))


if __name__ == '__main__':
    unittest.main()
