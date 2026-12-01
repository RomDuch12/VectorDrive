"""Round tau6 : relecture du round 1222 (process de TauDrive, demande du 01/12) — la question d'Importer un dossier dit
la mise à jour pour les deux boutons ; la liste comparée d'un outil ordinaire n'est pas recopiée.

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtau6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402

POLI = {'name': 'Poli', 'power_percent': 80.0, 'frequency_khz': 30.0, 'tool_number': 2, 'folder': 'Laiton'}
KEYS = ('VECTORDRIVE_CAM_TEMPLATES', 'VECTORDRIVE_TOOLS')


def write(folder, name, data) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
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


class FolderQuestion(Env):
    def test_update_is_said_for_both_buttons(self):                         # point 1
        root = pathlib.Path(self.dir) / 'process'
        root.mkdir()
        write(root, 'atelier.process.json', {'recipes': [POLI]})
        box, _rep = self.dialog()._clash_box(['atelier'], toollib.import_tree(root)[0])
        self.addCleanup(box.deleteLater)
        text = box.informativeText()
        self.assertIn('Avec « Remplacer » comme avec « Ajouter à côté »', text,
                      'avant : dit pour « Ajouter à côté » seul')
        self.assertIn('sont mis à jour', text)
        self.assertIn('« Ajouter à côté » garde les outils retouchés ou copiés', text)
        side = next(b for b in box.buttons() if b.text() == 'Ajouter à côté')
        self.assertTrue(side.toolTip().startswith('Ajouter à côté : '), 'avant : la bulle ne nommait pas le bouton')


class Comparable(Env):
    def test_ordinary_tool_compares_the_list_itself(self):                    # point 3
        dlg = self.dialog()
        p = write(self.dir, 'atelier.process.json', {'recipes': [POLI]})
        imp = dlg.import_preview(*toollib.import_files([str(p)]), exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        pool = [model.CamTool(name='F1', diameter=1.0)]
        self.assertIs(imp._comparable(model.CamTool(name='F2', diameter=2.0), pool), pool, 'avant : une copie')
        laser = next(iter(imp.tools.values()))
        self.assertEqual(imp._comparable(laser, pool), pool)                     # (un outil ordinaire : comparable)


if __name__ == '__main__':
    unittest.main()
