"""Round « rraster » (demande du 19/12 : « raster dans dessin, lorsque je veux comparer avec des contours, je dois
pouvoir les superposer et voir les contours filaires au dessus du jpg/png/heic/... »).
Les images peintes sous tous les contours, quel que soit leur calque ; opacité, verrou, calage par deux points ; mode
« comparer » (contours en filaire d'une couleur qui tranche) ; lecture du WebP. Images et tracés fabriqués ici."""
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rraster.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QBuffer, QEvent, QIODevice, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Image, Layer, Shape  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402

BEFORE = 'avant : pas d’images sous les contours (core/underlay.py absent)'
NOMOD = Qt.KeyboardModifier.NoModifier


def underlay():
    try:
        from vectordrive.core import underlay as U
    except ImportError:
        raise AssertionError(BEFORE) from None
    return U


def png(color='#20a040', w=40, h=40, fmt='PNG') -> bytes:
    q = QImage(w, h, QImage.Format.Format_RGB32)
    q.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert q.save(buf, fmt)
    return bytes(buf.data())


def image(x=0.0, y=0.0, w=40.0, h=40.0, color='#20a040') -> Image:
    return Image(data=png(color), fmt='png', matrix=Affine(w, 0, 0, -h, x, y + h), name='Photo')


def square(x=10.0, y=10.0, side=20.0, filled=False) -> Shape:
    return Shape(path=geom.Path([geom.rect(x, y, side, side)]), filled=filled)


def near(c, color, tol=12) -> bool:
    q = QColor(color)
    return max(abs(c.red() - q.red()), abs(c.green() - q.green()), abs(c.blue() - q.blue())) <= tol


# --- la logique seule ------------------------------------------------------------------------------------------
class Module(unittest.TestCase):

    def test_settings_of_an_image(self):
        U = underlay()
        im = image()
        self.assertEqual({k: U.view_of(im)[k] for k in ('opacite', 'dessus')}, {'opacite': 1.0, 'dessus': False})
        kept = im.extra
        self.assertTrue(U.set_view(im, opacite=0.4))
        self.assertEqual(im.extra, {U.KEY: {'opacite': 0.4}})
        self.assertNotIn(U.KEY, kept)                    # le dictionnaire d'un pas d'annulation n'est pas touché
        self.assertFalse(U.set_view(im, opacite=0.4))
        U.set_view(im, opacite=1.0)
        self.assertNotIn(U.KEY, im.extra)                # valeurs d'office : rien d'écrit
        for bad in ({'opacite': 'x'}, {'opacite': float('nan')}, 'abîmé', {'opacite': 40}):
            im.extra = {U.KEY: bad}
            self.assertEqual(U.view_of(im)['opacite'], 1.0)
        im.extra = {U.KEY: {'opacite': -3}}
        self.assertEqual(U.view_of(im)['opacite'], U.MIN_OPACITY)

    def test_two_point_fit(self):
        U = underlay()
        m, k, turn = U.fit((1, 1), (10, 20), (3, 1), (10, 26))
        for a, b in (((1, 1), (10, 20)), ((3, 1), (10, 26))):
            got = m.apply(a)
            self.assertAlmostEqual(got[0], b[0], 9)
            self.assertAlmostEqual(got[1], b[1], 9)
        self.assertAlmostEqual(k, 3.0)
        self.assertAlmostEqual(turn, 90.0)
        _m, k, _t = U.fit((1, 1), (10, 20), (3, 1), (10, 26), scale=False)
        self.assertEqual(k, 1.0)
        m, _k, _t = U.fit((1, 1), (4, 6))
        self.assertEqual(m.apply((1, 1)), (4, 6))
        with self.assertRaises(ValueError):
            U.fit((1, 1), (10, 20), (1, 1), (10, 26))

    def test_find_and_replace_inside_a_group(self):
        U = underlay()
        doc = Document()
        im = image()
        g = Group(children=[square(), im])
        doc.add(g)
        self.assertEqual([(a is g, b is im) for a, b in U.images(doc)], [(True, True)])
        new = im.transformed(Affine.translation(5, 0))
        self.assertTrue(U.replace(doc, im, new))
        self.assertIs(g.children[1], new)
        self.assertIs(U.find(doc, im.id)[1], new)

    def test_webp_is_read_like_the_others(self):
        from vectordrive.io import raster, registry
        from vectordrive.ui.file_browser import BROWSER_EXT
        p = pathlib.Path(tempfile.mkdtemp()) / 'photo.webp'
        p.write_bytes(png(fmt='WEBP'))
        self.assertIn('.webp', raster.IMAGE_EXT, 'avant : le WebP n’est pas proposé')
        self.assertIn('.webp', BROWSER_EXT)
        doc = registry.open_document(p)
        self.assertEqual(sum(isinstance(x, Image) for x in doc.iter_leaves()), 1)


# --- la fenêtre ------------------------------------------------------------------------------------------------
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
        self.U = underlay()
        w = self.w
        self.c = w.canvas
        if w.A['image_compare'].isChecked():
            w.A['image_compare'].setChecked(False)
        w._undo.clear()
        w._image_mark = None
        self.doc = w.canvas.doc                          # le même dessin, refait à chaque essai
        self.doc.layers[:] = [Layer(name='Contours'), Layer(name='Photo')]
        self.doc.active = 0
        self.s, self.im = square(), image()
        self.doc.layers[0].items.append(self.s)
        self.doc.layers[1].items.append(self.im)         # au-dessus : elle cachait le carré
        self.c.select([])
        self.c.snap.enabled = False
        self.c.fit((-5, -5, 45, 45))
        self.c.invalidate()
        app.processEvents()

    def at(self, x, y) -> QColor:
        """La couleur la plus éloignée de celle de l'image, à 2 px autour du point (x, y) du dessin."""
        q = self.c.grab().toImage()
        s = self.c.to_screen(x, y)
        k = q.devicePixelRatio()
        pts = [QColor(q.pixel(int(s.x() * k) + i, int(s.y() * k) + j)) for i in range(-2, 3) for j in range(-2, 3)]
        return max(pts, key=lambda c: 0 if near(c, '#20a040') else 1 + c.saturation())

    def image_id(self):
        return self.im.id

    def press(self, x, y, mods=NOMOD):
        p = self.c.to_screen(x, y)
        ev = QMouseEvent(QEvent.Type.MouseButtonPress, p, p, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, mods)
        self.c.mousePressEvent(ev)

    def test_contours_show_over_an_image_of_a_higher_layer(self):
        self.assertFalse(near(self.at(10, 20), '#20a040'), 'le bord du carré est caché par l’image')
        self.assertTrue(near(self.at(5, 5), '#20a040'))
        self.w.set_image_view(self.im.id, dessus=True)   # cette image à son rang : elle cache de nouveau
        self.assertTrue(near(self.at(10, 20), '#20a040'))
        self.w.set_image_view(self.im.id, dessus=False)
        self.w.settings.setValue('vue/images_dessous', False)
        self.addCleanup(self._back)
        self.w.apply_options()
        self.assertTrue(near(self.at(10, 20), '#20a040'))

    def _back(self):
        self.w.settings.remove('vue/images_dessous')
        self.w.apply_options()

    def test_option_is_declared_and_on(self):
        from vectordrive.ui.options import value
        self.assertTrue(value(self.w.settings, 'vue/images_dessous'))
        self.assertTrue(self.c.images_under)

    def test_a_click_takes_the_contour_first_then_the_image(self):
        self.assertIs(self.c.pick(self.c.to_screen(10, 20)), self.s)
        self.assertIs(self.c.pick(self.c.to_screen(20, 20)), self.im)
        self.assertEqual([id(x) for x in self.c.pick_all(self.c.to_screen(10, 20))], [id(self.s), id(self.im)])
        self.w.set_image_view(self.im.id, dessus=True)
        self.assertIs(self.c.pick(self.c.to_screen(10, 20)), self.im)

    def test_opacity_shows_the_page_through(self):
        full = self.at(3, 3)
        self.w.set_image_view(self.im.id, opacite=0.2)
        q = self.c.grab().toImage()
        s = self.c.to_screen(3, 3)
        k = q.devicePixelRatio()
        pale = QColor(q.pixel(int(s.x() * k), int(s.y() * k)))
        self.assertTrue(near(full, '#20a040'))
        self.assertFalse(near(pale, '#20a040', 40))
        n = len(self.w._undo)
        self.w.set_image_view(self.im.id, opacite=0.3)   # le même curseur, à la suite : le même pas
        self.assertEqual(len(self.w._undo), n)
        self.w.image_step_end()
        self.w.set_image_view(self.im.id, opacite=0.5)
        self.assertEqual(len(self.w._undo), n + 1)
        self.w.undo()
        self.assertAlmostEqual(self.U.view_of(self.U.find(self.c.doc, self.im.id)[1])['opacite'], 0.3)

    def test_compare_draws_wires_only_in_a_chosen_colour(self):
        self.s.filled = True
        self.c.update()
        self.assertFalse(near(self.at(20, 20), '#20a040', 4))       # plein : la surface teinte l'image
        self.w.A['image_compare'].setChecked(True)
        self.w.set_image_ink('#ff0000')
        self.addCleanup(self.w.settings.remove, 'vue/image_couleur')
        self.assertTrue(near(self.at(20, 20), '#20a040', 4))
        c = self.at(10, 20)
        self.assertTrue(c.red() > 180 and c.green() < 110, c.name())
        self.w.set_image_view(self.im.id, dessus=True)   # … et l'image dessous, même si elle est « à son rang »
        c = self.at(10, 20)
        self.assertTrue(c.red() > 180 and c.green() < 110, c.name())
        self.assertIn('image_compare', self.w.VIEW_FLAGS)
        self.w.A['image_compare'].setChecked(False)

    def test_the_window_sets_locks_and_follows_the_selection(self):
        other = image(60, 0)
        other.name = 'Scan'
        self.doc.layers[1].items.append(other)
        self.c.select([other])
        win = self.w.image_window(show=False)
        win.sync(follow=True)
        self.assertEqual(win.current_id(), other.id)
        win.which.setCurrentIndex(0)                     # choisie dans la liste : elle y reste
        win.sync()
        self.assertEqual(win.current_id(), self.im.id)
        win.opacity.setValue(35)
        self.assertAlmostEqual(self.U.view_of(self.im)['opacite'], 0.35)
        win.under.setChecked(False)
        self.assertTrue(self.U.view_of(self.im)['dessus'])
        win.under.setChecked(True)
        self.c.select([self.im])
        win.lock.setChecked(True)
        self.assertTrue(self.im.locked)
        self.assertEqual(self.c.selection, [])
        self.assertIsNone(self.c.pick(self.c.to_screen(20, 20)))    # un clic ne la prend plus
        win.opacity.setValue(60)                         # … mais elle se règle encore
        self.assertAlmostEqual(self.U.view_of(self.im)['opacite'], 0.6)
        win.lock.setChecked(False)
        self.assertFalse(self.im.locked)

    def test_window_without_image_or_with_a_grouped_one(self):
        self.doc.layers[1].items[:] = [Group(children=[self.im, square(0, 0, 5)])]
        win = self.w.image_window(show=False)
        self.assertFalse(win.lock.isEnabled())
        self.assertTrue(win.fit.isEnabled())
        self.doc.layers[1].items.clear()
        win.sync()
        self.assertFalse(win.box.isEnabled())
        self.assertIsNone(self.w.image_fit())
        self.assertFalse(self.w.set_image_view(None, opacite=0.5))

    def test_fit_by_two_points(self):
        n = len(self.w._undo)
        tool = self.w.image_fit(self.im.id)
        self.c.snap.enabled = True                       # un repère de l'image n'est jamais tiré vers un contour
        self.c.snap.modes = {'node'}
        self.press(10.2, 10.2)
        self.assertAlmostEqual(tool.pts[0][0], 10.2, 2)
        self.press(10.2, 30.2)                           # sa place : le coin (10, 30) du carré, accroché
        self.assertEqual(tuple(round(v, 6) for v in tool.pts[1]), (10.0, 30.0))
        self.c.snap.enabled = False
        self.press(30.2, 10.2)
        self.press(50, 30)
        self.assertIsNone(self.c.tool_obj)               # l'outil rend la main
        new = self.U.find(self.c.doc, self.im.id)[1]
        self.assertAlmostEqual(new.matrix.a, 80.0, 1)    # 40 mm de large, deux fois plus grande
        self.assertEqual(len(self.w._undo), n + 1)
        self.w.undo()
        self.assertAlmostEqual(self.U.find(self.c.doc, self.im.id)[1].matrix.a, 40.0)

    def test_fit_enter_moves_only_and_shift_keeps_the_scale(self):
        self.w.image_fit(self.im.id)
        self.press(0, 0)
        self.press(5, 7)
        self.c.grab()                                    # l'aperçu se peint
        ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, NOMOD)
        self.assertTrue(self.c.tool_obj.key(ev))
        m = self.U.find(self.c.doc, self.im.id)[1].matrix
        self.assertAlmostEqual(m.a, 40.0)
        self.assertAlmostEqual(m.e, 5.0, 2)
        self.w.image_fit(self.im.id)
        self.press(0, 0)
        self.press(0, 0)
        self.press(10, 0)
        self.press(0, 30, Qt.KeyboardModifier.ShiftModifier)
        m = self.U.find(self.c.doc, self.im.id)[1].matrix
        self.assertAlmostEqual(m.a, 0.0, 6)
        self.assertAlmostEqual(m.b, 40.0, 6)

    # --- relecture du 19/12 ---
    def twins(self):
        """Deux images du même identifiant (un fichier importé deux fois par une ancienne version) ; rend la seconde."""
        twin = image(60, 0)
        twin.id = self.im.id
        self.doc.layers[1].items.append(twin)
        self.c.invalidate()
        return twin

    def test_the_second_of_two_images_with_one_id_is_the_one_set(self):
        twin = self.twins()
        self.c.select([twin])
        win = self.w.image_window(show=False)
        win.sync(follow=True)
        win.opacity.setValue(30)
        self.assertEqual([self.U.view_of(x)['opacite'] for x in (self.im, twin)], [1.0, 0.3])
        self.w.image_step_end()
        win.opacity.setValue(50)
        self.w.undo()                                    # annuler pose des copies : la même image reste réglée
        win.sync()
        win.lock.setChecked(True)
        a, b = (im for _top, im in self.U.images(self.c.doc))
        self.assertEqual([self.U.view_of(a)['opacite'], self.U.view_of(b)['opacite']], [1.0, 0.3])
        self.assertEqual([a.locked, b.locked], [False, True])
        win.lock.setChecked(False)
        self.c.select([b])
        self.w.image_fit()
        for x, y in ((70, 10), (70, 15), (90, 10), (90, 15)):
            self.press(x, y)
        self.assertEqual([round(im.matrix.f, 2) for _top, im in self.U.images(self.c.doc)], [40.0, 45.0])

    def test_an_imported_twin_gets_its_own_id(self):
        from vectordrive.io import registry
        p = pathlib.Path(tempfile.mkdtemp()) / 'photo.vdz'
        registry.save_document(self.c.doc, p)
        kept = self.im.id
        for _ in range(2):
            self.w._import_file(str(p))
        ids = [im.id for _top, im in self.U.images(self.c.doc)]
        self.assertEqual((len(ids), len(set(ids))), (3, 3))
        self.assertIs(self.U.find(self.c.doc, kept)[1], self.im)     # celle du dessin garde le sien

    def test_many_segments_in_few_objects_are_drawn_thin(self):
        ring = geom.Path([geom.polyline([(20 + i % 7, i / 50.0) for i in range(1000)], True)])
        self.doc.layers[0].items[:] = [Shape(path=geom.Path(list(ring.contours))) for _ in range(150)]
        self.assertFalse(self.c._wire_pens()['light'])
        self.doc.layers[0].items *= 2                    # 300 objets, 300 000 segments : loin des 5 000 objets
        self.assertTrue(self.c._wire_pens()['light'])
        self.doc.layers[0].visible = False               # rien de montré : rien à ménager
        self.assertFalse(self.c._wire_pens()['light'])

    def test_the_fitted_image_does_not_attract_its_own_places(self):
        for top in (self.im, Group(children=[square(60, 60, 3), self.im])):
            self.doc.layers[1].items[:] = [top]
            self.c.invalidate()
            tool = self.w.image_fit(self.im.id)
            self.c.snap.enabled = True
            self.c.snap.modes = {'node', 'middle', 'center'}
            self.press(20, 20)
            self.press(39.8, 39.8)                       # près du coin (40, 40) de l'image elle-même
            self.assertEqual([round(v, 1) for v in tool.pts[1]], [39.8, 39.8])
            self.w.set_tool('select')
            self.c.snap.enabled = False

    def test_marks_too_near_are_refused_for_both_pairs(self):
        told = []
        self.c.measured.connect(told.append)
        self.addCleanup(self.c.measured.disconnect, told.append)
        k = 1.0 / self.c.scale                           # un pixel de l'écran
        tool = self.w.image_fit(self.im.id)
        self.press(20, 20)
        self.press(30, 20)
        self.press(20 + 3 * k, 20)                       # second repère à 3 pixels du premier
        self.assertEqual(len(tool.pts), 2)
        self.assertIn('Trop près', told[-1])
        self.press(20 + 40 * k, 20)
        self.press(30, 20 + 3 * k)                       # … et sa place, trop près de la première
        self.assertEqual(len(tool.pts), 3)
        self.assertIn('Trop près', told[-1])
        self.assertEqual(self.U.find(self.c.doc, self.im.id)[1].matrix.a, 40.0)
        self.press(30 + 80 * k, 20)
        self.assertAlmostEqual(self.U.find(self.c.doc, self.im.id)[1].matrix.a, 80.0, 1)

    def test_a_locked_image_or_layer_is_not_fitted(self):
        m = Affine.translation(5, 0)
        self.w.lock_image(self.im.id, True)
        self.assertIsNone(self.w.image_fit(self.im.id))
        self.assertIn('verrouillée', self.w.statusBar().currentMessage())
        self.assertFalse(self.w.apply_image_fit(self.im.id, m))
        self.w.lock_image(self.im.id, False)
        self.doc.layers[1].locked = True
        self.assertIsNone(self.w.image_fit(self.im.id))
        self.assertIn('Photo', self.w.statusBar().currentMessage())
        self.assertFalse(self.w.apply_image_fit(self.im.id, m))
        self.assertEqual(self.im.matrix.e, 0.0)
        self.assertIn('ni calée', self.w.image_window(show=False).lock.toolTip())

    def test_a_fit_begun_in_another_tab_changes_nothing(self):
        n = self.w.doc_index
        self.w.duplicate_tab()                           # mêmes identifiants
        self.addCleanup(self.w.switch_tab, n)
        last = len(self.w.docs) - 1
        self.w.switch_tab(n)
        tool = self.w.image_fit(self.im.id)
        self.w.switch_tab(last)
        tool.callback(Affine.translation(5, 0), 1.0, 0.0)
        self.assertEqual([im.matrix.e for _top, im in self.U.images(self.c.doc)], [0.0])
        self.assertIn('Un autre dessin', self.w.statusBar().currentMessage())

    def test_settings_come_back_from_vdz_and_vnd(self):
        from vectordrive.io import companion, registry
        self.w.set_image_view(self.im.id, opacite=0.45, dessus=True)
        self.w.lock_image(self.im.id, True)
        folder = pathlib.Path(tempfile.mkdtemp())
        for name in ('seul.vdz', 'avec_compagnon.vnd'):
            p = folder / name
            registry.save_document(self.c.doc, p)
            if name.endswith('.vnd'):
                companion.sync(self.c.doc, p)            # comme Ctrl+S
                self.assertTrue(companion.companion_path(p).exists())
                back = companion.open_document(p)
            else:
                back = registry.open_document(p)
            found = self.U.images(back)
            self.assertEqual(len(found), 1, name)
            view = self.U.view_of(found[0][1])
            self.assertEqual((view['opacite'], view['dessus']), (0.45, True), name)
            self.assertTrue(found[0][1].locked, name)


if __name__ == '__main__':
    unittest.main()
