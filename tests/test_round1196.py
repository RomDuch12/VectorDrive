"""Round 1196 (demande du 28/11 : « … proposer l'export png le même que ND; ») : l'image PNG du programme comme
NeoDrive l'exporte — sur fond gris, la légende « ■ opération — outil [référence] » à la couleur de chaque outil, le
brut en pointillés avec ses cotes, le dessin usiné en traits fins, les parcours à la couleur de leur outil, sans les
rapides — et le bouton « PNG… » de la fenêtre du programme qui l'écrit."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsimpl2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : pas d’image PNG du programme comme celle de NeoDrive'


def module():
    try:
        from vectordrive.cam import program_png
    except ImportError:
        program_png = None
    return program_png


def drawing(doc=None):
    """Deux carrés, deux outils (le second avec sa référence), un contour sur chacun, et une opération de plugin
    (instruction « externe ») qui dit son outil : ([parcours], réglages FAO, dessin)."""
    doc = doc or Document()
    for x in (0, 40):
        pts = [(x, 0), (x + 20, 0), (x + 20, 20), (x, 20)]
        doc.layers[0].items.append(Shape(path=geom.Path([geom.polyline(pts, closed=True)])))
    t1 = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, step_down=0.5, number=1, cut_length=10)
    t2 = model.CamTool(name='Cyl 3', kind='fraise', diameter=3.0, step_down=0.5, number=2, cut_length=10,
                       ref='0068803E')
    s = model.CamSetup(tools=[t1, t2])
    ids = [it.id for it in doc.layers[0].items]
    s.operations = [model.Operation(name='Avant', kind='contour', side='exterieur', tool_id=t1.id, depth=1.0,
                                    items=[ids[0]]),
                    model.Operation(name='Arrière', kind='contour', side='exterieur', tool_id=t2.id, depth=1.0,
                                    items=[ids[1]])]
    tps = [strategies.compute(doc, s, op) for op in s.operations]
    info = {'provider': 'essai', 'ref': 'x', 'label': 'Taraudage', 'tool': 'Thr M4 [0068420A]'}
    ext = model.Operation(kind='instruction', instruction='externe', name='Taraudage', params=info)
    s.operations.append(ext)
    tps.append(model.Toolpath(op_id=ext.id, tool_id='', name='Taraudage',
                              cycles=[{'kind': 'instruction', 'name': 'externe', 'params': dict(info)}]))
    question = model.Operation(kind='instruction', instruction='question', name='Question')
    s.operations.append(question)
    tps.append(strategies.compute(doc, s, question))
    return tps, s, doc


class Image(unittest.TestCase):

    def setUp(self):
        self.P = module()
        self.assertIsNotNone(self.P, BEFORE)

    def test_the_legend_like_neodrive(self):
        tps, s, _d = drawing()
        rows = self.P.legend(tps, s)
        self.assertEqual([(r['op'], r['tool']) for r in rows],
                         [('Avant', 'Fraise 2'), ('Arrière', 'Cyl 3 [0068803E]'), ('Taraudage', 'Thr M4 [0068420A]')])
        tint = self.P.colors(rows)
        self.assertEqual(list(tint.values()), list(self.P.PALETTE[:3]))           # la palette de NeoDrive
        self.assertLess(self.P.ink('#89b4fa').lightness(), QColor('#89b4fa').lightness())   # assombrie (papier)
        # un fournisseur dont le 'tool' n'est qu'un identifiant donne le libellé lisible (`tool_label`, facultatif)
        from vectordrive.cam import external

        class Provider:
            def tool_label(self, tool):
                return 'Taraud M4 [0068420A]' if tool == 'Thr M4 [0068420A]' else None
        with mock.patch.object(external, 'providers', lambda: {'essai': Provider()}):
            self.assertEqual(self.P.legend(tps, s)[-1]['tool'], 'Taraud M4 [0068420A]')
        with mock.patch.object(external, 'providers', lambda: {'essai': object()}):
            self.assertEqual(self.P.legend(tps, s)[-1]['tool'], 'Thr M4 [0068420A]')     # sans : tel quel

    def test_the_picture(self):
        tps, s, _d = drawing()
        box = (-5.0, -5.0, -3.0, 65.0, 25.0, 0.0)
        img = self.P.render(tps, s, box=box, drawing=[[(0, 0), (20, 0), (20, 20)]])
        self.assertIsInstance(img, QImage)
        self.assertEqual(img.width(), self.P.WIDTH)
        self.assertEqual(img.pixelColor(1, img.height() - 2).name(), self.P.BACKGROUND)   # le fond gris
        seen = {img.pixelColor(x, y).name() for x in range(0, img.width(), 3) for y in range(0, img.height(), 3)}
        for key in ('#89b4fa', '#a6e3a1'):                                        # les deux outils, assombris
            self.assertIn(self.P.ink(key).name(), seen, key)
        self.assertIn(self.P.ink(self.P.STOCK_COLOR).name(), seen)               # le brut
        self.assertGreater(img.height(), 3 * 30)                                 # la légende au-dessus du plan
        self.assertIsNone(self.P.render([], s))                                  # rien à montrer
        self.assertIsNotNone(self.P.render([], s, box=box))                      # le brut seul

    def test_written_to_a_file(self):
        tps, s, _d = drawing()
        path = os.path.join(tempfile.mkdtemp(), 'programme.png')
        size = self.P.save(path, tps, s, box=(-5.0, -5.0, -3.0, 65.0, 25.0, 0.0))
        self.assertTrue(os.path.isfile(path))
        self.assertGreater(os.path.getsize(path), 3000)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(8), b'\x89PNG\r\n\x1a\n')
        img = QImage(path)
        self.assertEqual((img.width(), img.height()), size)
        self.assertGreater(len({img.pixel(x, y) for x in range(0, img.width(), 7)
                                for y in range(0, img.height(), 7)}), 4)          # pas une image unie
        data = self.P.png_bytes(tps, s)
        self.assertTrue(data.startswith(b'\x89PNG'))


class Window(unittest.TestCase):
    """Le bouton « PNG… » de la fenêtre du programme : l'image des parcours qui vont au programme."""

    def test_the_button_writes_the_picture(self):
        self.assertIsNotNone(module(), BEFORE)
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            pp = w.program_panel
            self.assertIn('png', pp.buttons, BEFORE)
            doc = w.canvas.doc
            doc.plate = Plate(width=80, height=30, x=-5, y=-5, thickness=3)
            cp = w.cam_panel
            tps, s, _d = drawing(doc)
            cp.save(s)
            cp.toolpaths = list(tps)
            path = os.path.join(tempfile.mkdtemp(), 'essai.png')
            self.assertEqual(pp.export_png(path), path)
            self.assertGreater(os.path.getsize(path), 3000)
            img = QImage(path)
            self.assertEqual(img.width(), module().WIDTH)
            off = cp.toolpaths[1]
            off.on = False                                                       # à l'arrêt : pas dans l'image
            rows = module().legend(*module().window_paths(w)[:2])
            self.assertEqual([r['op'] for r in rows], ['Avant', 'Taraudage'])
            # en cotes du programme (zéro au centre de la plaque) : parcours, brut et dessin décalés ensemble
            t0, _s, b0, d0 = module().window_paths(w)
            with mock.patch.object(cp, 'program_origin', lambda: (35.0, 10.0)):
                t1, _s, b1, d1 = module().window_paths(w, program=True)
            self.assertEqual(b1, (b0[0] - 35, b0[1] - 10, b0[2], b0[3] - 35, b0[4] - 10, b0[5]))
            m0 = next(m for tp in t0 for m in tp.moves)
            m1 = next(m for tp in t1 for m in tp.moves)
            self.assertAlmostEqual(m1.x, m0.x - 35)
            self.assertAlmostEqual(m1.y, m0.y - 10)
            self.assertEqual(d1[0][0], (d0[0][0][0] - 35, d0[0][0][1] - 10))
            self.assertIs(t0[0], cp.toolpaths[0])                                # ceux du panneau : pas touchés
            with mock.patch.object(module(), 'save', side_effect=OSError('protégé')):
                self.assertEqual(pp.export_png(path), '')                        # écriture refusée : dit
            self.assertIn('non écrite', w.statusBar().currentMessage())
            cp.toolpaths = []
            doc.plate = None
            with mock.patch('PySide6.QtWidgets.QFileDialog.getSaveFileName') as ask:
                self.assertEqual(pp.export_png(), '')                            # rien à montrer : pas de fenêtre
                ask.assert_not_called()
        finally:
            w.modified = False
            w.close()


if __name__ == '__main__':
    unittest.main()
