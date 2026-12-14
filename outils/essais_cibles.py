"""Essais ciblés : pour des fichiers modifiés, les essais à lancer, du plus lié au moins lié, en liste bornée.

Rien n'est importé ni exécuté : le dépôt est lu par `ast`. Un essai (`tests/test_*.py`) est lié à un fichier modifié
quand :
- il est lui-même modifié ;
- il lit le TEXTE du fichier : chemin écrit dans l'essai (`ROOT / 'vectordrive' / 'ui' / 'main_window.py'`),
  `inspect.getsource(module)`, `module.__file__`, ou un dossier parcouru (`glob`, `rglob`, `iterdir`, `os.walk`) —
  lui-même ou par un module d'aide de `tests/` qu'il importe (`tests/_source.py`…) ;
- il cite une fonction, une méthode ou une classe modifiée : les noms viennent de la comparaison du fichier avec sa
  version d'avant (`git`, ou `--avant DOSSIER` pour un arbre sans git), ou de `--fonction` ;
- il importe le module, directement ou par d'autres modules (graphe d'import statique, nombre de pas compté ; une
  chaîne `mock.patch('vectordrive.x.y…')` vaut import ; un module du paquet qui lit un fichier de données modifié —
  `CHANGELOG.md`… — compte comme modifié ; registre des formats chargé par nom compris).
Un module retiré ou renommé lie ceux qui l'importent encore ; les liens que le code ne montre pas (traductions,
sources Rust du module natif) sont déclarés dans `LIENS`.
Le dépôt est parcouru à chaque lancement (aucune liste figée de fichiers) : un module ajouté, ou un fichier découpé en
plusieurs (`ui/main_window.py` → `ui/mainwin/*.py`), est pris tel quel.

Les essais qui parcourent tout le paquet (pyflakes, mots interdits, signaux branchés…) sont donnés à part, pour tout
fichier Python modifié. `tests.test_round6` est écarté d'office (il attend `en.json` complet, que la chaîne met à
jour) : `--sans-exclusion` le garde.

    python outils/essais_cibles.py                         (git diff HEAD + fichiers neufs non suivis)
    python outils/essais_cibles.py FICHIER… [--depuis REV | --avant DOSSIER] [--fonction NOM]…
    python outils/essais_cibles.py --avant ../b --max 20 --lot 3 --detail
    python outils/essais_cibles.py --json …                (pour un script)
    python outils/essais_cibles.py --carte                 (régénère la carte des modules de docs/maintenance.md)

Mode d'emploi et carte des modules : `docs/maintenance.md`.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import pathlib
import re
import subprocess
import sys
import warnings
from collections import deque

ROOT = pathlib.Path(__file__).resolve().parents[1]

PAQUET = 'vectordrive'                                   # le paquet du cœur
DOSSIERS_PY = ('vectordrive', 'tests', 'outils')         # dossiers dont les .py forment le graphe d'import
IGNORES = frozenset({'.git', '__pycache__', 'target', 'build', 'dist', 'node_modules', '.venv', 'venv',
                     '.mypy_cache', '.pytest_cache', '_sorties'})
EXCLUS = {'tests.test_round6': 'attend en.json complet, mis à jour par la chaîne : passe avec la suite entière'}
#: liens que le code ne montre pas (nom de fichier calculé, module natif bâti à part) : motif de fichier → (module
#: de départ, pas, noms à chercher dans les essais, note) ; noms de modules écrits `PAQUET + '…'` : une chaîne
#: 'vectordrive.x' écrite telle quelle vaudrait import de x pour l'outil lui-même
LIENS = (
    (PAQUET + '/ressources/i18n/*.json', PAQUET + '.i18n', 1, ('set_language',), ''),
    ('natif/vdpathops/src/*.rs', PAQUET + '.vdpathops', 0, (),
     'sources Rust modifiées : reconstruire vectordrive/vdpathops.pyd avant les essais (ils chargent le .pyd)'),
)
CARTE = 'docs/maintenance.md'
DEBUT = '<!-- carte:debut'
FIN = '<!-- carte:fin -->'
MAX_CITE = 40                    # un nom cité par plus d'essais que cela est trop commun pour cibler
MAX_HOMONYME = 5                 # cité sans import du module : seulement par 5 essais au plus
MAX_DEPS = 8                     # dépendances montrées par module dans la carte

# points d'un lien (somme par essai ; l'ordre de la liste en découle)
P_MODIFIE = 1000
P_LIT = 300
P_CITE = 200                     # nom cité et module atteint par les imports de l'essai
P_CITE_SEUL = 90                 # nom cité sans import du module (homonyme possible)
P_IMPORT = {1: 120, 2: 40, 3: 12}
PAS_MAX = 3                      # au-delà, un import ne lie plus (main_window importe presque tout)
PAS_MAX_DONNEES = 2              # fichier de données : le module qui le lit (1 pas) et ceux qui importent ce module

_FICHIER = re.compile(r'\.[A-Za-z0-9]{1,8}$')
_IDENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*$')
_ORIGINE = re.compile(r'\s*\((?:demandes?|réponses?|exploration|retour|signalement|round|\d{1,2}/\d{1,2})\b'
                      r'[^()]*(?:\([^()]*\)[^()]*)*\)')
_RS_FN = re.compile(r'^\s*(?:pub(?:\([^)]*\))?\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)', re.M)
_PARCOURS_ATTR = ('glob', 'rglob', 'iterdir', 'walk')
_PARCOURS_FN = ('listdir', 'walk', 'scandir', 'glob', 'iglob')
_CHEMIN_FN = ('Path', 'PurePath', 'PosixPath', 'WindowsPath', 'abspath', 'dirname', 'realpath', 'normpath', 'join',
              'fspath', 'str', 'resolve', 'absolute', 'expanduser', 'joinpath', 'with_name')
_LANCE = ('run', 'call', 'check_call', 'check_output', 'Popen')


def _morceaux(texte: str) -> list:
    return [p for p in re.split(r'[\\/]+', texte) if p and p != '.']


def court(rel: str) -> str:
    """Chemin montré : sans le préfixe du paquet."""
    return rel[len(PAQUET) + 1:] if rel.startswith(PAQUET + '/') else rel


# ---------------------------------------------------------------------------------------------------------------
# le dépôt : fichiers, modules, graphe d'import, ce que chaque fichier Python lit et cite


class Depot:
    """Tout ce que l'outil sait du dépôt RACINE, lu une fois."""

    def __init__(self, racine) -> None:
        self.racine = pathlib.Path(racine).resolve()
        self.fichiers: list = []                         # chemins relatifs (a/b/c.ext) de tout le dépôt
        self.dossiers: set = set()
        for p in self._parcourir(self.racine):
            rel = p.relative_to(self.racine).as_posix()
            self.fichiers.append(rel)
            parts = rel.split('/')
            for i in range(1, len(parts)):
                self.dossiers.add('/'.join(parts[:i]))
        self.fichiers.sort()
        self.fichiers_set = set(self.fichiers)
        self.par_nom: dict = {}
        for rel in self.fichiers:
            self.par_nom.setdefault(rel.rsplit('/', 1)[-1], []).append(rel)
        self.dossiers_par_nom: dict = {}
        for d in self.dossiers:
            self.dossiers_par_nom.setdefault(d.rsplit('/', 1)[-1], []).append(d)
        # modules : nom pointé → chemin ; noms nus des outils (`sys.path.insert(…, 'outils')` puis `import x`)
        self.modules: dict = {}
        self.nus: dict = {}
        for rel in self.fichiers:
            nom = self.nom_module(rel)
            if nom:
                self.modules[nom] = rel
                if rel.startswith('outils/') and rel.count('/') == 1:
                    self.nus[nom.split('.', 1)[1]] = nom
        self.rel_module = {rel: nom for nom, rel in self.modules.items()}
        self.roles: dict = {}                            # nom → première phrase de la docstring
        self.lignes: dict = {}                           # nom → nombre de lignes
        self.imports: dict = {nom: set() for nom in self.modules}
        self.alias: dict = {}                            # nom → {nom local: module}
        self.lit: dict = {}                              # nom → {chemin relatif lu: raison}
        self.bruts: dict = {}                            # nom → noms importés introuvables (module retiré…)
        self.lit_bruts: dict = {}                        # nom → morceaux de chemins écrits introuvables
        self.parcourt: dict = {}                         # nom → 'dépôt' / 'paquet' quand il lit tout
        self.cite: dict = {}                             # essai → noms cités
        self.erreurs: list = []
        for nom, rel in sorted(self.modules.items()):
            if not rel.endswith('.py'):
                continue
            texte = (self.racine / rel).read_bytes().decode('utf-8', 'replace')
            self.lignes[nom] = len(texte.splitlines())
            try:
                with warnings.catch_warnings():          # « invalid escape sequence » d'un essai : sans intérêt ici
                    warnings.simplefilter('ignore')
                    arbre = ast.parse(texte, filename=rel)
            except (SyntaxError, ValueError) as e:
                self.erreurs.append(f'{rel} : {e}')
                continue
            noeuds = list(ast.walk(arbre))               # un seul parcours par fichier (le plus coûteux)
            self.roles[nom] = role(arbre)
            self._lire_imports(nom, noeuds)
            _Lecteur(self, nom, noeuds).lire()
            if nom.startswith('tests.'):
                self.cite[nom] = _noms_cites(noeuds)
        self.importeurs: dict = {nom: set() for nom in self.modules}
        for nom, cibles in self.imports.items():
            for c in cibles:
                self.importeurs[c].add(nom)
        self.essais = sorted(n for n, r in self.modules.items()
                             if r.startswith('tests/test_') and r.count('/') == 1 and r.endswith('.py'))
        self.freq: dict = {}                             # nom cité → nombre d'essais qui le citent
        for e in self.essais:
            for n in self.cite.get(e, ()):
                self.freq[n] = self.freq.get(n, 0) + 1
        self._propager_aides()

    @staticmethod
    def _parcourir(racine: pathlib.Path):
        pile = [racine]
        while pile:
            d = pile.pop()
            try:
                entrees = list(d.iterdir())
            except OSError:
                continue
            for p in entrees:
                if p.name in IGNORES or p.name.startswith('.'):
                    continue
                if p.is_dir():
                    pile.append(p)
                elif p.is_file():
                    yield p

    @staticmethod
    def nom_module(rel: str):
        """Nom pointé d'un fichier Python du dépôt (None hors des dossiers du graphe) : `vectordrive/ui/x.py` →
        `vectordrive.ui.x`, `vectordrive/vdpathops.pyd` → `vectordrive.vdpathops`, `VectorDrive.py` → `VectorDrive`."""
        parts = rel.split('/')
        nom = parts[-1]
        if nom.endswith('.py'):
            base = nom[:-3]
        elif nom.endswith('.pyd') or nom.endswith('.so'):
            base = nom.split('.', 1)[0]
        else:
            return None
        if len(parts) == 1:
            return base if _IDENT.match(base) else None
        if parts[0] not in DOSSIERS_PY:
            return None
        chemin = parts[:-1] + ([] if base == '__init__' else [base])
        return '.'.join(chemin) if all(_IDENT.match(p) for p in chemin) else None

    def paquet_de(self, nom: str) -> str:
        rel = self.modules.get(nom, '')
        return nom if rel.endswith('/__init__.py') else nom.rpartition('.')[0]

    def _resoudre(self, nom: str) -> list:
        """Les modules qu'un import de `nom` charge : le plus long préfixe connu et ses paquets parents."""
        parts = nom.split('.')
        if parts[0] not in self.modules and parts[0] in self.nus:
            parts = self.nus[parts[0]].split('.') + parts[1:]
        out = []
        for i in range(1, len(parts) + 1):
            n = '.'.join(parts[:i])
            if n in self.modules:
                out.append(n)
        return out

    def _brut(self, nom: str, cible: str) -> None:
        """Un nom importé du paquet (ou de `tests`) qui n'est pas un module du dépôt : gardé, pour retrouver les
        importeurs d'un module retiré ou renommé."""
        if cible.split('.')[0] in (PAQUET, 'tests') and cible not in self.modules:
            self.bruts.setdefault(nom, set()).add(cible)

    def _est_paquet(self, nom: str) -> bool:
        return self.modules.get(nom, '').endswith('/__init__.py')

    def importeurs_disparus(self, nom: str) -> set:
        """Les modules qui importent encore `nom`, module qui n'est plus dans le dépôt."""
        return {m for m, bs in self.bruts.items() if any(b == nom or b.startswith(nom + '.') for b in bs)}

    def _lire_imports(self, nom: str, noeuds: list) -> None:
        cibles = self.imports[nom]
        alias = self.alias.setdefault(nom, {})
        prefixes = []                                    # import_module(f'vectordrive.io.{module}') : chargement
        constantes = []                                  # paresseux (registre des formats), noms écrits à part
        for n in noeuds:
            t = type(n)
            if t is ast.Call and n.args and isinstance(n.args[0], ast.JoinedStr):
                f = n.func
                if (f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '')) == 'import_module':
                    v = n.args[0].values
                    if v and isinstance(v[0], ast.Constant) and str(v[0].value).startswith(PAQUET + '.'):
                        prefixes.append(v[0].value)
            if t is ast.Import:
                for a in n.names:
                    self._brut(nom, a.name)
                    trouves = self._resoudre(a.name)
                    cibles.update(trouves)
                    if trouves:
                        if a.asname:
                            alias[a.asname] = trouves[-1]
                        else:
                            alias.setdefault(a.name.split('.')[0], trouves[0])
            elif t is ast.ImportFrom:
                if n.level:
                    base = self.paquet_de(nom).split('.') if self.paquet_de(nom) else []
                    base = base[:len(base) - (n.level - 1)] if n.level > 1 else base
                    base = '.'.join(base + ([n.module] if n.module else []))
                else:
                    base = n.module or ''
                trouves = self._resoudre(base) if base else []
                cibles.update(trouves)
                if base:
                    self._brut(nom, base)
                for a in n.names:
                    if base and base in self.modules and self._est_paquet(base):
                        self._brut(nom, f'{base}.{a.name}')      # `from paquet import module` (s'il a disparu)
                    sous = self._resoudre(f'{base}.{a.name}') if base else self._resoudre(a.name)
                    sous = [s for s in sous if s not in trouves]
                    cibles.update(sous)
                    cible = sous[-1] if sous else (trouves[-1] if trouves else None)
                    if cible:
                        alias[a.asname or a.name] = cible
            elif t is ast.Constant and isinstance(n.value, str) and _IDENT.match(n.value.replace('.', '_')):
                if n.value.startswith(PAQUET + '.'):     # mock.patch('vectordrive.ui.x.QMessageBox…')
                    cibles.update(self._resoudre(n.value))
                    self._brut(nom, n.value)
                elif '.' not in n.value:
                    constantes.append(n.value)
        for p in prefixes:                               # _lazy('dxf', 'read') → vectordrive.io.dxf
            cibles.update(p + c for c in constantes if p + c in self.modules)
        cibles.discard(nom)

    def trouver(self, morceaux: list, dossier: bool = False) -> list:
        """Les chemins du dépôt dont la fin vaut `morceaux` (un seul, sinon rien : un nom ambigu ne cible pas)."""
        m = [p for p in morceaux if p not in ('', '.')]
        if not m or any('*' in p or '?' in p for p in m):
            return []
        cands = (self.dossiers_par_nom if dossier else self.par_nom).get(m[-1], [])
        garde = [c for c in cands if c.split('/')[-len(m):] == m]
        return garde if len(garde) == 1 else []

    def _propager_aides(self) -> None:
        """Ce que lisent les modules de `tests/` importés par un essai (directement ou non) vaut pour l'essai."""
        for e in self.essais:
            vus, file = {e}, deque([e])
            while file:
                n = file.popleft()
                for c in self.imports.get(n, ()):
                    if c.startswith('tests.') and c not in vus:
                        vus.add(c)
                        file.append(c)
            for aide in sorted(vus - {e}):
                for rel, raison in self.lit.get(aide, {}).items():
                    self.lit.setdefault(e, {}).setdefault(rel, f'{raison} (par {aide})')
                if aide in self.parcourt and e not in self.parcourt:
                    self.parcourt[e] = self.parcourt[aide]

    def distances(self, depart: dict) -> dict:
        """Pas d'import depuis les modules de `depart` ({module: pas}) vers chaque module qui en dépend :
        {module: (pas, module suivant vers le départ)}."""
        out = {n: (d, None) for n, d in depart.items()}
        file = deque(sorted(depart, key=depart.get))
        while file:
            n = file.popleft()
            d = out[n][0]
            for imp in sorted(self.importeurs.get(n, ())):
                if imp not in out or out[imp][0] > d + 1:
                    out[imp] = (d + 1, n)
                    file.append(imp)
        return out


class _Lecteur:
    """Les fichiers du dépôt qu'un module Python lit comme texte, et s'il parcourt tout le dépôt ou le paquet."""

    def __init__(self, depot: Depot, nom: str, noeuds: list) -> None:
        self.depot, self.nom, self.noeuds = depot, nom, noeuds
        self.alias = depot.alias.get(nom, {})
        self.valeurs: dict = {}
        for n in noeuds:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                self.valeurs.setdefault(n.targets[0].id, n.value)

    def _module(self, n):
        while isinstance(n, (ast.Attribute, ast.Call, ast.Subscript)):
            n = n.func if isinstance(n, ast.Call) else n.value
        return self.alias.get(n.id) if isinstance(n, ast.Name) else None

    def chemin(self, n, prof: int = 0):
        """(racine, morceaux) d'une expression de chemin : racine None (inconnue : dossier temporaire…), () (le dépôt)
        ou les morceaux du dossier d'un module (`module.__file__`) ; morceaux : les noms écrits ensuite."""
        if prof > 12:
            return None, []
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return None, _morceaux(n.value)
        if isinstance(n, ast.Name):
            if n.id == '__file__':
                return (), []
            v = self.valeurs.get(n.id)
            return self.chemin(v, prof + 1) if v is not None else (None, [])
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
            r1, m1 = self.chemin(n.left, prof + 1)
            r2, m2 = self.chemin(n.right, prof + 1)
            return (r1 if r1 is not None else r2), m1 + m2
        if isinstance(n, ast.Attribute):
            if n.attr == '__file__':
                mod = self._module(n.value)
                rel = self.depot.modules.get(mod or '')
                return (tuple(rel.split('/')[:-1]) if rel else None), []
            return self.chemin(n.value, prof + 1)
        if isinstance(n, ast.Subscript):
            return self.chemin(n.value, prof + 1)
        if isinstance(n, ast.Call):
            f = n.func
            fn = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else '')
            if fn not in _CHEMIN_FN:
                return None, []
            racine, morceaux = None, []
            if isinstance(f, ast.Attribute) and fn in ('resolve', 'absolute', 'expanduser', 'joinpath', 'with_name'):
                racine, morceaux = self.chemin(f.value, prof + 1)
            for a in n.args:
                r, m = self.chemin(a, prof + 1)
                racine = racine if racine is not None else r
                morceaux += m
            return racine, morceaux
        return None, []

    def lire(self) -> None:
        lit: dict = {}
        sans_racine: set = set()                         # chaînes d'un chemin hors du dépôt (dossier temporaire…)
        enracine = False
        constantes = []
        for n in self.noeuds:
            t = type(n)
            if t is ast.Constant:
                if isinstance(n.value, str) and len(n.value) < 200 and ' ' not in n.value:
                    constantes.append(n)
                continue
            if t is ast.Dict and len(n.keys) >= 3:      # {chemin: texte} : un dépôt fabriqué par l'essai
                sans_racine.update(id(k) for k in n.keys if k is not None)
            elif (t is ast.Name and n.id == '__file__') or (t is ast.Attribute and n.attr == '__file__'):
                enracine = True
            elif (t is ast.BinOp and isinstance(n.op, ast.Div)) or (t is ast.Call and self._appel_chemin(n)):
                racine, morceaux = self.chemin(n)
                if racine is None:
                    sans_racine.update(id(c) for c in ast.walk(n) if isinstance(c, ast.Constant))
                elif morceaux and _FICHIER.search(morceaux[-1]):
                    trouves = self._fichier(racine, morceaux)
                    for rel in trouves:
                        lit.setdefault(rel, 'chemin écrit')
                    if not trouves:                      # fichier retiré ou renommé : gardé tel qu'écrit
                        self.depot.lit_bruts.setdefault(self.nom, set()).add(tuple(morceaux))
            if t is ast.Call:
                self._appel(n, lit)
        if enracine:                                     # un nom de fichier seul ('main_window.py') dans un essai
            for n in constantes:                          # qui part de son propre dossier
                if id(n) not in sans_racine and _FICHIER.search(n.value):
                    for rel in self.depot.trouver(_morceaux(n.value)):
                        lit.setdefault(rel, 'nom écrit')
        lit.pop(self.depot.modules.get(self.nom), None)
        if lit:
            self.depot.lit[self.nom] = lit

    @staticmethod
    def _appel_chemin(n) -> bool:
        if not isinstance(n, ast.Call):
            return False
        f = n.func
        fn = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else '')
        return fn in ('join', 'Path', 'PurePath', 'joinpath')

    def _fichier(self, racine, morceaux) -> list:
        plein = '/'.join(list(racine) + morceaux)
        if plein in self.depot.fichiers_set:
            return [plein]
        return self.depot.trouver(morceaux)

    def _dossier(self, racine, morceaux):
        """Le dossier parcouru : 'dépôt', 'paquet', ou son chemin relatif (None si inconnu)."""
        m = [p for p in morceaux if '*' not in p and '?' not in p]
        plein = list(racine) + m
        if not plein:
            return 'dépôt'
        if plein == [PAQUET]:
            return 'paquet'
        p = '/'.join(plein)
        if p in self.depot.dossiers:
            return p
        t = self.depot.trouver(m, dossier=True)
        return t[0] if t else None

    def _appel(self, n, lit: dict) -> None:
        f = n.func
        fn = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else '')
        if fn in ('getsource', 'getsourcelines', 'getsourcefile', 'getfile') and n.args:
            rel = self.depot.modules.get(self._module(n.args[0]) or '')
            if rel and rel.endswith('.py'):
                lit.setdefault(rel, 'inspect.' + fn)
            return
        cible = None
        if isinstance(f, ast.Attribute) and fn in _PARCOURS_ATTR:
            cible = f.value
        elif fn in _PARCOURS_FN and n.args:
            cible = n.args[0]
        if cible is not None:
            racine, morceaux = self.chemin(cible)
            if racine is None:
                return
            d = self._dossier(racine, morceaux)
            if d in ('dépôt', 'paquet'):
                self.depot.parcourt.setdefault(self.nom, d)
            elif d:
                for rel in self.depot.fichiers:
                    if rel.startswith(d + '/'):
                        lit.setdefault(rel, f'parcourt {court(d)}/')
            return
        if fn in _LANCE:                                 # pyflakes, compileall… lancés sur le paquet
            for a in n.args:
                if isinstance(a, (ast.List, ast.Tuple)) and any(
                        isinstance(c, ast.Constant) and c.value == PAQUET for c in a.elts):
                    self.depot.parcourt.setdefault(self.nom, 'paquet')


def _noms_cites(noeuds: list) -> set:
    noms = set()
    for n in noeuds:
        t = type(n)
        if t is ast.Name:
            noms.add(n.id)
        elif t is ast.Attribute:
            noms.add(n.attr)
        elif t is ast.ImportFrom:
            noms.update(a.name for a in n.names)
        elif t is ast.Constant and isinstance(n.value, str) and len(n.value) < 120:
            if _IDENT.match(n.value.replace('.', '_')):
                noms.update(n.value.split('.'))
    return noms


# ---------------------------------------------------------------------------------------------------------------
# ce qui a changé : fichiers, puis noms (fonctions, méthodes, classes, constantes) d'un fichier à l'autre


def definitions(texte: str) -> dict:
    """{nom qualifié: texte} des fonctions, méthodes, classes (sans leurs méthodes) et affectations de tête d'un
    module Python (décorateurs compris) ; {} s'il ne se lit pas."""
    try:
        arbre = ast.parse(texte)
    except (SyntaxError, ValueError):
        return {}
    lignes = texte.splitlines()
    out: dict = {}

    def debut(n) -> int:
        return min([d.lineno for d in getattr(n, 'decorator_list', [])] + [n.lineno])

    def visiter(corps, prefixe: str) -> None:
        for n in corps:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out[prefixe + n.name] = '\n'.join(lignes[debut(n) - 1:n.end_lineno])
            elif isinstance(n, ast.ClassDef):
                internes = set()
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        internes.update(range(debut(m), m.end_lineno + 1))
                out[prefixe + n.name] = '\n'.join(lignes[i - 1] for i in range(debut(n), n.end_lineno + 1)
                                                  if i not in internes)
                visiter(n.body, prefixe + n.name + '.')
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                cibles = n.targets if isinstance(n, ast.Assign) else [n.target]
                for c in cibles:
                    if isinstance(c, ast.Name):
                        out[prefixe + c.id] = '\n'.join(lignes[n.lineno - 1:n.end_lineno])

    visiter(arbre.body, '')
    return out


def definitions_rust(texte: str) -> dict:
    """{nom: texte} des `fn` d'un fichier Rust (du `fn` au suivant) : assez pour savoir lesquelles ont changé."""
    pos = [(m.start(), m.group(1)) for m in _RS_FN.finditer(texte)]
    out: dict = {}
    for i, (debut, nom) in enumerate(pos):
        fin = pos[i + 1][0] if i + 1 < len(pos) else len(texte)
        out[nom if nom not in out else f'{nom}#{i}'] = texte[debut:fin]
    return out


def noms_modifies(avant, apres, rel: str) -> list:
    """Les noms qualifiés définis différemment entre deux textes, retirés compris ; un nom ajouté est marqué `+`
    (aucun essai d'avant ne peut l'appeler : il n'est pas cherché dans les essais)."""
    lire = definitions_rust if rel.endswith('.rs') else (definitions if rel.endswith('.py') else None)
    if lire is None:
        return []
    a = lire(avant) if avant is not None else {}
    b = lire(apres) if apres is not None else {}
    return sorted(('' if q in a else '+') + q for q in set(a) | set(b) if a.get(q) != b.get(q))


def _git(racine, *args):
    try:
        r = subprocess.run(['git', '-c', 'core.quotepath=off', '-C', str(racine), *args], capture_output=True,
                           timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode('utf-8', 'replace') if r.returncode == 0 else None


def _texte(p: pathlib.Path):
    try:
        return p.read_bytes().decode('utf-8', 'replace').replace('\r\n', '\n')
    except OSError:
        return None


def changements(depot: Depot, fichiers=None, depuis=None, avant=None, git=_git) -> tuple:
    """(fichiers modifiés, {fichier: noms modifiés}, note, fichiers neufs) : fichiers donnés, sinon comparés à l'arbre
    `avant`, sinon `git diff --no-renames REV` (HEAD par défaut : un renommage donne l'ancien ET le nouveau nom) et
    les fichiers neufs non suivis. `git` est remplaçable (essais). Un `avant` introuvable est refusé."""
    note = ''
    racine = depot.racine
    if avant is not None and not pathlib.Path(avant).is_dir():
        raise SystemExit(f'--avant : dossier introuvable : {avant}')
    if fichiers:
        rels = []
        for f in fichiers:
            p = pathlib.Path(f)
            p = p if p.is_absolute() else (pathlib.Path.cwd() / p)
            try:
                rels.append(p.resolve().relative_to(racine).as_posix())
            except ValueError:
                rels.append(pathlib.PurePath(f).as_posix())
                if p.is_absolute() or p.exists():
                    note = f'hors de la racine {racine} : {f}'
    elif avant is not None:
        base = Depot._parcourir(pathlib.Path(avant).resolve())
        vieux = {p.relative_to(pathlib.Path(avant).resolve()).as_posix() for p in base}
        rels = sorted(r for r in vieux | set(depot.fichiers)
                      if (pathlib.Path(avant) / r).is_file() != (racine / r).is_file()
                      or (racine / r).is_file() and (pathlib.Path(avant) / r).read_bytes() != (racine / r).read_bytes())
    else:
        sortie = git(racine, 'diff', '--name-only', '--no-renames', depuis or 'HEAD')
        if sortie is None:
            return [], {}, 'pas de dépôt git ici : donnez des fichiers, ou --avant DOSSIER', set()
        rels = [ln.strip() for ln in sortie.splitlines() if ln.strip()]
        neufs = git(racine, 'ls-files', '--others', '--exclude-standard') or ''
        rels = sorted(set(rels) | {ln.strip() for ln in neufs.splitlines() if ln.strip()})
    noms: dict = {}
    ajoutes = set()                                      # fichiers sans version d'avant
    sans_git = False
    for rel in rels:
        if avant is not None:
            vieux_existe = (pathlib.Path(avant) / rel).is_file()
        elif rel.endswith('.py') or rel.endswith('.rs') or rel.endswith('.pyd'):
            vieux_existe = git(racine, 'cat-file', '-e', f'{depuis or "HEAD"}:{rel}') is not None
            sans_git = sans_git or (not vieux_existe and git(racine, 'rev-parse', '--git-dir') is None)
        else:
            vieux_existe = True
        if not vieux_existe and not sans_git and (racine / rel).is_file():
            ajoutes.add(rel)
        if not (rel.endswith('.py') or rel.endswith('.rs')):
            continue
        apres = _texte(racine / rel)
        if avant is not None:
            vieux_texte = _texte(pathlib.Path(avant) / rel)
        else:
            vieux_texte = git(racine, 'show', f'{depuis or "HEAD"}:{rel}')
            if vieux_texte is None and sans_git:
                note = 'fonctions modifiées inconnues (pas de git) : --avant DOSSIER ou --fonction NOM'
                continue
        noms[rel] = noms_modifies(vieux_texte, apres, rel)
    return rels, noms, note, ajoutes


# ---------------------------------------------------------------------------------------------------------------
# le choix des essais


def _cle(depot: Depot, rel: str) -> str:
    return depot.rel_module.get(rel) or Depot.nom_module(rel) or rel


def cibler(depot: Depot, rels: list, noms: dict, fonctions=(), max_essais: int = 15, exclus=None,
           ajoutes=()) -> dict:
    """Les essais liés aux fichiers `rels`, notés et ordonnés : {'essais': [(essai, points, raisons)], 'paquet':
    [essais qui parcourent tout], 'ecartes': {essai: raison}, 'lies': nombre d'essais liés, 'trop_communs': [...],
    'notes': [...]}. `ajoutes` : fichiers neufs (un fichier absent de la racine est un fichier retiré)."""
    exclus = EXCLUS if exclus is None else exclus
    points: dict = {}
    raisons: dict = {}
    notes: list = []

    def noter(essai: str, p: int, raison: str) -> None:
        if raison in raisons.setdefault(essai, []):
            return
        points[essai] = points.get(essai, 0) + p
        raisons[essai].append(raison)

    essais = set(depot.essais)
    py_modifie = False
    module_ajoute_retire = False                         # la carte des modules est à revoir
    seuils: dict = {}                                    # fichier → {module de départ: pas} pour le graphe
    loins: dict = {}                                     # fichier → pas au plus
    extra_cites: list = []                               # noms à chercher apportés par LIENS
    for rel in rels:
        nom = _cle(depot, rel)
        retire = not (depot.racine / rel).exists()
        marque = ' (retiré)' if retire else ''
        if rel.endswith('.py') or rel.endswith('.pyd'):
            py_modifie = True
            if rel.startswith(PAQUET + '/') and (retire or rel in ajoutes):
                module_ajoute_retire = True
        if rel == 'tests/__init__.py':
            notes.append('tests/__init__.py est chargé par chaque essai : lancer la suite entière')
        if nom in essais and not retire:
            noter(nom, P_MODIFIE, 'modifié')
        for essai in depot.essais:
            raison = depot.lit.get(essai, {}).get(rel)
            if raison:
                noter(essai, P_LIT, f'lit {court(rel)} ({raison})')
            if retire:                                   # chemin écrit d'un fichier retiré ou renommé
                parts = rel.split('/')
                if any(list(m) == parts[-len(m):] for m in depot.lit_bruts.get(essai, ()) if len(m) <= len(parts)):
                    noter(essai, P_LIT, f'lit {court(rel)} (chemin écrit){marque}')
        if nom in depot.modules:
            seuils.setdefault(rel, {})[nom] = 0
            loins[rel] = PAS_MAX
        elif retire and nom != rel:                      # module retiré : ceux qui l'importent encore
            for m in depot.importeurs_disparus(nom):
                seuils.setdefault(rel, {})[m] = 1
            loins[rel] = PAS_MAX
        for mod, lus in depot.lit.items():               # un module du paquet qui lit ce fichier de données
            if rel in lus and not mod.startswith('tests.') and not rel.endswith('.py'):
                seuils.setdefault(rel, {}).setdefault(mod, 1)
                loins.setdefault(rel, PAS_MAX_DONNEES)
        for motif, module, pas, noms_lies, note in LIENS:   # liens que l'outil ne peut pas lire dans le code
            if fnmatch.fnmatch(rel, motif) and module in depot.modules:
                seuils.setdefault(rel, {})[module] = pas
                loins[rel] = max(loins.get(rel, 0), PAS_MAX if pas == 0 else PAS_MAX_DONNEES)
                extra_cites.extend((n, f'{n} ({court(motif)})') for n in noms_lies)
                if note and note not in notes:
                    notes.append(note)
    atteint: dict = {}                                   # fichier modifié (clé) → {module: (pas, suivant)}
    for rel, depart in seuils.items():
        dist = depot.distances(depart)
        loin = loins.get(rel, PAS_MAX_DONNEES)
        marque = '' if (depot.racine / rel).exists() else ' (retiré)'
        marque += ''.join(f' [{m.removeprefix(PAQUET + ".")}]' for mo, m, *_r in LIENS
                          if m in depart and fnmatch.fnmatch(rel, mo))
        for essai in depot.essais:
            if essai in dist and 0 < dist[essai][0] <= loin:
                d, suivant = dist[essai]
                p = P_IMPORT[d]
                if d == 1:
                    noter(essai, p, f'importe {court(rel)}{marque}')
                else:
                    via = suivant
                    while via in dist and dist[via][1] is not None and (via == 'tests' or via.startswith('tests.')):
                        via = dist[via][1]
                    noter(essai, p, f'dépend de {court(rel)}{marque} ({d} pas, par {via.removeprefix(PAQUET + ".")})')
        atteint[_cle(depot, rel)] = dist
    # noms modifiés → essais qui les citent
    trop_communs = []
    cites: dict = {}                                     # nom simple → [(clé du fichier, nom qualifié)]
    for simple, montre in extra_cites:
        cites.setdefault(simple, []).append((None, montre))
    for rel, qs in noms.items():
        if rel.startswith('tests/'):                     # les essais ne s'appellent pas entre eux par leurs noms
            continue
        mod = _cle(depot, rel)
        for q in qs:
            if q.startswith('+'):                        # nom neuf : aucun essai d'avant ne l'appelle
                continue
            simple = q.split('.')[-1].split('#')[0]
            cites.setdefault(simple, []).append((mod, q))
    for f in fonctions:
        cites.setdefault(f.split('.')[-1], []).append((None, f))
    for simple, origines in sorted(cites.items()):
        if simple.startswith('__') or len(simple) < 3:
            continue
        n = depot.freq.get(simple, 0)
        if n > MAX_CITE:
            trop_communs.append(f'{simple} ({n} essais)')
            continue
        for essai in depot.essais:
            if simple not in depot.cite.get(essai, ()):
                continue
            lie = any(mod is None or essai in atteint.get(mod, {}) for mod, _q in origines)
            if not lie and n > MAX_HOMONYME:                 # homonyme d'un nom répandu : du bruit
                continue
            noter(essai, P_CITE if lie else P_CITE_SEUL, f'cite {origines[0][1]}' + ('' if lie else ' (homonyme ?)'))
    paquet = sorted(e for e in depot.parcourt if e in essais) if py_modifie else []
    carte = []
    if module_ajoute_retire:                             # l'essai de la carte nomme chaque module du paquet
        carte = sorted(e for e in depot.essais if CARTE in depot.lit.get(e, {}) and e not in paquet)
        notes.append(f'module du paquet ajouté ou retiré : python outils/essais_cibles.py --carte, '
                     f'puis l’essai de la carte ({", ".join(carte) or "aucun"})')
    ecartes = {e: r for e, r in exclus.items() if e in points or e in paquet}
    for e in ecartes:
        points.pop(e, None)
    paquet = [e for e in paquet if e not in ecartes]
    paquet.sort(key=lambda e: (e != 'tests.test_round52', e))
    i = 1 if paquet[:1] == ['tests.test_round52'] else 0
    paquet[i:i] = [e for e in carte if e not in ecartes]

    def specificite(e: str) -> int:                     # un essai qui importe peu de modules est plus ciblé
        return sum(1 for c in depot.imports.get(e, ()) if c.startswith(PAQUET + '.'))

    ordre = sorted(points, key=lambda e: (-points[e], specificite(e), _numero(e)))
    choisis = [(e, points[e], raisons[e]) for e in ordre[:max_essais]]
    return {'essais': choisis, 'paquet': paquet, 'ecartes': ecartes, 'lies': len(ordre),
            'trop_communs': trop_communs, 'notes': notes}


def _numero(essai: str):
    m = re.search(r'(\d+)$', essai)
    return (0, -int(m.group(1))) if m else (1, essai)  # les rounds récents d'abord, à égalité


def lots(essais: list, taille: int) -> list:
    taille = max(1, taille)                              # jamais de lot vide (unittest lancerait toute la suite)
    return [essais[i:i + taille] for i in range(0, len(essais), taille)]


def rapport(res: dict, rels: list, noms: dict, lot: int = 3, detail: bool = False, note: str = '') -> str:
    lignes = [f'Fichiers modifiés ({len(rels)}) : ' + (', '.join(court(r) for r in rels) or 'aucun')]
    tous = [q for qs in noms.values() for q in qs]
    if tous:
        lignes.append(f'Noms modifiés ({len(tous)}) : ' + ', '.join(tous[:12]) + (' …' if len(tous) > 12 else ''))
    for n in ([note] if note else []) + res.get('notes', []):
        lignes.append('Note : ' + n)
    if res['trop_communs']:
        lignes.append('Trop communs pour cibler : ' + ', '.join(res['trop_communs']))
    lignes.append(f"Essais ciblés : {len(res['essais'])} sur {res['lies']} liés")
    for e, p, rs in res['essais']:
        texte = ' ; '.join(rs if detail else rs[:3]) + ('' if detail or len(rs) <= 3 else f' ; +{len(rs) - 3}')
        lignes.append(f'  {e:<24} {p:>5}  {texte}')
    if res['paquet']:
        lignes.append('Essais de tout le paquet : ' + ' '.join(res['paquet']))
    for e, r in res['ecartes'].items():
        lignes.append(f'Écarté : {e} ({r})')
    tout = [e for e, _p, _r in res['essais']] + [e for e in res['paquet'] if e not in {x[0] for x in res['essais']}]
    if tout:
        lignes.append(f'Commandes (lots de {lot}) :')
        for g in lots(tout, lot):
            lignes.append('  python -X faulthandler -m unittest ' + ' '.join(g))
    return '\n'.join(lignes)


# ---------------------------------------------------------------------------------------------------------------
# la carte des modules (docs/maintenance.md)


def role(arbre) -> str:
    """La première phrase de la docstring du module, sur une ligne."""
    doc = ast.get_docstring(arbre) if arbre is not None else None
    if not doc:
        return ''
    texte = _ORIGINE.sub('', ' '.join(doc.split()))   # « (demande du 24/11 : « … ») » : l'historique, pas le rôle
    for m in re.finditer(r'(?<=[.!?])\s', texte):     # fin de la 1re phrase, hors guillemets et parenthèses
        debut = texte[:m.start()]
        if debut.count('«') <= debut.count('»') and debut.count('(') <= debut.count(')'):
            texte = debut
            break
    if len(texte) > 140:
        texte = texte[:139].rsplit(' ', 1)[0] + ' …'
        texte += ' »' * (texte.count('«') - texte.count('»'))     # citation coupée : refermée
    return texte.replace('|', '\\|')


def modules_du_paquet(depot: Depot) -> list:
    return sorted((rel, nom) for nom, rel in depot.modules.items() if rel.startswith(PAQUET + '/'))


def carte_markdown(depot: Depot) -> str:
    """Le tableau des modules du paquet, regroupés par dossier : lignes, rôle, dépendances, importé par."""
    par_dossier: dict = {}
    for rel, nom in modules_du_paquet(depot):
        par_dossier.setdefault(rel.rsplit('/', 1)[0], []).append((rel, nom))
    essais = set(depot.essais)
    sortie = []
    for dossier in sorted(par_dossier):
        mods = par_dossier[dossier]
        total = sum(depot.lignes.get(n, 0) for _rel, n in mods)
        sortie.append(f'\n### `{dossier}/` — {len(mods)} modules, {total} lignes\n')
        sortie.append('| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |')
        sortie.append('|---|---:|---|---|---:|')
        for rel, nom in mods:
            deps = sorted(d.removeprefix(PAQUET + '.') for d in depot.imports.get(nom, ())
                          if d.startswith(PAQUET + '.') and not nom.startswith(d + '.') and d != nom)
            deps = [d for d in deps if not any(o.startswith(d + '.') for o in deps)]   # paquets parents : implicites
            montre = ', '.join(deps[:MAX_DEPS]) + (f' … (+{len(deps) - MAX_DEPS})' if len(deps) > MAX_DEPS else '')
            imp = depot.importeurs.get(nom, set())
            n_mod = sum(1 for i in imp if i.startswith(PAQUET + '.'))
            n_ess = sum(1 for i in imp if i in essais)
            sortie.append(f'| `{court(rel)}` | {depot.lignes.get(nom, 0)} | {depot.roles.get(nom, "")} | {montre} '
                          f'| {n_mod} / {n_ess} |')
    return '\n'.join(sortie) + '\n\n'


def ecrire_carte(depot: Depot) -> int:
    """Remplace la partie générée de docs/maintenance.md ; rend le nombre de modules."""
    p = depot.racine / CARTE
    texte = p.read_bytes().decode('utf-8')
    crlf = '\r\n' in texte
    texte = texte.replace('\r\n', '\n')
    i, j = texte.find(DEBUT), texte.find(FIN)
    if i < 0 or j < i:
        raise SystemExit(f'{CARTE} : marques {DEBUT} … {FIN} introuvables')
    i = texte.index('\n', i) + 1
    texte = texte[:i] + carte_markdown(depot) + texte[j:]
    p.write_bytes((texte.replace('\n', '\r\n') if crlf else texte).encode('utf-8'))
    return len(modules_du_paquet(depot))


def entrees_carte(texte: str) -> tuple:
    """(modules nommés, dossiers décrits en bloc) : premières cellules `x/y.py` et `x/y/*` des tableaux."""
    noms, blocs = set(), set()
    for m in re.finditer(r'^\|\s*`([^`]+)`\s*\|', texte, re.M):
        e = m.group(1).strip()
        if e.endswith('/*'):
            blocs.add(e[:-2].strip('/'))
        elif e.endswith('.py') or e.endswith('.pyd'):
            noms.add(e)
    return noms, blocs


def controle_carte(racine=ROOT) -> tuple:
    """(modules du paquet absents de la carte, entrées de la carte sans module) : l'essai de la carte."""
    racine = pathlib.Path(racine)
    noms, blocs = entrees_carte((racine / CARTE).read_text(encoding='utf-8'))
    presents = set()
    for p in Depot._parcourir(racine / PAQUET):
        if p.suffix in ('.py', '.pyd'):
            presents.add(p.relative_to(racine / PAQUET).as_posix())
    absents = sorted(r for r in presents
                     if r not in noms and not any(r.startswith(b + '/') for b in blocs))
    perimes = sorted(noms - presents)
    return absents, perimes


# ---------------------------------------------------------------------------------------------------------------


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Essais à lancer pour des fichiers modifiés (docs/maintenance.md).')
    ap.add_argument('fichiers', nargs='*', help='fichiers modifiés (défaut : git diff HEAD + fichiers neufs)')
    ap.add_argument('--racine', default=str(ROOT), help='racine du dépôt (défaut : celle de cet outil)')
    ap.add_argument('--depuis', help='révision git de comparaison (défaut : HEAD)')
    ap.add_argument('--avant', help='arbre d’avant (sans git) : fichiers et noms modifiés en sont tirés')
    ap.add_argument('--fonction', action='append', default=[], help='nom de fonction modifiée (répétable)')
    ap.add_argument('--max', type=int, default=15, help='nombre d’essais ciblés au plus (défaut 15)')
    ap.add_argument('--lot', type=int, default=3, help='essais par commande (défaut 3)')
    ap.add_argument('--detail', action='store_true', help='toutes les raisons de chaque essai')
    ap.add_argument('--json', action='store_true', help='sortie JSON')
    ap.add_argument('--sans-exclusion', action='store_true', help='garder tests.test_round6')
    ap.add_argument('--carte', action='store_true', help='régénérer la carte des modules de docs/maintenance.md')
    a = ap.parse_args(argv)
    if a.lot < 1 or a.max < 1:
        ap.error('--lot et --max : 1 au moins')
    if a.avant is not None and not pathlib.Path(a.avant).is_dir():
        ap.error(f'--avant : dossier introuvable : {a.avant}')
    depot = Depot(a.racine)
    for err in depot.erreurs:
        print('illisible :', err, file=sys.stderr)
    if a.carte:
        n = ecrire_carte(depot)
        print(f'{CARTE} : {n} modules')
        return 0
    rels, noms, note, ajoutes = changements(depot, a.fichiers, a.depuis, a.avant)
    res = cibler(depot, rels, noms, a.fonction, a.max, {} if a.sans_exclusion else None, ajoutes)
    if a.json:
        print(json.dumps({'fichiers': rels, 'noms': noms, 'note': note, 'ajoutes': sorted(ajoutes), 'essais': [
            {'essai': e, 'points': p, 'raisons': r} for e, p, r in res['essais']], 'paquet': res['paquet'],
            'ecartes': res['ecartes'], 'lies': res['lies'], 'trop_communs': res['trop_communs'],
            'notes': res['notes']}, ensure_ascii=False, indent=1))
    else:
        print(rapport(res, rels, noms, a.lot, a.detail, note))
    return 0


if __name__ == '__main__':
    sys.exit(main())
