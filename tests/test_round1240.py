"""Round rprog3 (relecture du round 1238 : la fenêtre Programme seule dans sa colonne) : la largeur réglée à la souris
pendant qu'elle est fermée n'est plus imposée à sa réouverture (elle seule, ou avec le texte du programme) ;
« Détacher » n'est plus pris pour une fermeture ; remontrée par nos fonctions, sa largeur retenue est consommée ;
détachée à la souris, la disposition d'avant la FAO oubliée ; ancrée en haut de la fenêtre, plus « détachée »."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprog3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE = 'avant : la largeur retenue de la fenêtre Programme imposée, ou un réglage resté posé'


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

    def open(self, key):
        self.w.settings.setValue(PREFIX + 'programme_derniere', 'gauche')   # (07/12 : seule dans la colonne de
        self.w.cam_panel.set_post(key)                                      # gauche, vide — en onglet avec d'autres,
        pump()                                                              # rien de retenu à sa fermeture)
        self.w.show_program(refresh=False)
        pump()
        return self.w.dock_program

    def near(self):
        """La voisine de sa colonne : Calques posé à côté de la fenêtre Programme seule dans la colonne de gauche,
        une colonne à part, comme reposé à la souris (07/12 : rien ne passe plus en face, et nos fonctions le
        mettraient en onglet avec elle)."""
        from vectordrive.ui.columns import AREAS
        w = self.w
        layers = w.findChild(type(w.dock_program), 'layers')
        self.c._quiet(lambda: (w.addDockWidget(AREAS['gauche'], layers, Qt.Orientation.Horizontal), layers.show()))
        pump()
        return layers

    def by_hand(self, change):
        """`change` pendant qu'un séparateur de colonnes est tiré : le bouton appuyé sur la fenêtre elle-même."""
        w, at = self.w, QPointF(3, 3)
        left, none, mods = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
        QApplication.sendEvent(w, QMouseEvent(QEvent.Type.MouseButtonPress, at, at, left, left, mods))
        try:
            change()
            pump()
        finally:
            QApplication.sendEvent(w, QMouseEvent(QEvent.Type.MouseButtonRelease, at, at, left, none, mods))


class ByHand(Base):

    def test_set_by_hand_meanwhile_nothing_forced(self):
        """Fermée, la voisine réglée à la souris : rouverte, rien n'est imposé (Qt fait sa place)."""
        w = self.w
        dp = self.open('robocut')
        near = self.near()
        self.c.close(dp)
        pump()
        self.assertIsNotNone(dp._vd_room)                                       # retenue à la fermeture
        self.by_hand(lambda: w.resizeDocks([near], [near.width() - 150], Qt.Orientation.Horizontal))
        self.assertIsNone(dp._vd_room, BEFORE)                                  # oubliée dès le réglage
        with mock.patch.object(self.c, '_widen') as widen:
            w.show_program(refresh=False)
            pump()
        self.assertFalse(dp.isHidden())
        widen.assert_not_called()

    def test_with_its_text(self):
        """Une machine à parties : fermer la fenêtre Programme ferme son texte ; la voisine réglée à la souris, les
        deux largeurs retenues sont oubliées."""
        w = self.w
        dp = self.open('essai_col')
        text = w.dock_program_text
        near = self.near()
        self.c.close(dp)
        pump()
        self.assertTrue(text.isHidden())
        n0 = near.width()                                                       # (à sa largeur minimale : élargie)
        self.by_hand(lambda: w.resizeDocks([near], [near.width() + 150], Qt.Orientation.Horizontal))
        self.assertGreater(near.width(), n0 + 100)
        self.assertIsNone(getattr(dp, '_vd_room', None), BEFORE)
        self.assertIsNone(getattr(text, '_vd_room', None), BEFORE)


class NotClosed(Base):

    def test_detached_is_not_closed(self):
        """« Détacher » : Qt la masque avant d'en faire une fenêtre — pas une fermeture, rien de retenu ; ancrée de
        nouveau, aucune ancienne largeur imposée."""
        dp = self.open('robocut')
        self.assertTrue(self.c.toggle_floating(dp))
        pump()
        self.assertIsNone(getattr(dp, '_vd_room', None), BEFORE)
        with mock.patch.object(self.c, '_widen') as widen:
            self.assertFalse(self.c.toggle_floating(dp))
            pump()
        widen.assert_not_called()

    def test_shown_again_by_our_functions(self):
        """Fermée par l'utilisateur, remontrée par nos fonctions (l'onglet FAO du ruban…) : sa largeur retenue est
        consommée, pas gardée pour plus tard."""
        dp = self.open('robocut')
        self.c.close(dp)
        pump()
        self.assertIsNotNone(dp._vd_room)
        self.c._quiet(lambda: (dp.setVisible(True), dp.raise_()))
        pump()
        self.assertIsNone(getattr(dp, '_vd_room', None), BEFORE)


class Keys(Base):

    def test_detached_by_mouse_forgets_the_cam_layout(self):
        w = self.w
        dp = self.open('robocut')
        w._docks_before_cam = ['fao']                                           # une disposition d'avant la FAO
        dp.setFloating(True)                                                    # détachée à la souris (Qt)
        pump()
        self.assertTrue(self.c.program_detached())
        self.assertIsNone(w._docks_before_cam, BEFORE)

    def test_docked_at_the_top_no_longer_detached(self):
        """Détachée, puis reposée en haut de la fenêtre (hors des colonnes) : ancrée, plus « détachée »."""
        w = self.w
        dp = self.open('robocut')
        self.assertTrue(self.c.toggle_floating(dp))
        pump()
        self.assertTrue(self.c.program_detached())
        w.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, dp)     # le dépôt de Qt : la zone, puis ancrée
        dp.setFloating(False)
        pump()
        self.assertFalse(dp.isFloating())
        self.assertFalse(self.c.program_detached(), BEFORE)


if __name__ == '__main__':
    unittest.main()
