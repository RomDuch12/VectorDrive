"""Round tau4 : relecture du round 1218 (réimport des process de TauDrive, demande du 01/12) — la fiche (prix,
adresse) comparée, modèle supprimé dit tel quel, « répété dans l'import » vu aussi pour un outil qui en remplace un,
Importer un dossier à la même règle, dossier choisi après l'import direct, environnement des essais de 1218 rétabli.

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtau4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import toollib  # noqa: E402
from vectordrive.cam import templates as TPL  # noqa: E402

LAITON = {'name': 'Laiton poli', 'power_percent': 80.0, 'frequency_khz': 30.0, 'pulse_width_ns': 200,
          'speed_mm_min': 120000.0, 'passes': 1, 'hatch_mm': 0.5, 'tool_number': 2, 'folder': 'Laiton'}
NAME = 'TauDrive/Laiton / Laiton poli'
KEYS = ('VECTORDRIVE_CAM_TEMPLATES', 'VECTORDRIVE_TOOLS')


def write(folder, name, data) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    p.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return p


class Env(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._env = {k: os.environ.get(k) for k in KEYS}
        os.environ['VECTORDRIVE_CAM_TEMPLATES'] = os.path.join(self.dir, 'modeles_fao')
        os.environ['VECTORDRIVE_TOOLS'] = os.path.join(self.dir, 'outils', 'tools.json')
        self.addCleanup(self.restore)

    def restore(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def dialog(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(None, path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        return dlg

    def first_import(self):
        dlg = self.dialog()
        self.path = write(self.dir, 'atelier.process.json', {'recipes': [LAITON]})
        dlg.import_file(str(self.path))
        return dlg, next(t for t in dlg.mine if t.kind == 'laser')

    def again(self, dlg, power=55.0):
        write(self.dir, 'atelier.process.json', {'recipes': [dict(LAITON, power_percent=power)]})
        dlg.import_file(str(self.path))
        return [t for t in dlg.mine if t.kind == 'laser']


class Reimport(Env):
    def test_price_typed_since_is_kept(self):                               # point 1
        dlg, mine = self.first_import()
        mine.catalog['prix'] = '12,50 €'
        mine.catalog['url'] = 'https://exemple.invalid/laser'
        dlg.persist()
        lasers = self.again(dlg)
        self.assertIn(mine, lasers, 'avant : la fiche ignorée, le prix perdu au réimport')
        self.assertEqual(mine.catalog['prix'], '12,50 €')
        self.assertIn('retouché ou copié depuis l’import, gardé', dlg.info.text())

    def test_reimport_without_template_replaces_the_unchanged_tool(self):  # point 2 (rtaup : sans modèle)
        dlg, mine = self.first_import()                 # rtaup : plus de modèle ; l'outil resté tel quel, remplacé
        self.assertEqual(TPL.user_templates(), {})
        lasers = self.again(dlg)
        self.assertNotIn(mine, lasers)
        text = dlg.info.text()
        self.assertNotIn('modèle introuvable', text)
        self.assertNotIn('retouché ou copié', text, 'avant : « retouché ou copié » pour un modèle supprimé')

    def test_direct_reimport_selects_the_folder_used(self):                   # point 5
        dlg, mine = self.first_import()
        toollib.set_folder([mine], 'Rangés')
        dlg.persist()
        lasers = self.again(dlg)
        self.assertEqual([t.folder for t in lasers], ['Rangés'])
        self.assertEqual(dlg.selected_folder(), 'Rangés', 'avant : le dossier « atelier », vide')

    def test_import_folder_applies_the_same_rule(self):                       # point 4
        root = pathlib.Path(self.dir) / 'process'
        root.mkdir()
        write(root, 'atelier.process.json', {'recipes': [LAITON]})
        dlg = self.dialog()
        dlg.import_folder(root, replace=False)
        old = next(t for t in dlg.mine if t.kind == 'laser')
        write(root, 'atelier.process.json', {'recipes': [dict(LAITON, power_percent=55.0)]})
        dlg.import_folder(root, replace=False)                                  # « Ajouter à côté »
        lasers = [t for t in dlg.mine if t.kind == 'laser']
        self.assertEqual([t.power for t in lasers], [55.0], 'avant : l’ancien gardé à côté')
        self.assertNotIn(old, dlg.mine)
        self.assertEqual(TPL.user_templates(), {})                              # rtaup : plus de modèle
        retouched = lasers[0]                                                   # un retouché, lui, reste
        retouched.power = 70.0
        dlg.persist()
        dlg.import_folder(root, replace=False)
        self.assertIn(retouched, dlg.mine)
        self.assertIn('retouché ou copié depuis l’import, gardé', dlg.info.text())


class Preview(Env):
    def test_repeated_in_the_import_even_when_it_replaces(self):            # point 3
        dlg, mine = self.first_import()
        write(self.dir, 'atelier.process.json', {'recipes': [dict(LAITON, power_percent=55.0),
                                                             dict(LAITON, power_percent=55.0)]})
        imp = dlg.import_preview(*toollib.import_files([str(self.path)]), exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        first, second = [t for ts in imp.imported.values() for t in ts]
        self.assertIn(first.id, imp.updates)
        self.assertIn(second.id, imp.dups, 'avant : le second, répété, coché comme mise à jour')
        self.assertNotIn(second.id, imp.updates)
        self.assertNotIn(second.id, imp.checked_ids())


class TestsOf1218(unittest.TestCase):
    def test_environment_is_restored_after_the_retouched_essays(self):     # point 6
        from tests import test_round1218 as T
        before = {k: os.environ.get(k) for k in KEYS}
        names = [n for n in unittest.TestLoader().getTestCaseNames(T.Reimport) if n.startswith('test_retouched')]
        result = unittest.TestResult()
        unittest.TestSuite(T.Reimport(n) for n in names).run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        self.assertEqual({k: os.environ.get(k) for k in KEYS}, before,
                         'avant : setUp rappelé dans la boucle, les variables laissées sur un dossier temporaire')


if __name__ == '__main__':
    unittest.main()
