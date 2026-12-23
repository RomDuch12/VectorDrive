"""Round r3d (demande du 07/12) : « Mode 3d améliorer fonctions : bouton icones et affichage dynamique des
affiché/masqué; ».

La barre du plan de travail en 3D en boutons à icônes groupés (mêmes fonctions qu'avant), libellés selon F10 ; la
liste « Éléments » : une case par élément, parcours, corps et calque ; un élément montré ou masqué ne recharge rien
(les tracés déjà sur la carte graphique restent, `visible_draws` saute ceux de l'élément masqué) ; l'œil d'un parcours
ne refait que le tampon des trajectoires (simulation : leurs traits seuls masqués) ; règle 2D ↔ 3D : un parcours =
son œil, « Trajectoires » = le calque Trajectoires, un calque = sa visibilité dans le dessin ; état retenu par onglet.

Pas de carte graphique : les tampons sont des faux (`FakeBuf`) ; aucun menu n'est ouvert ; la fenêtre n'est jamais
montrée."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'r3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QSize, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.ui import icons  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : boutons et cases à cocher en texte, montrer ou masquer rechargeait toute la vue 3D'
#: deux outils, des rapides entre les deux
ISO = ("T1 M6\nG0 X0 Y0 Z5\nG1 Z-1 F500\nG1 X50\nG1 Y10\nG0 Z5\nT2 M6\nG0 X0 Y20 Z5\nG1 Z-0.5\nG1 X40\n"
       "G1 Y30\nG0 Z5\n")


class FakeBuf:
    """Un tampon OpenGL d'essai : ce qu'il tient, s'il a été détruit."""
    made = 0

    def __init__(self, arr):
        FakeBuf.made += 1
        self.arr = arr
        self.destroyed = False

    def destroy(self):
        self.destroyed = True

    def bind(self):
        pass

    def release(self):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        f = pathlib.Path(tempfile.mkdtemp()) / 'prog.nc'
        f.write_text(ISO, encoding='ascii')
        w.view_nc_program(str(f))
        self.p = w.panel3d
        self.v = self.p.view
        self.v._buffer = lambda arr: FakeBuf(arr)

    def tearDown(self):
        self.w.set_toolpaths_visible(True)
        self.w.settings.remove('vue/ruban_libelles')
        self.w.settings.remove('vue3d/elements')
        self.w.settings.remove('vue/ruban_icones')
        self.w.settings.remove('vue/calque_trajectoires')
        self.w._agent_away = 0
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()

    def upload(self, display='ombre'):
        v = self.v
        v.display = display
        v._upload()
        v._dirty = False
        return list(v._bufs)

    def tags(self):
        """Les éléments des tracés faits à la prochaine image."""
        v = self.v
        return [t for d, t in zip(v._draws, v._tags) if any(d[0] is e[0] for e in v.visible_draws())]


class Bar(Base):
    NAMES = ('v3d_top', 'v3d_front', 'v3d_side', 'view_engraver', 'view_iso', 'zoom_fit', 'v3d_ortho', 'v3d_wire',
             'v3d_shaded', 'v3d_edges', 'v3d_xray', 'v3d_matter', 'v3d_stock', 'v3d_paths', 'v3d_rapids', 'v3d_tool',
             'grid', 'v3d_triad', 'v3d_dims', 'v3d_elements', 'refresh', 'anim_3d', 'v3d_image')

    def test_icon_buttons_keep_their_functions(self):
        p, v = self.p, self.v
        self.assertTrue(hasattr(p, 'icon_buttons'), BEFORE)
        self.assertEqual(tuple(p.icon_buttons), self.NAMES)
        imgs = []
        for name, b in p.icon_buttons.items():
            self.assertIn(name, icons.ICONS)
            self.assertFalse(b.icon().isNull(), name)
            self.assertTrue(b.toolTip().startswith(b.text()), name)           # la bulle : le libellé d'abord
            imgs.append(b.icon().pixmap(QSize(32, 32)).toImage())
        self.assertEqual(len({img.cacheKey() for img in imgs}), len(imgs))
        for i in range(len(imgs)):                                            # toutes différentes
            for j in range(i + 1, len(imgs)):
                self.assertNotEqual(imgs[i], imgs[j], (self.NAMES[i], self.NAMES[j]))
        self.assertIn('(7)', p.icon_buttons['v3d_top'].toolTip())              # la touche dans la bulle
        from vectordrive.ui.view3d import VIEWS
        for name, key in (('v3d_top', 'dessus'), ('v3d_front', 'face'), ('v3d_side', 'cote'),
                          ('view_engraver', 'graveur'), ('view_iso', 'iso')):
            v.zoom = 3.0
            p.icon_buttons[name].click()
            self.assertEqual((v.yaw, v.pitch, v.zoom), VIEWS[key] + (1.0,), name)
        v.zoom = 4.0
        p.icon_buttons['zoom_fit'].click()
        self.assertEqual(v.zoom, 1.0)
        p.icon_buttons['v3d_ortho'].click()
        self.assertTrue(v.ortho)
        for name, key in (('v3d_shaded', 'ombre'), ('v3d_edges', 'aretes'), ('v3d_wire', 'filaire')):
            p.icon_buttons[name].click()
            self.assertEqual((v.display, p.display.currentData()), (key, key))
            self.assertTrue(p.icon_buttons[name].isChecked())
        p.icon_buttons['v3d_xray'].click()
        self.assertLess(v.alpha, 1.0)
        p.alpha.setValue(0)                                                   # le curseur : le bouton suit
        self.assertFalse(p.icon_buttons['v3d_xray'].isChecked())
        with mock.patch.object(p, 'refresh') as r, mock.patch.object(p, 'animate') as a, \
                mock.patch.object(p, 'export_image') as e:
            p.icon_buttons['refresh'].click()
            p.icon_buttons['anim_3d'].click()
            p.icon_buttons['v3d_image'].click()
        self.assertEqual((r.call_count, a.call_count, e.call_count), (1, 1, 1))
        self.assertIs(p.plate, p.icon_buttons['v3d_stock'])                   # les noms d'avant gardés
        self.assertIs(p.rapids, p.icon_buttons['v3d_rapids'])

    def test_labels_follow_the_ribbon_option(self):
        p = self.p
        self.assertTrue(hasattr(p, 'restyle'), BEFORE)
        self.w.settings.setValue('vue/ruban_libelles', False)
        self.w._apply_ribbon_options()
        styles = {b.toolButtonStyle() for b in p.icon_buttons.values()}
        self.assertEqual(styles, {Qt.ToolButtonStyle.ToolButtonIconOnly})
        self.w.settings.setValue('vue/ruban_libelles', True)
        self.w._apply_ribbon_options()
        styles = {b.toolButtonStyle() for b in p.icon_buttons.values()}
        self.assertEqual(styles, {Qt.ToolButtonStyle.ToolButtonTextUnderIcon})

    def test_tips_keys_and_icon_size(self):
        p, v = self.p, self.v
        self.assertTrue(hasattr(p, 'icon_buttons'), BEFORE)
        fit, ortho = p.icon_buttons['zoom_fit'].toolTip(), p.icon_buttons['v3d_ortho'].toolTip()
        self.assertTrue(fit.startswith('Tout voir  (F)\n'), fit)              # libellé (touche), puis l'explication
        self.assertTrue(ortho.startswith('Orthogonale  (O, 5)\n'), ortho)
        self.assertNotIn('(F)', fit.split('\n', 1)[1])
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        for key in (Qt.Key.Key_O, Qt.Key.Key_5):                              # les touches : le bouton suit
            was = v.ortho
            v.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            self.assertNotEqual(v.ortho, was)
            self.assertEqual(p.ortho.isChecked(), v.ortho, key)
        sizes = {}
        for name in ('petites', 'normales', 'grandes'):                       # F10 › taille des icônes du ruban
            self.w.settings.setValue('vue/ruban_icones', name)
            self.w._apply_ribbon_options()
            sizes[name] = {b.iconSize().width() for b in p.icon_buttons.values()}
        self.assertEqual(sizes['normales'], {20})
        self.assertLess(max(sizes['petites']), 20)
        self.assertGreater(min(sizes['grandes']), 20)

    def test_player_icons(self):
        pl = self.p.player
        names = [b.property('vd_icon') for b in pl.buttons.values()]
        self.assertEqual(names, ['v3d_first', 'v3d_prev', 'v3d_play', 'v3d_next', 'v3d_last'], BEFORE)
        pl.command('lecture')
        self.assertEqual(pl.buttons['lecture'].property('vd_icon'), 'v3d_pause')
        pl.command('lecture')
        self.assertEqual(pl.buttons['lecture'].property('vd_icon'), 'v3d_play')
        self.assertEqual(pl.buttons['lecture'].text(), '▶')


class Dynamic(Base):
    def test_element_shown_or_hidden_without_reload(self):
        p, v = self.p, self.v
        self.assertTrue(hasattr(v, 'visible_draws'), BEFORE)
        bufs = self.upload()
        made = FakeBuf.made
        self.assertEqual(set(self.tags()), {'matiere', 'plaque', 'parcours', 'grille'})
        for key, tag in (('matiere', 'matiere'), ('plaque', 'plaque'), ('parcours', 'parcours'),
                         ('grille', 'grille')):
            p.elem_buttons[key].setChecked(False)
            self.assertNotIn(tag, self.tags(), key)
            self.assertFalse(v._dirty, key)                                   # rien à recharger
            p.elem_buttons[key].setChecked(True)
            self.assertIn(tag, self.tags(), key)
        for key in ('triedre', 'cotes', 'outil'):
            p.elem_buttons[key].setChecked(False)
            self.assertFalse(v.shown(key))
            self.assertFalse(v._dirty, key)
            p.elem_buttons[key].setChecked(True)
        self.assertEqual(v._bufs, bufs)                                       # les mêmes tampons
        self.assertEqual(FakeBuf.made, made)
        self.assertFalse(any(b.destroyed for b in bufs))

    def test_rapids_without_reload(self):
        p, v = self.p, self.v
        self.upload()
        self.assertFalse(p.rapids.isChecked())                                # comme avant : cachés d'office
        paths = next(d for d, t in zip(v._draws, v._tags) if t == 'parcours')
        rapid = {(f, n) for f, n, _i, r in v._path_meta if r}
        self.assertTrue(rapid)
        shown = next(d for d in v.visible_draws() if d[0] is paths[0])
        self.assertFalse(rapid & {tuple(r) for r in shown[2]})
        p.rapids.setChecked(True)
        shown = next(d for d in v.visible_draws() if d[0] is paths[0])
        self.assertTrue(rapid <= {tuple(r) for r in shown[2]})
        self.assertFalse(v._dirty)

    def test_eye_redoes_the_paths_only(self):
        p, v, cp = self.p, self.v, self.w.cam_panel
        bufs = self.upload()
        self.assertEqual(len(p.relief.toolpaths), 2)
        with mock.patch.object(type(p), '_refresh', autospec=True) as full:
            cp.paths.item(1).setCheckState(Qt.CheckState.Unchecked)
            app.processEvents()
        self.assertEqual(full.call_count, 0, BEFORE)                          # pas de vue refaite
        self.assertEqual(len(p.relief.toolpaths), 1)                          # tout de suite
        self.assertTrue(v._paths_dirty)
        self.assertFalse(v._dirty)
        k = v._tags.index('parcours')
        old = v._draws[k][0]
        v._upload_paths()
        self.assertTrue(old.destroyed)
        others = [b for b in bufs if b is not old]
        self.assertFalse(any(b.destroyed for b in others))                    # la matière, la plaque, la grille
        self.assertTrue(all(any(b is c for c in v._bufs) for b in others))
        self.assertEqual(v._tags.index('parcours'), k)                        # à sa place
        self.assertEqual({i for _f, _n, i, _r in v._path_meta}, {0})

    def test_simulation_hides_the_lines_only(self):
        p, v, cp = self.p, self.v, self.w.cam_panel
        p.set_source('simulation')
        self.assertEqual(p.relief.source, 'simulation')
        r = p.relief
        with mock.patch.object(type(p), '_refresh', autospec=True) as full:
            cp.paths.item(0).setCheckState(Qt.CheckState.Unchecked)
            app.processEvents()
        self.assertEqual(full.call_count, 0, BEFORE)
        self.assertIs(p.relief, r)                                            # la matière enlevée reste
        self.assertEqual(v.hidden_paths, {0})
        self.upload()
        self.assertTrue(v._path_meta)
        shown = {tuple(x) for d in v.visible_draws() for x in d[2]}
        self.assertFalse({(f, n) for f, n, i, _r in v._path_meta if i == 0} & shown)


    def test_visible_draws_kept_between_frames(self):
        p, v = self.p, self.v
        self.assertTrue(hasattr(v, 'visible_draws'), BEFORE)
        self.upload()
        first = v.visible_draws()
        self.assertIs(v.visible_draws(), first)                               # rien n'a changé : le même
        p.rapids.setChecked(True)
        second = v.visible_draws()
        self.assertIsNot(second, first)
        v.set_hidden_paths({0})
        self.assertIsNot(v.visible_draws(), second)
        third = v.visible_draws()
        self.upload()                                                         # rechargé : refait
        self.assertIsNot(v.visible_draws(), third)

    def test_simulation_of_one_operation_redone_after_an_eye(self):
        p, cp = self.p, self.w.cam_panel
        self.assertTrue(hasattr(p, 'eye_changed'), BEFORE)
        cp._sim_only, cp._sim_doc = 'seule', id(cp.doc)                       # « Simuler » d'une opération
        with mock.patch.object(cp, 'sim_paths', side_effect=lambda tps: list(tps)[:1]):   # ses parcours seuls
            p.set_source('simulation')
        self.assertEqual(len(p.relief.toolpaths), 1)
        self.assertEqual(p._sim_only_at, 'seule')
        with mock.patch.object(cp, '_schedule_3d') as later:
            cp.paths.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(cp._sim_only, '')                                    # l'œil l'oublie
        self.assertEqual(later.call_count, 1)                                 # tous simulés : vue à refaire
        cp._sim_only = ''
        p.set_source('simulation')                                            # tous : l'œil reste dynamique
        self.assertEqual(p._sim_only_at, '')
        with mock.patch.object(cp, '_schedule_3d') as later:
            cp.paths.item(0).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(later.call_count, 0)

    def test_trajectories_mode_depth_and_quiet_visit(self):
        p, v, cp = self.p, self.v, self.w.cam_panel
        self.assertTrue(hasattr(p, 'eye_changed'), BEFORE)
        self.upload()
        self.assertEqual(p.relief.sim.deepest, -1.0)
        cp.paths.item(0).setCheckState(Qt.CheckState.Unchecked)               # le parcours à Z -1 masqué
        self.assertEqual(len(p.relief.toolpaths), 1)
        self.assertEqual(p.relief.sim.deepest, -0.5)                          # comme relief.from_paths
        self.w._agent_away = 1                                                # l'assistant dans son onglet
        self.assertFalse(p.eye_changed(cp.toolpaths[1]))
        self.w._agent_away = 0
        p.stale = True
        self.assertFalse(p.eye_changed(cp.toolpaths[1]))
        p.stale = False
        v.set_hidden_paths({0})
        v.model = object()                                                    # un autre modèle : plus de rangs
        v.set_model(None)
        self.assertEqual(v.hidden_paths, set())

    def test_release_gpu_with_paths_to_redo(self):
        v = self.v
        self.assertTrue(hasattr(v, 'refresh_paths'), BEFORE)
        self.upload()
        v.visible_draws()
        v.refresh_paths()
        self.assertTrue(v._paths_dirty)
        with mock.patch.object(v, 'context', return_value=object()), mock.patch.object(v, 'makeCurrent'), \
                mock.patch.object(v, 'doneCurrent'):
            self.assertGreater(v.release_gpu(), 0)
        self.assertFalse(v._paths_dirty)                                      # tout est à refaire
        self.assertTrue(v._dirty)
        self.assertEqual(v.visible_draws(), [])
        self.upload()
        self.assertIn('parcours', self.tags())


class Elements(Base):
    def row(self, kind, key):
        el = self.p.elements
        el.fill()
        it = el.item(kind, key)
        self.assertIsNotNone(it, (kind, key))
        return it

    def checked(self, kind, key):
        return self.row(kind, key).checkState(0) == Qt.CheckState.Checked

    def test_rows(self):
        p = self.p
        self.assertTrue(hasattr(p, 'elements'), BEFORE)
        titles = [p.elements.tree.topLevelItem(i).text(0) for i in range(p.elements.tree.topLevelItemCount())]
        self.assertEqual(titles[:2], ['Vue 3D', 'Parcours'])
        self.assertIn('Calques du dessin', titles)
        self.assertIs(self.w.docks_3d['elements'].widget(), p.elements)       # dans sa colonne (20/12)
        self.assertIs(p.split.widget(0), p.view)

    def test_path_row_is_its_eye_both_ways(self):
        cp = self.w.cam_panel
        it = self.row('path', 1)
        it.setCheckState(0, Qt.CheckState.Unchecked)                          # la case de la liste
        app.processEvents()
        self.assertFalse(cp.toolpaths[1].shown)
        self.assertEqual(cp.paths.item(1).checkState(), Qt.CheckState.Unchecked)
        self.assertEqual(len(self.p.relief.toolpaths), 1)
        cp.paths.item(1).setCheckState(Qt.CheckState.Checked)                 # l'œil du panneau FAO
        app.processEvents()
        self.assertTrue(self.checked('path', 1))
        self.assertEqual(len(self.p.relief.toolpaths), 2)

    def test_trajectories_row_is_the_layer(self):
        w = self.w
        self.row('elem', 'parcours').setCheckState(0, Qt.CheckState.Unchecked)
        app.processEvents()
        self.assertFalse(w.canvas.toolpaths_visible)                          # le calque Trajectoires du dessin
        self.assertFalse(self.v.show_paths)
        w.set_toolpaths_visible(True)                                         # depuis le panneau Calques
        self.assertTrue(self.checked('elem', 'parcours'))
        self.assertTrue(self.v.show_paths)

    def test_layer_row_is_the_drawing_layer(self):
        w, p = self.w, self.p
        doc = w.canvas.doc
        from vectordrive.core.document import Layer
        if len(doc.layers) < 2:
            doc.layers.append(Layer(name='Deux'))
        L = doc.layers[-1]
        p.elements.fill()
        self.row('layer', L.id).setCheckState(0, Qt.CheckState.Unchecked)
        app.processEvents()
        self.assertFalse(L.visible)
        self.assertFalse(p.stale)                                             # trajectoires : rien à refaire
        L.visible = True
        w._layers_visibility_changed()                                        # changé ailleurs : la case suit
        self.assertTrue(self.checked('layer', L.id))

    def test_drawing_relief_redone_when_a_layer_changes(self):
        p = self.p
        with mock.patch.object(type(p), '_refresh', autospec=True, return_value=True):
            p.relief.source = 'dessin'
            p.layers_changed()
        self.assertTrue(p.stale)

    def test_menu_all_none_only(self):
        p, v = self.p, self.v
        el = p.elements
        m = el.menu(item=self.row('elem', 'grille'), exec_menu=False)
        acts = {a.text(): a for a in m.actions() if not a.isSeparator()}
        self.assertEqual(list(acts), ['Tout montrer', 'Tout masquer', 'Seulement celui-ci'])
        acts['Seulement celui-ci'].trigger()
        self.assertEqual([k for k in p.elem_buttons if v.shown(k)], ['grille'])
        self.assertEqual([k for k in p.elem_buttons if p.elem_buttons[k].isChecked()], ['grille'])
        el.menu(item=self.row('elem', 'cotes'), exec_menu=False).actions()[0].trigger()   # tout montrer
        self.assertTrue(all(v.shown(k) for k in p.elem_buttons))
        el.menu(item=self.row('elem', 'cotes'), exec_menu=False).actions()[1].trigger()   # tout masquer
        self.assertFalse(any(v.shown(k) for k in p.elem_buttons))
        el.buttons['montrer'].click()
        self.assertTrue(all(v.shown(k) for k in p.elem_buttons))
        cp = self.w.cam_panel
        m = el.menu(item=self.row('path', 0), exec_menu=False)
        m.actions()[3].trigger()                                              # seulement ce parcours
        app.processEvents()
        self.assertEqual([tp.shown for tp in cp.toolpaths], [True, False])
        self.assertEqual(len(p.relief.toolpaths), 1)

    def test_state_kept_by_the_tab(self):
        w, p = self.w, self.p
        p.plate.setChecked(False)
        p.elem_buttons['triedre'].setChecked(False)
        st = w._view_state()
        self.assertEqual(sorted(st['cam3d']['elements']['hidden']), ['plaque', 'rapides', 'triedre'], BEFORE)
        p.plate.setChecked(True)
        p.elem_buttons['triedre'].setChecked(True)
        w._apply_view_state(st)                                               # l'onglet revient
        self.assertFalse(self.v.show_plate)
        self.assertFalse(self.v.triad)
        self.assertFalse(p.plate.isChecked())

    def test_state_follows_the_tabs(self):
        w, p, v = self.w, self.p, self.v
        self.assertTrue(hasattr(p, 'elem_buttons'), BEFORE)
        first = w.doc_index
        p.plate.setChecked(False)
        p.rapids.setChecked(True)
        w.modified = True                                                     # pas remplacé par le neuf
        w.new_document()                                                      # un onglet neuf : d'office
        second = w.doc_index
        self.assertNotEqual(second, first)
        self.assertTrue(v.show_plate and p.plate.isChecked())
        self.assertFalse(v.show_rapids or p.rapids.isChecked())
        p.elem_buttons['grille'].setChecked(False)
        w.switch_tab(first)                                                   # le premier : comme il était
        self.assertFalse(v.show_plate)
        self.assertTrue(v.show_rapids)
        self.assertTrue(v.grid)
        w.switch_tab(second)
        self.assertTrue(v.show_plate)
        self.assertFalse(v.show_rapids)
        self.assertFalse(v.grid)
        self.assertFalse(p.elem_buttons['grille'].isChecked())

    def test_bodies_menu_syncs_the_list(self):
        p = self.p
        self.assertTrue(hasattr(p, 'elements'), BEFORE)
        with mock.patch.object(p.elements, 'sync') as sync, mock.patch.object(p.view, 'set_body_hidden') as hide:
            p._body_shown(0, False)
            p.show_all_bodies()
        hide.assert_called_once_with(0, True)
        self.assertEqual(sync.call_count, 2)


if __name__ == '__main__':
    unittest.main()
