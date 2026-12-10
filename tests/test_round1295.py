"""Round rfaocol (demande du 06/12) : « l'affichage panneau fao est toujours désorganisateur de l'affichage des panneaux
latéraux (probablement à cause d'une ancienne instruction à oublier que j'avais donné qui était de l'afficher à la place
du canva). Les affichages ne doivent pas s'ajouter latéralement aux panels en cours d'affichage, mais prendre un nouvel
onglet_colonne ».

Le chemin reproduit : la fenêtre Programme d'une machine à parties a sa colonne à elle (05/12) ; un panneau montré de
son côté — la palette FAO à l'ouverture de la FAO, Couleur, Dimensions (F2), les panneaux déjà là quand elle s'ouvre —
passait dans l'autre colonne en y faisant une colonne de plus, à côté de celles qui y étaient (le dessin réduit
d'autant, jusqu'à 320 px). Il y prend maintenant son onglet dans le groupe d'onglets de cette colonne, devant, la
colonne à sa largeur. Le programme ne va plus au centre, à la place du dessin.

Aucun menu n'est ouvert ; la fenêtre n'est jamais montrée à l'écran."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfaocol.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QVBoxLayout, QWidget  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre',
              'fao/liste_detachee')
LATERAL = 'avant : une colonne de plus à côté de celles déjà montrées'


def part(text):
    def make(win):
        box = QWidget()
        QVBoxLayout(box).addWidget(QLabel(text))
        return box
    return make


def writer(toolpaths, setup, *, title='', machine=None, stem='p', box_mm=None, machine_dir=''):
    return post.PostResult('', [], '.txt')


def forget():
    from vectordrive.portable import settings
    st = settings()
    for k in list(st.allKeys()):
        if k.startswith(PREFIX) or k in OTHER_KEYS:
            st.remove(k)
    st.sync()


def pump(n=8):
    for _ in range(n):
        app.processEvents()


def settled(c):
    """La mise en page passée, la place du dessin refaite (`Columns._room_soon`) : sa minuterie au repos."""
    import time
    for _ in range(20):
        pump()
        timer = getattr(c, '_room_timer', None)
        if timer is None or not timer.isActive():
            break
        end = time.monotonic() + 2
        while timer.isActive() and time.monotonic() < end:
            QTest.qWait(5)
    pump()


class Base(unittest.TestCase):
    size = (2560, 1100)
    side = 'gauche'                                      # la colonne de la fenêtre Programme
    f2 = 'onglet'                                        # le rangement d'office de Dimensions (F2) et Calques

    @property
    def other(self):
        return 'droite' if self.side == 'gauche' else 'gauche'

    def setUp(self):
        forget()
        self.addCleanup(forget)
        from vectordrive.portable import settings
        from vectordrive.ui.columns import F2_KEY
        st = settings()
        st.setValue(F2_KEY, self.f2)
        st.setValue('fenetre/plein_ecran', False)
        st.setValue(f'{PREFIX}place/programme', self.side)
        st.setValue(f'{PREFIX}programme_derniere', self.side)   # sa dernière colonne (07/12 : pas le panneau d'où
        st.setValue(f'{PREFIX}place/fao', 'gauche')             # on la demande)
        r = plugins.REGISTRY
        saved = (dict(r.posts), list(r.post_providers), list(r.actions), list(r.panels), list(r.post_hooks),
                 dict(r.post_exports))

        def restore():
            r.posts, r.post_providers, r.actions, r.panels, r.post_hooks, r.post_exports = saved
        self.addCleanup(restore)
        api = plugins.Api(r, plugins.PluginInfo('essai', 'essai'))
        api.add_post('essai_dat', 'Machine d’essai à parties', writer)
        api.add_panel('essai_params', 'ESSAI — Paramètres programme', part('paramètres'), posts=('essai_dat',),
                      host='programme')
        self.make()
        self.addCleanup(self._close)

    def make(self, state=None):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        if state is not None:
            self.w.restoreState(state)
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.w.resize(*self.size)
        self.w.show()
        pump(12)
        self.c = self.w.columns
        settled(self.c)

    def _close(self):
        w = self.w
        for p in list(self.c._panels.values()):
            try:
                p.close()
            except RuntimeError:
                pass
        w.modified = False
        for t in getattr(w, 'docs', []):
            t.modified = False
        w.settings.sync()
        w.close()
        w.deleteLater()
        pump()

    def restart(self):
        """La fenêtre relancée avec la disposition de la session."""
        state = self.w.saveState()
        self.w.settings.sync()
        self._close()
        self.make(state)

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def x(self, d):
        return d.mapTo(self.w, QPoint(0, 0)).x()

    def lay(self):
        w = self.w
        docks = [d for d in w.findChildren(QDockWidget) if d.parent() is w and not d.isHidden()
                 and not d.isFloating() and self.c.side(d)]
        return sorted((self.c.side(d)[0], self.x(d), d.width(), d.objectName(), self.c.in_front(d))
                      for d in docks if self.c.in_front(d)) + [('dessin', w.centralWidget().width())]

    def columns_of(self, side):
        """Les colonnes de panneaux côte à côte de la colonne `side` : les abscisses de ses blocs montrés."""
        return sorted({self.x(b[0]) for b in self.c.blocks(side)})

    def front(self, side):
        """Le panneau de devant de la colonne d'en face (sa largeur : celle de la colonne)."""
        return next(d for d in self.c.column(side) if not d.isHidden() and self.c.in_front(d))

    def program(self):
        """La fenêtre Programme (machine à parties : son texte à côté) ouverte de son côté."""
        w = self.w
        w.cam_panel.set_post('essai_dat')
        pump()
        w.show_program(refresh=False)
        settled(self.c)
        self.alone()

    def alone(self):
        """La fenêtre Programme montrée de son côté. Du 05/12 au 06/12, seule avec son texte, les autres panneaux
        passés en face ; depuis le 07/12 (« ne pas réagencer les panels dans les colonnes »), personne n'est passé en
        face (aucune note)."""
        dp = self.w.dock_program
        self.assertFalse(dp.isHidden())
        self.assertEqual(self.c.side(dp), self.side)
        self.assertEqual(self.c._notes(), {}, self.lay())

    def tab_over_there(self, d, width):
        """`d` montré dans la colonne de la fenêtre Programme : depuis le 07/12, il y reste et prend son onglet avec
        elle, une seule colonne de panneaux (son texte mis à part), lui ou elle devant ; la colonne d'en face garde sa
        largeur `width`. Du 05/12 au 06/12 : il passait dans la colonne d'en face, en onglet."""
        w = self.w
        self.assertFalse(d.isHidden())
        self.assertFalse(d.isFloating())
        self.assertEqual(self.c.side(d), self.side, self.lay())
        text = w.dock_program_text
        self.assertEqual(len({self.x(b[0]) for b in self.c.blocks(self.side) if text not in b}), 1,
                         f'{LATERAL} — {self.lay()}')
        self.assertTrue([m for m in w.tabifiedDockWidgets(d) if not m.isHidden()], f'{LATERAL} — {self.lay()}')
        self.assertTrue(self.c.in_front(d) or self.c.in_front(w.dock_program), self.lay())
        self.assertEqual(self.c._notes(), {}, self.lay())
        self.assertLessEqual(abs(self.front(self.other).width() - width), 3, self.lay())


class Left(Base):
    """La fenêtre Programme à gauche ; à droite, Dimensions et Calques (et les opérations FAO) en onglets, à 700 px."""

    def setUp(self):
        super().setUp()
        self.w.resizeDocks([self.front('droite')], [700], Qt.Orientation.Horizontal)
        settled(self.c)

    def open_fao(self):
        self.w.A['cam_panel'].setChecked(True)
        settled(self.c)
        return self.dock('fao')

    def test_fao_opened_after_the_program(self):
        """La FAO ouverte, la fenêtre Programme déjà à gauche : la palette prend son onglet chez elle, avec la fenêtre
        Programme, devant (07/12 ; avant : à droite) ; la colonne de droite garde sa largeur, le dessin aussi (leur
        colonne rendue à sa largeur d'avant, `_program_mate_width`)."""
        self.program()
        right = self.front('droite').width()
        drawing = self.w.centralWidget().width()
        pal = self.open_fao()
        self.alone()
        self.tab_over_there(pal, right)                  # (07/12 : son onglet avec la fenêtre Programme)
        self.assertGreaterEqual(self.w.centralWidget().width(), drawing - 6, self.lay())

    def test_program_opened_after_the_fao(self):
        """La FAO ouverte d'abord (la palette à gauche), puis la fenêtre Programme : la palette passe à droite, en
        onglet."""
        pal = self.open_fao()
        self.assertEqual(self.c.side(pal), 'gauche')
        right = self.front('droite').width()
        self.program()
        self.tab_over_there(pal, right)

    def test_another_panel_shown_on_its_side(self):
        """Couleur montré à gauche (l'œil de la fenêtre de la colonne), puis Défaire / Refaire (sa commande) : chacun
        son onglet à droite, devant."""
        self.program()
        right = self.front('droite').width()
        color = self.dock('couleur')
        self.c.show_in(color, 'gauche', True)
        settled(self.c)
        self.alone()
        self.tab_over_there(color, right)
        hist = self.dock('historique')
        hist.show()
        settled(self.c)
        self.alone()
        self.tab_over_there(hist, right)
        self.assertIn(color, self.w.tabifiedDockWidgets(hist))   # Couleur reste dans son onglet

    def test_closed_then_reopened(self):
        """La fenêtre Programme fermée : la palette revient à gauche, seule ; rouverte, la palette repasse à droite
        en onglet. La FAO fermée puis rouverte : de même."""
        self.program()
        right = self.front('droite').width()
        pal = self.open_fao()
        self.w.dock_program.close()
        settled(self.c)
        self.assertEqual(self.c.side(pal), 'gauche', self.lay())
        self.assertNotIn(pal, self.w.tabifiedDockWidgets(self.front('droite')))
        self.assertEqual(len(self.columns_of('droite')), 1, self.lay())
        self.w.show_program(refresh=False)
        settled(self.c)
        self.alone()
        self.tab_over_there(pal, right)
        self.w.A['cam_panel'].setChecked(False)
        settled(self.c)
        self.assertTrue(pal.isHidden())
        self.open_fao()
        self.alone()
        self.tab_over_there(pal, right)

    def test_back_home_with_its_tabs(self):
        """Couleur et Défaire / Refaire en onglets à gauche, la fenêtre Programme ouverte : ils passent à droite, en
        onglets ; elle fermée, ils reviennent à gauche, de nouveau en onglets ensemble."""
        color, hist = self.dock('couleur'), self.dock('historique')
        self.c.show_in(color, 'gauche', True)
        settled(self.c)
        self.c.show_in(hist, 'gauche', True)
        settled(self.c)
        self.assertIn(color, self.w.tabifiedDockWidgets(hist))
        right = self.front('droite').width()
        self.program()
        for d in (color, hist):                          # (07/12 : ils restent à gauche, en onglets avec elle)
            self.assertEqual(self.c.side(d), 'gauche', self.lay())
            self.assertIn(self.w.dock_program, self.w.tabifiedDockWidgets(d), self.lay())
        self.assertEqual(len(self.columns_of('droite')), 1, f'{LATERAL} — {self.lay()}')
        self.assertLessEqual(abs(self.front('droite').width() - right), 3, self.lay())
        self.w.dock_program.close()
        settled(self.c)
        for d in (color, hist):
            self.assertEqual(self.c.side(d), 'gauche', self.lay())
        self.assertIn(color, self.w.tabifiedDockWidgets(hist))
        self.assertEqual(len(self.columns_of('gauche')), 1, self.lay())

    def test_session_restored(self):
        """La session quittée la palette passée à droite : relancée, elle y est toujours en onglet, une colonne."""
        self.program()
        right = self.front('droite').width()
        pal = self.open_fao()
        self.restart()
        pal = self.dock('fao')
        self.alone()
        self.tab_over_there(pal, right)

    def test_session_of_the_version_before(self):
        """Une session de la version d'avant : la palette passée à droite dans une colonne à elle, à côté des autres
        (son retour noté) — relancée, elle prend son onglet dans le groupe de droite."""
        self.program()
        pal = self.open_fao()
        from vectordrive.ui.columns import AREAS
        w = self.w
        self.c._quiet(lambda: (w.removeDockWidget(pal),
                               w.addDockWidget(AREAS['droite'], pal, Qt.Orientation.Horizontal), pal.show()))
        pump()
        self.assertEqual(len(self.columns_of('droite')), 2, self.lay())   # (la disposition d'avant)
        right = self.c.main_group('droite')[0].width()   # la colonne de ses panneaux, à côté de la sienne
        w.settings.setValue(f'{PREFIX}exil/fao', 'gauche')   # sa note de retour (07/12 : la version d'avant l'écrivait)
        self.restart()
        pal = self.dock('fao')
        self.assertEqual(self.c.side(pal), 'droite', self.lay())             # en onglet là-bas, une colonne
        self.assertEqual(len(self.columns_of('droite')), 1, f'{LATERAL} — {self.lay()}')
        self.assertIn(pal, self.c.main_group('droite'), self.lay())
        self.assertLessEqual(abs(self.front('droite').width() - right), 3, self.lay())
        self.w.dock_program.close()                      # elle fermée : de retour chez lui (07/12 : la version d'avant
        settled(self.c)                                  # seulement, plus rien ne passe en face)
        self.assertEqual(self.c.side(pal), 'gauche', self.lay())

    def test_full_screen_then_back(self):
        """La palette passée à droite mise en plein écran translucide puis rendue : de nouveau dans son onglet."""
        key = f'fenetres/{self.c.overlay(self.dock("fao")).key}/plein'   # son réglage partagé : retiré à la fin,
        self.addCleanup(lambda: (self.w.settings.remove(key), self.w.settings.sync()))   # même sur un échec
        self.program()
        right = self.front('droite').width()
        pal = self.open_fao()
        self.assertTrue(self.c.toggle_overlay(pal))
        settled(self.c)
        self.assertFalse(self.c.toggle_overlay(pal))
        settled(self.c)
        self.alone()
        self.tab_over_there(pal, right)

    def test_alone_over_there_then_f2(self):
        """La colonne de droite vide : Couleur, montré à gauche, y passe seul ; F2 ensuite : Dimensions prend son
        onglet avec lui, ni empilé ni à côté."""
        for d in [d for d in self.c.column('droite') if not d.isHidden()]:
            self.c.close(d)
        settled(self.c)
        self.assertEqual(self.c.blocks('droite'), [])
        self.program()
        color = self.dock('couleur')
        self.c.show_in(color, 'gauche', True)            # (07/12 : il reste à gauche, son onglet avec elle)
        settled(self.c)
        self.alone()
        self.assertEqual(self.c.side(color), 'gauche', self.lay())
        self.assertIn(self.w.dock_program, self.w.tabifiedDockWidgets(color), self.lay())
        dims = self.dock('dims')
        self.w.f2()                                      # Dimensions dans sa colonne, vide : seul, une colonne
        settled(self.c)
        self.alone()
        self.assertFalse(dims.isHidden())
        self.assertEqual(self.c.side(dims), 'droite', self.lay())
        self.assertEqual(len(self.columns_of('droite')), 1, f'{LATERAL} — {self.lay()}')
        self.assertTrue(self.c.in_front(dims))
        self.assertEqual(self.c.side(color), 'gauche', self.lay())

    def test_detached_left_alone(self):
        """Les opérations FAO détachées restent détachées ; la palette, elle, prend son onglet à droite."""
        self.program()
        right = self.front('droite').width()
        self.w.settings.setValue('fao/liste_detachee', True)
        pal = self.open_fao()
        ops = self.dock('fao_liste')
        if not ops.isFloating():
            self.w.toggle_paths_window(True)
            settled(self.c)
        self.assertTrue(ops.isFloating())
        self.c.close(pal)
        settled(self.c)
        self.c.show_in(pal, 'gauche', True)
        settled(self.c)
        self.assertTrue(ops.isFloating())
        self.alone()
        self.tab_over_there(pal, right)

    def test_group_tab_moved_as_a_tab(self):
        """Un onglet groupe (Couleur au-dessus de Défaire / Refaire, 03/12) à gauche : passé à droite tel quel, en
        onglet ; ses panneaux y restent."""
        color, hist = self.dock('couleur'), self.dock('historique')
        self.c.show_in(color, 'gauche', True)
        self.c.show_in(hist, 'gauche', True)
        settled(self.c)
        self.assertTrue(self.c.group_with(color, hist, True))
        settled(self.c)
        g = self.c.group_of(color)
        self.assertIsNotNone(g)
        right = self.front('droite').width()
        self.program()
        self.assertIs(self.c.group_of(color), g)
        self.assertIs(self.c.group_of(hist), g)
        self.tab_over_there(g, right)


class Right(Base):
    """La fenêtre Programme à droite ; à gauche, la palette FAO à 700 px : Dimensions, Calques et les opérations FAO
    prennent leur onglet avec elle."""
    side = 'droite'

    def test_program_opened_beside_dims_and_ops(self):
        w = self.w
        w.A['cam_panel'].setChecked(True)
        settled(self.c)
        pal = self.dock('fao')
        w.resizeDocks([pal], [700], Qt.Orientation.Horizontal)
        settled(self.c)
        self.program()                                   # (07/12 : son onglet avec eux, à droite ; rien ne passe
        ops = self.dock('fao_liste')                     # à gauche)
        self.assertEqual(self.c.side(ops), 'droite', self.lay())
        self.assertIn(w.dock_program, w.tabifiedDockWidgets(ops), self.lay())
        self.assertEqual(len(self.columns_of('gauche')), 1, f'{LATERAL} — {self.lay()}')
        self.assertNotIn(ops, w.tabifiedDockWidgets(pal))
        self.assertLessEqual(abs(self.front('gauche').width() - 700), 3, self.lay())

    def test_f2_after_the_program(self):
        """F2 la fenêtre Programme ouverte : Dimensions dans son onglet à gauche, avec la palette."""
        w = self.w
        w.A['cam_panel'].setChecked(True)
        settled(self.c)
        pal = self.dock('fao')
        w.resizeDocks([pal], [700], Qt.Orientation.Horizontal)
        settled(self.c)
        self.program()
        dims = self.dock('dims')
        self.c.close(dims)
        settled(self.c)
        w.f2()
        settled(self.c)
        self.alone()
        self.tab_over_there(dims, 700)


NARROW = 'avant : « FAO : opérations » (651 px au moins) ou la palette élargissait la colonne, le dessin rétrécissait'


class Narrow(Base):
    """La colonne de droite étroite (Calques, Dimensions… à 321 px, relecture du 06/12) : la FAO ouverte, ses panneaux
    y prennent leur onglet sans l'élargir — leurs rangées de boutons passent à la ligne ; le dessin ne bouge pas."""
    right_w = 321

    def setUp(self):
        super().setUp()
        if self.right_w:
            self.w.resizeDocks([self.front('droite')], [self.right_w], Qt.Orientation.Horizontal)
            settled(self.c)

    def kept(self, right, drawing):
        pump()
        self.assertLessEqual(abs(self.front('droite').width() - right), 3, f'{NARROW} — {self.lay()}')
        self.assertLessEqual(abs(self.w.centralWidget().width() - drawing), 3, f'{NARROW} — {self.lay()}')
        self.assertEqual(len(self.columns_of('droite')), 1, f'{LATERAL} — {self.lay()}')
        for n in ('fao', 'fao_liste'):
            d = self.dock(n)
            self.assertFalse(d.isHidden(), n)
            self.assertEqual(self.c.side(d), 'droite', self.lay())
            self.assertLessEqual(d.minimumSizeHint().width(), right + 3, f'{n} — {NARROW}')
        cp = self.w.cam_panel                                                   # rien de coupé (round 219)
        self.assertGreaterEqual(self.dock('fao_liste').widget().viewport().width(), cp.minimumSizeHint().width())
        self.assertGreaterEqual(cp.height(), cp.minimumSizeHint().height())

    def test_fao_with_the_program(self):
        """La fenêtre Programme à gauche, puis la FAO : la palette prend son onglet avec elle à gauche (07/12 ; du
        05/12 au 06/12, elle passait à droite), les opérations le leur à droite ; la colonne de droite garde sa
        largeur, le dessin aussi, la colonne de gauche la sienne (`_program_mate_width`)."""
        self.program()
        right, drawing = self.front('droite').width(), self.w.centralWidget().width()
        left = self.front('gauche').width()
        self.w.A['cam_panel'].setChecked(True)
        settled(self.c)
        self.alone()
        pal, ops = self.dock('fao'), self.dock('fao_liste')
        self.assertEqual(self.c.side(pal), 'gauche', self.lay())
        self.assertIn(self.w.dock_program, self.w.tabifiedDockWidgets(pal), self.lay())
        self.assertTrue(self.c.in_front(pal), self.lay())
        self.assertEqual(self.c.side(ops), 'droite', self.lay())
        self.assertLessEqual(abs(self.front('droite').width() - right), 3, f'{NARROW} — {self.lay()}')
        self.assertLessEqual(abs(self.w.centralWidget().width() - drawing), 3, f'{NARROW} — {self.lay()}')
        self.assertLessEqual(abs(self.front('gauche').width() - left), 3, self.lay())
        self.assertEqual(len(self.columns_of('droite')), 1, f'{LATERAL} — {self.lay()}')

    def test_fao_without_the_program(self):
        """Sans fenêtre Programme, la palette rangée à droite (« Droite ») : la FAO rouverte, ses deux panneaux en
        onglets à droite."""
        w = self.w
        w.A['cam_panel'].setChecked(True)
        settled(self.c)
        self.c.show_in(self.dock('fao'), 'droite', True)
        settled(self.c)
        w.A['cam_panel'].setChecked(False)
        settled(self.c)
        if self.right_w:
            w.resizeDocks([self.front('droite')], [self.right_w], Qt.Orientation.Horizontal)
            settled(self.c)
        right, drawing = self.front('droite').width(), self.w.centralWidget().width()
        self.w.A['cam_panel'].setChecked(True)
        settled(self.c)
        self.assertTrue(self.w.dock_program.isHidden())
        self.kept(right, drawing)


    def test_fao_in_an_empty_column(self):
        """La colonne de droite vide, la FAO ouverte : « FAO : opérations » la fait à la largeur d'une colonne
        d'office, pas à celle de sa rangée de boutons sur une seule ligne (relecture du 06/12 : ~640 px)."""
        from vectordrive.ui.flow import PANEL_NATURAL
        shown = [d for d in self.c.column('droite') if not d.isHidden()]
        before = max(d.width() for d in shown if self.c.in_front(d))                # (Qt la rouvre à sa largeur)
        for d in shown:
            self.c.close(d)
        settled(self.c)
        self.assertEqual(self.c.blocks('droite'), [])
        self.w.A['cam_panel'].setChecked(True)
        settled(self.c)
        ops = self.dock('fao_liste')
        self.assertEqual(self.c.side(ops), 'droite', self.lay())
        room = max(PANEL_NATURAL, ops.minimumSizeHint().width()) + 30
        self.assertLessEqual(ops.width(), max(room, before + 3),
                             f'avant : la colonne faite à sa rangée sur une ligne — {before} {self.lay()}')
        self.assertLessEqual(self.dock('fao').sizeHint().width(), room)              # la palette, de même
        cp = self.w.cam_panel                                                       # rien de coupé (round 219)
        self.assertGreaterEqual(ops.widget().viewport().width(), cp.minimumSizeHint().width())
        self.assertGreaterEqual(cp.height(), cp.minimumSizeHint().height())


class NarrowDefault(Narrow):
    """La colonne de droite à sa largeur par défaut."""
    right_w = None


class Piles(Base):
    """La fenêtre Programme à droite ; à droite d'abord, des panneaux en piles choisies (relecture du 06/12) : du 05/12
    au 06/12 passés à gauche, toujours en piles ; depuis le 07/12, ils restent à droite, toujours des piles, jamais un
    onglet — la fenêtre Programme prend son onglet dans le groupe de la colonne."""
    side = 'droite'
    f2 = 'dessus'                                        # poste neuf : Dimensions au-dessus de Calques

    def pile(self, d, side='droite'):
        self.assertFalse(d.isHidden(), d.objectName())
        self.assertEqual(self.c.side(d), side, self.lay())
        self.assertEqual([m for m in self.w.tabifiedDockWidgets(d) if not m.isHidden()], [],
                         f'avant : la pile passée en face y devenait un onglet — {self.lay()}')
        self.assertEqual(len(self.columns_of(side)), 1, f'{LATERAL} — {self.lay()}')
        self.assertNotIn(self.w.dock_program, self.w.tabifiedDockWidgets(d))

    def test_new_station_dims_above_layers(self):
        """Poste neuf : Dimensions au-dessus de Calques à droite ; la fenêtre Programme ouverte à droite : passés à
        gauche, toujours l'un au-dessus de l'autre ; elle fermée, de retour à droite, toujours en pile."""
        dims, layers = self.dock('dims'), self.dock('layers')
        if dims.isHidden():
            self.w.f2()
            settled(self.c)
        self.assertEqual(self.c.side(dims), 'droite', self.lay())
        self.assertNotIn(layers, self.w.tabifiedDockWidgets(dims), self.lay())   # (la pile d'office du poste neuf)
        self.program()
        self.pile(dims)
        self.assertEqual(self.c.side(layers), 'droite', self.lay())
        rank = [i for i, b in enumerate(self.c.blocks('droite')) for m in b if m in (dims, layers)]
        self.assertEqual(len(set(rank)), 2, self.lay())                         # chacun son bloc, Dimensions au-dessus
        self.assertLess(next(i for i, b in enumerate(self.c.blocks('droite')) if dims in b),
                        next(i for i, b in enumerate(self.c.blocks('droite')) if layers in b), self.lay())
        self.w.dock_program.close()                                              # de retour : toujours une pile
        settled(self.c)
        self.assertEqual(self.c.side(dims), 'droite', self.lay())
        self.assertEqual([m for m in self.w.tabifiedDockWidgets(dims) if not m.isHidden()], [], self.lay())

    def test_chosen_pile(self):
        """Couleur « Au-dessous de » Calques à droite, la palette FAO à gauche (un groupe d'onglets là-bas) : passée
        à gauche, Couleur reste une pile, au-dessus du groupe."""
        color, layers = self.dock('couleur'), self.dock('layers')
        self.w.A['cam_panel'].setChecked(True)
        settled(self.c)
        self.assertEqual(self.c.side(self.dock('fao')), 'gauche', self.lay())
        self.c.show_in(color, 'droite', True)
        settled(self.c)
        self.assertTrue(self.c.split_with(color, layers, True))                  # « Au-dessous de » Calques
        settled(self.c)
        self.assertIn('couleur', self.c._shares())
        self.program()
        self.pile(color)
        self.assertIn('couleur', self.c._shares())                               # sa pile retenue
        blocks = self.c.blocks('droite')
        self.assertIn(self.w.dock_program, blocks[-1], self.lay())              # le groupe en bas, la pile au-dessus
        self.assertNotIn(color, blocks[-1], self.lay())
        self.assertEqual(self.c.side(self.dock('fao')), 'gauche', self.lay())  # la palette reste à gauche


class Centre(Base):
    """Le programme ne va plus au centre, à la place du dessin (« une ancienne instruction à oublier »)."""

    def test_never_in_place_of_the_drawing(self):
        w = self.w
        w.cam_panel.set_post('essai_dat')
        pump()
        self.assertFalse(w.program_center(True), 'avant : le programme au centre, à la place du dessin')
        settled(self.c)
        self.assertFalse(w.program_centered())
        self.assertIs(w.stage.currentWidget(), w.stage.widget(0))
        self.assertTrue(w.canvas.isVisible())
        self.assertFalse(w.dock_program.isHidden())     # demandé : sa fenêtre, dans sa colonne
        self.assertFalse(w.dock_program.isFloating())
        self.alone()
        self.assertFalse(w.program_center(None))         # (le bouton SimPL d'un plugin)
        self.assertFalse(w.program_centered())
        self.assertNotIn('center', w.program_panel.buttons)   # plus de ▣ dans sa barre


if __name__ == '__main__':
    unittest.main()
