"""Round rdatpan (demande du 05/12) : « Dans ma session, Le panneau datron se rajoute à gauche à la colonne parcours
(qui était affichée) cela agrandit la colonne gauche, mais comme je n'ai pas assez de largeur, j'étire la colonne, ça
agrandit aussi le panel parcours, que je dois à nouveau réduire pour rendre l'espace à panel Datron. Mettre panneau
datron seul (il a besoin d'espace car 2 à 3 sous colonnes) » ; « sur ce poste datron s'est greffé à f2 » ; « panneau
datron : pas de voisin : sa colonne à lui ».

Le chemin reproduit : la palette FAO (Parcours) à gauche, la fenêtre Programme d'une machine à parties rangée à gauche
(`place/programme` = gauche, comme la disposition simple du plugin de l'atelier), ouverte. Elle avait sa colonne à
elle, mais dans la zone de gauche, à côté de Parcours : Qt rétrécissait Parcours à son minimum pour lui faire sa place,
puis partageait entre eux la place gagnée en tirant le séparateur du dessin. Désormais la colonne de son côté est à
elle seule (avec son texte) : les autres panneaux passent dans l'autre colonne, à leur largeur, et reviennent quand
elle n'y est plus.

Le séparateur est tiré à la souris (`QTest`, sur la fenêtre, entre la colonne et le dessin) ; aucun menu n'est
ouvert."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdatpan.ini'))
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
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE = 'avant : Parcours (ou Dimensions) restait dans la colonne de la fenêtre Programme, rétréci à son minimum'
BEFORE_DRAG = 'avant : le séparateur du dessin tiré, Parcours (ou Dimensions) s’élargissait avec la fenêtre Programme'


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
    size = (2560, 1100)
    side = 'gauche'
    neighbour = 'fao'                                    # la palette FAO « Parcours »

    @property
    def other(self):
        return 'droite' if self.side == 'gauche' else 'gauche'

    def setUp(self):
        forget()
        self.addCleanup(forget)
        from vectordrive.portable import settings
        from vectordrive.ui.columns import F2_KEY
        st = settings()
        st.setValue(F2_KEY, 'onglet')
        st.setValue('fenetre/plein_ecran', False)
        st.setValue(f'{PREFIX}place/programme', self.side)   # rangée de ce côté (la disposition simple du plugin)
        st.setValue(f'{PREFIX}place/{self.neighbour}', self.side)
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
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.w.resize(*self.size)
        self.w.show()
        pump(12)
        self.c = self.w.columns
        self.addCleanup(self._close)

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

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def x(self, d):
        return d.mapTo(self.w, QPoint(0, 0)).x()

    def lay(self):
        w = self.w
        docks = [d for d in w.findChildren(QDockWidget) if d.parent() is w and not d.isHidden()
                 and not d.isFloating() and self.c.side(d)]
        return sorted((self.c.side(d)[0], self.x(d), d.width(), d.objectName()) for d in docks) + \
            [('dessin', w.centralWidget().width())]

    def others(self, side):
        """Les panneaux montrés de la colonne `side`, sauf la fenêtre Programme et son texte."""
        w = self.w
        return [d.objectName() for d in self.c.column(side) if not d.isHidden()
                and d not in (w.dock_program, w.dock_program_text)]

    def alone(self, side=None, msg=BEFORE):
        """La fenêtre Programme montrée, ancrée de ce côté, seule avec son texte."""
        dp = self.w.dock_program
        self.assertFalse(dp.isHidden())
        self.assertEqual(self.c.side(dp), side or self.side)
        self.assertEqual(self.others(side or self.side), [], f'{msg} — {self.lay()}')

    def show_neighbour(self):
        """Le panneau voisin montré de ce côté ; rend la tête de sa colonne (lui, ou son onglet groupe)."""
        if self.neighbour == 'fao':
            self.w.A['cam_panel'].setChecked(True)
        else:
            self.c.show_in(self.dock(self.neighbour), self.side, True)
        pump()
        return self.dock(self.neighbour)

    def open_beside(self, width=400):
        """Le voisin (Parcours…) à `width` px de ce côté, puis la fenêtre Programme ouverte (machine à parties : son
        texte à côté) : la colonne pour elle seule, le voisin dans l'autre à sa largeur."""
        w = self.w
        n = self.show_neighbour()
        self.assertEqual(self.c.side(n), self.side)
        w.cam_panel.set_post('essai_dat')
        pump()
        w.resizeDocks([n], [width], Qt.Orientation.Horizontal)
        settled(self.c)
        self.assertLessEqual(abs(n.width() - width), 2, self.lay())
        self.there = next((d.width() for d in self.c.column(self.other) if not d.isHidden() and self.c.in_front(d)),
                          None)                          # la colonne d'en face montrée : sa largeur (06/12)
        w.show_program(refresh=False)
        settled(self.c)
        dp, text = w.dock_program, w.dock_program_text
        self.assertFalse(text.isHidden())
        self.alone()
        self.assertEqual(self.c.side(n), self.other, self.lay())
        self.assertFalse(n.isHidden())
        self.assertEqual(w.settings.value(f'{PREFIX}place/{self.neighbour}'), self.side)   # sa colonne retenue
        return n, dp, text

    def kept_width(self, n, width, msg=BEFORE):
        """06/12 (rfaocol : « prendre un nouvel onglet_colonne ») : passé dans une colonne déjà montrée, `n` y a son
        onglet, à la largeur de cette colonne (inchangée) ; dans une colonne vide, sa colonne, à sa largeur."""
        want = width if self.there is None else self.there
        self.assertLessEqual(abs(n.width() - want), 3, f'{msg} — {self.lay()}')
        if self.there is not None:
            mates = [m.objectName() for m in self.w.tabifiedDockWidgets(n)]
            self.assertTrue([m for m in mates if self.c._notes().get(m) != self.side], self.lay())

    def drag(self, dx, at=None):
        """Un séparateur tiré de `dx` px à la souris ; d'office celui entre la colonne de ce côté et le dessin."""
        w = self.w
        c = w.centralWidget()
        if at is None:
            at = self.x(c) - 2 if self.side == 'gauche' else self.x(c) + c.width() + 2
        start = QPoint(at, c.mapTo(w, QPoint(0, 0)).y() + c.height() // 2)
        QTest.mouseMove(w, start)
        QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        for k in range(1, 11):
            QTest.mouseMove(w, start + QPoint(dx * k // 10, 0))
            pump(2)
        QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(dx, 0))
        settled(self.c)


class Beside(Base):
    def test_opened_alone_in_its_column(self):
        """Ouverte de son côté : le voisin (400 px) passe dans l'autre colonne à sa largeur ; la fenêtre Programme a
        sa largeur naturelle (ses sous-colonnes) quand le dessin la permet."""
        n, dp, _text = self.open_beside(400)
        self.kept_width(n, 400)
        self.assertGreaterEqual(dp.width(), min(dp.sizeHint().width(), 700) - 4, self.lay())

    def test_drawing_separator_only_widens_the_program_column(self):
        """Le séparateur du dessin tiré de 150 px puis rendu de 100 px : seule la colonne Datron (la fenêtre
        Programme et son texte) change de largeur, le voisin garde la sienne."""
        n, dp, text = self.open_beside(400)
        before = (n.width(), dp.width(), text.width())
        sign = 1 if self.side == 'gauche' else -1
        self.drag(sign * 150)
        self.assertLessEqual(abs(n.width() - before[0]), 2, f'{BEFORE_DRAG} — {self.lay()}')
        self.assertLessEqual(abs(dp.width() + text.width() - before[1] - before[2] - 150), 6, self.lay())
        self.drag(-sign * 100)
        self.assertLessEqual(abs(n.width() - before[0]), 2, f'{BEFORE_DRAG} — {self.lay()}')
        self.assertLessEqual(abs(dp.width() + text.width() - before[1] - before[2] - 50), 10, self.lay())
        self.alone()

    def test_back_home_when_closed_and_out_again_when_reopened(self):
        """Fermée : le voisin revient dans sa colonne, à sa largeur ; rouverte : il en ressort, à sa largeur."""
        n, dp, _text = self.open_beside(400)
        dp.close()
        settled(self.c)
        self.assertEqual(self.c.side(n), self.side, self.lay())
        self.assertLessEqual(abs(n.width() - 400), 3, self.lay())
        self.assertFalse(self.w.settings.value(f'{PREFIX}exil/{n.objectName()}', ''))
        self.w.show_program(refresh=False)
        settled(self.c)
        self.alone()
        self.assertEqual(self.c.side(n), self.other, self.lay())
        self.kept_width(n, 400)

    def test_back_home_when_detached(self):
        """Détachée : le voisin revient dans sa colonne ; ancrée de nouveau : il en ressort."""
        n, dp, _text = self.open_beside(400)
        self.assertTrue(self.c.toggle_floating(dp))
        settled(self.c)
        self.assertEqual(self.c.side(n), self.side, self.lay())
        self.assertFalse(self.c.toggle_floating(dp))
        settled(self.c)
        self.alone()
        self.assertEqual(self.c.side(n), self.other, self.lay())

    def test_sent_to_the_other_column(self):
        """Envoyée dans l'autre colonne : le voisin revient dans la sienne, les panneaux de l'autre colonne passent
        de ce côté ; elle y est seule."""
        n, dp, _text = self.open_beside(400)
        self.c.move(dp, self.other)
        settled(self.c)
        self.alone(self.other)
        self.assertEqual(self.c.side(n), self.side, self.lay())

    def test_put_back_beside_by_qt(self):
        """Le voisin remis à côté d'elle hors de nos fonctions (une disposition remise, reposé à la souris) : il
        repasse dans l'autre colonne au tour suivant."""
        n, dp, _text = self.open_beside(400)
        from vectordrive.ui.columns import AREAS
        self.w.addDockWidget(AREAS[self.side], n, Qt.Orientation.Horizontal)
        settled(self.c)
        self.alone()
        self.assertEqual(self.c.side(n), self.other, self.lay())

    def test_neighbour_shown_again_in_its_column(self):
        """Le voisin masqué puis montré dans sa colonne (l'œil de la fenêtre de la colonne) : il va dans l'autre."""
        n, dp, _text = self.open_beside(400)
        self.c.close(n)
        settled(self.c)
        self.assertTrue(n.isHidden())
        self.c.show_in(n, self.side, True)
        settled(self.c)
        self.assertFalse(n.isHidden())
        self.alone()
        self.assertEqual(self.c.side(n), self.other, self.lay())

    def test_machine_changed(self):
        """Une autre machine puis de nouveau celle à parties : la fenêtre Programme montrée est toujours seule de
        son côté ; cachée, le voisin est chez lui."""
        n, dp, _text = self.open_beside(400)
        for name in ('iso', 'essai_dat'):
            self.w.cam_panel.set_post(name)
            settled(self.c)
            if dp.isHidden() or dp.isFloating():
                self.assertEqual(self.c.side(n), self.side, (name, self.lay()))
            else:
                self.alone(msg=name)


class BesideRight(Beside):
    """Le miroir : la fenêtre Programme rangée à droite, à côté de Calques."""
    side = 'droite'
    neighbour = 'layers'


class BesideDims(Beside):
    """Sur un autre poste (« sur ce poste datron s'est greffé à f2 ») : Dimensions montré par F2, puis la fenêtre
    Programme ouverte de son côté — la même règle pour tout voisin."""
    side = 'droite'
    neighbour = 'dims'

    def show_neighbour(self):
        self.w.f2()                                      # rien de sélectionné ni en cours : les dimensions
        pump()
        dims = self.dock('dims')
        self.assertFalse(dims.isHidden())
        return dims

    def test_f2_after_the_program(self):
        """La fenêtre Programme ouverte d'abord, puis F2 : Dimensions dans l'autre colonne ; le séparateur du dessin
        tiré : seule la colonne Datron s'élargit."""
        w = self.w
        w.cam_panel.set_post('essai_dat')
        pump()
        w.show_program(refresh=False)
        settled(self.c)
        dp, text = w.dock_program, w.dock_program_text
        self.alone()
        dims = self.show_neighbour()
        settled(self.c)
        self.alone()
        self.assertEqual(self.c.side(dims), self.other, self.lay())
        wide, prog = dims.width(), dp.width() + text.width()
        self.drag(-150)
        self.assertLessEqual(abs(dims.width() - wide), 2, f'{BEFORE_DRAG} — {self.lay()}')
        self.assertGreaterEqual(dp.width() + text.width(), prog + 144, self.lay())


class BesideGroup(Beside):
    """Dimensions dans un onglet groupe avec Calques (03/12) : le groupe passe dans l'autre colonne tel quel, à sa
    largeur ; ses panneaux y restent."""
    side = 'droite'
    neighbour = 'dims'

    def show_neighbour(self):
        self.w.f2()
        pump()
        dims, layers = self.dock('dims'), self.dock('layers')
        self.c.show_in(layers, self.side, True)
        pump()
        self.assertTrue(self.c.group_with(dims, layers, True))
        pump()
        g = self.c.group_of(dims)
        self.assertIsNotNone(g)
        self.addCleanup(lambda: self.assertIs(self.c.group_of(dims), g))
        return g


class Moved(Base):
    """Le voisin (Parcours) passé dans l'autre colonne y prend son onglet dans le groupe de ses panneaux (06/12 ;
    avant : jamais) ; il revient chez lui à la fermeture de la fenêtre Programme, sa colonne retenue (`place/`)
    inchangée."""

    def apart(self, n):
        """`n` dans l'autre colonne, hors des onglets groupes de ses panneaux ; dans son groupe d'onglets si elle en a
        un (06/12)."""
        self.assertFalse(n.isHidden())
        self.assertEqual(self.c.side(n), self.other, self.lay())
        self.assertIsNone(self.c.group_of(n), self.lay())
        mates = [m.objectName() for m in self.w.tabifiedDockWidgets(n)]
        natives = [m for m in mates if self.c._notes().get(m) != self.side]
        self.assertEqual(bool(natives), self.there is not None, self.lay())

    def home(self, n, dp):
        dp.close()
        settled(self.c)
        self.assertEqual(self.c.side(n), self.side, self.lay())
        self.assertNotIn(n.objectName(), self.c._notes())
        self.assertFalse(self.w.settings.value(f'{PREFIX}exil/{n.objectName()}', ''))
        self.assertEqual(self.w.settings.value(f'{PREFIX}place/{n.objectName()}'), self.side)

    def test_cad_then_fao_then_closed(self):
        """Onglet CAD puis onglet FAO (les panneaux FAO rangés puis rétablis) : Parcours reste à part dans l'autre
        colonne, puis revient chez lui."""
        self.w.settings.setValue('fao/panneaux_onglet', True)
        n, dp, _text = self.open_beside(400)
        for kind in ('cad', 'fao'):
            self.c.tab_clicked(kind)
            settled(self.c)
        self.apart(n)
        self.home(n, dp)

    def test_other_column_hidden_then_shown_then_closed(self):
        """L'autre colonne cachée puis remontrée par son bouton : Parcours n'entre pas dans ses onglets, puis revient
        chez lui."""
        n, dp, _text = self.open_beside(400)
        self.c.set_shown(self.other, False)
        settled(self.c)
        self.assertTrue(n.isHidden())
        self.c.set_shown(self.other, True)
        settled(self.c)
        self.apart(n)
        self.home(n, dp)

    def test_full_screen_of_the_moved_panel(self):
        """Le plein écran translucide de Parcours (flottant le temps du plein écran) : sa note gardée ; revenu, il
        est toujours dans l'autre colonne et revient chez lui à la fermeture."""
        n, dp, _text = self.open_beside(400)
        self.assertTrue(self.c.toggle_overlay(n))
        settled(self.c)
        self.assertEqual(self.c._notes().get(n.objectName()), self.side)
        self.assertFalse(self.c.toggle_overlay(n))
        settled(self.c)
        self.apart(n)
        self.home(n, dp)

    def test_note_of_another_window_left(self):
        """Une note écrite par une autre fenêtre (un autre processus, les mêmes réglages) : jamais effacée ici."""
        key = f'{PREFIX}exil/layers'
        self.w.settings.setValue(key, self.other)
        n, dp, _text = self.open_beside(400)
        self.home(n, dp)
        self.assertEqual(self.w.settings.value(key), self.other)

    def test_old_note_not_taken_back_later(self):
        """Une note restée d'une session d'avant, Parcours chez lui puis rangé « Seul à droite » par l'utilisateur :
        la fenêtre réduite puis rendue (un `settle_all` de plus) ne la reprend pas — Parcours reste où il l'a mis."""
        n = self.show_neighbour()
        self.assertEqual(self.c.side(n), self.side)
        for d in self.c.column(self.other):              # seul de ce côté : sa colonne à lui
            if not d.isHidden() and d is not n:
                self.c.close(d)
        self.w.settings.setValue(f'{PREFIX}exil/{n.objectName()}', self.side)
        self.c.set_alone(n, self.other)                  # « Seul à droite »
        settled(self.c)
        self.assertEqual(self.c.side(n), self.other)
        self.assertEqual(self.others(self.other), [n.objectName()], self.lay())
        self.w.showMinimized()
        pump()
        self.w.showNormal()
        pump()
        self.c.settle_all()
        settled(self.c)
        self.assertEqual(self.c.side(n), self.other, self.lay())
        self.assertNotIn(n.objectName(), self.c._notes())

    def restart(self, hidden):
        """La fenêtre relancée avec la disposition de la session (`hidden` : la fenêtre Programme cachée avant)."""
        n, dp, _text = self.open_beside(400)
        if hidden:
            self.c._quiet(dp.hide)                       # (une session quittée ainsi : sans le regard)
            pump()
        state = self.w.saveState()
        self.w.settings.sync()
        self._close()
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.restoreState(state)
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.w.resize(*self.size)
        self.w.show()
        self.c = self.w.columns
        settled(self.c)
        return self.dock(self.neighbour), self.w.dock_program

    def test_restart_program_shown(self):
        n, dp = self.restart(False)
        self.alone()
        self.apart(n)
        self.home(n, dp)

    def test_restart_program_hidden(self):
        n, dp = self.restart(True)
        self.assertTrue(dp.isHidden())
        self.assertEqual(self.c.side(n), self.side, self.lay())
        self.assertFalse(self.w.settings.value(f'{PREFIX}exil/{n.objectName()}', ''))


class MovedRight(Base):
    """Calques passé à gauche pour la fenêtre Programme rangée à droite, puis fermé là-bas."""
    side = 'droite'
    neighbour = 'layers'

    def test_closed_over_there_then_shown_again(self):
        """Fermé dans l'autre colonne, celle-ci rangée entre-temps (`settle` : les cachés mis dans son groupe
        d'onglets) : Calques n'y est pas mis ; la fenêtre Programme fermée puis Calques remontré où il est (le menu de
        Qt), il revient chez lui."""
        n, dp, _text = self.open_beside(400)
        self.c.close(n)
        settled(self.c)
        self.assertTrue(n.isHidden())
        from vectordrive.ui.columns import AREAS
        w, area = self.w, AREAS[self.other]
        hist = self.dock('historique')                   # un panneau de là-bas posé au-dessus de ceux passés là :
        moved = [b for b in self.c.blocks(self.other)]   # la colonne à ranger, son groupe d'onglets (Historique)

        def lay_out():
            for b in moved:
                for d in b:
                    w.removeDockWidget(d)
            w.addDockWidget(area, hist, Qt.Orientation.Vertical)
            hist.show()
            for b in moved:
                w.addDockWidget(area, b[0], Qt.Orientation.Vertical)
                for d in b[1:]:
                    w.tabifyDockWidget(b[0], d)
                for d in b:
                    d.show()
        self.c._quiet(lay_out)
        pump()
        self.assertTrue(self.c.settle(self.other), self.lay())
        settled(self.c)
        dp.close()
        settled(self.c)
        n.show()
        settled(self.c)
        self.assertFalse(n.isHidden())
        self.assertEqual(self.c.side(n), self.side, self.lay())


class Narrow(Base):
    """Une fenêtre de 1920 px : la fenêtre Programme seule de son côté, le dessin garde sa place minimale."""
    size = (1920, 1000)

    def test_alone_and_drawing_kept(self):
        from vectordrive.ui.columns import DATRON_DRAWING_MIN
        n, dp, _text = self.open_beside(350)
        self.assertGreaterEqual(self.w.centralWidget().width(), DATRON_DRAWING_MIN - 2, self.lay())
        self.assertGreater(dp.width(), dp.minimumSizeHint().width() - 1, self.lay())


if __name__ == '__main__':
    unittest.main()
