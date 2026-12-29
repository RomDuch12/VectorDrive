"""Round rfaoreg (demande du 07/12) : « FAO réglages doit ouvrir une fenetre plein écran ou fenestrable contenant des
boutons icones (avec ou sans libellés selon user_choice) ».

Le bouton « Réglage… » du panneau FAO ouvre la fenêtre « Réglages FAO » au lieu de son menu : un bouton à icône par
commande du menu (même fonction appelée), rangés par familles ; plein écran ou fenêtrée, libellés ou non, taille et
place retenus ; flèches, Entrée, Échap ; les réglages des plugins (`Api.add_cam_setting`) y paraissent.

Aucun menu n'est montré (le menu d'origine est lu par `setup_menu(exec_menu=False)`) ; la fenêtre, non modale, est
montrée hors écran sans `exec`. Le patch s'applique après celui du round rmodele (« Appliquer un modèle d'usinage… »
devenu une commande qui ouvre le panneau « Modèles FAO »)."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfaoreg.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QToolButton  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.i18n import tr  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
KEYS = ('fao/reglages_libelles', 'fao/reglages_plein_ecran', 'fao/reglages_geometrie', 'fao/verifier',
        'fao/journal', 'fao/dates')
BEFORE = 'avant : « Réglage… » ouvrait un menu, pas de fenêtre « Réglages FAO »'
#: bouton → (où, méthode, arguments attendus) : les commandes toujours permises d'un dessin vide
SAME = {'modele_reglage': ('cp', 'save_template', ()), 'supprimer_modele': ('cp', 'delete_template', ()),
        'serie': ('w', 'batch_dialog', ()), 'importer_ttpl': ('cp', 'import_ttpl', ()),
        'broche': ('cp', 'spindle_dialog', ()), 'arcs': ('cp', 'arcs_dialog', ()),
        'orientation': ('cp', 'orient_dialog', ()), 'zero': ('cp', 'zero_dialog', ()),
        'grouper': ('cp', 'group_dialog', ()), 'gamme': ('cp', 'production_dialog', ()),
        'brut3d': ('cp', 'stock_dialog', ()), 'brut2d': ('cp', 'stock2d_dialog', ()),
        'reprise_trous': ('cp', 'fixture_holes', ()), 'reprise_taraudage': ('cp', 'blank_tapping', ()),
        'espace': ('cp', 'workspace_dialog', ()), 'coupon': ('cp', 'laser_coupon', ()),
        'importer_reglage': ('cp', 'import_setup', ()), 'exporter_reglage': ('cp', 'export_setup', ())}


def forget():
    from vectordrive import portable
    s = portable.settings()
    for k in KEYS:
        s.remove(k)
    s.sync()


def old_menu(cp) -> list[str]:
    """Les commandes du menu « Réglage… » (sans les séparateurs), lues sans le montrer."""
    m = cp.setup_menu(exec_menu=False)                                    # (avant : pas de menu rendu sans exec)
    try:
        return [x.text() for x in m.actions() if not x.isSeparator()]
    finally:
        m.deleteLater()


class Window(unittest.TestCase):

    def setUp(self):
        forget()
        self.addCleanup(forget)
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.cp = self.w.cam_panel

        def close():
            self.w.modified = False
            for t in getattr(self.w, 'docs', []):
                t.modified = False
            from shiboken6 import isValid
            if not isValid(self.w):
                return
            win = getattr(self.cp, '_setup_win', None)
            if win is not None and isValid(win):
                win.hide()
            self.w.close()
            app.processEvents()
        self.addCleanup(close)

    def window(self, show=False):
        self.assertTrue(hasattr(self.cp, 'setup_window'), BEFORE)
        return self.cp.setup_window(show=show)

    def entry(self, win, key):
        return next(e for e in win.entries if e.key == key)

    # --- ouverture --------------------------------------------------------------------------------------------
    def test_setup_button_opens_the_window(self):
        self.assertTrue(hasattr(self.cp, 'setup_window'), BEFORE)          # (avant : le clic ouvrait un menu)
        b = self.cp.setup_btn
        self.assertEqual(b.text(), tr('Réglage…'))
        b.click()
        win = self.cp._setup_win
        self.assertIsInstance(win, QDialog)
        self.assertTrue(win.isVisible())
        self.assertFalse(win.isModal())                                    # non modale : le dessin reste à portée
        self.assertEqual(win.windowTitle(), tr('Réglages FAO'))
        self.assertGreater(len(win.entries), 25)
        self.assertTrue(all(isinstance(e.button, QToolButton) and not e.button.icon().isNull() for e in win.entries))
        win.close()
        b.click()                                                          # rouverte : la même fenêtre, refaite
        self.assertIs(self.cp._setup_win, win)
        self.assertTrue(win.isVisible())

    # --- rien de perdu ---------------------------------------------------------------------------------------
    def test_every_menu_command_has_its_button(self):
        seen = old_menu(self.cp)
        self.assertGreater(len(seen), 25)
        win = self.window()
        labels = [e.label for e in win.entries if not e.plugin]
        self.assertEqual(labels, seen)                                     # toutes, dans l'ordre du menu
        keys = {e.key for e in win.entries}
        self.assertLessEqual(set(SAME) | {'verifier', 'journal', 'dates', 'fusionner', 'auto3d'}, keys)
        from vectordrive.ui import cam_settings_window as CSW
        fams = {k for k, _t in CSW.families()}
        self.assertTrue(all(e.family in fams for e in win.entries))
        self.assertGreaterEqual(len({e.family for e in win.entries}), 7)   # rangées par familles, sous leur titre

    def test_buttons_call_the_same_functions(self):
        mocks = {}
        for key, (where, name, _args) in SAME.items():
            obj = self.w if where == 'w' else self.cp
            p = mock.patch.object(obj, name)
            mocks[key] = p.start()
            self.addCleanup(p.stop)
        win = self.window()
        for key in SAME:
            b = self.entry(win, key).button
            self.assertTrue(b.isEnabled(), key)
            b.click()
            self.assertEqual(mocks[key].call_count, 1, key)
        for e in win.entries:                                              # grisé comme la commande du menu
            self.assertEqual(e.button.isEnabled(), e.action.isEnabled(), e.key)
        self.assertFalse(self.entry(win, 'fusionner').button.isEnabled())  # (aucune opération choisie)
        with mock.patch.object(self.cp, 'merge_tool_ops') as m:
            self.entry(win, 'regrouper').button.click()
        m.assert_called_once_with(all_tools=True)

    def test_check_boxes_stay_check_boxes(self):
        win = self.window(show=True)
        for key, getter, setting in (('verifier', self.cp.preflight_enabled, 'fao/verifier'),
                                     ('journal', self.cp.journal_enabled, 'fao/journal'),
                                     ('dates', self.cp.dates_enabled, 'fao/dates')):
            b = self.entry(win, key).button
            self.assertTrue(b.isCheckable(), key)
            before = getter()
            self.assertEqual(b.isChecked(), before, key)
            b.click()
            self.assertEqual(getter(), not before, key)
            self.assertIn(self.w.settings.value(setting), (not before, str(not before).lower()), key)
            self.assertTrue(win.isVisible(), key)                          # une case ne ferme pas la fenêtre

    def test_template_button_opens_the_templates_panel(self):
        win = self.window(show=True)
        e = self.entry(win, 'appliquer_modele')                            # « Appliquer un modèle d'usinage… »
        self.assertEqual(e.family, 'modeles')
        self.assertIsNone(e.menu)                                          # un bouton ordinaire (round rmodele)
        self.assertTrue(e.button.isEnabled())
        with mock.patch.object(self.cp, 'templates_panel') as m:
            e.button.click()
        self.assertEqual(m.call_count, 1)                                  # le panneau « Modèles FAO »
        self.assertFalse(win.isVisible())                                  # la fenêtre fermée d'abord

    def test_unknown_command_takes_its_neighbours_family(self):
        from vectordrive.ui import cam_settings_window as CSW
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        menu.addAction('Commande neuve en tête')                          # inconnue, en tête de bloc
        menu.addAction(tr('Zéro du programme…'))
        menu.addAction('Commande neuve après')                            # inconnue, après une connue
        menu.addSeparator()
        menu.addAction('Seule')                                            # inconnue, seule dans son bloc
        menu.addAction(tr('Orientation de sortie…').rstrip('…'))          # sans « … » : reconnue quand même
        got = [(e.label, e.family, e.key) for e in CSW.CamSettingsWindow._core_entries(None, menu)]
        self.assertEqual([f for _l, f, _k in got], ['programme', 'programme', 'programme', 'programme', 'programme'])
        self.assertEqual(got[4][2], 'orientation')

    def test_states_follow_the_drawing_while_open(self):
        win = self.window(show=True)
        b = self.entry(win, 'verifier').button
        before = self.cp.preflight_enabled()
        self.w.settings.setValue('fao/verifier', not before)               # changé ailleurs, fenêtre ouverte
        self.assertFalse(self.entry(win, 'fusionner').button.isEnabled())
        with mock.patch.object(self.cp, '_row', return_value=0):
            self.activate(win)                                             # la fenêtre réactivée
        self.assertEqual(b.isChecked(), not before)
        self.assertTrue(self.entry(win, 'fusionner').button.isEnabled())   # une opération choisie : permise
        with mock.patch.object(self.cp, 'merge_tool_ops') as m:
            self.entry(win, 'fusionner').button.click()
        self.assertEqual(m.call_count, 1)

    def activate(self, win):
        """La fenêtre réactivée (hors écran, `isActiveWindow` simulé), après l'ouverture (`_fresh` passé)."""
        app.processEvents()
        with mock.patch.object(win, 'isActiveWindow', return_value=True):
            QApplication.sendEvent(win, QEvent(QEvent.Type.ActivationChange))

    def test_labels_follow_the_option_while_open(self):
        win = self.window(show=True)
        e = self.entry(win, 'broche')
        self.assertTrue(win.labels_box.isChecked())
        with mock.patch.object(win, 'refresh') as again:
            win.sync()                                                     # juste rouverte : ni refaite ni changée
        again.assert_not_called()
        self.w.settings.setValue('fao/reglages_libelles', False)           # F10 pendant que la fenêtre est ouverte
        self.activate(win)
        self.assertFalse(win.labels_box.isChecked())
        self.assertEqual(e.button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.assertIs(self.entry(win, 'broche'), e)                        # recalée, pas refaite

    def test_no_second_sync_right_after_opening(self):
        win = self.window()
        with mock.patch.object(win, 'sync') as s, mock.patch.object(win, 'isActiveWindow', return_value=True):
            win.open_window()
            QApplication.sendEvent(win, QEvent(QEvent.Type.ActivationChange))   # l'activation de l'ouverture
        s.assert_not_called()

    # --- libellés, plein écran, place --------------------------------------------------------------------------
    def test_labels_choice_kept(self):
        from vectordrive.ui import options
        self.assertIn('fao/reglages_libelles', options.BY_KEY, BEFORE)
        win = self.window()
        self.assertTrue(win.labels_box.isChecked())                        # d'office : libellés sous les icônes
        e = self.entry(win, 'broche')
        self.assertEqual(e.button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.assertEqual(e.button.text().replace('\n', ' '), e.label)
        win.labels_box.setChecked(False)
        self.assertFalse(options.value(self.w.settings, 'fao/reglages_libelles'))
        self.assertEqual(e.button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.assertEqual(e.button.text(), '')
        self.assertIn(e.label, e.button.toolTip())                         # le libellé masqué : dans la bulle
        self.assertEqual(e.button.accessibleName(), e.label)
        from vectordrive.ui.cam_settings_window import CamSettingsWindow
        again = CamSettingsWindow(self.cp)                                 # une autre ouverture : sans libellés
        again.refresh()
        self.addCleanup(again.deleteLater)
        self.assertFalse(again.labels_box.isChecked())
        self.assertEqual(self.entry(again, 'broche').button.text(), '')
        self.w.settings.setValue('fao/reglages_libelles', True)            # F10 : libellés remis
        self.assertIs(self.cp.setup_window(show=False), win)               # la même fenêtre, rouverte
        self.assertTrue(win.labels_box.isChecked())                        # la case suit l'option
        self.assertEqual(self.entry(win, 'broche').button.text().replace('\n', ' '), self.entry(win, 'broche').label)
        self.w.settings.setValue('fao/reglages_libelles', False)
        self.cp.setup_window(show=False)
        self.assertFalse(win.labels_box.isChecked())

    def test_geometry_kept_on_second_click_and_on_quit(self):
        win = self.window(show=True)
        win.resize(720, 480)
        win.close()                                                        # 720 × 480 retenus
        self.cp.setup_btn.click()
        win.resize(640, 420)                                               # changée, fenêtre montrée
        app.processEvents()
        self.cp.setup_btn.click()                                          # second clic : rien de restauré
        app.processEvents()
        self.assertEqual((win.width(), win.height()), (640, 420))
        win.showMinimized()
        app.processEvents()
        self.cp.setup_btn.click()                                          # réduite : rouverte, fenêtrée
        app.processEvents()
        self.assertFalse(win.isMinimized())
        self.assertFalse(win.isFullScreen())
        self.w.settings.remove('fao/reglages_geometrie')
        self.w.modified = False
        for t in getattr(self.w, 'docs', []):
            t.modified = False
        self.w.close()                                                     # l'application fermée, fenêtre montrée
        app.processEvents()
        from vectordrive import portable
        raw = portable.settings().value('fao/reglages_geometrie')
        self.assertTrue(raw)
        from PySide6.QtCore import QByteArray
        from PySide6.QtWidgets import QWidget
        probe = QWidget()
        self.addCleanup(probe.deleteLater)
        probe.restoreGeometry(QByteArray.fromBase64(str(raw).encode('ascii')))
        self.assertEqual((probe.width(), probe.height()), (640, 420))

    def test_full_screen_and_geometry_kept(self):
        win = self.window(show=True)
        self.assertFalse(win.isFullScreen())
        win.resize(720, 480)
        app.processEvents()
        win.close()
        self.assertTrue(self.w.settings.value('fao/reglages_geometrie'))
        self.cp.setup_btn.click()
        app.processEvents()
        self.assertEqual((win.width(), win.height()), (720, 480))         # taille retenue
        QTest.keyClick(win, Qt.Key.Key_F11)
        self.assertTrue(win.isFullScreen())
        self.assertIn(self.w.settings.value('fao/reglages_plein_ecran'), (True, 'true'))
        win.close()
        self.cp.setup_btn.click()                                          # rouverte en plein écran
        self.assertTrue(win.isFullScreen())
        self.assertTrue(win.full_btn.isChecked())
        win.full_btn.click()                                               # le bouton bascule : fenêtrée
        self.assertFalse(win.isFullScreen())
        self.assertIn(self.w.settings.value('fao/reglages_plein_ecran'), (False, 'false'))
        self.assertEqual((win.width(), win.height()), (720, 480))          # (avant `processEvents` : l'affichage simulé
        #                                          de Qt 6.11 rend 1 × 1 à une fenêtre ouverte d'emblée en plein écran)

    # --- clavier, icônes --------------------------------------------------------------------------------------
    def test_keyboard(self):
        win = self.window(show=True)
        flat = [b for row in win.rows for b in row]
        self.assertEqual(len(flat), len(win.entries))
        first = flat[0]

        def press(obj, key):
            return win.eventFilter(obj, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        self.assertTrue(press(first, Qt.Key.Key_Right))
        self.assertIs(win.focusWidget(), flat[1])
        self.assertIs(win.neighbour(flat[1], 0, -1), first)
        self.assertIs(win.neighbour(first, 1, 0), win.rows[1][0])         # la ligne au-dessous, même colonne
        self.assertIsNone(win.neighbour(first, -1, 0))
        with mock.patch.object(self.cp, 'zero_dialog') as m:
            self.assertTrue(press(self.entry(win, 'zero').button, Qt.Key.Key_Return))
        m.assert_called_once_with()                                        # Entrée lance (et ferme la fenêtre)
        self.assertFalse(win.isVisible())
        self.cp.setup_btn.click()
        self.assertTrue(win.isVisible())
        QTest.keyClick(win, Qt.Key.Key_Escape)                             # Échap ferme
        self.assertFalse(win.isVisible())
        self.assertTrue(all(e.button.accessibleName() for e in win.entries))

    def test_icons_distinct(self):
        from vectordrive.ui import icons
        win = self.window()
        names = win._icons()
        self.assertEqual(len(set(names.values())), len(names))             # pas deux boutons de même icône
        self.assertTrue(all(n in icons.ICONS for n in names.values()))

    # --- plugins ----------------------------------------------------------------------------------------------
    def test_plugin_settings_shown(self):
        self.assertTrue(hasattr(plugins.Api, 'add_cam_setting'), BEFORE)
        api = plugins.Api(plugins.REGISTRY, plugins.PluginInfo(module='essai_rfaoreg', name='Essai'))
        got = []
        api.add_cam_setting('essai_laser', 'Réglage laser d’essai', lambda win: got.append(win), family='laser',
                            tip='bulle d’essai')
        api.add_cam_setting('essai_propre', 'Réglage à part', lambda win: None, family='Famille d’essai',
                            icon='tools')
        api.add_cam_setting('essai_absent', 'Machine absente', lambda win: None, posts=('machine_absente',))
        self.addCleanup(lambda: plugins.REGISTRY.cam_settings.__setitem__(
            slice(None), [c for c in plugins.REGISTRY.cam_settings if not c.key.startswith('essai_')]))
        win = self.window()
        keys = [e.key for e in win.entries]
        self.assertIn('essai_laser', keys)
        self.assertIn('essai_propre', keys)
        self.assertNotIn('essai_absent', keys)                             # pas pour cette machine
        e = self.entry(win, 'essai_laser')
        self.assertEqual((e.family, e.plugin, e.tip), ('laser', 'Essai', 'bulle d’essai'))
        self.assertFalse(e.button.icon().isNull())
        self.assertEqual(self.entry(win, 'essai_propre').family, 'Famille d’essai')
        e.button.click()
        self.assertEqual(got, [self.w])
        win.open_window()                                                  # montrée ; un plugin en ajoute un
        api.add_cam_setting('essai_tard', 'Réglage venu ensuite', lambda win: None)
        self.activate(win)
        self.assertIn('essai_tard', [x.key for x in win.entries])          # la liste a changé : boutons refaits
        self.assertEqual(self.entry(win, 'essai_tard').family, 'autres')
        doc = (ROOT / 'docs' / 'plugins_api.md').read_text(encoding='utf-8')
        self.assertIn('#### `api.add_cam_setting(', doc)


if __name__ == '__main__':
    unittest.main()
