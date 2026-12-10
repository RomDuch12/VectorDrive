"""Round rprog2 (relecture du round 1235 : la fenêtre Programme toujours seule dans sa colonne) : détachée à la souris,
elle le reste ; une colonne cachée puis remontrée la ramène ; « Détacher seul » tenu au lancement sans session ; fermée,
sa place va au dessin, pas à la colonne voisine ; reposée à la souris : la disposition d'avant la FAO oubliée, le
« Au-dessous de » du panneau reposé sur elle retiré ; le texte du programme (SimPL) jamais empilé non plus.
Depuis le 07/12 : la fenêtre Programme prend son onglet comme les autres, jamais dans une pile ; les essais de son texte
et de sa place rendue au dessin la font paraître seule, dans la colonne de droite vidée."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprog2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')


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


def window():
    """La fenêtre montrée hors écran, dimensionnée, sans session remise (comme `--new-window`)."""
    from vectordrive.ui.main_window import MainWindow
    w = MainWindow()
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


def settled(columns):
    """La place du dessin refaite tout de suite (sa minuterie de 40 ms, `_room_soon`, arrêtée puis jouée) : les
    largeurs lues ensuite ne changent plus d'elles-mêmes (relecture du round 1238)."""
    pump()
    timer = getattr(columns, '_room_timer', None)
    if timer is not None and timer.isActive():
        timer.stop()
        columns._room_all()
    pump()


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
        api.add_post('essai_col', 'Machine d’essai', writer)            # une machine à parties (comme Datron)
        api.add_panel('essai_params', 'ESSAI — Paramètres programme', lambda win: QLabel('paramètres'),
                      posts=('essai_col',), host='programme')
        self.w = window()
        self.addCleanup(lambda: shut(self.w))
        self.c = self.w.columns

    def restart(self):
        self.w.settings.sync()
        shut(self.w)
        self.w = window()
        self.c = self.w.columns
        pump()

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def open(self, key):
        self.w.cam_panel.set_post(key)
        pump()
        self.w.show_program(refresh=False)
        pump()
        return self.w.dock_program

    def alone(self, d, side='droite'):
        """`d` montré, ancré du côté `side`, jamais dans une pile (aucun panneau au-dessus ni au-dessous) ; la fenêtre
        Programme peut être en onglet avec les autres panneaux de sa colonne (07/12), son texte jamais."""
        w = self.w
        pump()
        self.assertFalse(d.isHidden())
        self.assertFalse(d.isFloating())
        self.assertEqual(self.c.side(d), side)
        mine = next(b for b in self.c.blocks(side) if d in b)
        if d is w.dock_program_text:
            self.assertFalse(w.tabifiedDockWidgets(d))
            self.assertEqual(len(mine), 1)
        at = x_of(w, next((m for m in mine if self.c.in_front(m)), d))   # (l'onglet de devant de son bloc)
        tabbed = len([m for m in mine if not m.isHidden()]) > 1
        for b in self.c.blocks(side):
            if d in b:
                continue
            for m in ([] if tabbed else b):   # (en onglet dans un groupe : la pile de la colonne est aux autres)
                if self.c.in_front(m):
                    self.assertGreater(abs(x_of(w, m) - at), 2, m.objectName())

    def empty(self, side='droite'):
        """La colonne `side` vidée de ses panneaux montrés : la fenêtre Programme y sera seule (07/12 : en onglet avec
        d'autres, son texte reste sous ses parties et sa fermeture ne rend rien au dessin)."""
        for m in self.c.column(side):
            if not m.isHidden():
                self.c.close(m)
        pump()


class Detached(Base):

    def test_detached_with_the_mouse_stays_detached(self):
        """Sa barre glissée hors de la colonne (ou double-cliquée : Qt la détache) : rouverte par le bouton
        Programme, elle reste détachée (avant : ancrée d'office)."""
        w = self.w
        dp = self.open('robocut')
        self.alone(dp)
        self.c.toggle_overlay(dp)                                               # le plein écran translucide la détache
        pump()                                                                  # le temps de couvrir le dessin : pas
        self.assertFalse(self.c.program_detached())                             # retenue détachée
        self.c.toggle_overlay(dp)
        pump()
        self.assertFalse(self.c.program_detached())
        self.alone(dp)
        dp.setFloating(True)                                                    # détachée par Qt, hors de nos fonctions
        pump()
        self.assertTrue(self.c.program_detached())
        w.show_program(refresh=False)                                           # montrée : laissée détachée
        pump()
        self.assertTrue(dp.isFloating())
        self.c.close(dp)
        pump()
        w.show_program(refresh=False)                                           # rouverte : détachée
        pump()
        self.assertTrue(dp.isFloating())
        self.assertFalse(dp.isHidden())

    def test_detached_kept_without_session(self):
        """« Détacher seul », puis un lancement sans session remise : toujours détachée (avant : sa colonne retenue
        l'ancrait)."""
        dp = self.open('robocut')
        self.assertTrue(self.c.toggle_floating(dp))
        pump()
        self.restart()
        dp = self.w.dock_program
        self.assertTrue(dp.isFloating())
        self.w.show_program(refresh=False)
        pump()
        self.assertTrue(dp.isFloating())
        self.assertFalse(dp.isHidden())


class HiddenColumn(Base):

    def test_comes_back_with_its_column(self):
        """La colonne de droite cachée puis remontrée : la fenêtre Programme ancrée revient, dans sa colonne."""
        dp = self.open('robocut')
        self.alone(dp)
        self.c.set_shown('droite', False)
        pump()
        self.assertTrue(dp.isHidden())
        self.c.set_shown('droite', True)
        pump()
        self.alone(dp)

    def test_with_its_text(self):
        w = self.w
        self.empty()
        dp = self.open('essai_col')
        text = w.dock_program_text
        self.assertFalse(text.isHidden())
        self.c.set_shown('droite', False)
        pump()
        self.c.set_shown('droite', True)
        pump()
        self.alone(dp)
        self.alone(text)
        self.assertLess(x_of(w, text), x_of(w, dp))


class ClosedRoom(Base):

    def test_the_room_goes_to_the_drawing(self):
        """Fermée, sa place va au dessin ; la colonne voisine (Dimensions, Calques) garde sa largeur (avant : Qt la
        lui donnait). Rouverte, chacun reprend la sienne."""
        w = self.w
        self.empty()
        self.c.show_in(self.dock('historique'), 'gauche', True)                # (un panneau dans l'autre colonne)
        dp = self.open('robocut')
        central = w.centralWidget()
        near = next(m for s in ('droite', 'gauche') for b in self.c.blocks(s) if dp not in b for m in b
                    if self.c.in_front(m))                                      # (05/12 : dans l'autre colonne)
        settled(self.c)                                                         # (plus rien en attente)
        c0, p0, n0 = central.width(), dp.width(), near.width()
        self.c.close(dp)
        settled(self.c)
        self.assertTrue(dp.isHidden())
        self.assertAlmostEqual(near.width(), n0, delta=4)
        self.assertGreaterEqual(central.width(), c0 + p0)
        w.show_program(refresh=False)
        settled(self.c)
        self.alone(dp)
        self.assertAlmostEqual(near.width(), n0, delta=4)
        self.assertAlmostEqual(central.width(), c0, delta=12)


class Dropped(Base):

    def test_a_panel_dropped_on_it_forgets_its_pile(self):
        w = self.w
        dp = self.open('robocut')
        layers = self.dock('layers')
        w.settings.setValue(PREFIX + 'partage/layers', 'dims|dessous')         # rangé sous Dimensions, d'avant
        w._docks_before_cam = ['fao']                                           # une disposition d'avant la FAO
        layers.setFloating(True)
        pump()
        w.tabifyDockWidget(dp, layers)                                          # reposé sur la fenêtre Programme
        layers.setFloating(False)
        pump(10)
        self.alone(dp)
        self.assertFalse(w.settings.contains(PREFIX + 'partage/layers'))
        self.assertIsNone(w._docks_before_cam)

    def test_the_program_dropped_forgets_the_cam_layout(self):
        w = self.w
        dp = self.open('robocut')
        dp.setFloating(True)
        pump()
        w._docks_before_cam = ['fao']
        w.tabifyDockWidget(self.dock('layers'), dp)
        dp.setFloating(False)
        pump(10)
        self.alone(dp)
        self.assertIsNone(w._docks_before_cam)

    def test_the_text_dropped_into_tabs(self):
        """Le texte du programme (SimPL) reposé dans les onglets de Calques : il en ressort, sa colonne à part."""
        w = self.w
        self.empty()
        dp = self.open('essai_col')
        text, layers = w.dock_program_text, self.dock('layers')
        self.c.show_in(layers, 'gauche', True)                                  # Calques dans l'autre colonne
        text.setFloating(True)
        pump()
        w.tabifyDockWidget(layers, text)
        text.setFloating(False)
        pump(10)
        self.alone(text, 'gauche')                                              # (Calques montré à gauche, 07/12)
        self.alone(dp)

    def test_a_panel_dropped_on_the_text(self):
        w = self.w
        self.empty()
        self.open('essai_col')
        text, layers = w.dock_program_text, self.dock('layers')
        self.c.show_in(layers, 'gauche', True)                                  # Calques dans l'autre colonne
        layers.setFloating(True)
        pump()
        w.tabifyDockWidget(text, layers)
        layers.setFloating(False)
        pump(10)
        self.alone(text)
        self.assertNotIn(layers, w.tabifiedDockWidgets(text))
        self.assertEqual(self.c.side(layers), 'droite')  # (07/12 : rien ne passe en face)


if __name__ == '__main__':
    unittest.main()
