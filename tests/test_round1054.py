"""Round 1054 : demande du 15/11, 20 h 55 (deuxième partie) — le programme machine « fenetre centrale à la place du
dessin, rempli l'espace entre les 2 colonnes gauche et droite ». Retiré le 06/12 (round rfaocol : « une ancienne
instruction à oublier ») : le programme reste dans sa fenêtre, dans sa colonne."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'r1054.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QItemSelectionModel  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _posts  # noqa: E402

app = QApplication.instance() or QApplication([])


def named(toolpaths, setup, *, title: str = '', machine=None, stem: str = 'programme', box_mm=None):
    from vectordrive.cam.post import PostResult
    lines = ['%']
    for k, tp in enumerate(toolpaths):
        lines.append(f'N{10 * (k + 1)} T{k + 1} M6 ({tp.name})')
        for m in tp.moves:
            lines.append(f'G1 X{m.x:.3f} Y{m.y:.3f} Z{m.z:.3f}')
    lines.append('M30')
    return PostResult('\n'.join(lines) + '\n', [], '.nc', 'utf-8')


def spin(n=6):
    for _ in range(n):
        app.processEvents()


class InTheCentre(unittest.TestCase):

    def setUp(self):
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        self.posts = _posts.registered('essai', named)
        self.posts.__enter__()
        self.addCleanup(self.posts.__exit__, None, None, None)
        self.w = MainWindow()
        self.w.resize(1500, 900)
        self.w.show()
        spin()
        self.addCleanup(self.close)
        self.p, self.prog = self.w.cam_panel, self.w.program_panel
        doc = self.w.canvas.doc
        ids = []
        for r in ((0, 0, 20, 14), (30, 0, 12, 8)):
            sh = Shape(path=geom.Path([geom.rect(*r)]), tool=0)
            doc.add(sh)
            ids.append(sh.id)
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.post = 'essai'
        s.operations = [model.Operation(name=n, kind='gravure', tool_id=tool.id, items=[i], depth=0.2)
                        for n, i in zip(('Plaque avant', 'Contour arriere'), ids)]
        self.p._fill_posts()
        self.p.save(s)
        self.p.compute()
        self.center = getattr(self.w, 'program_center', None)
        self.assertIsNotNone(self.center, 'avant : le programme ne se met pas à la place du dessin')

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def test_never_in_place_of_the_drawing(self):
        """06/12 (rfaocol : « une ancienne instruction à oublier […] l'afficher à la place du canva ») : le programme ne
        va plus au centre — demandé, sa fenêtre montrée dans sa colonne, le dessin reste ; plus de ▣."""
        w = self.w
        self.assertFalse(self.center(True))
        spin()
        self.assertFalse(w.program_centered())
        self.assertEqual(w.stage.currentIndex(), 0)                         # le dessin
        self.assertTrue(w.canvas.isVisible())
        self.assertIs(w.dock_program.widget(), self.prog)
        self.assertFalse(w.dock_program.isHidden())                         # sa fenêtre, dans sa colonne
        self.assertIn('(Plaque avant)', self.prog.text.toPlainText())
        self.assertNotIn('center', self.prog.buttons)
        self.assertFalse(self.center(False))                                 # « faux » : rien
        self.assertFalse(w.dock_program.isHidden())

    def test_follows_the_chosen_operation(self):
        w = self.w
        w.show_program()
        spin()
        m = self.p.ops.selectionModel()
        m.select(self.p.ops.model().index(1, 0),
                 QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        spin()
        line = self.prog.follow_op()
        self.assertGreaterEqual(line, 0)
        self.assertIn('(Contour arriere)', self.prog.text.toPlainText().split('\n')[line])


if __name__ == '__main__':
    unittest.main()
