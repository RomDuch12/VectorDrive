# Écrire un plugin pour VectorDrive — référence de l’API

Ce document s’adresse à qui veut écrire un **plugin indépendant** : un paquet Python, développé et publié à part,
qui ajoute à VectorDrive des commandes, des boutons de ruban, des panneaux, des machines et leurs
post-processeurs, des données par défaut ou des traductions, **sans modifier le cœur**.

Il complète [`ARCHITECTURE.md`](ARCHITECTURE.md) (la frontière entre le cœur libre et les plugins). Tout ce qui
est décrit ici, sauf la dernière partie (« Proposé »), existe dans `vectordrive/plugins.py` et dans les modules
cités ; l’essai `tests/test_round*.py` du round qui a livré ce document vérifie que chaque nom cité comme disponible
existe vraiment dans le code, et que chaque méthode de `Api` est documentée.

Sommaire :

1. [Principes](#1-principes)
2. [Démarrage rapide : un plugin complet en un fichier](#2-démarrage-rapide--un-plugin-complet-en-un-fichier)
3. [Structure d’un plugin et manifeste](#3-structure-dun-plugin-et-manifeste)
4. [Cycle de vie](#4-cycle-de-vie)
5. [Référence des points d’extension](#5-référence-des-points-dextension)
6. [Agir sur le dessin et la fenêtre depuis une commande](#6-agir-sur-le-dessin-et-la-fenêtre-depuis-une-commande)
7. [Ce qui est stable, ce qui est interne](#7-ce-qui-est-stable-ce-qui-est-interne)
8. [Droits et ressources d’un plugin](#8-droits-et-ressources-dun-plugin)
9. [Bonnes pratiques et essais](#9-bonnes-pratiques-et-essais)
10. [Proposé (pas encore disponible)](#10-proposé-pas-encore-disponible)

---

## 1. Principes

- **Le cœur ne dépend jamais d’un plugin.** Sans plugin, VectorDrive marche et reste neutre (aucune machine,
  aucun post-processeur, aucune donnée propre à un utilisateur).
- **Un plugin déclare, le cœur range.** `register(api)` reçoit un objet `vectordrive.plugins.Api` ; chacune de ses
  méthodes *déclare* une contribution (une commande, une machine, une traduction…) qui est rangée dans le registre
  `vectordrive.plugins.REGISTRY`. Le cœur consulte ce registre au moment où il bâtit son interface, calcule un
  parcours ou écrit un programme. Les méthodes de `Api` n’écrivent aucun fichier.
- **Une seule version d’API.** `vectordrive.plugins.API_VERSION` vaut aujourd’hui `1`. Un plugin qui en demande
  une autre n’est pas chargé. Les ajouts compatibles (une méthode ou un paramètre de plus) se font sans changer
  ce numéro : un plugin qui veut marcher avec plusieurs versions du cœur teste la présence d’une méthode (voir
  [§ 3.3](#33-compatibilité-entre-versions-du-cœur)).
- **Un plugin en erreur n’empêche jamais VectorDrive de démarrer.** Son erreur est notée et affichée ; le reste
  continue.
- **Tout texte montré est écrit en français** et passe par `tr()` ; le plugin apporte sa table de traduction.

---

## 2. Démarrage rapide : un plugin complet en un fichier

Le plugin d’exemple `demo_cnc` déclare une fraiseuse fictive, son post-processeur G-code, une commande dans le
ruban, un panneau de colonne montré pour cette machine seulement, une valeur par défaut et sa traduction anglaise.

```python
# demo_cnc/__init__.py
"""Plugin d'exemple : la fraiseuse « Démo CNC » et son G-code."""
from __future__ import annotations

PLUGIN = {'nom': 'Démo CNC', 'version': '1.0.0', 'api': 1, 'licence': 'MIT',
          'description': 'Exemple : une fraiseuse fictive et son post-processeur G-code'}

MACHINE = 'demo_fraiseuse'
POST = 'demo_gcode'


def write(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None):
    """Post-processeur : les parcours en G-code (G0 / G1, millimètres, absolu)."""
    from vectordrive.cam.post import PostResult, ascii_only
    lines = ['%', f'({ascii_only(title)[:60]})', 'G21 G90 G17']
    for tp in toolpaths:
        tool = setup.tool(tp.tool_id)
        if tool is not None:
            lines.append(f'T{tool.number} M6')
        for m in tp.moves:
            code = 'G0' if m.kind == 'rapid' else 'G1'
            lines.append(f'{code} X{m.x:.3f} Y{m.y:.3f} Z{m.z:.3f}')
    lines += ['M30', '%']
    return PostResult('\n'.join(lines) + '\n', [], '.nc')


def hello(window) -> None:
    """La commande du ruban : un message dans la barre d'état."""
    from vectordrive.i18n import tr
    n = len(window.canvas.selection)
    window.statusBar().showMessage(tr('Démo CNC : {0} objet(s) sélectionné(s)').format(n), 5000)


def panel(window):
    """Le panneau de la machine (fait une fois, à la construction de la fenêtre)."""
    from PySide6.QtWidgets import QLabel
    from vectordrive.i18n import tr
    return QLabel(tr('Réglages de la fraiseuse Démo CNC'))


def register(api) -> None:
    api.add_post(POST, 'Démo CNC — G-code', write)
    api.add_machine(MACHINE, 'Démo CNC', kind='fraiseuse', posts=(POST,),
                    tip='Fraiseuse fictive du plugin d’exemple')
    api.add_action('demo_cnc_hello', 'Bonjour Démo', hello, tab='FAO', group='Démo CNC', icon='cam',
                   tip='Compte les objets sélectionnés', posts=(MACHINE,))
    api.add_panel('demo_cnc_panneau', 'Démo CNC — Réglages', panel, posts=(MACHINE,), area='droite',
                  short='Démo')
    api.set_defaults('demo_cnc', {'vitesse_max': 6000})
    api.add_translations('en', {'Bonjour Démo': 'Hello demo',
                                'Compte les objets sélectionnés': 'Counts the selected objects',
                                'Démo CNC — Réglages': 'Demo CNC — Settings',
                                'Réglages de la fraiseuse Démo CNC': 'Demo CNC milling machine settings',
                                'Démo CNC : {0} objet(s) sélectionné(s)': 'Demo CNC: {0} selected object(s)'})
    api.add_about('Démo CNC 1.0.0 — plugin d’exemple')
```

Pour l’essayer : rangez le dossier `demo_cnc/` dans un dossier `plugins_dev/`, puis lancez VectorDrive avec la
variable `VECTORDRIVE_PLUGINS` pointée sur `plugins_dev` (ou ajoutez ce dossier dans F10 › Plugins › « Dossiers de
plugins supplémentaires », réglage `plugins/dossiers`). Au démarrage suivant, le bouton « Démo CNC » apparaît
dans le ruban FAO ; le choisir montre la commande et le panneau.

---

## 3. Structure d’un plugin et manifeste

### 3.1 Arborescence conseillée

```text
depot_demo_cnc/                 le dépôt du plugin
├── demo_cnc/                   le paquet (son nom est la clé du plugin : un identifiant Python, unique)
│   ├── __init__.py             PLUGIN et register(api) — rien d'autre de lourd ici
│   ├── post.py                 post-processeur(s)
│   ├── panneau.py              widgets Qt (importés seulement quand la fenêtre les demande)
│   ├── donnees/                fichiers livrés avec le plugin (lus, jamais écrits)
│   └── i18n/en.json            {texte français : traduction}
└── tests/                      essais du plugin (unittest), hors du paquet
```

Le dossier `tests/` est à côté du paquet, pas dedans : `outils/plugin_zip.py` emporte tout le paquet, et les
essais n’ont pas à être livrés.

### 3.2 Le manifeste `PLUGIN`

Un dictionnaire au niveau du module, lu à l’import :

| Clé | Rôle | Défaut |
|---|---|---|
| `nom` (ou `name`) | nom montré (Aide › À propos, F10 › Plugins) | le nom du module |
| `version` | version du plugin (texte libre, conseillé : `X.Y.Z`) | `''` |
| `api` | version d’API demandée ; doit valoir `vectordrive.plugins.API_VERSION` | `API_VERSION` |
| `licence` (ou `license`) | licence montrée | `''` |
| `description` | une ligne | `''` |
| `requiert` | version minimale du cœur : `{'vectordrive': '>=1.140'}` (ou le texte seul, `'>=1.140'`) ; plus ancien : plugin refusé, avec le message « demande VectorDrive >=1.140, version … présente » | aucune |
| `depend` | plugins dont celui-ci a besoin, chargés **avant** lui : `{'autre_plugin': '>=2.0'}` (nom du module → condition de version, `''` : toute version) ou une liste de noms ; l’un absent, désactivé, en erreur ou d’une version qui ne convient pas : ce plugin n’est pas chargé, et la raison est dite dans F10 › Plugins | aucune |

Conditions de version (`requiert`, `depend`) : `>=`, `>`, `<=`, `<`, `==`, `!=`, plusieurs séparées par des virgules
(`'>=2.0,<3'`) ; un numéro seul vaut `>=` ; les zéros de fin ne comptent pas (`1.140` = `1.140.0`) ; seuls les
nombres du début comptent : une préversion vaut sa version (`2.0rc1`, `2.0b1`, `2.0.dev0` valent `2.0`, donc
`>=2.0`) ; une autre écriture (`=>`, `=`, `~=`, `^`) est illisible et refusée (`vectordrive.plugins.version_ok`). Un plugin sans `requiert` ni `depend` se charge exactement comme avant. Un cœur
plus ancien que ces deux champs les ignore : le plugin y est chargé sans ce contrôle, dans l’ordre de la recherche.

Ces valeurs sont recopiées dans un `vectordrive.plugins.PluginInfo`, disponible pendant `register` par
`api.info` (`api.info.module`, `api.info.name`, `api.info.version`, `api.info.path`, `api.info.error`,
`api.info.depends` : les modules de `depend`).
`api.version` donne la version d’API du cœur.

### 3.3 Compatibilité entre versions du cœur

Le numéro d’API ne bouge qu’à un changement **incompatible**. Entre-temps, des méthodes et des paramètres
s’ajoutent. Un plugin qui doit marcher sur des cœurs d’âges différents :

```python
def register(api):
    if hasattr(api, 'add_config_data'):                  # méthode ajoutée après la première version
        api.add_config_data('reglages', 'Démo CNC : réglages', fichiers_du_plugin)
    try:                                                 # paramètre ajouté après coup
        api.add_action('demo_cnc_devis', 'Devis…', ouvrir_devis, tab='Fichier', after='proof')
    except TypeError:                                    # cœur plus ancien : sans `after`
        api.add_action('demo_cnc_devis', 'Devis…', ouvrir_devis, tab='Fichier')
```

Ne testez pas le numéro de version du cœur (`vectordrive.__version__`) : testez la fonction dont vous avez besoin.
Quand un plugin ne peut vraiment pas marcher sans un ajout récent, déclarez-le dans le manifeste
(`'requiert': {'vectordrive': '>=1.140'}`) : sur un cœur plus ancien, il est refusé avec un message clair au lieu
d’échouer plus tard.

---

## 4. Cycle de vie

```mermaid
flowchart TD
    A["Démarrage d'un processus VectorDrive"] --> B{"VECTORDRIVE_NO_PLUGINS=1 ?"}
    B -->|oui| Z["aucun plugin"]
    B -->|non| C["search_dirs : dossiers de plugins dans l'ordre"]
    C --> D["_lib de chaque dossier ajouté à la fin de sys.path"]
    D --> E["import du paquet, lecture de PLUGIN"]
    C --> P{"décoché dans F10 › Plugins ?"}
    P -->|oui| Y["PluginInfo.disabled : pas importé"]
    P -->|non| E
    E --> F{"api == API_VERSION et requiert ?"}
    F -->|non| X["PluginInfo.error : non chargé"]
    F -->|oui| Q{"depend : dépendances chargées ?"}
    Q -->|"pas encore vues"| W["attend : chargé juste après elles"]
    Q -->|"absente, en erreur, désactivée"| X
    Q -->|oui| G["register(api) : déclarations dans REGISTRY"]
    G -->|exception| X
    G --> H{"Fenêtre principale ?"}
    H -->|"non : calcul, vignettes, conversion"| I["formats, lecteurs, posts seuls"]
    H -->|oui| J["commandes + ruban, panneaux, colonnes"]
    J --> K["on_window(fn) : fn(window)"]
    K --> L["machine du dessin : on_post_changed(fn)"]
```

### 4.1 Découverte

`vectordrive.plugins.search_dirs()` donne, dans l’ordre :

1. le dossier `plugins/` à côté de l’exécutable (version portable ou installée) ;
2. le dossier `plugins/` des données de l’utilisateur (`vectordrive.plugins.user_dir()` :
   `%LOCALAPPDATA%\VectorDrive\plugins` sous Windows, `~/Library/Application Support/VectorDrive/plugins` sous
   macOS ; en version portable, `<dossier de l’application>/donnees/plugins`) ;
3. les chemins de la variable `VECTORDRIVE_PLUGINS` (séparés par `;` sous Windows, `:` ailleurs) ;
4. les dossiers du réglage `plugins/dossiers` (F10 › Plugins).

Dans un dossier, est un plugin : le dossier lui-même s’il a un `__init__.py`, sinon chacun de ses sous-dossiers
qui en a un (sauf `_lib`) et chaque archive `.zip` qui a un paquet à sa racine. Ils sont pris **par ordre
alphabétique**. **Le premier module d’un nom donné l’emporte** : un plugin du même nom plus loin dans la liste
est ignoré.

### 4.2 Chargement

Pour chaque plugin : le dossier est mis en tête de `sys.path`, le paquet est importé, `PLUGIN` est lu, la version
d’API et `requiert` sont contrôlés, puis `register(api)` est appelée **une fois par processus**. Un plugin qui
déclare `depend` attend que ses dépendances soient chargées : celles qui viennent plus loin dans la recherche passent
avant lui ; il est chargé juste après elles. Une dépendance absente (à la fin de la recherche), désactivée, en erreur
ou d’une version qui ne convient pas, ou une dépendance circulaire : il n’est pas chargé, la raison est dans
`PluginInfo.error`. Sans `depend`, l’ordre est celui de la recherche (§ 4.1). Toute exception (à l’import ou
dans `register`) est rattrapée : le texte va dans `PluginInfo.error`, montré dans Aide › À propos et dans F10 ›
Plugins.

**`register` est appelée dans plusieurs sortes de processus**, pas seulement dans l’application :

| Processus | Ce qui sert du plugin |
|---|---|
| l’application (fenêtre principale) | tout |
| les processus de calcul en parallèle (`vectordrive.core.workers`) | formats, lecteurs, stratégies |
| les vignettes de l’Explorateur Windows (`vectordrive.thumbshell`) | formats de fichiers |
| la conversion et la vérification en ligne de commande de `VectorDrive.py` (conversion, `--verifier`) | formats, posts |
| `VectorDrive.py --autotest` | vérifications `add_autotest` |

Le convertisseur à part `VD-convert` (clic droit de l’Explorateur) ne charge **aucun** plugin.

D’où la règle d’or : **`register` ne fait que déclarer.** Pas de fenêtre, pas de widget, pas d’accès réseau, pas
de lecture lourde de disque, pas de thread : tout cela se fait plus tard, dans une commande, une fabrique de
panneau ou un `on_window`.

### 4.3 Construction de la fenêtre

Dans la fenêtre principale, après le chargement :

1. chaque `add_action` devient une commande (`window.A[clé]`), son bouton est posé dans le ruban ;
2. chaque `add_panel` : sa fabrique `factory(window)` est appelée **une fois**, le widget est mis dans un panneau
   ancrable nommé `plugin_<clé>` (ou dans une partie de l’onglet Programme, `host='programme'`) ;
3. les colonnes sont bâties (les panneaux des plugins y sont rangés comme ceux du cœur) ;
4. chaque `on_window(fn)` est appelée : `fn(window)` ;
5. la machine du dessin est appliquée : les commandes et panneaux déclarés avec `posts=` sont montrés ou cachés,
   puis chaque `on_post_changed(fn)` est appelée ;
6. à un lancement ordinaire seulement, la fenêtre montrée : l’accueil du premier lancement d’un plugin, s’il en
   déclare un (`api.add_welcome`, [§ 5.11](#511-accueil-du-premier-lancement)).

Une exception dans une fabrique de panneau, un `on_window` ou un `on_post_changed` est montrée dans la barre
d’état (« Plugin : … ») ; la fenêtre se construit quand même. Une exception dans une commande est écrite dans le
journal des erreurs de VectorDrive (`erreurs.txt` du dossier des données) et dite dans la barre d’état.

### 4.4 Désactivation

- `VECTORDRIVE_NO_PLUGINS=1` : aucun plugin n’est chargé (diagnostic, essais).
- Retirer le dossier ou l’archive du plugin du dossier des plugins, puis redémarrer.
- **Un interrupteur par plugin, dans F10 › Plugins et dans son onglet** (le même) : éteint, le plugin n’est plus chargé au démarrage suivant — pas même
  importé — et reste listé (« désactivé »), avec son onglet, pour être rallumé. F10
  dit quand l’interrupteur prend effet, et quels plugins dépendent de celui qu’on éteint. Le réglage `plugins/desactives`
  (`vectordrive.plugins.OFF_KEY`) garde les noms de module, séparés par `;`. Il est lu une fois au démarrage : les
  processus de calcul de la séance reprennent la même liste, un changement vaut partout au démarrage suivant. Un
  plugin qui dépend (`depend`) d’un plugin désactivé n’est pas chargé non plus. « Ajouter un plugin… » d’un plugin
  décoché le réactive.

### 4.5 Installation et mise à jour

- **Fabriquer l’archive** : `python outils/plugin_zip.py demo_cnc --lib une_bibliotheque -o demo_cnc.zip`
  (`vectordrive.plugins.build_archive`). Le paquet va à la racine ; les bibliothèques Python **pures** nommées par
  `--lib` vont dans `_lib/` avec leurs `.dist-info`. Une bibliothèque compilée (`.pyd`, `.so`…), la bibliothèque
  standard ou un nom de fichier qui ne s’écrirait pas partout sont refusés.
- **Ajouter** : F10 › Plugins › « Ajouter un plugin… » (`vectordrive.plugins.install`). L’archive est contrôlée
  (pas de paquet `vectordrive`, pas de chemin qui sorte du dossier, pas de paquet racine qui ne soit pas un
  plugin), décompressée dans le dossier des plugins de l’utilisateur ; une version précédente est remplacée sans
  perte (remise en place si une écriture échoue). Le plugin est chargé **au démarrage suivant**.
- **Mettre à jour** : ajouter la nouvelle archive de la même façon. Une édition de VectorDrive qui embarque un
  plugin peut avoir son propre canal de mise à jour (`api.set_update_manifest`).

---

## 5. Référence des points d’extension

Conventions : `window` est la fenêtre principale (`vectordrive.ui.main_window.MainWindow`) ; les libellés et
bulles sont écrits **en français**, le cœur les passe à `tr()` au moment de les montrer ; les clés (commandes,
panneaux, machines, posts) sont **globales** : préfixez-les du nom de votre plugin (`demo_cnc_…`) pour ne pas
heurter celles du cœur ou d’un autre plugin.

### 5.1 Commandes et boutons du ruban

#### `api.add_action(key, label, slot, *, tab='', group='', icon='', tip='', shortcut='', big=True, after='', posts=())`

Déclare une commande de la fenêtre. `slot(window)` est appelée quand on la lance (bouton, raccourci, recherche de
commande, favoris).

| Paramètre | Rôle |
|---|---|
| `key` | clé unique de la commande (`window.A[key]`) |
| `label`, `tip` | libellé et bulle, en français |
| `tab` | onglet du ruban, par son titre français : `Fichier`, `Edition`, `CAD`, `Opérations`, `Design 3D`, `Design STEP`, `FAO 2D`, `FAO 3D`, `FAO laser`, `Vue`, `Options`, `Aide` ; `FAO` désigne `FAO 2D` ; un titre inconnu crée un onglet à vous ; vide : pas de bouton (commande seulement) |
| `group` | groupe de boutons dans l’onglet (créé au besoin) ; vide : le nom du plugin |
| `icon` | nom d’une icône du cœur (`vectordrive.ui.icons.ICONS` : `open`, `save`, `cam`, `cam_post`, `options`, `grid`, `barcode`…) ; un nom inconnu donne une feuille blanche |
| `shortcut` | raccourci clavier (`'Ctrl+Alt+D'`) |
| `big` | grand bouton (sinon petit) |
| `after` | clé d’une commande déjà dans le ruban : le bouton se place juste après elle, dans son groupe (prioritaire sur `tab` / `group`) |
| `posts` | clés de machines ou de post-processeurs pour lesquelles la commande est montrée ; vide : toujours |

Les commandes des plugins sont montrées d’office en mode simple ; l’utilisateur peut les réserver au mode
expert. Elles apparaissent dans la recherche de commandes et peuvent être mises en favoris.

```python
def register(api):
    api.add_action('demo_cnc_export', 'Exporter pour Démo CNC…', exporter, tab='Fichier',
                   group='Import / export', icon='export', tip='Écrit le fichier de la machine Démo CNC',
                   shortcut='Ctrl+Alt+E')
```

#### `api.add_shortcut_scheme(key, label, entries, default=False)`

Un jeu de raccourcis complet, choisi dans F10 : `entries` est une liste de `(commande TypeEdit, touches)` au format
TypeEdit (`('ID_FILE_OPEN', 'Ctrl+O')`). `default=True` en fait le jeu d’office.

`entries` peut aussi être la clé d’un jeu intégré du cœur (`vectordrive.ui.shortcuts.BUILTIN`) : le jeu du plugin
est alors un **alias**, aux mêmes touches, sans recopier la liste. Le cœur a « typeedit_classique » (« Façon TypeEdit
(jeu intégré) » dans F10), un jeu complet à la manière de TypeEdit. Un plugin qui avait déjà sa clé la garde ainsi :
le réglage enregistré des postes (`raccourcis/jeu`) continue de donner les mêmes touches. Clé inconnue :
`ValueError` (le plugin est signalé en erreur au chargement). Un cœur d’avant cette porte n’a pas `BUILTIN` :
le tester avant d’appeler.

```python
def register(api):
    from vectordrive.ui import shortcuts
    if 'typeedit_classique' in getattr(shortcuts, 'BUILTIN', {}):
        api.add_shortcut_scheme('mon_jeu', 'TypeEdit (mon poste)', 'typeedit_classique', default=True)
```

Sans plugin, le jeu d’office reste « TypeEdit (installé sur ce poste) » si TypeEdit y est, sinon « VectorDrive » ;
le jeu intégré ne l’est jamais d’office.

#### `api.link_typeedit_command(command, action_key)`

Relie une commande TypeEdit (`'ID_FILE_COST'`…) à une commande du plugin, pour la disposition de ruban TypeEdit et
ses raccourcis. Une commande déjà reliée par le cœur le reste.

#### `api.set_cam_favorites(keys)`

Les commandes (clés) mises en tête de la palette FAO quand TypeEdit n’est pas sur le poste.

### 5.2 Panneaux de colonne

#### `api.add_panel(key, title, factory, *, posts=(), area='droite', short='', host='')`

Un panneau ancrable, rangé dans les colonnes comme ceux du cœur (onglets, au-dessus / au-dessous, détaché).

| Paramètre | Rôle |
|---|---|
| `factory(window)` | rend le `QWidget` du panneau ; appelée **une fois**, à la construction de la fenêtre |
| `title`, `short` | titre du panneau ; libellé court de son onglet (sinon le début du titre) |
| `posts` | machines pour lesquelles le panneau est montré ; vide : toujours. Choisir la machine le fait paraître devant |
| `area` | `'droite'` ou `'gauche'` (place d’office ; l’utilisateur la change ensuite) |
| `host` | `'programme'` : pas de panneau à part, une partie repliable de l’onglet Programme, au-dessus du texte du programme |

Le panneau ancrable a pour nom d’objet `plugin_<key>` ; `window.plugin_docks[key]` le donne une fois la fenêtre
construite. La fabrique doit être **rapide** : construisez un widget léger et remplissez-le à son premier
affichage (`showEvent`) s’il doit lire des fichiers ou calculer.

```python
def fabrique(window):
    from .panneau import PanneauDemo                     # import Qt ici, jamais au niveau du module
    return PanneauDemo(window)


def register(api):
    api.add_panel('demo_cnc_outils', 'Démo CNC — Outils', fabrique, posts=('demo_fraiseuse',), area='gauche',
                  short='Outils démo')
```

### 5.3 Onglets de travail (à côté du dessin)

Il n’y a pas de méthode `Api` pour cela : une commande du plugin ouvre l’onglet par la fenêtre.

- `window.add_workspace(title, widget, *, closable=True)` (`closable` se donne par son nom) : ajoute un onglet à
  côté de l’onglet « Dessin » et rend son indice ; la barre d’onglets paraît au premier ajout ;
- `window.workspace(title)` : le widget d’un onglet déjà ouvert, d’après son titre (ou `None`) ;
- `window.close_workspace(index)` : ferme l’onglet ; si le widget a une méthode `stop()`, elle est appelée avant.

```python
def ouvrir_simulation(window):
    from vectordrive.i18n import tr
    title = tr('Démo CNC — Simulation')
    if window.workspace(title) is None:
        from .simulation import VueSimulation
        window.add_workspace(title, VueSimulation(window))
```

#### `api.on_window(fn)`

`fn(window)` est appelée une fois la fenêtre principale construite (commandes, ruban, panneaux et colonnes en
place), avant que la machine du dessin soit appliquée. C’est le lieu pour rouvrir un onglet de travail laissé
ouvert à la séance précédente ou brancher un signal de la fenêtre (`window.canvas.selectionChanged`…). Une
exception est montrée dans la barre d’état. N’y changez pas le thème, la disposition du ruban ni le rangement des
panneaux du cœur : ce sont des choix de l’utilisateur — pour les lui proposer, déclarez un accueil du premier
lancement ([§ 5.11](#511-accueil-du-premier-lancement)).

```python
def au_demarrage(window):
    if window.settings.value('demo_cnc/simulation_ouverte', 'false') == 'true':
        ouvrir_simulation(window)


def register(api):
    api.on_window(au_demarrage)
```

### 5.4 Entrées de F10 (options)

Chaque plugin a **son onglet** dans la fenêtre des options, sans rien déclarer : sa fiche (nom, version, licence,
état, dépendances) et un interrupteur qui prend effet au démarrage suivant. Il y ajoute ses réglages par
`api.add_options_page` ; un plugin désactivé ou en erreur garde son onglet, sans ses réglages.

#### `api.add_options_page(title, options=(), *, build=None, icon='', tip='', changed=None, version=1)`

Une carte de réglages, `title`, dans l’onglet du plugin (un appel par carte ; même titre : remplacée).

- **`options`** : des réglages simples, décrits comme ceux du cœur. Chacun est un dict :

  | Champ | Sens |
  |---|---|
  | `key` | la clé du réglage, `<module>/<réglage>` (jamais celle d’une option du cœur) |
  | `label` | son libellé, en français (traduit par vos `api.add_translations`) |
  | `kind` | `bool`, `int`, `float`, `choice`, `text`, `folder`, `folders`, `file`, `color` ou `font` |
  | `default` | sa valeur d’office |
  | `lo`, `hi`, `suffix`, `decimals` | bornes, unité et décimales d’un nombre |
  | `choices` | `((valeur, libellé), …)` pour `choice` ; 2 à 5 libellés courts deviennent des boutons |
  | `tip` | sa bulle d’aide |
  | `restart` | vrai : une étoile dit « au prochain démarrage » |
  | `extra` | pour `file` : `{'open': True, 'filter': 'Classeurs (*.xlsx)'}` |

  F10 en fait les champs, les trouve par la recherche, les remet d’office par Réinitialiser et écrit à OK ceux qui ont
  changé. Le plugin les lit par `vectordrive.ui.options.value(settings, clé)`, du bon type, valeur d’office comprise.
  Les valeurs d’un `choice` sont du texte, des nombres, vrai ou faux ; `value` les rend du type déclaré.
- **`build(window, settings)`** : un widget à vous quand les réglages simples ne suffisent pas. Il est fait à la première
  ouverture de votre onglet (`window` peut être `None`). S’il a une méthode `apply()`, elle est appelée à OK ;
  `restore_defaults()`, à Réinitialiser. Il n’écrit rien avant `apply()` : Annuler doit tout laisser en l’état. Faites-en
  un neuf à chaque appel : F10 détruit le précédent en se fermant.
- **`changed(window, valeurs)`** : après OK, `{clé: valeur}` des réglages d’`options` qui ont changé.
- **`icon`** : nom d’une icône du cœur ; celle de la première carte sert aussi au bouton de l’onglet.
- **`version`** : celle des réglages de plugin dont la carte a besoin. Le cœur dit la sienne dans
  `api.options_version` (aujourd’hui 1) ; une carte qui demande plus récent n’est pas montrée, et c’est dit.

Une erreur (option mal décrite, `build` qui échoue) s’écrit en rouge dans la carte : F10 s’ouvre, les autres réglages
marchent. Une commande du plugin ouvre son onglet par `window.options_dialog(page='plugin:demo_cnc')`.

```python
def register(api):
    if getattr(api, 'options_version', 0) >= 1:          # un cœur d'avant : pas d'onglet de réglages
        api.add_options_page('Broche', (
            {'key': 'demo_cnc/vitesse_max', 'label': 'Vitesse au plus', 'kind': 'int', 'default': 6000,
             'lo': 100, 'hi': 60000, 'suffix': ' tr/min', 'tip': 'Au-delà, le programme est refusé'},
            {'key': 'demo_cnc/arrosage', 'label': 'Arrosage', 'kind': 'choice', 'default': 'brouillard',
             'choices': (('non', 'Sans'), ('brouillard', 'Brouillard'), ('eau', 'Eau'))},
        ), icon='cam', changed=au_changement)


def au_changement(window, valeurs):
    if 'demo_cnc/vitesse_max' in valeurs and window is not None:
        window.statusBar().showMessage('Démo CNC : nouvelle vitesse au plus', 4000)


def vitesse_max(settings):
    from vectordrive.ui.options import value
    return value(settings, 'demo_cnc/vitesse_max')
```

Les autres entrées de F10 :

- **F10 › Plugins** liste les plugins (nom, version, erreur), chacun avec son interrupteur ; rien à déclarer.
- **`api.add_work_folder(key, label, *, last_key='', tip='')`** : une ligne dans F10 › Dossiers de travail (« le
  dernier utilisé » ou « toujours ce dossier »). Le plugin lit ensuite son dossier de départ par
  `vectordrive.ui.workdirs.start_folder(settings, key, fallback)` et retient le dernier dossier choisi dans le
  réglage `last_key` (vide : `dossier/<key>`).
- **`api.set_defaults('options', {clé: valeur})`** : change la valeur **d’office** d’une option existante du cœur
  (la valeur choisie par l’utilisateur reste prioritaire). Les clés sont celles de `vectordrive.ui.options`.
- **`api.add_config_data(key, label, files)`** : des fichiers de données du plugin emportés dans la configuration
  exportée (F10 › Mises à jour › Configuration, fichier `.vdparam`) ; `files()` rend leurs chemins, rangés sous
  `vectordrive.portable.data_dir()`. Une catégorie cochée d’office par appel.

```python
def register(api):
    api.add_work_folder('demo_cnc_programmes', 'Programmes Démo CNC',
                        tip='Où « Exporter pour Démo CNC » propose d’écrire')


def exporter(window):
    from vectordrive.ui import workdirs
    dossier = workdirs.start_folder(window.settings, 'demo_cnc_programmes', '')
    ...
```

Une page d’options propre au plugin n’existe pas encore (voir [§ 10](#10-proposé-pas-encore-disponible)) ;
d’ici là, mettez les réglages du plugin dans une boîte de dialogue ouverte par une de ses commandes.

### 5.5 Machines et post-processeurs

#### `api.add_machine(key, label, *, kind='fraiseuse', posts=(), doubles=(), tip='')`

Un bouton de machine dans le ruban FAO. `kind` : `'fraiseuse'` (rubans FAO 2D et 3D) ou `'laser'` (ruban FAO
laser). `posts` : les clés des post-processeurs qui la pilotent, de la meilleure à la moins bonne (motifs à la
`fnmatch` : `'mah:*/ma_machine/*.mah'`) ; le premier disponible est employé. `doubles` : clés qui font double
emploi et ne sont plus proposées. Sans post disponible, la machine est montrée « à configurer ». Une seconde
déclaration de la même clé remplace la première.

#### `api.add_post(key, label, write)`

Un post-processeur. Signature minimale :

```python
def write(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None):
    ...                                                  # → vectordrive.cam.post.PostResult
```

- `toolpaths` : liste de `vectordrive.cam.model.Toolpath` (`moves` : `vectordrive.cam.model.Move` — `kind` parmi
  `'rapid'`, `'feed'`, `'plunge'`, `'arc_cw'`, `'arc_ccw'` ; `cycles` : cycles machine équivalents) ;
- `setup` : `vectordrive.cam.model.CamSetup` (`setup.tool(tool_id)` → `vectordrive.cam.model.CamTool`,
  `setup.operations`, `setup.post_options[clé]` : réglages propres à votre post, gardés avec le dessin) ;
- rend un `vectordrive.cam.post.PostResult(text, warnings, extension, encoding='ascii', files=[], sections=[],
  attachments=[])`.

Paramètres facultatifs, donnés **seulement si la fonction les déclare** : `machine_dir` (dossier d’écriture tel
que la machine le voit), `doc` (le dessin), `origin`, `preview` (aperçu de la fenêtre Programme : écrivez vite),
`attach` (écriture réelle : joignez les fichiers binaires dans `attachments`). Attributs facultatifs **portés par
la fonction enregistrée elle-même** (une `lambda` ou un `functools.partial` les perd) : `write.arcs = True` (le
cœur vous passe des parcours ajustés en arcs), `write.program_zero`, `write.full_paths`, `write.wire_edm`,
`write.doc_operations`. Après l’appel du post, le cœur fait les contrôles communs (`vectordrive.cam.post.check`) et
met leurs avertissements **en tête** de ceux du post ; il sait aussi écrire en ASCII
(`vectordrive.cam.post.ascii_only`).

#### `api.add_post_provider(provider)`

Des post-processeurs tirés de fichiers machine (une fiche par machine dans un dossier) : `provider.posts(dossier)`
→ `{clé: libellé}` ; `provider.resolve(clé)` → `(clé d’un post, fiche)` ou `None` ; facultatifs :
`provider.default_machines()` (dossier de fiches livré), `provider.default_zero(clé)` (zéro attendu, parmi
`vectordrive.cam.post.ZEROS`).

#### `api.add_post_export(key, fn)`

Pour la machine `key`, « Post-traitement » appelle `fn(panneau_fao, parcours, reglage)` au lieu de la boîte
« Enregistrer » ordinaire ; `fn` rend vrai si elle a écrit (ou annulé), faux pour laisser faire l’export
ordinaire.

Elle est appelée depuis la fenêtre d’écriture (`vectordrive.ui.write_window`), sur « Écrire le programme » :

- l’attribut `fn.dossier_ecriture`, facultatif, met son dossier dans le champ de la fenêtre :
  `dossier_ecriture(panneau_fao)` le rend, `dossier_ecriture(panneau_fao, dossier)` le change ;
- `vectordrive.ui.reveal.done_message(...)` montre le compte rendu dans la fenêtre (et rend None) ;
- `vectordrive.ui.write_window.told(titre, texte)` y montre un refus ; faux : aucune fenêtre d’écriture ouverte ;
- `vectordrive.ui.progress.run(...)` avance dans sa barre « Écriture ».

#### `api.on_post_changed(fn)`

`fn(window, clé)` quand la machine du dessin change (choix dans le ruban ou les options, autre dessin, modèle
d’usinage). `clé` est la clé du **post-processeur** (sa famille, `vectordrive.cam.post.family` : pour une fiche
machine, le post qu’elle désigne), pas la clé donnée à `add_machine`.

#### `api.add_format(key, label, extensions, read=None, write=None, *, export=None, machine=False, adopt=None)`

Un format de fichier : `read(chemin)` → `vectordrive.core.document.Document` ; `write(document, chemin)` ;
`export(window, chemin)` : demande ses réglages puis écrit ; `machine=True` : programme machine (le dessin est
vérifié avant l’écriture). Les formats servent aussi dans les processus de calcul et de vignettes.
`adopt(dessin, lu)` : appelé quand le fichier est importé ou glissé dans un dessin ouvert et qu’il a des opérations
d’usinage. Ses calques sont déjà dans `dessin` ; la fonction y ajoute ses outils et opérations s’ils y ont leur place
(`dessin.extra`, valeurs remplacées et jamais modifiées sur place) et rend la phrase dite dans la barre d’état. Sans
`adopt`, seules les formes sont prises, et c’est dit.

#### `api.add_nc_reader(label, extensions, read, sniff=None)`

Un lecteur de programmes machine pour le visualiseur : `read(texte, nom)` → `Toolpath` ; `sniff(texte)` → vrai si
le texte est de ce langage (sinon : reconnu à l’extension).

#### `api.add_instruction_catalog(label, provider)`

Un catalogue d’opérations machine (FAO › Ajouter depuis un catalogue) : `provider()` →
`[vectordrive.cam.catalog.Entry ou dict de ses champs]`, appelé à l’ouverture de la fenêtre.

#### `api.add_cam_setting(key, label, slot, *, family='', icon='', tip='', posts=())`

Un bouton dans la fenêtre **Réglages FAO** (bouton « Réglage… » du panneau FAO, mode expert) : `slot(window)` quand
on le choisit — la fenêtre se ferme d’abord, comme pour les réglages du cœur. `family` : une des familles de la
fenêtre, par sa clé (`'modeles'`, `'typeedit'`, `'programme'`, `'operations'`, `'piece'`, `'laser'`,
`'controles'`, `'fichier'`, `'autres'`) ou par son titre ; un autre titre fait une famille à vous, après celles du
cœur ; vide : « Autres réglages ». `icon` : nom d’une icône du cœur (`vectordrive.ui.icons.ICONS`) ; vide ou
inconnu : celle des options ; déjà prise par un autre bouton de la fenêtre : une variante marquée de l’initiale du
libellé. `label` et `tip` passent par `tr` (vos traductions : `api.add_translations`). `posts` : montré seulement
quand la machine du dessin est l’une de celles-ci, comme `add_action`. Libellés sous les icônes ou non : choix de
l’utilisateur (case de la fenêtre, F10 › FAO). Un second appel de même clé remplace le premier.

```python
api.add_cam_setting('demo_cnc_broche', 'Broche Démo CNC…', lambda window: None, family='programme',
                    icon='tools', tip='Vitesse et sens de la broche de la Démo CNC', posts=('demo_fraiseuse',))
```

#### `api.add_operation_provider(key, provider)`

Des opérations du plugin dans la liste des opérations FAO, à leur place dans le programme (`vectordrive.cam.external`).
`provider.rows(dessin)` → `[{'ref', 'label', 'tool', 'tip', 'enabled'}]` ; facultatifs : `label`, `posts`,
`set_enabled(dessin, ref, oui)`, `edit(window, ref)`, `reload(window, ref, ids)`, `remove(window, ref)`,
`rename(dessin, ref, nom)`, `renamable(dessin, ref)`, `name_of(dessin, ref)`, `undo_keys`. Le post-processeur
reçoit, à son rang, un parcours dont le cycle est `{'kind': 'instruction', 'name': 'externe', 'params': {...}}`.
Rafraîchissez la liste par `window.cam_panel.refresh()` quand vos opérations changent.

#### `api.add_strategy(kind, label, fn)` et `api.add_cam_preset(key, label, kind, settings=None, tool_kind='fraise')`

Une stratégie d’usinage de plus : `fn(doc, setup, op, tool, toolpath, emitter, here)` ajoute les mouvements par
`emitter` (`travel(x, y)`, `plunge(z)`, `feed(x, y, z)`, `retract()`) ; les opérations dont `op.kind == kind`
l’emploient. `add_cam_preset` ajoute le bouton correspondant dans la palette « Créer un parcours ».

#### `api.add_tool_library(name, loader)`

Une bibliothèque d’outils : `loader()` → `[CamTool]` (lue à la demande ; une erreur fait passer à la suivante).

#### Écrivains hors de `Api` : `vectordrive.cam.blank_tapping.register_writer(key, label, fn)`

Le taraudage des bruts sur plaque appelle l’écrivain d’une machine : `fn(plan, dossier, spec, confirm=None)` →
liste des chemins écrits. Un fichier déjà là, au contenu différent : `confirm(chemins)` dit s’il est remplacé ;
`confirm=True` remplace ; `confirm=None` (sans fenêtre) : erreur, rien n’est écrit. Appelez-le depuis `register`.

### 5.6 Données par défaut, gabarits, polices et thèmes

#### `api.set_defaults(family, values)`

Valeurs d’office d’une famille de réglages ; le cœur et les plugins les lisent par
`vectordrive.plugins.default(family, key, valeur_sinon)`. Familles lues par le cœur : `options` (options de F10,
voir [§ 5.4](#54-entrées-de-f10-options)), `plaques` (`dossiers` des plaques de reprise, `plages_filets`),
`timing` (estimation des temps). Une famille à votre nom (`demo_cnc`) sert à vos propres valeurs.

#### `api.add_templates(kind, templates)`

Gabarits nommés `{nom: données JSON}` ; genres lus par le cœur : `fao` (modèles d’usinage), `auto3d`,
`workspace`, `dessin` (`{nom: chemin}` des dessins de départ).

#### `api.set_vnd_template(path)`

Le VND de départ des dessins neufs enregistrés en VND.

#### `api.add_font_dir(path)`, `api.add_symbol_root(path)`

Un dossier de polices de plus ; une racine de bibliothèque de symboles de plus.

#### `api.add_font_format(label, extensions, *, font_name, glyph, metrics, kerning=None, characters=None, clear=None, dirs=(), clonable=False, filter_label='')`

Un format de polices lu sur le poste (jamais redistribué) : `font_name(chemin)` → nom ou `None` ;
`glyph(chemin, caractère)` → `(Path, avance)` ; `metrics(chemin)` → `{'upem', 'ascent', 'descent', 'cap'}` ;
`kerning(chemin, gauche, droite)` ; `characters(chemin)` → codes ; `clear()` ; `dirs` : ses dossiers ;
`filter_label` : le libellé de son filtre dans la liste des polices.

#### `api.add_theme(theme)`

Un thème de l’interface (`{'key', 'name', 'dark', 'colors', 'canvas'}` ; les couleurs absentes sont calculées).

### 5.7 BAT et devis

- `api.add_bat_price(fn)` : `fn(objets)` → texte du prix d’une gravure (`'72,00 € HT'`) ou `None`.
- `api.add_bat_page(fn)` : `fn(dessin, gravures, reglage_bat)` → `(titre, [lignes])` ou `None` : une page des prix
  à part, le BAT passe à deux pages.
- `api.add_quote(fn, ready=None, window=None)` : `fn(dessin, gravures, reglage_bat_ou_None)` → dict du devis (`numero`, `date`,
  `client`, `reference`, `notes`, `devise`, `lignes` : `[{designation, quantite, prix_unitaire, total, …}]`) ou
  `None` ; `ready()` : sonde légère, vrai si un devis est réglé. Le dict peut donner `delais` :
  `[{cle, total, majoration, libelle, duree}]` (clés `standard`, `eco`, `garanti` ; seule la clé est obligatoire) :
  la page les montre en cases à cocher, remplissables dans le PDF (devis à choix multiple) ; libellé et durée vides :
  ceux de la mise en page (onglet « Délais »).
  `window(fenetre, fenetre_bat, gravures, exec_dialog)` (23/12) : ouvre la fenêtre du devis de ces gravures par-dessus
  le BAT, qui montre alors un bouton « Devis… » et se refait à sa fermeture ; le dessin reste protégé, sauf
  `Document.extra`.
  Réglages du devis (19/12) : un BAT reste ouvert pendant qu’on travaille dans un autre onglet ; il garde jusqu’au
  bout les réglages du devis de son ouverture (`vectordrive.io.quote_hold`). Gardez les vôtres sous `devis/…`, lisez-les
  et écrivez-les à chaque appel par `vectordrive.portable.settings()` (ou les réglages reçus) : depuis un BAT, ce sont
  les siens. Un tarif ou un montant n’est alors pas écrit sur le poste : « Garder pour les prochains devis » y écrit ce
  que l’utilisateur confirme, ou la validation du BAT si F10 › BAT le veut (20/12). Un plugin qui ouvre lui-même un BAT
  (`open_bat(suite)`) appelle `bat_validated()` dans sa suite, une fois le BAT écrit.
- `api.add_quote_options(cle, champs=None)` : réglages d’affichage (page 2 choisie, mise en page), retenus d’un BAT à
  l’autre sans rien demander ; `champs` : ceux du JSON qui en sont (nom ou chemin), sinon toute la clé. Un réglage non
  déclaré est traité comme un prix.
- `api.add_quote_labels(fn)` : `fn(cle, chemin)` → le nom d’un de ces réglages dans cette liste, ou `None` (sa clé) ;
  `chemin` : les champs dans son JSON. Des réglages de même nom vont ensemble.
- `api.add_quote_page(fn, name='', chosen=None, choose=None, layout=None, prepare=None, note=None)` :
  `fn(dessin, gravures, reglage_bat, devis)` → une page propre au plugin pour la page 2 du BAT (« Joindre le devis en
  page 2 »), ou `None` : la page du devis. `devis` : le dict d’`add_quote`, complété (numéro, date, référence, client).
  Appelée dans le fil de calcul. La page a `prims`, `width`, `height` (mm), `fields` et `pdf_fields()`, comme
  `vectordrive.io.quote_page.QuotePage` (une case de `fields` avec `'coche': True` est cochée d’office), et peut avoir `rappels` (lignes dites une fois le BAT écrit). Une exception : le
  BAT est écrit sans page 2, et la barre d’état dit pourquoi (tel quel pour `quote_page.PageRefused`).
  Avec `name`, `chosen()` et `choose(on)` : la fenêtre du BAT propose « Page 2 : aucune / devis détaillé / `name` ».
  `layout(fenetre, fenetre_bat, gravures, exec_dialog)` : la fenêtre de mise en page de cette page ;
  `note(fenetre, dessin, gravures)` → `{'refus': '', 'rappels': []}`, dit sous le choix, sans long calcul ;
  `prepare(fenetre)` : dans le fil de l’interface juste avant l’écriture ; rend, s’il faut, une fonction appelée après.
- `api.add_blackbox_section(nom, libelle, actuel)` : les réglages de devis du plugin scellés dans la boîte noire du
  devis (`vectordrive.io.blackbox`) : paramètres figés pour les postes, programmés par la direction (mot de passe,
  dont seule une empreinte salée est gardée). `actuel(reglages)` → les réglages actuels du poste (dict JSON), repris
  à la première programmation. Lecture : `blackbox.section(nom)` → la section, `None` sans boîte noire ; lève
  `blackbox.BlackBoxError` (message clair à montrer, devis refusé) si la boîte est introuvable, altérée, remplacée ou
  sans cette section — jamais de repli sur les réglages du poste. Hors `blackbox.is_direction()`, ne montrez pas ces
  paramètres ; en mode direction, scellez-les par `blackbox.program({nom: réglages})` (rend `''`, ou un message à
  montrer : le fichier était altéré, les autres réglages sont oubliés). La fenêtre de la boîte noire :
  `vectordrive.ui.blackbox_dialog.open_blackbox(parent)`.
- `api.add_blackbox_fields(nom, champs)` (09/12) : les champs de cette section, `[(cle, libelle)]` ou
  `[(cle, libelle, etat_d_office)]`. La direction donne à chacun un état (fenêtre de la boîte noire › « Champs des
  techniciens… », scellé dans la boîte) : `blackbox.HIDDEN` (`'masque'`, d'office : le technicien ne le voit pas, la
  valeur scellée s'applique), `blackbox.SHOWN` (`'affiche'` : vu en lecture seule, valeur scellée) ou
  `blackbox.FREE` (`'technicien'` : il le règle ; gardez sa valeur sur le poste ou dans le document, jamais dans la
  boîte — la valeur scellée n'est que celle d'office). Lecture : `blackbox.policy(nom)` → `{cle: etat}` (champs
  déclarés, état scellé sinon celui d'office ; `None` sans boîte noire ; `BlackBoxError` si elle est inutilisable).
  Une boîte d'avant le 09/12 n'a aucun état scellé : chaque champ prend celui d'office. Appliquez ces états partout
  où le paramètre se voit : fenêtre, textes copiés, pages et remarques du BAT. Le cœur en fait autant pour la page
  du devis (`quote_page.PAGE_FIELDS`). Écriture (mode direction) : `blackbox.set_policy({nom: {cle: etat}})`.

### 5.8 Traductions

#### `api.add_translations(lang, table)`

`table` : `{texte français : traduction}` pour la langue `lang` (`'en'`). Le cœur a le dernier mot sur ses propres
textes. Dans le code du plugin, passez chaque texte montré à `vectordrive.i18n.tr` (littéral français, gabarits
`str.format`). Conseil : une table `i18n/en.json` livrée dans le paquet.

```python
def register(api):
    import json
    import pathlib
    table = pathlib.Path(__file__).with_name('i18n') / 'en.json'
    if table.exists():
        api.add_translations('en', json.loads(table.read_text(encoding='utf-8')))
```

### 5.9 Réglages et données du plugin

Il n’y a pas d’espace de réglages réservé par plugin : tous partagent les réglages de l’application
(`window.settings`, ou `vectordrive.portable.settings()` hors de la fenêtre — un `QSettings`). Règles :

- **préfixez toutes vos clés** du nom de votre plugin : `demo_cnc/vitesse_max` ;
- **n’écrivez pas les clés du cœur** (`vue/…`, `fao/…`, `panneaux_colonnes/…`…) ; pour changer une valeur
  d’office du cœur, employez `api.set_defaults('options', …)` ;
- vos fichiers vont sous `vectordrive.portable.data_dir() / '<votre module>'` (ou un dossier que l’utilisateur a
  choisi) ; le dossier du paquet est en lecture seule (il est remplacé à la mise à jour) ;
- des données attachées **au dessin** vont dans `doc.extra['<votre module>:…']` : valeurs JSON seulement (le
  reste n’est pas enregistré dans le `.vdz`) ; `window.push_undo(label, keys=('<votre module>:…',))` les rend
  annulables.

### 5.10 Vérifications, « À propos » et distribution

- `api.add_autotest(name, fn)` : une vérification de `VectorDrive.py --autotest` ; `fn()` rend le texte du résultat
  et lève en cas d’échec.
- `api.add_about(line)` : une ligne dans Aide › À propos.
- `api.set_update_manifest(name)` : nom du manifeste de mise à jour suivi par une édition qui embarque le plugin.

### 5.11 Accueil du premier lancement

#### `api.add_welcome(key, label, show, *, version=1)`

Une fenêtre d’accueil du plugin, proposée **une fois par profil** : au premier lancement avec le plugin, ou au
premier lancement d’une version du plugin qui l’apporte (un profil d’avant n’a rien retenu). `show(window)` montre
la fenêtre (modale) et rend la décision de l’utilisateur :

| Valeur rendue | Sens | Ensuite |
|---|---|---|
| `'fait'` (`vectordrive.ui.welcome.DONE`) | choix appliqués | plus proposé, sauf `version` plus grande |
| `'plus_tard'` (`vectordrive.ui.welcome.LATER`) | « Plus tard », ou fenêtre fermée par sa croix | reproposé au lancement suivant, une fois, puis tenu pour vu |
| `'jamais'` (`vectordrive.ui.welcome.NEVER`) | « Ne plus demander » | plus jamais proposé de lui-même |

Le cœur s’occupe du reste (`vectordrive.ui.welcome`) :

- **le moment** : à un lancement ordinaire de l’application (sans fichier ni lots donnés en argument, ni nouvelle
  fenêtre, ni script : sinon au lancement ordinaire suivant), une fois la fenêtre principale montrée, la session
  rouverte et la question des dessins récupérés posée ; une fenêtre modale encore ouverte, il attend qu’elle se
  ferme. **Un seul accueil par lancement** : celui d’un second plugin attend le lancement suivant ;
- **le silence** : jamais sans écran (plateforme Qt `offscreen` ou `minimal` : essais, `VectorDrive.py --autotest`),
  jamais avec `VECTORDRIVE_NO_WELCOME=1`, jamais pour une fenêtre principale créée par un essai ;
- **la mémoire** : réglages `accueil/<key>` (version vue, ou `jamais`) et `accueil/<key>_plus_tard` du profil ;
- **la relance** : F10 › Général › « Relancer l’accueil » (avec le `label` quand plusieurs plugins en ont un) valide
  les options puis appelle `show(window)` ; « Plus tard » n’y change rien de ce qui est retenu.

Une exception dans `show` est dite dans la barre d’état, écrite dans le journal des erreurs et comptée comme « Plus
tard ». Montez `version` quand l’accueil pose de nouvelles questions.

**Les choix sont des options du cœur, déjà dans F10 : pas de réglage parallèle.** L’accueil ne les écrit pas
lui-même (les clés du cœur restent en lecture seule, [§ 8.2](#82-règles-à-respecter)) : il les confie à
`vectordrive.ui.welcome.apply_choices(window, {clé: valeur})`, qui les contrôle (clé de `vectordrive.ui.options`
de nature simple — case, nombre, liste, thème, texte — ou `raccourcis/jeu`, le jeu de raccourcis de F10 ›
Raccourcis ; une valeur hors des choix lève `ValueError` sans rien écrire), n’écrit que ce qui change, puis les met en
œuvre comme OK de F10 (thème, ruban, raccourcis). Pour un aperçu immédiat défait si l’utilisateur renonce :
`vectordrive.ui.welcome.snapshot(settings, clés)` à l’ouverture, `vectordrive.ui.welcome.restore(window, instantané)`
à « Plus tard » ou « Ne plus demander ».

```python
def accueil(window):
    from PySide6.QtWidgets import QMessageBox
    from vectordrive.i18n import tr
    from vectordrive.ui import welcome
    rep = QMessageBox.question(window, tr('Démo CNC'), tr('Passer au thème sombre ?'),
                               QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    if rep == QMessageBox.StandardButton.Yes:
        welcome.apply_choices(window, {'vue/theme': 'sombre'})
    return welcome.DONE


def register(api):
    if hasattr(api, 'add_welcome'):                  # cœur d'avant l'accueil : rien
        api.add_welcome('demo_cnc', 'Démo CNC', accueil)
```

Pour les essais du plugin, donnez à la fonction de la fenêtre un moyen de ne pas l’exécuter (`exec_dialog=False`,
`params=`) : une fenêtre modale réelle bloque un essai.

### 5.12 Points d’extension entre plugins

Un plugin offre à un autre un objet (une fonction, une classe, une table…) **sans import direct** de l’un dans
l’autre : celui qui l’offre le déclare par `api.provide(nom, objet)`, celui qui l’emploie le prend par
`api.require(nom)` et déclare le premier dans `depend`, pour qu’il soit chargé avant lui.

```python
# plugin « demo_cnc » : offre ses machines
PLUGIN = {'nom': 'Démo CNC', 'version': '1.2.0', 'api': 1}


def register(api):
    api.provide('demo_cnc.machines', {'demo_fraiseuse': {'course_x': 400}})


# plugin « demo_atelier » (un autre paquet) : s'en sert
PLUGIN = {'nom': 'Démo atelier', 'version': '1.0.0', 'api': 1,
          'requiert': {'vectordrive': '>=1.140'}, 'depend': {'demo_cnc': '>=1.2'}}


def register(api):
    machines = api.require('demo_cnc.machines')                 # chargé avant : ses déclarations sont là
    api.set_defaults('demo_atelier', {'course_x': machines['demo_fraiseuse']['course_x']})
```

- Nommez le point d’extension du nom de votre module (`demo_cnc.…`) : les noms sont globaux. Un nom déjà offert
  par un autre plugin est refusé (`ValueError`) ; un second `provide` du même plugin remplace le premier.
- `api.require(nom)` d’un nom absent lève `LookupError` (le plugin est alors en erreur, s’il ne la rattrape pas) ;
  `api.require(nom, None)` rend `None` à la place, pour un emploi facultatif (sans `depend`, l’ordre de chargement
  n’est pas garanti : appelez-le plutôt dans une commande ou un `on_window`).
- L’objet est partagé tel quel : ce n’est pas un bac à sable (§ 8).

---

## 6. Agir sur le dessin et la fenêtre depuis une commande

Une commande reçoit la fenêtre. Voici ce qu’un plugin peut employer, avec la réserve du [§ 7](#7-ce-qui-est-stable-ce-qui-est-interne)
(ces attributs de la fenêtre ne sont pas encore couverts par le numéro d’API).

| Besoin | Moyen |
|---|---|
| le dessin affiché | `window.canvas.doc` (`Document` : `layers`, `extra`, `add(item, layer=None)`) |
| la sélection | `window.canvas.selection` (liste) ; sélectionner : `window.canvas.select(items)` |
| un pas d’annulation **avant** de modifier | `window.push_undo(label, with_cam=False, keys=())` |
| redessiner après une modification | `window.canvas.invalidate()` puis `window.canvas.documentChanged.emit()` |
| un message | `window.statusBar().showMessage(texte, millisecondes)` |
| les réglages | `window.settings` |
| la liste FAO | `window.cam_panel.refresh()` |
| la commande d’une autre clé | `window.A[clé]` (un `QAction`) |
| ouvrir un fichier | `window.open_path(chemin)` |

```python
def ajouter_repere(window):
    from vectordrive.core import geom
    from vectordrive.core.document import Shape
    from vectordrive.i18n import tr
    window.push_undo(tr('Repère Démo CNC'))
    contour = geom.Contour([geom.Line((0.0, 0.0), (10.0, 0.0))], False)
    window.canvas.doc.add(Shape(path=geom.Path([contour])))
    window.canvas.invalidate()
    window.canvas.documentChanged.emit()
    window.canvas.update()
```

### 6.1 Stylet d’une tablette graphique

Sans plugin, le stylet marche comme une souris : Qt rejoue chaque événement du stylet en événement de souris. Le
plan de travail (`window.canvas`, un `vectordrive.ui.canvas.Canvas`) offre deux portes à un plugin de tablette :

| Moyen | Rôle |
|---|---|
| `window.canvas.tablet_listeners` | liste d’écouteurs `fn(canvas, ev)` ; `ev` est un `QTabletEvent` du plan de travail (`TabletPress`, `TabletMove`, `TabletRelease` ; pression, inclinaison, bouton, bout gomme par `ev.pointerType()`). Ils sont appelés dans l’ordre jusqu’au premier qui rend vrai : l’événement est alors **pris** (accepté, Qt n’en fait pas d’événement de souris) ; sinon il est ignoré et Qt le rejoue en souris, comme sans plugin. Un écouteur en erreur est noté au journal des erreurs et passé |
| `window.canvas.pressure` | facteur de pression posé par un écouteur (`None` d’office : souris) ; les outils à pinceau le lisent par `window.canvas.pressure_scale()` (borné entre 0,02 et 4 ; 1 sans pression) : rayon de la gomme et du pinceau à aplat (un rayon par point du passage), force de SculptArt et de Liquéfier. Quand elle est oubliée : le cœur la remet à `None` au premier appui ou déplacement d’une vraie souris (ni stylet, ni rejoué d’après lui) — jamais au relâchement, que l’outil lit encore ; l’écouteur la remet lui-même à `None` quand son geste finit (après le relâchement, et à la sortie de proximité), pour que le survol montre la taille réglée |

Les événements d’entrée et de sortie de proximité (`TabletEnterProximity`, `TabletLeaveProximity`) ne vont pas au
plan de travail mais à l’application : un filtre d’événements posé sur `QApplication.instance()` les reçoit (donnez-lui
la fenêtre pour parent : il s’en va avec elle). Un écouteur qui prend les événements rejoue lui-même ce qu’il veut en
souris (`QApplication.sendEvent(canvas, QMouseEvent(...))`, avec le périphérique du stylet pour garder la pression) ;
un geste commencé (appui pris) se prend jusqu’au relâchement.

```python
def au_demarrage(window):
    canvas = window.canvas
    if not hasattr(canvas, 'tablet_listeners'):          # cœur trop ancien : rien à brancher
        return

    def oublier():
        canvas.pressure = None                           # le geste fini : le survol montre la taille réglée

    def ecouteur(canvas, ev):
        from PySide6.QtCore import QEvent, QTimer
        if ev.type() == QEvent.Type.TabletRelease:
            QTimer.singleShot(0, oublier)                # après le relâchement que Qt rejoue en souris
        else:
            canvas.pressure = 0.2 + 0.8 * ev.pressure()  # le rayon de la gomme va de 20 % à 100 %
        return False                                     # Qt rejoue le stylet en souris, comme d'habitude

    canvas.tablet_listeners.append(ecouteur)


def register(api):
    api.on_window(au_demarrage)
```

---

## 7. Ce qui est stable, ce qui est interne

| Niveau | Contenu | Promesse |
|---|---|---|
| **API publique** | `PLUGIN` (dont `requiert` et `depend`), `register(api)`, chaque méthode de `vectordrive.plugins.Api` et les signatures des fonctions qu’on lui donne (posts, lecteurs, fournisseurs…), `vectordrive.plugins.API_VERSION`, `vectordrive.plugins.default`, `vectordrive.plugins.version_ok`, `vectordrive.plugins.OPTIONS_VERSION` | un changement incompatible fait monter `API_VERSION` |
| **Modèle de données** | `vectordrive.core.document` (`Document`, `Layer`, `Shape`, `Group`, `Text`), `vectordrive.core.geom` (`Path`, `Contour`, `Line`…), `vectordrive.cam.model` (`Toolpath`, `Move`, `CamTool`, `CamSetup`), `vectordrive.cam.post.PostResult`, `vectordrive.cam.catalog.Entry`, `vectordrive.i18n.tr`, `vectordrive.portable.settings` / `vectordrive.portable.data_dir`, `vectordrive.ui.workdirs.start_folder`, `vectordrive.ui.options.value`, `vectordrive.cam.blank_tapping.register_writer`, l’accueil du premier lancement : `vectordrive.ui.welcome.apply_choices`, `vectordrive.ui.welcome.snapshot`, `vectordrive.ui.welcome.restore`, `vectordrive.ui.welcome.DONE` / `vectordrive.ui.welcome.LATER` / `vectordrive.ui.welcome.NEVER` (§ 5.11) | changements additifs ; un champ retiré est annoncé dans le CHANGELOG |
| **Fenêtre (toléré)** | les attributs de la fenêtre du [§ 6](#6-agir-sur-le-dessin-et-la-fenêtre-depuis-une-commande) (stylet compris, § 6.1), `window.add_workspace`, `window.plugin_docks` | utilisable ; peut changer d’une version à l’autre |
| **Interne** | tout nom qui commence par `_`, les tables de module (`vectordrive.ui.columns`, `vectordrive.ui.shortcuts`…), `REGISTRY` lu ou écrit directement, les classes de l’interface (`OptionsDialog`, `CamPanel`…) | aucune ; à ne pas employer |

**À ne pas faire** : remplacer une méthode ou une fonction du cœur (« monkey-patch »), envelopper le constructeur
d’une fenêtre du cœur, remplacer une fonction de Qt même le temps d’un appel, écrire dans les tables d’un module du
cœur, appeler une méthode privée de la fenêtre. Si un point d’extension manque, demandez-le : c’est ainsi que
l’API grandit (`after=`, `host=`, `add_config_data`… sont venus de besoins de plugins).

---

## 8. Droits et ressources d’un plugin

### 8.1 Ce qu’il en est aujourd’hui

Un plugin est du **code Python exécuté dans le processus de VectorDrive, avec les droits de l’utilisateur**. Il
n’y a pas de bac à sable : techniquement, un plugin peut lire et écrire des fichiers, ouvrir le réseau, lancer un
programme, modifier le cœur en mémoire. **N’installez que des plugins dont vous connaissez l’auteur.**

Ce que le cœur garantit déjà :

- un plugin ne casse ni le démarrage ni la construction de la fenêtre (exceptions rattrapées et affichées) ;
- version d’API, version du cœur demandée (`requiert`) et dépendances (`depend`) contrôlées avant `register` ;
- un plugin peut être désactivé dans F10 › Plugins sans être retiré (§ 4.4) ;
- archive contrôlée à l’ajout : pas de paquet nommé `vectordrive`, pas de chemin qui sorte du dossier des plugins,
  pas de paquet racine qui ne soit pas un plugin ;
- les bibliothèques d’un plugin (`_lib`) passent **après** celles du cœur dans `sys.path` : une bibliothèque
  apportée par `_lib` ne remplace pas celle de VectorDrive. Attention : le dossier du plugin lui-même est mis en
  **tête** de `sys.path` (pour importer son paquet) ; un module rangé à côté du paquet, dans ce dossier, pourrait
  donc masquer un module du même nom — ne rangez rien d’autre que des paquets de plugin et `_lib` dans un dossier
  de plugins ;
- l’assistant IA de VectorDrive **ne lance jamais** une commande de plugin (`vectordrive.agent.tools.denied`) ;
- `VECTORDRIVE_NO_PLUGINS=1` démarre sans aucun plugin.

### 8.2 Règles à respecter

Ces règles sont le contrat entre le cœur et ses plugins ; elles préparent l’encadrement proposé au [§ 10](#10-proposé-pas-encore-disponible).

| Ressource | Règle |
|---|---|
| **Démarrage** | `register` ne fait que déclarer : rapide (quelques millisecondes), sans fenêtre, sans réseau, sans lecture lourde ; elle est appelée dans plusieurs processus |
| **Fichiers** | écrire seulement sous `vectordrive.portable.data_dir() / '<module>'`, dans un dossier choisi par l’utilisateur, ou dans le dossier temporaire du système (effacé ensuite) ; jamais dans le dossier du paquet ni dans celui de l’application ; jamais d’effacement hors de ses propres dossiers |
| **Disques réseau** | ne pas lire un partage réseau au démarrage ni dans une fabrique de panneau : un partage injoignable figerait l’application ; lire à la demande, avec un délai |
| **Réseau** | aucune connexion sans un geste de l’utilisateur ; dire où l’on se connecte |
| **Programmes externes** | les lancer seulement sur un geste de l’utilisateur ; jamais en tâche cachée permanente |
| **Réglages** | clés sous `<module>/` ; les clés du cœur en lecture seule (valeurs d’office par `set_defaults` ; choix de l’utilisateur dans un accueil par `vectordrive.ui.welcome.apply_choices`) |
| **Dessin** | modifier le dessin seulement dans une commande, après `window.push_undo` ; données propres dans `doc.extra['<module>:…']` |
| **Interface** | ses commandes, panneaux et onglets seulement ; ne pas déplacer, cacher ni restyler ceux du cœur |
| **Fils d’exécution** | tout fil ou minuteur s’arrête avec la fenêtre (`stop()` d’un onglet de travail, `destroyed` d’un widget) |
| **Mémoire** | pas de cache sans borne ; libérer à la fermeture d’un dessin |
| **Erreurs** | ne pas avaler silencieusement : une erreur attendue se dit dans la barre d’état, une imprévue remonte (journal) |
| **Système** | registre de Windows, `ctypes`, chemins `C:/` : seulement derrière un test de plateforme, avec un repli sous macOS |

---

## 9. Bonnes pratiques et essais

- **Imports paresseux** : au niveau du module `__init__.py`, rien que le manifeste et de quoi déclarer ; Qt et les
  modules lourds s’importent dans les commandes et les fabriques.
- **Un module par sujet** (`post.py`, `panneau.py`…) ; `register` reste lisible en une page.
- **Libellés en français, traduits par la table** ; gabarits `str.format`, jamais de concaténation de phrases.
- **Testez sans le profil de l’utilisateur** : réglages, données et plugins redirigés par les variables
  d’environnement, `VECTORDRIVE_NO_PLUGINS` pour comparer avec le cœur seul.

```python
"""Essais du plugin Démo CNC (unittest)."""
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'essai.ini'))

from vectordrive import plugins  # noqa: E402

RACINE = pathlib.Path(__file__).resolve().parents[1]      # le dossier qui contient demo_cnc/


class Chargement(unittest.TestCase):
    def setUp(self):
        plugins.reset()
        self.addCleanup(plugins.reset)

    def test_le_plugin_se_charge(self):
        info = plugins.load_module('demo_cnc', RACINE)
        self.assertTrue(info.ok, info.error)
        self.assertIn('demo_gcode', plugins.REGISTRY.posts)

    def test_le_post_ecrit_un_programme(self):
        from vectordrive.cam.model import CamSetup
        plugins.load_module('demo_cnc', RACINE)
        _label, write = plugins.REGISTRY.posts['demo_gcode']
        self.assertIn('M30', write([], CamSetup()).text)
```

Les essais peuvent lire `REGISTRY` pour vérifier ce que le plugin a déclaré ; le code du plugin, lui, ne le fait
pas.

---

## 10. Proposé (pas encore disponible)

Les points suivants sont des **propositions** pour encadrer les plugins ; aucun n’existe encore dans le cœur. Ne
les employez pas avant qu’ils passent dans les parties précédentes de ce document.

- **Permissions dans le manifeste** (`requiert` et `depend` sont disponibles, § 3.2) :
  `'permissions': ['fichiers:donnees', 'reseau', 'processus', 'registre']` (ressources demandées, montrées dans F10
  › Plugins et à l’ajout d’une archive).
- **Façade de ressources** : `api.settings()` (réglages déjà préfixés par le nom du plugin), `api.data_dir()`
  (dossier de données du plugin, créé au besoin), `api.log(texte)` (journal du plugin, avec son nom).
- **Interface sans attributs de la fenêtre** : `api.add_workspace_command(key, label, fabrique)`,
  `api.on_document_changed(fn)`, `api.on_selection_changed(fn)`, `api.add_icon(nom, chemin_svg)`.
- **Mise à l’écart automatique** d’un plugin dont la commande échoue à répétition, avec un message (la case par
  plugin de F10 › Plugins est disponible, § 4.4 ; les points d’extension entre plugins aussi, § 5.12).
