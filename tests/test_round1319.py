"""Round rfuzz (campagne de nuit du 09/12 : « invest debug improve until 4.30am ») : les défauts trouvés par le banc
qui déclenche toutes les commandes dans tous les contextes — un essai par correction."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfuzz.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import Qt, qInstallMessageHandler  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

app = QApplication.instance() or QApplication([])


class QtMessages:
    """Les messages de Qt (avertissements) relevés le temps d'un bloc."""

    def __enter__(self):
        self.got = []
        self.previous = qInstallMessageHandler(lambda _mode, _ctx, msg: self.got.append(msg))
        return self.got

    def __exit__(self, *exc):
        qInstallMessageHandler(self.previous)
        return False


class FullScreenClose(unittest.TestCase):
    """Le ✕ des fenêtres en plein écran : sa feuille de style est lue par Qt."""

    def test_the_style_sheet_parses(self):
        from vectordrive.ui import fullclose
        d = QDialog()
        self.addCleanup(d.deleteLater)
        d.resize(400, 300)
        with QtMessages() as got:
            d.setWindowState(Qt.WindowState.WindowFullScreen)
            d.show()
            self.assertTrue(fullclose.update(d))
            app.processEvents()
            d.grab()
            d.close()
        self.assertIsNotNone(fullclose.button_of(d))
        self.assertEqual([m for m in got if 'stylesheet' in m], [],
                         'avant : « Could not parse stylesheet » — une accolade en trop, le ✕ sans fond ni survol')
        self.assertEqual(fullclose.STYLE.count('{'), fullclose.STYLE.count('}'))


class RenameTwice(unittest.TestCase):
    """Renommer une opération (F2, clic droit › Renommer) pendant que son nom se modifie déjà dans sa cellule."""

    def setUp(self):
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self.clean)
        w.show()
        sh = Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0)
        w.canvas.doc.add(sh)
        w.canvas.select([sh])
        self.p = w.cam_panel
        self.op = self.p.new_operation('decoupe', exec_dialog=False)
        self.p._select_row(self.p.ops, 0)
        app.processEvents()

    def clean(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def test_the_open_editor_is_kept(self):
        from PySide6.QtWidgets import QTableWidget
        p = self.p
        with QtMessages() as got:
            self.assertTrue(p.edit_op_name(0))
            self.assertFalse(p.rename_op())                                  # la 2e fois : rien de changé tout de suite
            self.assertTrue(p.edit_op_name(0))
        self.assertEqual(p.ops.state(), QTableWidget.State.EditingState)     # l'éditeur ouvert est toujours là
        self.assertEqual([m for m in got if 'edit' in m], [],
                         'avant : « edit: editing failed » — l’édition redemandée à Qt pendant qu’elle est en cours')
        self.assertEqual(self.p.setup().operations[0].id, self.op.id)        # et l'opération n'a pas bougé


if __name__ == '__main__':
    unittest.main()
