"""Round rcol7 (suite du 29/11, relecture du round 1207) : la largeur réglée de la fenêtre Programme se défait, le
plan replié d'office rendu quand le texte quitte sa colonne, F2.

1. Le réglage « largeur réglée à la souris » (`panneaux_colonnes/programme_reglee`) s'efface quand l'utilisateur ramène
   la fenêtre Programme à sa largeur naturelle ou plus, et par « Largeur naturelle » au menu de la fenêtre Programme
   (qui la lui rend).
2. Il n'est retenu qu'avec le bouton gauche de la souris enfoncé (pas un appui resté noté).
3. F2 qui remontre Dimensions : le champ de la largeur montré aussi une fois le panneau mis en page.
4. Le plan replié d'office, puis le texte détaché ou fermé : rendu déplié ; replié par l'utilisateur : il le reste.

Les menus ne sont jamais ouverts (`QMenu.exec`) : leurs actions sont déclenchées."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol7.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)

pump = r1204.pump
PLAN_KEYS = ('fao/programme_plan', 'fao/programme_plan_largeur')
SET = 'programme_reglee'
BEFORE_BACK = 'avant : ramenée à sa largeur naturelle, la fenêtre Programme restait « réglée » pour toujours'
BEFORE_MENU = 'avant : aucun moyen de défaire la largeur réglée (pas d’entrée « Largeur naturelle »)'
BEFORE_BUTTON = 'avant : un appui noté sans le bouton enfoncé suffisait à retenir la largeur « réglée »'
BEFORE_F2 = 'avant : Dimensions remontré par F2, le champ restait caché dans sa zone qui défile'
BEFORE_RELEASED = 'avant : le texte détaché ou fermé, le plan restait replié d’office'


def settled(c, cap=2000):
    """La minuterie de la place du dessin au repos, en boucle tant qu'elle se relance (`cap` ms au plus par tour)."""
    import time
    from PySide6.QtTest import QTest
    for _ in range(20):
        pump()
        timer = getattr(c, '_room_timer', None)
        if timer is None or not timer.isActive():
            break
        end = time.monotonic() + cap / 1000
        while timer.isActive() and time.monotonic() < end:
            QTest.qWait(5)
    pump()


def left_button():
    return mock.patch.object(QApplication, 'mouseButtons', return_value=Qt.MouseButton.LeftButton)


class Base(r1204.Base):
    plugin = True
    datron = r1204.DatronColumn.datron

    def setUp(self):
        super().setUp()
        self.addCleanup(self.forget_plan)

    def forget_plan(self):
        from vectordrive.portable import settings
        for k in PLAN_KEYS:
            settings().remove(k)

    def wait(self):
        settled(self.c)

    def by_hand(self, dp, width, mouse=True):
        """La fenêtre Programme mise à `width` px au séparateur (`_sep_down`), le bouton gauche enfoncé ou non."""
        self.c._sep_down = True
        try:
            if mouse:
                with left_button():
                    self.w.resizeDocks([dp], [width], Qt.Orientation.Horizontal)
                    pump()
            else:
                self.w.resizeDocks([dp], [width], Qt.Orientation.Horizontal)
                pump()
        finally:
            self.c._sep_down = False


class NaturalWidth(Base):
    size = (2700, 1000)

    def test_back_to_its_natural_width_by_hand(self):
        """Rétrécie au séparateur : réglée ; ramenée au séparateur à sa largeur naturelle ou plus : le réglage effacé,
        de nouveau élargie d'office."""
        dp, _text = self.datron('droite')
        self.wait()
        natural = dp.sizeHint().width()
        self.by_hand(dp, natural - 200)
        self.assertIn(self.key(SET), (True, 'true'))
        self.by_hand(dp, natural + 20)
        self.assertIsNone(self.key(SET), BEFORE_BACK)

    def test_natural_width_entry(self):
        """« Largeur naturelle » au menu de la fenêtre Programme : le réglage effacé, sa largeur naturelle rendue."""
        dp, _text = self.datron('droite')
        self.wait()
        natural = dp.sizeHint().width()
        self.by_hand(dp, natural - 200)
        self.assertIn(self.key(SET), (True, 'true'))
        m = self.c.menu(dp, table=False)
        self.addCleanup(m.deleteLater)
        act = next((a for a in m.actions() if a.objectName() == 'largeur_naturelle'), None)
        self.assertIsNotNone(act, BEFORE_MENU)
        self.assertTrue(act.isEnabled())
        act.trigger()
        self.wait()
        self.assertIsNone(self.key(SET), BEFORE_MENU)
        self.assertGreaterEqual(dp.width(), natural - 8, BEFORE_MENU)
        m2 = self.c.menu(self.dock('layers'), table=False)            # pas au menu des autres panneaux
        self.addCleanup(m2.deleteLater)
        self.assertFalse([a for a in m2.actions() if a.objectName() == 'largeur_naturelle'])

    def test_no_button_no_setting(self):
        """Un appui noté (`_sep_down`) mais le bouton gauche relâché : rien de retenu."""
        dp, _text = self.datron('droite')
        self.wait()
        self.by_hand(dp, dp.sizeHint().width() - 200, mouse=False)
        self.assertIsNone(self.key(SET), BEFORE_BUTTON)


class Released(Base):
    size = (1919, 1000)

    def folded_for_room(self):
        p = self.w.program_panel
        self.fao(True)
        self.c.show_in(self.dock('fao'), 'droite', True)   # la colonne de gauche libérée (la palette FAO en
        pump()                                           # face, comme avant le 07/12) : la colonne Datron seule
        _dp, text = self.datron('gauche')
        self.wait()
        self.w.resize(1500, 1000)                        # la place serrée (07/12 : plus de largeur naturelle
        self.wait()                                      # prise au dessin jusqu'à son minimum à 1919 px)
        self.assertTrue(p.outline_folded(), 'replié d’office faute de place')
        return p, text

    def test_detached_then_closed(self):
        """Replié d'office, puis le texte détaché : déplié ; rendu à sa colonne : replié d'office de nouveau ; fermé :
        déplié."""
        p, text = self.folded_for_room()
        self.c.toggle_floating(text)
        pump()
        self.assertTrue(text.isFloating())
        self.assertFalse(p.outline_folded(), BEFORE_RELEASED + ' (détaché)')
        self.c.toggle_floating(text)
        pump()
        self.wait()
        self.w.resize(1400, 1000)                        # (la place serrée : 07/12, plus étroite qu'avant)
        self.wait()
        self.assertTrue(p.outline_folded())
        self.c.close(text)
        pump()
        self.wait()
        self.assertTrue(text.isHidden())
        self.assertFalse(p.outline_folded(), BEFORE_RELEASED + ' (fermé)')

    def test_folded_by_the_user_stays(self):
        """Replié d'office puis le texte détaché : déplié ; rendu à sa colonne, le plan replié cette fois par
        l'utilisateur (sa bande cliquée), puis le texte détaché ou fermé : il reste replié."""
        p, text = self.folded_for_room()
        self.c.toggle_floating(text)
        pump()
        self.assertFalse(p.outline_folded(), BEFORE_RELEASED + ' (détaché)')
        self.c.toggle_floating(text)
        pump()
        self.wait()
        if p.outline_folded():                           # (replié d'office de nouveau : déplié à la main d'abord)
            p.plan_head.click()
            pump()
            self.wait()
        self.assertFalse(p.outline_folded())
        p.plan_head.click()                              # replié par l'utilisateur
        pump()
        self.assertTrue(p.outline_folded())
        self.c.toggle_floating(text)
        pump()
        self.wait()
        self.assertTrue(p.outline_folded(), 'le repli choisi par l’utilisateur reste (détaché)')
        self.c.toggle_floating(text)
        pump()
        self.c.close(text)
        pump()
        self.wait()
        self.assertTrue(p.outline_folded(), 'le repli choisi par l’utilisateur reste (fermé)')


class F2(r1204.Base):
    def test_revealed_field_shown(self):
        """Dimensions fermé, défilé jusqu'à cacher le champ de la largeur ; F2 le remontre : le champ montré, aussi
        une fois le panneau mis en page."""
        w = self.w
        w.resize(1400, 520)
        w.dims.setMinimumHeight(1400)                    # (un contenu plus haut que la fenêtre)
        w.focus_dimensions()
        pump()
        dock = self.dock('dims')
        area, field = dock.widget(), w.dims.fields['w']
        vbar = area.verticalScrollBar()

        def seen():
            return area.viewport().rect().intersects(QRect(field.mapTo(area.viewport(), QPoint(0, 0)), field.size()))

        def hide_field():
            at = field.mapTo(area.widget(), QPoint(0, 0))
            vbar.setValue(min(vbar.maximum(), at.y() + field.height() + 4))
            pump()
            self.assertFalse(seen(), 'le champ caché (défilé)')
        hide_field()
        self.c.close(dock)
        pump()
        with mock.patch.object(type(area), 'ensureWidgetVisible', autospec=True) as ensure:
            w.focus_dimensions()                         # remontré : montré tout de suite…
            self.assertEqual(ensure.call_count, 1)
            pump()                                       # … et une fois mis en page
            self.assertEqual(ensure.call_count, 2, BEFORE_F2)
        hide_field()
        self.c.close(dock)
        pump()
        w.focus_dimensions()
        pump()
        self.assertTrue(seen(), BEFORE_F2)


if __name__ == '__main__':
    unittest.main()
