"""Round rcol8 (demande du 03/12) : « Au-dessus de › X » / « Au-dessous de › X » font un ONGLET GROUPE — le panneau
choisi et X empilés dans un seul onglet, à la place de celui de X ; les autres onglets de la colonne restent tels
quels. Le bouton « Groupes » de la fenêtre d'une colonne (clic droit sur son bouton) crée un groupe, y ajoute ou en
retire un panneau, le défait. Un panneau du groupe masqué en sort ; le groupe réduit à un panneau est défait ; retenu
d'un lancement à l'autre. La fenêtre Programme n'entre jamais dans un groupe, et laissée par nos fonctions dans une
colonne partagée, elle reprend sa colonne à elle (depuis le 07/12 : elle y garde son onglet, jamais dans une pile).

Les menus ne sont jamais ouverts (`QMenu.exec`) : leurs actions sont déclenchées."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol8.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QMenu, QTabBar  # noqa: E402

from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)

pump = r1204.pump
PREFIX = r1204.PREFIX
BEFORE = 'avant : « Au-dessus de / Au-dessous de » faisait une pile au-dessus du groupe d’onglets (pas d’onglet groupe)'
BEFORE_MENU = 'avant : pas de « Groupes » dans la fenêtre de la colonne'
BEFORE_PROG = 'avant : la fenêtre Programme laissée en onglet ou dans la pile d’une autre colonne'


def sub(m, name):
    """Le sous-menu `name` (son objectName) de `m`."""
    return next(a.menu() for a in m.actions() if a.menu() is not None and a.menu().objectName() == name)


def act(m, text):
    return next(a for a in m.actions() if a.text() == text or a.objectName() == text)


class Base(r1204.Base):
    size = (1600, 900)

    def tabs(self, side='droite'):
        """Les noms des onglets montrés de chaque barre de la colonne `side`."""
        out = []
        for bar in self.w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
            ds = [self.c.dock_at(bar, i) for i in range(bar.count())]
            names = [d.objectName() for d in ds if d is not None and not d.isHidden() and self.c.side(d) == side]
            if names:
                out.append(names)
        return out

    def pick(self, name, menu, target):
        """L'entrée `target` du sous-menu `menu` (« au_dessus_de », « au_dessous_de ») du menu de `name` déclenchée
        (le menu jamais ouvert)."""
        from vectordrive.ui.columns import full_title
        m = self.c.menu(self.dock(name), table=False)
        self.addCleanup(m.deleteLater)
        act(sub(m, menu), full_title(self.dock(target))).trigger()
        pump()

    def group(self):
        gs = self.c.groups()
        self.assertEqual(len(gs), 1, BEFORE)
        return gs[0]

    def names(self, g):
        return [m.objectName() for m in self.c.members(g)]

    def y(self, d):
        return d.mapTo(self.w, QPoint(0, 0)).y()


class GroupTab(Base):

    def test_below_by_the_menu_one_group_tab_others_untouched(self):
        """« Bibliothèque au-dessous de Calques » : un onglet groupe à la place de celui de Calques, Calques au-dessus
        de la Bibliothèque dans ce même onglet ; Dimensions garde son onglet ; un seul groupe d'onglets dans la
        colonne ; retenu, sans pile (`partage/`)."""
        before = self.tabs()
        self.assertEqual(len(before), 1)
        self.pick('symbols', 'au_dessous_de', 'layers')
        g = self.group()
        layers, symbols = self.dock('layers'), self.dock('symbols')
        self.assertEqual(self.names(g), ['layers', 'symbols'])
        self.assertEqual(self.c.state(symbols), ('groupe', g))
        self.assertEqual(self.c.state(layers), ('groupe', g))
        blocks = [[m.objectName() for m in b] for b in self.c.blocks('droite')]
        self.assertEqual(len(blocks), 1, f'{BEFORE} — {blocks}')           # un seul bloc : le groupe d'onglets
        want = [n if n != 'layers' else g.objectName() for n in before[0] if n != 'symbols']
        self.assertEqual(self.tabs(), [want], BEFORE)                      # l'onglet de Calques, les autres tels quels
        self.assertTrue(self.c.in_front(g))
        self.assertTrue(layers.isVisible() and symbols.isVisible())
        self.assertLess(self.y(layers), self.y(symbols))
        self.assertEqual(self.key(f'groupes/{g.objectName()}'), 'layers,symbols')
        self.assertIsNone(self.key('partage/symbols'))
        self.assertEqual(self.c.state(self.dock('dims')), ('droite', None))
        m = self.c.menu(symbols, table=False)                               # son menu dit où il est
        self.addCleanup(m.deleteLater)
        from vectordrive.ui.columns import full_title
        self.assertTrue(act(sub(m, 'au_dessous_de'), full_title(layers)).isChecked())

    def test_above_a_panel_already_grouped(self):
        """« Dimensions au-dessus de la Bibliothèque », déjà groupée avec Calques : Dimensions entre dans ce groupe,
        juste au-dessus d'elle (pas un second groupe)."""
        self.c.group_with(self.dock('symbols'), self.dock('layers'), True)
        pump()
        self.pick('dims', 'au_dessus_de', 'symbols')
        g = self.group()
        self.assertEqual(self.names(g), ['layers', 'dims', 'symbols'])
        self.assertIn('Dimensions', g.property('vd_titre'))
        self.pick('symbols', 'au_dessus_de', 'layers')                    # dans le groupe : changé de place
        self.assertEqual(self.names(self.group()), ['symbols', 'layers', 'dims'])

    def test_masked_member_leaves_then_the_group_is_undone(self):
        """Un panneau du groupe masqué en sort ; le groupe réduit à un panneau est défait : Calques reprend son
        onglet dans le groupe d'onglets de la colonne, le groupe oublié."""
        self.c.group_with(self.dock('symbols'), self.dock('layers'), True)
        pump()
        name = self.group().objectName()
        self.c.close(self.dock('symbols'))
        pump()
        self.assertTrue(self.dock('symbols').isHidden())
        self.assertEqual(self.c.groups(), [])
        self.assertIsNone(self.key(f'groupes/{name}'))
        self.assertEqual(self.c.state(self.dock('layers')), ('droite', None))
        self.assertIn('layers', self.tabs()[0])
        self.dock('symbols').toggleViewAction().trigger()                   # remontré : son onglet
        pump()
        self.assertEqual(self.c.state(self.dock('symbols')), ('droite', None))

    def test_hidden_group_hides_its_panels_and_comes_back(self):
        """Le groupe masqué : ses panneaux masqués avec lui (leur commande le dit) ; la commande de l'un d'eux remontre
        le groupe."""
        self.c.group_with(self.dock('symbols'), self.dock('layers'), True)
        pump()
        g = self.group()
        self.c.close(g)
        pump()
        layers = self.dock('layers')
        self.assertTrue(layers.isHidden())
        self.assertFalse(layers.toggleViewAction().isChecked())
        self.assertEqual(self.c.state(layers), ('masque', None))
        layers.toggleViewAction().trigger()
        pump()
        self.assertFalse(g.isHidden())
        self.assertEqual(self.c.state(layers), ('groupe', g))
        self.assertEqual(self.names(g), ['layers', 'symbols'])

    def test_kept_at_the_next_start(self):
        self.c.group_with(self.dock('symbols'), self.dock('layers'), True)
        pump()
        self.restart()
        g = self.group()
        self.assertEqual(self.names(g), ['layers', 'symbols'])
        self.assertEqual(self.c.side(g), 'droite')
        self.assertEqual(self.c.state(self.dock('symbols')), ('groupe', g))

    def test_leave_and_undo_from_the_panel_menu(self):
        """« Sortir du groupe » (son onglet à côté du groupe), « Défaire le groupe » (chacun son onglet)."""
        self.c.group_with(self.dock('symbols'), self.dock('layers'), True)
        self.c.group_with(self.dock('dims'), self.dock('symbols'), True)
        pump()
        m = self.c.menu(self.dock('dims'), table=False)
        self.addCleanup(m.deleteLater)
        act(m, 'sortir_du_groupe').trigger()
        pump()
        self.assertEqual(self.names(self.group()), ['layers', 'symbols'])
        self.assertEqual(self.c.state(self.dock('dims')), ('droite', None))
        m = self.c.menu(self.group(), table=False)                         # le menu de l'onglet groupe
        self.addCleanup(m.deleteLater)
        self.assertFalse(sub(m, 'au_dessus_de').menuAction().isEnabled())  # pas de groupe dans un groupe
        act(m, 'defaire_groupe').trigger()
        pump()
        self.assertEqual(self.c.groups(), [])
        self.assertEqual(len(self.c.blocks('droite')), 1)
        self.assertEqual(set(self.tabs()[0]), {'dims', 'layers', 'symbols'})

    def test_sent_to_the_other_column_leaves_the_group(self):
        self.c.group_with(self.dock('symbols'), self.dock('layers'), True)
        self.c.group_with(self.dock('dims'), self.dock('symbols'), True)
        pump()
        self.c.set_alone(self.dock('dims'), 'gauche')
        pump()
        self.assertEqual(self.c.state(self.dock('dims')), ('gauche', None))
        self.assertEqual(self.names(self.group()), ['layers', 'symbols'])


class ColumnButton(Base):

    def panel(self):
        p = self.c.show_panel('droite')
        self.assertIsNotNone(p.findChild(QMenu, 'groupes'), BEFORE_MENU)
        return p

    def test_groups_from_the_column_window(self):
        """La fenêtre de la colonne (clic droit sur son bouton) : « Groupes › Nouveau groupe › Calques › avec la
        Bibliothèque », puis Ajouter › Dimensions, Retirer › Dimensions, Défaire le groupe."""
        from vectordrive.ui.columns import full_title
        p = self.panel()
        m = p.groups_menu
        layers, symbols, dims = self.dock('layers'), self.dock('symbols'), self.dock('dims')
        act(sub(sub(m, 'nouveau_groupe'), 'layers'), full_title(symbols)).trigger()
        pump()
        g = self.group()
        self.assertEqual(self.names(g), ['layers', 'symbols'])
        self.c.fill_groups_menu(m, 'droite')                                # (refait à chaque ouverture)
        act(sub(sub(m, g.objectName()), 'ajouter'), full_title(dims)).trigger()
        pump()
        self.assertEqual(self.names(g), ['layers', 'symbols', 'dims'])
        self.c.fill_groups_menu(m, 'droite')
        act(sub(sub(m, g.objectName()), 'retirer'), full_title(dims)).trigger()
        pump()
        self.assertEqual(self.names(g), ['layers', 'symbols'])
        self.assertEqual(self.c.state(dims), ('droite', None))
        self.c.fill_groups_menu(m, 'droite')
        act(sub(m, g.objectName()), 'defaire_groupe').trigger()
        pump()
        self.assertEqual(self.c.groups(), [])
        self.assertEqual(self.c.state(layers), ('droite', None))

    def test_the_table_says_where(self):
        from vectordrive.ui.columns import PanelRows
        self.c.group_with(self.dock('symbols'), self.dock('layers'), True)
        pump()
        rows = PanelRows(self.c, 'droite')
        self.addCleanup(rows.deleteLater)
        g = self.group()
        self.assertIn(g.property('vd_titre'), rows.where(self.dock('symbols')))
        self.assertTrue(rows.where(g))


class Program(r1204.Base):
    """La fenêtre Programme (une machine à parties, comme Datron) : jamais dans un groupe ni dans une pile ; laissée
    en onglet par nos fonctions, elle y reste (07/12 ; avant : sa colonne à elle au tour suivant)."""
    plugin = True
    size = (2700, 1000)
    datron = r1204.DatronColumn.datron
    own_column = r1204.DatronColumn.own_column

    def alone(self, why):
        """La fenêtre Programme jamais dans un groupe ni dans une pile : en onglet avec d'autres panneaux, comme eux
        (07/12) ; seule dans son bloc, aucun autre panneau au-dessus ni au-dessous d'elle (du 01/12 au 06/12 : sa
        colonne à elle, toujours)."""
        pump()
        w, c = self.w, self.c
        dp, text = w.dock_program, w.dock_program_text
        layout = [([m.objectName() for m in b], self.x(b[0])) for b in c.blocks('droite')]
        self.assertIsNone(c.group_of(dp), f'{why} — {layout}')
        mine = next(b for b in c.blocks('droite') if dp in b)
        if len([m for m in mine if not m.isHidden()]) > 1:
            return                                       # en onglet : la pile de la colonne est aux autres
        for b in c.blocks('droite'):
            if dp in b or text in b:
                continue
            for m in b:
                if c.in_front(m):
                    self.assertGreater(abs(self.x(m) - self.x(dp)), 2, f'{why} — {layout}')

    def test_never_in_a_group(self):
        from vectordrive.ui.columns import full_title
        dp, _text = self.datron('droite')
        self.assertFalse(self.c.group_with(dp, self.dock('layers'), True))
        self.assertFalse(self.c.group_with(self.dock('layers'), dp, True))
        self.assertEqual(self.c.groups(), [])
        m = self.c.menu(self.dock('layers'), table=False)
        self.addCleanup(m.deleteLater)
        self.assertNotIn(full_title(dp), [a.text() for a in sub(m, 'au_dessus_de').actions()])

    def test_shown_again_in_tabs(self):
        """Rangée cachée (l'onglet CAD…), sa place prise dans le groupe d'onglets de Calques, puis remontrée par nos
        fonctions (l'onglet FAO…) : elle y reste, en onglet (07/12 ; avant : elle en sortait, sa colonne à elle)."""
        w = self.w
        dp, _text = self.datron('droite')

        def tabbed():
            dp.setVisible(False)
            w.tabifyDockWidget(self.dock('layers'), dp)
        self.c._quiet(tabbed)
        pump()
        self.c._quiet(lambda: dp.setVisible(True))
        pump()
        self.alone(BEFORE_PROG)

    def test_shown_again_under_a_panel(self):
        w = self.w
        dp, _text = self.datron('droite')
        dims = self.dock('dims')
        self.c.untab(dims, remember=False)                                 # Dimensions seul, au-dessus des onglets
        pump()

        def pile():                                                        # rangée cachée, sa place sous lui
            w.removeDockWidget(dp)
            w.splitDockWidget(dims, dp, Qt.Orientation.Vertical)
            dp.setVisible(False)
        self.c._quiet(pile)
        pump()
        self.c._quiet(lambda: dp.setVisible(True))                         # remontrée par nos fonctions
        pump()
        self.alone(BEFORE_PROG)


if __name__ == '__main__':
    unittest.main()
