"""Round rnav3d (demande du 12/12) : « reprendre les commandes de vectorcraft (click g sel click droit rot affichage
origine) » — logique pure `core/nav3d.py`, souris de la vue 3D, élément et commande « Origine »."""
import math
import os
import pathlib
import tempfile
import unittest
from tests._source import window_source  # la fenêtre : main_window.py et mainwin/*.py
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rnav3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeyEvent, QMatrix4x4, QMouseEvent, QPainter, QVector3D  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : glisser droit déplaçait la vue, pas de menu au clic droit, pas d’origine montrée'
ROOT = pathlib.Path(__file__).resolve().parents[1]
L, R, MID = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton
NOMOD = Qt.KeyboardModifier.NoModifier
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


def NV():
    from vectordrive.core import nav3d
    return nav3d


def mvp_of(eye, center, up=(0, 0, 1), ortho=None, w=640, h=480):
    """Les 16 nombres d'une caméra fabriquée (comme `View3D.camera`), colonne par colonne."""
    m = QMatrix4x4()
    if ortho:
        m.ortho(-ortho * w / h, ortho * w / h, -ortho, ortho, -1000, 1000)
    else:
        m.perspective(35.0, w / h, 0.1, 10000.0)
    m.lookAt(QVector3D(*eye), QVector3D(*center), QVector3D(*up))
    return list(m.data())


class Pure(unittest.TestCase):
    def test_gestures_by_scheme(self):
        nv = NV()
        self.assertEqual(nv.DEFAULT_SCHEME, 'vectorcraft')
        self.assertEqual(nv.scheme_of(None), 'vectorcraft')
        self.assertEqual(nv.scheme_of('Classique'), 'classique')
        self.assertEqual(nv.scheme_of('autre'), 'vectorcraft')
        for scheme, ctrl, expect in (('vectorcraft', False, ('tourner', 'tourner', 'deplacer')),
                                     ('vectorcraft', True, ('tourner', 'deplacer', 'deplacer')),
                                     ('classique', False, ('tourner', 'deplacer', 'deplacer')),
                                     ('classique', True, ('tourner', 'deplacer', 'deplacer'))):
            got = tuple(nv.drag_action(scheme, b, ctrl=ctrl) for b in ('gauche', 'droit', 'milieu'))
            self.assertEqual(got, expect, (scheme, ctrl))
        self.assertIsNone(nv.drag_action('vectorcraft', None))
        ca = nv.click_action
        self.assertEqual(ca('vectorcraft', 'gauche', 0), 'choisir')
        self.assertEqual(ca('vectorcraft', 'gauche', 3), 'choisir')
        self.assertIsNone(ca('vectorcraft', 'gauche', 4))                     # un glisser : pas un clic
        self.assertEqual(ca('vectorcraft', 'droit', 1), 'menu')
        self.assertIsNone(ca('classique', 'droit', 1))                        # comme avant : rien
        self.assertEqual(ca('classique', 'gauche', 1), 'choisir')
        self.assertIsNone(ca('vectorcraft', 'milieu', 0))
        self.assertIsNone(ca('vectorcraft', 'gauche', None))
        for b in ('gauche', 'droit', 'milieu'):                               # la mesure en cours d'abord
            self.assertEqual(ca('vectorcraft', b, 0, measuring=True), 'mesure')
            self.assertIsNone(ca('vectorcraft', b, 9, measuring=True))

    def test_wrap_orbit_snap(self):
        nv = NV()
        self.assertEqual(nv.wrap(190), -170)                                  # comme `wrap` de VectorCraft
        self.assertEqual(nv.wrap(-180), -180)
        self.assertEqual(nv.wrap(180), -180)
        self.assertEqual(nv.wrap(7, True), 0)
        self.assertEqual(nv.wrap(8, True), 15)
        self.assertEqual(nv.wrap(float('nan')), 0.0)
        self.assertEqual(nv.orbit(30, 20, 10, 4), (25.0, 22.0))               # 0,5° par pixel
        self.assertEqual(nv.orbit(2, 0, 10, 0)[0], 357.0)                     # azimut dans [0, 360[
        self.assertEqual(nv.orbit(0, 80, 0, 100)[1], nv.PITCH_MAX)            # hauteur bornée
        self.assertEqual(nv.orbit(0, -80, 0, -100)[1], -nv.PITCH_MAX)
        self.assertEqual(nv.orbit(float('nan'), 0, 0, 0), (0.0, 0.0))
        self.assertEqual(nv.snapped(37.0, 23.0), (37.0, 23.0))
        self.assertEqual(nv.snapped(37.0, 23.0, True), (30.0, 30.0))
        self.assertEqual(nv.snapped(-8.0, 88.0, True), (345.0, nv.PITCH_MAX))
        self.assertEqual(nv.snapped(359.0, 0.0, True), (0.0, 0.0))
        y, p = 0.0, 0.0                                                       # pas de dérive : angles bruts cumulés
        for _ in range(10):
            y, p = nv.orbit(y, p, -3, 1)
        self.assertEqual(nv.snapped(y, p, True), (15.0, 0.0))
        self.assertEqual((round(y, 9), round(p, 9)), (15.0, 5.0))

    def test_project_and_origin_from_above(self):
        nv = NV()
        mvp = mvp_of((0, 0, 100), (0, 0, 0), up=(0, 1, 0), ortho=50)         # de dessus, X à droite, Y en haut
        x, y, w = nv.project(mvp, 640, 480, (0, 0, 0))
        self.assertAlmostEqual(x, 320)
        self.assertAlmostEqual(y, 240)
        self.assertGreater(w, 0)
        mk = nv.origin_marker(mvp, 640, 480, (0, 0, 0), 10.0)
        self.assertTrue(mk['inside'])
        self.assertEqual(mk['pin'], mk['center'])
        axes = {n: (ax - 320, ay - 240) for n, ax, ay in mk['axes']}
        self.assertEqual(set(axes), {'X', 'Y'})                               # Z vu de bout : pas tracé
        self.assertGreater(axes['X'][0], 0)
        self.assertAlmostEqual(axes['X'][1], 0, places=6)
        self.assertLess(axes['Y'][1], 0)                                      # écran : y vers le bas
        self.assertAlmostEqual(math.hypot(*axes['X']), 48.0, places=3)        # 10 mm à 4,8 px/mm : dans 26..70
        self.assertAlmostEqual(math.hypot(*axes['Y']), 48.0, places=3)
        self.assertIsNone(nv.project(mvp[:15], 640, 480, (0, 0, 0)))
        self.assertIsNone(nv.origin_marker(mvp, 0, 480))

    def test_origin_marker_lengths_depth_and_edges(self):
        nv = NV()
        mvp = mvp_of((100, -100, 80), (0, 0, 0))                              # perspective, en biais
        mk = nv.origin_marker(mvp, 640, 480, (0, 0, 0), 1000.0)              # très long : borné
        self.assertEqual(len(mk['axes']), 3)
        lens = {n: math.hypot(ax - mk['center'][0], ay - mk['center'][1]) for n, ax, ay in mk['axes']}
        self.assertAlmostEqual(max(lens.values()), nv.AXIS_PX[1])
        mk2 = nv.origin_marker(mvp, 640, 480, (0, 0, 0), 0.001)              # très court : allongé
        lens2 = {n: math.hypot(ax - mk2['center'][0], ay - mk2['center'][1]) for n, ax, ay in mk2['axes']}
        self.assertAlmostEqual(max(lens2.values()), nv.AXIS_PX[0], places=3)
        r1 = sorted(lens.values())
        r2 = sorted(lens2.values())
        self.assertLess(abs(r1[0] / r1[-1] - r2[0] / r2[-1]), 0.05)          # le raccourci des axes gardé
        names = [n for n, _x, _y in mk['axes']]                               # du plus loin au plus proche :
        self.assertEqual(names, ['Y', 'Z', 'X'])                              # œil en (100, -100, 80) : X le plus près
        behind = nv.origin_marker(mvp_of((0, 0, 10), (0, 0, 20)), 640, 480, (0, 0, 0), 5.0)
        self.assertIsNone(behind)                                             # derrière l'œil
        far = nv.origin_marker(mvp_of((500, 0, 100), (500, 0, 0), up=(0, 1, 0), ortho=50), 640, 480, (0, 0, 0))
        self.assertFalse(far['inside'])                                       # hors de la vue : épinglé au bord
        self.assertAlmostEqual(far['pin'][0], nv.EDGE_PX)
        self.assertAlmostEqual(far['pin'][1], 240.0)
        self.assertLess(far['center'][0], 0)


def box(x0, y0, z0, x1, y1, z1):
    """Un pavé : (triangles (12, 3, 3), arêtes (12, 2, 3))."""
    v = np.array([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                  (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], dtype=np.float64)
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    tris = []
    for a, b, c, d in quads:
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
    edges = [(v[i], v[j]) for i, j in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
                                        (0, 4), (1, 5), (2, 6), (3, 7))]
    return np.array(tris), np.array(edges)


def mev(kind, pos, button=L, held=None, mods=NOMOD):
    kinds = {'press': QEvent.Type.MouseButtonPress, 'release': QEvent.Type.MouseButtonRelease,
             'move': QEvent.Type.MouseMove}
    if held is None:
        held = Qt.MouseButton.NoButton if kind == 'release' else button
    pos = QPointF(*pos)
    return QMouseEvent(kinds[kind], pos, pos, Qt.MouseButton.NoButton if kind == 'move' else button, held, mods)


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
        tris, edges = box(-5, -5, 0, 35, 25, 20)
        cls.model = Model3D(tris, np.full((len(tris), 3), 0.7), edges, 'pave')
        v.resize(640, 480)
        v.set_model(cls.model)
        v.model_dz = 20.0

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.assertTrue(hasattr(self.v, 'show_origin'), BEFORE)
        self.v.set_view('iso')
        self.v.set_ortho(False)
        self.addCleanup(self.w.settings.remove, 'vue3d/souris')

    def drag(self, button, d=(40, 20), mods=NOMOD, start=(300, 200)):
        v = self.v
        a = start
        b = (start[0] + d[0], start[1] + d[1])
        v.mousePressEvent(mev('press', a, button, mods=mods))
        v.mouseMoveEvent(mev('move', ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), button, mods=mods))
        v.mouseMoveEvent(mev('move', b, button, mods=mods))
        v.mouseReleaseEvent(mev('release', b, button, mods=mods))

    def click(self, button, pos=(320, 240), mods=NOMOD):
        self.v.mousePressEvent(mev('press', pos, button, mods=mods))
        self.v.mouseReleaseEvent(mev('release', (pos[0] + 1, pos[1] + 1), button, mods=mods))

    def state(self):
        v = self.v
        return v.yaw, v.pitch, (v.pan.x(), v.pan.y(), v.pan.z())


class Mouse(Window):
    def test_right_drag_rotates_and_left_drag_still_does(self):
        nv, v = NV(), self.v
        for button in (R, L):
            v.set_view('iso')
            y0, p0, pan0 = self.state()
            self.drag(button)
            ey, ep = nv.snapped(*nv.orbit(y0, p0, 40, 20))
            self.assertAlmostEqual(v.yaw, ey, places=9, msg=button)
            self.assertAlmostEqual(v.pitch, ep, places=9, msg=button)
            self.assertEqual(self.state()[2], pan0, button)                   # pas déplacée

    def test_middle_or_ctrl_right_drag_pans(self):
        v = self.v
        for button, mods in ((MID, NOMOD), (R, CTRL)):
            v.set_view('iso')
            y0, p0, pan0 = self.state()
            self.drag(button, mods=mods)
            self.assertEqual((v.yaw, v.pitch), (y0, p0), button)
            self.assertNotEqual(self.state()[2], pan0, button)

    def test_shift_snaps_to_15_degrees(self):
        v = self.v
        self.drag(R, d=(37, 11), mods=SHIFT)
        self.assertEqual(v.yaw % 15, 0)
        self.assertEqual(v.pitch % 15, 0)

    def test_escape_during_the_gesture_restores_the_view(self):
        v = self.v
        before = self.state()
        v.mousePressEvent(mev('press', (300, 200), R))
        v.mouseMoveEvent(mev('move', (360, 250), R))
        self.assertNotEqual(self.state(), before)
        v.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NOMOD))
        self.assertEqual(self.state(), before)
        v.mouseMoveEvent(mev('move', (400, 300), R))                          # le geste est fini
        self.assertEqual(self.state(), before)
        with mock.patch.object(v, 'context_menu') as menu:
            v.mouseReleaseEvent(mev('release', (300, 200), R))
        menu.assert_not_called()

    def test_left_click_selects_right_click_menu(self):
        v, p = self.v, self.p
        p.set_pick('faces')
        try:
            with mock.patch.object(v, 'select_at') as sel, mock.patch.object(v, 'context_menu') as menu:
                self.click(L)
                self.click(L, mods=CTRL)
                self.assertEqual(sel.call_count, 2)
                self.assertTrue(sel.call_args.kwargs['add'])
                menu.assert_not_called()
                self.click(R)
                menu.assert_called_once()
                self.drag(R)                                                  # glisser : pas de menu
                menu.assert_called_once()
                self.assertEqual(sel.call_count, 2)
        finally:
            p.set_pick('off')
        with mock.patch.object(v, 'pick_at') as pick:                         # « Points et cotes » : comme avant
            self.click(L)
        pick.assert_called_once()

    def test_classic_scheme_is_the_previous_use(self):
        v = self.v
        self.w.settings.setValue('vue3d/souris', 'classique')
        self.assertEqual(v.mouse_scheme(), 'classique')
        y0, p0, pan0 = self.state()
        self.drag(R)
        self.assertEqual((v.yaw, v.pitch), (y0, p0))                          # droit : déplace
        self.assertNotEqual(self.state()[2], pan0)
        v.set_view('iso')
        self.drag(L, d=(10, 10))
        self.assertAlmostEqual(v.yaw, (y0 - 10 * 0.4) % 360)                  # gauche : tourne comme avant
        self.assertAlmostEqual(v.pitch, max(-89.9, min(89.9, p0 + 10 * 0.3)))
        with mock.patch.object(v, 'context_menu') as menu:
            self.click(R)
        menu.assert_not_called()
        self.w.settings.setValue('vue3d/souris', 'vectorcraft')
        self.assertEqual(v.mouse_scheme(), 'vectorcraft')

    def test_measure_mode_keeps_priority(self):
        v = self.v
        meas = mock.Mock()
        v.measure3d = meas
        try:
            with mock.patch.object(v, 'context_menu') as menu, mock.patch.object(v, 'select_at') as sel:
                self.click(L)
                self.click(R)
                self.assertEqual(meas.released.call_count, 2)
                self.assertEqual(meas.released.call_args.args[1], R)        # clic droit : la mesure le prend
                menu.assert_not_called()
                sel.assert_not_called()
                y0 = v.yaw
                self.drag(R)                                                  # glisser : la vue tourne toujours
                self.assertNotEqual(v.yaw, y0)
                self.assertEqual(meas.released.call_count, 2)
        finally:
            v.measure3d = None


class Origin(Window):
    def test_element_button_and_command(self):
        w, p, v = self.w, self.p, self.v
        from vectordrive.ui import icons
        from vectordrive.ui.view3d import ELEMENT_FLAGS
        self.assertEqual(ELEMENT_FLAGS.get('origine'), 'show_origin')
        self.assertIn('v3d_origin', icons.ICONS)
        b = p.elem_buttons['origine']
        self.assertNotIn('v3d_origin', p.icon_buttons)                       # la liste des boutons d'avant gardée
        self.assertTrue(b.isChecked() and v.show_origin and w.A['v3d_origin'].isChecked())
        b.setChecked(False)
        self.assertFalse(v.show_origin)
        self.assertFalse(w.A['v3d_origin'].isChecked())                       # la commande suit
        self.assertIn('origine', p.elements_state()['hidden'])
        w.A['v3d_origin'].trigger()                                           # la commande : montrée
        self.assertTrue(v.show_origin and b.isChecked())
        w.A['v3d_origin'].trigger()
        self.assertFalse(v.show_origin or b.isChecked())
        p.apply_state(None)                                                   # un onglet neuf : montrée
        self.assertTrue(v.show_origin and b.isChecked() and w.A['v3d_origin'].isChecked())
        self.assertFalse(b.icon().isNull())
        self.assertTrue(b.toolTip().startswith('Origine'))

    def test_marker_at_the_program_origin(self):
        v = self.v
        from vectordrive.core.nav3d import project
        ox, oy = self.w.cam_panel.program_origin() or (0.0, 0.0)
        self.assertEqual(v.origin_xyz(), (ox, oy, 20.0))                      # pièce 3D : Z0 en haut de la pièce
        v.set_view('dessus')
        v.center_on(ox, oy, 0.0)                                              # le zéro de la plaque d'office : vu
        mk = v.origin_marker()
        x, y, _w = project(list(v.camera().data()), v.width(), v.height(), (ox, oy, 20))
        self.assertAlmostEqual(mk['center'][0], x)
        self.assertAlmostEqual(mk['center'][1], y)
        axes = {n: (ax - x, ay - y) for n, ax, ay in mk['axes']}
        self.assertGreater(axes['X'][0], 0)                                   # de dessus : X à droite, Y en haut
        self.assertLess(axes['Y'][1], 0)
        img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
        img.fill(0)
        pt = QPainter(img)
        v.paint_origin(pt)
        pt.end()
        ex, ey = axes['X']
        red = img.pixelColor(round(x + ex * 0.6), round(y + ey * 0.6))
        self.assertGreater(red.red(), 150)                                    # l'axe X tracé en rouge
        self.assertLess(red.green(), 120)
        self.assertGreater(img.pixelColor(round(x), round(y) - 3).alpha(), 0)  # la croix au centre
        rel = v.model
        v.model = None
        try:
            self.assertIsNone(v.origin_marker())                              # vue vide : rien
        finally:
            v.model = rel

    def test_paint_calls_origin_only_when_shown(self):
        v = self.v
        img = QImage(64, 64, QImage.Format.Format_ARGB32)
        with mock.patch.object(v, 'origin_marker', return_value=None) as om:
            pt = QPainter(img)
            v.paint_origin(pt)
            pt.end()
        om.assert_called_once()
        src = (ROOT / 'vectordrive' / 'ui' / 'view3d.py').read_text(encoding='utf-8')
        self.assertIn('if self.show_origin:\n                self.paint_origin(p)', src)   # paintGL
        self.assertIn('if self.show_origin and self.model is not None:', src)              # sans OpenGL

    def test_context_menu(self):
        v, p = self.v, self.p
        m = v.context_menu(exec_menu=False)
        texts = [a.text() for a in m.actions() if not a.isSeparator()]
        self.assertEqual(texts, ['Origine', 'Dessus', 'Face', 'Côté', 'Perspective', 'Tout voir', 'Orthogonale'])
        acts = {a.text(): a for a in m.actions()}
        self.assertTrue(acts['Origine'].isChecked())
        acts['Origine'].trigger()
        self.assertFalse(v.show_origin or p.elem_buttons['origine'].isChecked())
        v.context_menu(exec_menu=False).actions()[0].trigger()
        self.assertTrue(v.show_origin and p.elem_buttons['origine'].isChecked())
        v.zoom = 3.0
        acts['Dessus'].trigger()
        from vectordrive.ui.view3d import VIEWS
        self.assertEqual((v.yaw, v.pitch, v.zoom), VIEWS['dessus'] + (1.0,))
        acts['Orthogonale'].trigger()
        self.assertTrue(v.ortho and p.ortho.isChecked())                      # le bouton de la barre suit
        v.set_ortho(False)
        v.set_selection(faces=[0])
        try:
            texts = [a.text() for a in v.context_menu(exec_menu=False).actions() if not a.isSeparator()]
            self.assertEqual(texts[-1], 'Effacer la sélection')
            v.context_menu(exec_menu=False).actions()[-1].trigger()
            self.assertFalse(v.sel_faces)
        finally:
            v.clear_selection()


class Review(Window):
    """Relecture : un essai par défaut relevé."""

    def test_1_origin_follows_the_program_zero(self):
        from vectordrive.core.document import Plate
        w, v = self.w, self.v
        cp = w.cam_panel
        doc = cp.doc
        keep_fao, keep_o, keep_plate = doc.extra.get('fao'), doc.extra.get('origine'), doc.plate
        try:
            pl = Plate()
            pl.x, pl.y, pl.width, pl.height = -250.0, -200.0, 500.0, 400.0
            doc.plate = pl
            s = cp.setup()
            s.program_zero = 'plaque_hg'
            doc.extra['fao'] = s.to_dict()
            self.assertEqual(cp.program_origin(), (-250.0, 200.0))
            self.assertEqual(v.origin_xyz(), (-250.0, 200.0, 20.0))            # avant : (0, 0, 20)
            s.program_zero = 'plaque_centre'
            doc.extra['fao'] = s.to_dict()
            self.assertEqual(v.origin_xyz()[:2], (0.0, 0.0))                   # le réglage changé : suivi
            s.program_zero = 'dessin'
            doc.extra['fao'] = s.to_dict()
            doc.extra['origine'] = [12.5, -7.0]
            self.assertEqual(v.origin_xyz()[:2], (12.5, -7.0))                 # l'origine du dessin
            with mock.patch.object(cp, 'program_origin', wraps=cp.program_origin) as po:
                for _ in range(5):
                    v.origin_xyz()
            po.assert_not_called()                                            # rien n'a changé : gardé
            with mock.patch.object(v, 'update') as upd:
                w.program_changed()                                           # réglage FAO enregistré : redessiné
            upd.assert_called()
        finally:
            doc.plate = keep_plate
            for k, val in (('fao', keep_fao), ('origine', keep_o)):
                if val is None:
                    doc.extra.pop(k, None)
                else:
                    doc.extra[k] = val

    def test_2_classic_escape_does_nothing(self):
        v = self.v
        self.w.settings.setValue('vue3d/souris', 'classique')
        before = self.state()
        v.mousePressEvent(mev('press', (300, 200), L))
        v.mouseMoveEvent(mev('move', (360, 250), L))
        moved = self.state()
        self.assertNotEqual(moved, before)
        v.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NOMOD))
        self.assertEqual(self.state(), moved)                                 # comme avant le round
        v.mouseReleaseEvent(mev('release', (360, 250), L))

    def test_3_measure_keeps_escape(self):
        v = self.v
        meas = mock.Mock()
        meas.key.return_value = True
        v.measure3d = meas
        try:
            v.mousePressEvent(mev('press', (300, 200), L))
            v.mouseMoveEvent(mev('move', (360, 250), L))
            v.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NOMOD))
            self.assertEqual(meas.key.call_count, 1)                          # la mesure a Échap
            v.mouseReleaseEvent(mev('release', (360, 250), L))
        finally:
            v.measure3d = None

    def test_4_round_trip_is_a_drag(self):
        v = self.v
        with mock.patch.object(v, 'context_menu') as menu, mock.patch.object(v, 'select_at') as sel, \
                mock.patch.object(v, 'pick_at') as pick:
            for b in (R, L):
                v.mousePressEvent(mev('press', (300, 200), b))
                v.mouseMoveEvent(mev('move', (400, 200), b))
                v.mouseMoveEvent(mev('move', (301, 200), b))
                v.mouseReleaseEvent(mev('release', (301, 200), b))
            self.click(R)                                                     # un vrai clic : toujours le menu
        menu.assert_called_once()
        self.assertEqual(sel.call_count + pick.call_count, 0)

    def test_5_menu_deleted_when_closed(self):
        from PySide6.QtWidgets import QMenu
        v = self.v
        n0 = len(v.findChildren(QMenu))
        for _ in range(3):
            m = v.context_menu(QPointF(300, 200))
            self.assertTrue(m.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose))
            m.close()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        app.processEvents()
        self.assertEqual(len(v.findChildren(QMenu)), n0)

    def test_6_command_resynced(self):
        w, p, v = self.w, self.p, self.v
        a = w.A['v3d_origin']
        self.assertTrue(v.show_origin)
        a.blockSignals(True)                                                  # décochée sans que la vue le sache
        a.setChecked(False)
        a.blockSignals(False)
        p.apply_state(None)
        self.assertTrue(a.isChecked())                                        # la commande suit la vue
        p.elem_buttons['origine'].setChecked(False)
        a.blockSignals(True)
        a.setChecked(True)
        a.blockSignals(False)
        p.apply_state({'hidden': ['rapides', 'origine']})
        self.assertFalse(a.isChecked() or v.show_origin)
        p.apply_state(None)
        import inspect
        self.assertIn('self._sync_origin_action()', inspect.getsource(type(p)._init_elements))


class Texts(unittest.TestCase):
    def test_option_notice_and_sources(self):
        src = (ROOT / 'vectordrive' / 'ui' / 'options.py').read_text(encoding='utf-8')
        self.assertIn("C('vue3d/souris', 'Vue 3D : boutons de la souris', 'vectorcraft',", src)
        notices = (ROOT / 'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8')
        self.assertIn('`vectordrive/core/nav3d.py`', notices)
        head = (ROOT / 'vectordrive' / 'core' / 'nav3d.py').read_text(encoding='utf-8')[:3000]
        for s in ('VectorCraft', 'revolve_gizmo.rs', 'MIT', 'licences/vectorcraft-LICENSE-MIT.txt'):
            self.assertIn(s, head)
        mw = window_source()
        self.assertIn("a('v3d_origin', tr('Origine (3D)')", mw)

    def test_view_alone_uses_the_default(self):
        from vectordrive.ui.view3d import View3D
        v = View3D()
        try:
            self.assertEqual(v.mouse_scheme(), 'vectorcraft')                 # sans fenêtre : l'usage d'office
            v.set_origin_shown(False)                                         # sans panneau : la vue seule
            self.assertFalse(v.show_origin)
            self.assertIsNone(v.origin_marker())                              # vue vide
        finally:
            v.deleteLater()

    def test_option_value(self):
        from vectordrive.ui.options import value
        from PySide6.QtCore import QSettings
        st = QSettings(os.path.join(tempfile.mkdtemp(), 'o.ini'), QSettings.Format.IniFormat)
        self.assertEqual(value(st, 'vue3d/souris'), 'vectorcraft')
        st.setValue('vue3d/souris', 'classique')
        self.assertEqual(value(st, 'vue3d/souris'), 'classique')


if __name__ == '__main__':
    unittest.main()
