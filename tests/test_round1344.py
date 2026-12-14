"""Round rsel3d (demande du 12/12) : « 3d click gauche sélecteur multiple (selon menu f3 points aretes surfaces
contour fermés 2d fermés 3d) » — logique pure `core/pick3d.py`, sélecteur de la vue 3D, menu F3 propre à la vue
3D ; relecture : visibilité d'un bloc, tracé groupé, pièce changée, clés stables, double clic, usinage."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsel3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeyEvent, QMatrix4x4, QMouseEvent, QPainter, QVector3D  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : pas de sélecteur multiple dans la vue 3D (core/pick3d.py absent, F3 = accrochages partout)'
L, R = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
NOMOD, CTRL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier
TOP, BOTTOM = 1, 0                                       # faces du pavé fabriqué


def PK():
    from vectordrive.core import pick3d
    return pick3d


def box(x0, y0, z0, x1, y1, z1):
    """Un pavé : (triangles (12, 3, 3), face de chacun — 0 dessous, 1 dessus —, arêtes (12, 2, 3))."""
    v = np.array([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                  (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], dtype=np.float64)
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    tris, face = [], []
    for f, (a, b, c, d) in enumerate(quads):
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
        face += [f, f]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
    return np.array(tris), np.array(face), np.array([(v[a], v[b]) for a, b in edges])


def scene(drawing=False):
    from vectordrive.core import measure3d as M
    tris, face, edges = box(0, 0, 0, 40, 30, 20)
    sc = M.Scene.from_model(tris, face, edges)
    if drawing:                                          # un carré fermé (rang 0) et une ligne ouverte (rang 1)
        sq = [(50, 0), (60, 0), (60, 10), (50, 10), (50, 0)]
        for a, b in zip(sq, sq[1:]):
            sc.curve_els.append(M.Element(M.LINE, np.array([a + (20.0,), b + (20.0,)]), what='dessin',
                                          ref=('dessin', 0)))
        sc.curve_els.append(M.Element(M.LINE, np.array([(70, 0, 20.0), (80, 0, 20.0)]), what='dessin',
                                      ref=('dessin', 1)))
        sc._cache = None
    return sc


def down(sc, x, y, filters, **kw):
    """Le clic vu de dessus (orthogonale : 0,05 mm par pixel, 10 px = 0,5 mm)."""
    return PK().pick_item((x, y, 100.0), (0, 0, -1.0), sc, filters, scale=(0.05, 0.0), **kw)


def mvp_of(eye, center, up=(0, 0, 1), w=640, h=480):
    m = QMatrix4x4()
    m.perspective(35.0, w / h, 0.1, 10000.0)
    m.lookAt(QVector3D(*eye), QVector3D(*center), QVector3D(*up))
    return list(m.data())


class Pure(unittest.TestCase):
    def test_filters_parse_dump(self):
        pk = PK()
        self.assertEqual(pk.FILTERS, ('points', 'aretes', 'surfaces', 'contours2d', 'contours3d'))
        self.assertEqual(pk.parse(None), set(pk.DEFAULT))
        self.assertEqual(pk.parse('autre chose'), set(pk.DEFAULT))
        self.assertEqual(pk.parse('aucune'), set())
        self.assertEqual(pk.parse('contours3d, surfaces'), {'surfaces', 'contours3d'})
        self.assertEqual(pk.dump({'contours3d', 'points'}), 'points contours3d')
        self.assertEqual(pk.dump(set()), 'aucune')
        for f in ({'aretes'}, set(), set(pk.FILTERS)):
            self.assertEqual(pk.parse(pk.dump(f)), f)

    def test_apply_set_add_toggle(self):
        pk = PK()
        a, b, c = pk.face_item(1), pk.point_item((1, 2, 3)), pk.loop_item(np.zeros((5, 3)))
        self.assertEqual([x.key for x in pk.apply([a], [b], 'set')], [b.key])
        self.assertEqual([x.key for x in pk.apply([a], [b, a], 'add')], [a.key, b.key])
        got = pk.apply([a, b], [pk.point_item((1, 2, 3)), c], 'toggle')        # même point : retiré
        self.assertEqual([x.key for x in got], [a.key, c.key])
        self.assertEqual(pk.apply([a], [None], 'set'), [])
        self.assertEqual(pk.counts(got), {'surface': 1, 'contour3d': 1})

    def test_click_by_filter(self):
        pk, sc = PK(), scene()
        f = down(sc, 20, 15, {'surfaces'})
        self.assertEqual((f.kind, f.face), ('surface', TOP))                  # le dessus, pas le dessous caché
        self.assertIsNotNone(f.measurable())
        under = PK().pick_item((20, 15, -100.0), (0, 0, 1.0), sc, {'surfaces'}, scale=(0.05, 0.0))
        self.assertEqual(under.face, BOTTOM)
        p = down(sc, 39.8, 29.9, {'points', 'surfaces'})
        self.assertEqual(p.kind, 'point')                                     # le sommet avant la face
        self.assertEqual(p.key, pk.point_item((40, 30, 20)).key)
        e = down(sc, 12, 0.2, {'points', 'aretes', 'surfaces'})
        self.assertEqual(e.kind, 'arete')                                     # l'arête avant la face
        self.assertEqual(sorted(map(tuple, np.round(e.pts, 6).tolist())), [(0, 0, 20), (40, 0, 20)])
        self.assertEqual(down(sc, 12, 0.2, {'surfaces'}).kind, 'surface')     # arête non offerte : la face
        self.assertIsNone(down(sc, 20, 15, set()))
        self.assertIsNone(down(sc, 20, 15, {'points', 'aretes'}))             # loin de tout point et arête
        self.assertIsNone(down(sc, 100, 100, {'surfaces'}))

    def test_closed_3d_contours(self):
        pk, sc = PK(), scene()
        a = down(sc, 20, 15, {'contours3d'})                                  # sur la face : son bord
        self.assertEqual(a.kind, 'contour3d')
        self.assertEqual(len(a.pts), 5)
        self.assertTrue(np.allclose(a.pts[0], a.pts[-1]))
        self.assertTrue(np.allclose(a.pts[:, 2], 20.0))
        b = down(sc, 12, 0.2, {'contours3d'})                                 # sur une arête : la face vers l'œil
        self.assertEqual(b.key, a.key)
        self.assertEqual(down(sc, 12, 0.2, {'aretes', 'contours3d'}).kind, 'arete')   # le plus fin l'emporte
        self.assertIsNotNone(b.measurable())
        ring = np.c_[np.cos(np.linspace(0, 2 * np.pi, 25)), np.sin(np.linspace(0, 2 * np.pi, 25)), np.zeros(25)]
        from vectordrive.core import measure3d as M
        self.assertTrue(np.allclose(pk.edge_loop(sc, M.curve(ring), ring[3]), ring))   # arête ronde fermée

    def test_closed_2d_contours(self):
        pk, sc = PK(), scene(drawing=True)
        c = down(sc, 55, 0.2, {'contours2d'}, closed2d={0})
        self.assertEqual(c.kind, 'contour2d')
        self.assertEqual(len(c.pts), 5)
        self.assertTrue(np.allclose(c.pts[0], c.pts[-1]))
        self.assertTrue(np.allclose(c.pts[:, 2], 20.0))                       # au plan du dessin
        self.assertIsNone(down(sc, 55, 0.2, {'contours2d'}, closed2d=()))    # pas fermé : pas offert
        self.assertIsNone(down(sc, 75, 0.2, {'contours2d'}, closed2d={0}))   # ligne ouverte
        self.assertIsNone(down(sc, 55, 0.2, {'aretes', 'surfaces'}, closed2d={0}))   # case décochée
        loops = pk.contours2d(sc, {0})
        self.assertEqual(list(loops), [0])
        self.assertTrue(np.allclose(loops[0], c.pts))

    def test_rectangle(self):
        pk, sc = PK(), scene()
        mvp = mvp_of((20, 15, 150), (20, 15, 0), up=(0, 1, 0))              # de dessus, en perspective
        full = (0, 0, 640, 480)
        got = pk.rect_items(sc, {'surfaces'}, mvp, 640, 480, full)
        self.assertEqual([it.face for it in got], [TOP])                     # côtés et dessous cachés
        seen = pk.rect_items(sc, {'surfaces'}, mvp, 640, 480, full, through=True)
        self.assertEqual(sorted(it.face for it in seen), list(range(6)))     # filaire : tout
        pts = pk.rect_items(sc, {'points'}, mvp, 640, 480, full)
        self.assertEqual(len(pts), 8)                                         # 4 sommets et 4 milieux du dessus
        self.assertTrue(all(abs(it.pts[0][2] - 20.0) < 1e-9 for it in pts))
        self.assertEqual(len(pk.rect_items(sc, {'points'}, mvp, 640, 480, full, through=True)), 20)
        self.assertEqual(len(pk.rect_items(sc, {'aretes'}, mvp, 640, 480, full)), 4)
        loops = pk.rect_items(sc, {'contours3d'}, mvp, 640, 480, full)
        self.assertEqual([len(it.pts) for it in loops], [5])
        xy, _ok = pk.project(mvp, 640, 480, [(40, 30, 20)])
        x, y = xy[0]
        corner = pk.rect_items(sc, {'points', 'aretes', 'surfaces'}, mvp, 640, 480, (x - 8, y - 8, x + 8, y + 8))
        self.assertEqual([it.key for it in corner], [pk.point_item((40, 30, 20)).key])
        self.assertEqual(pk.rect_items(sc, set(), mvp, 640, 480, full), [])
        d2 = scene(drawing=True)
        two = pk.rect_items(d2, {'contours2d'}, mvp_of((40, 15, 220), (40, 15, 0), up=(0, 1, 0)), 640, 480, full,
                            closed2d={0})
        self.assertEqual([it.kind for it in two], ['contour2d'])

    def test_project_and_rays(self):
        pk = PK()
        mvp = mvp_of((20, 15, 150), (20, 15, 0), up=(0, 1, 0))
        xy, ok = pk.project(mvp, 640, 480, [(20, 15, 0), (20, 15, 400)])
        self.assertTrue(ok[0])
        self.assertFalse(ok[1])                                               # derrière l'œil
        self.assertAlmostEqual(xy[0][0], 320.0, places=3)                    # caméra en simple précision (Qt)
        o, d = pk.screen_rays(mvp, 640, 480, [(320.0, 240.0)])
        self.assertTrue(np.allclose(d[0], (0, 0, -1), atol=1e-5))
        self.assertTrue(np.allclose(o[0][:2], (20, 15), atol=1e-3))


def screen(v, pt) -> QPointF:
    from vectordrive.core.pick3d import project
    xy, _ok = project(list(v.camera().data()), v.width(), v.height(), [pt])
    return QPointF(float(xy[0][0]), float(xy[0][1]))


def mev(kind, pos, button=L, mods=NOMOD):
    kinds = {'press': QEvent.Type.MouseButtonPress, 'release': QEvent.Type.MouseButtonRelease,
             'move': QEvent.Type.MouseMove}
    held = Qt.MouseButton.NoButton if kind == 'release' else button
    return QMouseEvent(kinds[kind], pos, pos, Qt.MouseButton.NoButton if kind == 'move' else button, held, mods)


def esc():
    return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NOMOD)


class Window(unittest.TestCase):
    """Une fenêtre principale jamais montrée, sa vue 3D sur un pavé fabriqué de 40 × 30 × 20."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.io.model3d import Model3D
        from vectordrive.ui.main_window import MainWindow
        cls.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        w.set_view_mode('3d')
        cls.p = w.panel3d
        cls.v = v = cls.p.view
        tris, face, edges = box(0, 0, 0, 40, 30, 20)
        cls.model = Model3D(tris, np.full((len(tris), 3), 0.7), edges, 'pave')
        cls.model.face_of = face
        v.resize(640, 480)
        v.set_model(cls.model)
        v.model_dz = 20.0

    @classmethod
    def tearDownClass(cls):
        cls.p.measure_distance(False)
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.assertTrue(hasattr(self.v, 'sel_items'), BEFORE)
        self.p.measure_distance(False)
        self.p.set_pick('filtre')
        self.v.pick_filters = set(PK().DEFAULT)
        self.v.clear_selection()
        self.v.display = 'aretes'
        self.v.set_ortho(False)
        self.v.set_view('iso')
        self.v.zoom = 0.4                                                     # du vide autour de la pièce
        self.addCleanup(self.w.settings.remove, 'vue3d/filtres_clic')
        self.addCleanup(self.v.clear_selection)

    def click(self, pt, mods=NOMOD, button=L):
        pos = screen(self.v, pt) if not isinstance(pt, QPointF) else pt
        self.v.mousePressEvent(mev('press', pos, button, mods))
        self.v.mouseReleaseEvent(mev('release', pos, button, mods))

    def drag(self, a, b, mods=NOMOD, button=L):
        v = self.v
        v.mousePressEvent(mev('press', a, button, mods))
        v.mouseMoveEvent(mev('move', QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2), button, mods))
        v.mouseMoveEvent(mev('move', b, button, mods))
        v.mouseReleaseEvent(mev('release', b, button, mods))


class Selector(Window):
    def test_selector_is_the_default_left_click(self):
        from vectordrive.ui import view3d
        self.assertIn('filtre', view3d.SELECT_MODES)
        self.assertEqual(view3d.FILTER_KEY, 'vue3d/filtres_clic')
        w = self.w
        self.assertEqual(w.panel3d.select.currentData(), 'filtre')
        self.assertEqual(self.v.select_mode, 'filtre')

    def test_click_ctrl_void_escape(self):
        pk, v = PK(), self.v
        self.click((20, 15, 20))                                              # le dessus
        self.assertEqual(v.sel_faces, {TOP})
        self.assertEqual([it.kind for it in v.sel_items], ['surface'])
        self.click((40, 30, 20), mods=CTRL)                                   # Ctrl : un sommet en plus
        self.assertEqual([it.kind for it in v.sel_items], ['surface', 'point'])
        self.assertEqual(v.sel_faces, {TOP})                                  # la face reste choisie
        self.assertIn('1 point(s)', v.selection_text())
        self.assertIn('1 surface(s)', v.selection_text())
        self.click((40, 30, 20), mods=CTRL)                                   # Ctrl encore : retiré
        self.assertEqual([it.kind for it in v.sel_items], ['surface'])
        self.click((10, 0, 20))                                               # un clic simple : l'arête seule
        self.assertEqual([it.kind for it in v.sel_items], ['arete'])
        self.assertEqual(v.sel_faces, set())
        self.click(QPointF(6, 6))                                             # dans le vide : tout effacé
        self.assertEqual((v.sel_items, v.sel_faces, v.sel_loops), ([], set(), []))
        self.click((20, 15, 20))
        v.keyPressEvent(esc())                                                # Échap : tout effacé
        self.assertEqual((v.sel_items, v.sel_faces), ([], set()))
        self.assertIsNotNone(pk)

    def test_filters_drive_the_click(self):
        v = self.v
        v.pick_filters = {'contours3d'}
        self.click((20, 15, 20))
        self.assertEqual([it.kind for it in v.sel_items], ['contour3d'])
        self.assertEqual(len(v.sel_loops), 1)                                 # l'usinage des contours le lit
        self.assertTrue(np.allclose(v.sel_loops[0][:, 2], 20.0))
        v.pick_filters = set()
        self.click((20, 15, 20))                                              # aucune case : rien de choisi
        self.assertEqual(v.sel_items, [])

    def test_rectangle_from_the_void(self):
        pk, v = PK(), self.v
        self.assertIsNone(v.face_at(QPointF(4, 4)))
        y0 = v.yaw
        self.drag(QPointF(4, 4), QPointF(636, 476))
        self.assertEqual(v.yaw, y0)                                           # la vue n'a pas tourné
        kinds = pk.counts(v.sel_items)
        self.assertIn(TOP, v.sel_faces)
        self.assertNotIn(BOTTOM, v.sel_faces)                                 # cachée
        self.assertLess(kinds['point'], 20)                                   # des points cachés
        self.assertGreater(kinds['arete'], 3)
        self.assertIsNone(v._rect)
        before = {it.key for it in v.sel_items}
        v.display = 'filaire'
        self.drag(QPointF(4, 4), QPointF(636, 476), mods=CTRL)                # Ctrl : ajoutés, filaire : tout
        self.assertTrue(before <= {it.key for it in v.sel_items})
        self.assertEqual(pk.counts(v.sel_items)['point'], 20)
        self.assertIn(BOTTOM, v.sel_faces)
        v.display = 'aretes'
        on_part = screen(v, (20, 15, 20))
        y0 = v.yaw
        n = len(v.sel_items)
        self.drag(on_part, QPointF(on_part.x() + 60, on_part.y() + 20))       # glissé sur la pièce : tourner
        self.assertNotEqual(v.yaw, y0)
        self.assertEqual(len(v.sel_items), n)

    def test_escape_cancels_the_rectangle(self):
        v = self.v
        self.click((20, 15, 20))
        v.mousePressEvent(mev('press', QPointF(4, 4)))
        v.mouseMoveEvent(mev('move', QPointF(300, 300)))
        self.assertIsNotNone(v._rect)
        v.keyPressEvent(esc())
        self.assertIsNone(v._rect)
        self.assertEqual(v.sel_faces, {TOP})                                  # la sélection reste
        v.mouseReleaseEvent(mev('release', QPointF(300, 300)))
        self.assertEqual(v.sel_faces, {TOP})

    def test_highlight_is_painted(self):
        v = self.v
        self.click((10, 0, 20))
        self.assertEqual([it.kind for it in v.sel_items], ['arete'])
        img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
        img.fill(0)
        pt = QPainter(img)
        v.paint_selector(pt)
        pt.end()
        q = screen(v, (10, 0, 20))
        c = img.pixelColor(round(q.x()), round(q.y()))
        self.assertGreater(c.red(), 200)                                     # orange, comme les faces choisies
        self.assertLess(c.blue(), 90)
        self.assertTrue(v._selector_shown())

    def test_mode_switch_keeps_faces(self):
        v, p = self.v, self.p
        self.click((20, 15, 20))
        self.click((40, 30, 20), mods=CTRL)
        p.set_pick('faces')                                                   # hors du sélecteur : le point lâché
        self.assertEqual(v.sel_items, [])
        self.assertEqual(v.sel_faces, {TOP})
        p.set_pick('filtre')                                                  # de retour : la face reprise
        self.assertEqual([(it.kind, it.face) for it in v.sel_items], [('surface', TOP)])

    def test_faces_to_layers_reads_the_selection(self):
        from vectordrive.ui.face2d_cmd import faces_to_layers
        w, v = self.w, self.v
        self.click((20, 15, 20))
        self.click((40, 30, 20), mods=CTRL)
        self.assertEqual(v.sel_faces, {TOP})                                  # la surface, le point à part
        doc = w.canvas.doc
        layers = faces_to_layers(w)
        try:
            self.assertEqual(len(layers), 1)                                  # la face choisie, un calque
        finally:
            for lay in layers:
                if lay in doc.layers:
                    doc.layers.remove(lay)

    def test_measure_takes_the_selection_and_keeps_priority(self):
        pk, v, p = PK(), self.v, self.p
        v._apply_items([pk.face_item(TOP), pk.point_item((20, 15, 0))])
        mode = p.measure_distance(True)
        try:
            self.assertIsNotNone(mode.first)
            self.assertIsNotNone(mode.second)
            self.assertAlmostEqual(mode.result.distance, 20.0, places=6)     # du point du dessous à la face du dessus
            n = len(v.sel_items)
            self.click((20, 15, 20))                                          # la mesure prend le clic
            self.assertEqual(len(v.sel_items), n)
            self.assertIsNone(mode.second)
        finally:
            p.measure_distance(False)
        self.assertEqual(v.select_mode, 'filtre')                             # le sélecteur rendu
        self.assertEqual(len(v.sel_items), 2)
        p.set_pick('faces')
        self.click((20, 15, 20))
        mode = p.measure_distance(True)                                       # mode « Faces » : rien de repris
        try:
            self.assertIsNone(mode.first)
        finally:
            p.measure_distance(False)

    def test_closed_2d_contours_in_the_window(self):
        from vectordrive.core.document import Shape
        from vectordrive.core.geom import Path, polyline
        v, doc = self.v, self.w.canvas.doc
        sq = Shape(path=Path([polyline([(50, 0), (60, 0), (60, 10), (50, 10)], closed=True)]))
        doc.add(sq)
        try:
            v.pick_filters = {'contours2d'}
            sc, loops = v.selector_scene()
            self.assertEqual(len(loops), 1)
            self.click((55, 0, 20))
            self.assertEqual([it.kind for it in v.sel_items], ['contour2d'])
            self.assertTrue(np.allclose(v.sel_items[0].pts[:, 2], 20.0))     # au plan du dessin
            self.assertIs(v.selector_scene()[0], sc)                          # gardée
        finally:
            for lay in doc.layers:
                if sq in lay.items:
                    lay.items.remove(sq)

    def test_filter_menu(self):
        pk, v, p, st = PK(), self.v, self.p, self.w.settings
        m = p.filter_menu(exec_menu=False)
        try:
            first = m.actions()[0]
            self.assertTrue(first.isCheckable() and first.isChecked())
            self.assertEqual(list(p.filter_boxes), list(pk.FILTERS))
            self.assertEqual({k for k, b in p.filter_boxes.items() if b.isChecked()}, set(pk.DEFAULT))
            p.set_pick('faces')
            p.filter_boxes['contours3d'].setChecked(True)                    # cocher : le sélecteur, retenu
            self.assertIn('contours3d', v.pick_filters)
            self.assertEqual(v.select_mode, 'filtre')
            self.assertEqual(pk.parse(st.value('vue3d/filtres_clic')), set(pk.DEFAULT) | {'contours3d'})
            p.filter_boxes['points'].setChecked(False)
            self.assertNotIn('points', v.pick_filters)
            self.assertNotIn('points', pk.parse(st.value('vue3d/filtres_clic')))
            first.setChecked(False)                                           # le sélecteur quitté
            self.assertEqual(v.select_mode, 'off')
            from vectordrive.ui.view3d import Panel3D
            st.setValue('vue3d/filtres_clic', 'contours3d surfaces')
            other = Panel3D(self.w)                                           # un panneau neuf : cases relues
            try:
                self.assertEqual(other.view.pick_filters, {'contours3d', 'surfaces'})
                self.assertEqual(other.view.select_mode, 'filtre')
            finally:
                other.deleteLater()
        finally:
            m.deleteLater()


    # --- relecture : F3 propre à la vue, pièce changée, double clic, clés stables, usinage, temps ---------------------
    def test_f3_is_local_to_the_3d_view_and_the_snap_action_keeps_its_meaning(self):
        w, p, v = self.w, self.p, self.v
        with mock.patch.object(p, 'filter_menu') as fm, mock.patch.object(w, 'snap_window') as sw:
            ov = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_F3, NOMOD)
            ov.ignore()
            QApplication.sendEvent(v, ov)
            self.assertTrue(ov.isAccepted())                                  # pris avant le raccourci de la fenêtre
            QApplication.sendEvent(v, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F3, NOMOD))
            fm.assert_called_once()                                           # F3 dans la vue 3D : le menu
            sw.assert_not_called()
            w.A['snap_window'].trigger()                                      # bouton du ruban, favoris : accrochages
            sw.assert_called_once()
            fm.assert_called_once()
        self.assertEqual(w.A['snap_window'].shortcut().toString(), 'F3')

    def test_new_model_new_scene(self):
        from vectordrive.io.model3d import Model3D
        v = self.v
        self.click((20, 15, 20))
        sc_a, _l = v.selector_scene()
        self.assertTrue(v.sel_items)
        v.set_relief(None)                                                    # relief : sélecteur lâché
        self.assertEqual((v.sel_items, v._sel_scene), ([], None))
        v.set_model(self.model)
        self.click((20, 15, 20))
        v.set_model(None)
        self.assertEqual((v.sel_items, v._sel_scene), ([], None))
        tris, face, edges = box(100, 0, 0, 140, 30, 20)
        b = Model3D(tris, np.full((len(tris), 3), 0.7), edges, 'autre')
        b.face_of = face
        try:
            v.set_model(b)
            v.model_dz = 20.0
            sc_b, _l = v.selector_scene()
            self.assertIsNot(sc_b, sc_a)
            self.assertAlmostEqual(float(sc_b.tris[..., 0].max()), 140.0)     # la scène de B, pas celle de A
        finally:
            v.set_model(self.model)
            v.model_dz = 20.0

    def test_double_click_on_an_element_keeps_the_view(self):
        v = self.v
        with mock.patch.object(v, 'set_view') as sv:
            v.mouseDoubleClickEvent(mev('press', screen(v, (20, 15, 20))))
            sv.assert_not_called()                                            # sur la pièce : la vue reste
            v.mouseDoubleClickEvent(mev('press', QPointF(6, 6)))
            sv.assert_called_once_with('iso')                                 # dans le vide : comme avant
        v.clear_selection()
        a, c = screen(v, (40, 30, 20)), screen(v, (0, 30, 20))
        v.mousePressEvent(mev('press', a, mods=CTRL))
        v.mouseReleaseEvent(mev('release', a, mods=CTRL))
        v.mouseDoubleClickEvent(mev('press', c, mods=CTRL))                   # 2e Ctrl+clic rapide : un double clic
        v.mouseReleaseEvent(mev('release', c, mods=CTRL))
        self.assertEqual([it.kind for it in v.sel_items], ['point', 'point'])

    def test_moved_bodies_keep_the_selection(self):
        v = self.v
        self.click((40, 30, 20))
        self.click((10, 0, 20), mods=CTRL)
        keys = [it.key for it in v.sel_items]
        self.assertEqual([it.body for it in v.sel_items], [0, 0])
        sc = v.selector_scene()[0]
        img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
        try:
            for k in range(3):                                                # animation : le corps 0 avance
                v.set_body_moves({0: (np.eye(3), np.array([5.0 * (k + 1), 0.0, 0.0]))})
                img.fill(0)
                pt = QPainter(img)
                v.paint_selector(pt)
                pt.end()
                self.assertIs(v._sel_scene[1], sc)                            # pas refaite à chaque image
                self.assertEqual([it.key for it in v.sel_items], keys)        # rien de perdu
            self.assertTrue(np.allclose(v.sel_items[0].pts[0], (55, 30, 20)))  # le point suit son corps
            self.click((55, 30, 20), mods=CTRL)                               # visé déplacé : même clé, retiré
            self.assertEqual([it.key for it in v.sel_items], keys[1:])
            v.clip = 10.0                                                     # la coupe change : gardée
            img.fill(0)
            pt = QPainter(img)
            v.paint_selector(pt)
            pt.end()
            self.assertEqual([it.key for it in v.sel_items], keys[1:])
        finally:
            v.clip = None
            v.set_body_moves({})

    def test_machining_without_a_surface_says_whole_part(self):
        pk, v, p = PK(), self.v, self.p
        v._apply_items([pk.point_item((40, 30, 20))])
        with mock.patch.object(p, '_has_part', return_value=True), \
                mock.patch.object(p, 'machine_selection') as ms, mock.patch.object(p, '_say') as say:
            p.machine3d('ebauche3d', exec_dialog=False)
            self.assertIn('Aucune surface choisie', say.call_args[0][0])
            self.assertTrue(ms.call_args[1]['whole'])
            say.reset_mock()
            v.clear_selection()
            p.machine3d('ebauche3d', exec_dialog=False)                       # rien de choisi : rien de dit
            say.assert_not_called()
            v._apply_items([pk.face_item(TOP)])
            p.machine3d('ebauche3d', exec_dialog=False)
            say.assert_not_called()
            self.assertFalse(ms.call_args[1]['whole'])

    def test_stable_keys_and_vanished_elements(self):
        from vectordrive.core.document import Shape
        from vectordrive.core.geom import Path, polyline
        v, doc = self.v, self.w.canvas.doc
        self.click((10, 0, 20))
        key = v.sel_items[0].key
        v._sel_scene = None                                                   # scène refaite : l'arête reste
        v.selector_scene()
        self.assertEqual([it.key for it in v.sel_items], [key])
        sq = Shape(path=Path([polyline([(50, 0), (60, 0), (60, 10), (50, 10)], closed=True)]))
        other = Shape(path=Path([polyline([(70, 0), (80, 0), (80, 10), (70, 10)], closed=True)]))
        doc.add(sq)
        lay = next(L for L in doc.layers if sq in L.items)
        try:
            v.pick_filters = {'contours2d'}
            self.click((55, 0, 20))
            it = v.sel_items[0]
            self.assertEqual(it.key, ('contour2d', id(sq), 0))                # l'objet du dessin, pas son rang
            lay.items.insert(lay.items.index(sq), other)                      # son rang change
            v.selector_scene()
            self.assertEqual([x.key for x in v.sel_items], [it.key])
            lay.items.remove(sq)                                              # effacé : sorti de la sélection
            v.selector_scene()
            self.assertEqual(v.sel_items, [])
        finally:
            for x in (sq, other):
                if x in lay.items:
                    lay.items.remove(x)

    def test_rectangle_and_paint_time_on_many_faces(self):
        import time
        from vectordrive.io.model3d import Model3D
        v = self.v
        tris, face, segs = terrain(140, 4)
        m = Model3D(tris, np.full((len(tris), 3), 0.7), segs, 'terrain')
        m.face_of = face
        try:
            v.resize(1280, 800)
            v.set_model(m)
            v.zoom = 0.6
            v.selector_scene()
            t = time.perf_counter()
            items = v.select_rect((2, 2, 1278, 798))
            dt = time.perf_counter() - t
            c = PK().counts(items)
            self.assertGreater(c.get('surface', 0), 500)
            self.assertGreater(c.get('arete', 0), 500)
            self.assertLess(dt, 6.0, f'rectangle : {dt:.2f} s')               # avant : des dizaines de secondes
            img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
            img.fill(0)
            pt = QPainter(img)
            t = time.perf_counter()
            v.paint_selector(pt)
            dt = time.perf_counter() - t
            pt.end()
            self.assertLess(dt, 0.5, f'tracé : {dt:.3f} s')
        finally:
            v.resize(640, 480)
            v.set_model(self.model)
            v.model_dz = 20.0


def terrain(n, step):
    """Un terrain de n × n cellules (2 n² triangles), une face par carreau de step × step cellules, ses arêtes."""
    xs = np.linspace(0, 100.0, n + 1)
    X, Y = np.meshgrid(xs, xs)
    P = np.dstack([X, Y, 20 + 2 * np.sin(X / 7) * np.cos(Y / 9)])
    a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
    tris = np.concatenate([np.stack([a, b, c], axis=2).reshape(-1, 3, 3),
                           np.stack([a, c, d], axis=2).reshape(-1, 3, 3)])
    i = np.arange(n)
    cell = ((i[None, :] // step) + (n // step + 1) * (i[:, None] // step)).reshape(-1)
    segs = []
    for k in range(0, n + 1, step):
        segs += [np.stack([P[k, :-1], P[k, 1:]], axis=1), np.stack([P[:-1, k], P[1:, k]], axis=1)]
    return tris, np.concatenate([cell, cell]), np.concatenate(segs)


class Batched(unittest.TestCase):
    def test_visible_matches_ray_by_ray(self):
        from vectordrive.core import measure3d as M
        pk = PK()
        tris, face, segs = terrain(24, 4)
        sc = M.Scene.from_model(tris, face, segs)
        rng = np.random.default_rng(7)
        pts = np.c_[rng.uniform(0, 100, (400, 2)), rng.uniform(15, 25, 400)]
        mvp = mvp_of((50, -60, 90), (50, 50, 20))
        got = pk.visible(sc, mvp, 640, 480, pts)
        xy, _ok = pk.project(mvp, 640, 480, pts)
        o, d = pk.screen_rays(mvp, 640, 480, xy)
        slack = max(float(np.ptp(tris.reshape(-1, 3), axis=0).max()) * 1e-3, 1e-6)
        want = []
        for i in range(len(pts)):                                             # un rayon à la fois, tous les triangles
            hit = M.ray_tris(tris, o[i], d[i])
            want.append(hit is None or hit[0] >= float((pts[i] - o[i]) @ d[i]) - slack)
        self.assertEqual(got.tolist(), want)
        self.assertTrue(0 < got.sum() < len(pts))                             # des vus et des cachés
        self.assertTrue(pk.visible(sc, mvp, 640, 480, pts, through=True).all())

    def test_edge_keys_and_segments(self):
        pk = PK()
        e = np.array([(0, 0, 0), (5, 0, 0), (10, 0, 0)], dtype=float)
        self.assertEqual(pk.edge_key(e), pk.edge_key(e[::-1]))                # quel que soit son sens
        self.assertNotEqual(pk.edge_key(e), pk.edge_key(e + (0, 1, 0)))
        packed = pk.pack([e, e[:2] + (0, 5, 0), e[:1]])
        mvp = mvp_of((5, 0, 50), (5, 0, 0), up=(0, 1, 0))
        self.assertEqual(pk.segments(mvp, 640, 480, packed).shape, (6, 2))    # 2 + 1 segments, deux bouts chacun


if __name__ == '__main__':
    unittest.main()
