"""Round rprog6 (relecture du round 1244 : la fenêtre Programme seule dans sa colonne) : une règle commune au texte du
programme et à la fenêtre Programme pour les largeurs rendues à la réouverture. Une machine à parties rangée par
l'onglet CAD : une voisine changée entre-temps par nos fonctions garde sa largeur, le texte ne la remet plus à
l'ancienne ; le texte revenu seul puis changé garde la sienne au retour de la fenêtre Programme. Largeurs lues à
l'écran."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprog6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE = 'avant : une largeur changée pendant la fermeture remise à l’ancienne'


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


def settled(columns):
    """La place du dessin refaite tout de suite (sa minuterie de 40 ms arrêtée puis jouée)."""
    pump()
    timer = getattr(columns, '_room_timer', None)
    if timer is not None and timer.isActive():
        timer.stop()
        columns._room_all()
    pump()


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
        self.w.settings.setValue('fao/panneaux_onglet', True)

    def parts(self):
        """La machine à parties : la fenêtre Programme, son texte à côté, Dimensions dans la colonne d'à côté."""
        w = self.w
        w.settings.setValue(PREFIX + 'programme_derniere', 'gauche')   # (07/12 : seule, son texte à côté, dans la
        w.cam_panel.set_post('essai_col')                              # colonne de gauche vide — en onglet avec
        pump()                                                         # d'autres, le texte resterait sous ses parties)
        w.show_program(refresh=False)
        settled(self.c)
        dp, text = w.dock_program, w.dock_program_text
        self.assertEqual(self.c.side(text), self.c.side(dp))
        near = next(m for s in ('droite', 'gauche') for b in self.c.blocks(s) if dp not in b and text not in b
                    for m in b if self.c.in_front(m))                           # (05/12 : dans l'autre colonne)
        return dp, text, near


class Parts(Base):

    def test_changed_by_our_functions_kept_with_the_text(self):
        """L'onglet CAD range la fenêtre Programme et son texte ; une de nos fonctions élargit Dimensions ; un onglet
        FAO les rétablit : Dimensions garde sa largeur (avant : le texte la remettait à l'ancienne, au même tour que
        la fenêtre Programme rendait la nouvelle), la fenêtre Programme et le texte reprennent la leur."""
        w = self.w
        dp, text, near = self.parts()
        p0, t0, n0 = dp.width(), text.width(), near.width()
        self.c.tab_clicked('cad')
        settled(self.c)
        self.assertTrue(dp.isHidden() and text.isHidden())
        self.c._quiet(lambda: (w.resizeDocks([near], [n0 + 150], Qt.Orientation.Horizontal),   # (les places
                               w.layout().activate()))                                         # faites pendant)
        settled(self.c)
        n2 = near.width()
        self.assertGreater(abs(n2 - n0), 100)
        self.c.tab_clicked('fao')
        settled(self.c)
        self.assertFalse(dp.isHidden() or text.isHidden())
        self.assertAlmostEqual(near.width(), n2, delta=10, msg=BEFORE)
        self.assertGreaterEqual(dp.width() + text.width(), p0 + t0 - (n2 - n0) - 12)   # (Dimensions dans
        #                                                                         l'autre colonne : élargie, prise au
        #                                                                         dessin, 05/12)

    def test_text_back_alone_then_changed_kept(self):
        """Rangés ensemble par l'onglet CAD, le texte revient seul (nos fonctions) puis Qt l'élargit ; la fenêtre
        Programme rétablie : le texte garde sa largeur (avant : masqué avec elle, hors de sa base, remis à
        l'ancienne)."""
        w = self.w
        dp, text, near = self.parts()
        t0 = text.width()
        self.c.tab_clicked('cad')
        settled(self.c)
        self.c._quiet(lambda: (text.setVisible(True), text.raise_()))
        settled(self.c)
        self.assertFalse(text.isHidden())
        self.assertTrue(dp.isHidden())
        w.resizeDocks([text], [t0 + 120], Qt.Orientation.Horizontal)          # pas la souris : Qt
        settled(self.c)
        t2 = text.width()
        self.assertGreater(abs(t2 - t0), 60)
        self.c.tab_clicked('fao')
        settled(self.c)
        self.assertFalse(dp.isHidden())
        self.assertAlmostEqual(text.width(), t2, delta=10, msg=BEFORE)


if __name__ == '__main__':
    unittest.main()
