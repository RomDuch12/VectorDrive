"""Round rplugapi (demande du 05/12 : plugins encadrés et interconnectés) : manifeste `requiert` (version minimale du
cœur) et `depend` (ordre de chargement, dépendance absente, désactivée, en erreur, trop ancienne, circulaire),
`api.provide` / `api.require`, réglage `plugins/desactives` et sa case par plugin dans F10 › Plugins, doc remontée.
Un plugin sans ces champs se charge comme avant. Plugins fabriqués dans un dossier temporaire, noms tirés au hasard
(l'essai passe même chargé deux fois dans le même processus) ; le registre des plugins est remis comme il était."""
import os
import pathlib
import shutil
import sys
import tempfile
import textwrap
import unittest
import uuid

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rplugapi.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox  # noqa: E402

from vectordrive import plugins as PL  # noqa: E402
from vectordrive import portable  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : ni `requiert`, ni `depend`, ni `api.provide` / `api.require`, ni `plugins/desactives`'
OFF_KEY = 'plugins/desactives'
SEEN = 'VECTORDRIVE_PLUGINS_OFF_SEEN'                    # liste lue au démarrage, héritée par les processus de calcul


def child_off() -> list:
    """(Dans un processus de calcul) les plugins décochés que son `load` prendrait."""
    return sorted(PL._off_for_load())


def grandchild_off() -> list:
    """(Dans un processus de calcul) la même chose, vue d'un processus qu'il lance à son tour."""
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context('spawn')) as ex:
        return ex.submit(_canonical().child_off).result(timeout=90)


def _canonical():
    """Ce module sous son nom d'origine : ses fonctions passent d'un processus à l'autre même quand l'essai est
    chargé une seconde fois sous un autre nom."""
    import importlib
    return importlib.import_module('tests.test_round1346')


class Base(unittest.TestCase):
    """Un dossier de plugins neuf par essai, des noms de module neufs, le registre et `sys.path` remis à la fin."""

    def setUp(self):
        self.saved = dict(PL.REGISTRY.__dict__)
        self.was_loaded = PL._loaded
        self.no_plugins = os.environ.pop(PL.ENV_OFF, None)           # ces essais chargent des plugins
        self.seen_env = os.environ.pop(SEEN, None)
        self.path = list(sys.path)
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.prefix = 'rpa' + uuid.uuid4().hex[:10] + '_'
        PL.REGISTRY.__init__()
        self.addCleanup(self.restore)

    def restore(self):
        PL.REGISTRY.__dict__.clear()
        PL.REGISTRY.__dict__.update(self.saved)
        PL._loaded = self.was_loaded
        if self.no_plugins is not None:
            os.environ[PL.ENV_OFF] = self.no_plugins
        os.environ.pop(SEEN, None)
        if self.seen_env is not None:
            os.environ[SEEN] = self.seen_env
        sys.path[:] = self.path
        for m in [m for m in sys.modules if m.startswith(self.prefix)]:
            del sys.modules[m]
        portable.settings().remove(OFF_KEY)
        shutil.rmtree(self.dir, ignore_errors=True)

    def mod(self, short: str) -> str:
        return self.prefix + short

    def make(self, short: str, manifest: str = '', body: str = 'pass') -> str:
        """Le paquet `<préfixe><short>` : son manifeste (`manifest` : les clés en plus) et son register ; chaque
        register retient son passage dans `REGISTRY.about`."""
        name = self.mod(short)
        d = self.dir / name
        d.mkdir()
        (d / '__init__.py').write_text(textwrap.dedent(f'''
            PLUGIN = {{'nom': '{short}', 'version': '1.0.0', 'api': 1, {manifest}}}
            POINT = object()


            def register(api):
                api.add_about('{short}')
                {body}
        '''), encoding='utf-8')
        return name

    def load(self) -> dict:
        PL.load([self.dir], force=True)
        return {p.module: p for p in PL.REGISTRY.plugins}


class Compatible(Base):
    def test_plugins_without_the_new_fields_load_like_before(self):
        a, b = self.make('a_un'), self.make('b_deux')
        got = self.load()
        self.assertEqual([p.module for p in PL.REGISTRY.plugins], [a, b])           # ordre alphabétique, comme avant
        self.assertEqual(PL.REGISTRY.about, ['a_un', 'b_deux'])
        for m in (a, b):
            self.assertTrue(got[m].ok, got[m].error)
            self.assertEqual(getattr(got[m], 'depends', None), (), BEFORE)
            self.assertFalse(getattr(got[m], 'disabled', True), BEFORE)

    def test_load_module_alone_unchanged(self):
        a = self.make('seul')
        info = PL.load_module(a, self.dir)
        self.assertTrue(info.ok, info.error)
        self.assertEqual((info.name, info.version), ('seul', '1.0.0'))
        self.assertEqual(PL.REGISTRY.about, ['seul'])
        self.assertEqual(PL.REGISTRY.plugins, [])                                   # load_module ne le range pas
        self.assertTrue(hasattr(PL, 'OFF_KEY'), BEFORE)

    def test_api_mismatch_and_broken_plugin_still_reported(self):
        self.make('a_api', "'api': 99")
        b = self.make('b_casse', body='raise RuntimeError("cassé")')
        c = self.make('c_bon', "'depend': ['" + self.mod('b_casse') + "']")
        got = self.load()
        self.assertIn('API 99', got[self.mod('a_api')].error)
        self.assertIn('cassé', got[b].error)
        self.assertIn('en erreur', got[c].error, BEFORE)
        self.assertEqual(PL.REGISTRY.about, ['b_casse'])                           # seul b est entré dans register


class Depend(Base):
    def test_dependency_loaded_first_and_provides(self):
        prov = self.mod('z_fournisseur')
        client = self.make('a_client', f"'depend': {{'{prov}': '>=1.0'}}",
                           f"api.add_about('point:' + str(api.require('{prov}.point') is __import__('{prov}').POINT))")
        self.make('z_fournisseur', body=f"api.provide('{prov}.point', POINT)")
        got = self.load()
        self.assertTrue(got[client].ok, got[client].error)
        self.assertEqual(PL.REGISTRY.about, ['z_fournisseur', 'a_client', 'point:True'], BEFORE)
        self.assertEqual([p.module for p in PL.REGISTRY.plugins], [prov, client])  # ordre de chargement
        self.assertEqual(got[client].depends, (prov,))

    def test_dependency_seen_first_loads_in_search_order(self):
        prov = self.make('a_fournisseur', body=f"api.provide('{self.mod('a')}.x', 3)")
        client = self.make('b_client', f"'depend': ['{prov}']",
                           f"api.add_about('x=' + str(api.require('{self.mod('a')}.x')))")
        got = self.load()
        self.assertTrue(got[client].ok, got[client].error)
        self.assertEqual(PL.REGISTRY.about, ['a_fournisseur', 'b_client', 'x=3'])

    def test_missing_dependency_not_loaded_and_said(self):
        absent = self.mod('jamais_la')
        client = self.make('client', f"'depend': ['{absent}']")
        got = self.load()
        self.assertFalse(got[client].ok, BEFORE)
        self.assertIn(absent, got[client].error)
        self.assertIn('absent', got[client].error)
        self.assertEqual(PL.REGISTRY.about, [])                                     # register jamais appelée
        self.assertIn(got[client].error, self.options_line(got[client]))

    def test_dependency_too_old_refused(self):
        prov = self.make('a_vieux')
        client = self.make('b_client', f"'depend': {{'{prov}': '>=2.0'}}")
        got = self.load()
        self.assertTrue(got[prov].ok)
        self.assertIn('>=2.0', got[client].error, BEFORE)
        self.assertIn('1.0.0', got[client].error)
        self.assertEqual(PL.REGISTRY.about, ['a_vieux'])

    def test_circular_dependencies_refused(self):
        a, b = self.mod('a_un'), self.mod('b_deux')
        self.make('a_un', f"'depend': ['{b}']")
        self.make('b_deux', f"'depend': ['{a}']")
        got = self.load()
        for m in (a, b):
            self.assertIn('circulaire', got[m].error, BEFORE)
        self.assertEqual(PL.REGISTRY.about, [])

    def test_cycle_message_names_only_its_members(self):
        a, b, c = self.mod('a_un'), self.mod('b_deux'), self.mod('c_trois')
        self.make('a_un', f"'depend': ['{b}']")
        self.make('b_deux', f"'depend': ['{a}']")
        self.make('c_trois', f"'depend': ['{a}']")
        got = self.load()
        self.assertIn('circulaire', got[a].error, BEFORE)
        self.assertNotIn(c, got[a].error)
        self.assertIn(b, got[a].error)
        self.assertNotIn('circulaire', got[c].error)
        self.assertIn(f'dépend de {a}, en erreur', got[c].error)

    def test_dependency_without_version_blamed(self):
        a = self.mod('a_sansv')
        (self.dir / a).mkdir()
        (self.dir / a / '__init__.py').write_text("PLUGIN = {'api': 1}\ndef register(api):\n    pass\n",
                                                  encoding='utf-8')
        b = self.make('b_client', f"'depend': {{'{a}': '>=1'}}")
        got = self.load()
        self.assertIn('inconnue', got[b].error, BEFORE)
        self.assertNotIn('illisible', got[b].error)
        c = self.make('c_mal', f"'depend': {{'{a}': '=>1'}}")                     # la condition, elle, illisible
        self.assertIn('depend illisible', self.load()[c].error)

    def test_only_documented_keys(self):
        a = self.make('a_anglais', "'requires': '>=999', 'depends': ['absent_jamais']")
        got = self.load()
        self.assertTrue(got[a].ok, got[a].error)                                    # ni `requires` ni `depends`
        self.assertTrue(hasattr(PL, 'version_ok'), BEFORE)

    def test_failed_plugin_offers_nothing(self):
        p = self.mod('p')
        self.make('a_casse', body=f"api.provide('{p}', 1); raise RuntimeError('x')")
        c = self.make('c_libre', body=f"api.add_about('pris=' + str(api.require('{p}', None)))")
        got = self.load()
        self.assertTrue(got[c].ok)
        self.assertIn('pris=None', PL.REGISTRY.about, BEFORE)

    def test_chain_of_three(self):
        a, b = self.mod('c_base'), self.mod('b_milieu')
        self.make('a_haut', f"'depend': ['{b}']")
        self.make('b_milieu', f"'depend': ['{a}']")
        self.make('c_base')
        got = self.load()
        self.assertTrue(all(p.ok for p in got.values()), [p.error for p in got.values()])
        self.assertEqual(PL.REGISTRY.about, ['c_base', 'b_milieu', 'a_haut'], BEFORE)

    def options_line(self, info) -> str:
        from vectordrive.ui.options import OptionsDialog
        return OptionsDialog._plugin_line(info)


class Requiert(Base):
    def test_core_too_old_refused_with_a_clear_message(self):
        name = self.make('futur', "'requiert': {'vectordrive': '>=999.0'}")
        got = self.load()
        self.assertFalse(got[name].ok, BEFORE)
        from vectordrive import __version__
        self.assertIn('>=999.0', got[name].error)
        self.assertIn(__version__, got[name].error)
        self.assertEqual(PL.REGISTRY.about, [])

    def test_core_recent_enough_loads(self):
        a = self.make('a_dict', "'requiert': {'vectordrive': '>=1.0'}")
        b = self.make('b_texte', "'requiert': '1.0, <999'")
        c = self.make('c_trop', "'requiert': {'vectordrive': '>=999'}")
        got = self.load()
        self.assertTrue(got[a].ok and got[b].ok, (got[a].error, got[b].error))
        self.assertFalse(got[c].ok, BEFORE)                                         # dans la même recherche
        self.assertEqual(PL.REGISTRY.about, ['a_dict', 'b_texte'])

    def test_unreadable_requirement_refused(self):
        name = self.make('illisible', "'requiert': '>=abc'")
        self.assertIn('requiert illisible', self.load()[name].error, BEFORE)

    def test_version_ok(self):
        ok = getattr(PL, 'version_ok', None)
        self.assertIsNotNone(ok, BEFORE)
        self.assertTrue(ok('1.201.0', '>=1.140'))
        self.assertTrue(ok('1.140', '>=1.140.0'))                                  # zéros de fin
        self.assertFalse(ok('1.139.9', '>=1.140'))
        self.assertTrue(ok('2.0b1', '>=2.0,<3'))
        self.assertFalse(ok('3.0', '>=2.0,<3'))
        self.assertTrue(ok('1.81.0 (copie)', '==1.81'))
        self.assertTrue(ok('anything', '') and ok('x', '*'))
        self.assertTrue(ok('1.5', '1.2'))                                           # sans opérateur : minimum
        self.assertTrue(ok('2.0rc1', '>=2.0'))                                     # préversion : sa version
        self.assertTrue(ok('1.201.0', '>= 1.140 , < 2'))
        for bad in ('=>1.140', '=1.140', '~=1.2', '^1.2'):
            with self.assertRaises(ValueError, msg=bad):
                ok('1.201.0', bad)
        with self.assertRaises(ValueError):
            ok('', '>=1')


class ProvideRequire(Base):
    def api(self, module: str):
        return PL.Api(PL.REGISTRY, PL.PluginInfo(module=module))

    def test_provide_then_require(self):
        a, b = self.api(self.mod('a')), self.api(self.mod('b'))
        self.assertTrue(hasattr(a, 'provide') and hasattr(b, 'require'), BEFORE)
        obj = object()
        a.provide('essai.point', obj)
        self.assertIs(b.require('essai.point'), obj)
        a.provide('essai.point', 5)                                                 # le même plugin remplace
        self.assertEqual(b.require('essai.point'), 5)
        with self.assertRaises(ValueError):                                         # un autre : refusé
            b.provide('essai.point', 6)
        self.assertEqual(b.require('essai.point'), 5)

    def test_require_missing(self):
        b = self.api(self.mod('b'))
        self.assertTrue(hasattr(b, 'require'), BEFORE)
        with self.assertRaises(LookupError) as cm:
            b.require('essai.absent')
        self.assertIn('essai.absent', str(cm.exception))
        self.assertIsNone(b.require('essai.absent', None))
        self.assertEqual(b.require('essai.absent', 0), 0)

    def test_registry_reset_forgets(self):
        self.assertTrue(hasattr(PL.Api, 'provide'), BEFORE)
        self.api(self.mod('a')).provide('essai.oublie', 1)
        PL.REGISTRY.__init__()
        self.assertEqual(PL.REGISTRY.provided, {})


class Disabled(Base):
    def test_disabled_plugin_not_even_imported(self):
        off = self.make('a_eteint', body='raise RuntimeError("jamais")')
        dep = self.make('b_dependant', f"'depend': ['{off}']")
        on = self.make('c_allume')
        portable.settings().setValue(OFF_KEY, f'{off}; autre_absent')
        got = self.load()
        self.assertTrue(getattr(got[off], 'disabled', False), BEFORE)
        self.assertFalse(got[off].ok)
        self.assertEqual(got[off].error, '')                                       # pas une erreur
        self.assertNotIn(off, sys.modules)                                          # pas même importé
        self.assertIn('désactivé', got[dep].error)
        self.assertTrue(got[on].ok)
        self.assertEqual(PL.REGISTRY.about, ['c_allume'])
        self.assertEqual([p.module for p in PL.REGISTRY.plugins], [off, dep, on])

    def test_calculation_processes_keep_the_list_read_at_start(self):
        """Un processus de calcul (fils multiprocessing) reprend la liste lue par le premier `load` du processus
        principal, même si F10 l'a changée depuis : décocher vaut partout au démarrage suivant."""
        import types
        from unittest import mock
        name = self.make('calcul')
        PL.load([self.dir], force=True)                                             # processus principal
        self.assertEqual(os.environ.get(SEEN), f'{os.getpid()}|', BEFORE)
        portable.settings().setValue(OFF_KEY, name)                                 # décoché pendant la séance
        child = types.SimpleNamespace(pid=os.getpid())
        PL.REGISTRY.__init__()
        with mock.patch('multiprocessing.parent_process', return_value=child):
            got = self.load()
        self.assertTrue(got[name].ok, 'processus de calcul : liste relue au lieu de celle du démarrage')
        os.environ[SEEN] = f'{os.getpid()}|{name}'                                  # l'inverse
        portable.settings().remove(OFF_KEY)
        PL.REGISTRY.__init__()
        with mock.patch('multiprocessing.parent_process', return_value=child):
            self.assertTrue(self.load()[name].disabled)
        PL.REGISTRY.__init__()
        with mock.patch('multiprocessing.parent_process',                          # pas son parent : relu
                        return_value=types.SimpleNamespace(pid=os.getpid() + 1)):
            self.assertTrue(self.load()[name].ok)
        PL.REGISTRY.__init__()
        self.assertTrue(self.load()[name].ok)                                       # processus principal : relu

    def test_real_children_and_grandchildren_keep_the_list(self):
        """De vrais processus (spawn, comme `core.workers`) : fils et petit-fils (un pool lancé depuis un processus de
        calcul) gardent la liste lue au démarrage, même changée ensuite dans F10."""
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        self.assertTrue(hasattr(PL, '_off_for_load'), BEFORE)
        old, new = self.mod('ancien'), self.mod('neuf')
        s = portable.settings()
        s.setValue(OFF_KEY, old)
        s.sync()
        self.assertEqual(PL._off_for_load(), {old})                                # le load du démarrage
        s.setValue(OFF_KEY, new)                                                    # F10 › OK pendant la séance
        s.sync()
        m = _canonical()
        with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context('spawn')) as ex:
            got = ex.submit(m.child_off).result(timeout=90)
            nested = ex.submit(m.grandchild_off).result(timeout=150)
        self.assertEqual(got, [old])
        self.assertEqual(nested, [old], 'pool lancé d’un processus de calcul : profil relu')

    def test_install_reenables(self):
        import zipfile
        name = self.make('ajoute')
        arc = self.dir / 'p.zip'
        with zipfile.ZipFile(arc, 'w') as z:
            z.write(self.dir / name / '__init__.py', f'{name}/__init__.py')
        dest = self.dir / 'user'
        portable.settings().setValue(OFF_KEY, f'{name};autre')
        self.assertEqual(PL.install(arc, dest), [name])
        self.assertEqual(PL.disabled_names(), {'autre'}, BEFORE)
        PL.load([dest], force=True)
        self.assertTrue({p.module: p for p in PL.REGISTRY.plugins}[name].ok)

    def test_disabled_names(self):
        f = getattr(PL, 'disabled_names', None)
        self.assertIsNotNone(f, BEFORE)
        s = QSettings(str(self.dir / 'r.ini'), QSettings.Format.IniFormat)
        self.assertEqual(f(s), set())
        s.setValue(OFF_KEY, ' a ;b;; c')
        self.assertEqual(f(s), {'a', 'b', 'c'})


class OptionsPage(Base):
    def dialog(self, settings):
        from vectordrive.ui.options import OptionsDialog
        dlg = OptionsDialog(settings, page='Plugins')
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_one_box_per_plugin_written_at_ok(self):
        un, deux, trois = self.mod('un'), self.mod('deux'), self.mod('trois')
        PL.REGISTRY.plugins[:] = [PL.PluginInfo(module=un, name='Un', version='1.0')]
        try:
            PL.REGISTRY.plugins += [PL.PluginInfo(module=deux, name=deux, disabled=True),
                                    PL.PluginInfo(module=trois, name='Trois', version='2.0',
                                                  error=f'dépend de {un}, en erreur', depends=(un,))]
        except TypeError:
            self.fail(BEFORE)
        s = QSettings(str(self.dir / 'options.ini'), QSettings.Format.IniFormat)
        s.setValue(OFF_KEY, f'ancien;{deux}')
        dlg = self.dialog(s)
        boxes = {b.text(): b for b in dlg.findChildren(QCheckBox, 'pluginActive')}
        self.assertEqual(len(boxes), 3, BEFORE)
        texts = sorted(boxes)
        self.assertTrue(any(t.startswith('Un 1.0') for t in texts), texts)
        self.assertTrue(any(deux in t and 'désactivé' in t for t in texts), texts)
        self.assertTrue(any(t.startswith('Trois 2.0') and 'erreur' in t for t in texts), texts)
        self.assertEqual({m: b.isChecked() for m, b in dlg.plugin_boxes.items()}, {un: True, deux: False, trois: True})
        self.assertIn(dlg._keep_plugins_off, dlg.on_accept)
        dlg.plugin_boxes[un].setChecked(False)
        dlg.plugin_boxes[deux].setChecked(True)
        dlg._keep_plugins_off()
        self.assertEqual(PL.disabled_names(s), {'ancien', un})                     # l'ancien, absent, reste
        dlg.plugin_boxes[un].setChecked(True)
        dlg._keep_plugins_off()
        self.assertEqual(s.value(OFF_KEY), 'ancien')
        s.remove(OFF_KEY)
        dlg._keep_plugins_off()
        self.assertFalse(s.contains(OFF_KEY))                                       # aucun : réglage retiré

    def test_reopened_in_the_same_session_keeps_the_choice(self):
        un = self.mod('un')
        PL.REGISTRY.plugins[:] = [PL.PluginInfo(module=un, name='Un', version='1.0')]
        s = QSettings(str(self.dir / 'o.ini'), QSettings.Format.IniFormat)
        d1 = self.dialog(s)
        self.assertIn(un, getattr(d1, 'plugin_boxes', {}), BEFORE)
        d1.plugin_boxes[un].setChecked(False)
        d1._keep_plugins_off()
        d2 = self.dialog(s)                                                         # F10 rouverte, même séance
        self.assertFalse(d2.plugin_boxes[un].isChecked())                           # le réglage, pas le démarrage
        d2._keep_plugins_off()
        self.assertEqual(PL.disabled_names(s), {un})

    def test_add_plugin_of_a_disabled_one(self):
        import zipfile
        from PySide6.QtWidgets import QLabel
        name = self.make('remis')
        arc = self.dir / 'r.zip'
        with zipfile.ZipFile(arc, 'w') as z:
            z.write(self.dir / name / '__init__.py', f'{name}/__init__.py')
        PL.REGISTRY.plugins[:] = [PL.PluginInfo(module=name, name=name, disabled=True)]
        s = portable.settings()
        s.setValue(OFF_KEY, name)
        dest = self.dir / 'user'
        from unittest import mock
        with mock.patch.object(PL, 'user_dir', lambda: dest):
            dlg = self.dialog(s)
            self.assertFalse(getattr(dlg, 'plugin_boxes', {name: None})[name].isChecked(), BEFORE)
            self.assertEqual(dlg.add_plugin(str(arc)), [name])
        self.assertIn('réactivé', dlg.findChild(QLabel, 'pluginStatus').text())
        self.assertTrue(dlg.plugin_boxes[name].isChecked())
        dlg._keep_plugins_off()                                                     # OK ne le décoche pas de nouveau
        self.assertNotIn(name, PL.disabled_names(s))

    def test_line_says_what_it_depends_on(self):
        from vectordrive.ui.options import OptionsDialog
        line = getattr(OptionsDialog, '_plugin_line', None)
        self.assertIsNotNone(line, BEFORE)
        self.assertEqual(line(PL.PluginInfo(module='m', name='Nom', version='1.2', depends=('base',))),
                         'Nom 1.2 — dépend de base')
        self.assertEqual(line(PL.PluginInfo(module='m', name='Nom', version='1.2')), 'Nom 1.2')

    def test_no_plugin_still_says_so(self):
        dlg = self.dialog(QSettings(str(self.dir / 'vide.ini'), QSettings.Format.IniFormat))
        self.assertEqual(dlg.findChildren(QCheckBox, 'pluginActive'), [])
        self.assertEqual(getattr(dlg, 'plugin_boxes', None), {}, BEFORE)


class Documented(unittest.TestCase):
    def test_moved_out_of_proposed(self):
        t = (ROOT / 'docs' / 'plugins_api.md').read_text(encoding='utf-8')
        i = t.index('## 10. Proposé')
        available, proposed = t[:i], t[i:]
        for word in ("'requiert'", "'depend'", 'plugins/desactives', 'api.provide(', 'api.require(',
                     'vectordrive.plugins.version_ok', '### 5.12'):
            self.assertIn(word, available, BEFORE)
        self.assertNotIn('api.provide', proposed)
        self.assertNotIn("'requiert'", proposed)
        self.assertNotIn('Il n’est pas aujourd’hui de case', available)
        self.assertNotIn('Il n’y a pas aujourd’hui de case', available)


if __name__ == '__main__':
    unittest.main()
