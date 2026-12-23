"""Round rrub3d (demande du 12/12) : « faire passer les commandes qui prennent de l'espace dans un ruban dédié CAD 3D
ou CAM 3d (en fr CAO 3d Fao 3d) qui se masquent en mode 2d » — onglets CAO 3D, Design 3D, Design STEP et FAO 3D en 3D
seulement, commandes 3D des onglets communs passées dans ces rubans, aucune commande perdue, Full HD."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrub3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_round672 import full_hd, tab_index  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : les onglets 3D restaient en 2D, sous le titre CAD'
THREE_D = ('Vue 3D', 'CAO 3D', 'Design 3D', 'Design STEP', 'FAO 3D')        # les rubans de la 3D
MOVED = {'anim_3d': 'CAO 3D', 'cam_project': 'FAO 3D'}


class Base(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def setUp(self):
        self.w.set_view_mode('2d')
        self.addCleanup(self.w.set_view_mode, '2d')

    def shown(self):
        r = self.w.ribbon
        return [r.tabText(i) for i in range(r.count()) if r.isTabVisible(i)]

    def pages(self):
        """{titre : [commandes]} des onglets de la disposition VectorDrive (ni TypeEdit 13, ni à soi)."""
        r, out = self.w.ribbon, {}
        for i in range(r.count()):
            p = r.page(i)
            if p is None or r.widget(i).property('te_layout') or r.widget(i).property('ribbon_custom'):
                continue
            out.setdefault(r.tabText(i), []).extend(b.defaultAction() for g in p.groups() for b in g.buttons())
        return out


class Tabs(Base):

    def test_3d_tabs_only_in_3d(self):
        r = self.w.ribbon
        self.assertIn('CAO 3D', [r.tabText(i) for i in range(r.count())], BEFORE)
        cao = r.page(tab_index(r, 'CAO 3D'))
        self.assertEqual(cao.property('vd_cad'), '3d')                  # la page 3D de CAD, sous son nom
        shown = self.shown()
        for t in THREE_D:
            self.assertNotIn(t, shown, t)                                # en 2D : cachés
        for t in ('CAD', 'FAO 2D', 'Vue', 'Opérations'):
            self.assertIn(t, shown, t)
        self.w.set_view_mode('3d')
        shown = self.shown()
        for t in THREE_D:
            self.assertIn(t, shown, t)                                   # en 3D : revenus
        self.assertNotIn('CAD', shown)
        self.assertNotIn('FAO 2D', shown)
        titles = [r.tabText(i) for i in range(r.count())]
        self.assertEqual(titles.index('CAO 3D'), titles.index('CAD') + 1)          # à la place de CAD
        self.assertLess(titles.index('Design 3D'), titles.index('Design STEP'))

    def test_a_3d_tab_chosen_goes_back_to_cad(self):
        w, r = self.w, self.w.ribbon
        w.set_view_mode('3d')
        r.setCurrentIndex(tab_index(r, 'Design STEP'))
        w.set_view_mode('2d')
        self.assertEqual(r.tabText(r.currentIndex()), 'CAD', BEFORE)     # caché : CAD le remplace
        w.set_view_mode('3d')
        self.assertEqual(r.tabText(r.currentIndex()), 'Vue 3D')          # l'onglet de la vue (20/12)
        r.setCurrentIndex(tab_index(r, 'Vue'))
        w.set_view_mode('2d')
        self.assertEqual(r.tabText(r.currentIndex()), 'Vue')             # un onglet commun : il reste

    def test_hidden_by_the_user_stays_hidden(self):
        from vectordrive.ui import ribbon_editor as RE
        w = self.w
        RE.set_hidden(w.settings, ['Design STEP'])
        self.addCleanup(w._build_custom_tab)
        self.addCleanup(RE.set_hidden, w.settings, [])
        w._build_custom_tab()
        w.set_view_mode('3d')
        self.assertNotIn('Design STEP', self.shown())
        self.assertIn('Design 3D', self.shown())
        w.set_view_mode('2d')
        self.assertNotIn('Design 3D', self.shown(), BEFORE)
        self.assertTrue(w.action_places()['step_depot'].startswith('Design STEP (onglet masqué)'))


    def test_cad_hidden_before_hides_cao3d_once(self):
        """Relecture : « CAD » masqué avant le 12/12 masquait aussi la page 3D (même titre) ; CAO 3D reste masquée,
        reporté une seule fois : rendue ensuite par sa case, elle le reste."""
        from vectordrive.ui import ribbon_editor as RE
        w, st = self.w, self.w.settings
        self.addCleanup(w._build_custom_tab)
        self.addCleanup(RE.set_hidden, st, [])
        self.addCleanup(st.remove, w.CAO3D_DONE)
        st.remove(w.CAO3D_DONE)                                          # un réglage d'avant ce round
        RE.set_hidden(st, ['CAD'])
        w._build_custom_tab()
        self.assertEqual(RE.hidden(st), ['CAD', 'CAO 3D'])
        w.set_view_mode('3d')
        self.assertNotIn('CAO 3D', self.shown())
        RE.set_hidden(st, ['CAD'])                                       # sa case recochée dans l'éditeur
        w._build_custom_tab()
        self.assertEqual(RE.hidden(st), ['CAD'])                         # une seule fois
        self.assertIn('CAO 3D', self.shown())


class Commands(Base):

    def test_3d_commands_left_the_common_tabs(self):
        pages, A = self.pages(), self.w.A
        for k, title in MOVED.items():
            self.assertIn(A[k], pages[title], (k, BEFORE))
            common = [t for t, acts in pages.items() if t not in THREE_D and A[k] in acts]
            self.assertEqual(common, [], k)
        vue = self.w.ribbon.page(tab_index(self.w.ribbon, 'Vue'))
        self.assertNotIn('Mode', [g.title.text() for g in vue.groups()])          # le groupe d'Animation seule
        fao2d = pages['FAO 2D']
        for k in ('cam_wrap_cylinder', 'cam_wrap_cone', 'cam_merge', 'cam_compute', 'cam_paths_2d'):
            self.assertIn(A[k], fao2d, k)                                # sans pièce 3D : gardées en FAO 2D

    def test_local_projection_in_fao_2d_parallel_in_fao_3d(self):
        """Relecture : la projection locale lit sa courbe guide dans la sélection du dessin 2D — gardée en FAO 2D ;
        la projection parallèle en FAO 3D, dans « Usinage 3D » (pas « Poser », qui pose la pièce). Contrôle final :
        la locale n'est plus aussi en FAO 3D (une troisième colonne de petits boutons mettait Usinage 3D en icônes)."""
        r, A = self.w.ribbon, self.w.A
        fao2d = r.page(tab_index(r, 'FAO 2D'))
        self.assertIn(A['cam_local_projection'], [b.defaultAction() for g in fao2d.groups() for b in g.buttons()])
        groups = {g.title.text(): [b.defaultAction() for b in g.buttons()]
                  for g in r.page(tab_index(r, 'FAO 3D')).groups()}
        self.assertIn(A['cam_project'], groups['Usinage 3D'])
        self.assertNotIn(A['cam_project'], groups['Poser'])
        self.assertNotIn(A['cam_local_projection'], [a for acts in groups.values() for a in acts])
        self.w.set_view_mode('2d')                                       # en 2D : son bouton, montré
        b = next(b for g in fao2d.groups() for b in g.buttons() if b.defaultAction() is A['cam_local_projection'])
        self.assertTrue(r.isTabVisible(tab_index(r, 'FAO 2D')) and not b.isHidden())

    def test_old_layout_of_the_removed_group_ignored(self):
        """Relecture : un rangement retenu au clic droit pour le groupe « Mode » de Vue (« vd:anim_3d », disparu) est
        ignoré (Animation reste dans CAO 3D › Vues 3D, aucune erreur) et oublié au rangement suivant."""
        import json
        w, r = self.w, self.w.ribbon
        self.addCleanup(w.apply_button_layout)
        self.addCleanup(w.settings.remove, w.BUTTONS_KEY)
        w.settings.setValue(w.BUTTONS_KEY, json.dumps({'vd:anim_3d': [['anim_3d', False], ['zoom_fit', True]]}))
        w.apply_button_layout(finalize=True)
        cao = r.page(tab_index(r, 'CAO 3D'))
        views = next(g for g in cao.groups() if g.title.text() == 'Vues 3D')
        self.assertIn(w.A['anim_3d'], [b.defaultAction() for b in views.buttons()])
        vue = r.page(tab_index(r, 'Vue'))
        self.assertIn(w.A['zoom_fit'], [b.defaultAction() for g in vue.groups() if g.title.text() == 'Zoom'
                                        for b in g.buttons()])           # chez lui
        self.assertNotIn('vd:anim_3d', {g.group_id for g in w._ribbon_button_groups()})
        w._save_button_layout(w.button_layout())
        self.assertNotIn('vd:anim_3d', w.button_layout())                # oublié

    def test_no_command_lost(self):
        w, pages = self.w, self.pages()
        on_3d = {id(a) for t in THREE_D for a in pages[t]}
        self.assertTrue(on_3d)
        acts = [a for t in THREE_D for a in pages[t]]
        for a in acts:
            self.assertIn(a, w.actions(), a.text())                      # raccourcis actifs en 2D aussi
        self.assertEqual(w.A['view_engraver'].shortcut().toString(), 'Ctrl+4')
        everywhere = {id(a) for v in pages.values() for a in v}
        for k in MOVED:
            self.assertIn(id(w.A[k]), everywhere & on_3d, k)
        self.addCleanup(w.remove_favorite, 'anim_3d')                    # favoris : la même commande, en 2D aussi
        w.add_favorite('anim_3d')
        self.assertIn('anim_3d', w.favorite_keys())
        self.assertIs(w.favorite_action('anim_3d'), w.A['anim_3d'])

    def test_places_say_in_3d(self):
        from vectordrive.ui import fav_search as FS
        w = self.w
        places = w.action_places()
        self.assertTrue(places['solid_extrude'].startswith('Design 3D (en 3D) › '), (places['solid_extrude'], BEFORE))
        self.assertTrue(places['galbe'].startswith('CAO 3D (en 3D) › '), places['galbe'])
        self.assertTrue(places['anim_3d'].startswith('Vue 3D (en 3D) › Outils'), places['anim_3d'])   # 20/12
        where = [p for p, _b in FS.places(w, 'cam_project')]
        self.assertTrue(any(p.startswith('FAO 3D (en 3D)') for p in where), where)   # recherche de commande
        w.set_view_mode('3d')
        where = [p for p, _b in FS.places(w, 'tool_rect')]
        self.assertTrue(any(p.startswith('CAD (en 2D) › ') for p in where), where)
        self.assertTrue(w.action_places()['solid_extrude'].startswith('Design 3D › '))


class FullHd(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def test_every_3d_tab_fits_in_1920(self):
        r = self.w.ribbon
        for title in THREE_D + ('FAO 2D', 'Vue'):
            page = r.page(tab_index(r, title))
            self.assertTrue(page.fit(full_hd()), title)                 # tient en 1920, sans défiler
        for title in ('FAO 2D', 'FAO 3D', 'Vue', 'Design STEP'):
            page = r.page(tab_index(r, title))
            page.fit(full_hd())
            self.assertFalse(any(g.iconic for g in page.groups()), (title, 'libellés gardés en Full HD', BEFORE))


if __name__ == '__main__':
    unittest.main()
