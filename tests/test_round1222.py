"""Round tau5 : relecture du round 1220 (réimport des process de TauDrive, demande du 01/12) — deux process de même
nom dans deux dossiers de TauDrive ne sont pas des doublons ; la question d'Importer un dossier dit la mise à jour.

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtau5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import toollib  # noqa: E402

POLI = {'name': 'Poli', 'power_percent': 80.0, 'frequency_khz': 30.0, 'pulse_width_ns': 200,
        'speed_mm_min': 120000.0, 'passes': 1, 'hatch_mm': 0.5, 'tool_number': 2}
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


class Duplicates(Env):
    """Point 1 : « Laiton/Poli » et « Inox/Poli » ont le même nom d'outil (« Laser — Poli ») sans être le même."""

    def test_same_name_in_two_taudrive_folders_is_not_repeated(self):
        dlg = self.dialog()
        p = write(self.dir, 'atelier.process.json', {'recipes': [dict(POLI, folder='Laiton'),
                                                                 dict(POLI, folder='Inox', power_percent=40.0)]})
        imp = dlg.import_preview(*toollib.import_files([str(p)]), exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        laiton, inox = [t for ts in imp.imported.values() for t in ts]
        self.assertEqual(laiton.name, inox.name)
        self.assertEqual(imp.dups, {}, 'avant : « Inox/Poli » vu répété, décoché')
        self.assertEqual(set(imp.checked_ids()), {laiton.id, inox.id})
        again = write(self.dir, 'bis.process.json', {'recipes': [dict(POLI, folder='Laiton'),
                                                                dict(POLI, folder='Laiton')]})
        imp2 = dlg.import_preview(*toollib.import_files([str(again)]), exec_dialog=False)
        self.addCleanup(imp2.deleteLater)
        self.assertEqual(len(imp2.dups), 1)                                      # le même process : répété

    def test_other_folder_already_in_my_tools_is_not_a_duplicate(self):
        dlg = self.dialog()
        dlg.import_file(str(write(self.dir, 'inox.process.json', {'recipes': [dict(POLI, folder='Inox')]})))
        p = write(self.dir, 'laiton.process.json', {'recipes': [dict(POLI, folder='Laiton')]})
        imp = dlg.import_preview(*toollib.import_files([str(p)]), exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        self.assertEqual(imp.dups, {}, 'avant : « déjà dans Mes outils : Laser — Poli (inox) »')
        plain = write(self.dir, 'fraises.json', [{'name': 'Laser — Poli', 'kind': 'laser', 'diameter': 0.03}])
        imp2 = dlg.import_preview(*toollib.import_files([str(plain)]), exec_dialog=False)
        self.addCleanup(imp2.deleteLater)
        self.assertEqual(len(imp2.dups), 1)                                      # un outil ordinaire : doublon


class FolderQuestion(Env):
    """Point 2 : « Ajouter à côté » dit que les outils d'un import d'avant restés tels quels sont mis à jour."""

    def test_add_beside_says_the_update(self):
        root = pathlib.Path(self.dir) / 'process'
        root.mkdir()
        write(root, 'atelier.process.json', {'recipes': [dict(POLI, folder='Laiton')]})
        dlg = self.dialog()
        imported, _n, _e = toollib.import_tree(root)
        make = getattr(dlg, '_clash_box', None)
        self.assertIsNotNone(make, 'avant : la question ne dit rien de la mise à jour')
        box, rep = make(['atelier'], imported)
        self.addCleanup(box.deleteLater)
        side = next(b for b in box.buttons() if b.text() == 'Ajouter à côté')
        self.assertIn('sont mis à jour', side.toolTip())
        self.assertIn('sont mis à jour', box.informativeText())
        self.assertEqual(box.buttonRole(rep), QMessageBox.ButtonRole.AcceptRole)
        plain = pathlib.Path(self.dir) / 'fraises'
        plain.mkdir()
        write(plain, 'f.json', [{'name': 'F1', 'diameter': 1.0}])
        box2, _rep = make(['f'], toollib.import_tree(plain)[0])
        self.addCleanup(box2.deleteLater)
        self.assertEqual(box2.informativeText(), '')                              # sans process : rien à dire


if __name__ == '__main__':
    unittest.main()
