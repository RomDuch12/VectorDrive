"""Round rprog4 (relecture du round 1240 : la fenêtre Programme seule dans sa colonne) : le contrôle « détachée, pas
fermée » n'est plus armé quand rien n'est retenu (la fenêtre cachée : jamais une minuterie pendant la destruction des
fenêtres, round 1185), et le séparateur tiré reste compté ; masquée par l'onglet CAD puis rétablie, une voisine
changée entre-temps n'est plus remise à son ancienne largeur."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprog4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE = 'avant : une minuterie armée sans largeur retenue, ou une voisine remise à une largeur périmée'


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


class Base(unittest.TestCase):

    def setUp(self):
        forget()
        self.addCleanup(forget)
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

    def near(self, *mine):
        """Le panneau de devant de la colonne d'à côté (Dimensions, Calques…)."""
        return next(m for s in ('droite', 'gauche') for b in self.c.blocks(s)   # (05/12 : passée dans l'autre
                    if not any(x in b for x in mine) for m in b if self.c.in_front(m))   # colonne)


class Timers(Base):

    def test_window_hidden_nothing_armed(self):
        """La fenêtre cachée (comme les fenêtres détruites à la fin de l'interpréteur) : la fenêtre Programme
        masquée, rien n'est retenu — aucun contrôle armé, et un séparateur tiré reste compté ; montrée, fermée par
        l'utilisateur : le contrôle armé, comme avant."""
        w = self.w
        dp = self.open('robocut')
        w.hide()
        pump()
        self.assertFalse(self.c._win_shown)
        self.c._sep_down = True
        self.addCleanup(setattr, self.c, '_sep_down', False)
        with mock.patch.object(self.c, '_closed_check') as check:
            dp.setVisible(False)
            pump()
        self.assertTrue(dp.isHidden())
        self.assertIsNone(getattr(dp, '_vd_room', None))
        check.assert_not_called()                                               # avant : armé quand même
        self.assertTrue(self.c._sep_down, BEFORE)                               # avant : oublié
        self.c._sep_down = False
        w.show()                                                                # montrée de nouveau, rouverte puis
        pump()                                                                  # fermée par l'utilisateur : sa
        w.show_program(refresh=False)                                           # largeur retenue, le contrôle armé
        pump()                                                                  # (comme avant)
        self.assertFalse(dp.isHidden())
        with mock.patch.object(self.c, '_closed_check') as check:
            self.c.close(dp)
            pump()
        self.assertIsNotNone(dp._vd_room)
        check.assert_called_once_with(dp)


class Hidden(Base):

    def test_cad_tab_then_another_width_not_forced(self):
        """L'onglet CAD range la fenêtre Programme, un onglet FAO la rétablit : sans rien changer, chacun reprend sa
        largeur ; une voisine changée entre-temps (pas à la souris) garde la sienne, la fenêtre Programme reprend la
        sienne au dessin."""
        w = self.w
        w.settings.setValue('fao/panneaux_onglet', True)
        dp = self.open('robocut')
        near = self.near(dp)
        settled(self.c)
        p0, n0 = dp.width(), near.width()
        self.c.tab_clicked('cad')
        settled(self.c)
        self.assertTrue(dp.isHidden())
        self.c.tab_clicked('fao')
        settled(self.c)
        self.assertFalse(dp.isHidden())
        self.assertAlmostEqual(dp.width(), p0, delta=8)                         # aller-retour : les mêmes largeurs
        self.assertAlmostEqual(near.width(), n0, delta=8)
        self.c.tab_clicked('cad')
        settled(self.c)
        n1 = near.width()                                                       # (elle a pris sa place)
        w.resizeDocks([near], [n0 + 150], Qt.Orientation.Horizontal)           # Qt (un autre panneau, la fenêtre…)
        settled(self.c)
        n2 = near.width()
        self.assertGreater(n2, n0 + 100)
        self.assertGreater(abs(n2 - n1), 100)
        self.c.tab_clicked('fao')
        settled(self.c)
        self.assertFalse(dp.isHidden())
        self.assertAlmostEqual(near.width(), n2, delta=8, msg=BEFORE)          # avant : remise à n0
        self.assertGreaterEqual(dp.width(), p0 - (n2 - n0) - 12)               # (la voisine dans l'autre
        #                                                                         colonne : prise au dessin, 05/12)


if __name__ == '__main__':
    unittest.main()
