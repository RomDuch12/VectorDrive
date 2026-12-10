"""Round rcol6 (suite du 29/11, relecture du round 1206) : la fenêtre Programme et la place du dessin.

1. La largeur de la fenêtre Programme réglée à la souris (un séparateur tiré) est retenue : elle n'est plus élargie
   d'office à sa largeur naturelle, ni au rangement, ni au redimensionnement de la fenêtre, ni au lancement suivant.
2. Le plan du programme n'est replié d'office que si le texte est ancré du côté de la colonne Datron (pas détaché) ;
   déplié par l'utilisateur la place serrée, il n'est pas replié de nouveau au tour suivant.
3. La rangée du haut de la fenêtre Programme : d'une ligne à sa largeur naturelle, ses éléments centrés en hauteur,
   le choix de machine étiré quand la place abonde.
4. F2 : le champ de la largeur montré dans la zone qui défile de Dimensions.

Les attentes : la minuterie de la place du dessin au repos (`room_settled`), pas un temps fixe."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)

pump = r1204.pump
PLAN_KEYS = ('fao/programme_plan', 'fao/programme_plan_largeur')
BEFORE_HAND = 'avant : la fenêtre Programme réglée à la souris était élargie de nouveau d’office'
BEFORE_DOCKED = 'avant : le plan replié d’office alors que le texte n’était pas dans sa colonne'
BEFORE_OPEN = 'avant : le plan déplié par l’utilisateur était replié de nouveau au tour suivant'
BEFORE_ROW = 'avant : la rangée du haut sur deux lignes à sa largeur naturelle, la machine coupée'
BEFORE_F2 = 'avant : F2 donnait le curseur à un champ caché hors de la zone qui défile'


def room_settled(c, cap=2000):
    """La place du dessin refaite (`Columns._room_soon`) : attendu que sa minuterie soit au repos — tant qu'elle se
    relance — plutôt qu'un temps fixe ; `cap` ms au plus par tour (comme `test_round1204.room_settled` ;
    `QTest.qWaitFor` manque à PySide6)."""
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


class Datron(r1204.Base):
    plugin = True
    size = (2700, 1000)
    datron = r1204.DatronColumn.datron

    def setUp(self):
        super().setUp()
        self.addCleanup(self.forget_plan)

    def forget_plan(self):
        from vectordrive.portable import settings
        for k in PLAN_KEYS:
            settings().remove(k)

    def wait(self):
        room_settled(self.c)

    def test_width_set_by_hand_is_kept(self):
        """La fenêtre Programme seule dans sa colonne (la colonne de gauche, vide ; depuis le 07/12, à droite, elle
        prendrait son onglet avec Dimensions et Calques, sans largeur d'office) élargie d'office à sa largeur
        naturelle ; rétrécie au séparateur par l'utilisateur : retenu ; la fenêtre élargie, la colonne refaite, au
        lancement suivant : plus élargie d'office."""
        self.assertFalse([d for d in self.c.column('gauche') if not d.isHidden()])
        dp, _text = self.datron('gauche')
        self.wait()
        natural = dp.sizeHint().width()
        self.assertGreaterEqual(dp.width(), natural - 8, 'à sa largeur naturelle, d’office')
        self.c._sep_down = True                          # (un séparateur tiré à la souris, bouton gauche enfoncé)
        with mock.patch.object(QApplication, 'mouseButtons', return_value=r1204.Qt.MouseButton.LeftButton):
            self.w.resizeDocks([dp], [dp.width() - 150], r1204.Qt.Orientation.Horizontal)
            pump()
        self.c._sep_down = False
        narrow = dp.width()
        self.assertLess(narrow, natural - 100)
        self.assertIn(self.key('programme_reglee'), (True, 'true'), BEFORE_HAND)
        self.w.resize(2900, 1000)
        self.wait()
        self.assertLess(dp.width(), natural - 50, BEFORE_HAND + ' (fenêtre élargie)')
        self.c.settle('gauche')
        self.wait()
        self.assertLess(dp.width(), natural - 50, BEFORE_HAND + ' (colonne refaite)')
        self.restart()
        dp, _text = self.datron('gauche')
        self.assertFalse(self.c.program_tabbed())        # (seule dans sa colonne au lancement suivant aussi)
        self.wait()
        self.assertLess(dp.width(), dp.sizeHint().width() - 50, BEFORE_HAND + ' (lancement suivant)')

    def test_top_row_on_one_line(self):
        """À sa largeur naturelle, la rangée du haut tient sur une ligne, ses éléments centrés en hauteur ; la fenêtre
        Programme plus large : le choix de machine s'étire (pas coupé à 10 caractères)."""
        dp, _text = self.datron('droite')
        self.wait()
        p = self.w.program_panel
        row = p.layout().itemAt(0).layout()
        self.assertGreaterEqual(dp.width(), dp.sizeHint().width() - 8)
        items = [row.itemAt(i) for i in range(row.count()) if not row.itemAt(i).isEmpty()]
        centers = {it.geometry().center().y() for it in items}
        self.assertLessEqual(max(centers) - min(centers), 1, f'{BEFORE_ROW} — {centers}')
        self.assertGreater(len({it.geometry().height() for it in items}), 1)   # (des hauteurs différentes)
        self.w.resizeDocks([dp], [dp.width() + 300], r1204.Qt.Orientation.Horizontal)
        pump()
        self.assertGreater(p.machine.width(), p.machine.sizeHint().width() + 100, BEFORE_ROW)


class Outline(r1204.Base):
    plugin = True
    size = (1919, 1000)
    datron = r1204.DatronColumn.datron

    def setUp(self):
        super().setUp()
        self.addCleanup(Datron.forget_plan, self)

    def wait(self):
        room_settled(self.c)

    def test_text_detached_plan_left_alone(self):
        """Le texte détaché, la place serrée (fenêtre de 1300 px) : le plan n'est pas replié d'office."""
        p = self.w.program_panel
        self.fao(True)
        self.c.show_in(self.dock('fao'), 'droite', True)   # la colonne de gauche libérée (la palette FAO en
        pump()                                           # face, comme avant le 07/12) : la colonne Datron seule
        _dp, text = self.datron('gauche')
        self.wait()
        self.c.toggle_floating(text)
        pump()
        self.assertTrue(text.isFloating())
        p.fold_outline(False, remember=False)
        self.w.resize(1300, 1000)
        self.wait()
        self.assertFalse(p.outline_folded(), BEFORE_DOCKED)
        self.c.toggle_floating(text)                     # rendu à sa colonne : de nouveau d'office
        pump()
        self.wait()
        self.w.resize(1290, 1000)
        self.wait()
        self.assertTrue(p.outline_folded())

    def test_unfolded_by_hand_is_respected(self):
        """La place serrée, le plan replié d'office ; déplié par l'utilisateur (sa bande cliquée) : pas replié de
        nouveau, ni au redimensionnement, ni au tour suivant ; replié par lui : il le reste."""
        p = self.w.program_panel
        self.fao(True)
        self.c.show_in(self.dock('fao'), 'droite', True)   # la colonne de gauche libérée (la palette FAO en
        pump()                                           # face, comme avant le 07/12) : la colonne Datron seule
        self.datron('gauche')
        self.wait()
        self.w.resize(1500, 1000)                        # la place serrée (07/12 : plus de largeur naturelle
        self.wait()                                      # prise au dessin jusqu'à son minimum à 1919 px)
        self.assertTrue(p.outline_folded())
        p.plan_head.click()                              # déplié par l'utilisateur
        pump()
        self.assertFalse(p.outline_folded())
        self.wait()
        self.w.resize(1400, 1000)                        # (le dessin à son minimum : 07/12, à 1900 px il a sa place)
        self.wait()
        self.c._room_all()
        self.wait()
        from vectordrive.ui.columns import DATRON_DRAWING_MIN
        self.assertLessEqual(self.w.centralWidget().width(), DATRON_DRAWING_MIN, 'la place serrée')
        self.assertFalse(p.outline_folded(), BEFORE_OPEN)
        p.plan_head.click()                              # replié par lui
        pump()
        self.w.resize(2900, 1000)
        self.wait()
        self.assertTrue(p.outline_folded())


class F2(r1204.Base):
    def test_width_field_shown_in_its_scroll_area(self):
        """Dimensions plus haut que sa zone (son contenu défile), défilé jusqu'à cacher le champ de la largeur : F2 le
        montre."""
        w = self.w
        w.resize(1400, 520)
        w.dims.setMinimumHeight(1400)                    # (un contenu plus haut que la fenêtre)
        w.focus_dimensions()
        pump()
        dock = self.dock('dims')
        area, field = dock.widget(), w.dims.fields['w']
        self.assertTrue(area.objectName().startswith('defile_'))
        at = field.mapTo(area.widget(), QPoint(0, 0))
        hbar, vbar = area.horizontalScrollBar(), area.verticalScrollBar()
        hbar.setValue(min(hbar.maximum(), at.x() + field.width() + 4))
        vbar.setValue(min(vbar.maximum(), at.y() + field.height() + 4))
        pump()

        def seen():
            return area.viewport().rect().intersects(QRect(field.mapTo(area.viewport(), QPoint(0, 0)), field.size()))
        self.assertFalse(seen(), f'le champ caché (défilé) — {at}, {vbar.value()} sur {vbar.maximum()}')
        w.focus_dimensions()
        pump()
        self.assertTrue(seen(), BEFORE_F2)


if __name__ == '__main__':
    unittest.main()
