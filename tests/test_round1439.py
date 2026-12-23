"""Round rtauimp : un fichier importé dans le dessin en cours (Ctrl+I, glisser-déposer) n'apporte que ses calques ; quand
il avait des opérations d'usinage, la barre d'état le dit."""
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import registry  # noqa: E402
from vectordrive.ui.main_window import MainWindow  # noqa: E402

DIT = 'ne sont pas importés'
BEFORE = 'avant : outils et opérations du fichier importé perdus sans un mot'


class Importe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        self.w = MainWindow()
        self.addCleanup(self.ferme)
        self.w.canvas.doc.layers[0].items.append(Shape(path=geom.Path([geom.rect(0, 0, 9, 9)])))

    def ferme(self):
        self.w.modified = False
        self.w.close()

    def fichier(self, usinage):
        doc = Document()
        doc.layers[0].items.append(Shape(path=geom.Path([geom.rect(0, 0, 5, 5)])))
        if usinage:
            model.store(doc, model.CamSetup(tools=[model.CamTool()], operations=[model.Operation(name='Contour')]))
        p = self.tmp / f'piece{int(usinage)}.vdz'
        registry.save_document(doc, str(p))
        return str(p)

    def test_operations_dites(self):
        self.assertEqual(len(self.w._import_file(self.fichier(True))), 1)
        self.assertIn(DIT, self.w.statusBar().currentMessage(), BEFORE)

    def test_rien_a_dire(self):
        self.assertEqual(len(self.w._import_file(self.fichier(False))), 1)
        self.assertNotIn(DIT, self.w.statusBar().currentMessage())


if __name__ == '__main__':
    unittest.main()
