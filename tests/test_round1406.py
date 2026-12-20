"""Round « rraster2 » (demande du 19/12 : « … proposer des outils raster/vecto ») : l'affichage d'une image retouché
sans toucher à ses pixels (luminosité, contraste, seuil, négatif), le rognage, les écarts entre l'image et les contours.
Images et tracés fabriqués ici."""
import os
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rraster2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRect  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import geom, safe_image  # noqa: E402
from vectordrive.core.document import Image, Layer, Shape  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402

BEFORE = 'avant : pas d’outils d’image (ui/raster_ops.py absent)'


def ops():
    try:
        from vectordrive.ui import raster_ops as R
    except ImportError:
        raise AssertionError(BEFORE) from None
    return R


def drawing(w=200, h=100, box=QRect(50, 20, 100, 60), alpha=False) -> QImage:
    """Un rectangle noir (gris 40) sur fond clair (gris 200), transparent à gauche si `alpha`."""
    q = QImage(w, h, QImage.Format.Format_ARGB32)
    q.fill(QColor(200, 200, 200))
    p = QPainter(q)
    p.fillRect(box, QColor(40, 40, 40))
    if alpha:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(0, 0, 10, h, QColor(0, 0, 0, 0))
    p.end()
    return q


def data(q) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert q.save(buf, 'PNG')
    return bytes(buf.data())


def image(q=None, at=(0.0, 0.0)) -> Image:
    """200 × 100 pixels sur 40 × 20 mm : le rectangle noir va de (10, 4) à (30, 16)."""
    return Image(data=data(q or drawing()), fmt='png', matrix=Affine(40, 0, 0, -20, at[0], at[1] + 20), name='Scan')


def rect(x, y, w, h) -> Shape:
    return Shape(path=geom.Path([geom.rect(x, y, w, h)]))


def view(**kw) -> dict:
    ops()
    from vectordrive.core import underlay as U
    return {**U.DEFAULTS, **kw}


class Module(unittest.TestCase):

    def test_display_settings_leave_the_pixels_alone(self):
        R = ops()
        q = drawing(alpha=True)
        before = data(q)
        self.assertIs(R.adjusted(q, view()), q)
        gray = lambda k, x, y: k.pixelColor(x, y).red()                  # noqa: E731
        self.assertEqual(gray(R.adjusted(q, view(inverser=True)), 100, 50), 215)
        self.assertGreater(gray(R.adjusted(q, view(lumiere=30)), 100, 50), 100)
        more = R.adjusted(q, view(contraste=50))
        self.assertLess(gray(more, 100, 50), 10)
        self.assertGreater(gray(more, 20, 5), 250)
        cut = R.adjusted(q, view(seuil=50))
        self.assertEqual((gray(cut, 100, 50), gray(cut, 20, 5)), (0, 255))
        self.assertEqual(cut.pixelColor(2, 2).alpha(), 0)                # le transparent le reste
        self.assertEqual(data(q), before)

    def test_a_huge_image_is_adjusted_at_a_reduced_size(self):
        R = ops()
        with mock.patch.object(R, 'VIEW_PIXELS', 5000):
            out = R.adjusted(drawing(), view(inverser=True))
        self.assertLessEqual(out.width() * out.height(), 5000)

    def test_bad_values_in_a_file_are_bounded(self):
        ops()
        from vectordrive.core import underlay as U
        im = image()
        im.extra = {U.KEY: {'lumiere': 900, 'contraste': 'x', 'seuil': float('inf'), 'inverser': 1}}
        v = U.view_of(im)
        self.assertEqual((v['lumiere'], v['contraste'], v['seuil'], v['inverser']), (100, 0, 0, True))

    def test_crop_keeps_the_place_and_the_scale(self):
        R = ops()
        im = image()
        new = R.crop(im, (10, 4, 30, 16))
        self.assertEqual([round(v, 6) for v in new.bbox()], [10, 4, 30, 16])
        q = safe_image.decode(new.data)
        self.assertEqual((q.width(), q.height()), (100, 60))
        self.assertEqual({q.pixelColor(x, y).red() for x in (0, 99) for y in (0, 59)}, {40})
        self.assertEqual(safe_image.decode(im.data).width(), 200)
        self.assertIs(R.crop(im, (-5, -5, 50, 50)), im)
        self.assertIsNone(R.crop(im, (100, 100, 120, 120)))
        half = R.crop(im, (-50, -50, 20, 50))                            # débordant : ce qui touche l'image
        self.assertEqual([round(v, 6) for v in half.bbox()], [0, 0, 20, 20])

    def test_crop_of_a_turned_image_contains_the_box(self):
        R = ops()
        im = image().transformed(Affine.rotation(30, (20, 10)))
        new = R.crop(im, (18, 8, 22, 12))
        inv = new.matrix.inverse()
        for p in ((18, 8), (22, 8), (22, 12), (18, 12)):
            u, v = inv.apply(p)
            self.assertTrue(-1e-9 <= u <= 1 + 1e-9 and -1e-9 <= v <= 1 + 1e-9)
        self.assertAlmostEqual(new.matrix.b / new.matrix.a, im.matrix.b / im.matrix.a)

    def test_gaps_tell_missing_and_extra_outlines(self):
        R = ops()
        im = image()
        _img, over, empty = R.gaps(im, [rect(10, 4, 20, 12).path], view())
        self.assertEqual((over, empty), (0.0, 0.0))
        _img, over, empty = R.gaps(im, [], view())                       # aucun contour : toute l'encre manque
        self.assertAlmostEqual(over, 1.0)
        img, over, empty = R.gaps(im, [rect(10, 4, 25, 12).path], view())    # 5 mm de trop à droite
        self.assertEqual(over, 0.0)
        self.assertAlmostEqual(empty, 0.2, 2)
        self.assertEqual(img.pixelColor(160, 50).blue(), R.PATH_ONLY[2])
        self.assertEqual(img.pixelColor(100, 50).alpha(), 0)
        hole = geom.Path([geom.rect(10, 4, 20, 12), geom.rect(15, 7, 10, 6)])    # pair-impair : le trou n'est pas plein
        _img, over, _e = R.gaps(im, [hole], view())
        self.assertAlmostEqual(over, 60 / 240, 2)
        _img, over, empty = R.gaps(image(drawing()), [rect(10, 4, 20, 12).path], view(inverser=True))
        self.assertGreater(over, 0.9)                    # négatif : c'est le fond qui est de l'encre
        self.assertGreater(empty, 0.9)


class Window(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        cls.w.resize(1200, 800)
        cls.w.show()
        app.processEvents()

    @classmethod
    def tearDownClass(cls):
        win = getattr(cls.w, '_image_window', None)
        if win is not None:
            win.close()
        cls.w.modified = False
        for d in cls.w.docs:
            d.modified = False
        cls.w.close()
        app.processEvents()

    def setUp(self):
        ops()
        from vectordrive.core import underlay as U
        self.U, self.c = U, self.w.canvas
        self.w.toggle_image_gap(False)
        self.w._undo.clear()
        self.w._image_mark = None
        self.doc = self.c.doc
        self.im, self.s = image(), rect(10, 4, 25, 12)
        self.doc.layers[:] = [Layer(name='Contours', items=[self.s]), Layer(name='Scan', items=[self.im])]
        self.c.select([])
        self.c.snap.enabled = False
        self.c.fit((-2, -2, 42, 22))
        self.c.invalidate()
        app.processEvents()

    def at(self, x, y) -> QColor:
        q = self.c.grab().toImage()
        s, k = self.c.to_screen(x, y), q.devicePixelRatio()
        return q.pixelColor(int(s.x() * k), int(s.y() * k))

    def test_sliders_change_the_picture_on_screen_only(self):
        win = self.w.image_window(show=False)
        before, dark = self.im.data, self.at(20, 10).red()
        win.flip.setChecked(True)
        self.assertEqual(dark, 40)
        self.assertEqual(self.at(20, 10).red(), 215)
        win.flip.setChecked(False)
        win.cut.setValue(50)
        self.assertEqual((self.at(20, 10).red(), self.at(3, 3).red()), (0, 255))
        win.light.setValue(20)
        win.plain.click()
        self.assertEqual((win.cut.value(), win.light.value()), (0, 0))
        self.assertNotIn(self.U.KEY, self.im.extra)
        self.assertEqual(self.at(20, 10).red(), 40)
        self.assertIs(self.im.data, before)
        self.w.undo()                                    # « Image d'origine » s'annule
        self.assertEqual(self.U.view_of(self.U.find(self.c.doc, self.im.id)[1])['seuil'], 50)

    def test_crop_by_a_dragged_box_is_undoable(self):
        self.assertFalse(self.w.image_crop(self.im.id))
        tool = self.c.tool_obj
        tool.press(QPointF(), (10, 4), None)
        tool.move(QPointF(), (30, 16), None)
        tool.release(QPointF(), (30, 16), None)
        new = self.U.find(self.c.doc, self.im.id)[1]
        self.assertEqual([round(v, 6) for v in new.bbox()], [10, 4, 30, 16])
        self.assertIsNone(self.c.tool_obj)
        self.w.undo()
        self.assertEqual([round(v, 6) for v in self.U.find(self.c.doc, self.im.id)[1].bbox()], [0, 0, 40, 20])
        relief = image()
        relief.extra['galbe'] = {}
        self.doc.layers[1].items[:] = [relief]
        self.assertFalse(self.w.image_crop(relief.id, (0, 0, 5, 5)))
        self.assertIs(self.doc.layers[1].items[0], relief)

    def test_gaps_are_shown_over_the_drawing_and_follow_it(self):
        win = self.w.image_window(show=False)
        win.gap.setChecked(True)
        self.assertTrue(self.w.A['image_gap'].isChecked())
        self.assertIn('20.0', win.gap_text.text())
        win.sync()                                       # la case suit ce qui est montré
        self.assertTrue(win.gap.isChecked())
        blue = self.at(33, 10)
        self.assertGreater(blue.blue(), blue.red() + 60)
        overlay = self.c.overlays['ecarts_image']
        self.w.push_undo()
        self.doc.layers[0].items[:] = [rect(10, 4, 20, 12)]              # le contour corrigé
        self.w._on_doc_changed()
        self.c.invalidate()
        self.c.grab()
        self.assertTrue(overlay.timer.isActive())        # refait peu après
        overlay.refresh()
        self.assertEqual(overlay.shares, (0.0, 0.0))
        gray = self.at(33, 10)
        self.assertLess(abs(gray.blue() - gray.red()), 5)
        self.w.A['image_gap'].trigger()
        self.assertNotIn('ecarts_image', self.c.overlays)
        self.assertFalse(win.gap.isChecked())

    # --- relecture du 19/12 ---
    def seen(self) -> dict:
        return self.c.__dict__.get('_images_seen', {})

    def new_tab(self):
        from vectordrive.core.document import Document
        n = self.w.doc_index
        doc = Document()
        doc.layers[:] = [Layer(name='1', items=[image()])]
        self.w._open_in_tab(doc, None)
        self.addCleanup(self.w.switch_tab, n)
        app.processEvents()
        return n

    def test_one_adjusted_picture_per_image_given_back_with_it(self):
        win = self.w.image_window(show=False)
        for v in (10, 20, 30):
            win.light.setValue(v)
            self.c.grab()
        self.assertEqual(len(self.seen()), 1)
        self.new_tab()
        self.assertEqual(len(self.seen()), 0)            # un autre dessin : rendue
        self.w.switch_tab(0)
        self.c.grab()
        self.assertEqual(len(self.seen()), 1)
        self.doc.layers[1].items.clear()                 # l'image supprimée : rendue au repeint
        self.c.invalidate()
        self.c.grab()
        self.assertEqual(len(self.seen()), 0)

    def test_many_adjusted_images_are_computed_once(self):
        from vectordrive.ui import raster_ops as R
        items = [image(at=(50.0 * k, 0.0)) for k in range(9)]
        for im in items:
            self.U.set_view(im, inverser=True)
        self.doc.layers[1].items[:] = items
        self.c.fit((-2, -2, 452, 22))
        self.c.invalidate()
        self.c.grab()
        with mock.patch.object(R, 'adjusted', wraps=R.adjusted) as made:
            for _ in range(3):
                self.c.update()
                self.c.grab()
        self.assertEqual(made.call_count, 0)
        self.assertLessEqual(9 * R.share(9), R.VIEW_TOTAL)           # … et elles se partagent la mémoire

    def test_crop_decodes_and_writes_off_the_interface_thread(self):
        from vectordrive.ui import raster_ops as R
        where = []

        def crop(*a, real=R.crop, **kw):
            where.append(threading.current_thread() is threading.main_thread())
            return real(*a, **kw)
        with mock.patch.object(R, 'crop', crop):
            self.assertTrue(self.w.image_crop(self.im.id, (10, 4, 30, 16)))
        self.assertEqual(where, [False])
        with mock.patch.object(safe_image, 'decode', side_effect=AssertionError('décodée dans le repeint')):
            self.assertEqual(self.at(20, 10).red(), 40)  # déjà décodée pour le plan de travail

    def test_gaps_read_the_picture_once(self):
        from vectordrive.io import raster
        self.w.toggle_image_gap(True, self.im.id)
        overlay = self.c.overlays['ecarts_image']
        self.w.push_undo()
        self.doc.layers[0].items[:] = [rect(10, 4, 20, 12)]
        self.w._on_doc_changed()
        with mock.patch.object(raster, 'qimage_of', wraps=raster.qimage_of) as read, \
                mock.patch.object(safe_image, 'decode', wraps=safe_image.decode) as decoded:
            self.assertTrue(overlay.refresh())
        self.assertEqual((read.call_count, decoded.call_count), (0, 0))
        self.assertEqual(overlay.shares, (0.0, 0.0))

    def test_gaps_follow_the_layers_shown(self):
        self.w.toggle_image_gap(True, self.im.id)
        overlay = self.c.overlays['ecarts_image']
        contours, scan = self.doc.layers
        self.addCleanup(self.c.set_solo, None)

        def again() -> bool:                             # la carte va-t-elle être refaite ?
            self.c.grab()
            on = overlay.timer.isActive()
            overlay.timer.stop()
            overlay.refresh()
            return on
        self.assertFalse(again())
        contours.visible = False                         # l'œil du panneau Calques : sans pas d'annulation
        self.c.invalidate()
        self.assertTrue(again())
        self.assertAlmostEqual(overlay.shares[0], 1.0)
        contours.visible = True
        self.c.invalidate()
        self.assertTrue(again())
        self.c.set_solo(scan.id)
        self.assertTrue(again())
        self.assertAlmostEqual(overlay.shares[0], 1.0)

    def test_crop_lets_go_of_the_file_open_in_the_editor(self):
        self.c.select([self.im])
        path = self.w.image_edit(launch=False)
        self.w.image_crop(self.im.id, (0, 0, 20, 20))
        self.assertIn('éditeur', self.w.statusBar().currentMessage())
        q = QImage(200, 100, QImage.Format.Format_RGB32)
        q.fill(QColor('red'))
        self.assertTrue(q.save(path))
        self.w._image_changed(path)                      # enregistrée là-bas, entière
        new = self.U.find(self.c.doc, self.im.id)[1]
        self.assertEqual(safe_image.decode(new.data).width(), 100)
        self.assertNotIn(path, self.w._image_watch.files())

    def test_a_locked_image_or_layer_is_not_cropped(self):
        self.w.lock_image(self.im.id, True)
        self.assertFalse(self.w.image_crop(self.im.id, (0, 0, 20, 20)))
        self.assertIn('verrouillée', self.w.statusBar().currentMessage())
        self.w.lock_image(self.im.id, False)
        self.doc.layers[1].locked = True
        self.assertFalse(self.w.image_crop(self.im.id, (0, 0, 20, 20)))
        self.assertIn('Scan', self.w.statusBar().currentMessage())
        self.assertIs(self.doc.layers[1].items[0], self.im)
        self.assertIn('ni rognée', self.w.image_window(show=False).lock.toolTip())

    def test_each_tab_has_its_own_gaps_and_button(self):
        a = self.w.A['image_gap']
        a.trigger()
        mine = self.c.overlays['ecarts_image']
        n = self.new_tab()
        self.assertFalse(a.isChecked())
        self.assertNotIn('ecarts_image', self.c.overlays)
        a.trigger()                                      # allume ceux de cet onglet
        self.assertTrue(a.isChecked())
        self.assertIsNot(self.c.overlays['ecarts_image'], mine)
        a.trigger()
        self.w.switch_tab(n)
        self.assertTrue(a.isChecked())
        self.assertIs(self.c.overlays['ecarts_image'], mine)

    def test_nothing_to_compare_without_an_image(self):
        self.doc.layers[1].items.clear()
        self.assertFalse(self.w.toggle_image_gap(True))
        self.assertFalse(self.w.A['image_gap'].isChecked())
        self.assertFalse(self.w.image_crop())


if __name__ == '__main__':
    unittest.main()
