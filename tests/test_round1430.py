"""Round rvue3d (demande du 20/12) : « Mode 3D : le canva3D est trop chargé […] migrer tout ce qui s'est ajouté dans un
nouveau ruban-onglet "vue 3D" seulement visible en mode 3D » — la vue sur toute la place du dessin 2D, l'onglet « Vue
3D », les listes « Éléments » et « Usinages » en colonne, la légende sur une ligne, la barre compacte sans ruban."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rvue3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : la barre, la lecture et les deux listes prises sur la place de la vue 3D'
KEYS = ('vue3d/elements', 'vue3d/usinages', 'vue3d/legende')
BUTTONS = ('v3d_top', 'v3d_front', 'v3d_side', 'v3d_fit', 'view_engraver', 'view_iso', 'v3d_ortho', 'v3d_wire',
           'v3d_shaded', 'v3d_edges', 'v3d_xray', 'v3d_matter', 'v3d_stock', 'v3d_paths', 'v3d_rapids', 'v3d_tool',
           'v3d_grid', 'v3d_triad', 'v3d_origin', 'v3d_dims', 'v3d_elements', 'cam3d_ops_list', 'v3d_refresh',
           'anim_3d', 'v3d_image', 'cam3d_measure')


def pump(n=15):
    for _ in range(n):
        app.processEvents()


def tab(r, title):
    return next((i for i in range(r.count()) if r.tabText(i) == title), -1)


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.cam import model as M
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self.close)
        for k in KEYS:
            w.settings.remove(k)
        w.resize(1366, 768)
        w.show()
        pump()
        cp = w.cam_panel
        s = cp.setup()
        for name in ('Ébauche', 'Finition'):
            s.operations.append(M.Operation(name=name, kind='gravure'))
        cp.save(s)
        cp.toolpaths = [M.Toolpath(o.id, o.tool_id, [M.Move('rapid', 0, 0, 5), M.Move('feed', 0, 0, -1),
                                                     M.Move('feed', 40 + 10 * i, 30, -1)], name=o.name)
                        for i, o in enumerate(s.operations)]
        self.r = w.ribbon

    def close(self):
        if self.w.ribbon.collapsed:
            self.w.ribbon.toggle_collapsed()
        for k in KEYS:
            self.w.settings.remove(k)
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        pump(3)

    def current(self):
        return self.r.tabText(self.r.currentIndex())

    def go3d(self):
        self.w.show_toolpaths('3d')
        pump()
        return self.w.panel3d

    def shown(self, kind):
        return not self.w.docks_3d[kind].isHidden()


class Place(Base):
    def test_view_takes_the_whole_place(self):
        p = self.go3d()
        pump()
        self.assertEqual((p.view.width(), p.view.height()), (self.w.stage.width(), self.w.stage.height()), BEFORE)
        self.assertFalse(p.compact.isVisible())
        self.assertFalse(p.player.isVisible())

    def test_tab_only_in_3d_chosen_then_left(self):
        r, w = self.r, self.w
        i = tab(r, 'Vue 3D')
        self.assertGreaterEqual(i, 0, 'avant : pas d’onglet « Vue 3D »')
        self.assertFalse(r.isTabVisible(i))
        for title in ('Vue', 'CAD', 'FAO 2D'):
            r.setCurrentIndex(tab(r, title))
            w.set_view_mode('3d')
            self.assertEqual(self.current(), 'Vue 3D')
            w.set_view_mode('2d')
            self.assertFalse(r.isTabVisible(i))
            self.assertEqual(self.current(), title)

    def test_another_tab_chosen_in_3d(self):
        r, w = self.r, self.w
        r.setCurrentIndex(tab(r, 'CAD'))
        w.set_view_mode('3d')
        self.assertEqual(self.current(), 'Vue 3D')
        r.setCurrentIndex(tab(r, 'Vue'))
        w.set_view_mode('3d')                           # redemandée : l'onglet choisi reste
        self.assertEqual(self.current(), 'Vue')
        w.set_view_mode('2d')
        self.assertEqual(self.current(), 'Vue')

    def test_folded_or_hidden_tab_gives_the_compact_bar(self):
        from vectordrive.ui import ribbon_editor as RE
        p = self.go3d()
        self.w._set_ribbon_collapsed(True)               # Ctrl+F1
        pump()
        self.assertTrue(p.compact.isVisible())
        self.assertTrue(p.player.isVisible())
        self.assertLess(p.compact.height(), 45)          # une rangée
        self.w._set_ribbon_collapsed(False)
        pump()
        self.assertFalse(p.compact.isVisible())
        self.addCleanup(RE.set_hidden, self.w.settings, [])
        RE.set_hidden(self.w.settings, ['Vue 3D'])
        self.w._build_custom_tab()
        self.assertFalse(self.r.isTabVisible(tab(self.r, 'Vue 3D')))
        self.assertTrue(p.compact.isVisible())

    def test_compact_menus_press_the_same_buttons(self):
        p = self.go3d()
        p._fill_display_menu(p.compact_menus['affichage'])
        acts = {a.text(): a for a in p.compact_menus['affichage'].actions()}
        self.assertTrue(acts['Grille'].isChecked())
        acts['Grille'].trigger()
        self.assertFalse(p.view.grid)
        self.assertFalse(self.w.A['v3d_grid'].isChecked())
        p._fill_views_menu(p.compact_menus['vues'])
        self.assertIn('Tout voir', [a.text() for a in p.compact_menus['vues'].actions()])


class Commands(Base):
    def test_every_button_in_the_tab(self):
        page = self.r.page(tab(self.r, 'Vue 3D'))
        self.assertIsNotNone(page, 'avant : pas d’onglet « Vue 3D »')
        self.assertEqual([g.title.text() for g in page.groups()],
                         ['Vues', 'Affichage', 'Listes', 'Relief et coupe', 'Lecture', 'Outils'])
        acts = {b.defaultAction() for g in page.groups() for b in g.buttons()}
        for k in BUTTONS:
            self.assertIn(self.w.A[k], acts, k)
        for k in ('v3d_first', 'v3d_prev', 'v3d_play', 'v3d_next', 'v3d_last'):
            self.assertIn(k, self.w.A)
        self.r.setCurrentIndex(tab(self.r, 'Vue'))

    def test_fits_1366(self):
        self.go3d()
        pump()
        from PySide6.QtGui import QFontMetrics
        from tests.test_round672 import SAMPLE           # Segoe UI 9 : 435 px ; hors écran, police plus large
        wide = QFontMetrics(QApplication.font()).horizontalAdvance(SAMPLE) / 435
        self.assertTrue(self.r.page(tab(self.r, 'Vue 3D')).fit(int(1362 * max(1, wide))), 'tient sans défiler')

    def test_buttons_follow_the_view_both_ways(self):
        p, A = self.go3d(), self.w.A
        A['v3d_edges'].trigger()
        self.assertTrue(p.icon_buttons['v3d_edges'].isChecked())
        p.icon_buttons['v3d_shaded'].click()
        self.assertEqual([k for k in ('v3d_wire', 'v3d_shaded', 'v3d_edges') if A[k].isChecked()], ['v3d_shaded'])
        A['v3d_wire'].trigger()                          # le groupe suit encore
        self.assertEqual([k for k in ('v3d_wire', 'v3d_shaded', 'v3d_edges') if A[k].isChecked()], ['v3d_wire'])
        A['v3d_grid'].trigger()
        self.assertFalse(p.view.grid)
        p.elem_buttons['grille'].click()
        self.assertTrue(A['v3d_grid'].isChecked())
        p.view.set_ortho(True)
        self.assertTrue(A['v3d_ortho'].isChecked())
        self.assertTrue(p.view.ortho)

    def test_settings_mirrored(self):
        p, t = self.go3d(), self.w.view3d_tab
        for name in ('source', 'finesse', 'colors'):
            self.assertEqual([getattr(t, name).itemText(i) for i in range(getattr(t, name).count())],
                             [getattr(p, name).itemText(i) for i in range(getattr(p, name).count())], name)
            self.assertEqual(getattr(t, name).currentIndex(), getattr(p, name).currentIndex(), name)
        t.exag.setValue(2.5)
        self.assertEqual(p.exag.value(), 2.5)
        p.clip.setValue(p.clip.minimum() + 10)
        self.assertEqual(t.clip.value(), p.clip.value())
        t.colors.setCurrentIndex(1)
        self.assertEqual(p.colors.currentIndex(), 1)

    def test_player(self):
        p, t, A = self.go3d(), self.w.view3d_tab, self.w.A
        n = len(p.player.moves)
        self.assertGreater(n, 0)
        A['v3d_first'].trigger()
        self.assertEqual(t.slider.value(), p.player.slider.value())
        A['v3d_next'].trigger()
        self.assertEqual(p.player.slider.value(), 1)
        self.assertEqual(t.slider.value(), 1)
        t.slider.setValue(0)
        self.assertEqual(p.player.slider.value(), 0)
        A['v3d_play'].trigger()
        self.assertTrue(p.player.timer.isActive())
        self.assertEqual(A['v3d_play'].property('vd_icon'), 'v3d_pause')
        A['v3d_play'].trigger()
        self.assertEqual(A['v3d_play'].property('vd_icon'), 'v3d_play')
        self.assertTrue(t.counter.text())

    def test_a_command_brings_the_3d(self):
        self.assertEqual(self.w.view_mode(), '2d')
        self.w.A['v3d_top'].trigger()
        self.assertEqual(self.w.view_mode(), '3d')

    def test_play_without_path_says_why(self):
        self.w.cam_panel.toolpaths = []
        self.w.set_view_mode('3d')
        self.w.panel3d.refresh()
        self.w.A['v3d_play'].trigger()
        self.assertIn('Aucun parcours', self.w.statusBar().currentMessage())


class Lists(Base):
    def test_hidden_first_then_as_left(self):
        w = self.w
        self.go3d()
        self.assertFalse(self.shown('elements'), BEFORE)
        self.assertFalse(self.shown('ops'))
        w.A['v3d_elements'].trigger()
        w.A['cam3d_ops_list'].trigger()
        pump()
        self.assertTrue(self.shown('elements') and self.shown('ops'))
        self.assertEqual([w.columns.side(w.docks_3d[k]) for k in ('elements', 'ops')], ['gauche', 'droite'])
        w.set_view_mode('2d')
        pump()
        self.assertFalse(self.shown('elements') or self.shown('ops'))      # jamais en 2D
        w.set_view_mode('3d')
        pump()
        self.assertTrue(self.shown('elements') and self.shown('ops'))      # comme laissées
        w.docks_3d['elements'].close()                                    # sa croix
        pump()
        self.assertFalse(w.A['v3d_elements'].isChecked())
        w.set_view_mode('2d')
        w.set_view_mode('3d')
        pump()
        self.assertFalse(self.shown('elements'))
        self.assertTrue(self.shown('ops'))

    def test_offered_in_3d_only(self):
        w = self.w
        docks = list(w.docks_3d.values())
        self.assertFalse(any(w.columns.offered(d) or d.toggleViewAction().isVisible() for d in docks))
        self.go3d()
        self.assertTrue(all(w.columns.offered(d) and d.toggleViewAction().isVisible() for d in docks))
        w.set_view_mode('2d')
        docks[0].setVisible(True)                         # montré d'ailleurs, en 2D
        pump()
        self.assertTrue(docks[0].isHidden())

    def test_the_tab_before_comes_back(self):
        w = self.w
        self.go3d()
        front = [d for d in w.columns.docks() if w.columns.in_front(d)]
        w.A['cam3d_ops_list'].trigger()
        pump()
        self.assertTrue(w.columns.in_front(w.docks_3d['ops']))
        w.A['cam3d_ops_list'].trigger()
        pump()
        self.assertEqual([d for d in w.columns.docks() if w.columns.in_front(d)], front)

    def test_content(self):
        p = self.go3d()
        self.w.A['cam3d_ops_list'].trigger()
        self.assertEqual(p.ops_list.tree.topLevelItemCount(), 2)
        self.assertIs(self.w.docks_3d['ops'].widget(), p.ops_list)


class Legend(Base):
    def paint(self, v):
        img = QImage(v.width(), v.height(), QImage.Format.Format_ARGB32)
        pt = QPainter(img)
        v.paint_overlay(pt)
        pt.end()

    def click(self, v, pos):
        g = QPointF(v.mapToGlobal(pos.toPoint()))
        for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                              (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
            ev = QMouseEvent(kind, pos, g, Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier)
            (v.mousePressEvent if kind == QEvent.Type.MouseButtonPress else v.mouseReleaseEvent)(ev)

    def test_one_line_unfolded_by_a_click_and_kept(self):
        v = self.go3d().view
        self.assertEqual(len(v.legend_lines()), 1, 'avant : une ligne par parcours sur l’image')
        self.assertIn('Total', v.legend_lines()[0][0])
        self.paint(v)
        cam = (v.yaw, v.pitch)
        self.click(v, QPointF(20, 12))
        self.assertTrue(v.legend_open())
        self.assertEqual((v.yaw, v.pitch), cam)           # la vue n'a pas tourné
        self.assertEqual(len([1 for _t, c in v.legend_lines() if c is not None]), 2)   # un par parcours
        self.assertIn(self.w.settings.value('vue3d/legende'), (True, 'true'))
        self.paint(v)
        self.click(v, QPointF(20, 12))
        self.assertEqual(len(v.legend_lines()), 1)
        self.click(v, QPointF(300, 300))                  # ailleurs : rien
        self.assertFalse(v.legend_open())

    def test_messages_in_the_status_bar(self):
        p = self.go3d()
        p.info.setText('essai de message')
        self.assertEqual(self.w.statusBar().currentMessage(), 'essai de message')
        self.assertFalse(p.info.isVisible())
        self.w.set_view_mode('2d')
        self.w.statusBar().clearMessage()
        p.info.setText('en 2D')
        self.assertEqual(self.w.statusBar().currentMessage(), '')


class Alone(unittest.TestCase):
    def test_panel_without_window_keeps_its_bar(self):
        from vectordrive.ui.main_window import MainWindow
        from vectordrive.ui.view3d import Panel3D
        w = MainWindow()
        p = Panel3D(w)
        try:
            self.assertFalse(p.compact.isHidden())
            self.assertIs(p.split.widget(0), p.elements)  # ses listes à côté de la vue
            self.assertTrue(p.elements.isHidden())
        finally:
            p.deleteLater()
            w.modified = False
            w.close()


if __name__ == '__main__':
    unittest.main()
