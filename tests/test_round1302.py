"""Round rprogcol (demande du 07/12) : « Colonnes J'ai un parcours (colonne droite) je clique sur programme_button puis
tous les onglets passent à gauche et programme à droite : ne pas réagencer les panels dans les colonnes, seulement
mettre programme à la colonne opposée du panel où j'ai cliqué sur Programme ou bien dans sa dernière colonne
utilisée ».

Le chemin reproduit : la FAO ouverte, ses panneaux (Parcours, Opérations) en onglets avec Calques et Dimensions dans
la colonne de droite ; le bouton « Programme » du panneau FAO cliqué. Avant, la fenêtre Programme prenait la colonne de
droite pour elle seule (round 1291) et tous les onglets de droite passaient à gauche. Désormais elle va dans la colonne
d'en face du panneau cliqué (ou dans sa dernière colonne), y prend son onglet, et aucun autre panneau ne bouge : mêmes
colonnes, mêmes onglets dans le même ordre, le même devant, les mêmes largeurs. Aucun menu n'est ouvert."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprogcol.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, QSize, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QVBoxLayout, QWidget  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
LAST = PREFIX + 'programme_derniere'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE = 'avant : la fenêtre Programme prenait sa colonne pour elle seule, les autres onglets passaient en face'


class Wide(QWidget):
    """Une partie à sous-colonnes : sa largeur naturelle `natural`."""

    def __init__(self, natural):
        super().__init__()
        self.natural = natural

    def sizeHint(self):                                  # noqa: N802 (API Qt)
        return QSize(self.natural, 300)


def part(text, width=0):
    def make(win):
        box = Wide(width) if width else QWidget()
        lay = QVBoxLayout(box)
        lay.addWidget(QLabel(text))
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
    """La mise en page passée et la place du dessin refaite (`Columns._room_soon`) : sa minuterie au repos."""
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
    """Le côté du panneau FAO cliqué (`fao_side`) : Parcours et Opérations en onglets avec Calques et Dimensions ; en
    face, Défaire / Refaire (`far`, ou rien)."""
    size = (2560, 1100)
    fao_side = 'droite'
    far = True                                           # un panneau montré dans la colonne d'en face
    parts = False                                        # une machine à parties (le panneau Datron du plugin)

    @property
    def other(self):
        return 'droite' if self.fao_side == 'gauche' else 'gauche'

    def setUp(self):
        forget()
        self.addCleanup(forget)
        from vectordrive.portable import settings
        from vectordrive.ui.columns import F2_KEY
        st = settings()
        st.setValue(F2_KEY, 'onglet')
        st.setValue('fenetre/plein_ecran', False)
        for name in ('fao', 'fao_liste', 'layers', 'dims'):
            st.setValue(f'{PREFIX}place/{name}', self.fao_side)
        st.setValue(f'{PREFIX}place/historique', self.other)
        # sa colonne retenue d'avant : celle du panneau FAO (la session de l'utilisateur ; la disposition simple du
        # plugin la met à gauche) — jamais sa « dernière colonne » (`programme_derniere`, écrite depuis le 07/12)
        st.setValue(f'{PREFIX}place/programme', self.fao_side)
        r = plugins.REGISTRY
        saved = (dict(r.posts), list(r.post_providers), list(r.actions), list(r.panels), list(r.post_hooks),
                 dict(r.post_exports))

        def restore():
            r.posts, r.post_providers, r.actions, r.panels, r.post_hooks, r.post_exports = saved
        self.addCleanup(restore)
        api = plugins.Api(r, plugins.PluginInfo('essai', 'essai'))
        api.add_post('essai_dat', 'Machine d’essai à parties', writer)
        api.add_panel('essai_params', 'ESSAI — Paramètres programme', part('paramètres', 780),
                      posts=('essai_dat',), host='programme')
        api.add_panel('essai_ops', 'ESSAI — Opérations', part('opérations'), posts=('essai_dat',), host='programme')
        self.make()
        self.lay_out()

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
        self.addCleanup(self._close, self.w)
        settled(self.c)

    def _close(self, w):
        try:
            for p in list(w.columns._panels.values()):
                p.close()
            w.modified = False
            for t in getattr(w, 'docs', []):
                t.modified = False
            w.settings.sync()
            w.close()
            w.deleteLater()
        except RuntimeError:                             # déjà fermée
            pass
        pump()

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def lay_out(self):
        """La FAO ouverte de son côté, Parcours devant, en onglets avec Calques et Dimensions ; en face Défaire /
        Refaire à 420 px (ou rien) ; la machine choisie."""
        w, c = self.w, self.c
        w.A['cam_panel'].setChecked(True)
        pump()
        for name in ('layers', 'dims'):
            c.show_in(self.dock(name), self.fao_side, True)
            pump()
        if self.far:
            c.show_in(self.dock('historique'), self.other, True)
            pump()
        else:                                            # la colonne d'en face vide (la Bibliothèque fermée)
            for d in c.column(self.other):
                if not d.isHidden():
                    c.close(d)
            pump()
        w.cam_panel.set_post('essai_dat' if self.parts else 'iso')
        pump()
        fao = self.dock('fao')
        c._quiet(fao.raise_)
        settled(c)
        for name in ('fao', 'fao_liste', 'layers', 'dims'):
            self.assertEqual(c.side(self.dock(name)), self.fao_side, (name, self.lay()))
        self.assertIn(self.dock('fao_liste'), w.tabifiedDockWidgets(fao), self.lay())
        if self.far:
            hist = self.dock('historique')
            want = max(420, w.dock_program.minimumSizeHint().width() + 30)
            w.resizeDocks([hist], [want], Qt.Orientation.Horizontal)
            settled(c)
            self.assertEqual(c.side(hist), self.other)
        self.assertTrue(w.dock_program.isHidden())

    def x(self, d):
        return d.mapTo(self.w, QPoint(0, 0)).x()

    def lay(self):
        w = self.w
        docks = [d for d in w.findChildren(QDockWidget) if d.parent() is w and not d.isHidden()
                 and not d.isFloating() and self.c.side(d)]
        return sorted((self.c.side(d)[0], self.x(d), d.width(), d.objectName()) for d in docks) + \
            [('dessin', w.centralWidget().width())]

    def tabs(self, dock):
        """Les onglets du groupe de `dock`, dans leur ordre ; [lui] : seul."""
        bar, _i = self.c._bar_of(dock)
        if bar is None:
            return [dock.objectName()]
        return [self.c.dock_at(bar, i).objectName() for i in range(bar.count())]

    def snap(self, side, without=()):
        """La colonne `side` : ses blocs de haut en bas (onglets dans leur ordre, celui de devant), ses largeurs ;
        `without` : des panneaux qui n'y comptent pas (la fenêtre Programme)."""
        c = self.c
        blocks = []
        for b in c.blocks(side):
            b = [m for m in b if m.objectName() not in without]
            if not b:
                continue
            order = [n for n in self.tabs(b[0]) if n not in without]
            front = next((m.objectName() for m in b if c.in_front(m)), None)
            if front is None and len(order) < len(self.tabs(b[0])):
                front = '*'                              # (la fenêtre Programme devant, en onglet avec eux)
            blocks.append((tuple(order), front))
        widths = [n for _d, n in c._widths(side)]       # (la fenêtre Programme devant : la largeur de leur colonne)
        return blocks, widths

    def same(self, before, after, msg=BEFORE):
        """Les mêmes blocs, les mêmes onglets dans le même ordre, le même devant (sauf derrière la fenêtre Programme,
        '*'), les mêmes largeurs à 3 px près."""
        after = (list(after[0]), after[1])
        for i, (b, a) in enumerate(zip(before[0], after[0])):
            if a[1] == '*':
                after[0][i] = (a[0], b[1])
        self.assertEqual(before[0], after[0], f'{msg} — {self.lay()}')
        self.assertEqual(len(before[1]), len(after[1]), f'{msg} — {self.lay()}')
        for a, b in zip(before[1], after[1]):
            self.assertLessEqual(abs(a - b), 3, f'{msg} — {self.lay()}')

    def click(self):
        """Le bouton « Programme » du panneau FAO cliqué."""
        self.w.cam_panel.program_button.click()
        settled(self.c)

    def menu(self):
        """La fenêtre Programme demandée sans panneau d'origine (sa commande, le menu), le clavier hors des panneaux."""
        focus = QApplication.focusWidget()
        if focus is not None:
            focus.clearFocus()
        self.w.show_program()
        settled(self.c)

    def full_screen_key(self, dock):
        """Le réglage partagé du plein écran translucide de `dock` : retiré à la fin, même sur un échec."""
        from vectordrive.portable import settings
        key = f'fenetres/{self.c.overlay(dock).key}/plein'
        self.addCleanup(lambda: (settings().remove(key), settings().sync()))

    def shown_in(self, side, with_far=None):
        """La fenêtre Programme montrée dans `side`, devant ; en onglet avec Défaire / Refaire s'il y est."""
        dp, c = self.w.dock_program, self.c
        self.assertFalse(dp.isHidden())
        self.assertFalse(dp.isFloating())
        self.assertEqual(c.side(dp), side, self.lay())
        self.assertTrue(c.in_front(dp), self.lay())
        if with_far is not None:
            self.assertIn(with_far, self.w.tabifiedDockWidgets(dp), self.lay())


class UserCase(Base):
    """Le cas de l'utilisateur : le panneau FAO à droite, Défaire / Refaire à gauche."""

    def test_program_opposite_nothing_else_moves(self):
        here, there = self.snap(self.fao_side), self.snap(self.other)
        drawing = self.w.centralWidget().width()
        self.click()
        self.shown_in(self.other, self.dock('historique'))
        self.same(here, self.snap(self.fao_side))
        self.same(there, self.snap(self.other, without=('programme',)))
        self.assertLessEqual(abs(self.w.centralWidget().width() - drawing), 3, self.lay())
        self.assertEqual(self.w.settings.value(LAST), self.other)
        self.assertEqual(self.w.settings.value(f'{PREFIX}place/historique'), self.other)

    def test_already_shown_comes_in_front_without_moving(self):
        self.click()
        hist = self.dock('historique')
        self.c._quiet(hist.raise_)
        settled(self.c)
        here, there = self.snap(self.fao_side), self.snap(self.other)
        self.click()
        self.shown_in(self.other, hist)
        self.same(here, self.snap(self.fao_side))
        self.assertEqual(there[0][0][0], self.snap(self.other)[0][0][0])   # mêmes onglets, dans le même ordre

    def test_closed_tabbed_keeps_its_column_width(self):
        self.click()
        hist = self.dock('historique')
        width = hist.width()
        self.w.dock_program.close()
        settled(self.c)
        self.assertFalse(hist.isHidden())
        self.assertTrue(self.c.in_front(hist))
        self.assertLessEqual(abs(hist.width() - width), 3, self.lay())
        self.click()                                     # rouverte : en onglet, la colonne à sa largeur
        self.shown_in(self.other, hist)
        self.assertLessEqual(abs(self.w.dock_program.width() - width), 3, self.lay())

    def test_last_column_kept_after_a_move_by_hand(self):
        """Rangée par l'utilisateur dans la colonne du panneau FAO (« Seul à droite »), fermée, rouverte par sa
        commande (sans panneau d'origine) : elle y revient, en onglet, sans que rien d'autre ne bouge."""
        self.click()
        dp = self.w.dock_program
        self.c.set_alone(dp, self.fao_side)
        settled(self.c)
        self.assertEqual(self.c.side(dp), self.fao_side, self.lay())
        self.assertEqual(self.w.settings.value(LAST), self.fao_side)
        dp.close()
        settled(self.c)
        here, there = self.snap(self.fao_side), self.snap(self.other)
        self.menu()
        self.shown_in(self.fao_side)
        self.same(here, self.snap(self.fao_side, without=('programme',)))
        self.same(there, self.snap(self.other))

    def test_last_column_is_the_clicked_one(self):
        """Sa dernière colonne est celle du panneau FAO : « Programme » cliqué, elle ne cache pas ce panneau, elle va
        en face (relecture : sa dernière colonne passait avant), sans que rien d'autre ne bouge."""
        self.click()
        dp = self.w.dock_program
        self.c.set_alone(dp, self.fao_side)
        settled(self.c)
        self.assertEqual(self.w.settings.value(LAST), self.fao_side)
        dp.close()
        settled(self.c)
        here, there = self.snap(self.fao_side), self.snap(self.other)
        self.click()
        self.shown_in(self.other, self.dock('historique'))
        self.same(here, self.snap(self.fao_side))
        self.same(there, self.snap(self.other, without=('programme',)))
        self.assertEqual(self.w.settings.value(LAST), self.other)

    def test_our_own_move_is_not_its_last_column(self):
        """Déplacée par nos fonctions après le lancement (comme le modèle de disposition d'une fois, `_quiet`), hors de
        `move` : pas sa dernière colonne (relecture : `_located` la retenait)."""
        from vectordrive.ui.columns import AREAS
        self.click()
        w, dp, fao = self.w, self.w.dock_program, self.dock('fao')
        self.assertEqual(w.settings.value(LAST), self.other)
        self.c._quiet(lambda: (w.addDockWidget(AREAS[self.fao_side], dp), w.tabifyDockWidget(fao, dp)))
        settled(self.c)
        self.assertEqual(self.c.side(dp), self.fao_side, self.lay())
        self.assertEqual(w.settings.value(LAST), self.other)

    def test_under_the_mouse(self):
        """Sans panneau d'origine et sans clavier (un bouton ne le prend pas au clic) : le panneau sous la souris — la
        liste FAO — compte ; la fenêtre Programme en face (`QApplication.widgetAt` simulé : hors écran, rien
        dessous)."""
        under = self.w.cam_panel.program_button
        self.assertTrue(self.dock('fao_liste').isAncestorOf(under))
        with mock.patch.object(QApplication, 'focusWidget', staticmethod(lambda: None)), \
                mock.patch.object(QApplication, 'widgetAt', staticmethod(lambda *_a: under)):
            self.w.show_program()
            settled(self.c)
        self.shown_in(self.other, self.dock('historique'))

    def test_put_away_hidden_is_not_its_last_column(self):
        """Rangée cachée dans une colonne (la disposition simple d'un module externe, poste neuf :
        `move(…, remember=True, show=False)`) : pas sa dernière colonne (relecture) ; « Programme » cliqué : en face."""
        dp = self.w.dock_program
        self.assertTrue(dp.isHidden())
        self.c.move(dp, self.fao_side, remember=True, show=False)
        settled(self.c)
        self.assertTrue(dp.isHidden())
        self.assertIsNone(self.w.settings.value(LAST))
        self.assertFalse(getattr(self.c, '_program_placed', False))
        self.click()
        self.shown_in(self.other, self.dock('historique'))

    def test_panel_shown_by_qt_keeps_the_widths(self):
        """La fenêtre Programme seule dans sa colonne, devant ; Calques, fermé dans cette colonne, remontré par Qt (sa
        commande du menu Affichage) : son onglet avec elle, le dessin et la colonne d'en face à leur largeur
        (relecture : les largeurs d'avant lui étaient oubliées avant qu'il prenne son onglet)."""
        c = self.c
        layers, hist = self.dock('layers'), self.dock('historique')
        c.show_in(layers, self.other, True)
        settled(c)
        for d in [layers, hist] + [d for d in c.column(self.other) if not d.isHidden()]:
            if not d.isHidden():
                c.close(d)                               # (la Bibliothèque aussi : la colonne vide)
        settled(c)
        self.click()
        dp = self.w.dock_program
        self.shown_in(self.other)
        self.assertEqual([m for m in self.w.tabifiedDockWidgets(dp) if not m.isHidden()], [], self.lay())
        drawing, width, here = self.w.centralWidget().width(), dp.width(), self.snap(self.fao_side)
        layers.toggleViewAction().trigger()
        settled(c)
        self.assertFalse(layers.isHidden())
        self.assertEqual(c.side(layers), self.other, self.lay())
        self.assertIn(dp, self.w.tabifiedDockWidgets(layers), self.lay())
        self.assertLessEqual(abs(self.w.centralWidget().width() - drawing), 3, self.lay())
        self.assertLessEqual(abs(c.main_group(self.other)[0].width() - width), 3, self.lay())
        self.same(here, self.snap(self.fao_side))

    def test_last_column_kept_after_a_drop(self):
        """Reposée à la souris dans les onglets de l'autre colonne (hors de nos fonctions) : sa dernière colonne."""
        self.click()
        dp, fao = self.w.dock_program, self.dock('fao')
        from vectordrive.ui.columns import AREAS
        self.w.addDockWidget(AREAS[self.fao_side], dp)
        self.w.tabifyDockWidget(fao, dp)
        settled(self.c)
        self.assertEqual(self.c.side(dp), self.fao_side)
        self.assertIn(fao, self.w.tabifiedDockWidgets(dp), self.lay())   # elle y reste en onglet
        self.assertEqual(self.w.settings.value(LAST), self.fao_side)

    def test_last_column_kept_after_restart(self):
        """La session relancée (la disposition et les réglages) : la fenêtre Programme rouverte par sa commande dans sa
        dernière colonne ; montrée à la session, à sa place, aucun panneau déplacé au lancement."""
        self.click()
        dp = self.w.dock_program
        self.c.set_alone(dp, self.fao_side)
        settled(self.c)
        dp.close()
        settled(self.c)
        state = self.w.saveState()
        self.w.settings.sync()
        self._close(self.w)
        self.make(state)
        self.assertTrue(self.w.dock_program.isHidden())
        here, there = self.snap(self.fao_side), self.snap(self.other)
        self.menu()
        self.shown_in(self.fao_side)
        self.same(here, self.snap(self.fao_side, without=('programme',)))
        self.same(there, self.snap(self.other))
        state = self.w.saveState()                       # montrée à la session
        self.w.settings.sync()
        self._close(self.w)
        self.make(state)
        self.shown_in(self.fao_side)
        for name in ('fao', 'fao_liste', 'layers', 'dims'):
            self.assertEqual(self.c.side(self.dock(name)), self.fao_side, (name, self.lay()))
        self.assertEqual(self.c.side(self.dock('historique')), self.other, self.lay())

    def test_detached_stays_detached(self):
        here = self.snap(self.fao_side)
        self.click()
        self.same(here, self.snap(self.fao_side))
        dp = self.w.dock_program
        self.assertTrue(self.c.toggle_floating(dp))
        settled(self.c)
        dp.close()
        settled(self.c)
        here, there = self.snap(self.fao_side), self.snap(self.other)
        self.click()
        self.assertFalse(dp.isHidden())
        self.assertTrue(dp.isFloating())
        self.same(here, self.snap(self.fao_side))
        self.same(there, self.snap(self.other))

    def test_full_screen_panel_then_program(self):
        """Parcours en plein écran translucide, puis « Programme » : la fenêtre Programme en face ; Parcours rendu à
        son onglet, à sa place."""
        fao = self.dock('fao')
        self.full_screen_key(fao)
        here = self.snap(self.fao_side)
        self.assertTrue(self.c.toggle_overlay(fao))
        settled(self.c)
        self.click()
        self.assertFalse(self.w.dock_program.isHidden())
        self.assertEqual(self.c.side(self.w.dock_program), self.other, self.lay())
        self.assertFalse(self.c.toggle_overlay(fao))
        settled(self.c)
        self.assertEqual(self.c.side(fao), self.fao_side, self.lay())
        self.assertEqual(here[0], self.snap(self.fao_side)[0], self.lay())

    def test_program_full_screen_then_clicked_again(self):
        self.click()
        dp = self.w.dock_program
        self.full_screen_key(dp)
        here, there = self.snap(self.fao_side), self.snap(self.other, without=('programme',))
        self.assertTrue(self.c.toggle_overlay(dp))
        settled(self.c)
        self.click()
        self.assertTrue(self.c.overlay(dp, create=False).active)
        self.assertFalse(self.c.toggle_overlay(dp))
        settled(self.c)
        self.shown_in(self.other, self.dock('historique'))
        self.same(here, self.snap(self.fao_side))
        self.same(there, self.snap(self.other, without=('programme',)))

    def test_pile_and_group_kept(self):
        """Dimensions et Calques dans un onglet groupe (« Au-dessus de ») de la colonne du panneau FAO : le groupe
        reste tel quel, à sa place."""
        c = self.c
        dims, layers = self.dock('dims'), self.dock('layers')
        self.assertTrue(c.group_with(dims, layers, False))
        settled(c)
        g = c.group_of(dims)
        self.assertIsNotNone(g)
        here = self.snap(self.fao_side)
        self.click()
        self.shown_in(self.other)
        self.assertIs(c.group_of(dims), g)
        self.assertIs(c.group_of(layers), g)
        self.assertEqual(c.side(g), self.fao_side, self.lay())
        self.same(here, self.snap(self.fao_side))

    def grouped(self):
        """Le panneau du bouton « Programme » (la liste FAO, `fao_liste`, où loge le panneau FAO) dans un onglet groupe
        avec Calques : le groupe."""
        c = self.c
        liste, layers = self.dock('fao_liste'), self.dock('layers')
        self.assertTrue(liste.isAncestorOf(self.w.cam_panel.program_button), self.lay())
        self.assertTrue(c.group_with(liste, layers, False))
        settled(c)
        g = c.group_of(liste)
        self.assertIsNotNone(g)
        self.assertIs(c.group_of(layers), g)
        self.assertEqual(c.side(g), self.fao_side, self.lay())
        self.assertIsNone(self.w.settings.value(LAST))
        return g

    def test_from_a_panel_in_a_group(self):
        """La liste FAO (le panneau du bouton « Programme ») dans un onglet groupe avec Calques : « Programme » cliqué,
        la fenêtre Programme en face quand même (relecture : le panneau d'un groupe n'avait pas de colonne, elle
        allait dans sa colonne retenue, celle de Parcours) ; le groupe reste tel quel."""
        c = self.c
        g = self.grouped()
        self.click()
        self.shown_in(self.other)
        self.assertIs(c.group_of(self.dock('fao_liste')), g)
        self.assertIs(c.group_of(self.dock('layers')), g)
        self.assertEqual(c.side(g), self.fao_side, self.lay())

    def test_keyboard_in_a_panel_of_a_group(self):
        """Sans panneau d'origine (le bouton d'un plugin, sa commande) : le clavier dans Calques, membre d'un onglet
        groupe — la fenêtre Programme en face du groupe."""
        c = self.c
        g = self.grouped()
        layers = self.dock('layers')
        target = next((x for x in layers.findChildren(QWidget) if x.focusPolicy() & Qt.FocusPolicy.ClickFocus
                       and x.isVisibleTo(layers) and x.isEnabled()), None)
        self.assertIsNotNone(target)
        # (la fenêtre jamais active hors écran : le clavier donné par `QApplication.focusWidget`)
        with mock.patch.object(QApplication, 'focusWidget', staticmethod(lambda: target)):
            self.assertIs(QApplication.focusWidget(), target)
            self.w.show_program()
            settled(c)
        self.shown_in(self.other)
        self.assertIs(c.group_of(layers), g)
        self.assertEqual(c.side(g), self.fao_side, self.lay())

    def test_session_before_is_not_its_last_column(self):
        """Une session d'avant : la fenêtre Programme ouverte dans la colonne de Parcours (la version d'avant l'y
        avait mise, une note de retour), sans dernière colonne. Fermée, puis « Programme » cliqué : en face — sa place
        d'une session d'avant n'est pas retenue comme sa dernière colonne (relecture)."""
        from vectordrive.portable import settings
        self.click()
        self.c.move(self.w.dock_program, self.fao_side)
        settled(self.c)
        self.assertEqual(self.c.side(self.w.dock_program), self.fao_side, self.lay())
        state = self.w.saveState()
        self.w.settings.sync()
        self._close(self.w)
        st = settings()
        st.remove(LAST)                                  # (la version d'avant ne l'écrivait pas)
        st.setValue(f'{PREFIX}exil/historique', self.other)
        st.sync()
        self.make(state)
        dp = self.w.dock_program
        self.assertFalse(dp.isHidden())
        self.assertEqual(self.c.side(dp), self.fao_side, self.lay())
        dp.close()
        settled(self.c)
        self.assertFalse(self.w.settings.value(LAST), 'avant : sa place de la session d’avant retenue à la fermeture')
        self.click()
        self.shown_in(self.other)


class UserCaseMirror(UserCase):
    """L'inverse : le panneau FAO à gauche, Défaire / Refaire à droite ; la fenêtre Programme va à droite."""
    fao_side = 'gauche'


class EmptyOpposite(Base):
    """Rien de montré en face : la fenêtre Programme y fait sa colonne à elle, la place prise au dessin."""
    far = False

    def test_own_column_opposite(self):
        here = self.snap(self.fao_side)
        self.click()
        self.shown_in(self.other)
        self.assertEqual([m for m in self.w.tabifiedDockWidgets(self.w.dock_program) if not m.isHidden()], [])
        self.same(here, self.snap(self.fao_side))

    def test_hidden_opposite_column(self):
        """La colonne d'en face cachée par son bouton (Défaire / Refaire retenu avec elle) : la fenêtre Programme y
        paraît ; Défaire / Refaire reste caché, la colonne du panneau FAO telle quelle."""
        c = self.c
        hist = self.dock('historique')
        c.show_in(hist, self.other, True)
        settled(c)
        c.set_shown(self.other, False)
        settled(c)
        self.assertTrue(hist.isHidden())
        here = self.snap(self.fao_side)
        self.click()
        self.shown_in(self.other)
        self.assertTrue(hist.isHidden())
        self.same(here, self.snap(self.fao_side))


class EmptyOppositeMirror(EmptyOpposite):
    fao_side = 'gauche'


class DatronParts(Base):
    """Une machine à parties (le panneau Datron du plugin) : la même règle ; seule dans sa colonne, son texte à côté
    d'elle ; en onglet avec d'autres, le texte sous les parties (jamais une colonne de plus à côté d'eux)."""
    parts = True

    def test_tabbed_text_under_the_parts(self):
        here, there = self.snap(self.fao_side), self.snap(self.other)
        self.click()
        self.shown_in(self.other, self.dock('historique'))
        self.assertTrue(self.w.dock_program_text.isHidden(), self.lay())
        self.same(here, self.snap(self.fao_side))
        self.same(there, self.snap(self.other, without=('programme',)))

    def test_alone_with_its_text_beside(self):
        self.c.close(self.dock('historique'))
        settled(self.c)
        here = self.snap(self.fao_side)
        self.click()
        self.shown_in(self.other)
        text = self.w.dock_program_text
        self.assertFalse(text.isHidden(), self.lay())
        self.assertEqual(self.c.side(text), self.other, self.lay())
        self.same(here, self.snap(self.fao_side))


if __name__ == '__main__':
    unittest.main()
