"""Round rui22 (demande du 22/12) : cases décochées visibles en thème sombre ; marqueurs F11 « jusqu'à echap » ;
coloration pair-impair à l'export d'image ; touche E en vue 3D ; « Fenetre F10 boutons OK annuler couleur et 300% plus
grand » ; « F1 prend place dans un panel »."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rui22.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeyEvent, QMatrix4x4, QMouseEvent, QPainter, QVector3D  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QDockWidget, QGroupBox,  # noqa: E402
                               QListWidget, QListWidgetItem, QRadioButton, QVBoxLayout)

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement
NOMOD, LEFT, NONE = Qt.KeyboardModifier.NoModifier, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
OK, CANCEL = QDialogButtonBox.StandardButton.Ok, QDialogButtonBox.StandardButton.Cancel


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def rect(x, y, w, h):
    return Shape(path=geom.Path([geom.rect(x, y, w, h)]))


def pave(x0, y0, z0, x1, y1, z1, first=0):
    """Un pavé : (triangles, face de chacun — la 2e : dessus —, arêtes)."""
    v = np.array([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                  (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], dtype=np.float64)
    tris, face = [], []
    for f, (a, b, c, d) in enumerate([(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6),
                                      (3, 0, 4, 7)]):
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
        face += [first + f] * 2
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
    return np.array(tris), np.array(face), np.array([(v[a], v[b]) for a, b in edges])


def camera(eye, center, w=640, h=480):
    m = QMatrix4x4()
    m.perspective(35.0, w / h, 0.1, 10000.0)
    m.lookAt(QVector3D(*eye), QVector3D(*center), QVector3D(0, 0, 1))
    return list(m.data())


class Win(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close)
        self.w.resize(1300, 800)
        self.w.show()
        pump()

    def close(self):
        w = self.w
        for k in list(w.settings.allKeys()):
            if k.startswith('panneaux_colonnes/') or k in ('dessin/rectangle_selection', 'vue/theme'):
                w.settings.remove(k)
        w.modified = False
        for t in w.docs:
            t.modified = False
        w.close()
        pump()


class Boxes(Win):
    """1. cases et ronds décochés."""

    def tearDown(self):
        self.w.set_theme('clair')
        pump()

    def contrasts(self):
        from vectordrive.ui import themes as T
        d = QDialog(self.w)
        self.addCleanup(d.deleteLater)
        lay = QVBoxLayout(d)
        grp = QGroupBox('g')
        grp.setCheckable(True)
        grp.setChecked(False)
        lst = QListWidget()
        it = QListWidgetItem('x')
        it.setCheckState(Qt.CheckState.Unchecked)
        lst.addItem(it)
        parts = [QCheckBox('x'), QRadioButton('x'), grp, lst]
        for x in parts:
            lay.addWidget(x)
        d.resize(200, 260)
        d.show()
        pump(3)
        im = d.grab().toImage()

        def best(bg, x, y):
            return max(T.contrast(im.pixelColor(i, y).name(), bg) for i in range(x, x + 16))
        bg = im.pixelColor(1, 1).name()
        out = [best(bg, q.x(), q.geometry().center().y()) for q in parts[:2]] + [best(bg, grp.x() + 2, grp.y() + 9)]
        r = lst.visualItemRect(it)
        at = lst.viewport().mapTo(d, r.topLeft())
        return out + [best(im.pixelColor(at.x() + 60, at.y() + 4).name(), at.x(), at.y() + r.height() // 2)]

    def test_seen_in_every_dark_theme(self):
        from vectordrive.ui import themes as T
        for k in T.DARK_KEYS:
            self.w.set_theme(k)
            pump(2)
            for name, c in zip(('case', 'rond', 'cadre', 'liste'), self.contrasts()):
                self.assertGreaterEqual(c, 3.0, f'{k}, {name} : {c:.2f}')

    def test_light_themes_and_the_application_untouched(self):
        from vectordrive.ui import themes as T
        for k in T.LIGHT_KEYS:
            self.assertNotIn('indicator', T.stylesheet(T.BUILTIN[k]), k)
        self.assertIn('indicator', T.stylesheet(T.BUILTIN['sombre']))
        self.w.set_theme('sombre')
        self.assertEqual(app.styleSheet(), '')                               # (elle repolirait chaque widget)

    def test_same_place_checked_or_not(self):
        self.w.set_theme('sombre')
        for kind in (QCheckBox, QRadioButton):
            b = kind('texte', self.w)
            self.addCleanup(b.deleteLater)
            b.ensurePolished()
            off = b.sizeHint()
            b.setChecked(True)
            self.assertEqual(b.sizeHint(), off, kind.__name__)


class Marks(Win):
    """2. marqueurs du repérage gardés jusqu'à Échap avec la flèche."""

    def setUp(self):
        super().setUp()
        self.c = self.w.canvas
        self.c.doc.add(rect(0, 0, 10, 10))
        self.w.A['snap_tracking'].setChecked(True)
        self.addCleanup(self.w.settings.remove, 'accrochage')
        self.c.snap.toggle_mark(10.0, 10.0)
        self.w._snap_status()
        self.c.setFocus()

    def test_kept_through_tools_then_escape(self):
        w, c = self.w, self.c
        for tool in ('polyline', 'circle', 'select', 'rect', 'select'):
            w.set_tool(tool)
            self.assertEqual(c.snap.tracked, [(10.0, 10.0)], tool)
        w.set_tool('polyline')
        QTest.keyClick(c, Qt.Key.Key_Escape)                                 # finit l'outil
        self.assertEqual((c.tool, c.snap.tracked), ('select', [(10.0, 10.0)]))
        self.assertIn('1 marqueur', w.lbl_snap.text())
        QTest.keyClick(c, Qt.Key.Key_Escape)                                 # avec la flèche
        self.assertEqual(c.snap.tracked, [])
        self.assertNotIn('1 marqueur', w.lbl_snap.text())

    def test_automatic_marks_as_before(self):
        self.w.set_snap_marks('auto')
        self.addCleanup(self.w.set_snap_marks, 'main')
        self.c.snap.tracked = [(3.0, 3.0)]
        self.w.set_tool('polyline')
        self.assertEqual(self.c.snap.tracked, [])


class Parity(unittest.TestCase):
    """3. la coloration pair-impair dans une image."""

    def image(self, items, **kw):
        from vectordrive.io import raster
        doc = Document()
        doc.plate = None
        for it in items:
            doc.add(it)
        spec = raster.RasterSpec(dpi=254.0, margin=1.0, line_mm=0.0, tool_colors=False, **kw)    # 10 px par mm
        return raster.render(doc, spec)

    def at(self, img, x, y, h=20):
        return img.pixelColor(round((x + 1) * 10), round((h + 1 - y) * 10)).name()

    def test_hole_in_a_group_only(self):
        from vectordrive.ui.parity_fill import ALPHA
        tint = round(255 - ALPHA)
        big, small = rect(0, 0, 20, 20), rect(5, 5, 10, 10)
        img = self.image([Group(children=[big, small])], parity=True)
        self.assertEqual(self.at(img, 10, 10), '#ffffff')                    # le trou
        c = img.pixelColor(30, 110)
        self.assertAlmostEqual(c.red(), tint, delta=2)                       # la teinte de l'écran, pas opaque
        img = self.image([rect(0, 0, 20, 20), rect(5, 5, 10, 10)], parity=True)
        self.assertEqual(self.at(img, 10, 10), self.at(img, 2, 10))          # pas groupés : une seule teinte
        img = self.image([Group(children=[rect(0, 0, 20, 20), rect(5, 5, 10, 10)])])
        self.assertEqual(self.at(img, 2, 10), '#ffffff')                     # case décochée : comme avant

    def test_by_bands_the_same(self):
        from unittest import mock
        from vectordrive.ui import parity_fill as PF
        items = [Group(children=[rect(0, 0, 20, 20), Shape(path=geom.Path([geom.circle((10, 10), 6)]))]),
                 rect(3, 3, 5, 15)]
        whole = self.image(items, parity=True)
        with mock.patch.object(PF.PageFill, 'BAND', 37):
            self.assertEqual(self.image(items, parity=True), whole)

    def test_as_on_screen(self):
        """La même scène au plan de travail : les mêmes surfaces colorées, au même ton."""
        from vectordrive.ui.canvas import Canvas
        items = [Group(children=[rect(0, 0, 20, 20), rect(5, 5, 10, 10), rect(8, 8, 4, 4)]), rect(16, 1, 3, 3)]
        img = self.image(items, parity=True)
        c = Canvas()
        self.addCleanup(c.deleteLater)
        doc = Document()
        for it in items:
            doc.add(it)
        c.set_document(doc)
        c.resize(400, 400)
        c.show_fill, c.fill_mode, c.tool_colors, c.show_grid = True, 'pair', False, False
        c.fit()
        screen = c.grab().toImage()

        def seen(x, y):
            p = c.to_screen(x, y)
            return screen.pixelColor(round(p.x()), round(p.y())).name()
        blank = seen(6.5, 10)                                                # dans le trou : la page
        for x, y in ((2, 10), (6.5, 10), (10, 10), (17.5, 2.5), (14, 14), (12.5, 6)):
            self.assertEqual(self.at(img, x, y) != '#ffffff', seen(x, y) != blank, (x, y))
        self.assertEqual(self.at(img, 17.5, 2.5), self.at(img, 2, 10))

    def test_box_of_the_dialogs(self):
        from vectordrive.ui import export_dialog as ED
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            w.canvas.doc.plate = None
            w.canvas.doc.add(Group(children=[rect(0, 0, 20, 20), rect(5, 5, 10, 10)]))
            d = ED.ExportDialog(w, False)
            key = next(k for k, f in d._formats.items() if ED.kind_of(f) == 'image')
            d.format.setCurrentIndex(d.format.findData(key))
            self.assertFalse(d.fields['pair'].isHidden())
            self.assertFalse(d.current()['options']['pair'])
            d.fields['pair'].setChecked(True)
            self.assertFalse(d.fields['rempli'].isEnabled())                 # l'un ou l'autre
            out = os.path.join(tempfile.mkdtemp(), 'a.png')
            opts = dict(d.current()['options'], dpi=254.0, marge=1.0, trait=0.0)
            ED.export_items(w, [it for L in w.canvas.doc.layers for it in L.items], out, opts)
            img = QImage(out)
            self.assertEqual(self.at(img, 10, 10), '#ffffff')
            self.assertNotEqual(self.at(img, 2, 10), '#ffffff')
            self.assertEqual(w.RASTER_LABELS['parity'], 'Coloration pair-impair, comme à l’écran')
            d.deleteLater()
        finally:
            w.modified = False
            w.close()


class Touch3D(unittest.TestCase):
    """4. rectangle de la vue 3D : objets touchés, le calcul seul."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.core import measure3d as M
        a, b = pave(0, 0, 0, 40, 30, 20), pave(10, -30, 0, 25, -10, 12, first=6)
        cls.sc = M.Scene.from_model(*(np.concatenate([x, y]) for x, y in zip(a, b)))
        cls.mvp = camera((90, -120, 110), (20, 5, 8))

    def rect(self, r, kinds, touch=True, **kw):
        from vectordrive.core import pick3d as PK
        return PK.rect_items(self.sc, kinds, self.mvp, 640, 480, r, touch=touch, **kw)

    def test_faces_against_every_pixel(self):
        """Les faces touchées : exactement celles qu'un rayon par pixel du rectangle rencontre (à un pixel près)."""
        from vectordrive.core import pick3d as PK

        def rays(r):
            xy = np.array([(x, y) for y in np.arange(r[1], r[3], 1.5) for x in np.arange(r[0], r[2], 1.5)])
            o, d = PK.screen_rays(self.mvp, 640, 480, xy)
            t = self.sc.tris
            got = set()
            for i in range(len(xy)):
                n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
                k = ((t[:, 0] - o[i]) * n).sum(1) / (n @ d[i])
                p = o[i] + k[:, None] * d[i]
                into = np.ones(len(t), bool)
                for j in range(3):
                    e = t[:, (j + 1) % 3] - t[:, j]
                    into &= (np.cross(e, p - t[:, j]) * n).sum(1) >= -1e-9
                into &= k > 0
                if into.any():
                    hit = np.flatnonzero(into)
                    got.add(int(self.sc.face_of[hit[np.argmin(k[hit])]]))
            return got
        rng = np.random.default_rng(22)
        for _ in range(40):
            x, y = rng.uniform(150, 420, 1)[0], rng.uniform(100, 330, 1)[0]
            w, h = rng.uniform(5, 90, 2)
            r = (x, y, x + w, y + h)
            got = {it.face for it in self.rect(r, {'surfaces'})}
            self.assertLessEqual(rays((x + 1, y + 1, x + w - 1, y + h - 1)), got, r)
            self.assertLessEqual(got, rays((x - 1.5, y - 1.5, x + w + 1.5, y + h + 1.5)), r)

    def test_more_than_inside_never_less(self):
        kinds = {'points', 'aretes', 'surfaces', 'contours3d'}
        for r in ((200, 150, 400, 330), (0, 0, 640, 480), (300, 200, 340, 240)):
            for through in (False, True):
                inside = {it.key for it in self.rect(r, kinds, touch=False, through=through)}
                touched = {it.key for it in self.rect(r, kinds, through=through)}
                self.assertLessEqual(inside, touched)
        self.assertEqual(self.rect((300, 200, 340, 240), {'surfaces'}, touch=False), [])
        self.assertTrue(self.rect((300, 200, 340, 240), {'surfaces'}))
        self.assertEqual(self.rect((2, 2, 20, 20), kinds), [])                # du vide

    def test_edge_crossing(self):
        from vectordrive.core import pick3d as PK
        xy, _ok = PK.project(self.mvp, 640, 480, [(20, 0, 20)])              # au milieu d'une arête du dessus
        x, y = xy[0]
        r = (x - 6, y - 6, x + 6, y + 6)
        self.assertEqual(self.rect(r, {'aretes'}, touch=False), [])
        got = self.rect(r, {'aretes'})
        self.assertEqual(len(got), 1)
        self.assertEqual(sorted(map(tuple, np.round(got[0].pts, 6).tolist())), [(0, 0, 20), (40, 0, 20)])
        xy, _ok = PK.project(self.mvp, 640, 480, [(20, 30, 0)])              # une arête cachée derrière la pièce
        x, y = xy[0]
        r = (x - 3, y - 3, x + 3, y + 3)
        self.assertEqual(self.rect(r, {'aretes'}), [])
        self.assertEqual(len(self.rect(r, {'aretes'}, through=True)), 1)      # filaire : tout


class Keys3D(Win):
    """4. la touche E dans la vue 3D."""

    def setUp(self):
        super().setUp()
        from vectordrive.io.model3d import Model3D
        self.w.set_view_mode('3d')
        self.v = v = self.w.panel3d.view
        tris, face, edges = pave(0, 0, 0, 40, 30, 20)
        m = Model3D(tris, np.full((len(tris), 3), 0.7), edges, 'pave')
        m.face_of = face
        v.set_model(m)
        self.w.panel3d.set_pick('filtre')
        v.pick_filters, v.display, v.zoom = {'surfaces'}, 'aretes', 0.4
        v.set_view('iso')
        self.addCleanup(self.w.settings.remove, 'vue3d/filtres_clic')
        self.w.canvas.band_touch = False

    def mouse(self, kind, pos, held=LEFT):
        t = {'press': QEvent.Type.MouseButtonPress, 'move': QEvent.Type.MouseMove,
             'release': QEvent.Type.MouseButtonRelease}[kind]
        ev = QMouseEvent(t, pos, pos, NONE if kind == 'move' else LEFT, NONE if kind == 'release' else held, NOMOD)
        getattr(self.v, f'mouse{kind.capitalize()}Event')(ev)

    def key(self, t, repeat=False):
        ev = QKeyEvent(t, Qt.Key.Key_E, NOMOD, 'e', repeat)
        ev.ignore()
        self.v.event(ev)
        return ev.isAccepted()

    def corner(self):
        """Un coin à l'écran juste sous le milieu du dessus : le rectangle tiré du vide coupe la pièce."""
        from vectordrive.core import pick3d as PK
        xy, _ok = PK.project(list(self.v.camera().data()), self.v.width(), self.v.height(), [(20, 15, 20)])
        return QPointF(*xy[0])

    def test_toggle_during_the_drag_and_kept_in_2d(self):
        v, w = self.v, self.w
        self.assertFalse(self.key(QEvent.Type.ShortcutOverride))             # hors du geste : son raccourci d'avant
        self.mouse('press', QPointF(4, 4))
        self.mouse('move', self.corner())
        self.assertTrue(self.key(QEvent.Type.ShortcutOverride))
        self.assertTrue(self.key(QEvent.Type.KeyPress))
        self.assertTrue(v.band_touch and w.canvas.band_touch)
        self.assertEqual(w.settings.value('dessin/rectangle_selection'), 'touche')
        self.key(QEvent.Type.KeyPress, repeat=True)                          # tenue : une seule bascule
        self.assertTrue(v.band_touch)
        self.mouse('release', self.corner())
        self.assertIn(1, v.sel_faces)                                        # le dessus, seulement traversé
        self.assertTrue(self.key(QEvent.Type.ShortcutOverride, repeat=True))     # encore tenue : ne lance rien
        self.key(QEvent.Type.KeyRelease)
        self.assertFalse(self.key(QEvent.Type.ShortcutOverride))
        self.mouse('press', QPointF(4, 4))
        self.mouse('move', self.corner())
        self.key(QEvent.Type.KeyPress)
        self.mouse('release', self.corner())
        self.assertFalse(v.band_touch)
        self.assertEqual(v.sel_faces, set())                                 # entièrement incluses : aucune

    def test_the_note_is_painted(self):
        from unittest import mock
        from vectordrive.ui import band_note
        v = self.v
        self.mouse('press', QPointF(4, 4))
        self.mouse('move', self.corner())
        got = []
        img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
        for _ in range(2):
            img.fill(0)
            p = QPainter(img)
            with mock.patch.object(band_note, 'paint_note', lambda *a, **k: got.append(a[4])):
                v.paint_selector(p)
            p.end()
            self.key(QEvent.Type.KeyPress)
        self.assertEqual(got, [False, True])
        self.mouse('release', QPointF(4, 4))


class Options(Win):
    """5. OK et Annuler de F10."""

    def test_three_times_and_coloured_in_every_theme(self):
        from vectordrive.ui import themes as T
        from vectordrive.ui.okcancel import GREEN, RED
        plain = QDialogButtonBox(OK | CANCEL, self.w)
        usual = {k: plain.button(k).sizeHint() for k in (OK, CANCEL)}
        plain.deleteLater()
        self.addCleanup(self.w.set_theme, 'clair')
        for theme in ('clair', 'sombre', 'contraste_clair', 'contraste_sombre'):
            self.w.set_theme(theme)
            d = self.w.options_dialog(exec_dialog=False)
            d.show()
            pump(3)
            for k, color in ((OK, GREEN[0]), (CANCEL, RED[0])):
                b = d.ok_box.button(k)
                self.assertGreaterEqual(b.width(), 3 * usual[k].width())
                self.assertGreaterEqual(b.height(), 3 * usual[k].height())
                im = b.grab().toImage()
                self.assertEqual(im.pixelColor(12, im.height() // 2).name(), color, theme)
                self.assertGreaterEqual(T.contrast(color, '#ffffff'), 4.5)
            d.reject()
            d.deleteLater()

    def test_they_still_work(self):
        d = self.w.options_dialog(exec_dialog=False)
        self.addCleanup(d.deleteLater)
        done = []
        d.finished.connect(done.append)
        d.ok_box.button(CANCEL).click()
        self.assertEqual(done, [0])

    def test_other_windows_keep_their_size(self):
        from vectordrive.ui.okcancel import MIN_HEIGHT, MIN_WIDTH, prominent
        box = QDialogButtonBox(OK | CANCEL)
        self.addCleanup(box.deleteLater)
        prominent(box)
        b = box.button(OK)
        self.assertEqual((b.minimumWidth(), b.minimumHeight()), (MIN_WIDTH, MIN_HEIGHT))


class Guide(Win):
    """6. F1."""

    def test_f1_shows_then_hides_the_panel(self):
        from vectordrive.ui import columns as C
        w, d = self.w, getattr(self.w, 'dock_guide', None)
        self.assertIsInstance(d, QDockWidget, 'avant : une fenêtre modale')
        self.assertTrue(any(x is d for x in w.columns.docks()))
        self.assertTrue(d.isHidden())
        self.assertIsNone(d.widget(), 'rien de fait au lancement')
        self.assertIn('guide', C.ON_DEMAND)
        self.assertEqual(w.A['guide'].shortcut().toString(), 'F1')
        w.A['guide'].trigger()
        pump()
        self.assertTrue(w.columns.in_front(d))
        self.assertEqual(w.columns.side(d), 'droite')
        text = d.widget().toPlainText()
        self.assertIn('Guide des commandes', text)
        self.assertIn(w.A['guide'].text(), text)
        w.A['guide'].trigger()
        pump()
        self.assertTrue(d.isHidden())

    def test_behind_a_tab_it_comes_forward(self):
        w, d = self.w, self.w.dock_guide
        w.A['guide'].trigger()
        pump()
        other = w.dock_layers if hasattr(w, 'dock_layers') else w.dock_snap
        w.columns.show_in(other, 'droite', True)
        other.raise_()
        pump()
        if w.columns.in_front(d):
            self.skipTest('l’autre panneau n’est pas dans la même pile')
        w.A['guide'].trigger()
        pump()
        self.assertTrue(w.columns.in_front(d))
        self.assertFalse(d.isHidden())

    def test_moved_and_read_again(self):
        w, d = self.w, self.w.dock_guide
        w.columns.move(d, 'gauche')
        pump()
        self.assertGreater(len(d.widget().toPlainText()), 5000)              # rempli, même montré sans F1
        w.A['guide'].trigger()
        pump()
        w.A['guide'].trigger()
        pump()
        self.assertEqual(w.columns.side(d), 'gauche', 'remontré à la place qu’on lui a donnée')
        self.assertFalse(d.widget().refresh())                               # rien de changé : la page lue reste
        w.A['snap_mark'].setText('Un nom d’essai')
        self.assertTrue(d.widget().refresh())
        self.assertIn('Un nom d’essai', d.widget().toPlainText())


if __name__ == '__main__':
    unittest.main()
