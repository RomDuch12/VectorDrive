"""Round rcolfix (contrôle final du round 1302, demande du 07/12) : le plan du programme replié d'office quand le
dessin est tenu à son minimum, la place du plan rendue au dessin — pas davantage : ramené d'un coup à sa largeur
minimale, un texte large rendait au dessin plus que le seuil de dépli, et le plan se dépliait au passage suivant de
la place du dessin (`Columns._room_all`).

La disposition : la fenêtre Programme d'une machine à parties seule dans la colonne de gauche (la palette FAO passée
en face), son texte à côté, élargi à la main au séparateur jusqu'à serrer le dessin sous son minimum."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcolfix.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from tests import test_round1208 as r1208  # noqa: E402  (le banc d'essai du round 1208, sans ses essais)

pump = r1208.pump
BEFORE = 'avant : replié d’office, le texte gardait sa largeur — la place du plan n’allait pas au dessin'


class FoldGivesBack(r1208.Base):
    size = (2300, 1000)

    def test_wide_text_stays_folded(self):
        """Le texte élargi à la main (≈ 680 px), le dessin serré à 120 px : le plan replié d'office, le texte rend la
        place du plan, pas plus ; après plusieurs passages de la place du dessin, le plan reste replié."""
        from vectordrive.ui.columns import DATRON_DRAWING_MIN
        from vectordrive.ui.program_window import OUTLINE_BAND
        w, c, p = self.w, self.c, self.w.program_panel
        self.fao(True)
        c.show_in(self.dock('fao'), 'droite', True)      # la colonne de gauche libre : la fenêtre Programme seule
        pump()
        _dp, text = self.datron('gauche')
        self.wait()
        self.assertFalse(c.program_tabbed())
        self.assertFalse(text.isHidden())
        self.assertEqual(c.side(text), 'gauche')
        self.assertFalse(p.outline_folded())
        self.by_hand(text, text.width() + w.centralWidget().width() - 120)
        wide = text.width()
        self.assertGreater(wide, 600)
        self.assertLess(w.centralWidget().width(), DATRON_DRAWING_MIN)
        for i in range(4):
            c._room_all()
            self.wait()
            self.assertTrue(p.outline_folded(), f'passage {i + 1} : déplié aussitôt (trop rendu au dessin)')
        band = p.outline_width() - OUTLINE_BAND
        self.assertLessEqual(abs(text.width() - (wide - band)), 3, BEFORE)
        self.assertGreater(w.centralWidget().width(), DATRON_DRAWING_MIN)


if __name__ == '__main__':
    unittest.main()
