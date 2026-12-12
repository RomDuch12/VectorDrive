"""Round rcol5 (campagne du 10/12 : « invest debug improve until 17pm ») — colonnes : la fenêtre refaite avec la même
session (fermée puis relancée), l'état de la FAO revient. Deux causes, trouvées par le banc de la nuit (suites
`rebuild_fao_liste_122` et `rebuild_fao_groupe_192`), réduites à trois gestes chacune :
1. la FAO ouverte, la colonne de la palette cachée par son bouton, l'application fermée puis relancée : la FAO était
   fermée (« Panneau FAO » décoché, « FAO : opérations » masqué, le réglage retenu faux) et la palette ne revenait
   plus avec sa colonne ;
2. la FAO ouverte, la palette dans un onglet groupe, l'application fermée puis relancée : la palette revenait cachée
   dans son groupe (« cachée d'ailleurs »), la FAO pourtant ouverte.
Et les gardes d'un comportement d'avant : la FAO fermée reste fermée (le panneau FAO d'un groupe caché, la palette
fermée dans la session ferme la FAO)."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from tests import test_round1204 as r1204  # noqa: E402  (`pump`, `forget`)
from tests import test_round1318 as r1318  # noqa: E402  (son banc : une fenêtre, sa session, fermée puis relancée)

pump = r1204.pump
BEFORE_COLUMN = 'avant : la palette cachée avec sa colonne fermait la FAO à la relance'
BEFORE_GROUP = 'avant : la palette d’un onglet groupe revenait cachée, la FAO ouverte'


def fao_kept(w) -> bool:
    return w.settings.value('vue/panneau_fao', 'false') in (True, 'true')


class Base(unittest.TestCase):
    def setUp(self):
        self.h = r1318.Bench()                           # réglages des colonnes et de la FAO oubliés, session à elle
        self.addCleanup(self.h.end)                      # (`forget` : vue/panneau_fao et panneaux_colonnes/ retirés)

    def relaunch(self):
        """L'application fermée puis relancée avec la même session, comme par le lanceur."""
        self.h.close()
        self.h.open()
        pump(12)
        return self.h.w, self.h.c

    def open_cam(self):
        w = self.h.w
        w.A['cam_panel'].trigger()
        pump()
        self.assertTrue(w.A['cam_panel'].isChecked())
        self.assertFalse(w.dock_cam.isHidden())
        self.assertFalse(w.dock_paths.isHidden())
        return w, self.h.c


class ColumnHidden(Base):
    """La colonne de la palette cachée par son bouton, la FAO ouverte."""

    def test_cam_stays_open_after_relaunch(self):
        w, c = self.open_cam()
        side = c.side(w.dock_cam)
        other = c.side(w.dock_paths)
        self.assertNotEqual(side, other)                 # (d'office : la palette à gauche, les opérations à droite)
        w.A['col_left' if side == 'gauche' else 'col_right'].trigger()
        pump()
        self.assertTrue(w.dock_cam.isHidden())           # cachée avec sa colonne : la FAO reste ouverte
        self.assertTrue(w.A['cam_panel'].isChecked())
        self.assertFalse(w.dock_paths.isHidden())
        w, c = self.relaunch()
        self.assertTrue(w.A['cam_panel'].isChecked(), BEFORE_COLUMN)
        self.assertTrue(fao_kept(w), BEFORE_COLUMN)
        self.assertFalse(w.dock_paths.isHidden(), BEFORE_COLUMN)
        self.assertTrue(w.dock_cam.isHidden())           # toujours cachée avec sa colonne
        self.assertFalse(c.shown(side))
        w.A['col_left' if side == 'gauche' else 'col_right'].trigger()
        pump()
        self.assertFalse(w.dock_cam.isHidden(), 'la palette revient avec sa colonne')
        self.assertTrue(w.A['cam_panel'].isChecked())

    def test_both_columns_hidden(self):
        w, c = self.open_cam()
        for key in ('col_left', 'col_right'):
            w.A[key].trigger()
            pump()
        self.assertTrue(w.dock_cam.isHidden() and w.dock_paths.isHidden())
        self.assertTrue(w.A['cam_panel'].isChecked())
        w, c = self.relaunch()
        self.assertTrue(w.A['cam_panel'].isChecked(), BEFORE_COLUMN)
        self.assertTrue(fao_kept(w), BEFORE_COLUMN)
        for key in ('col_left', 'col_right'):
            w.A[key].trigger()
            pump()
        self.assertFalse(w.dock_cam.isHidden(), BEFORE_COLUMN)
        self.assertFalse(w.dock_paths.isHidden(), BEFORE_COLUMN)

    def test_put_away_by_the_cad_tab(self):
        """Les panneaux FAO rangés par l'onglet CAD du ruban, la FAO ouverte : la même cause. Avant, relancée, la FAO
        était fermée, puis l'onglet FAO remontrait ses panneaux, « Panneau FAO » resté décoché."""
        w, c = self.open_cam()
        c.tab_clicked('cad')
        pump()
        self.assertTrue(w.dock_cam.isHidden() and w.dock_paths.isHidden())
        self.assertTrue(w.A['cam_panel'].isChecked())
        w, c = self.relaunch()
        self.assertTrue(w.A['cam_panel'].isChecked(), BEFORE_COLUMN)
        self.assertTrue(fao_kept(w), BEFORE_COLUMN)
        c.tab_clicked('fao')
        pump()
        self.assertFalse(w.dock_cam.isHidden())
        self.assertFalse(w.dock_paths.isHidden())
        self.assertTrue(w.A['cam_panel'].isChecked(), BEFORE_COLUMN)

    def coherent(self, w, c):
        """« Panneau FAO » cochée ⇔ le réglage vrai ⇔ palette et opérations montrées, ou retenues avec leur colonne."""
        on = w.A['cam_panel'].isChecked()
        self.assertEqual(on, fao_kept(w))
        kept = c._memory('gauche')[0] + c._memory('droite')[0]
        for d in (w.dock_cam, w.dock_paths):
            if on:
                self.assertTrue(not d.isHidden() or d.objectName() in kept, d.objectName())
            else:
                self.assertTrue(d.isHidden(), d.objectName())
        return on

    def test_option_checked_session_closed(self):
        """Relecture du 10/12 : la colonne de la palette cachée, puis la FAO fermée (la palette reste retenue avec sa
        colonne), la case des Options cochée, l'application relancée — la session l'emporte, comme avant : la FAO
        fermée en entier (jamais « Panneau FAO » coché, les opérations masquées), le réglage réécrit."""
        w, c = self.open_cam()
        w.A['col_left'].trigger()
        pump()
        w.A['cam_panel'].trigger()
        pump()
        self.assertFalse(w.A['cam_panel'].isChecked())
        self.assertTrue(w.dock_cam.isHidden() and w.dock_paths.isHidden())
        self.assertIn('fao', c._memory('gauche')[0])
        self.h.close()
        from vectordrive.portable import settings
        st = settings()
        st.setValue('vue/panneau_fao', True)             # (retiré par `Bench.end` : `forget`)
        st.sync()
        w, c = self.relaunch()
        self.assertFalse(self.coherent(w, c))
        w.A['col_left'].trigger()
        pump()
        self.assertFalse(self.coherent(w, c))            # la colonne remontrée : la palette ne revient pas seule

    def test_option_unchecked_session_open(self):
        """L'inverse : la FAO ouverte, la colonne de la palette cachée, la case des Options décochée, l'application
        relancée — la session l'emporte : la FAO ouverte, la palette de retour avec sa colonne (avant : les opérations
        montrées, « Panneau FAO » décoché)."""
        w, c = self.open_cam()
        w.A['col_left'].trigger()
        pump()
        self.assertTrue(w.A['cam_panel'].isChecked())
        self.h.close()
        from vectordrive.portable import settings
        st = settings()
        st.setValue('vue/panneau_fao', False)            # (retiré par `Bench.end` : `forget`)
        st.sync()
        w, c = self.relaunch()
        self.assertTrue(self.coherent(w, c), 'avant : « FAO : opérations » montré, « Panneau FAO » décoché')
        self.assertFalse(w.dock_paths.isHidden())
        w.A['col_left'].trigger()
        pump()
        self.assertTrue(self.coherent(w, c))
        self.assertFalse(w.dock_cam.isHidden())

    def test_cam_closed_stays_closed(self):
        """Garde : la FAO fermée par sa commande, la colonne cachée — rien ne la rouvre à la relance."""
        w, c = self.open_cam()
        w.A['cam_panel'].trigger()
        pump()
        self.assertFalse(w.A['cam_panel'].isChecked())
        w.A['col_left'].trigger()
        pump()
        w, c = self.relaunch()
        self.assertFalse(w.A['cam_panel'].isChecked())
        self.assertFalse(fao_kept(w))
        self.assertTrue(w.dock_cam.isHidden() and w.dock_paths.isHidden())

    def test_palette_closed_in_the_session_closes_the_cam(self):
        """Garde : le réglage dit la FAO ouverte (la case des Options), la session la dit fermée, la palette retenue
        par aucune colonne — comme avant, la session l'emporte : la FAO fermée, sa commande décochée."""
        w = self.h.w
        self.assertTrue(w.dock_cam.isHidden())
        self.h.close()
        from vectordrive.portable import settings
        st = settings()
        st.setValue('vue/panneau_fao', True)             # (retiré par `Bench.end` : `forget`)
        st.sync()
        w, c = self.relaunch()
        self.assertFalse(w.A['cam_panel'].isChecked())
        self.assertTrue(w.dock_cam.isHidden() and w.dock_paths.isHidden())


class GroupTab(Base):
    """La palette dans un onglet groupe."""

    def test_palette_of_a_group_back_shown(self):
        w, c = self.open_cam()
        g = c.make_group([w.dock_cam, w.dock_snap], side='droite')
        pump()
        self.assertIsNotNone(g)
        self.assertFalse(g.isHidden())
        self.assertFalse(w.dock_cam.isHidden())
        w, c = self.relaunch()
        g = c.group_of(w.dock_cam)
        self.assertIsNotNone(g)
        self.assertIs(c.group_of(w.dock_snap), g)
        self.assertTrue(w.A['cam_panel'].isChecked())
        self.assertFalse(g.isHidden())
        self.assertFalse(w.dock_cam.isHidden(), BEFORE_GROUP)
        self.assertFalse(getattr(w.dock_cam, '_vd_away', False), BEFORE_GROUP)
        self.assertFalse(w.dock_snap.isHidden())

    def test_cam_closed_group_member_stays_hidden(self):
        """Garde (relecture du round 1277) : la FAO fermée, le panneau FAO d'un groupe reste caché à la relance."""
        w, c = self.h.w, self.h.c
        self.assertFalse(w.A['cam_panel'].isChecked())
        g = c.make_group([w.dock_cam, w.dock_snap], side='droite')
        pump()
        self.assertIsNotNone(g)
        self.assertTrue(w.dock_cam.isHidden())
        w, c = self.relaunch()
        g = c.group_of(w.dock_cam)
        self.assertIsNotNone(g)
        self.assertFalse(w.A['cam_panel'].isChecked())
        self.assertTrue(w.dock_cam.isHidden())
        self.assertFalse(w.dock_snap.isHidden())


if __name__ == '__main__':
    unittest.main()
