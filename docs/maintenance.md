# Maintenance ciblée

Le cœur compte environ 460 modules et 1 500 fichiers d'essais. Pour un changement, on lance d'abord les essais
qui le concernent — quelques fichiers, en quelques minutes — puis, avant une publication, la suite entière
(`outils/tests_paralleles.py`, que `outils/fin_de_round.sh` lance). Ce document dit où chercher quoi, comment trouver
les essais d'un changement, et donne la carte de tous les modules du paquet `vectordrive`.

## Lancer la suite entière

```
python outils/tests_paralleles.py                    # un processus par cœur (quatre au moins)
python outils/tests_paralleles.py --processus 6      # ou la variable VD_ESSAIS_PROCESSUS
python outils/tests_paralleles.py --morceau 12 48    # un seul des 48 morceaux, dans ce processus
```

Les fichiers d'essais sont répartis en 48 morceaux, toujours les mêmes ; chaque processus libre prend le suivant. Un
morceau bloqué est arrêté au bout de 40 minutes, avec tout ce qu'il a lancé et la pile de chaque fil. Les erreurs sont
reprises à la fin, et la dernière ligne dit le nombre d'essais, la durée et « OK » ou non.

Les morceaux tournent en même temps : un essai ne compare donc jamais une durée à un nombre de secondes juste au-dessus
de ce qu'on mesure sur un poste libre. Il compte (accès, cadres, calculs lancés), ou compare au même travail mesuré au
même moment, ou mesure le temps de calcul du fil (`time.thread_time`).

## Lancer les essais ciblés

`outils/essais_cibles.py` lit le dépôt (sans rien importer ni exécuter) et donne, pour des fichiers modifiés, les
essais à lancer, du plus lié au moins lié, en liste bornée, avec les commandes prêtes à copier :

```
python outils/essais_cibles.py                                  # git diff --no-renames HEAD + fichiers non suivis
python outils/essais_cibles.py vectordrive/core/geom.py         # fichiers donnés (noms modifiés tirés de git)
python outils/essais_cibles.py --depuis v1.200.0                # tout ce qui a changé depuis une révision
python outils/essais_cibles.py --avant ../arbre_d_avant         # arbre sans git : comparé à l'arbre d'avant
python outils/essais_cibles.py vectordrive/ui/view3d.py --fonction paintGL
python outils/essais_cibles.py --max 25 --lot 3 --detail        # plus d'essais, toutes les raisons
python outils/essais_cibles.py --json                           # pour un script
```

Exemple : le changement du round 1350 (`--avant` sur l'arbre du round 1349) :

```
Fichiers modifiés (5) : CHANGELOG.md, JOURNAL.md, tests/test_round1350.py, tests/test_round215.py, __init__.py
Noms modifiés (7) : +ROOT, +TestForwardFromTemp, … TestInstance.test_forward_opens_tab, __version__
Essais ciblés : 15 sur 1317 liés
  tests.test_round1350      1460  modifié ; lit tests/test_round215.py (chemin écrit) ; importe tests/test_round215.py ; +1
  tests.test_round215       1120  modifié ; importe __init__.py
  tests.test_round1048       720  lit tests/test_round1350.py (parcourt tests/) ; lit tests/test_round215.py (parcourt tests/) ; …
  tests.test_round1262       720  lit CHANGELOG.md (chemin écrit) ; lit JOURNAL.md (chemin écrit) ; importe __init__.py
  tests.test_round1033       420  lit __init__.py (nom écrit) ; importe __init__.py
  tests.test_round1257       420  lit JOURNAL.md (chemin écrit) ; importe __init__.py
  tests.test_round75         160  dépend de CHANGELOG.md (2 pas, par ui.news) ; importe __init__.py
  tests.test_round211        160  dépend de JOURNAL.md (2 pas, par outils.exporter_public) ; importe __init__.py
  tests.test_round1324       120  importe __init__.py
  …
Essais de tout le paquet : tests.test_round52 tests.test_round100 tests.test_round1048 tests.test_round1127 …
Écarté : tests.test_round6 (attend en.json complet, mis à jour par la chaîne : passe avec la suite entière)
Commandes (lots de 3) :
  python -X faulthandler -m unittest tests.test_round1350 tests.test_round215 tests.test_round1048
  …
```

Lire la sortie :

- **Essais ciblés** : les mieux notés d'abord (`--max`, 15 par défaut). Les points s'additionnent : essai modifié
  1 000, lit le texte du fichier 300, cite un nom modifié 200 (90 s'il n'importe pas le module : homonyme possible),
  importe le module 120, à 2 pas 40, à 3 pas 12 ; au-delà de 3 pas un import ne lie plus (`ui/main_window.py`
  importe presque tout). À égalité, l'essai qui importe le moins de modules passe d'abord, puis le plus récent.
- **Essais de tout le paquet** : ceux qui parcourent tous les modules (pyflakes, mots interdits, signaux branchés,
  itérateurs d'arbre…), donnés dès qu'un fichier Python change ; `tests.test_round52` en tête, puis l'essai de la
  carte quand un module du paquet est ajouté ou retiré.
- **Note** : ce qu'il reste à faire avant les essais (régénérer la carte, reconstruire le module natif…).
- **Écarté** : `tests.test_round6` attend `en.json` complet (la chaîne le met à jour) : il passe avec la suite
  entière (`--sans-exclusion` le garde).
- **Commandes** : par lots de 3 fichiers ; chaque lot dans un seul processus, l'un après l'autre, avec
  `QT_QPA_PLATFORM=offscreen` et `PYTHONIOENCODING=utf-8` (les essais isolent eux-mêmes réglages, Temp et
  `%LOCALAPPDATA%` : `tests/__init__.py`).

### Comment l'outil trouve les liens

Un essai (`tests/test_*.py`) est lié à un fichier modifié quand :

1. il est lui-même modifié ;
2. il lit le **texte** du fichier : chemin écrit (`ROOT / 'vectordrive' / 'ui' / 'main_window.py'`, `os.path.join`,
   un nom de fichier seul dans un essai qui part de `__file__`), `inspect.getsource(module ou fonction)`,
   `module.__file__`, ou un dossier parcouru (`glob`, `rglob`, `iterdir`, `os.walk`) ; ce que lit un module d'aide de
   `tests/` vaut pour chaque essai qui l'importe ;
3. il **cite** un nom modifié ou retiré : fonction, méthode, classe ou constante de tête dont le texte diffère de la
   version d'avant (git, `--avant`, ou `--fonction`) ; les fonctions Rust (`fn`) de `natif/` aussi. Un nom ajouté
   (marqué `+`) n'est pas cherché, ni un nom défini dans `tests/` ; un nom cité par plus de 40 essais est trop commun
   pour cibler (il est dit) ; cité par un essai qui n'importe pas le module, il ne compte que s'il est rare
   (5 essais au plus : « homonyme ? ») ;
4. il **importe** le module, directement ou par d'autres (graphe d'import statique ; `mock.patch('vectordrive.x.y…')`
   compte comme un import ; les modules que le registre des formats charge par leur nom —
   `import_module(f'vectordrive.io.{module}')` avec `_lazy('dxf', …)` — aussi ; un module du paquet qui lit un
   fichier de données par un chemin écrit — `CHANGELOG.md` lu par `ui/news.py` — compte comme modifié, à un pas).

Module **retiré ou renommé** : les modules et les essais qui l'importent encore (ils cassent) sont donnés, marqués
« (retiré) », comme les essais qui lisaient son chemin. En mode git, `--no-renames` donne l'ancien et le nouveau nom.
Un module du paquet ajouté ou retiré range d'office l'essai de la carte dans « Essais de tout le paquet », avec la
commande qui régénère la carte.

Liens que le code ne montre pas, déclarés dans l'outil (`LIENS`) :

- traductions `ressources/i18n/*.json` (nom de fichier calculé par `i18n.py`) → module `i18n`, et les essais qui
  appellent `set_language` ;
- sources Rust `natif/vdpathops/src/*.rs` → module natif `vdpathops` et ses enveloppes (`*_native.py`) ; la sortie
  rappelle que les essais chargent `vectordrive/vdpathops.pyd`, à reconstruire d'abord.

Le dépôt est parcouru à chaque lancement (une dizaine de secondes) : aucune liste de fichiers n'est figée, un
module ajouté ou un fichier découpé en plusieurs est pris tel quel.

Ce que l'outil ne voit pas : un autre import dont le nom est calculé, un fichier lu sous un nom calculé (hors
`LIENS`), ce qu'un sous-processus importe (l'application lancée par un essai), un essai du plugin. `tests/__init__.py`
est chargé par chaque essai : modifié, la sortie conseille la suite entière. En cas de doute sur un changement large
(classe de base, fonction très partagée), lancer la suite entière.

## Où chercher quoi

| Sujet | Où |
|---|---|
| Document, objets, calques, couleurs | `core/document.py` (modèle), `core/geom.py` (géométrie exacte), `ui/layers.py` |
| Opérations sur les tracés (booléens, décalages, congés) | `core/pathops.py`, `core/parallel.py`, `core/trim.py`, `core/nodes.py` |
| Textes et polices | `core/text.py`, `core/fonts.py`, `core/fontformats.py` (formats des plugins), `ui/textbar.py` |
| Plan de travail, outils de dessin à la souris | `ui/canvas.py`, `ui/tools.py`, `core/snap.py` (accrochage) |
| Fenêtre principale, commandes, menus | `ui/main_window.py` et, découpée par sujet, `ui/mainwin/` (voir « Paquets décrits en bloc ») ; `ui/ribbon.py`, `ui/shortcuts.py` |
| Colonnes et panneaux | `ui/columns.py`, `ui/column_tabs.py`, `ui/panel_window.py`, `ui/doctabs.py` |
| Options (F10) | `ui/options.py` (déclaration et lecture : `value(settings, 'section/cle')`) |
| Formats : registre, lecture, écriture | `io/registry.py`, puis `io/dxf.py`, `io/svg.py`, `io/pdf.py`, `io/vnd.py`, `io/vnd_write.py`, `io/native.py` (.vdz) |
| STEP et 3D | `io/neostep/step3d.py` (lecture en volume), `io/mesh3d.py` (STL, 3D XML), `io/mesh_exchange.py` (3MF, OBJ), `io/write3d.py`, `core/solids.py` |
| Vue 3D, mesure, sélection | `ui/view3d.py`, `core/measure3d.py`, `core/pick3d.py`, `core/nav3d.py`, `ui/measure3d_mode.py` |
| FAO : modèle, calcul des parcours | `cam/model.py`, `cam/strategies.py` (2D, 2,5D), `cam/advanced.py`, `cam/mill3d.py` (3D), `ui/cam_panel.py` |
| Post-processeurs et programmes | `cam/post/__init__.py` (cadre ; les post-processeurs viennent des plugins), `cam/ncread.py`, `cam/postcheck.py`, `cam/rapid_check.py` |
| Outils d'usinage | `cam/toollib.py`, `ui/toollib_dialog.py`, `ui/tool_picker.py` |
| Trait des déplacements hors matière (toutes les vues) | `cam/travel.py` |
| Simulation | `cam/simulate.py`, `cam/relief.py`, `ui/sim_dialog.py` |
| BAT, devis, mails | `io/proof.py`, `io/quote_page.py`, `io/blackbox.py`, `io/mail_request.py`, `io/mailcraft.py` |
| Assistant IA | `agent/` (outils MCP : `agent/tools.py`), `ui/assistant_panel.py` |
| Plugins | `plugins.py` ; référence : [`plugins_api.md`](plugins_api.md) |
| Moteur natif (Rust) | `natif/vdpathops/src/*.rs`, enveloppes `cam/*_native.py`, `core/mesh_native.py` (repli Python obligatoire) |
| Traduction | `i18n.py`, `ressources/i18n/en.json` (mis à jour par la chaîne de publication) |
| Mise à jour, mode portable | `app_update.py`, `app_update_web.py`, `update.py`, `portable.py` |
| Outils du dépôt | `outils/tests_paralleles.py` (suite entière, un processus par cœur), `outils/essais_cibles.py` (essais ciblés, carte), `outils/publier.py`, `outils/i18n_wrap.py`, `outils/guide.py`, `outils/chasse_gels.py` (pires gels de la fenêtre, sonde `ui/freeze_probe.py`) |

Les chemins sont donnés dans `vectordrive/`, sauf ceux de `natif/` et `outils/`.

## Garder la maintenance légère

- Un sujet = un module de quelques centaines de lignes. La logique pure (géométrie, calcul, lecture de fichier) vit
  dans `core/`, `cam/` ou `io/`, sans Qt, et s'essaie sans fenêtre ; `ui/` ne fait que l'appeler.
- Un essai qui doit lire le texte d'un module le nomme par son chemin, ou passe par un module d'aide de `tests/` :
  l'outil le retrouve ; préférer un essai de comportement quand c'est possible.
- Un module ajouté au paquet entre dans la carte ci-dessous : `python outils/essais_cibles.py --carte` la régénère
  (la chaîne d'intégration le fait après chaque round) ; un essai vérifie que chaque module du paquet y figure et
  qu'elle ne nomme aucun module disparu.
- Jamais `gc.collect()`, `gc.enable()` ni `gc.disable()` : `memory.collect`, `resume` et `hold` (`core/memory.py`). Une
  fenêtre ramassée par un autre fil que celui de l'interface fermait VectorDrive d'un coup ; un essai le vérifie.

## Paquets décrits en bloc

Chaque module d'un dossier nommé ici est couvert par la carte, même avant la régénération de la partie générée
(un dossier qui n'existe pas encore ne compte pas).

| Dossier | Rôle |
|---|---|
| `ui/mainwin/*` | La fenêtre principale découpée par sujet : chaque module y porte une classe « mixin » de `MainWindow` (fichiers, import et export, calques, FAO, 3D…) ; `ui/main_window.py` les assemble |

## Carte des modules

Une table par dossier du paquet : le module, son nombre de lignes, son rôle (la première phrase de sa docstring), les
modules du paquet qu'il importe (les paquets parents sont sous-entendus), et combien de modules du paquet et d'essais
l'importent directement (un paquet compte chaque import d'un de ses modules). Partie générée : ne pas la retoucher à
la main.

<!-- carte:debut (générée par `python outils/essais_cibles.py --carte` : ne pas retoucher à la main) -->

### `vectordrive/` — 14 modules, 6314 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `__init__.py` | 3 | VectorDrive — logiciel de dessin pour la gravure (réécriture de la partie dessin de TypeEdit / LaserType). |  | 479 / 1354 |
| `app_update.py` | 1941 | Mise à jour de l'application par un dossier de versions. | cam.toollib, core.progress, i18n, io.clients, io.params, plugins, portable, ui.instance … (+2) | 7 / 7 |
| `app_update_web.py` | 401 | Mise à jour de l'application par le site. | app_update, core.progress, i18n, plugins, update | 2 / 1 |
| `gpu.py` | 125 | Carte graphique de la vue 3D (OpenGL), pour les postes à deux cartes (intégrée + dédiée) : le choix de Windows, l'économie d'énergie, les … |  | 3 / 4 |
| `i18n.py` | 87 | Traduction de l'interface (FR d'origine → EN). | plugins | 241 / 28 |
| `journal.py` | 112 | Journal des erreurs inattendues. | i18n, portable | 6 / 4 |
| `plugins.py` | 1368 | Plugins : ce qui est propre à un atelier vit hors du cœur. | core.fontformats, core.fonts, core.netguard, i18n, io.blackbox, portable, ui.shortcuts, ui.workdirs | 51 / 100 |
| `portable.py` | 860 | Mode portable : VectorDrive lancé depuis une clé USB ou un partage sans installation. | app_update, core.progress, i18n, ui.progress | 41 / 85 |
| `shellmenu.py` | 185 | Menu contextuel de l'explorateur Windows : « Convertir avec VectorDrive ▸ en DXF, en SVG, en PDF, en EPS, Traitement par lots… » sur les … |  | 4 / 3 |
| `thumbshell.py` | 331 | Vignettes des dessins dans l'explorateur Windows : VND, DXF, SMB, SVG, AI, EPS, VDZ (et PDF si aucun autre logiciel n'en fournit déjà). | core.workers, plugins, shellmenu, ui.symbols, winpaths | 1 / 6 |
| `update.py` | 251 | Mise à jour automatique. | app_update, app_update_web, plugins, portable | 4 / 4 |
| `vdconvert.py` | 619 | VD-convert : le convertisseur seul (comme TauConvert à côté de TauDrive). | io.companion, io.registry, shellmenu | 1 / 2 |
| `vdpathops.pyd` | 0 |  |  | 7 / 5 |
| `winpaths.py` | 31 | Volumes Windows indisponibles : lecteur verrouillé par BitLocker, volume non reconnu, lecteur sans support. |  | 3 / 1 |

### `vectordrive/agent/` — 16 modules, 7118 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `agent/__init__.py` | 8 | Brancher un assistant (Claude, par le protocole MCP) sur le dessin ouvert. |  | 18 / 36 |
| `agent/ai_buttons.py` | 138 | Les boutons IA personnalisés. |  | 3 / 8 |
| `agent/cam_library.py` | 226 | L'assistant et la bibliothèque d'outils d'usinage : chercher un outil dans Mes outils et les bibliothèques des plugins, copier celui qu'il … | agent.protocol, agent.tools, cam.model, cam.toollib, i18n | 1 / 0 |
| `agent/chat.py` | 1113 | L'assistant IA dans VectorDrive : une discussion avec un modèle qui agit sur le dessin ouvert avec les outils de `agent.tools` — les mêmes … | agent.framing, agent.local_models, agent.protocol | 4 / 12 |
| `agent/credits.py` | 168 | Les crédits de l'assistant IA : ce que coûtent les demandes, en jetons et en argent. |  | 3 / 2 |
| `agent/folder_tools.py` | 450 | Les dossiers de l'utilisateur pour l'assistant. | agent.protocol, core.fav_index, core.shape_index, ui.shape_search | 1 / 1 |
| `agent/forms.py` | 543 | Les fenêtres de réglages, lues et remplies par l'assistant : champs nommés comme à l'écran, valeurs vérifiées, bouton qui valide ; questions, fichiers, clés et chemins laissés à l'utilisateur. | agent.windows | 2 / 1 |
| `agent/framing.py` | 455 | Le cadrage des demandes à l'assistant IA. | core.document, i18n | 3 / 2 |
| `agent/keys.py` | 128 | Les clés d'API de l'assistant IA (`agent.chat`) : gardées dans le gestionnaire d'identifiants de Windows (chiffrées pour la session de … | agent.chat | 4 / 7 |
| `agent/local_models.py` | 622 | Les modèles Mistral en local, par Ollama. |  | 3 / 3 |
| `agent/markers.py` | 556 | Les marqueurs de l'assistant IA (demande du 17/12 : « possibilité d'ajouter marqueurs dessin pour faciliter la rédaction d'instruction … ») — la logique, sans fenêtre. | core.document | 2 / 1 |
| `agent/memories.py` | 206 | Les mémoires thématiques de l'assistant. | agent.tools | 4 / 2 |
| `agent/protocol.py` | 114 | Le protocole MCP (Model Context Protocol), côté serveur, pour les outils de VectorDrive : JSON-RPC 2.0, écrit ici avec la seule … |  | 7 / 13 |
| `agent/server.py` | 278 | Le serveur MCP local de VectorDrive : un assistant (Claude Code, Claude Desktop par le pont `--mcp`…) s'y branche pour lire et modifier le … | agent.protocol, agent.tools | 4 / 1 |
| `agent/stdio.py` | 195 | Le pont « entrée et sortie standard » vers le serveur MCP local : `VectorDrive.exe --mcp`. | agent.protocol, agent.server, agent.tools, portable | 0 / 1 |
| `agent/step_tools.py` | 755 | L'environnement STEP de l'assistant. | agent.protocol, agent.tools, core.brep, core.geom, core.solids, core.stepdraw, core.stepgen, core.steprevolve … (+2) | 1 / 0 |
| `agent/tools.py` | 2013 | Les outils qu'un assistant (Claude, par le protocole MCP) peut appeler sur le dessin ouvert dans VectorDrive : lire le dessin, ajouter des … | agent.folder_tools, agent.memories, agent.protocol, agent.step_tools, cam.external, cam.fanuc_u01, cam.gamme, cam.machines … (+28) | 7 / 21 |
| `agent/transcript.py` | 475 | Les conversations de l'assistant IA gardées dans le dessin : `doc.extra[KEY]`, donc dans son .vdz (JSON), relues à l'ouverture, … | agent.credits, i18n, portable | 2 / 1 |
| `agent/windows.py` | 578 | Les fenêtres et l'assistant : celles de l'utilisateur (ce qu'elles retiennent), celles qu'une commande de l'assistant ouvre (refermées sans réponse, dites), la frappe gardée pendant un outil. | agent.protocol, ui.progress | 3 / 1 |

### `vectordrive/cam/` — 62 modules, 32355 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `cam/__init__.py` | 2 | FAO de VectorDrive : outils d'usinage, opérations, calcul des parcours (2D, 2,5D, 3D), parcours de TypeEdit, post-processeurs. |  | 135 / 485 |
| `cam/advanced.py` | 2425 | Stratégies 2,5D et 3D, branchées sur `strategies.compute` par leur nom. | cam.finish, cam.gamme, cam.linkprev, cam.mill3d, cam.model, cam.simplify_native, cam.skeleton, cam.strategies … (+8) | 17 / 33 |
| `cam/arcfit.py` | 167 | Arcs dans les programmes machine : les suites de segments d'un parcours (avances à Z constant) qui suivent un cercle à `tol` près … | cam.arcfit_native, cam.model | 3 / 5 |
| `cam/arcfit_native.py` | 141 | Lissage en arcs des programmes par le moteur natif (`vdpathops`, Rust, module `arcfit`) : la découpe d'une suite de points en arcs et en … | cam.arcfit, vdpathops | 1 / 1 |
| `cam/auto3d.py` | 452 | Automatismes d'usinage 3D : une suite d'étapes — ébauche, demi-finition, finition… — appliquée d'un coup à une pièce 3D (STEP, STL, 3D … | cam.model, cam.templates, core.faces3d, i18n, plugins | 5 / 17 |
| `cam/blank_tapping.py` | 569 | Taraudage des bruts à la demande, depuis une plaque de reprise. | cam.fixture, cam.model, core.holes, core.stock2d, i18n | 1 / 1 |
| `cam/catalog.py` | 93 | Catalogues d'opérations machine : des blocs de programme tout prêts (commandes d'une documentation de machine, opérations d'un autre … | cam.instructions, cam.model, plugins | 2 / 4 |
| `cam/catalogs.py` | 90 | Catalogues d'outils en ligne : fabricants, revendeurs et plateformes. |  | 1 / 1 |
| `cam/coupon.py` | 206 | Coupon d'essai laser, repris de TauDrive (même auteur). | cam.model, core.document, core.geom, core.text | 2 / 1 |
| `cam/edit.py` | 50 | Retouches de parcours : inverser, translater. | cam.model | 1 / 5 |
| `cam/external.py` | 181 | Opérations d'un plugin dans la liste des opérations FAO. | cam.model, cam.post, journal, plugins | 7 / 7 |
| `cam/fanuc_u01.py` | 944 | Programme U01 d'électroérosion à fil (Fanuc Robocut, format de FANUC TAPE CUT) : lu, retouché, et montré dans un calque du dessin créé … | cam.strategies, cam.wire_edm, core.document, core.geom, i18n | 5 / 3 |
| `cam/fao_native.py` | 112 | Contrôles d'un programme par le moteur natif (`vdpathops`, Rust, module `fao`) : lecture des lignes ordinaires d'un G-code, segments de coupe comparés, écart entre l'outil et la matière le long d'un rapide. | cam.advanced, vdpathops | 3 / 1 |
| `cam/finish.py` | 943 | La Finition telle que relevée dans TE13 (cônes, bords et tirés d'angle). | cam.advanced, cam.linkprev, cam.model, cam.strategies, core.progress, core.workers | 2 / 7 |
| `cam/fixture.py` | 798 | Plaques de reprise : les bruts vissés sur une plaque percée. | cam.model, cam.strategies, core.document, core.holes, plugins | 18 / 10 |
| `cam/gamme.py` | 486 | Gamme à plusieurs outils (manuel de TE, pages 619 à 621) : une ligne par outil, classées du plus gros au plus fin, qui donnent autant … | cam.advanced, cam.finish, cam.linkprev, cam.model, cam.strategies | 7 / 18 |
| `cam/inlay.py` | 29 | Usinage d'une marqueterie (core.marquetry) : opérations du prédéfini. | cam.model, core.marquetry | 1 / 1 |
| `cam/instructions.py` | 364 | Instructions machine : opérations sans parcours (palpage, origine, miroir, messages, mesure d'outil, préchauffage, table à vide…), placées … | cam.wire_edm | 4 / 9 |
| `cam/isoline_native.py` | 113 | Courbes de niveau d'une carte par le moteur natif (`vdpathops`, Rust, module `isoline`) : les segments des carrés marchants de … | cam.mill3d, vdpathops | 1 / 1 |
| `cam/journal.py` | 118 | Journal des exports, repris de TauDrive (même auteur). |  | 1 / 1 |
| `cam/linked_sets.py` | 548 | Ensembles liés de la liste des opérations : une opération liée et toutes celles dont elle a besoin. | cam.gamme, cam.model, cam.strategies, core.document, i18n | 4 / 5 |
| `cam/linkprev.py` | 528 | Lier au parcours précédent (gamme TypeEdit) : l'opération ne reprend que la matière que les parcours d'avant ont laissée — un outil … | cam.advanced, cam.model, cam.simulate, cam.stamp_native, core.progress | 4 / 9 |
| `cam/machines.py` | 101 | Machines de la FAO : chaque fraiseuse, chaque laser, avec le post-processeur qui lui convient le mieux. | cam.post, plugins | 9 / 3 |
| `cam/mill3d.py` | 1333 | Usinage 3D d'une pièce (STEP, STL, 3D XML), outils de base communs aux stratégies 3D : la pièce posée comme sur la machine (haut de la … | cam.advanced, cam.isoline_native, cam.simplify_native, cam.strategies, core.document, core.faces3d, core.galbe, core.placement3d … (+3) | 12 / 25 |
| `cam/model.py` | 1035 | FAO : outils d'usinage, opérations, parcours. | plugins | 75 / 410 |
| `cam/ncpaths.py` | 104 | Programmes appelés par un programme machine (appels externes) : leur fichier sur ce poste. | portable, ui.options | 5 / 10 |
| `cam/ncread.py` | 911 | Lecture d'un programme ISO (G-code) en parcours, pour le voir et le simuler (TypeEdit : Simulations NC) — le programme d'une autre machine … | cam.model, cam.toollib, plugins | 8 / 28 |
| `cam/panels.py` | 380 | Parcellisation : un travail plus grand que la plaque ou que la table, usiné en panneaux. | cam.model, cam.timing | 2 / 2 |
| `cam/postcheck.py` | 171 | Contrôle du programme écrit : chaque fichier du post-processeur est relu (cam.ncread : ISO, SimPL et les autres lecteurs) et ses … | cam.model, cam.ncread, cam.post, cam.segdist_native, plugins | 5 / 9 |
| `cam/preflight.py` | 542 | Vérification avant l'écriture du programme machine, reprise de TauDrive (même auteur). | cam.auto3d, cam.linked_sets, cam.mill3d, cam.model, cam.rapid_check, cam.timing, core.document, core.fonts … (+5) | 6 / 31 |
| `cam/production.py` | 820 | Gamme de production : un programme principal (« Main ») et les programmes qu'il appelle, assemblés depuis le dessin. | cam.external, cam.linked_sets, cam.model, cam.ncpaths, cam.post, cam.preflight, cam.strategies, i18n | 2 / 3 |
| `cam/program_png.py` | 278 | L'image PNG du programme, comme NeoDrive l'exporte. | cam.external, cam.model, cam.post, i18n | 1 / 1 |
| `cam/rapid_check.py` | 1247 | Vérification des déplacements rapides d'un programme. | cam.advanced, cam.machines, cam.model, cam.ncpaths, cam.ncread, cam.post, cam.postcheck, cam.simulate … (+5) | 5 / 10 |
| `cam/reassemble.py` | 107 | Trajectoires 3D recomposées : celles de chaque prise (pièce retournée, face vers l'outil `setup_face`) et de chaque corps usiné seul … | cam.mill3d, cam.model, core.placement3d | 2 / 3 |
| `cam/relief.py` | 290 | Relief pour la vue 3D : carte de hauteurs (dessus de la pièce à Z = 0) de ce que l'usinage creusera. | cam.advanced, cam.fixture, cam.model, cam.simulate, cam.strategies, core.document, core.progress, io.raster | 1 / 15 |
| `cam/restart.py` | 112 | Reprise d'usinage (TypeEdit) : n'usiner qu'une partie d'un parcours, après une casse d'outil ou un arrêt par exemple. | cam.model | 3 / 1 |
| `cam/segdist_native.py` | 65 | Contrôle du programme relu par le moteur natif (`vdpathops`, Rust, module `segdist`) : les points pris le long des mouvements de coupe … | vdpathops | 1 / 2 |
| `cam/series.py` | 233 | Programmes en série : chaque dessin d'un lot reçoit un modèle d'usinage (ses opérations, couleur par couleur), ses parcours sont calculés … | cam.mill3d, cam.model, cam.post, cam.postcheck, cam.preflight, cam.strategies, cam.templates, core.progress … (+5) | 1 / 3 |
| `cam/setupsheet.py` | 105 | Fiche de réglage (feuille d'atelier) : ce qu'il faut pour monter et lancer le travail — plaque, encombrement du dessin, outils (numéro, … | cam.model, cam.timing, cam.travel | 1 / 1 |
| `cam/simplify_native.py` | 164 | Simplification des passes 3D par le moteur natif (`vdpathops`, Rust, module `simplify`) : les points alignés à la tolérance près retirés … | cam.advanced, vdpathops | 2 / 1 |
| `cam/simulate.py` | 616 | Simulation d'enlèvement de matière (2,5D) : la pièce est une carte de hauteurs (dessus à Z = 0) ; l'outil (plat, boule, cône) y est … | cam.advanced, cam.mill3d, cam.model, cam.stamp_native, cam.strategies, core.galbe, core.progress, core.stock2d … (+2) | 9 / 43 |
| `cam/skeleton.py` | 457 | Squelette droit d'une forme : ce que tracent ses sommets quand tous ses côtés avancent vers l'intérieur à la même vitesse. |  | 1 / 1 |
| `cam/stamp_native.py` | 85 | Empreinte de l'outil dans la carte des hauteurs par le moteur natif (`vdpathops`, Rust, module `stamp`) : la simulation … | cam.advanced, vdpathops | 2 / 4 |
| `cam/strategies.py` | 6618 | Calcul des parcours 2D et 2,5D : gravure sur le trait, détourage, poche, perçage, marquage laser. | cam.advanced, cam.external, cam.gamme, cam.instructions, cam.linkprev, cam.model, cam.restart, cam.travel … (+18) | 29 / 237 |
| `cam/tauprocess.py` | 543 | Process laser exportés de TauDrive (`*.process.json`), repris de TauDrive (même auteur). | cam.model, cam.tauretour, cam.templates, i18n | 5 / 6 |
| `cam/tauretour.py` | 121 | Process laser de TauDrive qui reviennent : retrouver dans Mes outils l'outil dont un process importé est le retour. | cam.model, cam.tauprocess | 3 / 0 |
| `cam/templates.py` | 711 | Modèles d'usinage : un jeu d'outils et d'opérations enregistré sous un nom, appliqué d'un clic à un autre dessin — une gamme de gravure, … | cam.external, cam.model, core.surface2d, plugins, portable | 11 / 33 |
| `cam/tiling.py` | 241 | Gravure laser plus grande que le champ, en morceaux (TauDrive : morceaux). |  | 0 / 1 |
| `cam/timing.py` | 174 | Temps d'usinage estimé d'après les mouvements réels des parcours : avance de coupe ou de plongée de l'opération (sinon de l'outil), … | cam.model, plugins | 9 / 10 |
| `cam/tooldb.py` | 202 | Bases d'outils TypeEdit / LaserType (`TeToolDataBase.Dbt`, `LtToolDataBase.Dbt`) : archive MFC, arbre de `BdONode` (dossiers) dont les … | cam.model, io.mfc | 5 / 5 |
| `cam/tooldraw.py` | 605 | Dessin d'un outil à partir de ses cotes : un DXF (la silhouette cotée, et le demi-profil de révolution) et un STEP (le solide de … | cam.model | 3 / 4 |
| `cam/toolfit.py` | 82 | L'outil passe-t-il partout ? | cam.strategies, cam.toolprefs | 1 / 2 |
| `cam/toollib.py` | 961 | Bibliothèque d'outils : `tools.json`, et ce qu'on y importe. | cam.machines, cam.model, cam.tauprocess, cam.tooldb, i18n, plugins, portable | 19 / 41 |
| `cam/toolprefs.py` | 199 | Outils proposés pour chaque type d'opération. | cam.model, cam.toollib | 6 / 7 |
| `cam/toolprofile.py` | 233 | Profil d'un outil lu dans un dessin : le demi-profil de révolution — le rayon selon la hauteur au-dessus de la pointe — lu dans un DXF … | core.document, core.shape_index, io.dxf, io.model3d | 1 / 1 |
| `cam/tpp.py` | 578 | Paramètres de parcours enregistrés dans TypeEdit (`CONFIG/PathParam_*.TPP`, les modèles de la fenêtre « Créer un parcours ») — … | cam.gamme, cam.model, cam.tooldb | 1 / 38 |
| `cam/travel.py` | 274 | Les déplacements hors matière d'un parcours, et leur trait à l'écran. | cam.rapid_check, core.stock2d, core.stock3d, core.workspace, ui.themes | 7 / 1 |
| `cam/troch_native.py` | 125 | Usinage trochoïdal par le moteur natif (`vdpathops`, Rust, module `troch`) : ce que les boucles ont dégagé, le plus long pas dans l’angle demandé ; repli Python. | cam.trochoidal, vdpathops | 1 / 1 |
| `cam/trochoidal.py` | 1650 | Usinage trochoïdal : rainure, détourage, poche en boucles ; l'engagement tenu sous l'angle demandé, angles et entrée compris. | cam.model, cam.strategies, cam.troch_native, core.holes, core.stock2d | 3 / 1 |
| `cam/ttpl.py` | 161 | Modèles de parcours TypeEdit (`.ttpl`, dossier PRESET de TypeEdit) : XML `gangdrill.BdOTool` — l'outil (type, diamètre, troncature, rayon, … | cam.model, cam.tooldb | 2 / 2 |
| `cam/typeedit.py` | 219 | Parcours d'outil de TypeEdit : fichiers `.000`, `.001`… écrits à côté du VND (un par outil ou par passe), format « VNV ». | cam.model, cam.tooldb, io.mfc | 2 / 4 |
| `cam/usin_native.py` | 117 | Calcul des parcours hors trochoïdal par le moteur natif (`vdpathops`, Rust, module `usin`) : distance aux parois, points d'une grille dans une région, compensation d'un outil sur une carte ; repli Python. | cam.advanced, core.progress, vdpathops | 1 / 1 |
| `cam/post_native.py` | 179 | Ce qui suit le calcul d'un parcours par le moteur natif (`vdpathops`, Rust, module `post`) : arcs, temps, encombrement, simulation, lignes des programmes ; repli Python. | cam.arcfit, cam.arcfit_native, cam.model, cam.strategies, core.progress, vdpathops | 1 / 1 |
| `cam/vite_native.py` | 80 | Gravure au cône et liaisons basses par le moteur natif (`vdpathops`, Rust, module `vite`) : distance aux parois d'une région, arêtes de Voronoï, ce que les liaisons basses demandent aux mouvements ; repli Python. | cam.advanced, cam.model, cam.usin_native, vdpathops | 3 / 1 |
| `cam/waveforms.py` | 160 | Formes d'onde de la source laser (JPT M7, MOPA à fibre) : les couples F-T. | i18n | 1 / 1 |
| `cam/wire_edm.py` | 1379 | Électroérosion à fil. | cam.model, cam.strategies, core.stock2d | 9 / 3 |
| `cam/wobble.py` | 151 | Oscillation du faisceau laser (wobble), reprise de TauDrive (même auteur). | cam.model | 3 / 1 |
| `cam/wrap.py` | 340 | Enroulement des parcours sur un cylindre ou un cône, usinés sur une machine 3 axes (TypeEdit : FAO ▸ Enroulement cylindrique / conique, … | cam.advanced, cam.model, core.geom | 4 / 4 |

### `vectordrive/cam/post/` — 3 modules, 1862 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `cam/post/__init__.py` | 626 | Post-processeurs : parcours → programme machine. | cam.arcfit, cam.instructions, cam.model, cam.ncpaths, cam.strategies, cam.wire_edm, plugins | 17 / 54 |
| `cam/post/robocut.py` | 559 | Post-processeur Fanuc Robocut : électroérosion à fil, code ISO, axes X Y (table) et U V (guide haut). | cam.arcfit, cam.fanuc_u01, cam.post.robocut_u01, cam.wire_edm, plugins | 1 / 6 |
| `cam/post/robocut_u01.py` | 677 | Post-processeur Fanuc Robocut, programme U01 au format de FANUC TAPE CUT (sortie « W0 ») — demande du 06/12 : « Fanuc Robocut ne produit … » | cam.fanuc_u01, cam.machines, cam.model, cam.post.robocut, cam.wire_edm, ui.u01_dialog | 3 / 3 |

### `vectordrive/core/` — 161 modules, 54919 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `core/__init__.py` | 0 |  |  | 325 / 1016 |
| `core/access3d.py` | 115 | Faces d'une pièce 3D atteintes par un outil vertical selon la face tournée vers l'outil (prise) — pour usiner toute la pièce : quelles … | cam.advanced, core.faces3d, core.placement3d, io.model3d | 2 / 3 |
| `core/analysis3d.py` | 116 | Analyses de surface d'un modèle 3D : dépouille de chaque face vers une direction de démoulage, faces atteintes le long d'une direction … | cam.advanced | 1 / 2 |
| `core/barcode.py` | 883 | Codes-barres : DataMatrix (ECC200), QR Code, Code 39, EAN-13, Code 128. |  | 3 / 2 |
| `core/biarc.py` | 226 | Arcs et segments : Béziers et coniques quelconques → arcs de cercle tangents (biarcs) et droites, à une tolérance donnée. | core.cleanup, core.geom | 4 / 3 |
| `core/blend.py` | 202 | Raccordement de deux traits ouverts (les « raccordements » de TypeEdit) : un arc tangent de rayon r relie les deux traits, qui sont coupés … | core.geom, core.parallel, core.trim | 1 / 2 |
| `core/boundary.py` | 70 | Contour de zone (comme CONTOUR / BOUNDARY des logiciels de DAO) : un clic dans une zone fermée par des traits — ouverts ou fermés, de … | core.geom, core.pathops | 1 / 2 |
| `core/braille.py` | 142 | Braille français (6 points, braille intégral) → points à graver ou à percer. | core.document, core.geom | 2 / 2 |
| `core/brep.py` | 1215 | Pièces en vraies faces (B-rep), écrites en STEP AP214 : solides « étagés » d'axe Z, que tout logiciel de CAO ouvre avec leurs plans, … |  | 10 / 22 |
| `core/brut.py` | 86 | Brut d'un ensemble : le morceau de matière d'où il sort, pour le BAT. | core.geom | 3 / 3 |
| `core/cadtools.py` | 320 | Outils de dessin technique (comme les commandes DIVISER, MESURER, MODIFLONG et REPÈRE DE CENTRE des logiciels de DAO) : * **diviser** une … | core.geom, core.linetypes, core.nodes | 4 / 12 |
| `core/calc.py` | 165 | Calculs tapés dans les champs de valeur (comme la calculatrice rapide des logiciels de DAO) : « 25.4*3/2 », « (120-2*5)/7 », « sqrt(2)*10 … » |  | 2 / 4 |
| `core/chain.py` | 204 | Raccord automatique des contours ouverts dont les extrémités se touchent (à `tol` près) : droites et arcs séparés d'un DXF, morceaux d'un … | core.document, core.geom, core.nodes | 4 / 4 |
| `core/check.py` | 250 | Vérification du dessin avant gravure : ce qui risque de mal sortir sur la machine (objet hors plaque, contour presque fermé, poussière, … | cam.fixture, core.cleanup, core.document, core.fonts, core.geom, core.parallel, core.progress, core.trim | 2 / 9 |
| `core/cleanup.py` | 241 | Nettoyage des dessins : contours superposés (doublons), sens des contours. | core.document, core.geom, core.progress | 5 / 4 |
| `core/clip.py` | 101 | Rogner : garder ce qui est dans un rectangle (plaque, cadre). | core.geom, core.nodes, core.pathops | 1 / 1 |
| `core/codeplate.py` | 195 | Plaque codée : un code (DataMatrix, QR, Code 128…) et son texte lisible, chacun ajusté à sa fenêtre (TauDrive : plaque codée, à la façon … | core.barcode, core.codes, core.document, core.geom, core.text | 1 / 2 |
| `core/codes.py` | 122 | Codes-barres dessinés : matrice (`core.barcode`) → formes à graver. | core.barcode, core.document, core.geom, core.pathops, core.text | 3 / 3 |
| `core/combine.py` | 254 | Combiner, décombiner, englobants / englobés ; répartir. | core.document, core.geom | 3 / 4 |
| `core/compare.py` | 257 | Comparer deux dessins (comme COMPARE en DAO, d'après CADCraft) : ce qui n'est que dans le dessin affiché (ajouté), que dans l'autre … | core.document, core.geom, core.text | 2 / 1 |
| `core/coons.py` | 318 | Enveloppe par courbes : des objets, ou un relief, déformés entre quatre côtés. | core.document, core.galbe, core.geom | 2 / 1 |
| `core/corners.py` | 290 | Coins réglables : les angles d'un tracé, droits ou courbes de chaque côté, coupés en arrondi, arrondi inversé ou chanfrein, et la forme … | core.forms, core.geom, io.native | 2 / 1 |
| `core/cropmarks.py` | 47 | Traits de coupe et hirondelles de repérage (comme les Crop Marks des logiciels de dessin, les hirondelles de TypeEdit pour la découpe) … | core.geom | 1 / 1 |
| `core/curvefit.py` | 720 | Points minimaux : un tracé rendu avec le moins de nœuds possible sur la courbe, à un écart toléré près — comme le dessinerait TypeEdit : … | core.fitcurve, core.geom, core.smoothcurve, core.workers | 6 / 5 |
| `core/cutpatterns.py` | 127 | Stratégies de découpe (TypeEdit : FAO ▸ Découpe) : géométries de découpe d'une plaque en pièces — cercles en quinconce, octogones, parts … | core.geom | 1 / 2 |
| `core/dial.py` | 114 | Cadrans : graduations et chiffres autour d'un centre. | core.document, core.geom, core.text | 1 / 1 |
| `core/decal_native.py` | 126 | Courbes parallèles exactes par le moteur natif (`vdpathops`, Rust, module `decal`) : Décaler, trait double, contour du trait. | core.geom, core.geom_native, core.parallel, vdpathops | 1 / 1 |
| `core/dims.py` | 801 | Cotes paramétrées : linéaires (alignée, horizontale, verticale), angulaire, radiale et de longueur d'arc, avec les options de cotation … | core.document, core.forms, core.geom, core.text | 6 / 15 |
| `core/distort.py` | 266 | Déformations de contours (comme les effets « Distorsion » des logiciels de dessin vectoriel) : * **zigzag** : le tracé ondule de part et … | core.geom, core.nodes | 1 / 2 |
| `core/document.py` | 580 | Modèle de document VectorDrive, calqué sur celui de TypeEdit. | core.corners, core.dims, core.forms, core.gdt, core.geom, core.solids, io.vnd | 127 / 832 |
| `core/doubleline.py` | 105 | Ligne double (comme Ligne simple/double de TypeEdit, MLIGNE en DAO) : une polyligne tracée comme deux traits parallèles écartés de `width` … | core.geom | 2 / 2 |
| `core/draft3d.py` | 404 | Dépouille : pencher les faces choisies d'un volume vers une direction de démoulage, autour d'un plan neutre, comme le `draft` de … | core.faces3d, core.solids | 4 / 3 |
| `core/duplicate.py` | 251 | Duplications : linéaire (pas X / Y), circulaire (autour d'un centre) et en grille (lignes × colonnes). | core.document, core.geom, core.morph | 3 / 8 |
| `core/edge_blend.py` | 411 | Congés et chanfreins sur les arêtes qu'on choisit, comme les blends de SolidCraft, mais sur un maillage : le volume n'a pas de faces … | core.solids | 2 / 3 |
| `core/envelope.py` | 232 | Enveloppe : déformation d'objets (textes surtout) dans une forme — arc, arche, bombé, pincé, vague, trapèze — comme l'enveloppe de … | core.coons, core.document, core.geom, core.text | 2 / 4 |
| `core/equation.py` | 332 | Courbes par équation et guilloché : des formules aux contours, à une tolérance donnée. | core.calc, core.fitcurve, core.geom | 2 / 1 |
| `core/eraser.py` | 432 | Gomme (comme l'outil Gomme des logiciels de dessin vectoriel) : le passage d'une gomme ronde de rayon r efface ce qu'il couvre — les … | core.fitcurve, core.geom, core.pathops | 1 / 3 |
| `core/face2d.py` | 759 | Faces d'une pièce 3D → calques 2D. | core.document, core.faces3d, core.geom, core.progress, i18n, io.neostep.step3d | 1 / 3 |
| `core/face_delete.py` | 207 | Supprimer des faces d'un volume déjà fait, comme le `delete_face` de SolidCraft (`crates/kernel/src/delete_face.rs`), mais sur un maillage … | core.draft3d, core.solids | 2 / 1 |
| `core/face_move.py` | 73 | Déplacer des faces d'un volume déjà fait, comme le `offset_faces` de SolidCraft (`crates/kernel/src/polyhedron.rs`), mais sur un maillage … | core.draft3d, core.solids | 2 / 1 |
| `core/faces3d.py` | 306 | Faces d'un modèle 3D, pour les choisir à la souris dans la vue 3D et les usiner : une face est un morceau de surface d'un seul tenant, … |  | 16 / 10 |
| `core/facesel.py` | 426 | Sélection de faces d'une pièce 3D : nature et mesures d'une face, faces semblables, mesures entre deux faces (onglet Design STEP, groupe « … » | core.faces3d | 2 / 8 |
| `core/fav_index.py` | 328 | Index des dossiers favoris de la fenêtre Ouvrir : chercher un dossier, ou un fichier, dont le nom contient un texte, parmi les favoris et … | core.progress | 3 / 1 |
| `core/fillet2.py` | 89 | Raccord entre deux traits (comme RACCORD / FILLET entre deux objets en DAO) : deux segments droits de traits ouverts différents, cliqués … | core.geom | 1 / 2 |
| `core/fitcurve.py` | 251 | Approximation et segmentation des contours. | core.geom | 8 / 2 |
| `core/fitshape.py` | 107 | Convertir des courbes (TypeEdit) : le cercle, l'ellipse ou le rectangle le plus proche d'un contour. | core.geom | 1 / 1 |
| `core/fontedit.py` | 237 | Une police en cours de dessin : ses caractères, leurs chasses et son crénage. | core.fontformats, core.fonts, core.geom, core.svgfonts, io.svg | 1 / 2 |
| `core/fontformats.py` | 157 | Formats de polices apportés par les plugins : polices propriétaires, lues sur le poste, jamais redistribuées. | core.fonts, core.geom, core.type1, core.winfnt | 7 / 11 |
| `core/fontmatch.py` | 546 | Reconnaissance de police : des lettres mises en courbes comparées aux polices du poste, les plus proches d'abord. | core.fontformats, core.fonts, core.geom, core.trace | 2 / 3 |
| `core/fonts.py` | 1244 | Polices : trouver un fichier à partir d'un nom de famille, extraire les contours exacts des glyphes. | core.fontformats, core.geom, core.netguard, core.strokefont, core.strokegeo, core.svgfonts, core.type1, portable | 34 / 63 |
| `core/forms.py` | 658 | Formes géométriques paramétrées, éditables après coup (comme les objets éditables de TypeEdit) : rectangle, cercle, ellipse, polygone, … | core.document, core.geom | 14 / 19 |
| `core/galbe.py` | 302 | Galbe (TypeEdit : TypeArt ▸ Galbe) — relief bombé de formes fermées, en carte de hauteurs que la stratégie Relief usine. | core.document, core.geom, core.safe_image, core.sweep | 17 / 32 |
| `core/gdt.py` | 428 | Cadres de tolérancement (GD&T, ISO 1101 / ASME Y14.5) : la chaîne d'un cadre comme l'entité TOLERANCE des DXF (lignes séparées par ^J, … | core.document, core.forms, core.geom, core.text | 3 / 1 |
| `core/geom.py` | 1423 | Géométrie exacte : segments, contours, tracés. | core.text | 171 / 779 |
| `core/vif_native.py` | 118 | Les parcours à l'écran par le moteur natif (`vdpathops`, Rust, module `vif`) : tracés de la fenêtre de dessin, tampon de la vue 3D ; repli Python. | cam.model, cam.post_native, cam.travel, vdpathops | 2 / 1 |
| `core/geom_native.py` | 160 | Tracés du dessin par le moteur natif (`vdpathops`, Rust, module `geom`) : transformer, englober, aplatir, déformer un contour, le convertir pour l'affichage et les booléens … | core.progress, vdpathops | 7 / 1 |
| `core/graduation.py` | 134 | Règles graduées et verniers (comme le générateur de verniers de TypeEdit) : une échelle droite de `divisions` pas, un grand trait tous les … | core.document, core.geom, core.text | 1 / 2 |
| `core/guarded_process.py` | 274 | Un calcul sur une donnée non fiable (pièce jointe d'un mail) dans un PROCESSUS à part : le verrou de Python y est le sien (l'interface … | core.workers, i18n, plugins | 1 / 1 |
| `core/guides.py` | 92 | Repères : les côtés droits d'un objet changés en repères, des repères répartis sur un rectangle. | core.document, core.geom | 2 / 1 |
| `core/halftone.py` | 112 | Photo → trame vectorielle à graver. | core.document, core.geom, core.pathops | 2 / 1 |
| `core/hatch.py` | 280 | Hachures : traits parallèles qui remplissent des contours fermés (règle pair-impair : les trous restent vides), pour graver un aplat au … | core.document, core.geom, core.hatch_patterns, core.memory, core.parallel, core.pathops, core.progress, core.text | 7 / 7 |
| `core/hatch_patterns.py` | 262 | Motifs de hachure de DAO : chaque motif est une suite de familles de traits parallèles — angle, origine, décalage (le long du trait d'un … |  | 2 / 1 |
| `core/history3d.py` | 198 | Historique des volumes : de quoi refaire un volume, commande par commande (d'après la frise des opérations de SolidCraft). | core.solids, io.native | 5 / 6 |
| `core/holefit.py` | 241 | Une pièce de la bibliothèque dans un alésage d'une pièce 3D (« Pièce dans ce trou », onglet Design STEP). | core.brep, core.screwfit, core.stepgen | 1 / 3 |
| `core/holes.py` | 119 | Trous de perçage : l'objet « Trou » de TypeEdit (classe CTrou). | core.document, core.geom | 7 / 4 |
| `core/holes3d.py` | 143 | Trous d'une pièce 3D qu'un outil vertical perce : axe vertical, cercle (presque) complet — les faces d'un même trou (deux demi-cylindres, … | core.faces3d | 1 / 3 |
| `core/intersect.py` | 482 | Points d'intersection du dessin, et manières de les supprimer. | core.document, core.geom, core.pathops, core.progress, core.trim | 3 / 4 |
| `core/keys3d.py` | 49 | Touches de la vue 3D reprises de SolidCraft : logique pure, sans Qt — la vue (`ui/view3d.py`) ne fait que l'appeler. |  | 1 / 1 |
| `core/knife.py` | 180 | Couteau (comme celui de TypeEdit) : des formes fermées découpées en morceaux le long d'un trait — droite, polyligne, courbe, ou le bord … | core.geom, core.pathops, core.portion, core.trim | 1 / 2 |
| `core/leds.py` | 130 | LED (TypeEdit : Outils métier ▸ LED) : positions des diodes d'une enseigne lumineuse — le long des contours (écart entre axes compris … | core.geom, core.pathops | 1 / 1 |
| `core/linetypes.py` | 361 | Types de traits : un contour devient de vrais tirets — pointillés de découpe, lignes de pliage ou de perforation au laser, au couteau, à … | core.geom, core.trim | 3 / 1 |
| `core/linked.py` | 247 | Copies liées : modifier la forme de l'original modifie aussi ses copies. | core.document, core.geom, core.text | 2 / 1 |
| `core/liquify.py` | 408 | Liquéfier : un pinceau qui déforme les tracés sur son passage (déformer, tordre, contracter, dilater, festonner, cristalliser, froisser). | core.geom | 2 / 2 |
| `core/marquetry.py` | 96 | Marqueterie (TypeEdit : ID_MARQUETTERIE) : formes mâles et femelles pour la marqueterie ou l'incrustation. | core.document, core.geom, core.pathops | 2 / 1 |
| `core/measure3d.py` | 1113 | Mesure de distances en 3D entre points, lignes, courbes et faces. | core.mesh_native, core.shape3d | 3 / 5 |
| `core/measuregeom.py` | 163 | Mesures sur le dessin (comme MESUREGEOM en DAO) : rayon d'un cercle ou d'un arc (arc entier, même en plusieurs morceaux), rayon de … | core.geom, core.nodes | 1 / 1 |
| `core/mechanics.py` | 570 | Mécanismes d'une pièce à plusieurs corps (assemblage, moule en plusieurs parties) : contacts entre corps, liaisons qui en découlent et … | core.faces3d, core.solids, core.watertight | 1 / 6 |
| `core/memory.py` | 58 | Ramasse-miettes et gros dessins. |  | 5 / 2 |
| `core/mesh_native.py` | 458 | Maillages 3D pour la mesure de distances : lancer de rayon sur des triangles et distances minimales entre un point, des segments et des … | vdpathops | 1 / 2 |
| `core/mesh_relief.py` | 66 | Relief d'un modèle 3D (TypeEdit ▸ TypeArt : transformation d'une surface en objet TypeArt) : la pièce maillée (STL, STEP, 3D XML), vue … | cam.advanced, core.typeart | 1 / 1 |
| `core/missing_fonts.py` | 274 | Textes d'un dessin ouvert dont une police manque sur le poste. | core.document, core.fonts, core.surface2d, core.text, io.native, io.vnd | 5 / 4 |
| `core/morph.py` | 112 | Interpoler entre deux tracés : les formes de passage de l'un à l'autre (TypeEdit : duplication par déformation sur une courbe ; Inkscape : … | core.geom | 2 / 1 |
| `core/multicopy.py` | 227 | Multicopie : des exemplaires en grille sur la plaque, sur autant de plans qu'il en faut, d'après le manuel de TypeEdit. | core.duplicate, core.geom | 2 / 2 |
| `core/nav3d.py` | 165 | Souris de la vue 3D : logique pure, sans Qt ni OpenGL — la vue (`ui/view3d.py`) ne fait que l'appeler. |  | 1 / 1 |
| `core/nest_report.py` | 73 | Rapport d'imbrication : les chiffres de chaque plan rempli, d'après le manuel de TypeEdit. | core.hatch, core.pathops, core.remnant | 2 / 3 |
| `core/nesting.py` | 389 | Imbrication : ranger des objets sur la plaque, au plus serré, par leurs rectangles englobants (algorithme de la « ligne d'horizon », coin … | core.document, core.geom, core.hatch, core.nesting_shape, core.pathops, core.progress | 4 / 12 |
| `core/nesting_shape.py` | 405 | Imbrication selon la vraie forme : les objets s'emboîtent au lieu de ranger leurs rectangles. | core.document, core.geom, core.nesting, core.nesting_tight, core.pathops, core.progress | 4 / 4 |
| `core/nesting_tight.py` | 172 | Resserrer une imbrication selon la forme : la grille laisse du jeu, la géométrie exacte le reprend. | core.geom, core.nesting, core.nesting_shape, core.progress | 1 / 1 |
| `core/netguard.py` | 213 | Chemins réseau sans gel de l'interface. | i18n | 21 / 3 |
| `core/nodes.py` | 1021 | Édition point par point d'un contour (Mode Point de TypeEdit). | core.geom | 9 / 18 |
| `core/numpy_tard.py` | 33 | numpy chargé à son premier emploi, pas au lancement. |  | 14 / 1 |
| `core/offsetchain.py` | 177 | Décalages enchaînés. | core.curvefit, core.geom, core.parallel, core.pathops, core.progress, core.punch, core.workers | 2 / 1 |
| `core/orient.py` | 36 | Sens des contours pour l'affichage (Ctrl+7) et l'export : contour fermé horaire en vert, anti-horaire en bleu (foncés sur fond clair, … | core.geom | 2 / 2 |
| `core/overkill.py` | 51 | Nettoyer les superpositions (comme NETTOYER / OVERKILL en DAO) : des traits droits qui se recouvrent en partie (le même bord dessiné deux … | core.geom | 1 / 1 |
| `core/parallel.py` | 804 | Courbes parallèles précises, trait double et gomme à boucles. | core.geom, core.pathops, core.trim | 9 / 17 |
| `core/pathbend.py` | 432 | Courber le long d'un tracé : le dessin suit une courbe, sa largeur devient la longueur parcourue, sa hauteur l'écart de part et d'autre du … | core.document, core.envelope, core.geom, core.text | 1 / 2 |
| `core/pathfinder.py` | 134 | Pathfinder (comme les commandes de même nom des logiciels de dessin vectoriel) sur des formes empilées, de la plus basse à la plus haute : … | core.geom, core.pathops | 1 / 3 |
| `core/pathops.py` | 506 | Opérations sur les tracés : booléens, offset, contour de trait, suppression des auto-intersections. | core.geom, core.progress, vdpathops | 33 / 36 |
| `core/patterns.py` | 104 | Création de texture (TypeEdit : Effets spéciaux ▸ Création de texture, ID_COMPO_TEXTURING) : un motif de traits, dans une case, répété par … | core.geom | 1 / 1 |
| `core/perforate.py` | 140 | Perforation : trous ronds en quinconce (rangées à 60°, une sur deux décalée d'un demi-pas) ou en grille carrée dans les contours fermés … | core.geom | 1 / 1 |
| `core/pick3d.py` | 583 | Sélecteur multiple de la vue 3D. | core.faces3d, core.measure3d | 1 / 2 |
| `core/placement3d.py` | 265 | Placement d'une pièce 3D (STEP, STL, 3D XML) sur la machine : quelle face est tournée vers le haut (vers l'outil), quelle rotation autour … | core.geom | 13 / 22 |
| `core/platetext.py` | 57 | Mise en page du texte sur la plaque (TypeEdit ▸ Surface active ▸ Mise en page du texte) : n lignes de texte réparties dans la hauteur de … |  | 1 / 1 |
| `core/portion.py` | 70 | Une portion de contour entre deux points quelconques : la retirer ou la remplacer. | core.geom, core.trim | 2 / 1 |
| `core/primitives3d.py` | 185 | Primitives en relief (TypeEdit : surfaces Sphère, Ellipsoïde, Cône, Cylindre, Tore, Cube) : la moitié haute du solide, posée sur Z = 0, en … | core.galbe, core.typeart | 1 / 3 |
| `core/progress.py` | 102 | Avancement et annulation des calculs (sans Qt). | i18n | 56 / 25 |
| `core/punch.py` | 109 | Poinçonner et rogner à une forme quelconque. | core.geom, core.pathops, core.trim | 3 / 1 |
| `core/punchtool.py` | 257 | Emporte-pièce à la souris. | core.geom, core.pathops, core.punch, core.trim | 3 / 3 |
| `core/purge.py` | 45 | Purger (comme PURGER en DAO) : ce qui encombre le dessin sans rien graver — formes sans contour ou faites de contours vides, textes vides, … | core.document | 1 / 1 |
| `core/relief_ops.py` | 483 | Retouches d'un relief TypeArt (TypeEdit ▸ TypeArt ▸ Outils), sur la carte de hauteurs H (numpy, mm) d'un galbe : * **recalage en Z** : le … | cam.advanced, core.galbe, core.geom, core.trace, core.typeart | 2 / 14 |
| `core/relief_wrap.py` | 139 | Enroulement d'un relief sur un autre (TypeEdit : Enroulement d'objets TypeArt). | core.galbe, core.progress | 1 / 1 |
| `core/remnant.py` | 206 | Restant de plaque : ce que les objets laissent libre, pour une autre imbrication ou un autre usinage. | core.geom, core.nesting_shape | 2 / 2 |
| `core/rtl.py` | 177 | Texte de droite à gauche : l'ordre d'affichage et les formes liées de l'arabe. |  | 1 / 1 |
| `core/safe_image.py` | 134 | Décoder une image venue d'un fichier ou d'un document : le seul endroit où Qt reçoit des octets inconnus. | core.document, i18n | 12 / 1 |
| `core/reste_native.py` | 112 | Restes de calcul Python par le moteur natif (`vdpathops`, Rust, module `reste`) : chaînage de l'axe médian, relief d'un balayage entre deux chemins ; repli Python. | cam.advanced, core.sweep, core.workers, vdpathops | 2 / 1 |
| `core/scene_native.py` | 75 | Parcours du dessin pour les gestes du plan de travail, par le moteur natif (`vdpathops`, Rust, module `scene`) : objets près d'un point, encombrement et longueurs d'une sélection, copie de structure des pas de Défaire … | core.document, core.geom, core.geom_native, vdpathops | 6 / 1 |
| `core/screwfit.py` | 582 | Une vis pour un trou d'une pièce 3D (« Vis dans ce trou », onglet Design STEP). | core.brep, core.stepgen | 3 / 6 |
| `core/scribble.py` | 94 | Gribouillis (comme l'effet Scribble des logiciels de dessin vectoriel) : les formes fermées remplies d'un zigzag continu — un seul trait … | core.geom, core.pathops | 1 / 1 |
| `core/sculpt.py` | 134 | SculptArt (TypeEdit ▸ TypeArt) : retoucher un relief au pinceau. |  | 2 / 3 |
| `core/selfilter.py` | 72 | Filtre de sélection (TypeEdit : F9) : seules les natures d'objets choisies se sélectionnent — courbes fermées, courbes ouvertes, textes, … | core.document | 2 / 1 |
| `core/selsort.py` | 110 | Opérateurs et classement de la sélection (TypeEdit : Modes de sélection). |  | 3 / 2 |
| `core/shadow.py` | 170 | Ombrage : ombre d'un objet dans une direction, pour donner du relief à un texte ou un logo gravé. | core.document, core.geom, core.hatch, core.parallel, core.pathops | 1 / 4 |
| `core/shape3d.py` | 1234 | Reconnaissance des formes d'une face maillée : plan (normale), cylindre (rayon, axe), sphère (centre, rayon), cône (sommet, axe, … | core.faces3d | 2 / 2 |
| `core/shape_bench.py` | 338 | Banc de mesure de la recherche de dessins semblables : des dessins fabriqués, à la manière des fichiers TypeEdit — plaques rectangulaires … | core.document, core.geom | 0 / 2 |
| `core/shape_index.py` | 1920 | Reconnaissance de dessins et de formes, entièrement réglable, et index des dossiers choisis. | cam.fixture, core.document, core.fav_index, core.fonts, core.progress, core.workers, io.companion, io.registry … (+1) | 4 / 8 |
| `core/shape_learn.py` | 369 | Apprendre des retours de l'utilisateur sur les dessins semblables. | core.shape_index | 1 / 3 |
| `core/shaper.py` | 98 | Crayon et reconnaissance de formes (comme l'outil Shaper des logiciels de dessin vectoriel) : un tracé à main levée devient la forme qu'il … | core.fitcurve, core.geom | 1 / 1 |
| `core/shapes.py` | 252 | Formes paramétrées : flèches (simple ou double, pointe et corps réglables), cercle par trois points, cercles reconnus dans des contours, … | core.geom | 5 / 4 |
| `core/shapescript.py` | 1287 | Scripts de forme : un sous-ensemble de VBScript qui dessine, comme les scripts de TypeEdit. | core.chain, core.geom, portable | 5 / 2 |
| `core/sketch.py` | 743 | Esquisse contrainte : points, traits, cercles et arcs tenus par des contraintes et des cotes. | core.geom | 3 / 3 |
| `core/smoothcurve.py` | 233 | Courbe lisse approchant un contour. | core.geom | 1 / 2 |
| `core/snap.py` | 612 | Accrochage (F3 dans TypeEdit) : nœuds, intersections, milieux de segments, centres (arcs, cercles, objets), point le plus proche sur un … | core.cadtools, core.document, core.geom | 4 / 13 |
| `core/solids.py` | 2389 | Volumes 3D (modélisation solide) : primitives, extrusion (avec dépouille), révolution, booléens, propriétés de masse. | core.document, core.geom, io.model3d, io.stl_write | 22 / 94 |
| `core/spell.py` | 225 | Orthographe : le correcteur de Windows (API Spell Checking, Windows 8 et suivants). |  | 3 / 2 |
| `core/stamp.py` | 202 | Tampon : prépare la gravure d'un tampon encreur (caoutchouc au laser) à partir de la sélection — l'outil « tampon » des métiers de TypeEdit. | core.document, core.geom, core.hatch, core.intersect, core.parallel, core.pathops | 2 / 5 |
| `core/stepdraw.py` | 197 | Une pièce STEP en vraies faces tirée des contours fermés du dessin (« Pièce du dessin », onglet Design STEP). | core.biarc, core.brep, core.geom | 3 / 4 |
| `core/stepgen.py` | 1036 | Générateurs de pièces STEP : visserie, rondelles, goupilles, roulements, clavettes, engrenages, barres et profilés, plaques percées, … | core.brep, core.progress | 6 / 16 |
| `core/steprevolve.py` | 350 | Une pièce de révolution STEP en vraies faces tirée d'un demi-profil fermé du dessin (« Pièce du dessin », forme tournée ; onglet Design … | core.brep, core.geom, core.stepdraw | 2 / 2 |
| `core/stock2d.py` | 151 | Brut d'un dessin 2D : la matière d'où une gravure ou un fraisage sur plaque est usiné, quand elle n'est pas une plaque plate au niveau de … | cam.strategies, core.stock3d, i18n | 7 / 5 |
| `core/stock3d.py` | 210 | Brut d'une pièce 3D (STEP, STL, 3D XML) : le bloc, la plaque ou la barre ronde d'où elle est usinée — donné par l'utilisateur pour que … | i18n | 10 / 8 |
| `core/stretch.py` | 53 | Étirer (comme ÉTIRER des logiciels de DAO) : les nœuds pris dans une fenêtre se déplacent, les autres restent ; les segments entre les … | core.geom | 1 / 1 |
| `core/strokefont.py` | 300 | Police monotrait intégrée « VD Trait » : des traits ouverts, gravés en un passage, toujours là (sans police installée sur le poste). | core.geom | 1 / 1 |
| `core/strokegeo.py` | 897 | Police monotrait intégrée « VD Géo » : linéale géométrique à gravure en un passage (ligne médiane), toujours là sans police installée sur … | core.geom | 2 / 4 |
| `core/strokehull.py` | 92 | Le contour d'un trait, avec ses coins et ses bouts, et l'enveloppe d'un dessin (TypeEdit : Couteaux). | core.geom, core.parallel, core.pathops | 1 / 2 |
| `core/surface2d.py` | 479 | Surface 3D posée en 2D : une face (ou des faces de même orientation) choisie dans la vue 3D devient un sous-onglet du dessin — un calque … | cam.mill3d, cam.model, core.document, core.faces3d, core.geom, core.placement3d, core.workspace, i18n … (+1) | 13 / 12 |
| `core/svgfonts.py` | 175 | Polices SVG : un fichier SVG avec un élément `<font>`. | core.geom, io.svg | 4 / 3 |
| `core/sweep.py` | 325 | Balayage de courbes (TypeEdit ▸ TypeArt ▸ Balayage), en carte de hauteurs : * **balayage simple** (cadres, moulures) : le profil est posé … | core.galbe, core.geom, core.typeart | 2 / 2 |
| `core/symmetric.py` | 178 | Dessin symétrique (les « courbes symétriques » de TypeEdit) : chaque forme dessinée reçoit son reflet par rapport à un axe vertical. | core.geom | 3 / 3 |
| `core/table.py` | 83 | Tableau (comme TABLE des logiciels de DAO) : grille de cellules et leurs textes, pour les plaques signalétiques (caractéristiques d'une … | core.geom | 1 / 1 |
| `core/tancircle.py` | 244 | Cercles tangents à des traits droits ou à des cercles (arcs compris) : de rayon donné tangent à deux objets (« TTR » en DAO), ou tangent à … | core.geom, core.shapes | 1 / 1 |
| `core/text.py` | 1048 | Mise en page de texte : chaîne + police + hauteur → contours exacts. | core.document, core.fontformats, core.fonts, core.geom, core.nodes, core.rtl, core.svgfonts | 40 / 88 |
| `core/textcolumns.py` | 172 | Texte en colonnes (TypeEdit) : des rangées et des colonnes de texte, posées par leur première ligne de base ou comme un tableau, avec une … | core.document, core.geom, core.text | 2 / 1 |
| `core/textflow.py` | 297 | Texte dans une forme : le texte coule dans un contour fermé, ligne après ligne, de part et d'autre de ses trous ou de ses creux. | core.document, core.fonts, core.geom, core.text | 2 / 3 |
| `core/textmerge.py` | 78 | Réunir des textes en un seul texte de plusieurs lignes (comme TXT2MTXT en DAO, d'après CADCraft) : les textes d'une ligne d'un plan … | core.document, core.fonts, core.geom, core.text | 1 / 1 |
| `core/textops.py` | 84 | Opérations sur le contenu des textes : casse (majuscules, minuscules, première lettre), rechercher et remplacer, ponctuation typographique. |  | 2 / 3 |
| `core/texture.py` | 109 | Texture (TypeEdit : Effets spéciaux ▸ Texture) : une courbe qui remplit l'espace — Peano, Hilbert, Lebesgue, Sierpinski, Moore — tracée … | core.geom, core.pathops | 2 / 1 |
| `core/texture3d.py` | 143 | Textures de relief (TypeEdit ▸ TypeArt) : * **relief d'une image** (PhotoArt) : chaque gris devient une hauteur, du noir (Z du noir) au … |  | 1 / 2 |
| `core/trace.py` | 676 | Vectorisation d'une image en noir et blanc (logo, tampon, signature) : contours fermés autour des zones d'encre. | core.fitcurve, core.geom, core.progress | 3 / 4 |
| `core/texte_native.py` | 116 | Textes et contours par le moteur natif (`vdpathops`, Rust, module `texte`) : ajustement par des Bézier, longueurs de courbes, première place libre d’une imbrication. | core.fitcurve, core.geom, core.geom_native, vdpathops | 4 / 1 |
| `core/trim.py` | 653 | Tronquer et prolonger (outils de DAO de TypeEdit). | core.geom | 12 / 8 |
| `core/type1.py` | 388 | Polices PostScript Type 1 (.pfb binaire, .pfa ASCII), lues par le cœur comme Windows et TypeEdit les lisent. | core.fonts, core.geom | 2 / 5 |
| `core/typeart.py` | 249 | Outils TypeArt de création de reliefs (TypeEdit ▸ TypeArt ▸ Outils), sur la carte de hauteurs du galbe (`core.galbe`) : * **dôme** sur des … | core.galbe | 5 / 4 |
| `core/underlay.py` | 150 | Images posées sous les contours : réglages d'affichage, ordre, calage par deux points. | core.document, core.geom | 3 / 1 |
| `core/variables.py` | 418 | Textes variables (comme TypeEdit : Variables, Insérer un texte variable, Séries, Date et Heure). | core.document, core.duplicate, core.geom, core.text | 8 / 5 |
| `core/varstroke.py` | 201 | Trait à largeur variable (comme le profil de largeur des logiciels de dessin vectoriel) : un trait devient le contour fermé d'une bande … | core.geom, core.pathops | 2 / 3 |
| `core/vol_native.py` | 277 | La 3D et les images par le moteur natif (`vdpathops`, Rust, module `vol`) : sommets confondus, arêtes partagées et morceaux d'un maillage, cartes de hauteurs, distance à une surface, STEP, vectorisation d'une image, retouches d'un relief ; repli Python. | cam.advanced, vdpathops | 9 / 1 |
| `core/watertight.py` | 323 | Maillage fermé (étanche) d'un corps triangulé face par face (STEP), pour en faire un volume du dessin qu'on modifie (booléens, … | core.faces3d, core.solids | 2 / 5 |
| `core/winfnt.py` | 217 | Polices à traits de Windows (.fon vectoriels : Modern, Roman, Script), lues comme polices monotrait : traits ouverts, gravés en un … | core.geom | 1 / 1 |
| `core/workers.py` | 300 | Fils de calcul partagés : les opérations de géométrie de shapely (GEOS) libèrent le verrou de Python, plusieurs retraits d'une même région … | core.progress, plugins, winpaths | 15 / 9 |
| `core/workspace.py` | 1111 | Espace de travail : la table de la machine et le matériel de serrage — étaux, mandrins, brides, cales, blocs, montages importés en STEP / … | cam.advanced, cam.auto3d, cam.mill3d, cam.model, cam.reassemble, cam.templates, core.placement3d, core.progress … (+5) | 11 / 10 |

### `vectordrive/io/` — 54 modules, 28069 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `io/__init__.py` | 0 |  |  | 119 / 322 |
| `io/batch.py` | 244 | Traitement par lots (comme celui de TypeEdit) : des dessins convertis d'un coup dans un autre format — VND en DXF, PDF, SVG… — avec, au … | cam.ncread, core.progress, core.workers, io.companion, io.proof, io.registry, io.vnd, io.vnd_write … (+1) | 1 / 9 |
| `io/blackbox.py` | 912 | Boîte noire du devis. | i18n, io.quote_page, plugins, portable | 5 / 3 |
| `io/cfb.py` | 252 | Fichier composé de Microsoft (« Compound File Binary », spécification ouverte MS-CFB) : lecture seule, en Python pur, d'après la … |  | 1 / 1 |
| `io/clients.py` | 738 | Carnet de clients du BAT : un nom et un logo par client, gardés dans un dossier. | core.netguard, i18n, io.mail_log, portable | 9 / 13 |
| `io/colors.py` | 151 | Couleurs des fichiers lus et écrits (DXF, SVG…) : une couleur = un outil, comme dans TypeEdit. | core.document | 9 / 7 |
| `io/companion.py` | 878 | Compagnon .vdz d'un VND : ce que le VND ne sait pas garder. | cam.fixture, core.document, core.geom, core.missing_fonts, core.safe_image, core.surface2d, i18n, io.native … (+4) | 9 / 25 |
| `io/doc_templates.py` | 106 | Modèles de dessin (« Ouvrir / Enregistrer modèle » de TypeEdit) : un dessin de départ — plaque, cartouche, repères, textes à compléter — … | core.surface2d, io.model3d, io.native, plugins, portable | 2 / 8 |
| `io/dwg.py` | 235 | DWG (AutoCAD) : ouverts et enregistrés par ODA File Converter (Open Design Alliance, gratuit, installé sur le poste ; ni fourni ni repris). | core.document, core.progress, io.dxf, portable | 4 / 1 |
| `io/dxf.py` | 891 | DXF : lecture et écriture, via ezdxf (MIT). | core.biarc, core.document, core.fonts, core.gdt, core.geom, core.solids, i18n, io.colors … (+1) | 3 / 16 |
| `io/dxf_native.py` | 185 | DXF : les entités courantes par le moteur natif (`vdpathops`, Rust, module `dxf`), sans une étiquette ezdxf par nombre ; ezdxf garde tout le reste … | core.geom, io.dxf, vdpathops | 1 / 1 |
| `io/fich_native.py` | 388 | Fichiers et presse-papiers par le moteur natif (`vdpathops`, Rust, module `fich`) : courbes d'un VND et de la copie pour TypeEdit écrites et relues d'un bloc, tracés d'un .vdz. | core.geom, io.mfc, vdpathops | 4 / 1 |
| `io/file_check.py` | 283 | Fichiers qui ne peuvent pas s'importer : dire pourquoi et quoi faire. | core.document, i18n | 3 / 1 |
| `io/flux_native.py` | 153 | Fichiers de tracés par le moteur natif (`vdpathops`, Rust, module `flux`) : écrire les opérateurs d'un tracé (PDF, AI, EPS, SVG, HPGL), découper un flux PDF, suivre les tracés d'un PostScript … | core.geom, vdpathops | 4 / 1 |
| `io/heif.py` | 375 | Images HEIC, HEIF et AVIF (photos des téléphones) : lues par le décodeur que le poste a déjà, rien d'embarqué. | i18n | 6 / 1 |
| `io/hpgl.py` | 712 | HPGL (.plt, .hpgl) : le format des anciens traceurs, découpeuses et graveuses. | cam.fixture, core.document, core.geom | 1 / 5 |
| `io/iges.py` | 1269 | IGES (*.igs) : lecture d'une pièce ou d'un dessin, en vue de dessus. | core.chain, core.document, core.geom, core.progress, io.colors, io.mesh3d, io.plate_note | 3 / 3 |
| `io/iges_write.py` | 171 | IGES (*.igs) : écriture du dessin, en courbes exactes. | core.document, core.geom, io.plate_note | 1 / 1 |
| `io/import_choice.py` | 130 | Versions à prendre d'un PDF ou d'un AI qui s'importe de plusieurs façons. | — | 4 / 1 |
| `io/inkscape_export.py` | 51 | EMF et WMF (dessins de Windows : Word, Excel, PowerPoint, vieux logiciels de gravure) : écrits par Inkscape s'il est installé sur le poste. | core.document, core.progress, io.inkscape_import, io.svg | 1 / 0 |
| `io/inkscape_import.py` | 76 | Fichiers de clients que VectorDrive ne lit pas lui-même (CorelDRAW, EMF, WMF, Visio, WordPerfect) : ouverts par Inkscape s'il est installé … | core.document, core.progress, io.svg, portable | 2 / 3 |
| `io/mail_clients.py` | 386 | Thunderbird et Outlook comme MailCraft : * **détection**, en lecture seule, des messageries installées sur le poste (`find`, `detect`) : … | i18n, io.mail_request, io.mailcraft | 1 / 1 |
| `io/mail_log.py` | 498 | Journal partagé des demandes traitées : une ligne JSON par demande importée depuis un mail (« BAT depuis un mail… », un message glissé, le … | io.clients, io.mail_request, portable | 3 / 4 |
| `io/mail_request.py` | 1085 | Demande reçue par courriel : un message enregistré en .eml, lu sans rien exécuter ni rien ouvrir, ses pièces jointes extraites dans un … | i18n, io.msg_file, io.quote_page | 9 / 6 |
| `io/mail_spans.py` | 235 | D'où vient chaque indice d'une demande reçue par mail : le passage de l'objet ou du texte où `io.mail_request.hints` l'a lu, les autres … | io.mail_request | 1 / 1 |
| `io/mailcraft.py` | 657 | Pont avec MailCraft : * **import** : les messages d'une boîte MailCraft (`.mailcraft`) choisie par l'utilisateur, listés et lus par son … | core.progress, i18n, io.mail_request | 4 / 3 |
| `io/mailcraft_compose.py` | 434 | Ouvrir dans MailCraft : le mail de réponse — destinataire, objet, texte standard prérempli depuis le formulaire du BAT et du devis (le … | core.progress, i18n, io.mailcraft | 1 / 1 |
| `io/mesh3d.py` | 336 | Pièces 3D maillées — STL et 3D XML (format d'échange ouvert de CATIA et des logiciels Dassault) — et fichiers CATIA natifs par un … | core.document, core.geom, core.progress, i18n, io.step, portable | 7 / 7 |
| `io/mesh_exchange.py` | 763 | Pièces maillées 3MF et OBJ, lues et écrites comme SolidCraft les écrit et les lit. | core.faces3d, io.mesh3d, io.model3d, io.solidcraft, io.write3d | 4 / 2 |
| `io/mfc.py` | 203 | Lecture d'une archive MFC (`CArchive`) — le conteneur des fichiers TypeEdit (.vnd, .smb…). |  | 7 / 14 |
| `io/model3d.py` | 298 | Modèle 3D d'un document ouvert depuis un fichier 3D (STEP, STL, 3D XML) : toute la pièce ou tout l'assemblage, pour le plan de travail en … | core.faces3d, core.progress, io.iges, io.mesh3d, io.mesh_exchange, io.neostep.step3d | 25 / 43 |
| `io/msg_file.py` | 217 | Message .msg d'Outlook classique : lu d'après les spécifications ouvertes de Microsoft — MS-CFB pour le fichier composé (`io.cfb`, Python … | i18n, io.cfb, io.mail_request | 1 / 1 |
| `io/native.py` | 373 | Format natif VectorDrive (.vdz) : JSON versionné dans une archive zip. | core.document, core.geom, i18n, io.model3d, io.vnd | 14 / 51 |
| `io/paragraph.py` | 187 | Écriture de textes TypeEdit vivants (`CParagraphe`) à partir d'un `Text` de VectorDrive — validée dans TypeEdit 13 (une et plusieurs … | core.document, core.fonts, core.geom, core.text, io.mfc, io.vnd_write | 2 / 3 |
| `io/params.py` | 837 | Paramètres d'un poste à l'autre : un fichier `.vdparam` (zip) qui porte les réglages (options, thème, raccourcis, ruban, plaques…), « Mes … » | agent.tools, cam.templates, cam.toollib, core.fonts, core.netguard, core.shapescript, i18n, io.clients … (+8) | 2 / 5 |
| `io/pdf.py` | 844 | PDF et Illustrator ≥ 9 (qui est un PDF) : lecture et écriture. | core.document, core.fonts, core.geom, core.pathops, i18n, io.colors, io.pdf_image, io.pdf_stroke … (+2) | 4 / 12 |
| `io/pdf_image.py` | 628 | Images matricielles d'un PDF → objets Image du dessin. | core.document, core.geom, core.safe_image, i18n, io.colors, io.raster | 1 / 1 |
| `io/pdf_stroke.py` | 405 | Contours fermés des traits d'un PDF ou d'un AI. | core.document, core.geom, core.pathops, i18n, io.pdf | 2 / 1 |
| `io/plate_note.py` | 112 | La plaque d'un dessin, écrite en clair dans les formats qui ont une place pour une note — DXF : propriété personnalisée du dessin ; IGES : … | core.document | 4 / 1 |
| `io/postscript.py` | 714 | EPS, PostScript et Illustrator ancien (AI ≤ 8) : lecture et écriture. | core.document, core.geom, i18n, io.colors, io.ps_prologue | 2 / 6 |
| `io/proof.py` | 1754 | BAT (bon à tirer) : épreuve PDF à faire valider par le client. | cam.fixture, core.brut, core.document, core.geom, core.netguard, core.text, i18n, io.blackbox … (+7) | 12 / 39 |
| `io/proof_cells.py` | 162 | Textes du cartouche du BAT : aucun ne sort de sa case, quel que soit le choix (`ProofInfo.cell_text`). | core.fonts, core.text, i18n, io.proof | 3 / 1 |
| `io/proof_iso.py` | 203 | Vue isométrique du BAT : la pièce vue d'en haut et de devant, sa gravure en creux ou en relief, en tracés (aucune image). | cam.strategies, core.brut, core.geom, i18n, io.proof, io.proof_cells | 2 / 1 |
| `io/proof_views.py` | 134 | Mise en page du BAT quand la face n'est pas seule : la face 'F', le dos 'B', la vue isométrique 'I' et l'agrandissement 'E' de la face … |  | 1 / 0 |
| `io/ps_prologue.py` | 456 | Ce que la lecture des EPS (`postscript`) tire du fichier sans l'interpréter : les abrégés que son prologue définit, et l'endroit où le … |  | 1 / 0 |
| `io/quote_hold.py` | 405 | Le devis gardé d'un BAT ouvert : sa copie des réglages, rendue par `portable.settings` le temps de ses calculs, tarifs gardés sur demande, affichage retenu d'office. | i18n, portable, io.blackbox, plugins, io.quote_page | 2 / 1 |
| `io/quote_page.py` | 981 | Page PDF du devis. | core.geom, core.text, i18n, io.blackbox, io.clients, io.proof, plugins, portable | 8 / 7 |
| `io/raster.py` | 311 | Images bitmap : ouverture d'une image comme document (à sa taille réelle, d'après sa résolution) et export du dessin en PNG ou JPEG. | cam.fixture, core.document, core.geom, core.orient, core.safe_image, io.heif, ui.canvas | 17 / 14 |
| `io/received.py` | 113 | Fichiers reçus d'un autre programme. | portable | 2 / 1 |
| `io/registry.py` | 334 | Registre des formats : extension → lecteur / écrivain. | cam.fixture, core.document, core.text, i18n, io.dwg, io.dxf, io.file_check, io.hpgl … (+18) | 26 / 120 |
| `io/smb.py` | 524 | Symboles TypeEdit (.smb) : dessins enregistrés sans coordonnées. | core.document, core.geom, core.progress, core.workers, io.mfc, io.paragraph, io.pdf, io.vnd … (+1) | 5 / 22 |
| `io/solidcraft.py` | 550 | Conceptions SolidCraft (.sc ; `.solidcraft` et `.solvecraft` des versions d'avant). | core.progress, io.dwg, io.mesh3d, io.mesh_exchange, io.model3d, io.step, portable | 2 / 1 |
| `io/step.py` | 89 | STEP (ISO 10303-21) : vue de dessus d'une pièce 3D, pour la gravure. | core.document, core.geom, core.placement3d, io.neostep.stepread, io.step_wire | 4 / 2 |
| `io/step_extract.py` | 559 | Corps d'un STEP recopiés dans d'autres STEP, géométrie exacte : les entités de chaque corps (solide, coques, faces, arêtes, courbes, … | core.progress, io.neostep.step3d | 4 / 8 |
| `io/step_solids.py` | 162 | STEP (AP214) de volumes simples — pavés tournés autour de Z et cylindres d'axe Z — en vraies faces (plans, cylindres) : un solide par … | cam.tooldraw | 2 / 2 |
| `io/step_wire.py` | 209 | STEP : les courbes libres d'un « fil de fer » (GEOMETRIC_CURVE_SET, GEOMETRIC_SET), hors de toute face — ce qu'un logiciel de dessin … | core.geom, io.iges, io.neostep.step3d, io.neostep.stepread | 1 / 0 |
| `io/stl_write.py` | 102 | Écriture STL (binaire) pour l'impression 3D ou un autre logiciel de FAO : * **relief** (galbe, dôme, balayage… : carte de hauteurs) posé … |  | 3 / 20 |
| `io/svg.py` | 656 | SVG : lecture et écriture, courbes conservées. | core.document, core.fonts, core.geom, i18n, io.colors, io.plate_note | 6 / 9 |
| `io/te_clip.py` | 119 | Copier-coller d'objets entre TypeEdit et VectorDrive. | core.document, core.geom, io.mfc, io.vnd, io.vnd_write | 1 / 4 |
| `io/vnd.py` | 1785 | Lecture des documents TypeEdit / Gravostyle (.vnd). | core.document, core.fonts, core.geom, core.text, io.mfc | 11 / 47 |
| `io/vnd_write.py` | 2277 | Écriture des documents TypeEdit (.vnd). | core.document, core.fontformats, core.fonts, core.geom, core.holes, core.missing_fonts, i18n, io.mfc … (+4) | 6 / 53 |
| `io/write3d.py` | 532 | Le dessin en volume, pour « Enregistrer sous » : STEP, STL et 3D XML. | cam.strategies, cam.tooldraw, core.document, core.galbe, core.geom, core.solids, i18n, io.step_solids … (+1) | 2 / 5 |

### `vectordrive/io/neostep/` — 5 modules, 3102 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `io/neostep/__init__.py` | 1 | Lecteur STEP repris de NeoDrive (src/io/vecteur), même auteur. |  | 11 / 14 |
| `io/neostep/dxfimport.py` | 97 | Sous-ensemble de NeoDrive `vecteur/dxfimport` utilisé par le lecteur STEP (Cancelled, ImportReport). |  | 2 / 0 |
| `io/neostep/geometry.py` | 259 | Géométrie : contours, transformations, hachurage. |  | 1 / 0 |
| `io/neostep/step3d.py` | 2010 | STEP en volume: toute la pièce — ou tout l'assemblage — pour la voir. | io.neostep.dxfimport, io.neostep.stepread | 9 / 14 |
| `io/neostep/stepread.py` | 735 | Lecture des fichiers STEP (ISO 10303-21) pour l'usinage 2,5D. | io.neostep.dxfimport, io.neostep.geometry, io.neostep.step3d | 3 / 1 |

### `vectordrive/ui/` — 179 modules, 101448 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `ui/__init__.py` | 0 |  |  | 175 / 1054 |
| `ui/agent_dialog.py` | 151 | « Assistant (serveur MCP) » — demande du 15/11 : « Possibilité de connecter un agent claude ou chatgpt pour créer des dessins 2d et 3d ? … » | agent.server, i18n | 1 / 0 |
| `ui/agent_lock.py` | 62 | Onglet tenu par l'assistant. | i18n | 1 / 0 |
| `ui/ai_markers.py` | 712 | Les marqueurs de l'assistant IA dans son panneau : l'onglet Marqueurs à côté de la discussion, leur liste, leur dessin par-dessus le plan de travail, la citation @nom complétée à la frappe. | agent.markers, core.geom, i18n, ui.canvas, ui.tools | 1 / 1 |
| `ui/app_update_dialog.py` | 94 | Confirmation de la mise à jour de l'application par dossier. | i18n | 1 / 2 |
| `ui/assistant_buttons.py` | 294 | Les boutons IA personnalisés, côté fenêtre. | agent.ai_buttons, agent.memories, i18n, ui.fit, ui.icons | 3 / 3 |
| `ui/assistant_memories.py` | 184 | « Ajouter à une mémoire… » du panneau de l'assistant. | agent.memories, cam.model, i18n, ui.cam_panel, ui.fit | 1 / 1 |
| `ui/assistant_options.py` | 935 | Options (F10) › Assistant : « Assistant a son onglet dans parametres dédié avec full customization possible (scripts et templates de … » | agent.chat, agent.credits, agent.keys, agent.local_models, agent.memories, agent.tools, agent.transcript, core.shapescript … (+4) | 3 / 9 |
| `ui/assistant_panel.py` | 2073 | Panneau « Assistant IA » : une discussion, dans une colonne de la fenêtre, avec Claude, ChatGPT ou Mistral, qui lisent et modifient le … | agent.ai_buttons, agent.chat, agent.credits, agent.framing, agent.keys, agent.local_models, agent.protocol, agent.server … (+12) | 3 / 5 |
| `ui/assistant_profiles.py` | 127 | Les profils de l'assistant : en mode Avancé, des réglages nommés que l'on retrouve d'un clic — fournisseur, modèles, adresse, tours, … | agent.chat, agent.keys | 1 / 3 |
| `ui/auto3d_dialog.py` | 850 | Fenêtre « Automatisme d'usinage 3D » (cam.auto3d) : une suite d'étapes choisie (livrée, d'un plugin ou de l'utilisateur), ses outils … | cam.auto3d, cam.mill3d, cam.model, cam.toollib, core.access3d, core.placement3d, core.stock3d, core.workspace … (+4) | 1 / 5 |
| `ui/band_note.py` | 72 | La petite notification du rectangle de sélection. | i18n, ui.theme | 1 / 1 |
| `ui/batch_dialog.py` | 250 | Traitement par lots : fichiers ou dossiers, format de sortie, dossier de sortie ; conversion avec barre de progression et Annuler, compte … | cam.post, cam.series, cam.templates, i18n, io.batch, io.registry, ui.fit, ui.options … (+2) | 1 / 3 |
| `ui/batdialog.py` | 1281 | BAT : cartouche et mise en page réglables, avec aperçu de la page. | core.netguard, i18n, io.clients, io.heif, io.proof, io.quote_page, plugins, ui.client_book … (+7) | 2 / 23 |
| `ui/blackbox_dialog.py` | 365 | Fenêtre « Boîte noire du devis » : son état sur ce poste, la première programmation (emplacement, mot de passe choisi par la direction, … | i18n, io.blackbox | 1 / 2 |
| `ui/blank_tapping_dialog.py` | 368 | Fenêtre « Plaque de reprise : taraudage des bruts » (`cam.blank_tapping`, demande du 02/12) : la plaque, les bruts, les pièces posées sur … | cam.blank_tapping, cam.fixture, cam.model, i18n, ui.fit, ui.fixture_dialog | 1 / 0 |
| `ui/block_area.py` | 531 | Une fenêtre faite de blocs que l'utilisateur range lui-même : des colonnes côte à côte, dans chacune des blocs l'un sous l'autre. | i18n | 1 / 1 |
| `ui/cam_palette.py` | 1104 | Colonne de gauche de la FAO, comme la fenêtre « Créer un parcours » de TypeEdit : le bouton **Outils** (Mes outils, le tools.json en … | cam.model, cam.templates, cam.tpp, i18n, ui.cam_panel, ui.columns, ui.flow, ui.fold_label … (+4) | 3 / 9 |
| `ui/cam_panel.py` | 9732 | Panneau FAO : outils d'usinage, opérations, calcul et affichage des parcours, post-traitement, parcours TypeEdit. | cam.catalog, cam.coupon, cam.edit, cam.external, cam.fanuc_u01, cam.fixture, cam.gamme, cam.instructions … (+91) | 14 / 112 |
| `ui/cam_settings_window.py` | 549 | Fenêtre « Réglages FAO ». | i18n, plugins, ui.icons, ui.options | 1 / 1 |
| `ui/canvas.py` | 3662 | Plan de travail : affichage, zoom, sélection, déplacement, outils. | cam.travel, core.boundary, core.brut, core.compare, core.dims, core.document, core.eraser, core.fillet2 … (+26) | 36 / 22 |
| `ui/charmap_dialog.py` | 136 | Liste des caractères (TypeEdit : Rapido ▸ Liste des caractères) : les caractères d'une police, par blocs, pour insérer un symbole (Ø, ±, … | core.fonts, i18n, ui.canvas, ui.dialogs, ui.fit | 1 / 0 |
| `ui/checkdlg.py` | 103 | Fenêtre « Vérifier le dessin » : liste des problèmes, sélection des objets concernés, correction quand elle est sûre. | core.check, i18n, ui.fit, ui.progress | 1 / 2 |
| `ui/client_book.py` | 242 | La liste du carnet de clients et sa barre de recherche : les favoris en tête, marqués d'une étoile qui se clique ; la recherche tolérante … | i18n, io.clients, ui.theme | 2 / 0 |
| `ui/closed_store.py` | 201 | Onglets fermés gardés. | io.native, io.registry, portable, ui.session | 2 / 6 |
| `ui/code_view.py` | 322 | Vue d'un programme machine : - les numéros de ligne dans une marge, à gauche ; - des blocs repliables : un clic sur ▾ dans la marge replie … |  | 1 / 1 |
| `ui/color_panel.py` | 767 | Panneau « Couleur » : la palette des couleurs (les outils) du dessin. | cam.model, core.document, i18n, io.colors, ui.canvas, ui.color_picker, ui.columns, ui.layers … (+1) | 1 / 2 |
| `ui/color_picker.py` | 559 | Sélecteur de couleur avancé. | i18n | 3 / 2 |
| `ui/column_tabs.py` | 382 | Les onglets des colonnes de panneaux : leur taille, leur dessin, leur survol (demande du 19/12 : « Grossir de 50 % les onglets panels avec mise en avant … »). | ui.options, ui.theme, ui.themes | 2 / 1 |
| `ui/columns.py` | 4525 | Colonnes de panneaux de la fenêtre principale. | i18n, ui.flow, ui.icons, ui.layout_keep, ui.options, ui.overlay, ui.program_window | 10 / 31 |
| `ui/command_search.py` | 89 | Recherche de commande (Ctrl+K) : taper quelques lettres du nom ou de la bulle d'aide d'une commande, Entrée l'exécute — pratique avec les … | i18n, ui.fit | 2 / 2 |
| `ui/copy_nest_dialog.py` | 160 | Copie imbriquée : combien d'exemplaires de chaque objet, et comment les ranger. | core.document, core.nesting, i18n, ui.fit | 1 / 5 |
| `ui/coupon_dialog.py` | 185 | Fenêtre du coupon d'essai laser (cam.coupon) : outil de départ, deux axes (paramètre, de, à, nombre), réglages fixes, cases et étiquettes. | cam.coupon, cam.model, i18n, ui.fit | 1 / 1 |
| `ui/curves_dialog.py` | 252 | Courbe par équation et guilloché : réglages et aperçu. | core.equation, core.geom, i18n | 1 / 1 |
| `ui/dash_dialog.py` | 222 | Pointillés : choix du type de trait (standard, d'un fichier .lin ou motif à soi), de l'échelle, de l'ajustement aux contours fermés et des … | core.linetypes, i18n, ui.fit | 1 / 2 |
| `ui/datestamp.py` | 181 | Date automatique (reprise de TauDrive) : un bouton pose la date du jour, son clic droit règle comment. | core.geom, core.text, core.variables, i18n, ui.dialogs | 1 / 1 |
| `ui/dialogs.py` | 1266 | Boîtes de dialogue : texte, décalage, congés et chanfreins. | core.barcode, core.braille, core.codes, core.fontformats, core.fonts, core.halftone, core.missing_fonts, core.strokegeo … (+9) | 31 / 57 |
| `ui/dim_dialog.py` | 391 | Options de cotation : d'une cote posée (double-clic, aperçu en direct) ou des prochaines cotes (clic droit sur le bouton Cote, Coter ou … | core.dims, i18n, ui.fit | 2 / 8 |
| `ui/dline_dialog.py` | 52 | Réglages de l'outil Ligne double : type de coins, espacement de chaque trait à l'axe médian, départ et fin de ligne. | core.doubleline, i18n | 1 / 1 |
| `ui/doctabs.py` | 174 | Onglets de documents, en haut de la fenêtre comme dans un navigateur : plusieurs dessins ouverts à la fois, chacun avec son historique … | core.netguard, i18n | 7 / 5 |
| `ui/draft3d_dialog.py` | 223 | Les fenêtres où l'on clique des faces sur un volume, en 3D : la dépouille (core.draft3d), le déplacement de faces (core.face_move) et leur … | core.draft3d, core.face_delete, core.face_move, core.solids, i18n, ui.view3d | 1 / 3 |
| `ui/drawing_step_dialog.py` | 246 | Design STEP : « Pièce du dessin » — les formes fermées choisies dans le dessin (et les textes, par leur contour) en pièce STEP à vraies … | core.brep, core.stepdraw, core.steprevolve, i18n, ui.step_edit_dialog, ui.stepgen_dialog | 1 / 2 |
| `ui/edges3d_dialog.py` | 151 | La fenêtre des congés et chanfreins : on clique les arêtes sur le volume, en 3D (core.edge_blend). | core.edge_blend, core.solids, i18n, ui.fit, ui.view3d | 1 / 2 |
| `ui/elements3d.py` | 223 | Liste « Éléments » du plan de travail en 3D : une case par élément de la vue (pièce, plaque, trajectoires, rapides, outil, grille, … | i18n, ui.icons | 1 / 0 |
| `ui/embed.py` | 294 | Logiciel externe encastré dans VectorDrive. | i18n | 0 / 1 |
| `ui/export_dialog.py` | 451 | Exporter (Maj+E) : la sélection (ou tout le dessin) dans le format choisi, avec des **modèles d'export** — un nom, un format et ses … | cam.fixture, cam.strategies, core.document, core.safe_image, i18n, io.model3d, io.raster, io.registry … (+5) | 2 / 19 |
| `ui/eye.py` | 149 | Icône d'œil (montré / caché) des listes : peinte, sans fichier d'image ni police d'émojis. |  | 1 / 1 |
| `ui/face2d_cmd.py` | 75 | Commande « Faces → calques 2D » (ruban CAO 3D, groupe « Création ») : les faces choisies dans la vue 3D deviennent des calques du dessin, … | core.face2d, i18n, ui.progress | 1 / 2 |
| `ui/fao_guard.py` | 518 | Les formes à la base d'un parcours calculé : « Un dessin déplacé ou modifié alors qu'il est à la base d'un calcul fao doit emettre un … » | cam.strategies, core.document, core.geom, i18n, ui.options | 1 / 4 |
| `ui/fav_bar.py` | 201 | La barre des favoris : clic droit sur un de ses boutons, « Afficher les libellés » (retenu, pour toute la barre) et « Agencer les favoris … » | i18n | 3 / 3 |
| `ui/fav_dialog.py` | 153 | Les favoris dans une fenêtre : la liste des favoris dans l'ordre de leur barre (glisser une ligne, ou Monter / Descendre ; Retirer), et … | i18n, ui.fav_bar | 1 / 2 |
| `ui/fav_search.py` | 472 | La recherche de boutons de la barre des favoris : un champ à loupe au bout de la barre qui porte les favoris (la leur, ou celle d'accès … | i18n, ui.command_search, ui.fav_bar, ui.icons, ui.ribbon_editor | 1 / 3 |
| `ui/fields.py` | 359 | Champs de valeur de toute l'application (QDoubleSpinBox, QSpinBox et lignes de saisie numériques) : * un double-clic sélectionne TOUTE la … | core.calc, i18n, portable | 3 / 12 |
| `ui/file_browser.py` | 1469 | Fichier › Ouvrir : navigateur à vignettes. | core.fav_index, core.fonts, i18n, io.registry, ui.filetypes, ui.icons, ui.nc_preview, ui.progress … (+2) | 1 / 32 |
| `ui/filetypes.py` | 154 | Type d'un fichier d'après son nom, sans l'ouvrir, et fenêtres de fichiers de Qt qui ne gèlent pas. | core.netguard, i18n, io.registry, ui.nc_preview, ui.progress | 4 / 1 |
| `ui/find_replace_dialog.py` | 131 | Rechercher / remplacer : le texte, la taille, la police, la compression, sur la sélection, le plan actif ou tous les plans. | core.textops, i18n, ui.dialogs, ui.fit | 1 / 2 |
| `ui/fit.py` | 316 | Fenêtres à la largeur de leur contenu : à l'ouverture, une fenêtre s'élargit (sans dépasser l'écran) tant qu'une de ses colonnes, listes … |  | 69 / 9 |
| `ui/fixture_dialog.py` | 457 | Fenêtre « Plaque de reprise : trous de fixation des bruts » (`cam.fixture`, demande du 14/11) : le calque de la plaque, les bruts (formes … | cam.fixture, cam.model, i18n, ui.fit | 2 / 6 |
| `ui/flow.py` | 231 | Mise en page qui passe à la ligne (barres d'outils qui tiennent dans une fenêtre étroite) et étiquette tronquée (texte long qui n'élargit … |  | 8 / 2 |
| `ui/fold_label.py` | 188 | Un texte de plusieurs lignes qui se replie en une seule. |  | 2 / 0 |
| `ui/font_diag.py` | 81 | Les fichiers de polices que VectorDrive ne lit pas : ceux des dossiers de polices du système, du dossier des polices ajoutées et ceux que … | core.fonts, i18n | 1 / 1 |
| `ui/font_editor.py` | 478 | L'éditeur de polices : on dessine le caractère dans le dessin, la fenêtre reste ouverte à côté. | core.combine, core.document, core.fontedit, core.fonts, core.geom, i18n, ui.canvas, ui.dialogs … (+1) | 1 / 2 |
| `ui/font_recognize.py` | 472 | Reconnaître une police. | core.document, core.fontmatch, core.fonts, i18n, io.heif, io.raster, ui.canvas, ui.dialogs … (+2) | 1 / 2 |
| `ui/fontlist.py` | 737 | La liste des polices dépliée d'une `FontBox` : haute comme la fenêtre, une recherche (plusieurs mots, sans casse ni accents), des filtres … | core.fontmatch, core.fonts, i18n, portable, ui.canvas, ui.font_diag | 2 / 6 |
| `ui/form_dialog.py` | 141 | Paramètres de construction d'une forme (core.forms) : création numérique (F2 avec l'outil), modification d'une forme posée (double-clic, … | core.forms, i18n, ui.fields, ui.fit | 3 / 4 |
| `ui/freeze_probe.py` | 676 | Sonde des gels. | i18n, portable | 2 / 1 |
| `ui/fullclose.py` | 166 | Toute fenêtre en plein écran a son bouton de fermeture : un « ✕ » en haut à droite, posé dès que la fenêtre passe en plein écran (elle n'a … | i18n | 1 / 1 |
| `ui/gamme_dialog.py` | 239 | Fenêtre de la gamme à plusieurs outils (manuel de TE, pages 619 à 621) : une ligne par outil, et les réglages de toute la gamme. | cam.gamme, cam.model, cam.toollib, i18n, ui.tool_filters, ui.tool_picker | 1 / 7 |
| `ui/guide_panel.py` | 506 | Panneau du guide (F1) : recherche, sommaire, retour aux endroits lus, commande montrée dans le ruban. | i18n, ui.guide, ui.ribbon | 1 / 1
| `ui/guide.py` | 57 | Guide des commandes, tiré du ruban réel (onglets, groupes, commandes, raccourcis, infobulles) : toujours à jour et dans la langue de … | i18n, ui.fit, ui.ribbon | 1 / 0 |
| `ui/guides_dialog.py` | 114 | Repères… : la liste des repères du dessin, modifiable, et leur répartition sur la plaque. | core.guides, i18n, ui.dialogs, ui.fit | 1 / 2 |
| `ui/history3d_dialog.py` | 144 | La fenêtre de l'historique d'un volume (core.history3d) : ses étapes dans l'ordre, de quoi reprendre un réglage, une esquisse, ou … | core.history3d, i18n, ui.fit | 1 / 1 |
| `ui/history_hud.py` | 145 | La liste des modifications par-dessus le plan de travail. | i18n | 1 / 1 |
| `ui/history_panel.py` | 95 | Panneau « Défaire / Refaire » : toute la suite des modifications du dessin, celle où l'on est mise en avant, les modifications défaites en … | i18n | 1 / 1 |
| `ui/icons.py` | 3938 | Icônes dessinées au vol (aucun fichier image, aucune licence tierce). | core.text, core.texture, ui.canvas, ui.theme, ui.themes | 25 / 55 |
| `ui/image_window.py` | 325 | Fenêtre « Images du dessin » et outil de calage d'une image par deux points. | core.underlay, i18n, ui.theme_editor, ui.tools | 1 / 1 |
| `ui/import_choice_dialog.py` | 250 | Quelles versions importer ? (AI, PDF : filaire, contours de l'épaisseur, pages). | core.document, i18n, io.import_choice, ui.canvas, ui.okcancel, ui.theme | 1 / 1 |
| `ui/instance.py` | 200 | Une seule fenêtre de VectorDrive par session Windows : un nouveau lancement (double-clic sur un dessin, raccourci…) passe son fichier à la … | app_update | 2 / 5 |
| `ui/instruction_catalog.py` | 310 | Fenêtre « Ajouter depuis un catalogue » : les catalogues d'opérations machine des plugins (documentation de la machine, autre logiciel, … | cam.catalog, i18n, ui.fit | 1 / 4 |
| `ui/intersections_dialog.py` | 114 | Fenêtre des points d'intersection (TypeEdit : I) : combien, de quelle nature, où (un clic sur une ligne y amène la vue), et la méthode … | core.intersect, i18n | 1 / 0 |
| `ui/laser_couple.py` | 164 | Le couple F-T d'un laser, proposé d'après la table de la source (`cam.waveforms`, demande du 15/12). | cam.waveforms, i18n, ui.icons | 3 / 1 |
| `ui/layers.py` | 725 | Panneau Calques (calque = outil = couleur, comme TypeEdit) et éditeur de la table des outils. | core.document, i18n, ui.cam_panel, ui.color_picker, ui.fit | 4 / 7 |
| `ui/layout_keep.py` | 517 | Mise en page des panneaux gardée d'une version à l'autre. | app_update, i18n, portable, ui.session, update | 2 / 1 |
| `ui/letters_dialog.py` | 175 | Lettre par lettre : choisir des lettres dans le texte et les régler. | core.spell, core.text, i18n, ui.dialogs, ui.fit | 1 / 3 |
| `ui/linked_frames.py` | 177 | Les ensembles liés marqués dans une liste du panneau FAO : un calque transparent posé sur la zone visible de la liste. | cam.linked_sets | 1 / 3 |
| `ui/mail_bat_dialog.py` | 253 | BAT depuis un mail… : un message enregistré en .eml ou en .msg d'Outlook (commande du ruban Fichier, ou glissé sur le plan de travail, en … | core.netguard, i18n, io.clients, io.mail_log, io.mail_request, io.proof, io.quote_page, io.registry … (+4) | 3 / 4 |
| `ui/mail_drop.py` | 119 | Un message glissé directement depuis la messagerie sur le plan de travail : ce que le glisser apporte, lu dans le `QMimeData`, sans rien … |  | 1 / 1 |
| `ui/mail_import.py` | 261 | Import d'une demande reçue par mail : * `import_mail` : LE point d'entrée de l'import d'un message (fichier .eml / .msg, ou octets en … | core.document, core.netguard, i18n, io.mail_log, io.mail_request, io.mailcraft, io.registry, ui.mail_bat_dialog … (+1) | 6 / 4 |
| `ui/mail_preview.py` | 341 | L'aperçu d'une pièce jointe à côté du mail : image, page d'un PDF ou d'un .ai, dessin (ses contours, ses dimensions), texte ; zoom à la … | core.guarded_process, core.progress, i18n, ui.mail_render | 1 / 1 |
| `ui/mail_render.py` | 194 | L'aperçu d'une pièce jointe, calculé : image, page d'un PDF ou d'un .ai, dessin (contours et dimensions), texte. | core.safe_image, i18n, io.raster, ui.symbols | 2 / 1 |
| `ui/mail_review.py` | 1117 | La fenêtre de relecture d'une demande reçue par mail (« BAT depuis un mail… », « Demande depuis MailCraft… »). | i18n, io.mail_request, io.mail_spans, ui.block_area, ui.mail_import, ui.mail_preview, ui.mail_render, ui.theme | 2 / 1 |
| `ui/mail_watch.py` | 206 | Suivi discret du dossier des téléchargements : dans le webmail Roundcube, « Télécharger (.eml) » enregistre le message dans les … | core.netguard, i18n, ui.options | 1 / 2 |
| `ui/mailcraft_dialog.py` | 896 | Demande depuis MailCraft… et Répondre par mail… : * `import_from_mailcraft` : une boîte MailCraft (ou .mbox) choisie par l'utilisateur, … | i18n, io.clients, io.mail_clients, io.mail_request, io.mailcraft, io.mailcraft_compose, io.proof, ui.mail_bat_dialog … (+4) | 2 / 6 |
| `ui/main_window.py` | 925 | Fenêtre principale VectorDrive, ergonomie TypeEdit (voir `docs/typeedit_ui.md`). | core.curvefit, core.document, core.fonts, core.geom, core.history3d, i18n, io.registry, journal … (+31) | 1 / 863 |
| `ui/measure3d_mode.py` | 939 | Mode « Mesurer une distance (3D) » de la vue 3D. | cam.fixture, core.document, core.faces3d, core.measure3d, core.shape3d, core.surface2d, i18n, ui.flow … (+1) | 1 / 5 |
| `ui/mechanics_dialog.py` | 393 | Fenêtre « Mécanismes » de la vue 3D (core.mechanics) : repérage des contacts et des liaisons entre les corps de la pièce (réglages), … | core.mechanics, i18n | 1 / 0 |
| `ui/modes.py` | 73 | Modes simple et expert : quels boutons du ruban le mode simple montre. |  | 4 / 10 |
| `ui/modes_dialog.py` | 213 | « Commandes du mode simple » : toutes les commandes du ruban, onglet par onglet, une case chacune — cochée, son bouton est montré en mode … | i18n, ui.modes, ui.ribbon, ui.ribbon_editor, ui.tree_memory | 1 / 1 |
| `ui/module_board.py` | 578 | Formulaire par modules graphiques. | i18n, ui.icons, ui.theme | 1 / 0 |
| `ui/multicopy_dialog.py` | 213 | Multicopie : l'assistant, avec son aperçu. | core.multicopy, i18n, ui.fit | 1 / 3 |
| `ui/nc_preview.py` | 133 | Programmes machine (G-code ISO, Heidenhain, et les langages des plugins : SimPL…) en vignette et en fiche, pour le navigateur Ouvrir et la … | cam.ncread, cam.timing, cam.travel, i18n, plugins | 5 / 3 |
| `ui/nest_report.py` | 146 | Le rapport d'imbrication en PDF : les réglages, puis chaque plan rempli avec son dessin. | core.nest_report, core.nesting_shape, i18n, io.raster | 1 / 3 |
| `ui/news.py` | 84 | Aide > Nouveautés : les entrées de CHANGELOG.md (nouveautés publiques, version par version) depuis la dernière version vue, montrées une … | i18n, ui.fit | 1 / 1 |
| `ui/nuancier.py` | 182 | Le nuancier de 1000 couleurs nommées du panneau Couleur. | i18n | 1 / 1 |
| `ui/offset_steps.py` | 360 | Décaler : plusieurs décalages enchaînés, et les suites gardées comme boutons. | core.offsetchain, i18n | 1 / 0 |
| `ui/okcancel.py` | 37 | OK et Annuler bien visibles : plus grands, colorés (OK en vert, Annuler en rouge), centrés en bas de la fenêtre. |  | 3 / 1 |
| `ui/ops3d_list.py` | 399 | Liste « Usinages » à côté de la vue 3D : les opérations de la prise montrée (toutes : prise « Toutes », pièce sans prises), leur outil, … | cam.model, cam.toollib, core.workspace, i18n, ui.cam_panel, ui.tool_filters | 2 / 0 |
| `ui/option_cards.py` | 848 | La fenêtre des options (F10) en grille. | i18n, ui.icons, ui.theme, ui.themes | 1 / 2 |
| `ui/option_icons.py` | 150 | Icônes de la fenêtre des options (F10) : les choix courts montrés en boutons et les plugins. | ui.icons | 1 / 1 |
| `ui/options.py` | 2163 | F10 : toutes les options, par onglets. | agent.framing, agent.keys, app_update, cam.machines, cam.post, core.workers, gpu, i18n … (+16) | 36 / 89 |
| `ui/overlay.py` | 167 | Fenêtres FAO en plein écran translucide : la fenêtre (opérations et parcours, création de parcours) couvre le plan de travail, son opacité … | i18n | 2 / 1 |
| `ui/page2_choice.py` | 128 | Le choix « Page 2 » du BAT : aucune, le devis détaillé, ou la page d'un plugin (`Api.add_quote_page` avec un nom). | i18n, io.proof, io.quote_page | 1 / 0 |
| `ui/panel_window.py` | 279 | Un panneau dans sa propre fenêtre : réduire, agrandir, fermer, plein écran — et retour dans son panneau ancrable. | i18n | 1 / 1 |
| `ui/panels_dialog.py` | 263 | Fenêtre de la parcellisation (cam.panels) : les panneaux sur les parcours, leur ordre, ceux qu'on garde. | cam.panels, i18n, ui.fit | 1 / 2 |
| `ui/parity_fill.py` | 196 | Remplissage (Ctrl+9) en pair-impair. | core.document, core.geom, ui.canvas | 1 / 1 |
| `ui/part_hole_dialog.py` | 324 | Design STEP : « Pièce dans ce trou » — la paroi d'un alésage choisie dans la vue 3D d'une pièce STEP (`core.holefit` : axe, entrée, fond, … | core.brep, core.holefit, core.progress, core.screwfit, core.stepgen, i18n, ui.progress, ui.screw_dialog … (+2) | 1 / 1 |
| `ui/path_report.py` | 356 | Informations et comptes rendus d'un parcours d'usinage (manuel de TE, pages 665 à 672 imprimées) : la fenêtre des informations, le choix … | cam.model, cam.strategies, cam.timing, i18n, io.heif, io.raster | 2 / 2 |
| `ui/pathmemory.py` | 229 | Les fenêtres de choix de fichier et de dossier retiennent le dernier chemin choisi. | portable, ui.main_window, ui.mainwin, ui.workdirs | 2 / 4 |
| `ui/pocket_cover.py` | 470 | Qui grave les poches sautées : la part de leur surface que balaient les autres parcours, et jusqu'où. | cam.model, cam.strategies | 1 / 1 |
| `ui/points_dialog.py` | 67 | F2 pendant un tracé : les coordonnées des points déjà posés, à corriger ou à compléter. | i18n | 1 / 2 |
| `ui/preflight_dialog.py` | 69 | Fenêtre de vérification avant l'écriture du programme (cam.preflight). | cam.preflight, i18n, ui.fit | 1 / 4 |
| `ui/print_dialog.py` | 212 | Ctrl+P, Imprimer : ce qu'il faut imprimer (la sélection, la plaque et ce qu'elle contient, des calques, tout le dessin, ou la page BAT), … | cam.fixture, i18n, io.proof, ui.fit, ui.printing | 1 / 5 |
| `ui/printing.py` | 341 | Impression directe : page BAT (mêmes éléments que le PDF) ou dessin à l'échelle (1:1 centré par défaut ; format, orientation, échelle, … | cam.fixture, core.document, core.geom, io.proof, io.raster, ui.canvas, ui.options | 4 / 13 |
| `ui/production_dialog.py` | 626 | La fenêtre de la gamme de production (`cam.production`) : les lots nommés d'opérations, les étapes du programme principal dans l'ordre, le … | cam.external, cam.post, cam.postcheck, cam.preflight, cam.production, i18n | 1 / 0 |
| `ui/program_window.py` | 1835 | Le programme machine dans sa fenêtre. | cam.ncpaths, cam.program_png, cam.rapid_check, i18n, ui.code_view, ui.columns, ui.fit, ui.flow … (+3) | 3 / 9 |
| `ui/progress.py` | 232 | Barre de progression et bouton Annuler pour tout calcul. | core.progress, i18n | 48 / 43 |
| `ui/quote_keep.py` | 144 | « Garder pour les prochains devis » : les tarifs changés depuis un BAT, cochés, avant d'aller sur le poste. | i18n, io.quote_hold, ui.progress | 1 / 1 |
| `ui/quote_page_dialog.py` | 830 | Fenêtre « Page PDF du devis » : toute la mise en page de la page du devis, avec son aperçu ; modèles de mise en page enregistrés et repris … | i18n, io.blackbox, io.clients, io.proof, io.quote_page, ui.batdialog, ui.blackbox_dialog, ui.client_book … (+1) | 1 / 6 |
| `ui/raster_ops.py` | 210 | Outils d'image : affichage retouché, rognage, écarts entre l'image et les contours. | core.document, core.geom, core.safe_image, core.trace, io.raster, ui.canvas, ui.dialogs | 2 / 1 |
| `ui/recent.py` | 425 | Fichiers récents en grand menu : détails de chaque fichier (dossier, format, taille, date), « Ouvrir dans l'explorateur », aperçu du … | i18n, io.registry, ui.filetypes, ui.reveal, ui.symbols | 2 / 5 |
| `ui/resources.py` | 132 | Ressources de la séance (F10 › Performances) : mémoire du processus et des mémoires de VectorDrive (vignettes, simulations 3D, parcours … | cam.simulate, cam.strategies, core.fonts, core.progress, core.workers, i18n, ui.symbols | 1 / 3 |
| `ui/rest_preview_dialog.py` | 336 | Aperçu du reste de matière (manuel de TE, pages 690 à 695 imprimées) : là où l'outil ne passe pas, en rouge, avec le cercle de l'outil et … | cam.model, cam.strategies, cam.toollib, i18n, ui.fit, ui.path_report | 2 / 4 |
| `ui/restart_dialog.py` | 133 | La fenêtre de la reprise d'usinage : les points du parcours, M pour une entrée dans la matière, L pour un changement de direction. | cam.restart, i18n | 1 / 1 |
| `ui/reveal.py` | 106 | Montrer un fichier produit (programme machine, parcours…) dans l'explorateur du système : dossier ouvert, fichier sélectionné quand le … | core.netguard, i18n, ui.options | 9 / 13 |
| `ui/ribbon.py` | 1114 | Ruban façon TypeEdit : onglets et groupes d'icônes titrés (la sélection : dans la barre d'état, au pied de la fenêtre). | i18n | 9 / 18 |
| `ui/ribbon_editor.py` | 522 | Personnaliser le ruban : des onglets à soi (« Mon onglet », puis autant qu'on veut), chacun nommé et placé où l'on veut (en premier, en … | i18n, ui.fit | 5 / 8 |
| `ui/rulers.py` | 233 | Règles graduées autour du canevas (en mm, comme TypeEdit). | i18n, ui.theme | 2 / 1 |
| `ui/screw_dialog.py` | 354 | Design STEP : « Vis dans ce trou » — la paroi d'un trou choisie dans la vue 3D d'une pièce STEP, le trou reconnu (`core.screwfit` : … | core.brep, core.progress, core.screwfit, core.stepgen, i18n, io.neostep.step3d, io.step_extract, ui.progress … (+2) | 2 / 1 |
| `ui/script_dialog.py` | 276 | La fenêtre des scripts de forme : la liste, le texte, l'essai et le lancement. | core.geom, core.shapescript, i18n, ui.fit | 3 / 3 |
| `ui/selfilter_dialog.py` | 94 | Fenêtre du filtre de sélection (F9, comme TypeEdit) : un bouton par nature d'objet ; tant qu'elle est ouverte, seules les natures … | core.selfilter, i18n, ui.fit | 1 / 0 |
| `ui/selmodes_dialog.py` | 60 | Fenêtre des modes de sélection (TypeEdit) : opérateur de sélection et classement de la sélection (ordre du dessin et de l'usinage). | core.selsort, i18n, ui.fit | 1 / 0 |
| `ui/session.py` | 786 | Session silencieuse : à la fermeture (et toutes les quelques minutes), tout l'état de travail est gardé — onglets de dessins, avec leurs … | cam.model, cam.strategies, core.memory, core.netguard, i18n, io.native, io.registry, portable … (+3) | 6 / 17 |
| `ui/shape_search.py` | 1389 | Dessins semblables et dossiers indexés. | core.shape_index, core.shape_learn, i18n, io.registry, ui.columns, ui.filetypes, ui.progress, ui.reveal … (+1) | 2 / 6 |
| `ui/shortcuts.py` | 1033 | Raccourcis clavier : jeu VectorDrive, jeu TypeEdit, réglages personnels. | i18n, plugins, ui.fit | 7 / 94 |
| `ui/sim_dialog.py` | 360 | Simulation d'enlèvement de matière : image ombrée des parcours cochés, volume enlevé, profondeur atteinte, image enregistrable ; la … | cam.model, cam.simulate, cam.travel, i18n, portable, ui.fit, ui.options, ui.progress | 1 / 6 |
| `ui/sketch_editor.py` | 834 | Fenêtre de l'esquisse contrainte (core.sketch) : on dessine, on dit ce qui doit rester vrai, on cote. | core.sketch, i18n, ui.fit | 2 / 2 |
| `ui/skipped_pockets.py` | 713 | Les poches trop petites pour l'outil : avis, mention sur l'opération, surbrillance sur le dessin et fenêtre Précédente / Suivante. | cam.preflight, cam.strategies, core.dims, i18n, ui.cam_panel, ui.pocket_cover | 2 / 1 |
| `ui/snap_window.py` | 129 | Fenêtre des accrochages (F3, comme dans TypeEdit) : non bloquante, elle reste ouverte à côté du dessin. | i18n | 2 / 0 |
| `ui/spell_dialog.py` | 154 | Orthographe : les mots à revoir des textes du dessin, un par un. | core.spell, i18n, ui.fit | 1 / 3 |
| `ui/stamp_dialog.py` | 148 | Réglages d'un tampon : le format du support (tout prêt ou enregistré), le dessin dedans, la découpe. | core.stamp, i18n, ui.fit | 1 / 2 |
| `ui/step_edit_dialog.py` | 371 | Design STEP : les corps d'un fichier STEP (`io.step_extract`) — listés avec leur nombre de faces et montrés dans un aperçu qu'on fait … | core.progress, i18n, io.model3d, io.neostep.step3d, io.step_extract, ui.progress, ui.stepgen_dialog | 5 / 1 |
| `ui/step_pattern_dialog.py` | 133 | Design STEP : « Répéter des corps » — les corps d'un STEP (tous, ou celui des faces choisies dans la vue 3D) copiés en ligne, au pas donné … | core.progress, i18n, io.model3d, io.step_extract, ui.progress, ui.step_edit_dialog | 1 / 1 |
| `ui/step_select.py` | 84 | Design STEP, groupe « Sélection 3D » : les faces choisies dans la vue 3D décrites et mesurées en clair (`core.facesel`). | core.facesel, i18n | 2 / 1 |
| `ui/stepgen_dialog.py` | 515 | Design STEP : générer des pièces STEP en vraies faces (`core.stepgen`) — familles rangées par catégorie (visserie, transmission, brut, … | core.brep, core.solids, core.stepgen, i18n, ui.progress | 5 / 3 |
| `ui/stock2d_dialog.py` | 97 | Fenêtre « Brut du dessin 2D » (`core.stock2d`, réponse 20 du 14/11) : la plaque du dessin ou un contour dessiné, des marges autour, une … | core.stock2d, i18n, ui.fit | 1 / 2 |
| `ui/stock_dialog.py` | 125 | Fenêtre « Brut de la pièce 3D » : bloc, barre ronde, plaque du dessin ou boîte de la pièce agrandie de marges (`core.stock3d`) — l'ébauche … | core.stock3d, i18n, ui.fit | 1 / 1 |
| `ui/superposes_dialog.py` | 164 | Le rapport des contours superposés avant de les retirer. | core.geom, i18n, ui.cam_panel, ui.canvas, ui.okcancel | 1 / 1 |
| `ui/symbols.py` | 2036 | Bibliothèque de symboles (.smb) : dossiers, vignettes, recherche, insertion par double-clic ou glisser-déposer. | core.document, core.fonts, core.geom, core.netguard, core.progress, core.safe_image, core.workers, i18n … (+14) | 14 / 46 |
| `ui/template_edit.py` | 321 | Modifier et dupliquer un modèle d'usinage. | cam.model, cam.templates, i18n, ui.cam_panel, ui.okcancel, ui.templates_panel | 2 / 1 |
| `ui/template_picker.py` | 530 | Les modèles d'un parcours en liste à colonnes. | cam.templates, i18n, portable | 2 / 2 |
| `ui/templates_panel.py` | 1312 | Panneau « Modèles FAO ». | cam.model, cam.templates, cam.ttpl, i18n, ui.cam_palette, ui.cam_panel, ui.columns, ui.flow … (+4) | 4 / 2 |
| `ui/text_columns_dialog.py` | 233 | Assistant Texte en colonnes, réuni en une fenêtre : méthode, position, colonnes, bordures, contenu des cellules. | core.textcolumns, i18n, ui.dialogs, ui.fit | 1 / 2 |
| `ui/text_presets.py` | 484 | Préréglages de texte, comme TypeEdit 13 : la mise en forme complète d'un texte enregistrée sous un nom — police, hauteur, largeur, … | core.text, i18n, ui.dialogs, ui.fit, ui.textbar | 4 / 8 |
| `ui/textbar.py` | 415 | Mise en forme des textes (la barre « Rapido » de TypeEdit) : onglet du ruban qui paraît quand des textes sont sélectionnés, et avec … | core.document, core.text, i18n, ui.dialogs, ui.ribbon, ui.text_presets | 7 / 0 |
| `ui/textflow_dialog.py` | 61 | Texte dans une forme : le texte, la police, la taille ou le remplissage automatique. | core.textflow, i18n, ui.dialogs, ui.fit | 1 / 2 |
| `ui/theme.py` | 146 | Application du thème choisi (`themes.py`) : palette des fenêtres, police, couleurs du plan de travail et des icônes — indépendamment du … | ui.icons, ui.themes | 13 / 12 |
| `ui/theme_editor.py` | 470 | Personnaliser l'interface : choisir un thème sur aperçu, en dupliquer un pour en régler chaque couleur (interface et plan de travail), … | i18n, ui.fit, ui.theme, ui.themes | 2 / 1 |
| `ui/themes.py` | 697 | Thèmes de l'interface : 30 thèmes intégrés (5 clairs, 25 sombres), dont celui de TypeEdit, plus ceux des plugins et ceux de l'utilisateur … | plugins, portable | 12 / 7 |
| `ui/tiles.py` | 420 | Cases d'un formulaire que l'on range à sa guise : chaque section (une QGroupBox) se glisse par son titre vers une autre place ou une autre … | i18n | 1 / 2 |
| `ui/tool_columns.py` | 303 | Colonnes des listes d'outils : « Choisir un outil » et la bibliothèque d'outils montrent les caractéristiques des outils en colonnes, avec … | cam.model, cam.toollib, i18n, ui.tool_filters | 4 / 5 |
| `ui/tool_favorites.py` | 183 | Outils favoris : une étoile devant chaque outil des listes d'outils ; les outils étoilés remontent en tête de liste, dans un groupe « ★ … » | cam.toollib | 3 / 0 |
| `ui/tool_filters.py` | 323 | Filtres des outils (gestionnaire et « Choisir un outil »), tri des listes d'outils par colonne et plein écran de ces fenêtres. | cam.model, cam.post, cam.toollib, cam.toolprefs, i18n, ui.toollib_dialog | 7 / 2 |
| `ui/tool_import.py` | 373 | Import d'outils en deux temps : voir d'abord, puis importer ce qu'on a choisi, là où on le range. | cam.model, cam.tauprocess, cam.tauretour, cam.toollib, i18n, ui.fit, ui.toollib_dialog, ui.tree_memory | 1 / 3 |
| `ui/tool_picker.py` | 972 | Choix de l'outil d'une opération par dossiers. | cam.model, cam.ncread, cam.toollib, cam.toolprefs, i18n, plugins, ui.tool_columns, ui.tool_favorites … (+5) | 4 / 16 |
| `ui/tool_sheet.py` | 391 | Fiche d'un outil, colonne de droite de « Choisir un outil » : silhouette, dessins DXF et STEP de l'outil (ouvrir dans un onglet, poser au … | cam.model, cam.toollib, i18n, ui.laser_couple, ui.tool_columns, ui.tool_favorites, ui.toollib_dialog | 2 / 6 |
| `ui/toollib_dialog.py` | 2235 | Gestionnaire d'outils : bibliothèque (tools.json), fiche de l'outil (réglages, cotes du fabricant, catalogue), silhouette, dessins DXF / … | cam.catalogs, cam.model, cam.tauprocess, cam.tauretour, cam.tooldraw, cam.toollib, cam.toolprofile, i18n … (+12) | 5 / 31 |
| `ui/toolprefs_dialog.py` | 231 | Outils proposés par opération : pour chaque stratégie, les natures, dossiers ou outils précis à proposer, dans l'ordre ; seulement eux ou … | cam.model, cam.toollib, cam.toolprefs, i18n, ui.fit, ui.tool_picker | 3 / 2 |
| `ui/tools.py` | 5921 | Outils interactifs du plan de travail (création et Mode Point). | cam.strategies, core.cadtools, core.corners, core.curvefit, core.dims, core.document, core.doubleline, core.fitcurve … (+22) | 10 / 33 |
| `ui/tree_memory.py` | 134 | L'affichage d'un arbre d'outils, retenu : dossiers ouverts ou fermés, ligne choisie, ligne du haut de la vue. |  | 6 / 4 |
| `ui/typeedit_layout.py` | 262 | Disposition du ruban de TypeEdit 13, lue dans le TypeEdit installé sur le poste (script de ruban `res/RIBBON/ScriptRibbonUI_TE.txt` et … | ui.themes | 1 / 15 |
| `ui/u01_dialog.py` | 402 | Électroérosion à fil : les réglages du programme U01 du dessin. | cam.fanuc_u01, cam.model, cam.post.robocut_u01, i18n, plugins | 2 / 3 |
| `ui/variables_dialog.py` | 237 | Fenêtre des variables (comme TypeEdit : Saisie de variables) : une colonne par variable, une ligne par état ; ajouter, renommer, … | core.variables, i18n, ui.fit, ui.variables_import | 1 / 2 |
| `ui/variables_import.py` | 121 | Importer un fichier de variables : réglages de l'extraction, avec l'aperçu de ce qu'elle donne. | core.variables, i18n | 1 / 1 |
| `ui/vdconvert_window.py` | 210 | La fenêtre de VD-convert (voir `vectordrive.vdconvert`) : l'état du menu de l'explorateur et les autres versions trouvées, Installer (ou … | i18n, shellmenu, vdconvert | 0 / 1 |
| `ui/view3d.py` | 4883 | Plan de travail en mode 3D : le modèle 3D du fichier ouvert (STEP, STL, 3D XML : toute la pièce ou tout l'assemblage, faces, arêtes, … | cam.auto3d, cam.mill3d, cam.model, cam.ncread, cam.reassemble, cam.relief, cam.simulate, cam.timing … (+37) | 4 / 45 |
| `ui/view3d_tab.py` | 515 | Onglet de ruban « Vue 3D ». | i18n, ui.flow, ui.icons, ui.view3d | 4 / 0 |
| `ui/welcome.py` | 314 | Accueil du premier lancement, apporté par un plugin : un point d'extension neutre. | i18n, journal, plugins, ui.options, ui.shortcuts, ui.themes | 1 / 1 |
| `ui/wheelguard.py` | 43 | La molette ne change pas une liste déroulante au simple survol. |  | 1 / 3 |
| `ui/winborder.py` | 76 | Windows : un liseré d'un pixel autour d'une fenêtre sans cadre qui couvre tout l'écran. |  | 1 / 1 |
| `ui/wire_edm_dialog.py` | 119 | Électroérosion à fil : la fenêtre des chutes à risque, après le calcul. | cam.wire_edm, i18n | 1 / 0 |
| `ui/words.py` | 72 | Mots de l'écran, entiers ou abrégés (F10), une seule table. | i18n | 1 / 1 |
| `ui/workdirs.py` | 259 | Dossiers de travail. | core.netguard, ui.options, ui.pathmemory | 6 / 2 |
| `ui/workspace_dialog.py` | 459 | Fenêtre « Espace de travail » : la table de la machine et le matériel de serrage — étaux, mandrins, brides, cales, blocs, modèles STEP / … | cam.auto3d, core.workspace, i18n, ui.fit | 1 / 4 |
| `ui/write_window.py` | 1157 | La fenêtre d'écriture des programmes machine : une seule, à la taille de la fenêtre principale. | cam.external, cam.post, cam.preflight, cam.timing, core.netguard, core.progress, i18n, ui.okcancel … (+4) | 4 / 1 |
| `ui/trochoidal_form.py` | 660 | Le formulaire de l'usinage trochoïdal : l'essentiel, le reste replié, la boucle dessinée, engagement, débit, temps, curseur d'agressivité. | cam.trochoidal, i18n, ui.trochoidal_guide | 1 / 1 |
| `ui/trochoidal_notches.py` | 236 | Le tableau des crans d'agressivité de l'usinage trochoïdal, par matière. | cam.trochoidal, i18n, ui.fit | 1 / 1 |
| `ui/trochoidal_guide.py` | 490 | Le tutoriel de l'usinage trochoïdal (F1 et fenêtre), ses dessins, son exemple (`ressources/exemples/trochoidal.vdz`). | cam.strategies, i18n, io.native, ui.trochoidal_form | 3 / 1 |
| `ui/zpass.py` | 250 | La passe en Z d'une gravure, mise en valeur à côté de sa profondeur (demande du 19/12 : « Passe en Z de la gravure mis en valeur plus haut … »). | cam.model, cam.strategies, core.document, core.geom, i18n, ui.theme, ui.themes | 1 / 1 |

### `vectordrive/ui/mainwin/` — 37 modules, 26537 lignes

| Module | Lignes | Rôle | Dépend de | Importé par (modules / essais) |
|---|---:|---|---|---:|
| `ui/mainwin/__init__.py` | 115 | Méthodes de la fenêtre principale (`ui/main_window.MainWindow`) rangées par sujet : une classe mixin par module, `MainWindow` hérite de … | ui.mainwin.actions, ui.mainwin.arrange, ui.mainwin.build, ui.mainwin.cad, ui.mainwin.cam, ui.mainwin.cleanup, ui.mainwin.clipboard, ui.mainwin.commands … (+27) | 10 / 7 |
| `ui/mainwin/_shared.py` | 323 | Fenêtre principale : classes et fonctions d'aide de `ui/main_window.py` dont se servent aussi les modules de `mainwin` (texte inchangé ; … | core.document, core.geom, core.variables, i18n, io.colors, ui.fit | 8 / 0 |
| `ui/mainwin/actions.py` | 1620 | Fenêtre principale : construction des actions (toutes les commandes de la fenêtre). | cam.machines, core.galbe, i18n, plugins, ui.cam_panel, ui.mainwin._shared, ui.options | 1 / 0 |
| `ui/mainwin/arrange.py` | 678 | Fenêtre principale : affichage, origine, bascules, couleurs, miroir, cadre englobant, palettes, aligner. | cam.wrap, core.cleanup, core.document, core.forms, core.geom, i18n, ui.canvas, ui.color_picker … (+3) | 1 / 0 |
| `ui/mainwin/bat.py` | 345 | Fenêtre principale : le BAT ouvert dans son onglet, les autres restant libres ; son dessin protégé, sa suite par rappel, sa fermeture demandée. | i18n, ui.progress | 1 / 1 |
| `ui/mainwin/build.py` | 680 | Fenêtre principale : construction du ruban, des panneaux ancrés et de la barre d’état ; colonnes. | cam.machines, core.galbe, core.snap, i18n, ui.cam_panel, ui.doctabs, ui.icons, ui.options … (+2) | 1 / 0 |
| `ui/mainwin/cad.py` | 343 | Fenêtre principale : commandes CAO : attaques, déformation, export STL, gribouillage, points, centre de masse. | cam.strategies, core.cadtools, core.distort, core.document, core.forms, core.galbe, core.geom, core.scribble … (+6) | 1 / 0 |
| `ui/mainwin/cam.py` | 652 | Fenêtre principale : FAO : fenêtre Programme, machines, panneaux des plugins, programmes CN, reprise, feuille de réglage. | cam.machines, cam.model, cam.ncread, cam.post, cam.setupsheet, cam.strategies, cam.timing, cam.typeedit … (+10) | 1 / 0 |
| `ui/mainwin/cleanup.py` | 846 | Fenêtre principale : couteau, flèches, graduations, nettoyage, arcs, lissage, emporte-pièce. | core.biarc, core.curvefit, core.dims, core.document, core.fitcurve, core.fitshape, core.forms, core.geom … (+15) | 1 / 0 |
| `ui/mainwin/clipboard.py` | 408 | Fenêtre principale : presse-papiers, supprimer, grouper, zoom, alignement sur la plaque. | core.document, core.geom, i18n, io.registry, io.svg, io.te_clip, io.vnd, ui.canvas … (+2) | 1 / 0 |
| `ui/mainwin/commands.py` | 601 | Fenêtre principale : commandes : lancement et suivi, raccourcis, mode simple ou expert, assistant IA et agent. | agent.ai_buttons, agent.server, i18n, plugins, ui.agent_dialog, ui.agent_lock, ui.assistant_panel, ui.freeze_probe … (+6) | 1 / 0 |
| `ui/mainwin/contours.py` | 1247 | Fenêtre principale : opérations sur les contours : construire, booléens, décaler, intersections, traits, nœuds, découpe. | core.blend, core.cleanup, core.clip, core.combine, core.curvefit, core.document, core.fitcurve, core.geom … (+20) | 1 / 0 |
| `ui/mainwin/dims.py` | 444 | Fenêtre principale : cotes. | core.dims, core.document, core.gdt, core.geom, core.holes, core.purge, i18n, ui.canvas … (+1) | 1 / 0 |
| `ui/mainwin/editing.py` | 889 | Fenêtre principale : déplacer, dupliquer, sélectionner, outils de dessin, transformer. | core.document, core.duplicate, core.forms, core.geom, core.morph, core.pathops, core.selsort, core.trim … (+10) | 1 / 0 |
| `ui/mainwin/effects.py` | 631 | Fenêtre principale : objets paramétrés : cadrans, hachures, tampons, enveloppes, courbures, ombres, trous. | core.coons, core.dial, core.document, core.envelope, core.galbe, core.hatch, core.hatch_patterns, core.holes … (+7) | 1 / 0 |
| `ui/mainwin/export.py` | 924 | Fenêtre principale : enregistrer, exporter, BAT, mails, imprimer, brut, logos. | cam.fixture, core.brut, core.check, core.document, core.geom, core.netguard, i18n, io.companion … (+23) | 1 / 3 |
| `ui/mainwin/files.py` | 1292 | Fenêtre principale : ouvrir, récents, polices manquantes, enregistrement automatique, import, session. | cam.fixture, core.chain, core.document, core.fonts, core.memory, core.missing_fonts, core.netguard, core.placement3d … (+27) | 2 / 4 |
| `ui/mainwin/forms.py` | 581 | Fenêtre principale : formes paramétrées, F2, réglages des outils. | core.document, core.forms, core.geom, core.text, i18n, ui.canvas, ui.dialogs, ui.form_dialog … (+1) | 1 / 0 |
| `ui/mainwin/images.py` | 165 | Fenêtre principale : images du dessin : sous les contours, comparer en filaire, verrou, calage. | core.underlay, i18n, ui.image_window | 1 / 0 |
| `ui/mainwin/layers.py` | 316 | Fenêtre principale : plans de travail, règles, liste et onglets des calques. | i18n, ui.layers, ui.rulers | 1 / 0 |
| `ui/mainwin/library.py` | 314 | Fenêtre principale : bibliothèque de symboles. | core.document, core.geom, i18n, io.smb, ui.canvas, ui.export_dialog, ui.mail_import, ui.options … (+3) | 1 / 0 |
| `ui/mainwin/mode3d.py` | 859 | Fenêtre principale : 3D : panneau 3D, pièce STEP, FAO 3D, passage 2D / 3D. | cam.mill3d, core.facesel, core.geom, core.placement3d, core.progress, core.surface2d, i18n, io.mesh3d … (+19) | 1 / 0 |
| `ui/mainwin/nesting.py` | 592 | Fenêtre principale : copies multiples, remplissage de la plaque, marqueterie, imbrication, chutes. | cam.inlay, cam.model, core.document, core.geom, core.hatch, core.marquetry, core.multicopy, core.nest_report … (+14) | 1 / 0 |
| `ui/mainwin/plate.py` | 660 | Fenêtre principale : plaques codées, codes-barres, doublons, chaînage, plaque et pièce 3D qui la suit. | core.chain, core.cleanup, core.codeplate, core.codes, core.document, core.geom, core.placement3d, core.platetext … (+11) | 1 / 1 |
| `ui/mainwin/relief.py` | 1140 | Fenêtre principale : TypeArt et reliefs, galbe, sculpture. | cam.advanced, cam.model, cam.simulate, cam.strategies, cam.toollib, cam.toolprefs, core.document, core.forms … (+17) | 1 / 0 |
| `ui/mainwin/ribbon_custom.py` | 1384 | Fenêtre principale : onglets à soi, boutons du ruban, dispositions TypeEdit, favoris. | i18n, ui.fav_bar, ui.fav_dialog, ui.fav_search, ui.icons, ui.modes, ui.options, ui.ribbon … (+5) | 1 / 0 |
| `ui/mainwin/scripts.py` | 458 | Fenêtre principale : scripts, esquisses, polices dessinées, repères de coupe, image, souris. | core.cropmarks, core.document, core.fonts, core.geom, core.safe_image, core.shapescript, core.sketch, core.svgfonts … (+8) | 1 / 0 |
| `ui/mainwin/settings.py` | 437 | Fenêtre principale : modèles, traitements par lot, paramètres et réglages exportés, options (F10). | cam.simulate, cam.toollib, core.fonts, core.netguard, core.surface2d, core.workers, gpu, i18n … (+16) | 1 / 0 |
| `ui/mainwin/shapes.py` | 1040 | Fenêtre principale : motifs, tangentes, combiner, répartir, tracé d’image, figer, comparer, isoler. | core.biarc, core.braille, core.combine, core.compare, core.cutpatterns, core.document, core.equation, core.geom … (+20) | 1 / 0 |
| `ui/mainwin/snap.py` | 402 | Fenêtre principale : pas des flèches, guides, accrochage. | core.geom, core.guides, core.snap, i18n, ui.dialogs, ui.dline_dialog, ui.guides_dialog, ui.options … (+2) | 1 / 0 |
| `ui/mainwin/solids.py` | 759 | Fenêtre principale : volumes : primitives, transformations, coupes, analyses. | core.document, core.galbe, core.geom, core.solids, i18n, io.mesh3d, ui.canvas, ui.progress | 1 / 0 |
| `ui/mainwin/solids_features.py` | 994 | Fenêtre principale : volumes : coques, arêtes et faces, filetages, plasturgie, tôlerie, extrusions. | cam.strategies, core.document, core.draft3d, core.edge_blend, core.face_delete, core.face_move, core.geom, core.history3d … (+7) | 1 / 0 |
| `ui/mainwin/status.py` | 666 | Fenêtre principale : barre d’état, sélection, mise en forme des textes, propriétés, liens, temps de travail. | core.document, core.linked, core.snap, core.text, i18n, ui.cam_panel, ui.canvas, ui.fit … (+4) | 1 / 0 |
| `ui/mainwin/tabs.py` | 772 | Fenêtre principale : onglets de documents : nouveau, fermer, rouvrir, épingler, renommer. | core.document, core.memory, core.netguard, i18n, io.model3d, io.native, io.registry, ui.closed_store … (+7) | 1 / 0 |
| `ui/mainwin/text.py` | 796 | Fenêtre principale : textes : variables, arcs, styles, espacement, casse, orthographe, rechercher et remplacer. | core.document, core.geom, core.spell, core.text, core.textmerge, core.textops, core.variables, i18n … (+8) | 1 / 0 |
| `ui/mainwin/text_layout.py` | 920 | Fenêtre principale : saisie de texte, texte sur courbe et sur arc, texte dans une forme, colonnes, tableaux. | core.document, core.fonts, core.geom, core.hatch, core.liquify, core.text, core.textcolumns, core.textflow … (+12) | 1 / 0 |
| `ui/mainwin/undo.py` | 520 | Fenêtre principale : annuler et refaire, historique des volumes. | core.document, core.history3d, core.linked, core.sketch, core.solids, i18n, io.native, ui.history3d_dialog … (+3) | 1 / 0 |
| `ui/mainwin/update.py` | 871 | Fenêtre principale : aide, nouveautés, À propos, mises à jour de l’application. | app_update, app_update_web, core.netguard, i18n, plugins, portable, ui.app_update_dialog, ui.assistant_panel … (+9) | 1 / 0 |
| `ui/mainwin/window.py` | 363 | Fenêtre principale : fenêtre : thème, plein écran, géométrie retenue. | i18n, ui.assistant_buttons, ui.icons, ui.options, ui.ribbon, ui.rulers, ui.theme, ui.theme_editor … (+2) | 1 / 0 |

<!-- carte:fin -->
