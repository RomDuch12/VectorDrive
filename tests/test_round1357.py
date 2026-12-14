"""Round rmod (demande du 14/12 : « rend robuste la modularité programme pour maintenance ciblée allégée et
efficace ») : `ui/main_window.py` découpé par sujet en classes mixin `ui/mainwin/<sujet>.py` (outil split_mw.py),
sans rien changer.

Invariants durables (un round ordinaire qui ajoute, retire ou déplace une méthode ne les casse pas ; aucune liste
de membres ni aucun texte de méthode figé ici) :
- chaque nom n'est défini qu'à un endroit entre `MainWindow` et les mixins (sauf les relais d'historique) ;
- les mixins viennent avant `QMainWindow`, dérivent d'`object` seul, n'ont ni `__init__` ni `Signal` ;
- les méthodes virtuelles de Qt (`closeEvent`, `eventFilter`…) restent dans `MainWindow` ;
- taille des modules bornée (règle ci-dessous) ;
- imports relatifs des modules de mainwin résolus ;
- les essais qui lisent le texte de la fenêtre ou remplacent un nom de son module passent par `tests/_source.py` ;
- dossiers retenus par fenêtre (`pathmemory`) : même clé pour une méthode rangée dans mainwin ;
- la fenêtre se construit et ses commandes rangées à part tournent."""
import ast
import importlib
import importlib.util
import os
import pathlib
import re
import tempfile
import types
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmod.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
UI = ROOT / 'vectordrive' / 'ui'
PKG = UI / 'mainwin'
#: RÈGLE : aucun module de la fenêtre (main_window.py, mainwin/*.py) ne dépasse 2 000 lignes ; à l'approche, ranger
#: les méthodes neuves dans un module de sujet (ou en créer un) plutôt que relever la borne. Seule exception : le
#: module qui ne porte que `_build_actions` (la table des actions, une méthode d'un seul tenant) : 3 000 lignes.
MAX_LINES = 2000
MAX_LINES_BUILD_ACTIONS = 3000
#: attributs que Python pose sur toute classe
CLASS_DUNDERS = {'__module__', '__doc__', '__qualname__', '__dict__', '__weakref__', '__firstlineno__',
                 '__static_attributes__', '__annotations__', '__orig_bases__'}


def mixin_files():
    return sorted(p for p in PKG.glob('*.py') if p.stem not in ('__init__', '_shared'))


def lines(p):
    return len(p.read_text(encoding='utf-8').splitlines())


class TestLayout(unittest.TestCase):
    def test_modules_are_bounded(self):
        files = [UI / 'main_window.py'] + sorted(PKG.glob('*.py'))
        big = {}
        for p in files:
            members = [n.name for c in ast.parse(p.read_text(encoding='utf-8')).body if isinstance(c, ast.ClassDef)
                       for n in c.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            cap = MAX_LINES_BUILD_ACTIONS if members == ['_build_actions'] else MAX_LINES
            if lines(p) > cap:
                big[p.name] = (lines(p), cap)
        self.assertEqual(big, {}, 'module trop long : ranger par sujet (règle en tête de cet essai)')

    def test_each_name_is_defined_once_and_mixins_come_first(self):
        from vectordrive.ui import mainwin
        from vectordrive.ui.main_window import MainWindow
        self.assertTrue(mainwin.MIXINS)
        mro = MainWindow.__mro__
        self.assertEqual(mro[1:1 + len(mainwin.MIXINS)], mainwin.MIXINS)       # avant QMainWindow
        self.assertLess(mro.index(mainwin.MIXINS[-1]), mro.index(QMainWindow))
        seen = {}
        twice = []
        for cls in (MainWindow,) + mainwin.MIXINS:
            for name in vars(cls):
                if name in CLASS_DUNDERS:
                    continue
                if name in seen and not (cls is not MainWindow and seen[name] is MainWindow
                                         and getattr(vars(MainWindow)[name], '__wrapped__', None)
                                         is vars(cls)[name]):
                    twice.append((name, seen[name].__name__, cls.__name__))
                seen.setdefault(name, cls)
        self.assertEqual(twice, [])                       # seuls les relais d'historique des volumes (`_with_history`)
        files = {p.stem for p in mixin_files()}
        self.assertEqual({c.__module__.rsplit('.', 1)[1] for c in mainwin.MIXINS}, files)

    def test_mixins_hold_methods_only(self):
        """Ni `__init__`, ni `Signal`, ni autre base : l'état et les signaux de la fenêtre restent dans
        `MainWindow`, la construction aussi."""
        from vectordrive.ui import mainwin
        for cls in mainwin.MIXINS:
            self.assertEqual(cls.__bases__, (object,), cls)
            self.assertNotIn('__init__', vars(cls), cls)
            self.assertNotIn('__init_subclass__', vars(cls), cls)
            sig = [n for n, v in vars(cls).items() if isinstance(v, Signal)]
            self.assertEqual(sig, [], cls)

    def test_qt_virtual_methods_stay_in_main_window(self):
        """Un nom de `QMainWindow` (et de ses bases) défini dans un mixin serait masqué ou masquerait Qt selon
        l'ordre : ils restent tous dans `MainWindow`."""
        from vectordrive.ui import mainwin
        qt = {n for n in dir(QMainWindow) if not (n.startswith('__') and n.endswith('__'))}
        found = [(cls.__name__, n) for cls in mainwin.MIXINS for n in vars(cls) if n in qt]
        self.assertEqual(found, [])
        from vectordrive.ui.main_window import MainWindow
        self.assertIn('closeEvent', vars(MainWindow))

    def test_history_relays_still_wrap_the_commands(self):
        from vectordrive.core.history3d import RECORDED
        from vectordrive.ui.main_window import MainWindow
        for name in RECORDED:
            relay = vars(MainWindow)[name]                                  # posé par `_with_history`
            self.assertEqual(relay.__wrapped__.__name__, name)

    def test_local_relative_imports_point_to_the_same_modules(self):
        """Un module de mainwin est un cran plus bas que main_window.py : chaque import relatif (en tête et dans les
        méthodes) a un point de plus ; chacun doit désigner un module qui existe."""
        bad = []
        for p in sorted(PKG.glob('*.py')):
            for node in ast.walk(ast.parse(p.read_text(encoding='utf-8'))):
                if not isinstance(node, ast.ImportFrom) or not node.level:
                    continue
                base = importlib.util.resolve_name('.' * node.level + (node.module or ''), 'vectordrive.ui.mainwin')
                if importlib.util.find_spec(base) is None:
                    bad.append((p.name, node.lineno, base))
                    continue
                if node.module is None:
                    pkg = importlib.import_module(base)
                    for a in node.names:
                        if not hasattr(pkg, a.name) and importlib.util.find_spec(f'{base}.{a.name}') is None:
                            bad.append((p.name, node.lineno, f'{base}.{a.name}'))
        self.assertEqual(bad, [])


def aliases_of_window_module(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module == 'vectordrive.ui' and not n.level:
            out |= {a.asname or a.name for a in n.names if a.name == 'main_window'}
        elif isinstance(n, ast.Import):
            out |= {a.asname for a in n.names if a.name == 'vectordrive.ui.main_window' and a.asname}
    return out


class TestTexts(unittest.TestCase):
    def test_window_source_is_the_whole_window(self):
        from tests._source import window_files, window_source
        src = window_source()
        files = window_files()
        self.assertEqual(files[0], UI / 'main_window.py')
        self.assertEqual(len(files), len(list(PKG.glob('*.py'))) + 1)
        for p in files:
            self.assertIn(p.read_text(encoding='utf-8'), src)
        self.assertIn('class MainWindow(', src)

    def test_no_test_reads_main_window_text_directly(self):
        """Lire `main_window.py` seul, `inspect.getsource` du module, ou remplacer un nom de son module
        (`mock.patch('vectordrive.ui.main_window.X'…)`, `mock.patch.object(<alias du module>, …)`,
        `setattr`, `patch.multiple`) ne voit plus les méthodes rangées dans mainwin : `tests/_source.py`."""
        me = pathlib.Path(__file__).name
        found = []
        for p in sorted((ROOT / 'tests').rglob('*.py')):
            if p.name in ('_source.py', me):
                continue
            t = p.read_text(encoding='utf-8', errors='replace')
            if 'main_window' not in t:
                continue
            try:
                aliases = aliases_of_window_module(ast.parse(t))
            except SyntaxError:
                aliases = set()
            al = '|'.join(re.escape(a) for a in sorted(aliases | {'vectordrive.ui.main_window'}))
            rxs = [r"main_window\.py['\"]\)*\.read_(?:text|bytes)", r'open\([^)\n]*main_window\.py',
                   rf'getsource(?:lines)?\(\s*(?:{al})\s*\)', r"patch\(\s*'vectordrive\.ui\.main_window\.\w+'",
                   rf'patch\.object\(\s*(?:{al})\s*,', rf'setattr\(\s*(?:{al})\s*,',
                   rf"patch\.multiple\(\s*(?:{al}|'vectordrive\.ui\.main_window')\s*,", r'^\s*@window_patch\(']
            found += [(p.name, m.group(0)) for rx in rxs for m in re.finditer(rx, t, flags=re.M)]
        self.assertEqual(found, [])

    def test_window_patch_reaches_every_module(self):
        from tests._source import window_modules, window_patch
        mods = [m for m in window_modules() if hasattr(m, 'QMessageBox')]
        self.assertGreater(len(mods), 1)
        with window_patch('QMessageBox') as box:
            self.assertTrue(all(m.QMessageBox is box for m in mods))
        from PySide6.QtWidgets import QMessageBox
        self.assertTrue(all(m.QMessageBox is QMessageBox for m in mods))
        with window_patch('QMessageBox', return_value=7) as box:             # comme mock.patch(…, return_value=)
            self.assertEqual(mods[-1].QMessageBox(), 7)
        sentinel = object()
        with window_patch('QMessageBox', sentinel) as box:                   # comme mock.patch(…, new)
            self.assertIs(box, sentinel)
            self.assertTrue(all(m.QMessageBox is sentinel for m in mods))


class TestBehaviour(unittest.TestCase):
    def test_folder_memory_key_unchanged_for_moved_methods(self):
        """Dossiers retenus par fenêtre (`pathmemory`) : la clé vient du module et de la fonction qui ouvre la
        boîte ; une méthode rangée dans mainwin garde la clé de `MainWindow`."""
        from vectordrive.ui import pathmemory

        def frame(mod, qual):
            code = types.SimpleNamespace(co_qualname=qual, co_name=qual.rsplit('.', 1)[-1], co_filename='x.py')
            return types.SimpleNamespace(f_code=code, f_globals={'__name__': mod})
        old = pathmemory.key_of('open', 'Ouvrir', frame('vectordrive.ui.main_window', 'MainWindow.some_dialog'))
        new = pathmemory.key_of('open', 'Ouvrir', frame('vectordrive.ui.mainwin.files', 'FilesMixin.some_dialog'))
        self.assertEqual(new, old)
        inner = pathmemory.key_of('save', 'X', frame('vectordrive.ui.mainwin.export',
                                                      'ExportMixin.save_it.<locals>.ask'))
        self.assertEqual(inner, pathmemory.key_of('save', 'X', frame('vectordrive.ui.main_window',
                                                                     'MainWindow.save_it.<locals>.ask')))
        other = pathmemory.key_of('open', 'Ouvrir', frame('vectordrive.ui.cam_panel', 'CamPanel.some_dialog'))
        self.assertNotEqual(other, old)

    def test_window_builds_and_runs_commands_kept_in_mixins(self):
        from vectordrive.ui import mainwin
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            self.assertIsInstance(w, QMainWindow)
            self.assertTrue(w.A)                                # table des actions (une méthode d'un mixin)
            w.new_document()
            n = len(w.undo_labels())
            w.push_undo()
            self.assertEqual(len(w.undo_labels()), n + 1)
            ran = [name for name in ('select_all', 'refresh_favorites') if hasattr(w, name)]
            for name in ran:
                getattr(w, name)()
            owners = {type(w).__mro__[i] for i in range(len(type(w).__mro__))
                      for name in ('new_document', 'push_undo') if name in vars(type(w).__mro__[i])}
            self.assertTrue(owners & set(mainwin.MIXINS) or owners == {MainWindow})
        finally:
            w.modified = False
            w.close()
            w.deleteLater()
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
