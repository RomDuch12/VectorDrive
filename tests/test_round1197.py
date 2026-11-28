"""Round 1197 (consolidation des essais) : les essais des icônes semblables (1195) et de l'export des paramètres (257)
ne dépendent plus de ce qu'un essai d'avant laisse — variantes d'icônes faites à la volée, bibliothèque remplie."""
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'r1197.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


class Lookalikes(unittest.TestCase):
    KEYS = ('zz_r1197_a', 'zz_r1197_b')

    def tearDown(self):
        from vectordrive.ui import icons
        for k in self.KEYS:
            icons.ICONS.pop(k, None)
            icons._A_LA_VOLEE.pop(k, None)

    def test_on_the_fly_variants_left_by_an_earlier_test_are_ignored(self):
        from vectordrive.ui import icons
        from tests import test_round1195 as t1195
        for k in self.KEYS:                      # deux variantes à la volée identiques à « new » (cas extrême)
            icons._A_LA_VOLEE[k] = ('new', 'Z', 'accent', 't')
            icons.ICONS[k] = icons.ICONS['new']
        t1195.Commands('test_no_two_lookalike_icons').test_no_two_lookalike_icons()   # ne lève pas


class ParamsEnv(unittest.TestCase):
    def test_library_isolated_in_the_test_folder(self):
        from vectordrive.ui import symbols
        from tests import test_round257 as t257
        with tempfile.TemporaryDirectory() as d:
            before = os.environ.get('VECTORDRIVE_BIBLIOTHEQUE')
            with t257.TestParams('test_export_import_roundtrip').env(d):
                self.assertEqual(os.environ.get('VECTORDRIVE_BIBLIOTHEQUE'), str(pathlib.Path(d) / 'bibliotheque'))
                self.assertEqual(symbols.library_root(), pathlib.Path(d) / 'bibliotheque')
            self.assertEqual(os.environ.get('VECTORDRIVE_BIBLIOTHEQUE'), before)


if __name__ == '__main__':
    unittest.main()
