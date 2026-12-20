"""Round « rgomme » (demande du 17/12 : « outil gomme maj+e de Vcraft (configurable click droit sur bouton) ») : la
Gomme sur Maj+G (décision du 17/12, dans tous les jeux) ; clic droit sur son bouton : diamètre, forme du bout
(rondeur, angle), précision des courbes, cible (sélection s'il y en a une sinon tout, sélection seule, tout), retenus ;
Alt+glisser : rectangle de gomme ; les courbes gommées restent des courbes (pas de polyligne de centaines de points) ;
contours non entamés gardés tels quels, gomme tangente sans effet ; textes épargnés ; calques masqués ou verrouillés
jamais touchés ; un pas d'annulation par geste ; formes liées à un parcours signalées ; gros dessin."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgomme.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeyEvent, QKeySequence, QMouseEvent, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import eraser as ER, geom, pathops  # noqa: E402
from vectordrive.core.document import Layer, Shape, Text  # noqa: E402
from vectordrive.core.geom import Cubic, Line, Path  # noqa: E402

BEFORE = 'avant : la gomme n’avait ni touche, ni forme, ni rectangle, et aplatissait les courbes'
KEYS = ('cad/gomme', 'cad/gomme_outil', 'fao/formes_parcours', 'raccourcis/jeu')


def segs(path) -> int:
    return sum(len(c.segments) for c in path.contours)


def ev(kind, buttons, alt=False):
    mods = Qt.KeyboardModifier.AltModifier if alt else Qt.KeyboardModifier.NoModifier
    return QMouseEvent(kind, QPointF(0, 0), QPointF(0, 0), Qt.MouseButton.LeftButton, buttons, mods)


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        for k in KEYS:
            self.w.settings.remove(k)
            self.addCleanup(self.w.settings.remove, k)
        self.addCleanup(self.clean)
        self.c = self.w.canvas
        self.c.selection = []

    def clean(self):
        self.w.set_tool('select')
        self.w.canvas.doc.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def add(self, contour, layer=None):
        sh = Shape(path=Path([contour]), tool=0)
        (layer or self.c.doc.layers[0]).items.append(sh)
        return sh

    def drag(self, pts, alt=False):
        """Un geste de la gomme à la souris (appui, déplacements, lâcher)."""
        self.w.set_tool('eraser')
        t = self.c.tool_obj
        c = self.c
        t.press(c.to_screen(*pts[0]), pts[0], ev(QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton, alt))
        for p in pts[1:-1]:
            t.move(c.to_screen(*p), p, ev(QEvent.Type.MouseMove, Qt.MouseButton.LeftButton, alt))
        t.release(c.to_screen(*pts[-1]), pts[-1], ev(QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton, alt))
        return t


class Shortcut(Base):
    def test_shift_g_is_the_eraser_in_every_set(self):
        """Décision du 17/12 : Maj+G pour la gomme dans tous les jeux ; Exporter garde Maj+E là où il l'a."""
        from vectordrive.ui import shortcuts as S
        self.assertEqual(self.w._default_shortcuts.get('tool_eraser'), ['Shift+G'], BEFORE)
        for scheme in list(S.schemes()) + ['typeedit_classique']:
            self.w.settings.setValue('raccourcis/jeu', scheme)             # retiré à la fin
            self.w._apply_shortcuts()
            a = self.w.A['tool_eraser']
            self.assertEqual([s.toString() for s in a.shortcuts()], ['Shift+G'], scheme)
            others = [k for k, b in self.w.A.items() if k != 'tool_eraser' and
                      any(s.toString() == 'Shift+G' for s in b.shortcuts())]
            self.assertEqual(others, [], scheme)                           # Maj+G était libre : rien de volé
            self.assertTrue(a.toolTip().startswith('Gomme : '))
            key = QKeySequence('Shift+G').toString(QKeySequence.SequenceFormat.NativeText)
            self.assertIn(f'({key})', a.toolTip())                          # la touche du jeu actif
            self.assertNotIn('Maj+E', a.toolTip())
        got = S.effective({'tool_eraser': ['Shift+G'], 'export': ['Ctrl+E']}, 'typeedit_classique')
        self.assertIn('Shift+E', got['export'])                             # Exporter garde Maj+E
        self.w.A['tool_eraser'].trigger()
        self.assertEqual(self.c.tool, 'eraser')

    def test_a_set_that_takes_shift_g_leaves_the_eraser_without_key(self):
        """Un jeu qui donnerait Maj+G à une autre action : rien n'est volé, la gomme reste sans touche."""
        from vectordrive.ui import shortcuts as S
        entries = [('ID_FICHIER_EXPORTER', 'Shift+G')]
        with mock.patch.object(S, 'scheme_entries', return_value=entries):
            got = S.effective({'tool_eraser': ['Shift+G'], 'export': []}, 'typeedit')
        self.assertEqual(got['export'], ['Shift+G'])
        self.assertEqual(got['tool_eraser'], [])
        self.assertEqual(self.w._default_shortcuts.get('tool_eraser'), ['Shift+G'], BEFORE)


class Settings(Base):
    def test_right_click_menu_opens_the_eraser_settings(self):
        btn = next((b for b in self.w.findChildren(QToolButton)
                    if b.defaultAction() is self.w.A['tool_eraser'] and self.w._button_menu_args(b)), None)
        self.assertIsNotNone(btn)
        self.assertTrue(hasattr(self.w, 'eraser_settings'), BEFORE)
        with mock.patch.object(self.w, 'eraser_settings') as es:
            kw = self.w._button_menu_args(btn)
            m = self.w._ribbon_button_menu(btn, QPoint(0, 0), exec_menu=False, **kw)     # construit, jamais exécuté
            first = m.actions()[0]
            self.assertIn('Gomme', first.text())
            self.assertIs(m.defaultAction(), first)
            first.trigger()                                                 # l'action du menu : les réglages
            es.assert_called_once()
        m.deleteLater()

    def test_settings_are_applied_and_kept(self):
        got = self.w.eraser_settings(params={'diameter': 4.0, 'roundness': 50.0, 'angle': 30.0, 'precision': 0.02,
                                             'target': 'tout'})
        self.assertEqual(got['diameter'], 4.0)
        self.assertAlmostEqual(self.c.eraser_radius, 2.0)
        self.assertEqual(self.c.eraser_opts, {'angle': 30.0, 'roundness': 50.0, 'precision': 0.02, 'target': 'tout'})
        self.assertEqual(self.w.eraser_settings(params={'diameter': 0.0})['diameter'], 0.1)       # jamais nul
        self.w.eraser_settings(params={'diameter': 6.0, 'roundness': 500.0, 'target': '???'})
        self.assertEqual(self.c.eraser_opts['roundness'], 100.0)                   # bornée
        self.assertEqual(self.c.eraser_opts['target'], 'tout')                     # illisible : la précédente
        from vectordrive.ui.main_window import MainWindow
        w2 = MainWindow()                                                   # retenus d'une session à l'autre
        try:
            self.assertAlmostEqual(w2.canvas.eraser_radius, 3.0)
            self.assertEqual(w2.canvas.eraser_opts['angle'], 30.0)
            self.assertEqual(w2.canvas.eraser_opts['target'], 'tout')
        finally:
            w2.modified = False
            w2.close()
            w2.deleteLater()

    def test_the_settings_window_proposes_the_current_diameter(self):
        self.c.eraser_radius = 2.5                                          # changé par [ et ]
        seen = {}
        real = self.w._ask

        def spy(key, title, spec, choices=None, params=None):
            seen['spec'] = {n: d for n, _t, d, _l in spec}
            seen['choices'] = choices
            return real(key, title, spec, choices=choices, params=params)
        with mock.patch.object(self.w, '_ask', side_effect=spy):
            self.w.eraser_settings(params={})
        self.assertEqual(seen['spec']['diameter'], 5.0)
        self.assertEqual([v for v, _t in seen['choices']['target']], ['auto', 'selection', 'tout'])


class Geometry(unittest.TestCase):
    def test_closed_curves_stay_curves(self):
        circ = Path([geom.circle((0, 0), 20)])
        pts = [(-30 + i * 0.5, 0.02 * ((i % 3) - 1)) for i in range(121)]     # un passage qui tremble (< 1 pixel)
        region = ER.eraser_region(pts, 2.0)
        cut = ER.cutter(pts, 2.0, precision=0.01, smooth=0.05)
        out = ER.erase(circ, region, 0.01, cut)
        self.assertEqual(len(out.contours), 2)                              # coupé en deux, chaque morceau fermé
        self.assertTrue(all(c.closed for c in out.contours))
        self.assertLess(segs(out), 80)                                      # avant : plus de 500 segments
        self.assertTrue(any(isinstance(s, Cubic) for c in out.contours for s in c.segments))
        ref = pathops._to_shapely(circ).difference(region).area
        self.assertAlmostEqual(pathops.area(out) / ref, 1.0, delta=0.005)

    def test_open_paths_keep_untouched_segments(self):
        arc = geom.Contour(geom.arc_conics((0, 0), 20, 20, 0, 180, 0), False)
        line = geom.polyline([(-40, 30), (0, 30), (40, 30)])
        region = ER.eraser_region([(0, -40), (0, 40)], 1.0)
        cut = ER.cutter([(0, -40), (0, 40)], 1.0)
        a = ER.erase(Path([arc]), region, 0.01, cut)
        self.assertEqual(len(a.contours), 2)
        self.assertLess(segs(a), 20)
        b = ER.erase(Path([line]), region, 0.01, cut)
        self.assertEqual([len(c.segments) for c in b.contours], [1, 1])
        self.assertTrue(all(isinstance(s, Line) for c in b.contours for s in c.segments))
        self.assertAlmostEqual(sum(c.length() for c in b.contours), 78.0, places=6)
        far = geom.polyline([(-40, 60), (-20, 70), (-10, 30.5)])           # 1er segment loin de la gomme
        d = ER.erase(Path([far, geom.polyline([(-5, 30), (5, 30)])]), region, 0.01, cut)
        self.assertIs(d.contours[0], far)                                   # non touché : le même contour

    def test_untouched_contours_are_kept_as_they_are(self):
        """Relecture : seuls les contours entamés changent ; les autres restent les mêmes objets, au même rang."""
        o1 = geom.circle((5, 5), 4)                                          # entamé
        hole = geom.circle((5, 5), 2).reversed()                             # le trou de o1, entamé aussi
        far1, far2 = geom.rect(30, 0, 5, 5), geom.circle((50, 5), 3)         # loin, sous la boîte du geste
        pts = [(0, 5), (10, 5), (40, 20), (60, 20)]
        region = ER.eraser_region(pts, 0.5)
        cut = ER.Cutters(pts, 0.5, precision=0.01)
        out = ER.erase(Path([far1, o1, hole, far2]), region, 0.01, cut)
        self.assertIs(out.contours[0], far1, BEFORE)
        self.assertIs(out.contours[-1], far2)
        self.assertEqual(len(out.contours), 4)                               # l’anneau coupé en deux morceaux
        self.assertIs(ER.erase(Path([far1]), region, 0.01, cut), None)

    def test_a_tangent_eraser_changes_nothing(self):
        sq = Path([geom.rect(0, 0, 10, 10)])
        for pts in ([(-1.0, -5.0), (-1.0, 15.0)], [(-5.0, -1.0), (15.0, -1.0)]):   # frôle un bord
            region = ER.eraser_region(pts, 1.0)
            self.assertIsNone(ER.erase(sq, region, 0.01, ER.Cutters(pts, 1.0)), BEFORE)
        circ = Path([geom.circle((0, 0), 5)])
        pts = [(-10.0, 6.0), (10.0, 6.0)]
        self.assertIsNone(ER.erase(circ, ER.eraser_region(pts, 1.0), 0.01, ER.Cutters(pts, 1.0)))
        rest = ER.erase(sq, ER.eraser_region([(-0.5, -5), (-0.5, 15)], 1.0), 0.01, ER.Cutters([(-0.5, -5), (-0.5, 15)],
                                                                                              1.0))
        self.assertAlmostEqual(pathops.area(rest), 95.0, places=4)          # entamé de 0,5 mm : gommé

    def test_cut_contours_follow_the_shape_direction(self):
        """Contre-vérification (« B8& ») : extérieurs horaires et trous trigonométriques d'origine ; les morceaux
        sortis de l'opération booléenne prennent le même sens, les contours intacts ne bougent pas."""
        outer = geom.rect(0, 0, 40, 10).reversed()                           # extérieur horaire
        h1 = geom.circle((5, 5), 2)                                          # trou entamé (trigonométrique)
        h2 = geom.circle((30, 5), 2)                                         # trou intact
        self.assertLess(outer.signed_area(), 0)
        self.assertGreater(h1.signed_area(), 0)
        pts = [(5.0, -5.0), (5.0, 15.0)]
        region = ER.eraser_region(pts, 0.5)
        out = ER.erase(Path([outer, h1, h2]), region, 0.01, ER.Cutters(pts, 0.5))
        self.assertIn(h2, out.contours)                                      # le même objet
        closed = [c for c in out.contours if c is not h2]
        self.assertEqual(len(closed), 2)                                     # l'extérieur coupé en deux
        self.assertTrue(all(c.signed_area(0.01) < 0 for c in closed), BEFORE)
        ref = pathops._to_shapely(Path([outer, h1, h2])).difference(region).area
        self.assertAlmostEqual(pathops.area(out), ref, delta=0.05)

    def test_elliptic_sweep_is_exact(self):
        """Bout elliptique : le passage d'un rond mappé (les courbes restent des courbes, aire exacte)."""
        pts = [(-30.0, 0.0), (30.0, 0.0)]
        region = ER.eraser_region(pts, 4.0, 45.0, 30.0)
        cut = ER.cutter(pts, 4.0, 45.0, 30.0)
        import math
        w = 2 * math.sqrt((4 * math.sin(math.radians(45))) ** 2 + (1.2 * math.cos(math.radians(45))) ** 2)
        exact = 60 * w + math.pi * 4 * 1.2                                   # bande + l'ellipse
        self.assertAlmostEqual(pathops.area(cut), exact, delta=exact * 1e-4)
        self.assertAlmostEqual(region.area, exact, delta=exact * 2e-3)
        self.assertLess(segs(cut), 40)

    def test_elliptic_tip_and_rectangle(self):
        thin = ER.eraser_region([(0, 0)], 5.0, 90.0, 20.0)                  # grand axe vertical, 2 mm de large
        x0, y0, x1, y1 = thin.bounds
        self.assertAlmostEqual(x1 - x0, 2.0, places=1)
        self.assertAlmostEqual(y1 - y0, 10.0, places=1)
        self.assertEqual(ER.rect_region((5, 6), (1, 2)).bounds, (1.0, 2.0, 5.0, 6.0))
        r = ER.cutter([], 0.0, rect=((1, 2), (5, 6)))
        self.assertAlmostEqual(pathops.area(r), 16.0, places=6)


class Tool(Base):
    def test_alt_drag_erases_a_rectangle_in_one_undo_step(self):
        sh = self.add(geom.rect(0, 0, 20, 10))
        line = self.add(geom.polyline([(0, 20), (20, 20)]))
        n = len(self.w._undo)
        t = self.drag([(5.0, -5.0), (6.0, 5.0), (8.0, 25.0)], alt=True)
        self.assertIsNone(t.box)
        self.assertEqual(len(sh.path.contours), 2, BEFORE)
        self.assertAlmostEqual(pathops.area(sh.path), 170.0, places=4)    # 200 − 3 × 10
        self.assertAlmostEqual(sum(c.length() for c in line.path.contours), 17.0, places=6)
        self.assertEqual(len(self.w._undo), n + 1)                          # un geste = un pas
        self.w.undo()
        self.assertAlmostEqual(pathops.area(self.c.doc.layers[0].items[0].path), 200.0, places=6)

    def test_a_flat_alt_rectangle_erases_nothing(self):
        """Relecture : Alt+glisser plat ou minuscule refusé (comme VectorCraft), aucun pas d'annulation."""
        sh = self.add(geom.circle((0, 0), 10))
        line = self.add(geom.polyline([(5, -20), (5, 20)]))
        before = (sh.path, line.path)
        n = len(self.w._undo)
        said = []
        self.c.measured.connect(said.append)
        self.c.scale = 4.0
        self.drag([(-20.0, 0.0), (20.0, 0.1)], alt=True)                    # 0,4 pixel de haut
        self.drag([(4.9, -30.0), (5.1, 30.0)], alt=True)                    # 0,8 pixel de large, sur le trait
        self.assertEqual((sh.path, line.path), before, BEFORE)
        self.assertEqual(len(self.w._undo), n)
        self.assertIn('étroit', said[-1])
        self.assertEqual(self.c.erase([], 0.0, rect=((-20.0, 0.0), (20.0, 0.001))), 0)

    def test_brackets_are_kept_between_sessions(self):
        self.w.set_tool('eraser')
        self.c.eraser_radius = 1.0
        self.c.tool_obj.key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_BracketRight, Qt.KeyboardModifier.NoModifier,
                                      ']'))
        self.assertAlmostEqual(self.c.eraser_radius, 1.25)
        from vectordrive.ui.main_window import MainWindow
        w2 = MainWindow()
        try:
            self.assertAlmostEqual(w2.canvas.eraser_radius, 1.25, msg=BEFORE)
        finally:
            w2.modified = False
            w2.close()
            w2.deleteLater()

    def test_a_heavy_gesture_runs_off_the_interface_thread(self):
        """Beaucoup de formes approchées : le calcul (sans objet Qt) passe par la barre d'attente, hors du fil de
        l'interface ; le résultat est le même, en un pas d'annulation."""
        from vectordrive.ui import canvas as CV, progress
        L = self.c.doc.layers[0]
        L.items += [Shape(path=Path([geom.circle((3 * i, 0), 1)]), tool=0) for i in range(30)]
        n = len(self.w._undo)
        real = progress.run
        with mock.patch.object(CV, 'ERASE_THREAD_SHAPES', 10, create=True), \
                mock.patch.object(progress, 'run', side_effect=real) as run:
            got = self.c.erase([(-5.0, 0.0), (100.0, 0.0)], 0.3)
        self.assertEqual(run.call_count, 1, BEFORE)
        self.assertEqual(got, 30)
        self.assertEqual(len(self.w._undo), n + 1)
        self.assertTrue(all(len(s.path.contours) == 2 for s in L.items[-30:]))

    def test_cancel_during_the_wait_bar_says_so(self):
        from vectordrive.ui import canvas as CV, progress
        sh = [self.add(geom.circle((3 * i, 0), 1)) for i in range(30)]
        before = [s.path for s in sh]
        n = len(self.w._undo)
        said = []
        self.c.measured.connect(said.append)
        with mock.patch.object(CV, 'ERASE_THREAD_SHAPES', 10, create=True), \
                mock.patch.object(progress, 'run', side_effect=progress.Cancelled()):
            self.drag([(-5.0, 0.0), (50.0, 0.0), (100.0, 0.0)])
        self.assertEqual([s.path for s in sh], before)
        self.assertEqual(len(self.w._undo), n)
        self.assertEqual(said[-1], 'Gomme annulée', BEFORE)

    def test_a_long_gesture_is_one_undo_step_and_stays_smooth(self):
        shapes = [self.add(geom.circle((x, 0), 8)) for x in (0, 30, 60)]
        n = len(self.w._undo)
        pts = [(-15 + i * 0.25, 0.2 * ((i % 4) - 1.5)) for i in range(361)]
        self.drag(pts)
        self.assertEqual(len(self.w._undo), n + 1)
        for s in shapes:
            self.assertEqual(len(s.path.contours), 2)
            self.assertLess(segs(s.path), 60, BEFORE)

    def test_targets(self):
        a = self.add(geom.rect(0, 0, 10, 10))
        b = self.add(geom.rect(0, 20, 10, 10))
        self.c.selection = [a]
        stroke = [(5, -5), (5, 35)]
        self.assertEqual(self.c.erase(stroke, 1.0), 1)                      # d'office : la sélection seule
        self.c.eraser_opts = dict(self.c.eraser_opts, target='tout')
        self.assertEqual(self.c.erase([(2, -5), (2, 35)], 1.0), 2, BEFORE)  # tout ce qu'elle touche
        self.c.eraser_opts = dict(self.c.eraser_opts, target='selection')
        self.c.selection = []
        self.assertEqual(self.c.erase([(8, -5), (8, 35)], 1.0), 0)          # sélection seule : sans elle, rien
        self.assertEqual(len(b.path.contours), 2)

    def test_hidden_locked_and_texts_are_never_erased(self):
        self.c.eraser_opts = dict(self.c.eraser_opts, target='tout')
        hidden = Layer(name='caché', visible=False)
        locked = Layer(name='verrou', locked=True)
        self.c.doc.layers += [hidden, locked]
        h = self.add(geom.rect(0, 0, 10, 10), hidden)
        k = self.add(geom.rect(0, 0, 10, 10), locked)
        s = self.add(geom.rect(0, 20, 10, 10))
        s.locked = True
        txt = Text(text='AB', size=5.0, matrix=geom.Affine.translation(0, 40))
        self.c.doc.layers[0].items.append(txt)
        self.c.selection = []
        said = []
        self.c.measured.connect(said.append)
        self.drag([(5.0, -5.0), (5.0, 20.0), (5.0, 50.0)])
        for sh in (h, k, s):
            self.assertEqual(len(sh.path.contours), 1)
        self.assertIn(txt, self.c.doc.layers[0].items)                      # le texte reste un texte
        self.assertEqual(getattr(self.c, 'erase_spared', None), 1, BEFORE)
        self.assertIn('texte', said[-1])

    def test_shape_of_a_toolpath_is_signalled(self):
        self.w.settings.setValue('fao/formes_parcours', 'clignoter')
        sh = Shape(path=Path([geom.rect(0, 0, 20, 10)]), tool=0)
        self.c.doc.add(sh)
        self.c.select([sh])
        op = self.w.cam_panel.new_operation('decoupe', exec_dialog=False)
        self.assertEqual([t.op_id for t in self.w.cam_panel.toolpaths], [op.id])
        self.drag([(5.0, -5.0), (6.0, 5.0), (8.0, 25.0)], alt=True)
        app.processEvents()
        self.assertAlmostEqual(pathops.area(sh.path), 170.0, places=4, msg=BEFORE)
        self.assertEqual(self.w.fao_guard.flagged, [sh.id])

    def test_big_drawing_builds_geometry_only_near_the_eraser(self):
        L = self.c.doc.layers[0]
        L.items += [Shape(path=Path([geom.circle((10 * (i % 100), 10 * (i // 100)), 3)]), tool=0) for i in range(5000)]
        real = ER.erase
        with mock.patch.object(ER, 'erase', side_effect=real) as er:
            n = self.c.erase([(-5 + i * 0.5, 0.5) for i in range(200)], 1.0)
        self.assertEqual(n, 10)                                             # x = 0 … 90 sur la 1re rangée
        self.assertLess(er.call_count, 50, BEFORE)                          # avant : les 5 000 formes

    def test_preview_and_cursor_paint(self):
        self.c.eraser_opts = dict(self.c.eraser_opts, roundness=40.0, angle=45.0)
        self.w.set_tool('eraser')
        t = self.c.tool_obj
        img = QImage(400, 300, QImage.Format.Format_ARGB32)
        img.fill(0)
        t.hover = (0.0, 0.0)
        p = QPainter(img)
        t.paint(p)                                                          # le bout seul (curseur)
        t.box = [(0.0, 0.0), (5.0, 5.0)]
        t.paint(p)                                                          # Alt+glisser : le rectangle
        t.box = None
        t.pts, t.radii = [(0.0, 0.0), (5.0, 1.0), (10.0, 0.0)], [1.0, 1.0, 1.0]
        t.paint(p)                                                          # le passage
        p.end()
        self.assertTrue(hasattr(t, 'opts'), BEFORE)
        t.cancel()
        self.assertIsNone(t.box)


if __name__ == '__main__':
    unittest.main()
