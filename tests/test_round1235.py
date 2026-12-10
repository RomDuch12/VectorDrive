"""Round rprog (demande du 01/12) : « Comportement panneau programme (Datron et autres) dans sa propre colonne; » —
réponse : « Toujours seul dans sa colonne ». La fenêtre Programme s'ouvre dans une colonne à elle pour toute machine
(Robocut du cœur, un laser de plugin sans parties, une machine à parties comme Datron), jamais en onglet ni dans une
pile (menu, « En onglet avec », reposée à la souris, un panneau reposé sur elle) ; fermée, sa colonne disparaît ;
rouverte, elle y revient ; une disposition d'avant est relue et remise en ordre.
Depuis le 07/12 (« ne pas réagencer les panels dans les colonnes ») : elle prend son onglet dans sa colonne comme les
autres panneaux, jamais dans une pile ; ces essais décrivent cette règle."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprog.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMenu  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE = 'avant : la fenêtre Programme détachée d’office, ou en onglet / dans une pile avec les autres panneaux'
FLOAT_KEY = PREFIX + 'programme_detachee'


def forget():
    """Un poste neuf : rien de retenu pour les colonnes ni pour la fenêtre."""
    from vectordrive.portable import settings
    st = settings()
    for k in list(st.allKeys()):
        if k.startswith(PREFIX) or k in OTHER_KEYS:
            st.remove(k)
    st.sync()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def window(state=None):
    """La fenêtre montrée hors écran, dimensionnée ; `state` : la disposition d'une session, remise avant."""
    from vectordrive.ui.main_window import MainWindow
    w = MainWindow()
    if state is not None:
        w.restoreState(state)
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    w.show()
    w.resize(2200, 1000)
    pump()
    return w


def shut(w):
    from shiboken6 import isValid
    if not isValid(w):
        return
    w.modified = False
    for t in getattr(w, 'docs', []):
        t.modified = False
    w.close()
    w.deleteLater()
    pump()


def writer(toolpaths, setup, *, title='', machine=None, stem='p', box_mm=None, machine_dir=''):
    return post.PostResult('', [], '.txt')


def x_of(w, dock):
    return dock.mapTo(w, QPoint(0, 0)).x()


class Base(unittest.TestCase):

    def setUp(self):
        forget()
        self.addCleanup(forget)
        r = plugins.REGISTRY
        saved = (dict(r.posts), list(r.post_providers), list(r.actions), list(r.panels), list(r.post_hooks),
                 dict(r.post_exports))

        def restore():
            r.posts, r.post_providers, r.actions, r.panels, r.post_hooks, r.post_exports = saved
        self.addCleanup(restore)
        api = plugins.Api(r, plugins.PluginInfo('essai', 'essai'))
        api.add_post('essai_laser', 'Laser d’essai', writer)            # une machine de plugin sans parties (TAU)
        api.add_post('essai_col', 'Machine d’essai', writer)            # une machine à parties (comme Datron)
        api.add_panel('essai_params', 'ESSAI — Paramètres programme', lambda win: QLabel('paramètres'),
                      posts=('essai_col',), host='programme')
        self.w = window()
        self.addCleanup(lambda: shut(self.w))
        self.c = self.w.columns

    def restart(self, state=None):
        self.w.settings.sync()
        shut(self.w)
        self.w = window(state)
        self.c = self.w.columns
        pump()

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def choose(self, key):
        self.w.cam_panel.set_post(key)
        pump()

    def open(self, key=None):
        if key:
            self.choose(key)
        self.w.show_program(refresh=False)
        pump()
        return self.w.dock_program

    def xs(self, side='droite', without=None):
        """Les colonnes montrées du côté `side` : la place de chacune (px)."""
        out = []
        for b in self.c.blocks(side):
            if without is not None and without in b:
                continue
            x = max(x_of(self.w, m) for m in b)
            if not any(abs(x - o) <= 2 for o in out):
                out.append(x)
        return sorted(out)

    def alone(self, dp, side='droite', msg=BEFORE):
        """`dp` montré, ancré du côté `side`, jamais dans une pile : aucun panneau au-dessus ni au-dessous d'elle
        (07/12 : en onglet avec les autres panneaux de sa colonne, comme eux ; du 01/12 au 06/12 : seule dans sa
        colonne). Son texte : sa colonne à part, jamais en onglet."""
        w = self.w
        pump()
        self.assertFalse(dp.isHidden())
        self.assertFalse(dp.isFloating(), msg)
        self.assertEqual(self.c.side(dp), side, msg)
        text = w.dock_program_text
        mine = next(b for b in self.c.blocks(side) if dp in b)
        at = x_of(w, next((m for m in mine if self.c.in_front(m)), dp))   # (l'onglet de devant de son bloc)
        tabbed = len([m for m in mine if not m.isHidden()]) > 1
        for b in self.c.blocks(side):
            if dp in b:
                continue
            if text in b:
                self.assertEqual(len(b), 1, msg)
                continue
            for m in ([] if tabbed else b):   # (en onglet dans un groupe : la pile de la colonne est aux autres)
                if self.c.in_front(m):
                    self.assertGreater(abs(x_of(w, m) - at), 2, (m.objectName(), msg))


class Opened(Base):

    def test_core_machine_its_own_column(self):
        """Robocut (machine du cœur, sans plugin) : ouverte dans une colonne à elle, à droite."""
        before = self.xs()
        dp = self.open('robocut')
        self.alone(dp)
        self.assertEqual(self.xs(), [x_of(self.w, dp)], BEFORE)                # sa colonne, seule de ce côté
        self.assertFalse(self.w.settings.value(FLOAT_KEY))

    def test_plugin_machine_without_parts(self):
        """Un laser de plugin (sans parties dans la fenêtre Programme) : de même."""
        self.alone(self.open('essai_laser'))

    def test_machine_with_parts_and_another_machine(self):
        """Une machine à parties (comme Datron) : sa colonne, son texte à côté ; une autre machine choisie, toujours
        seule (avant : redevenue un panneau ordinaire, mise en onglet)."""
        w = self.w
        dp = self.open('essai_col')
        self.alone(dp)
        self.assertEqual(self.c.side(w.dock_program_text), 'droite')
        self.choose('robocut')
        w.show_program(refresh=False)
        pump()
        self.alone(dp)
        self.dock('layers').toggleViewAction().trigger()                       # un panneau remontré : pas sur elle
        pump()
        self.alone(dp)

    def test_closed_its_column_folds_and_comes_back(self):
        w = self.w
        before = self.xs()
        dp = self.open('essai_laser')
        self.assertEqual(self.xs(), [x_of(w, dp)], BEFORE)                     # seule de ce côté (05/12)
        c0 = w.centralWidget().width()
        self.c.close(dp)
        pump()
        self.assertTrue(dp.isHidden())
        self.assertEqual(len(self.xs()), len(before))                           # les autres revenus (05/12)
        self.assertGreater(w.centralWidget().width() + sum(b[0].width() for b in self.c.blocks('droite')), c0)
        w.show_program(refresh=False)                                           # rouverte : dans sa colonne
        pump()
        self.alone(dp)
        self.assertEqual(self.xs(), [x_of(w, dp)])

    def test_on_the_left_by_its_menu(self):
        """« Seul à gauche » : son onglet dans la colonne de gauche, avec la palette FAO (07/12 ; avant : sa
        colonne à elle)."""
        w = self.w
        w.A['cam_panel'].setChecked(True)
        pump()
        dp = self.open('robocut')
        m = self.c.menu(dp, table=False)                                        # (jamais exécuté)
        self.addCleanup(m.deleteLater)
        a = next(a for a in m.actions() if a.objectName() == 'seul_gauche')
        self.assertIn('Son onglet', a.toolTip(), BEFORE)
        a.trigger()
        pump()
        self.alone(dp, 'gauche')
        self.assertIn(self.dock('fao'), w.tabifiedDockWidgets(dp))


class NeverStacked(Base):

    def test_menu_and_functions_refuse(self):
        dp = self.open('robocut')
        layers = self.dock('layers')
        m = self.c.menu(dp, table=False)
        self.addCleanup(m.deleteLater)
        for name in ('au_dessus_de', 'au_dessous_de'):
            self.assertFalse(m.findChild(QMenu, name).menuAction().isEnabled(), BEFORE)
        m2 = self.c.menu(layers, table=False)                                   # ni repère pour un autre
        self.addCleanup(m2.deleteLater)
        sub = m2.findChild(QMenu, 'au_dessous_de')
        self.assertNotIn(dp.property('vd_titre'), [a.text() for a in sub.actions()])
        self.assertFalse(self.c.split_with(dp, layers, True), BEFORE)
        self.assertFalse(self.c.split_with(layers, dp, True), BEFORE)
        self.assertFalse(self.c.tab_with(layers, dp), BEFORE)
        self.assertFalse(self.c.tab_with(dp, layers), BEFORE)
        self.assertFalse(self.w.settings.value(PREFIX + 'partage/layers'))
        self.alone(dp)

    def test_dropped_into_tabs_with_the_mouse(self):
        """Reposée à la souris dans les onglets de Calques : elle en ressort, sa colonne à elle."""
        w = self.w
        dp = self.open('essai_laser')
        layers = self.dock('layers')
        dp.setFloating(True)                                                    # prise à la souris…
        pump()
        w.tabifyDockWidget(layers, dp)                                          # … et reposée sur l'onglet Calques
        dp.setFloating(False)                                                   # (ancrée : comme le dépôt de Qt)
        pump(10)
        self.alone(dp)
        self.assertFalse(self.w.settings.value(FLOAT_KEY))

    def test_dropped_under_a_panel_with_the_mouse(self):
        w = self.w
        dp = self.open('robocut')
        dims = self.dock('dims')
        dp.setFloating(True)
        pump()
        w.splitDockWidget(dims, dp, Qt.Orientation.Vertical)                    # reposée sous Dimensions
        dp.setFloating(False)
        pump(10)
        self.alone(dp)

    def test_a_panel_dropped_on_it(self):
        """Un panneau reposé à la souris en onglet avec elle : il y reste (07/12 ; avant : passé dans l'autre
        colonne, elle seule)."""
        w = self.w
        dp = self.open('robocut')
        layers = self.dock('layers')
        layers.setFloating(True)
        pump()
        w.tabifyDockWidget(dp, layers)
        layers.setFloating(False)
        pump(10)
        self.alone(dp)
        self.assertFalse(layers.isFloating())
        self.assertEqual(self.c.side(layers), 'droite')  # (07/12 : rien ne passe en face)
        self.assertIn(layers, w.tabifiedDockWidgets(dp))


class Detached(Base):

    def test_detached_by_the_user_stays_detached(self):
        from vectordrive.ui import columns
        w = self.w
        dp = self.open('robocut')
        self.assertTrue(self.c.toggle_floating(dp))                             # « Détacher seul »
        pump()
        self.assertTrue(self.c.program_detached())
        self.assertEqual(columns.PROGRAM_FLOAT_KEY, FLOAT_KEY)
        self.c.close(dp)
        pump()
        w.show_program(refresh=False)                                           # rouverte : détachée, comme laissée
        pump()
        self.assertTrue(dp.isFloating())
        self.assertFalse(dp.isHidden())
        self.assertFalse(self.c.toggle_floating(dp))                            # « Ancrer » : sa colonne à elle
        pump()
        self.alone(dp)
        self.assertFalse(self.c.program_detached())


class OldLayout(Base):

    def test_old_keys_read_and_removed(self):
        """Des réglages d'avant qui l'empilaient ou la mettaient en onglet : relus sans erreur, retirés ; ouverte, sa
        colonne à elle."""
        st = self.w.settings
        self.c.move(self.w.dock_program, 'droite')
        st.setValue(PREFIX + 'onglet/programme', 'layers')
        st.setValue(PREFIX + 'partage/programme', 'dims|dessous')
        st.setValue(PREFIX + 'partage/dims', 'programme|dessus')
        st.setValue(PREFIX + 'onglet/symbols', 'programme')
        st.setValue(PREFIX + 'seul/programme', True)
        self.restart()
        st = self.w.settings
        for k in ('onglet/programme', 'partage/programme', 'partage/dims', 'onglet/symbols', 'seul/programme'):
            self.assertFalse(st.contains(PREFIX + k), (k, BEFORE))
        self.assertEqual(st.value(PREFIX + 'place/programme'), 'droite')         # sa colonne retenue, gardée
        self.alone(self.open('robocut'))

    def test_a_session_where_it_was_in_tabs(self):
        """Une session d'avant où elle était en onglet avec Calques (montrée) : relancée, elle en sort."""
        w = self.w
        dp, layers = self.open('robocut'), self.dock('layers')
        self.c._quiet(lambda: (w.tabifyDockWidget(layers, dp), dp.setVisible(True), dp.raise_()))
        pump()
        self.assertTrue(w.tabifiedDockWidgets(dp))                              # (07/12 : déjà en onglet à droite)
        side = self.c.side(dp)                                                  # (avec Calques, passé à gauche)
        state = w.saveState()
        self.restart(state)
        pump(10)
        self.choose('robocut')
        self.alone(self.w.dock_program, side)

    def test_a_session_where_it_was_detached_by_default(self):
        """Détachée d'office par une version d'avant et montrée au lancement : ancrée dans sa colonne."""
        w = self.w
        dp = w.dock_program
        self.c._quiet(lambda: (dp.setFloating(True), dp.setVisible(True)))
        pump()
        state = w.saveState()
        self.restart(state)
        pump(10)
        self.alone(self.w.dock_program)


if __name__ == '__main__':
    unittest.main()
