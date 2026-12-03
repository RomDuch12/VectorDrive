"""Round rcol9 (relecture du round 1277, onglets groupes) :
1. un panneau mis devant sur toute la hauteur (les opérations à l'ouverture de la FAO, le panneau de la machine
   choisie) ne sort plus Dimensions de son onglet groupe (il restait flottant par-dessus le dessin) ;
2. un groupe dont tous les panneaux sont rangés par nos fonctions (l'onglet CAD) est caché avec eux — plus d'onglet
   vide — et revient avec eux ;
3. fermer la FAO, changer de machine, l'onglet CAD : les panneaux cachés ainsi restent dans leur groupe (seuls la croix,
   « Masquer », l'œil, la commande du panneau déclenchée par l'utilisateur l'en sortent) ;
4. le groupe remontré ne montre pas un panneau qui doit rester caché (la FAO fermée, le panneau d'une autre machine) ;
5. l'ordre retenu des onglets (`ordre`) ne grandit plus à chaque lancement, et oublie un groupe défait ;
6. le menu « Groupes » refait à chaque ouverture ne garde pas ses anciens sous-menus ;
7. la fenêtre Programme reste seule dans sa colonne quand l'utilisateur montre d'autres panneaux, qu'un panneau de
   machine apparaît, qu'un onglet groupe revient.

Les menus ne sont jamais ouverts (`QMenu.exec`) : leurs actions, prises dans le menu construit, sont déclenchées."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol9.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from vectordrive import plugins  # noqa: E402
from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)

pump = r1204.pump
NONE = Qt.DockWidgetArea.NoDockWidgetArea
BEFORE_DIMS = 'avant : Dimensions arraché à son onglet groupe, flottant par-dessus le dessin (`dock_full_height`)'
BEFORE_EMPTY = 'avant : l’onglet groupe restait montré, vide, ses panneaux rangés par l’onglet CAD'
BEFORE_KEPT = 'avant : le groupe défait et oublié quand la FAO se ferme ou que la machine change'
BEFORE_GATED = 'avant : le groupe remontré montrait un panneau qui doit rester caché'
BEFORE_ORDER = 'avant : l’ordre retenu des onglets grandissait à chaque lancement'
BEFORE_MENUS = 'avant : les sous-menus de « Groupes » s’accumulaient'
BEFORE_PROG = 'avant : la fenêtre Programme partageait sa colonne'


def sub(m, name):
    """Le sous-menu `name` (son objectName) de `m`."""
    return next(a.menu() for a in m.actions() if a.menu() is not None and a.menu().objectName() == name)


def act(m, text):
    return next(a for a in m.actions() if a.text() == text or a.objectName() == text)


class Base(r1204.Base):
    size = (1600, 900)
    extra = False                                        # un panneau ancré de la machine d'essai (pas une partie)

    def setUp(self):
        if self.extra:
            r = plugins.REGISTRY
            saved = list(r.panels)
            self.addCleanup(lambda: setattr(r, 'panels', saved))
            api = plugins.Api(r, plugins.PluginInfo('essai_rcol9', 'essai_rcol9'))
            api.add_panel('essai_dock', 'ESSAI — Panneau machine', r1204.part('machine'), posts=('essai_col',),
                          area='droite')
        super().setUp()
        self.w.settings.setValue('fao/panneaux_onglet', True)

    def names(self, g):
        return [m.objectName() for m in self.c.members(g)]

    def group_of(self, name):
        g = self.c.group_of(self.dock(name))
        self.assertIsNotNone(g, f'{name} : dans aucun groupe — {BEFORE_KEPT}')
        return g

    def intact(self, why):
        """Chaque panneau de chaque groupe dans le partage de son groupe : ni flottant, ni rendu à la fenêtre."""
        pump()
        for g in self.c.groups():
            for m in self.c.members(g):
                self.assertIs(m.parentWidget(), g.widget(), f'{m.objectName()} — {why}')
                self.assertFalse(m.isFloating(), f'{m.objectName()} — {why}')
                self.assertEqual(self.w.dockWidgetArea(m), NONE, f'{m.objectName()} — {why}')
                for d in self.c.docks():
                    if d.parentWidget() is self.w:
                        self.assertNotIn(m, self.w.tabifiedDockWidgets(d), f'{m.objectName()} — {why}')

    def machine(self, key):
        self.w.cam_panel.set_post(key)
        pump()


class Dimensions(Base):

    def test_operations_opened_leave_dimensions_in_its_group(self):
        """Dimensions avec Calques, la palette avec les opérations, la FAO fermée au lancement puis ouverte :
        Dimensions reste dans son groupe (avant : arraché, flottant)."""
        self.fao(True)
        c = self.c
        self.assertTrue(c.group_with(self.dock('dims'), self.dock('layers'), below=False))
        self.assertTrue(c.group_with(self.dock('fao_liste'), self.dock('fao'), below=True))
        pump()
        self.fao(False)
        self.restart()
        self.fao(True)
        self.intact(BEFORE_DIMS)
        self.assertEqual(self.names(self.group_of('dims')), ['dims', 'layers'])
        self.assertEqual(self.names(self.group_of('fao_liste')), ['fao', 'fao_liste'])
        self.assertTrue(self.dock('dims').isVisible() and self.dock('fao_liste').isVisible())

    def test_dock_full_height_of_a_grouped_panel(self):
        """`dock_full_height` d'un panneau groupé, Dimensions groupé aussi : rien n'est arraché."""
        c = self.c
        c.group_with(self.dock('dims'), self.dock('layers'), below=False)
        c.group_with(self.dock('historique'), self.dock('symbols'), below=True)
        pump()
        for n in ('historique', 'symbols'):
            self.w.dock_full_height(self.dock(n))
            self.intact(BEFORE_DIMS)
            self.assertEqual(self.names(self.group_of('dims')), ['dims', 'layers'], BEFORE_DIMS)
            self.assertEqual(self.names(self.group_of('historique')), ['symbols', 'historique'], BEFORE_DIMS)
            self.assertTrue(self.dock('dims').isVisible(), BEFORE_DIMS)


class Machine(Base):
    plugin = True
    extra = True

    def test_machine_change_keeps_the_group(self):
        """Le panneau de la machine d'essai sous la Bibliothèque, Dimensions avec Calques ; une autre machine : il est
        caché, toujours dans son groupe (retenu) ; de retour : montré dans son groupe, Dimensions dans le sien."""
        c = self.c
        self.machine('essai_col')
        pd = self.dock('plugin_essai_dock')
        self.assertFalse(pd.isHidden())
        self.assertTrue(c.group_with(pd, self.dock('symbols'), below=True))
        c.group_with(self.dock('dims'), self.dock('layers'), below=False)
        pump()
        g = self.group_of('plugin_essai_dock')
        self.machine('gcode')
        self.assertTrue(pd.isHidden())
        self.assertIs(c.group_of(pd), g, BEFORE_KEPT)
        self.assertEqual(self.key(f'groupes/{g.objectName()}'), 'symbols,plugin_essai_dock', BEFORE_KEPT)
        self.assertFalse(g.isHidden())                                    # la Bibliothèque y est montrée
        self.machine('essai_col')
        self.assertIs(c.group_of(pd), g)
        self.assertTrue(pd.isVisible())
        self.intact(BEFORE_DIMS)
        self.assertEqual(self.names(self.group_of('dims')), ['dims', 'layers'])

    def test_group_shown_again_keeps_the_other_machine_panel_hidden(self):
        c = self.c
        self.machine('essai_col')
        pd = self.dock('plugin_essai_dock')
        c.group_with(pd, self.dock('symbols'), below=True)
        pump()
        g = self.group_of('symbols')
        self.machine('gcode')
        c.close(g)                                                         # le groupe masqué par l'utilisateur
        pump()
        self.assertTrue(g.isHidden())
        c.show_in(g, 'droite', True)                                       # remontré (l'œil de sa colonne)
        pump()
        self.assertFalse(g.isHidden())
        self.assertTrue(self.dock('symbols').isVisible())
        self.assertTrue(pd.isHidden(), BEFORE_GATED)
        self.assertFalse(pd.toggleViewAction().isChecked(), BEFORE_GATED)
        self.assertIs(c.group_of(pd), g)


class Fao(Base):

    def test_closing_the_fao_keeps_a_mixed_group(self):
        """Les opérations sous Calques ; la FAO fermée (le menu Affichage) : les opérations cachées restent dans le
        groupe, Calques montré ; rouverte : les opérations de retour dans le groupe."""
        self.fao(True)
        c = self.c
        self.assertTrue(c.group_with(self.dock('fao_liste'), self.dock('layers'), below=True))
        pump()
        g = self.group_of('fao_liste')
        self.w.A['cam_panel'].trigger()                                    # fermée par l'utilisateur
        pump()
        self.assertFalse(self.w.A['cam_panel'].isChecked())
        self.assertTrue(self.dock('fao_liste').isHidden())
        self.assertIs(c.group_of(self.dock('fao_liste')), g, BEFORE_KEPT)
        self.assertEqual(self.key(f'groupes/{g.objectName()}'), 'layers,fao_liste', BEFORE_KEPT)
        self.assertFalse(g.isHidden())
        self.w.A['cam_panel'].trigger()
        pump()
        self.assertIs(c.group_of(self.dock('fao_liste')), g)
        self.assertTrue(self.dock('fao_liste').isVisible())
        self.intact(BEFORE_KEPT)

    def test_closing_the_fao_hides_a_fao_group_then_brings_it_back(self):
        """La palette et les opérations groupées : la FAO fermée, l'onglet groupe caché (pas vide), retenu ; rouverte :
        de retour, les deux montrés."""
        self.fao(True)
        c = self.c
        c.group_with(self.dock('fao_liste'), self.dock('fao'), below=True)
        pump()
        g = self.group_of('fao')
        self.fao(False)
        self.assertTrue(g.isHidden(), BEFORE_EMPTY)
        self.assertEqual(self.names(g), ['fao', 'fao_liste'], BEFORE_KEPT)
        self.fao(True)
        self.assertFalse(g.isHidden())
        self.assertTrue(self.dock('fao').isVisible() and self.dock('fao_liste').isVisible())

    def test_group_shown_again_fao_closed(self):
        """Les opérations sous Calques, la FAO fermée, le groupe masqué puis remontré par la commande de Calques : les
        opérations restent cachées (la FAO fermée)."""
        self.fao(True)
        c = self.c
        c.group_with(self.dock('fao_liste'), self.dock('layers'), below=True)
        pump()
        g = self.group_of('layers')
        self.fao(False)
        c.close(g)
        pump()
        self.dock('layers').toggleViewAction().trigger()
        pump()
        self.assertFalse(g.isHidden())
        self.assertTrue(self.dock('layers').isVisible())
        self.assertTrue(self.dock('fao_liste').isHidden(), BEFORE_GATED)
        self.assertIs(c.group_of(self.dock('fao_liste')), g)

    def test_cad_tab_hides_the_group_then_fao_tab_brings_it_back(self):
        """La palette et les opérations groupées ; l'onglet CAD les range : l'onglet groupe caché avec eux (avant :
        montré vide) ; l'onglet FAO : de retour, devant, les deux montrés."""
        self.fao(True)
        c = self.c
        c.group_with(self.dock('fao_liste'), self.dock('fao'), below=True)
        pump()
        g = self.group_of('fao')
        c.tab_clicked('cad')
        pump()
        self.assertTrue(self.dock('fao').isHidden() and self.dock('fao_liste').isHidden())
        self.assertTrue(g.isHidden(), BEFORE_EMPTY)
        self.assertEqual(self.names(g), ['fao', 'fao_liste'], BEFORE_KEPT)
        c.tab_clicked('fao')
        pump()
        self.assertFalse(g.isHidden())
        self.assertTrue(c.in_front(g))
        self.assertTrue(self.dock('fao').isVisible() and self.dock('fao_liste').isVisible())

    def test_cad_tab_mixed_group_keeps_its_other_panel(self):
        self.fao(True)
        c = self.c
        c.group_with(self.dock('fao_liste'), self.dock('layers'), below=True)
        pump()
        g = self.group_of('layers')
        c.tab_clicked('cad')
        pump()
        self.assertIs(c.group_of(self.dock('fao_liste')), g, BEFORE_KEPT)
        self.assertFalse(g.isHidden())
        c.tab_clicked('fao')
        pump()
        self.assertTrue(self.dock('fao_liste').isVisible())
        self.assertIs(c.group_of(self.dock('fao_liste')), g)


class UserHide(Base):

    def test_command_of_a_grouped_panel_takes_it_out(self):
        """La commande d'un panneau groupé déclenchée par l'utilisateur (le menu Affichage) : il sort du groupe,
        masqué ; les deux autres restent ensemble ; remontré : son onglet à lui."""
        c = self.c
        c.group_with(self.dock('symbols'), self.dock('layers'), True)
        c.group_with(self.dock('dims'), self.dock('symbols'), True)
        pump()
        g = self.group_of('dims')
        self.dock('dims').toggleViewAction().trigger()
        pump()
        self.assertTrue(self.dock('dims').isHidden())
        self.assertIsNone(c.group_of(self.dock('dims')))
        self.assertEqual(self.names(g), ['layers', 'symbols'])
        self.dock('dims').toggleViewAction().trigger()
        pump()
        self.assertEqual(c.state(self.dock('dims')), ('droite', None))
        self.dock('symbols').toggleViewAction().trigger()                  # le groupe de deux : défait
        pump()
        self.assertEqual(c.groups(), [])
        self.assertEqual(c.state(self.dock('layers')), ('droite', None))

    def test_stack_by_the_menu_becomes_a_group_tab(self):
        """Une pile retenue d'avant (Historique sous Calques, `split_with`) ; « Au-dessous de › Bibliothèque » pris dans
        le menu construit d'Historique : il quitte la pile pour un onglet groupe, Calques reprend son onglet."""
        from vectordrive.ui.columns import full_title
        c = self.c
        self.show_in('droite', 'historique')
        self.assertTrue(c.split_with(self.dock('historique'), self.dock('layers'), below=True))
        pump()
        self.assertEqual(self.key('partage/historique'), 'layers|dessous')
        m = c.menu(self.dock('historique'), table=False)
        self.addCleanup(m.deleteLater)
        act(sub(m, 'au_dessous_de'), full_title(self.dock('symbols'))).trigger()
        pump()
        g = self.group_of('historique')
        self.assertEqual(self.names(g), ['symbols', 'historique'])
        self.assertIsNone(self.key('partage/historique'))
        self.assertEqual(c.state(self.dock('layers')), ('droite', None))
        self.assertEqual(len(c.blocks('droite')), 1)


class Order(Base):

    def test_order_stable_over_restarts_and_forgets_an_undone_group(self):
        c = self.c
        c.set_order([d.objectName() for d in c.ordered('droite') if not c.is_group(d)])
        c.group_with(self.dock('symbols'), self.dock('layers'), True)
        pump()
        g = self.group_of('symbols').objectName()
        first = c.order()
        self.assertEqual(first.count(g), 1)
        self.restart()
        self.assertEqual(self.c.order(), first, BEFORE_ORDER)
        self.restart()
        self.assertEqual(self.c.order(), first, BEFORE_ORDER)
        self.c.ungroup(self.group_of('symbols'))
        pump()
        self.assertNotIn(g, self.c.order(), BEFORE_ORDER)
        self.assertEqual(len(self.c.order()), len(set(self.c.order())))

    def test_groups_menu_does_not_pile_up(self):
        c = self.c
        c.group_with(self.dock('symbols'), self.dock('layers'), True)
        pump()
        p = c.show_panel('droite')
        m = p.groups_menu

        def count():
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            return len(m.findChildren(QMenu, options=Qt.FindChildOption.FindDirectChildrenOnly))
        for _ in range(3):
            c.fill_groups_menu(m, 'droite')
        n = count()
        for _ in range(3):
            c.fill_groups_menu(m, 'droite')
        self.assertEqual(count(), n, BEFORE_MENUS)
        self.assertEqual(n, len([a for a in m.actions() if a.menu() is not None]), BEFORE_MENUS)


class Program(Base):
    """La fenêtre Programme d'une machine à parties (comme Datron), ouverte à droite."""
    plugin = True
    extra = True
    size = (2700, 1000)
    datron = r1204.DatronColumn.datron
    own_column = r1204.DatronColumn.own_column

    def test_user_shows_other_panels(self):
        """L'utilisateur montre l'Assistant puis Historique (leur commande) : chacun son onglet dans la colonne d'à
        côté, la fenêtre Programme seule."""
        self.datron('droite')
        for n in ('assistant', 'historique'):
            d = self.dock(n)
            if d.isHidden():
                d.toggleViewAction().trigger()
                pump()
            self.own_column('droite', f'{n} — {BEFORE_PROG}')

    def test_machine_panel_appears(self):
        """Une autre machine puis de retour : le panneau de la machine (créé en onglet avec Calques) revient à côté,
        jamais avec la fenêtre Programme."""
        self.datron('droite')
        self.machine('gcode')
        self.w.show_program(refresh=False)
        pump()
        self.machine('essai_col')
        self.assertFalse(self.dock('plugin_essai_dock').isHidden())
        self.own_column('droite', BEFORE_PROG)

    def test_group_comes_back_beside_the_program(self):
        """Les opérations et le panneau de la machine groupés, tous deux cachés (la FAO fermée, une autre machine),
        lancement suivant : le groupe revient avec la machine, puis la FAO ouverte — la fenêtre Programme reste seule
        dans sa colonne, le groupe à côté."""
        c = self.c
        self.fao(True)
        self.machine('essai_col')
        self.assertTrue(c.group_with(self.dock('fao_liste'), self.dock('plugin_essai_dock'), below=True))
        pump()
        self.fao(False)
        self.machine('gcode')
        self.restart()
        g = self.group_of('fao_liste')
        self.assertTrue(g.isHidden(), BEFORE_EMPTY)
        self.datron('droite')
        self.assertFalse(g.isHidden())
        self.own_column('droite', BEFORE_PROG)
        self.fao(True)
        self.own_column('droite', BEFORE_PROG)
        self.assertTrue(self.dock('fao_liste').isVisible())
        self.intact(BEFORE_KEPT)


if __name__ == '__main__':
    unittest.main()
