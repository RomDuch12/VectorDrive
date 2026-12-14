"""Round « rapi » (demande du 05/12 : « Rédiger une doc api complete pour le développement de plugins indépendants
(entrée F10, boutons rubans, panels,...). Leur allocation de droits et ressources doit être parfaitement encadrée. ») :
`docs/plugins_api.md`, la référence de l'API des plugins. Garde-fous contre la dérive entre la doc et le code :
chaque nom cité comme disponible existe vraiment (méthodes de `Api`, noms `vectordrive.…`, attributs de la fenêtre,
variables d'environnement), chaque méthode publique de `Api` est documentée, les noms de la partie « Proposé »
n'existent pas encore, les exemples Python se compilent et le plugin du démarrage rapide se charge et écrit un
programme."""
import importlib
import os
import pathlib
import re
import tempfile
import types
import unittest
from tests._source import window_source  # la fenêtre : main_window.py et mainwin/*.py

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rapi.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from vectordrive import plugins  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOC = ROOT / 'docs' / 'plugins_api.md'
PROPOSED = '## 10. Proposé (pas encore disponible)'


def text() -> str:
    return DOC.read_text(encoding='utf-8')


def parts() -> tuple[str, str]:
    """(partie disponible, partie « Proposé ») : la partie proposée va de son titre au titre suivant de même niveau."""
    t = text()
    i = t.index(PROPOSED)
    j = t.find('\n## ', i + len(PROPOSED))
    j = len(t) if j < 0 else j
    return t[:i] + t[j:], t[i:j]


def api_instance():
    return plugins.Api(plugins.Registry(), plugins.PluginInfo(module='essai_rapi'))


def resolve(dotted: str) -> bool:
    """Le nom pointé `vectordrive.a.b.C.d` existe-t-il : le plus long module importable, puis les attributs (un champ
    de dataclass compte) ?"""
    parts_ = dotted.split('.')
    for k in range(len(parts_), 0, -1):
        try:
            obj = importlib.import_module('.'.join(parts_[:k]))
        except ImportError:
            continue
        for name in parts_[k:]:
            fields = getattr(obj, '__dataclass_fields__', None) or {}
            if hasattr(obj, name):
                obj = getattr(obj, name)
            elif name in fields:
                obj = None
            else:
                return False
        return True
    return False


def python_blocks(t: str) -> list[str]:
    return re.findall(r'```python\n(.*?)```', t, re.S)


class DocExists(unittest.TestCase):
    def test_doc_is_there_and_linked(self):
        self.assertTrue(DOC.is_file(), 'docs/plugins_api.md absent')
        t = text()
        self.assertGreater(len(t), 20000)
        self.assertIn(PROPOSED, t)
        for word in ('register(api)', 'PLUGIN', 'VECTORDRIVE_NO_PLUGINS', 'F10', 'ruban', 'panneau', 'Droits'):
            self.assertIn(word, t)
        self.assertIn('plugins_api.md', (ROOT / 'docs' / 'ARCHITECTURE.md').read_text(encoding='utf-8'))


class NamesExist(unittest.TestCase):
    def test_every_api_method_is_documented(self):
        available, _ = parts()
        public = [n for n in dir(plugins.Api) if not n.startswith('_') and callable(getattr(plugins.Api, n))]
        self.assertGreater(len(public), 30)
        missing = [n for n in public if f'api.{n}(' not in available]
        self.assertEqual(missing, [], 'méthodes de Api sans documentation')

    def test_every_api_name_cited_exists(self):
        available, _ = parts()
        api = api_instance()
        cited = set(re.findall(r'\bapi\.([a-z_]+)', available)) | set(re.findall(r'\bApi\.([a-z_]+)', available))
        self.assertIn('add_action', cited)
        self.assertEqual(sorted(n for n in cited if not hasattr(api, n)), [], 'noms d’API cités qui n’existent pas')

    def test_every_dotted_name_cited_exists(self):
        available, _ = parts()
        cited = set(re.findall(r'`(vectordrive(?:\.[A-Za-z_][A-Za-z0-9_]*)+)', available))
        self.assertIn('vectordrive.plugins.Api', cited)
        self.assertEqual(sorted(n for n in cited if not resolve(n)), [], 'noms vectordrive.… cités introuvables')

    def test_every_window_attribute_cited_exists(self):
        available, _ = parts()
        from vectordrive.ui.main_window import MainWindow
        src = window_source()
        cited = set(re.findall(r'\bwindow\.([A-Za-z_][A-Za-z0-9_]*)', available))
        self.assertIn('push_undo', cited)
        lost = [n for n in cited if not hasattr(MainWindow, n)
                and not re.search(rf'(def {n}\(|self\.{n}\s*[:=])', src)]
        self.assertEqual(sorted(lost), [], 'attributs de la fenêtre cités introuvables')

    def test_every_environment_variable_cited_exists(self):
        available, _ = parts()
        src = ''.join(p.read_text(encoding='utf-8', errors='replace')
                      for p in [*(ROOT / 'vectordrive').rglob('*.py'), ROOT / 'VectorDrive.py'])
        cited = set(re.findall(r'\b(VECTORDRIVE_[A-Z_]+)', available))
        self.assertIn('VECTORDRIVE_PLUGINS', cited)
        self.assertEqual(sorted(v for v in cited if v not in src), [])

    def test_proposed_names_do_not_exist_yet(self):
        _, proposed = parts()
        api = api_instance()
        names = set(re.findall(r'\bapi\.([a-z_]+)\(', proposed))
        self.assertGreater(len(names), 3)
        self.assertEqual(sorted(n for n in names if hasattr(api, n)), [],
                         'un nom proposé existe : le passer dans la partie disponible')


class Examples(unittest.TestCase):
    def test_python_examples_compile(self):
        blocks = python_blocks(text())
        self.assertGreater(len(blocks), 8)
        for i, code in enumerate(blocks):
            compile(code, f'plugins_api.md:bloc{i}', 'exec')

    def test_quick_start_plugin_registers_and_writes(self):
        code = next(b for b in python_blocks(text()) if b.startswith('# demo_cnc/__init__.py'))
        mod = types.ModuleType('demo_cnc')
        exec(compile(code, 'demo_cnc/__init__.py', 'exec'), mod.__dict__)
        self.assertEqual(mod.PLUGIN['api'], plugins.API_VERSION)
        reg = plugins.Registry()
        mod.register(plugins.Api(reg, plugins.PluginInfo(module='demo_cnc', name='Démo CNC')))
        self.assertIn('demo_gcode', reg.posts)
        self.assertEqual([m.key for m in reg.machines], ['demo_fraiseuse'])
        self.assertEqual([(a.key, a.posts) for a in reg.actions], [('demo_cnc_hello', ('demo_fraiseuse',))])
        self.assertEqual([p.key for p in reg.panels], ['demo_cnc_panneau'])
        from vectordrive.cam.model import CamSetup, CamTool, Move, Toolpath
        tool = CamTool(id='t1', number=3)
        setup = CamSetup(tools=[tool])
        tp = Toolpath(op_id='o1', tool_id='t1',
                      moves=[Move('rapid', 0.0, 0.0, 5.0), Move('feed', 10.0, 0.0, -0.2)])
        res = reg.posts['demo_gcode'][1]([tp], setup, title='Essai')
        self.assertIn('T3 M6', res.text)
        self.assertIn('G1 X10.000 Y0.000 Z-0.200', res.text)
        self.assertTrue(res.text.rstrip().endswith('%'))


if __name__ == '__main__':
    unittest.main()
