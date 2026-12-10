"""Round rcol5 (suite du 29/11, seconde relecture du round 1204) : la place sur un écran de 1920 px.

1. La colonne Datron à gauche (avec la palette FAO) ou à droite, les onglets de l'autre côté montrés, dans une fenêtre
   de 1919 px : la somme des largeurs minimales tient (la fenêtre Programme : sa rangée du haut passe à la ligne, ses
   parties de plugin défilent en largeur ; le texte : le plan replié d'office en sa bande, le pied serré ; Dimensions
   et Calques défilent ; les colonnes de l'autre côté rétrécissent aussi) — rien n'est rogné par Qt, aucune colonne ne
   sort de la fenêtre, le dessin garde au moins `DATRON_DRAWING_MIN`, aussi quand la fenêtre est redimensionnée ; la
   place revenue, la fenêtre Programme reprend sa largeur naturelle.
2. Un onglet glissé à la souris : l'ordre retenu le suit (les onglets ne sont plus remis dans l'ordre d'avant).
3. La FAO fermée par le menu Affichage, par la croix ou « Masquer » de sa palette : pareil — masquée par
   l'utilisateur, la palette sort de sa pile, son partenaire reprend son onglet.
4. Le tableau ouvert, un panneau envoyé dans l'autre colonne garde sa ligne ; les flèches sautent les lignes des
   autres colonnes : chaque colonne reste réordonnable, la frontière juste.

Les menus ne sont jamais ouverts (`QMenu.exec`) ; la disposition est lue telle que Qt la fait."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QTabBar  # noqa: E402

from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)

pump = r1204.pump
PLAN_KEYS = ('fao/programme_plan', 'fao/programme_plan_largeur')
BEFORE_ROOM = 'avant : sur un écran de 1920 px, la somme des largeurs minimales dépassait la fenêtre (Qt rognait)'
BEFORE_RESIZE = 'avant : la fenêtre redimensionnée, le dessin passait sous sa largeur minimale'
BEFORE_PLAN = 'avant : le plan du programme restait déplié quand la place manquait'
BEFORE_DRAG = 'avant : un onglet glissé à la souris était remis dans l’ordre d’avant'
BEFORE_FAO = 'avant : la FAO fermée par le menu Affichage (ou sa croix), la palette restait dans sa pile'
BEFORE_FRONTIER = 'avant : un panneau passé dans l’autre colonne, ses voisins ne pouvaient plus se croiser'


class Room(r1204.Base):
    """Une fenêtre de 1919 px (écran de 1920 px), la machine d'essai à parties de plugin (la colonne Datron)."""
    plugin = True
    size = (1919, 1000)
    datron = r1204.DatronColumn.datron

    def setUp(self):
        super().setUp()
        self.addCleanup(self.forget_plan)

    def forget_plan(self):
        from vectordrive.portable import settings
        for k in PLAN_KEYS:
            settings().remove(k)

    def wait(self):
        r1204.room_settled(self.c)                       # (la place du dessin refaite une fois la mise en page passée)

    def opened(self, side):
        """La FAO ouverte (sa palette à gauche, ses opérations à droite), la colonne Datron du côté `side`."""
        self.fao(True)
        self.datron(side)
        self.wait()
        right = [d for d in self.c.docks() if self.c.side(d) and self.c.in_front(d) and not self.c._datron(d)
                 and d is not self.w.dock_program_text]  # (05/12 : ceux de son côté passés dans l'autre colonne)
        self.assertTrue(right, 'des onglets montrés')

    def fits(self, why):
        """Rien de rogné : la largeur minimale de la fenêtre tient, chaque colonne finit dans la fenêtre, les colonnes
        ne se chevauchent pas, le dessin garde au moins `DATRON_DRAWING_MIN`."""
        from vectordrive.ui.columns import DATRON_DRAWING_MIN
        w = self.w
        docked = [d for d in self.c.docks() if not d.isFloating() and self.c.in_front(d)]
        cols = sorted({(self.x(d), d.width()) for d in docked})
        layout = sorted((self.x(d), d.width(), d.minimumSizeHint().width(), d.objectName()) for d in docked)
        self.assertLessEqual(w.minimumSizeHint().width(), w.width(), f'{why} — {layout}')
        self.assertGreaterEqual(min(x for x, _w in cols), 0, f'{why} — {layout}')
        self.assertLessEqual(max(x + n for x, n in cols), w.width(), f'{why} — le dernier panneau : {layout}')
        for (x0, w0), (x1, _w1) in zip(cols, cols[1:]):
            if x1 != x0:
                self.assertLessEqual(x0 + w0, x1, f'{why} — chevauchement : {layout}')
        self.assertGreaterEqual(w.centralWidget().width(), DATRON_DRAWING_MIN, f'{why} — {layout}')

    def test_left_with_the_cam_palette_fits(self):
        """La colonne Datron à gauche à côté de la palette FAO, les onglets de droite montrés (« FAO : opérations »
        devant) : tout tient dans 1919 px, le dernier panneau de droite finit dans la fenêtre."""
        self.opened('gauche')
        self.fits(BEFORE_ROOM)

    def test_right_fits(self):
        """La même chose, la colonne Datron à droite (la palette FAO à gauche)."""
        self.opened('droite')
        self.fits(BEFORE_ROOM)

    def test_window_resized(self):
        """La fenêtre rétrécie (1700 px) puis rendue : le dessin garde au moins `DATRON_DRAWING_MIN`, rien ne sort."""
        self.opened('gauche')
        for width in (1700, 1919):
            self.w.resize(width, 1000)
            self.wait()
            self.fits(f'{BEFORE_RESIZE} ({width} px)')

    def test_outline_folded_for_room_then_given_back(self):
        """La place manque : le plan du programme replié d'office en sa bande (rien de retenu) ; la place revenue
        (fenêtre élargie) : déplié de nouveau, la fenêtre Programme à sa largeur naturelle. Replié par l'utilisateur :
        il le reste."""
        p = self.w.program_panel
        self.fao(True)                                   # (07/12 : la palette passée à droite, la fenêtre Programme
        self.c.move(self.dock('fao'), 'droite')          # seule à gauche, son texte à côté — en onglet avec la
        self.datron('gauche')                            # palette, le texte resterait sous ses parties)
        self.wait()
        self.w.resize(1500, 1000)                        # (les colonnes gardent leur largeur : la place manque en
        self.wait()                                      # rétrécissant la fenêtre)
        self.assertTrue(p.outline_folded(), BEFORE_PLAN)
        self.assertIsNone(self.w.settings.value('fao/programme_plan'), 'rien de retenu')
        self.w.resize(2900, 1000)
        self.wait()
        self.assertFalse(p.outline_folded(), 'la place revenue : déplié')
        dp = self.w.dock_program                         # et la fenêtre Programme à sa largeur naturelle
        self.assertGreaterEqual(dp.width(), dp.sizeHint().width() - 8, 'pas laissée à sa largeur minimale')
        p.fold_outline(True)                             # replié par l'utilisateur
        self.w.resize(2950, 1000)
        self.wait()
        self.assertTrue(p.outline_folded(), 'replié par l’utilisateur : il le reste')


class Dragged(r1204.Base):
    def group(self):
        """La barre d'onglets du groupe de Calques (colonne de droite) et ses panneaux montrés, dans l'ordre."""
        pump()
        for bar in self.w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
            docks = [self.c.dock_at(bar, i) for i in range(bar.count())]
            names = [d.objectName() for d in docks if d is not None]
            if 'layers' in names:
                return bar, names
        self.fail('pas de groupe d’onglets avec Calques')

    def test_dragged_tab_order_kept(self):
        """Un ordre choisi par les flèches, puis le 1er onglet glissé à la 2e place à la souris : l'ordre retenu suit,
        les onglets restent où on les a mis (au tour suivant aussi), le tableau aussi."""
        self.show_in('droite', 'assistant')
        bar, names = self.group()
        self.assertGreaterEqual(len(names), 3)
        self.c.set_order(names)
        pump()
        with mock.patch.object(QApplication, 'mouseButtons', return_value=Qt.MouseButton.LeftButton):
            bar.moveTab(0, 1)                            # (comme Qt quand on glisse l'onglet)
        pump()
        dragged = [names[1], names[0]] + names[2:]
        self.assertEqual(self.group()[1], dragged)
        self.c.dress_tabs()                              # le tour suivant (un onglet refait par Qt)
        self.assertEqual(self.group()[1], dragged, BEFORE_DRAG)
        kept = [n for n in self.c.order() if n in names]
        self.assertEqual(kept, dragged, BEFORE_DRAG)
        p = self.c.show_panel('droite')
        pump()
        self.assertEqual([d.objectName() for d in p.rows() if d.objectName() in names], dragged, BEFORE_DRAG)
        bar, _names = self.group()
        with mock.patch.object(QApplication, 'mouseButtons', return_value=Qt.MouseButton.NoButton):
            bar.moveTab(0, 1)                            # sans la souris (nos échanges, ceux de Qt) : rien de retenu
        pump()
        self.assertEqual([n for n in self.c.order() if n in names], dragged)


class CamPalettePile(r1204.Base):
    def pile(self):
        """L'historique au-dessous de la palette FAO, dans la colonne de gauche."""
        self.fao(True)
        fao, hist = self.dock('fao'), self.dock('historique')
        self.c.show_in(hist, 'gauche', True)
        pump()
        self.assertTrue(self.c.split_with(hist, fao, below=True))
        pump()
        self.assertEqual(self.key('partage/historique'), 'fao|dessous')
        return fao, hist

    def freed(self, why):
        QTest.qWait(50)
        pump()
        self.assertFalse(self.w.A['cam_panel'].isChecked())
        self.assertIsNone(self.key('partage/historique'), why)
        self.column([], why, 'gauche')                   # l'historique : son onglet, seul
        self.w.A['cam_panel'].trigger()                  # rouverte : la pile n'est pas refaite
        pump()
        self.assertIsNone(self.key('partage/historique'), why)

    def test_closed_by_the_view_menu(self):
        """Fermée par nos fonctions d'abord (pas l'utilisateur) : la pile gardée pour son retour, comme avant ; puis
        par le menu Affichage : la palette sort de sa pile."""
        self.pile()
        self.fao(False)
        QTest.qWait(50)
        self.assertEqual(self.key('partage/historique'), 'fao|dessous')
        self.fao(True)
        self.w.A['cam_panel'].trigger()                  # le menu Affichage : « Panneau FAO » décoché
        self.freed(BEFORE_FAO)

    def test_closed_by_its_cross(self):
        fao, _hist = self.pile()
        self.c.close(fao)                                # la croix de sa barre, « Masquer » de son menu
        self.freed(BEFORE_FAO + ' (la croix)')


class TableFrontier(r1204.Base):
    def test_panel_sent_to_the_other_column_table_open(self):
        """Le tableau de la colonne de droite ouvert, le 2e panneau de droite envoyé à gauche : sa ligne ne bouge pas ;
        ▼ sur le 1er le fait passer après le 3e (la ligne du milieu sautée, elle ne bouge pas) ; le panneau envoyé
        à gauche peut descendre parmi ceux de gauche."""
        p = self.c.show_panel('droite')
        pump()
        rows = [d.objectName() for d in p.rows()]
        right = [n for n in rows if self.c.side(self.dock(n)) == 'droite']
        self.assertGreaterEqual(len(right), 3)
        first, moved, third = right[:3]
        p.choices[moved]['gauche'].click()
        pump()
        p = self.c.panel('droite')
        self.assertEqual(self.c.side(self.dock(moved)), 'gauche')
        self.assertEqual([d.objectName() for d in p.rows()], rows)      # l'ordre gardé (round 1204)
        down = p.body.arrows[first][1]
        self.assertTrue(down.isEnabled(), BEFORE_FRONTIER)
        down.click()
        pump()
        now = [d.objectName() for d in p.rows()]
        self.assertEqual(now.index(moved), rows.index(moved), 'la ligne du milieu ne bouge pas')
        self.assertLess(now.index(third), now.index(first), BEFORE_FRONTIER)
        self.assertEqual([n for n in self.c.order() if n in (first, third)], [third, first])
        lefts = [n for n in now if self.c.side(self.dock(n)) == 'gauche']
        self.assertEqual(lefts[0], moved)                # le premier de gauche dans le tableau : ▲ grisé
        self.assertFalse(p.body.arrows[moved][0].isEnabled())
        self.assertEqual(p.body.arrows[moved][1].isEnabled(), len(lefts) > 1, BEFORE_FRONTIER)


if __name__ == '__main__':
    unittest.main()
