"""Round rcible (demande du 14/12 : « rend robuste la modularité programme pour maintenance ciblée allégée et
efficace ») — `outils/essais_cibles.py` donne, pour des fichiers modifiés, les essais à lancer (graphe d'import
statique, essais qui lisent le texte d'un fichier, essais qui citent une fonction modifiée), en liste ordonnée et
bornée ; `docs/maintenance.md` porte la carte des modules du paquet, que cet essai garde à jour :
- tout module de `vectordrive/` figure dans la carte (ou dans un dossier décrit en bloc, comme `ui/mainwin/*`), et
  la carte ne nomme aucun module disparu ; les chemins cités à la main existent ;
- sur un dépôt fabriqué : un changement de fonction trouve d'abord l'essai qui importe le module et cite la fonction,
  puis l'homonyme, puis l'essai à deux pas ; un fichier d'un dossier parcouru par un module d'aide de `tests/`
  (découpage de la fenêtre en `ui/mainwin/*.py`) trouve l'essai qui l'importe ; un fichier de données trouve l'essai
  qui le lit et celui qui importe son lecteur ; un chemin de dossier temporaire ne lie pas ;
- sur le vrai dépôt : chaque essai qui lit `main_window.py` par son chemin est trouvé pour ce fichier."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcible.ini'))

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'outils'))

import essais_cibles as EC  # noqa: E402

#: le dépôt fabriqué : chemin → texte ; `GEO_APRES` remplace `aire` dans l'arbre d'après
DEPOT = {
    'vectordrive/__init__.py': '"""Le paquet."""\n',
    'vectordrive/core/__init__.py': '',
    'vectordrive/core/geo.py': '"""Géométrie (demande du 01/01 : « des aires »). Seconde phrase."""\n\n\n'
                               'def aire(a, b):\n    return a * b\n\n\ndef perimetre(a, b):\n    return 2 * (a + b)\n',
    'vectordrive/ui/__init__.py': '',
    'vectordrive/ui/fenetre.py': '"""La fenêtre."""\nfrom ..core import geo\n\n\nclass Fenetre:\n'
                                 '    def ouvrir(self):\n        return geo.perimetre(1, 2)\n',
    'vectordrive/ui/mainwin/__init__.py': '',
    'vectordrive/ui/mainwin/fictif.py': 'class FichiersMixin:\n    def enregistrer(self):\n        return 1\n',
    'vectordrive/textes.py': '"""« Textes. Lus » par le module. Suite."""\nimport pathlib\n\n'
                             "FICHIER = pathlib.Path(__file__).parent / 'ressources' / 'textes.json'\n",
    'vectordrive/ressources/textes.json': '{}\n',
    'tests/__init__.py': '',
    'tests/_source.py': 'import pathlib\n\nROOT = pathlib.Path(__file__).resolve().parents[1]\n\n\n'
                        'def texte_fenetre():\n'
                        "    morceaux = [(ROOT / 'vectordrive' / 'ui' / 'fenetre.py').read_text(encoding='utf-8')]\n"
                        "    for p in sorted((ROOT / 'vectordrive' / 'ui' / 'mainwin').glob('*.py')):\n"
                        "        morceaux.append(p.read_text(encoding='utf-8'))\n"
                        "    return '\\n'.join(morceaux)\n",
    'tests/test_round1.py': 'from vectordrive.core import geo\n\n\ndef test():\n    assert geo.aire(2, 3) == 6\n',
    'tests/test_round2.py': 'from vectordrive.ui.fenetre import Fenetre\n\n\ndef test():\n'
                            '    assert Fenetre().ouvrir() == 6\n',
    'tests/test_round3.py': 'from tests._source import texte_fenetre\n\n\ndef test():\n'
                            "    assert 'enregistrer' in texte_fenetre()\n",
    'tests/test_round4.py': "def test():\n    assert getattr(object, 'aire', None) is None\n",
    'tests/test_round5.py': 'import pathlib\nimport tempfile\n\nROOT = pathlib.Path(__file__).parent\n\n\n'
                            'def test():\n    tmp = pathlib.Path(tempfile.mkdtemp())\n'
                            "    (tmp / 'geo.py').write_text('', encoding='utf-8')\n",
    'tests/test_round6.py': 'import pathlib\n\nROOT = pathlib.Path(__file__).resolve().parents[1]\n\n\n'
                            "def test():\n    assert list((ROOT / 'vectordrive').rglob('*.py'))\n",
    'tests/test_round7.py': 'import subprocess\nimport sys\n\n\ndef test():\n'
                            "    subprocess.run([sys.executable, '-m', 'pyflakes', 'vectordrive'])\n",
    'tests/test_round8.py': 'from vectordrive import textes\n\n\ndef test():\n    assert textes.FICHIER\n',
    'tests/test_round9.py': 'import json\nimport pathlib\n\nROOT = pathlib.Path(__file__).resolve().parents[1]\n\n\n'
                            "def test():\n    json.loads((ROOT / 'vectordrive' / 'ressources' / 'textes.json')"
                            ".read_text(encoding='utf-8'))\n",
    'tests/test_round10.py': 'import pathlib\n\nROOT = pathlib.Path(__file__).parent\n'
                             "FAUX = {'vectordrive/core/geo.py': '', 'vectordrive/x.py': '', 'vectordrive/y.py': ''}\n",
    'tests/test_round11.py': 'import pathlib\n\nROOT = pathlib.Path(__file__).resolve().parents[1]\n\n\n'
                             "def test():\n    (ROOT / 'docs' / 'maintenance.md').read_text(encoding='utf-8')\n",
    'docs/maintenance.md': '# Carte\n\n| Module | Rôle |\n|---|---|\n| `__init__.py` | x |\n'
                           '| `core/__init__.py` | x |\n| `core/geo.py` | x |\n| `ui/__init__.py` | x |\n'
                           '| `ui/fenetre.py` | x |\n| `textes.py` | x |\n\n| Dossier | Rôle |\n|---|---|\n'
                           '| `ui/mainwin/*` | x |\n\n<!-- carte:debut -->\n<!-- carte:fin -->\n',
}
GEO_APRES = ('def aire(a, b):\n    return a * b\n', 'def aire(a, b):\n    return float(a) * b\n')


def fabriquer(racine: pathlib.Path, apres: bool = True) -> pathlib.Path:
    for rel, texte in DEPOT.items():
        if apres and rel == 'vectordrive/core/geo.py':
            texte = texte.replace(*GEO_APRES)
        p = racine / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texte, encoding='utf-8')
    return racine


def noms(res: dict) -> list:
    return [e for e, _p, _r in res['essais']]


def raisons(res: dict, essai: str) -> str:
    return ' ; '.join(next(r for e, _p, r in res['essais'] if e == essai))


class Fabrique(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dossier = pathlib.Path(tempfile.mkdtemp(prefix='rcible_'))
        cls.apres = fabriquer(cls.dossier / 'apres')
        cls.avant = fabriquer(cls.dossier / 'avant', apres=False)
        cls.depot = EC.Depot(cls.apres)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dossier, ignore_errors=True)

    def test_function_change_order(self):
        rels, nm, note, ajoutes = EC.changements(self.depot, avant=self.avant)
        self.assertEqual(rels, ['vectordrive/core/geo.py'])
        self.assertEqual(nm, {'vectordrive/core/geo.py': ['aire']})
        self.assertEqual((note, ajoutes), ('', set()))
        res = EC.cibler(self.depot, rels, nm)
        # importe le module et cite la fonction (320), cite seulement (homonyme, 90), importe à deux pas (40)
        self.assertEqual(noms(res), ['tests.test_round1', 'tests.test_round4', 'tests.test_round2'])
        self.assertIn('cite aire', raisons(res, 'tests.test_round1'))
        self.assertIn('homonyme', raisons(res, 'tests.test_round4'))
        self.assertIn('dépend de core/geo.py (2 pas, par ui.fenetre)', raisons(res, 'tests.test_round2'))
        self.assertNotIn('tests.test_round5', noms(res), 'un chemin de dossier temporaire ne lie pas')
        self.assertNotIn('tests.test_round10', noms(res), 'les clés d’un dépôt fabriqué ne sont pas lues')
        self.assertEqual(res['paquet'], ['tests.test_round7'])
        self.assertIn('tests.test_round6', res['ecartes'])
        self.assertNotIn('tests.test_round6', noms(res))

    def test_split_window_found_through_helper(self):
        res = EC.cibler(self.depot, ['vectordrive/ui/mainwin/fictif.py'], {})
        self.assertEqual(noms(res)[0], 'tests.test_round3')
        self.assertIn('lit ui/mainwin/fictif.py (parcourt ui/mainwin/ (par tests._source))',
                      raisons(res, 'tests.test_round3'))
        res = EC.cibler(self.depot, ['vectordrive/ui/fenetre.py'], {})
        self.assertEqual(noms(res)[:2], ['tests.test_round3', 'tests.test_round2'])

    def test_data_file(self):
        res = EC.cibler(self.depot, ['vectordrive/ressources/textes.json'], {})
        self.assertEqual(noms(res), ['tests.test_round9', 'tests.test_round8'])
        self.assertIn('dépend de ressources/textes.json (2 pas, par textes)', raisons(res, 'tests.test_round8'))
        self.assertEqual(res['paquet'], [], 'aucun fichier Python modifié')

    def test_modified_test_first_and_bound(self):
        res = EC.cibler(self.depot, ['tests/test_round2.py', 'vectordrive/core/geo.py'], {}, max_essais=1)
        self.assertEqual(noms(res), ['tests.test_round2'])
        self.assertEqual(res['lies'], 2)
        self.assertEqual(EC.lots(['a', 'b', 'c', 'd'], 3), [['a', 'b', 'c'], ['d']])
        self.assertEqual(EC.lots(['a', 'b'], 0), [['a'], ['b']], 'jamais de lot vide (toute la suite)')

    def test_removed_module(self):
        """Module renommé sans retoucher ses importeurs : ceux-ci (et les essais qui les importent) cassent."""
        apres = fabriquer(self.dossier / 'renomme')
        (apres / 'vectordrive' / 'core' / 'geo.py').rename(apres / 'vectordrive' / 'core' / 'geo2.py')
        (apres / 'tests' / 'test_round12.py').write_text(
            "import pathlib\n\nROOT = pathlib.Path(__file__).resolve().parents[1]\n\n\ndef test():\n"
            "    (ROOT / 'vectordrive' / 'core' / 'geo.py').read_text(encoding='utf-8')\n", encoding='utf-8')
        depot = EC.Depot(apres)
        rels, nm, _note, ajoutes = EC.changements(depot, avant=self.avant)
        self.assertEqual(rels, ['tests/test_round12.py', 'vectordrive/core/geo.py', 'vectordrive/core/geo2.py'])
        self.assertEqual(ajoutes, {'tests/test_round12.py', 'vectordrive/core/geo2.py'})
        self.assertEqual(nm['vectordrive/core/geo.py'], ['aire', 'perimetre'], 'noms retirés : cherchés')
        res = EC.cibler(depot, rels, nm, ajoutes=ajoutes)
        self.assertIn('importe core/geo.py (retiré)', raisons(res, 'tests.test_round1'))
        self.assertIn('cite aire', raisons(res, 'tests.test_round1'))
        self.assertIn('dépend de core/geo.py (retiré) (2 pas, par ui.fenetre)', raisons(res, 'tests.test_round2'))
        self.assertIn('lit core/geo.py (chemin écrit) (retiré)', raisons(res, 'tests.test_round12'))
        # module du paquet ajouté ou retiré : l'essai de la carte d'office, avec la commande qui la régénère
        self.assertEqual(res['paquet'], ['tests.test_round11', 'tests.test_round7'])
        self.assertTrue(any('--carte' in n for n in res['notes']))

    def test_declared_links(self):
        lien = (('vectordrive/ressources/*.json', 'vectordrive.textes', 1, ('FICHIER',), 'note du lien'),)
        with mock.patch.object(EC, 'LIENS', lien):
            res = EC.cibler(self.depot, ['vectordrive/ressources/textes.json'], {})
        self.assertIn('cite FICHIER (ressources/*.json)', raisons(res, 'tests.test_round8'))
        self.assertIn('note du lien', res['notes'])

    def test_wrong_arguments(self):
        with self.assertRaises(SystemExit):
            EC.changements(self.depot, avant=str(self.dossier / 'nulle_part'))
        for args in (['--avant', str(self.dossier / 'nulle_part')], ['--lot', '0']):
            r = subprocess.run([sys.executable, str(ROOT / 'outils' / 'essais_cibles.py'), '--racine',
                                str(self.apres), *args], capture_output=True, timeout=120,
                               env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
            self.assertEqual(r.returncode, 2, args)
            self.assertNotIn(b'unittest', r.stdout)

    def test_changed_names(self):
        avant = ('import x\n\n\nclass A:\n    TAILLE = 1\n\n    def f(self):\n        return 1\n\n'
                 '    @property\n    def g(self):\n        return 2\n\n\ndef h():\n    pass\n')
        apres = avant.replace('TAILLE = 1', 'TAILLE = 2').replace('    @property\n', '    @staticmethod\n')
        # la constante de classe changée (et la classe qui la porte), le décorateur changé ; f et h intacts
        self.assertEqual(EC.noms_modifies(avant, apres, 'm.py'), ['A', 'A.TAILLE', 'A.g'])
        self.assertEqual(EC.noms_modifies(None, 'def neuve():\n    pass\n', 'm.py'), ['+neuve'])
        self.assertEqual(EC.noms_modifies('def h():\n    pass\n', '', 'm.py'), ['h'], 'retiré : cherché')
        res = EC.cibler(self.depot, ['vectordrive/core/geo.py'], {'vectordrive/core/geo.py': ['+aire']})
        self.assertNotIn('cite', ' '.join(raisons(res, 'tests.test_round1')), 'nom neuf : pas cherché')
        rs = 'pub fn un() -> u8 {\n    1\n}\n\nfn deux() -> u8 {\n    2\n}\n'
        self.assertEqual(EC.noms_modifies(rs, rs.replace('2\n', '3\n'), 'natif/x.rs'), ['deux'])
        self.assertEqual(EC.noms_modifies('x', 'y', 'docs/a.md'), [])

    def test_git_changes(self):
        vieux = DEPOT['vectordrive/core/geo.py']
        appels = []

        def faux_git(racine, *args):
            appels.append(args)
            if args[:3] == ('diff', '--name-only', '--no-renames'):   # un renommage : l'ancien et le nouveau nom
                return 'vectordrive/core/geo.py\n'
            if args[0] == 'ls-files':
                return 'tests/test_round9.py\n'
            if args[0] == 'rev-parse':
                return '.git\n'
            if args in (('show', 'HEAD:vectordrive/core/geo.py'), ('cat-file', '-e', 'HEAD:vectordrive/core/geo.py')):
                return vieux if args[0] == 'show' else ''
            return None

        rels, nm, _note, ajoutes = EC.changements(self.depot, git=faux_git)
        self.assertEqual(rels, ['tests/test_round9.py', 'vectordrive/core/geo.py'])
        self.assertEqual(nm['vectordrive/core/geo.py'], ['aire'])
        self.assertEqual(nm['tests/test_round9.py'], ['+ROOT', '+test'], 'fichier neuf : tous ses noms, neufs')
        self.assertEqual(ajoutes, {'tests/test_round9.py'})
        rels, nm, note, _a = EC.changements(self.depot, git=lambda *a: None)
        self.assertEqual((rels, nm), ([], {}))
        self.assertIn('--avant', note)

    def test_command_line(self):
        r = subprocess.run([sys.executable, str(ROOT / 'outils' / 'essais_cibles.py'), '--racine', str(self.apres),
                            '--avant', str(self.avant), '--json'], capture_output=True, timeout=120,
                           env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        sortie = json.loads(r.stdout.decode('utf-8'))
        self.assertEqual([e['essai'] for e in sortie['essais']][:1], ['tests.test_round1'])
        r = subprocess.run([sys.executable, str(ROOT / 'outils' / 'essais_cibles.py'), '--racine', str(self.apres),
                            'vectordrive/ui/fenetre.py', '--fonction', 'ouvrir', '--lot', '2',
                            '--avant', str(self.avant)],                    # sans git
                           capture_output=True, timeout=120, cwd=str(self.apres),
                           env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        texte = r.stdout.decode('utf-8')
        self.assertIn('python -X faulthandler -m unittest tests.test_round2 tests.test_round3', texte)
        self.assertIn('cite ouvrir', texte)

    def test_map_check(self):
        absents, perimes = EC.controle_carte(self.apres)
        self.assertEqual((absents, perimes), ([], []), 'ui/mainwin/* : décrit en bloc')
        carte = self.apres / 'docs' / 'maintenance.md'
        texte = carte.read_text(encoding='utf-8')
        try:
            carte.write_text(texte.replace('| `ui/mainwin/*` | x |\n', '| `ui/vieux.py` | x |\n'), encoding='utf-8')
            absents, perimes = EC.controle_carte(self.apres)
            self.assertEqual(absents, ['ui/mainwin/__init__.py', 'ui/mainwin/fictif.py'])
            self.assertEqual(perimes, ['ui/vieux.py'])
        finally:
            carte.write_text(texte, encoding='utf-8')

    def test_generated_map(self):
        md = EC.carte_markdown(self.depot)
        self.assertIn('| `core/geo.py` | 9 | Géométrie. | ', md, 'rôle : 1re phrase, sans l’origine')
        self.assertIn('| `ui/fenetre.py` | 7 | La fenêtre. | core.geo | 0 / 1 |', md)
        self.assertIn('| `ui/mainwin/fictif.py` |', md)
        self.assertIn('| « Textes. Lus » par le module. |', md, 'phrase coupée hors des guillemets')
        rows = re.findall(r'^\| `([^`]+)` \|', md, re.M)
        self.assertEqual(sorted(rows), sorted(EC.court(r) for r, _n in EC.modules_du_paquet(self.depot)))
        carte = self.apres / 'docs' / 'maintenance.md'
        texte = carte.read_text(encoding='utf-8')
        try:
            self.assertEqual(EC.ecrire_carte(EC.Depot(self.apres)), 8)
            nouveau = carte.read_text(encoding='utf-8')
            self.assertIn(md, nouveau)
            self.assertTrue(nouveau.startswith('# Carte\n'))
            EC.ecrire_carte(EC.Depot(self.apres))
            self.assertEqual(carte.read_text(encoding='utf-8'), nouveau, 'régénérée à l’identique')
        finally:
            carte.write_text(texte, encoding='utf-8')


class Reel(unittest.TestCase):
    _depot = None

    @property
    def depot(self):
        """Le dépôt lu une fois (≈ 13 s), seulement pour les essais qui en ont besoin."""
        if Reel._depot is None:
            Reel._depot = EC.Depot(ROOT)
        return Reel._depot

    def test_map_up_to_date(self):
        absents, perimes = EC.controle_carte(ROOT)
        self.assertEqual(absents, [], 'modules absents de docs/maintenance.md : python outils/essais_cibles.py --carte')
        self.assertEqual(perimes, [], 'modules disparus encore dans docs/maintenance.md : --carte')
        texte = (ROOT / 'docs' / 'maintenance.md').read_text(encoding='utf-8')
        roles = [ligne.split(' | ')[2] for ligne in texte[texte.index(EC.DEBUT):].splitlines()
                 if ligne.startswith('| `')]
        self.assertGreater(len(roles), 400)
        self.assertEqual([r for r in roles if r.count('«') != r.count('»')], [], 'citation coupée, non refermée')

    def test_written_paths_exist(self):
        texte = (ROOT / 'docs' / 'maintenance.md').read_text(encoding='utf-8')
        texte = texte[:texte.index(EC.DEBUT)]                              # la partie écrite à la main
        cites = set(re.findall(r'`([\w./]+\.py)`', texte))
        self.assertGreater(len(cites), 30)
        manquants = sorted(c for c in cites
                           if not (ROOT / 'vectordrive' / c).is_file() and not (ROOT / c).is_file())
        self.assertEqual(manquants, [])

    def test_whole_suite_read(self):
        self.assertEqual(self.depot.erreurs, [])
        self.assertGreater(len(self.depot.essais), 1000)

    def test_main_window_readers_found(self):
        """Les essais qui lisent la fenêtre par son chemin, ou par un module d'aide de `tests/` qui la lit
        (`tests/_source.py` après le découpage en `ui/mainwin/`), sont trouvés pour `ui/main_window.py`."""
        rel = EC.PAQUET + '/ui/main_window' + '.py'      # écrit en morceaux : cet essai ne lit pas la fenêtre
        res = EC.cibler(self.depot, [rel], {}, max_essais=10_000)
        lit = {e for e, _p, rs in res['essais'] if any(r.startswith('lit ui/main_window.py') for r in rs)}
        aides = {m for m, lus in self.depot.lit.items()
                 if m.startswith('tests.') and not m.startswith('tests.test_') and rel in lus}
        attendus = set()
        for e in self.depot.essais:                      # chemin pris du dépôt : cet essai ne lit pas tests/
            if e == 'tests.' + pathlib.Path(__file__).stem:  # cet essai cite le motif sans lire la fenêtre
                continue
            texte = (ROOT / self.depot.modules[e]).read_text(encoding='utf-8')
            if "'main_window" + ".py').read_text" in texte or self.depot.imports.get(e, set()) & aides:
                attendus.add(e)
        self.assertTrue(lit)
        self.assertLessEqual(attendus, lit)
        self.assertIn('tests.test_round52', res['paquet'])
        self.assertNotIn('tests.test_round6', noms(res))
        self.assertLessEqual(len(EC.cibler(self.depot, [rel], {})['essais']), 15)

    def test_translation_rust_and_lazy_registry(self):
        # chemins et noms tirés de LIENS ou écrits en morceaux : cet essai ne doit pas les « lire » ni les importer
        traduction, rust = EC.LIENS[0][0].replace('*', 'en'), EC.LIENS[1][0].replace('*', 'stamp')
        res = EC.cibler(self.depot, [traduction], {}, max_essais=10_000)
        self.assertTrue([e for e, _p, rs in res['essais'] if any(r.startswith('cite set_language') for r in rs)])
        # sources Rust : les essais des enveloppes du module natif, et la note du .pyd à reconstruire
        res = EC.cibler(self.depot, [rust], {}, max_essais=10_000)
        enveloppe = {e for e in self.depot.importeurs.get(EC.PAQUET + '.cam.stamp_native', ())
                     if e.startswith('tests.')}
        self.assertTrue(enveloppe)
        self.assertLessEqual(enveloppe, set(noms(res)))
        self.assertTrue(any('vdpathops.pyd' in n for n in res['notes']))
        # registre des formats : modules chargés par leur nom (`_lazy('inkscape_export', …)`)
        self.assertIn(EC.PAQUET + '.io.inkscape_export', self.depot.imports[EC.PAQUET + '.io.registry'])


if __name__ == '__main__':
    unittest.main()
