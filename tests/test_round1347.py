"""Round rcol6 (nuit du 12 au 13/12, « invest deep last open requests ») — colonnes : la colonne de droite rouverte
revenait en deux blocs (le n° 1 des « Trouvés, non corrigés » de rcol5, suite `suite_coeur_1` du banc, réduite de
106 à 5 gestes) : colonne de droite cachée, fenêtre Programme (sa colonne à elle), F2 (Dimensions en onglet avec
elle), colonne cachée de nouveau, F2 — [Programme, Dimensions] à côté de [Calques, Bibliothèque], Dimensions « hors »
des onglets de sa colonne. Et les gardes d'un comportement d'avant : une paire à part faite par l'utilisateur, des
onglets montrés quand la colonne a été cachée, reviennent tels quels.
Le module peut être chargé deux fois dans le même processus : rien n'y est retenu hors des essais."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from tests import test_round1204 as r1204  # noqa: E402  (`pump`, `room_settled`)
from tests import test_round1318 as r1318  # noqa: E402  (son banc : une fenêtre, ses réglages de colonnes oubliés)

pump = r1204.pump
BEFORE = 'avant : la colonne de droite rouverte revenait en deux blocs, [Programme, Dimensions] à côté des autres'


class Base(unittest.TestCase):
    def setUp(self):
        self.h = r1318.Bench()                           # réglages des colonnes et de la FAO oubliés, session à elle
        self.addCleanup(self.h.end)
        self.w, self.c = self.h.w, self.h.c

    def dock(self, name):
        return self.h.dock(name)

    def column(self):
        """La colonne de droite cachée ou montrée par son bouton."""
        self.w.A['col_right'].trigger()
        pump()

    def program(self):
        """La fenêtre Programme, ouverte par son bouton (aucun panneau d'origine)."""
        self.w.show_program(origin=None)
        pump()
        r1204.room_settled(self.c)

    def f2(self):
        self.w.canvas.setFocus()
        self.w.f2()
        pump()

    def blocks(self):
        """Les blocs montrés de la colonne de droite (noms), le texte du programme mis à part (sa colonne)."""
        out = []
        for b in self.c.blocks('droite'):
            names = sorted(d.objectName() for d in b if d.objectName() != 'programme_texte')
            if names:
                out.append(names)
        return out

    def start(self):
        """Calques, Bibliothèque, Dimensions dans la colonne de droite, en onglets (le poste neuf du banc)."""
        self.assertEqual(self.blocks(), [['dims', 'layers', 'symbols']])

    def twice_hidden(self):
        """Les quatre premiers gestes : la colonne cachée, la fenêtre Programme (sa colonne à elle, la colonne étant
        cachée), F2 (Dimensions en onglet avec elle), la colonne cachée de nouveau."""
        self.start()
        self.column()
        self.assertFalse(self.c.shown('droite'))
        self.program()
        self.f2()
        self.assertEqual(self.blocks(), [['dims', 'programme']])
        self.column()
        self.assertFalse(self.c.shown('droite'))

    def one_block(self, why=BEFORE):
        pump()
        self.assertEqual(self.blocks(), [['dims', 'layers', 'programme', 'symbols']], why)
        for name in ('dims', 'layers', 'symbols'):
            self.assertEqual(self.c.state(self.dock(name)), ('droite', None), f'{name} — {why}')


class ColumnBack(Base):
    def test_f2_brings_the_column_back_in_one_block(self):
        self.twice_hidden()
        self.f2()                                        # F2 : la colonne revient, avec ses panneaux
        self.one_block()
        self.assertTrue(self.c.in_front(self.dock('dims')))   # Dimensions devant, comme F2 le veut

    def test_column_button_brings_it_back_in_one_block(self):
        self.twice_hidden()
        self.column()                                    # son bouton : la colonne revient
        self.one_block()
        self.assertTrue(self.c.in_front(self.dock('dims')))   # devant quand elle a été cachée : devant encore

    def test_hide_and_show_again_stays_one_block(self):
        self.twice_hidden()
        self.column()
        self.one_block()
        self.column()                                    # cachée puis remontrée encore : rien ne bouge
        self.column()
        self.one_block('la colonne cachée puis remontrée une seconde fois')
        self.assertEqual(self.c._memory('droite'), ([], []))


class Kept(Base):
    """Gardes : ce qui était montré quand la colonne a été cachée revient tel quel (aussi avant ce round)."""

    def test_user_pair_outside_the_group_comes_back_apart(self):
        """La paire à part de l'essai 1182 (deux panneaux sortis des onglets par l'utilisateur, mis en onglet l'un
        avec l'autre) : la colonne cachée puis remontrée, la paire reste à part."""
        self.w.A['cam_panel'].setChecked(True)
        pump()
        fao, ops = self.dock('fao'), self.dock('fao_liste')
        self.c.move(fao, 'droite')
        pump()
        self.c.untab(fao)
        pump()
        self.c.untab(ops)
        pump()
        self.assertTrue(self.c.tab_with(ops, fao))
        pump()
        before = self.blocks()
        self.assertIn(['fao', 'fao_liste'], before)
        self.column()
        self.column()
        self.assertEqual(sorted(self.blocks()), sorted(before))
        self.assertIn(fao, self.w.tabifiedDockWidgets(ops))
        self.assertNotIn(ops, self.c.main_group('droite'))

    def test_program_tabs_shown_when_hidden_come_back_as_they_were(self):
        """La fenêtre Programme et Dimensions en onglets, montrées quand la colonne a été cachée (Calques et
        Bibliothèque fermés avant) : remontrée, la colonne les rend telles quelles."""
        self.start()
        self.column()
        self.program()
        self.f2()
        for name in ('layers', 'symbols'):              # fermés : plus retenus avec la colonne
            self.assertTrue(self.dock(name).isHidden())
        self.c._st().remove('panneaux_colonnes/cachees/droite')
        self.column()
        self.column()
        self.assertEqual(self.blocks(), [['dims', 'programme']])

    # --- relecture du 13/12 : une paire faite à la souris, retenue cachée d'une fois d'avant ---------------------
    def mouse_pair(self, beside=False):
        """Polices et Historique en onglets l'un avec l'autre, hors du groupe, comme glissés à la souris (Qt seul :
        aucune clé seul/partage/onglet) ; `beside` : à côté du groupe, sinon au-dessus."""
        from PySide6.QtCore import Qt
        w = self.w
        pol, his = self.dock('polices'), self.dock('historique')
        for x in (pol, his):
            x.setFloating(False)
            w.removeDockWidget(x)
        w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, pol,
                        Qt.Orientation.Horizontal if beside else Qt.Orientation.Vertical)
        w.tabifyDockWidget(pol, his)
        pol.setVisible(True)
        his.setVisible(True)
        pol.raise_()
        pump()
        before = self.blocks()
        self.assertIn(['historique', 'polices'], before)
        return before

    def through_one(self):
        """La colonne cachée ; Calques remontré seul (son œil) ; la colonne cachée encore, puis remontrée."""
        self.column()
        self.c.show_in(self.dock('layers'), 'droite', True)
        pump()
        self.column()
        self.column()
        return self.blocks()

    def test_mouse_pair_above_kept(self):
        before = self.mouse_pair()
        self.assertEqual(sorted(self.through_one()), sorted(before), 'paire faite à la souris défaite')

    def test_mouse_pair_beside_kept(self):
        before = self.mouse_pair(beside=True)
        self.assertEqual(sorted(self.through_one()), sorted(before), 'paire côte à côte faite à la souris défaite')


if __name__ == '__main__':
    unittest.main()
