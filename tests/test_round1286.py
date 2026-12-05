"""Round rfil (demande du 05/12 : « Le programme généré (u01 et dat) doivent être interactif avec la sélection de points
du dessin. highlight croisé correspondance. ») : la porte générique du dessin — un aperçu posé par un autre module,
peint par-dessus le dessin et hors du document, qui apprend les clics dans la vue."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfil.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.ui.canvas import Canvas  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : le dessin n’avait pas d’aperçu posé par un autre module'


class Mark:
    """Un aperçu d'essai : un carré rouge plein autour du point (30, 30) du dessin ; retient les clics dits."""

    def __init__(self):
        self.painted = 0
        self.clicks = []

    def paint(self, p, canvas):
        self.painted += 1
        c = canvas.to_screen(30.0, 30.0)
        p.fillRect(QRectF(c.x() - 6, c.y() - 6, 12, 12), QColor('#ff0000'))

    def clicked(self, canvas, x, y, tol):
        self.clicks.append((x, y, tol, list(canvas.selection)))


class Faulty:
    def paint(self, p, canvas):
        raise RuntimeError('aperçu en faute')

    def clicked(self, canvas, x, y, tol):
        raise RuntimeError('aperçu en faute')


class Base(unittest.TestCase):
    def setUp(self):
        self.c = Canvas()
        self.c.resize(400, 300)
        self.c.show()
        self.c.scale, self.c.ox, self.c.oy = 4.0, 20.0, 280.0           # 1 mm = 4 px
        self.shape = Shape(path=geom.Path([geom.rect(0, 0, 20, 20)]))
        self.c.doc.add(self.shape)
        self.c.invalidate()
        QApplication.processEvents()

    def tearDown(self):
        self.c.close()
        self.c.deleteLater()
        QApplication.processEvents()

    def red_at(self, x, y) -> bool:
        img = self.c.grab().toImage()
        k = img.width() / self.c.width()
        q = self.c.to_screen(x, y)
        col = img.pixelColor(int(q.x() * k), int(q.y() * k))
        return col.red() > 200 and col.green() < 60 and col.blue() < 60


class Overlay(Base):
    def test_painted_above_and_removed(self):
        self.assertTrue(hasattr(self.c, 'set_overlay'), BEFORE)
        items = len(list(self.c.doc.iter_items()))
        self.assertFalse(self.red_at(30.0, 30.0))
        m = Mark()
        self.c.set_overlay('essai', m)
        self.assertTrue(self.red_at(30.0, 30.0))                          # peint par-dessus le dessin
        self.assertGreater(m.painted, 0)
        self.assertEqual(len(list(self.c.doc.iter_items())), items)       # hors du document
        self.c.set_overlay('essai', None)
        self.assertFalse(self.red_at(30.0, 30.0))
        self.assertEqual(self.c.overlays, {})

    def test_click_is_told_then_selection_as_usual(self):
        self.assertTrue(hasattr(self.c, 'set_overlay'), BEFORE)
        m = Mark()
        self.c.set_overlay('essai', m)
        q = self.c.to_screen(0.0, 10.0).toPoint()                        # sur le bord gauche du carré
        QTest.mouseClick(self.c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, q)
        self.assertEqual(len(m.clicks), 1)
        x, y, tol, before = m.clicks[0]
        self.assertAlmostEqual(x, 0.0, delta=0.3)
        self.assertAlmostEqual(y, 10.0, delta=0.3)
        self.assertAlmostEqual(tol, Canvas.OVERLAY_PICK_PX / 4.0)          # quelques pixels, en mm
        self.assertEqual(before, [])                                       # dit avant le choix…
        self.assertEqual(self.c.selection, [self.shape])                   # … qui se fait comme sans lui
        QTest.mouseClick(self.c, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, q)
        self.assertEqual(len(m.clicks), 1)                                 # le clic droit : pas dit

    def test_canvas_shared_between_drawings(self):
        self.assertTrue(hasattr(self.c, 'set_overlay'), BEFORE)
        from vectordrive.core.document import Document
        m = Mark()
        first = self.c.doc
        paint = m.paint
        m.paint = lambda p, canvas: paint(p, canvas) if canvas.doc is first else None   # l'aperçu filtre
        self.c.set_overlay('essai', m)
        self.assertTrue(self.red_at(30.0, 30.0))
        self.c.set_document(Document())                                    # un autre onglet de dessin
        self.c.scale, self.c.ox, self.c.oy = 4.0, 20.0, 280.0
        self.assertIn('essai', self.c.overlays)                            # le canvas garde ses aperçus…
        self.assertFalse(self.red_at(30.0, 30.0))                          # … qui voient `canvas.doc`
        self.c.set_document(first)
        self.c.scale, self.c.ox, self.c.oy = 4.0, 20.0, 280.0
        self.assertTrue(self.red_at(30.0, 30.0))

    def test_faulty_overlay_is_ignored(self):
        self.assertTrue(hasattr(self.c, 'set_overlay'), BEFORE)
        self.c.set_overlay('faute', Faulty())
        m = Mark()
        self.c.set_overlay('essai', m)
        self.assertTrue(self.red_at(30.0, 30.0))                          # les autres aperçus peints quand même
        q = self.c.to_screen(0.0, 10.0).toPoint()
        QTest.mouseClick(self.c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, q)
        self.assertEqual(len(m.clicks), 1)
        self.assertEqual(self.c.selection, [self.shape])


if __name__ == '__main__':
    unittest.main()
