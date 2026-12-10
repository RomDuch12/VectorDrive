"""Round rfirst (demande du 07/12 : « 1er lancement … plugin : demande user thème (clair sombre) et disposition ruban TE
ou VD et quelques parametres experience_user; ») : le point d'extension neutre du cœur — `api.add_welcome`,
`ui.welcome` (moment, une fois par profil, « Plus tard » reproposé une fois, « Ne plus demander », jamais sans écran),
choix appliqués aux options de F10, « Relancer l’accueil » dans F10 › Général. Aucune fenêtre modale réelle : les
accueils des essais sont des fonctions qui rendent leur décision."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfirst.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive import plugins  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : aucun accueil de plugin au premier lancement (pas de `api.add_welcome`, pas de `ui.welcome`)'
#: réglages qu'un essai change (retirés ensuite)
KEYS = ('accueil/essai', 'accueil/essai_plus_tard', 'accueil/autre', 'accueil/autre_plus_tard', 'vue/theme',
        'vue/disposition', 'vue/ruban_libelles', 'vue/ruban_icones', 'vue/densite', 'options/session',
        'raccourcis/jeu', 'raccourcis/typeedit', 'raccourcis/perso')


def welcome():
    try:
        from vectordrive.ui import welcome as W
    except ImportError as ex:
        raise AssertionError(BEFORE) from ex
    return W


class Recorder:
    """Un accueil d'essai : retient ses appels, rend la décision donnée (ou lève)."""

    def __init__(self, outcome='fait', error=None):
        self.outcome, self.error, self.calls = outcome, error, []

    def __call__(self, window):
        self.calls.append(window)
        if self.error is not None:
            raise self.error
        return self.outcome


def declare(test, key='essai', show=None, version=1, label='Essai'):
    """Déclare un accueil par l'API (comme un plugin) ; la liste des accueils du registre rendue ensuite."""
    if not hasattr(plugins.Api, 'add_welcome'):
        raise AssertionError(BEFORE)
    saved = list(plugins.REGISTRY.welcomes)
    test.addCleanup(lambda: plugins.REGISTRY.welcomes.__setitem__(slice(None), saved))
    show = show or Recorder()
    plugins.Api(plugins.REGISTRY, plugins.PluginInfo(module='essai_rfirst')).add_welcome(key, label, show,
                                                                                         version=version)
    return show


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive import portable
        self.st = portable.settings()
        saved = {k: self.st.value(k, None) for k in KEYS}

        def back():
            for k, v in saved.items():
                self.st.remove(k) if v is None else self.st.setValue(k, v)
            self.st.sync()
        for k in KEYS:
            if k.startswith('accueil/'):
                self.st.remove(k)
        self.addCleanup(back)

    def window(self):
        from vectordrive.ui.main_window import MainWindow
        from vectordrive.ui.options import value
        theme = value(self.st, 'vue/theme')
        w = MainWindow()

        def close():
            from vectordrive.ui.theme import apply_theme
            w.modified = False
            w.close()
            w.deleteLater()
            app.processEvents()
            apply_theme(app, theme, self.st)             # le thème des essais suivants
        self.addCleanup(close)
        return w


class Declaration(Base):
    def test_add_welcome_declares_and_replaces(self):
        show = declare(self)
        specs = [s for s in plugins.REGISTRY.welcomes if s.key == 'essai']
        self.assertEqual(len(specs), 1)
        self.assertIs(specs[0].show, show)
        self.assertEqual((specs[0].version, specs[0].plugin), (1, 'essai_rfirst'))
        other = Recorder()
        plugins.Api(plugins.REGISTRY, plugins.PluginInfo(module='essai_rfirst')).add_welcome('essai', 'Essai', other,
                                                                                             version=2)
        specs = [s for s in plugins.REGISTRY.welcomes if s.key == 'essai']
        self.assertEqual([(s.show, s.version) for s in specs], [(other, 2)])     # même clé : remplacé

    def test_registry_reset_forgets_welcomes(self):
        self.assertTrue(hasattr(plugins.Registry(), 'welcomes'), BEFORE)
        self.assertEqual(plugins.Registry().welcomes, [])


class Memory(Base):
    def test_first_launch_then_done(self):
        W = welcome()
        declare(self)
        spec = W.find('essai')
        self.assertTrue(W.is_pending(self.st, spec))                         # rien de retenu : proposé
        W.record(self.st, spec, W.DONE)
        self.assertFalse(W.is_pending(self.st, spec))
        self.assertEqual(str(self.st.value('accueil/essai')), '1')

    def test_later_is_offered_once_more(self):
        W = welcome()
        declare(self)
        spec = W.find('essai')
        W.record(self.st, spec, W.LATER)
        self.assertTrue(W.is_pending(self.st, spec))                         # reproposé une fois
        W.record(self.st, spec, W.LATER)
        self.assertFalse(W.is_pending(self.st, spec))                        # puis tenu pour vu
        self.assertIsNone(self.st.value('accueil/essai_plus_tard', None))

    def test_never_ask_again_even_for_a_new_version(self):
        W = welcome()
        declare(self)
        W.record(self.st, W.find('essai'), W.NEVER)
        self.assertFalse(W.is_pending(self.st, W.find('essai')))
        declare(self, version=2)
        self.assertFalse(W.is_pending(self.st, W.find('essai')))

    def test_new_version_is_offered_again(self):
        W = welcome()
        declare(self)
        W.record(self.st, W.find('essai'), W.DONE)
        declare(self, version=2)
        self.assertTrue(W.is_pending(self.st, W.find('essai')))

    def test_old_profile_without_the_welcome(self):
        """Un profil d'une version sans accueil : d'autres réglages, aucun « accueil/… » — proposé une fois."""
        W = welcome()
        declare(self)
        self.st.setValue('vue/theme', 'clair')
        self.assertEqual([s.key for s in W.pending(self.st)], ['essai'])


class Moment(Base):
    def test_headless_shows_nothing(self):
        W = welcome()
        show = declare(self)
        w = self.window()
        self.assertEqual(W.blocked(), 'sans écran')                          # essais, --autotest : offscreen
        self.assertFalse(W.schedule(w, delay_ms=0))
        app.processEvents()
        self.assertEqual(show.calls, [])
        self.assertIsNone(self.st.value('accueil/essai', None))              # toujours à proposer au vrai lancement

    def test_environment_variable_blocks(self):
        W = welcome()
        with mock.patch.dict(os.environ, {'VECTORDRIVE_NO_WELCOME': '1'}):
            self.assertEqual(W.blocked(), 'VECTORDRIVE_NO_WELCOME')

    def test_window_of_a_test_never_shows_it(self):
        show = declare(self)
        self.window()
        app.processEvents()
        self.assertEqual(show.calls, [])

    def test_schedule_on_a_screen_then_offer_once(self):
        W = welcome()
        show = declare(self)
        w = self.window()
        with mock.patch.object(W, 'blocked', return_value=''):
            self.assertTrue(W.schedule(w, delay_ms=0))
        for _ in range(5):
            app.processEvents()
        self.assertEqual(show.calls, [w])
        self.assertEqual(str(self.st.value('accueil/essai')), '1')
        self.assertEqual(W.offer(w), '')                                     # une fois
        self.assertEqual(len(show.calls), 1)

    def test_one_welcome_per_launch(self):
        W = welcome()
        first = declare(self)
        second = declare(self, key='autre')
        w = self.window()
        self.assertEqual(W.offer(w), 'essai')
        self.assertEqual(W.offer(w), '')                                     # jamais deux fenêtres d'affilée
        self.assertEqual((len(first.calls), len(second.calls)), (1, 0))
        self.assertEqual([s.key for s in W.pending(self.st)], ['autre'])     # au lancement suivant

    def test_waits_for_an_open_modal_window(self):
        W = welcome()
        show = declare(self)
        w = self.window()
        with mock.patch.object(W, '_modal', return_value=w), mock.patch.object(W, '_later') as later:
            self.assertEqual(W.offer(w), '')
        self.assertEqual(show.calls, [])
        self.assertEqual(later.call_count, 1)                                # regardé de nouveau plus tard
        self.assertEqual(W.offer(w), 'essai')

    def test_later_and_never_outcomes(self):
        W = welcome()
        declare(self, show=Recorder(W.LATER))
        w = self.window()
        W.offer(w)
        self.assertEqual(int(self.st.value('accueil/essai_plus_tard')), 1)
        declare(self, show=Recorder(W.NEVER))
        w.setProperty(W.SHOWN, False)                                        # comme un lancement suivant
        W.offer(w)
        self.assertEqual(str(self.st.value('accueil/essai')), 'jamais')

    def test_closed_window_or_error_counts_as_later(self):
        W = welcome()
        declare(self, show=Recorder(None))                                   # croix : ni fait, ni jamais
        w = self.window()
        self.assertEqual(W.run(w, W.find('essai')), W.LATER)
        declare(self, show=Recorder(error=RuntimeError('panne')))
        self.assertEqual(W.run(w, W.find('essai')), W.LATER)
        self.assertIn('panne', w.statusBar().currentMessage())
        self.assertFalse(W.is_pending(self.st, W.find('essai')))             # deux « Plus tard » : vu

    def test_launcher_schedules_on_an_ordinary_launch(self):
        src = (ROOT / 'VectorDrive.py').read_text(encoding='utf-8')
        main = src[src.index('def main('):]
        self.assertIn('welcome.schedule(w)', main, BEFORE)
        self.assertLess(main.index('w.check_recovery'), main.index('welcome.schedule(w)'))
        guard = main[:main.index('welcome.schedule(w)')].rsplit('\n    if ', 1)[1].split(':')[0]
        for word in ('args.new_window', 'args.script', 'args.fichier', 'args.lots'):     # au lancement suivant
            self.assertIn(word, guard)
        auto = src[src.index('def autotest('):src.index('def main(')]
        self.assertNotIn('welcome', auto)


class Choices(Base):
    def test_theme_and_ribbon_applied_like_f10(self):
        W = welcome()
        from vectordrive.ui.options import value
        from vectordrive.ui.theme import current
        w = self.window()
        W.apply_choices(w, {'vue/theme': 'sombre'})              # point de départ connu, quel que soit l'essai d'avant
        changed = W.apply_choices(w, {'vue/theme': 'clair', 'vue/disposition': 'vectordrive',
                                      'vue/ruban_libelles': False, 'vue/ruban_icones': 'grandes'})
        self.assertIn('vue/theme', changed)
        self.assertFalse(current().dark)                                     # thème appliqué tout de suite
        self.assertEqual(value(self.st, 'vue/disposition'), 'vectordrive')
        self.assertEqual(w.ribbon_layout_name(), 'vectordrive')
        self.assertFalse(value(self.st, 'vue/ruban_libelles'))
        self.assertEqual(value(self.st, 'vue/ruban_icones'), 'grandes')
        W.apply_choices(w, {'vue/theme': 'sombre'})
        self.assertTrue(current().dark)

    def test_shortcut_scheme_is_the_f10_one(self):
        W = welcome()
        from vectordrive.ui import shortcuts as SC
        w = self.window()
        W.apply_choices(w, {'raccourcis/jeu': 'typeedit_classique'})
        self.assertEqual(SC.load(self.st)[0], 'typeedit_classique')
        W.apply_choices(w, {'raccourcis/jeu': 'vectordrive'})
        self.assertEqual(SC.load(self.st)[0], 'vectordrive')

    def test_unknown_values_write_nothing(self):
        W = welcome()
        w = self.window()
        self.st.remove('vue/densite')
        for bad in ({'vue/densite': 'aeree', 'vue/ruban_icones': 'immenses'}, {'nulle/part': 1},
                    {'raccourcis/jeu': 'aucun'}, {'vue/theme': 'introuvable'}):
            with self.assertRaises(ValueError):
                W.apply_choices(w, bad)
        self.assertIsNone(self.st.value('vue/densite', None))                # contrôlé avant d'écrire

    def test_equal_value_keeps_following_the_default(self):
        W = welcome()
        w = self.window()
        self.st.remove('vue/densite')
        self.assertEqual(W.apply_choices(w, {'vue/densite': 'normale'}), [])
        self.assertIsNone(self.st.value('vue/densite', None))

    def test_snapshot_restore_undoes_a_preview(self):
        W = welcome()
        from vectordrive.ui.theme import current
        w = self.window()
        W.apply_choices(w, {'vue/theme': 'clair'})
        self.st.remove('vue/disposition')
        snap = W.snapshot(self.st, ('vue/theme', 'vue/disposition'))
        W.apply_choices(w, {'vue/theme': 'sombre', 'vue/disposition': 'vectordrive'})
        self.assertTrue(current().dark)
        W.restore(w, snap)
        self.assertFalse(current().dark)
        self.assertEqual(str(self.st.value('vue/theme')), 'clair')
        self.assertIsNone(self.st.value('vue/disposition', None))            # pas enregistré avant : retiré

    def test_restore_leaves_an_unset_theme_unset(self):
        """`set_theme` enregistre « vue/theme » : un thème qui suivait la valeur d'office la suit encore après."""
        W = welcome()
        from vectordrive.ui.options import value
        w = self.window()
        self.st.remove('vue/theme')
        default = value(self.st, 'vue/theme')
        snap = W.snapshot(self.st, ('vue/theme', 'vue/densite'))
        W.apply_choices(w, {'vue/densite': 'aeree' if value(self.st, 'vue/densite') != 'aeree' else 'compacte'})
        W.restore(w, snap)
        self.assertIsNone(self.st.value('vue/theme', None))
        self.assertEqual(value(self.st, 'vue/theme'), default)


def drop(dlg):
    """La fenêtre des options détruite, si elle est encore là."""
    import shiboken6
    if shiboken6.isValid(dlg):
        dlg.deleteLater()


def keep_all_settings(test, st):
    """OK de F10 écrit toutes les options : le fichier de réglages des essais remis comme avant ensuite."""
    before = {k: st.value(k) for k in st.allKeys()}

    def back():
        for k in st.allKeys():
            if k not in before:
                st.remove(k)
        for k, v in before.items():
            if st.value(k) != v:
                st.setValue(k, v)
        st.sync()
    test.addCleanup(back)


class OptionsButton(Base):
    def test_no_button_without_welcome(self):
        welcome()
        saved = list(plugins.REGISTRY.welcomes)
        self.addCleanup(lambda: plugins.REGISTRY.welcomes.__setitem__(slice(None), saved))
        plugins.REGISTRY.welcomes[:] = []
        from PySide6.QtWidgets import QPushButton
        w = self.window()
        dlg = w.options_dialog(exec_dialog=False)
        self.addCleanup(drop, dlg)
        self.assertEqual([b for b in dlg.findChildren(QPushButton) if b.objectName().startswith('welcomeButton_')],
                         [])

    def test_rerun_from_f10(self):
        W = welcome()
        show = declare(self, show=Recorder(W.LATER))
        from PySide6.QtWidgets import QPushButton
        keep_all_settings(self, self.st)
        w = self.window()
        W.record(self.st, W.find('essai'), W.DONE)                           # déjà vu
        dlg = w.options_dialog(exec_dialog=False)
        self.addCleanup(drop, dlg)
        b = dlg.findChild(QPushButton, 'welcomeButton_essai')
        self.assertIsNotNone(b, BEFORE)
        self.assertEqual(b.text(), 'Relancer l’accueil')
        b.click()
        self.assertEqual(dlg.result(), 1)                                    # options validées d'abord
        for _ in range(5):
            app.processEvents()
        self.assertEqual(show.calls, [w])                                    # puis l'accueil rouvert
        self.assertEqual(str(self.st.value('accueil/essai')), '1')           # « Plus tard » n'y change rien
        self.assertIsNone(self.st.value('accueil/essai_plus_tard', None))

    def test_two_welcomes_two_labelled_buttons(self):
        welcome()
        declare(self)
        declare(self, key='autre', label='Autre')
        from PySide6.QtWidgets import QPushButton
        w = self.window()
        dlg = w.options_dialog(exec_dialog=False)
        self.addCleanup(drop, dlg)
        self.assertEqual(dlg.findChild(QPushButton, 'welcomeButton_autre').text(), 'Relancer l’accueil : Autre')


class Doc(unittest.TestCase):
    def test_documented(self):
        t = (ROOT / 'docs' / 'plugins_api.md').read_text(encoding='utf-8')
        available = t[:t.index('## 10. Proposé')]
        for word in ('### 5.11 Accueil du premier lancement', '#### `api.add_welcome(',
                     'vectordrive.ui.welcome.apply_choices', 'VECTORDRIVE_NO_WELCOME', 'Relancer l’accueil'):
            self.assertIn(word, available, BEFORE)


if __name__ == '__main__':
    unittest.main()
