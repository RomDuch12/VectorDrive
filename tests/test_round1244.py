"""Round 1244 (relecture du round 1242 : la fenêtre Programme seule dans sa colonne) : rétablie après un masquage par
nos fonctions, les voisines masquées en même temps qu'elle (le texte du programme d'une machine à parties, la colonne
cachée) reprennent leur largeur ; une voisine changée par nos fonctions pendant le masquage garde la sienne."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprog5.ini'))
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
BEFORE = 'avant : une voisine masquée avec la fenêtre Programme, ou changée par nos fonctions, mal rendue'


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

    def open(self, key):
        self.w.settings.setValue(PREFIX + 'programme_derniere', 'gauche')   # (07/12 : seule dans la colonne de
        self.w.cam_panel.set_post(key)                                      # gauche, vide — en onglet avec d'autres,
        pump()                                                              # rien de retenu à sa fermeture)
        self.w.show_program(refresh=False)
        settled(self.c)
        return self.w.dock_program

    def near(self, *mine):
        """Le panneau de devant de la colonne d'à côté (Dimensions, Calques…)."""
        return next(m for s in ('droite', 'gauche') for b in self.c.blocks(s)   # (05/12 : passée dans l'autre
                    if not any(x in b for x in mine) for m in b if self.c.in_front(m))   # colonne)

    def same(self, docks, before, msg=BEFORE):
        for d, wd in zip(docks, before):
            self.assertFalse(d.isHidden(), d.objectName())
            self.assertAlmostEqual(d.width(), wd, delta=10, msg=f'{d.objectName()} — {msg}')


class HiddenTogether(Base):

    def test_parts_machine_cad_then_cam_tab(self):
        """Une machine à parties, son texte à côté de la fenêtre Programme : l'onglet CAD les range, un onglet FAO
        les rétablit (la fenêtre Programme avant son texte) — toutes les largeurs reviennent."""
        w = self.w
        dp = self.open('essai_col')
        text = w.dock_program_text
        self.assertEqual(self.c.side(text), self.c.side(dp))
        near = self.near(dp, text)
        docks = (dp, text, near, w.centralWidget())
        before = [d.width() for d in docks]
        self.c.tab_clicked('cad')
        settled(self.c)
        self.assertTrue(dp.isHidden() and text.isHidden())
        self.c.tab_clicked('fao')
        settled(self.c)
        self.same(docks, before)                                                # les largeurs à l'écran (relecture
                                                                                # du round 1244 : pas un `_widen`
                                                                                # simulé)

    def test_column_hidden_and_shown_again(self):
        """La fenêtre Programme ancrée, sa colonne cachée puis remontrée : les largeurs d'avant."""
        w = self.w
        dp = self.open('robocut')
        near = self.near(dp)
        docks = (dp, near, w.centralWidget())
        before = [d.width() for d in docks]
        side = self.c.side(dp)                                                  # (07/12 : la colonne de gauche)
        self.c.set_shown(side, False)
        settled(self.c)
        self.assertTrue(dp.isHidden())
        self.c.set_shown(side, True)
        settled(self.c)
        self.same(docks, before)


class ByOurFunctions(Base):

    def test_changed_meanwhile_by_our_functions_kept(self):
        """Rangée par l'onglet CAD, une voisine changée par nos fonctions entre-temps (un panneau ouvert…) : rétablie,
        la fenêtre Programme ne la remet pas à son ancienne largeur."""
        w = self.w
        dp = self.open('robocut')
        near = self.near(dp)
        p0, n0 = dp.width(), near.width()
        self.c.tab_clicked('cad')
        settled(self.c)
        self.c._quiet(lambda: (w.resizeDocks([near], [n0 + 150], Qt.Orientation.Horizontal),   # (les places
                               w.layout().activate()))                                         # faites pendant)
        settled(self.c)
        n2 = near.width()
        self.assertGreater(abs(n2 - n0), 100)
        self.c.tab_clicked('fao')
        settled(self.c)
        self.assertFalse(dp.isHidden())
        self.assertAlmostEqual(near.width(), n2, delta=8, msg=BEFORE)
        self.assertGreaterEqual(dp.width(), p0 - (n2 - n0) - 12)               # (la voisine dans l'autre
        #                                                                         colonne : prise au dessin, 05/12)


if __name__ == '__main__':
    unittest.main()
