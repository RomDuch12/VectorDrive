"""Plugins : ce qui est propre à un atelier vit hors du cœur.

Voir `docs/ARCHITECTURE.md`. Un plugin est un paquet Python qui expose
`PLUGIN` (métadonnées) et `register(api)` ; `api` est une `Api`, la seule
porte d'entrée vers le cœur. Ce qu'il apporte est rangé dans `REGISTRY`,
que le cœur consulte (raccourcis, actions, post-processeurs, stratégies…).

Recherche (`load`) : dossiers `plugins/` à côté de l'application et dans
les données de l'utilisateur, puis `VECTORDRIVE_PLUGINS` (chemins séparés
par `;`). `VECTORDRIVE_NO_PLUGINS=1` désactive tout. Un plugin en erreur
est noté (`PluginInfo.error`) et n'empêche jamais le démarrage.

Manifeste (demande du 05/12, plugins interconnectés) : `requiert` (version
minimale du cœur, refusé sinon), `depend` (plugins chargés avant lui ; l'un
absent, désactivé ou en erreur : il n'est pas chargé, et c'est dit).
`Api.provide` / `Api.require` : un point d'extension d'un plugin à un autre,
sans import direct. Un plugin décoché dans F10 › Plugins (réglage
`plugins/desactives`) n'est pas même importé.

Ajout (`install`, Options › Plugins › « Ajouter un plugin… ») : l'archive
.zip d'un plugin — ses paquets à la racine, les bibliothèques Python qu'il
apporte dans `_lib/` — est décompressée dans le dossier des plugins de
l'utilisateur (`user_dir`) ; le plugin est chargé au démarrage suivant.
Le dossier `_lib` d'un dossier de plugins (ou d'une archive qui y est
rangée) est ajouté à la fin de `sys.path` avant le chargement.

Fabrication (`build_archive`, `outils/plugin_zip.py`) : l'archive ajoutable
d'un plugin, son paquet et ses bibliothèques Python pures.
"""
from __future__ import annotations

import importlib
import os
import pathlib
import sys
import traceback
from dataclasses import dataclass, field
from typing import Callable

#: version de l'API ; un plugin qui en demande une autre n'est pas chargé
API_VERSION = 1
#: version des réglages de plugin (`Api.add_options_page`) ; une carte qui en demande une plus récente n'est pas montrée
#: (c'est dit à sa place), le plugin reste chargé
OPTIONS_VERSION = 1
ENV_PATHS = 'VECTORDRIVE_PLUGINS'
ENV_OFF = 'VECTORDRIVE_NO_PLUGINS'
#: réglage des plugins décochés dans F10 › Plugins : noms de module séparés par `;` (ni importés ni chargés)
OFF_KEY = 'plugins/desactives'
#: ce qu'a lu le premier `load` d'un processus (« pid|a;b »), repris par ses processus de calcul (`_off_for_load`)
ENV_OFF_SEEN = 'VECTORDRIVE_PLUGINS_OFF_SEEN'
_MISSING = object()                                # `Api.require` sans valeur de repli


@dataclass
class PluginInfo:
    module: str
    name: str = ''
    version: str = ''
    licence: str = ''
    description: str = ''
    path: str = ''
    error: str = ''
    disabled: bool = False                          # décoché dans F10 › Plugins (`OFF_KEY`) : ni importé ni chargé
    depends: tuple = ()                             # modules du manifeste `depend`, chargés avant lui

    @property
    def ok(self) -> bool:
        return not self.error and not self.disabled


@dataclass
class ActionSpec:
    key: str
    label: str
    slot: Callable                  # slot(window)
    tab: str = ''                   # onglet du ruban (créé au besoin) ; vide = aucun
    group: str = ''
    icon: str = ''
    tip: str = ''
    shortcut: str = ''
    big: bool = True
    plugin: str = ''
    after: str = ''                 # clé d'une action du ruban : le bouton se place juste après
    posts: tuple = ()               # machines (clés de post-processeur ou de machine) où l'action se montre ; vide : toujours


@dataclass
class PanelSpec:
    """Panneau ancré apporté par un plugin, montré seulement pour certaines
    machines (clés de post-processeur ; vide : toujours)."""
    key: str
    title: str
    factory: Callable               # factory(window) → QWidget
    posts: tuple = ()
    area: str = 'droite'            # 'droite' ou 'gauche'
    plugin: str = ''
    short: str = ''                 # libellé court, pour l'onglet du panneau (vide : le début du titre)
    host: str = ''                  # 'programme' : une partie repliable de l'onglet Programme, pas un panneau à part


@dataclass
class MachineSpec:
    """Machine de la FAO déclarée par un plugin (voir `cam.machines`) : une fraiseuse ou un laser, les clés de
    post-processeur qui la pilotent (motifs à la fnmatch, de la meilleure à la moins bonne) et celles qui font
    double emploi."""
    key: str
    label: str
    kind: str = 'fraiseuse'         # 'fraiseuse' ou 'laser'
    posts: tuple = ()
    doubles: tuple = ()
    tip: str = ''
    plugin: str = ''


@dataclass
class FormatSpec:
    """Format de fichier apporté par un plugin (programme machine…)."""
    key: str
    label: str
    extensions: tuple
    read: Callable | None = None            # read(chemin) → Document
    write: Callable | None = None           # write(Document, chemin)
    export: Callable | None = None          # export(fenêtre, chemin) : réglages demandés puis écriture
    machine: bool = False                   # programme machine : le dessin est vérifié avant l'écriture
    plugin: str = ''
    adopt: Callable | None = None           # adopt(dessin, lu) → ce qui est dit (`Api.add_format`)


@dataclass
class WelcomeSpec:
    """Accueil du premier lancement apporté par un plugin (`ui.welcome`, demande du 07/12) : `show(window)` montre
    sa fenêtre et rend « fait », « plus_tard » ou « jamais » ; `version` montée : proposé de nouveau."""
    key: str
    label: str
    show: Callable                  # show(window) → 'fait' | 'plus_tard' | 'jamais'
    version: int = 1
    plugin: str = ''


@dataclass
class CamSettingSpec:
    """Réglage FAO d'un plugin : un bouton de la fenêtre « Réglages FAO » (bouton « Réglage… » du panneau FAO)."""
    key: str
    label: str
    slot: Callable                  # slot(window)
    family: str = ''                # clé ou titre d'une famille de la fenêtre ; inconnu : une famille à lui
    icon: str = ''                  # nom d'une icône du cœur (`vectordrive.ui.icons`) ; vide : celle des options
    tip: str = ''
    posts: tuple = ()               # machines où le bouton se montre ; vide : toujours
    plugin: str = ''


@dataclass
class OptionsPageSpec:
    """Une carte de réglages dans l'onglet du plugin (F10, demande du 15/12) : voir `Api.add_options_page`."""
    title: str
    options: tuple = ()             # dict aux noms des champs de `ui.options.Opt`, ou `Opt`
    build: Callable | None = None   # build(window, settings) → QWidget
    icon: str = ''
    tip: str = ''
    changed: Callable | None = None     # changed(window, {clé: valeur}) après OK
    version: int = 1
    module: str = ''


@dataclass
class Registry:
    """Contributions des plugins chargés."""
    plugins: list = field(default_factory=list)
    shortcut_schemes: dict = field(default_factory=dict)     # clé → (libellé, [(commande TypeEdit, touches)])
    default_scheme: str = ''
    cam_favorites: list = field(default_factory=list)       # clés d'actions de la palette FAO
    font_dirs: list = field(default_factory=list)
    font_formats: list = field(default_factory=list)         # (libellé, extensions) des formats de polices
    symbol_roots: list = field(default_factory=list)
    actions: list = field(default_factory=list)              # ActionSpec
    posts: dict = field(default_factory=dict)                # clé → (libellé, fonction d'écriture)
    #: fournisseurs de post-processeurs tirés de fichiers machine : posts(dossier) → {clé: libellé},
    #: resolve(clé) → (clé du post-processeur, fiche machine) ou None
    post_providers: list = field(default_factory=list)
    formats: list = field(default_factory=list)              # FormatSpec
    strategies: dict = field(default_factory=dict)           # nature → (libellé, fonction)
    cam_presets: dict = field(default_factory=dict)          # clé → (libellé, nature, réglages, nature d'outil)
    tool_libraries: dict = field(default_factory=dict)       # nom → fonction() → [CamTool]
    templates: dict = field(default_factory=dict)            # genre → {nom: données}
    vnd_template: str = ''
    translations: dict = field(default_factory=dict)         # langue → {français: traduction}
    autotests: list = field(default_factory=list)            # (nom, fonction)
    about: list = field(default_factory=list)
    update_manifest: str = ''                                # nom du manifeste de mise à jour
    window_hooks: list = field(default_factory=list)         # fonction(window), une fois la fenêtre bâtie
    defaults: dict = field(default_factory=dict)             # « famille » → {réglage: valeur}
    themes: list = field(default_factory=list)               # thèmes de l'interface (dict JSON)
    bat_prices: list = field(default_factory=list)           # fonction(objets) → prix écrit (BAT), ou None
    #: page des prix du BAT (question 29) : fonction(dessin, gravures, réglage du BAT) → (titre, [lignes]) ou None
    bat_pages: list = field(default_factory=list)
    #: devis pour sa page PDF et la page 2 du BAT (28/11) : fonction(dessin, gravures, réglage du BAT) → dict ou None
    quotes: list = field(default_factory=list)
    #: sondes de ces devis : {fonction : ready() → vrai si un devis est réglé}, sans le calculer
    quote_ready: dict = field(default_factory=dict)
    #: leurs fenêtres, ouvertes depuis le BAT (23/12) : fonction(fenêtre principale, fenêtre du BAT, gravures,
    #: exec_dialog)
    quote_windows: list = field(default_factory=list)
    #: page 2 du BAT donnée par un plugin (16/12) : fonction(dessin, gravures, réglage du BAT, devis) → page ou None
    quote_pages: list = field(default_factory=list)
    #: {fonction de `quote_pages` : 'name', 'chosen', 'choose', 'layout', 'prepare', 'note'}
    quote_page_choices: dict = field(default_factory=dict)
    #: sections de la boîte noire du devis (08/12) : {nom : (libellé, valeur(réglages) → réglages actuels)}
    blackbox_sections: dict = field(default_factory=dict)
    #: champs de ces sections (09/12) : {nom : [(clé, libellé, état d'office)]} — masqué, affiché figé, technicien
    blackbox_fields: dict = field(default_factory=dict)
    #: noms des réglages du devis : fonction(clé, chemin) → nom, ou None (19/12)
    quote_labels: list = field(default_factory=list)
    #: réglages d'affichage du devis, retenus d'un BAT à l'autre : clé → champs, ou None (19/12)
    quote_options: dict = field(default_factory=dict)
    nc_readers: list = field(default_factory=list)           # (libellé, extensions, lecture, reconnaissance)
    #: catalogues d'opérations machine : (libellé, fonction() → [cam.catalog.Entry ou dict])
    instruction_catalogs: list = field(default_factory=list)
    cam_settings: list = field(default_factory=list)         # CamSettingSpec : fenêtre « Réglages FAO »
    panels: list = field(default_factory=list)               # PanelSpec
    post_hooks: list = field(default_factory=list)           # fonction(window, clé de la machine) : machine changée
    #: export propre à une machine : clé de post → fonction(panneau FAO, parcours, réglage) → vrai si fait
    post_exports: dict = field(default_factory=dict)
    machines: list = field(default_factory=list)             # MachineSpec : fraiseuses et lasers du ruban FAO
    #: opérations d'un plugin dans la liste des opérations FAO : clé → fournisseur (`cam.external`)
    op_providers: dict = field(default_factory=dict)
    #: données emportées dans la configuration (.vdparam) : (clé `plugin:<clé>`, libellé, files, module du plugin)
    config_data: list = field(default_factory=list)
    #: accueils du premier lancement (`ui.welcome`) : WelcomeSpec, dans l'ordre de chargement
    welcomes: list = field(default_factory=list)
    #: réglages des plugins dans F10, une carte chacun (OptionsPageSpec), dans l'ordre de déclaration
    options_pages: list = field(default_factory=list)
    #: points d'extension entre plugins (`Api.provide`) : nom → (objet, module du plugin qui l'offre)
    provided: dict = field(default_factory=dict)


REGISTRY = Registry()
_loaded = False


class Api:
    """Ce qu'un plugin peut faire. Toutes les méthodes sont sans effet sur
    les fichiers : elles déclarent des contributions."""

    version = API_VERSION
    options_version = OPTIONS_VERSION                   # réglages de plugin ; absent : pas d'`add_options_page`

    def __init__(self, registry: Registry, info: PluginInfo):
        self._r = registry
        self.info = info

    # --- interface ------------------------------------------------------------------
    def add_shortcut_scheme(self, key: str, label: str, entries: list | str, default: bool = False) -> None:
        """Jeu de raccourcis : accélérateurs au format TypeEdit (commande, « Ctrl+R ») ; ou la clé d'un jeu intégré
        du cœur (`ui.shortcuts.BUILTIN`, « typeedit_classique ») : un alias, mêmes touches (05/12)."""
        if isinstance(entries, str):
            from .ui.shortcuts import BUILTIN
            if entries not in BUILTIN:
                raise ValueError(f'jeu de raccourcis intégré inconnu : {entries!r} ({", ".join(BUILTIN)})')
            entries = BUILTIN[entries]
        self._r.shortcut_schemes[key] = (label, [tuple(e) for e in entries])
        if default:
            self._r.default_scheme = key

    def link_typeedit_command(self, command: str, action_key: str) -> None:
        """Commande TypeEdit (« ID_FILE_COST »…) reliée à une action du plugin :
        son bouton dans la disposition TypeEdit et son raccourci TeTurboKey.
        Une commande déjà reliée par VectorDrive le reste."""
        from .ui.shortcuts import TE_ACTIONS
        TE_ACTIONS.setdefault(command, action_key)

    def set_cam_favorites(self, keys: list[str]) -> None:
        """Commandes en tête de la palette FAO quand TypeEdit n'est pas sur le poste."""
        self._r.cam_favorites = list(keys)

    def add_font_dir(self, path) -> None:
        self._r.font_dirs.append(pathlib.Path(path))
        from .core import fonts
        fonts.add_dirs([path])

    def add_font_format(self, label: str, extensions, *, font_name: Callable, glyph: Callable, metrics: Callable,
                        kerning: Callable | None = None, characters: Callable | None = None,
                        clear: Callable | None = None, dirs=(), clonable: bool = False,
                        filter_label: str = '') -> None:
        """Un format de polices propriétaire, lu sur le poste (jamais redistribué) : `extensions` ('.xyz', …) ;
        `label` : l'infobulle de ses polices dans les listes ; `filter_label` : le libellé court (« TypeEdit ») de
        leur filtre et de leur section dans la liste des polices — les formats d'un même libellé se partagent le
        filtre ; sans lui, elles vont avec « Plugins » ; `font_name(chemin)` → nom ou None ;
        `glyph(chemin, caractère)` → (Path, avance) ; `metrics(chemin)` → {'upem', 'ascent', 'descent', 'cap'} ;
        `kerning(chemin, gauche, droite)` ; `characters(chemin)` → codes ; `clear()` : oublier ce qui est lu ;
        `dirs` : ses dossiers ; `clonable` : l'éditeur de polices peut partir de ses polices."""
        from .core import fontformats
        exts = tuple(str(e).lower() for e in extensions)
        self._r.font_formats.append((label, exts))
        fontformats.register(fontformats.FontFormat(
            label=label, extensions=exts, font_name=font_name, glyph=glyph, metrics=metrics, kerning=kerning,
            characters=characters, clear=clear, dirs=tuple(pathlib.Path(d) for d in dirs), clonable=clonable,
            reader=f'{self.info.module} {self.info.version}', filter_label=str(filter_label or '').strip()))

    def add_symbol_root(self, path) -> None:
        self._r.symbol_roots.append(pathlib.Path(path))

    def add_action(self, key: str, label: str, slot: Callable, *, tab: str = '', group: str = '',
                   icon: str = '', tip: str = '', shortcut: str = '', big: bool = True, after: str = '',
                   posts=()) -> None:
        """Commande de la fenêtre (`slot(window)`), dans le ruban si `tab` ;
        `after` : clé d'une action déjà dans le ruban (ex. 'proof', le BAT) —
        le bouton se met juste après elle, dans son groupe (sinon dans
        `tab` / `group`) ; `posts` : montrée seulement quand la machine du
        dessin est l'une de celles-ci (clés de post-processeur)."""
        self._r.actions.append(ActionSpec(key, label, slot, tab, group, icon, tip, shortcut, big,
                                          self.info.name, after, tuple(posts or ())))

    def add_panel(self, key: str, title: str, factory: Callable, *, posts=(), area: str = 'droite',
                  short: str = '', host: str = '') -> None:
        """Panneau ancré (`factory(window)` → QWidget), montré seulement pour
        les machines `posts` (vide : toujours) — les fonctions d'une machine
        qui apparaissent quand on la choisit. `short` : son libellé court, écrit
        sur son onglet quand il partage une colonne (sinon : le début du titre).
        `host` 'programme' : pas de panneau à part, une partie repliable de
        l'onglet Programme (au-dessus du texte du programme), montrée pour ses
        machines seulement (atelier SimPL, 17/11)."""
        self._r.panels.append(PanelSpec(key, title, factory, tuple(posts or ()), area, self.info.name,
                                        str(short or ''), str(host or '')))

    def add_machine(self, key: str, label: str, *, kind: str = 'fraiseuse', posts=(), doubles=(),
                    tip: str = '') -> None:
        """Machine du ruban FAO : `kind` 'fraiseuse' (rubans FAO 2D et 3D) ou 'laser' (ruban FAO laser) ; `posts`,
        les clés de post-processeur qui la pilotent, de la meilleure à la moins bonne (motifs à la fnmatch :
        « mah:*/Haas/* ») ; `doubles`, celles qui font double emploi et ne sont plus proposées. Sans `posts`
        disponible, la machine est montrée « à configurer ». Les actions et panneaux déclarés avec
        `posts=(clé de la machine,)` ne se montrent que pour elle."""
        self._r.machines = [m for m in self._r.machines if m.key != key]
        self._r.machines.append(MachineSpec(key, label, kind if kind in ('fraiseuse', 'laser') else 'fraiseuse',
                                            tuple(posts or ()), tuple(doubles or ()), tip, self.info.name))

    def on_post_changed(self, fn: Callable) -> None:
        """`fn(window, clé)` quand la machine du dessin change (choix dans les
        Options, autre dessin, modèle d'usinage) ; la clé est celle du
        post-processeur (une fiche machine : celui qu'elle désigne)."""
        self._r.post_hooks.append(fn)

    def add_post_export(self, key: str, fn: Callable) -> None:
        """Export propre à une machine : « Post-traitement » appelle
        `fn(panneau FAO, parcours, réglage)` au lieu de la boîte « Enregistrer »
        ordinaire (nom du travail, dossier, quantité…) ; elle rend vrai si elle
        a écrit (ou annulé), faux pour laisser faire l'export ordinaire."""
        self._r.post_exports[key] = fn

    def on_window(self, fn: Callable) -> None:
        """`fn(window)` une fois la fenêtre principale construite."""
        self._r.window_hooks.append(fn)

    def add_welcome(self, key: str, label: str, show: Callable, *, version: int = 1) -> None:
        """Accueil du premier lancement (`ui.welcome`, demande du 07/12) : `show(window)` montre la fenêtre du plugin
        et rend « fait », « plus_tard » ou « jamais ». Le cœur choisit le moment (fenêtre principale montrée, un seul
        accueil par lancement, jamais sans écran), retient la réponse dans le profil (« Plus tard » : reproposé une
        fois) et met « Relancer l’accueil » dans F10 › Général. `version` : à monter quand l'accueil pose de
        nouvelles questions (proposé de nouveau, sauf après « Ne plus demander »). Même clé : remplacé."""
        k = str(key)
        self._r.welcomes[:] = [w for w in self._r.welcomes if w.key != k]
        self._r.welcomes.append(WelcomeSpec(k, str(label), show, max(1, int(version)), self.info.module))

    def add_options_page(self, title: str, options=(), *, build: Callable | None = None, icon: str = '',
                         tip: str = '', changed: Callable | None = None, version: int = OPTIONS_VERSION) -> None:
        """Les réglages du plugin dans F10 (demande du 15/12), dans son onglet : une carte `title` par appel. Deux
        façons, qui se cumulent. `options` : des réglages simples décrits comme ceux du cœur, dans des dict (« key »
        conseillée « <module>/<réglage> », « label », « kind » : bool, int, float, choice, text, folder, folders,
        file, color ou font ; facultatifs « default », « lo », « hi », « suffix », « decimals », « choices »
        ((valeur, libellé)…), « tip », « restart », « extra ») ; F10 en fait les champs, la recherche, Réinitialiser
        et l'écriture à OK, et `vectordrive.ui.options.value(settings, clé)` les lit. `build(window, settings)` : un
        QWidget du plugin, fait quand on ouvre son onglet ; ses méthodes facultatives `apply()` (OK) et
        `restore_defaults()` (Réinitialiser) sont appelées. `changed(window, {clé: valeur})` : après OK, les réglages
        d'`options` qui ont changé. `icon` : nom d'une icône du cœur ; `version` : celle des réglages de plugin dont
        la carte a besoin (`options_version`). Une erreur est dite dans la carte. Même titre : remplacée."""
        title = str(title)
        self._r.options_pages[:] = [s for s in self._r.options_pages
                                    if (s.module, s.title) != (self.info.module, title)]
        self._r.options_pages.append(OptionsPageSpec(title, tuple(options or ()), build, str(icon or ''),
                                                     str(tip or ''), changed, int(version), self.info.module))

    def add_about(self, line: str) -> None:
        self._r.about.append(line)

    def add_nc_reader(self, label: str, extensions, read: Callable, sniff: Callable | None = None) -> None:
        """Lecteur de programmes machine pour le visualiseur : `read(texte, nom)`
        → Toolpath ; `sniff(texte)` → vrai si le texte est de ce langage (sinon :
        reconnu à l'extension seulement)."""
        self._r.nc_readers.append((label, tuple(e.lower() for e in extensions), read, sniff))

    def add_instruction_catalog(self, label: str, provider: Callable) -> None:
        """Catalogue d'opérations machine (FAO › Ajouter depuis un catalogue) :
        provider() → [cam.catalog.Entry, ou dict de ses champs], appelé à
        l'ouverture de la fenêtre."""
        self._r.instruction_catalogs.append((label, provider))

    def add_cam_setting(self, key: str, label: str, slot: Callable, *, family: str = '', icon: str = '',
                        tip: str = '', posts=()) -> None:
        """Un bouton dans la fenêtre « Réglages FAO » (bouton « Réglage… » du panneau FAO) : `slot(window)` quand on
        le choisit (la fenêtre fermée d'abord) ; `family` : une des familles de la fenêtre, par sa clé ('modeles',
        'typeedit', 'programme', 'operations', 'piece', 'laser', 'controles', 'fichier', 'autres') ou son titre,
        sinon une famille à vous, après celles du cœur (vide : « Autres réglages ») ; `icon` : nom d'une icône du
        cœur (vide ou inconnu : celle des options ; déjà prise dans la fenêtre : une variante) ; `posts` : montré
        seulement pour ces machines. Un second appel de même clé remplace le premier."""
        self._r.cam_settings[:] = [c for c in self._r.cam_settings if c.key != key]
        self._r.cam_settings.append(CamSettingSpec(key, label, slot, family, icon, tip, tuple(posts or ()),
                                                   self.info.name))

    def add_bat_price(self, fn: Callable) -> None:
        """Prix d'une gravure sur le BAT : `fn(objets)` → texte (« 72,00 € HT »)
        ou None (pas de devis réglé) ; appelée pour chaque gravure."""
        self._r.bat_prices.append(fn)

    def add_bat_page(self, fn: Callable) -> None:
        """Page des prix du BAT (réponse du 15/11 à la question 29 : « BaT + devis devient un pdf de 2 pages
        (technique séparé prix) ») : `fn(dessin, gravures, réglage du BAT)` → (titre, [lignes]) ou None (pas de
        devis réglé). Quand elle en donne une, le BAT a deux pages et la page technique n'a plus de prix. Une ligne
        qui commence par des espaces est décalée d'autant."""
        self._r.bat_pages.append(fn)

    def add_quote(self, fn: Callable, ready: Callable | None = None, window: Callable | None = None) -> None:
        """Devis du dessin pour sa page PDF (demande du 28/11 : « Devis propose aussi sa page PDF totalement
        paramétrable, BaT peut l'imprimer en page 2 ») : `fn(dessin, gravures, réglage du BAT ou None)` → dict du
        devis (`io.quote_page` : 'numero', 'date', 'client', 'reference', 'notes' (plusieurs lignes), 'devise',
        'lignes' : [{'designation', 'quantite', 'prix_unitaire', 'total', 'temps' (minutes), 'matiere', 'reference',
        'unite', 'remise'}]) ou None (pas de devis réglé). `ready()` : sonde légère, vrai si un devis est réglé, sans
        le calculer (la fenêtre du BAT le dit sous sa case). « Joindre le devis en page 2 » coché, le BAT met cette page
        après la page technique, à la place de la page des prix (`add_bat_page`) : ce qu'un module y disait va dans
        les lignes et les remarques de son devis.

        `window(fenêtre principale, fenêtre du BAT, gravures, exec_dialog)` (23/12) ouvre la fenêtre du devis de ces
        gravures par-dessus le BAT et attend sa fermeture, ou la rend sans l'attendre si `exec_dialog` est faux : le BAT
        montre alors un bouton « Devis… ». Elle ne change pas le dessin, seulement ce qu'il garde du devis
        (`Document.extra`), et règle le devis par `portable.settings()`."""
        self._r.quotes.append(fn)
        if window is not None:
            self._r.quote_windows.append(window)
        if ready is not None:
            self._r.quote_ready[fn] = ready

    def add_quote_page(self, fn: Callable, name: str = '', chosen: Callable | None = None,
                       choose: Callable | None = None, layout: Callable | None = None,
                       prepare: Callable | None = None, note: Callable | None = None) -> None:
        """Page 2 du BAT propre au plugin (demande du 16/12 : « Devis_offre (cochable pour être la page 2 du BAT) ») :
        `fn(dessin, gravures, réglage du BAT, devis)` → une page, ou None (la page du devis de VectorDrive, comme sans
        elle). Demandée seulement quand « Joindre le devis en page 2 » est coché et qu'un devis est réglé ; `devis` :
        celui d'`add_quote`, complété (numéro, date, référence, client et ses coordonnées). Appelée dans le fil de
        calcul : pas d'accès aux fenêtres. La page a les attributs de `io.quote_page.QuotePage` dont l'écriture se
        sert : `prims`, `width`, `height` (mm), `fields` et `pdf_fields()` ; facultatif : `rappels`, des lignes dites
        dans la barre d'état une fois le BAT écrit. Une exception : le BAT est écrit sans page 2, la raison dite dans la
        barre d'état (telle quelle pour `io.quote_page.PageRefused`).

        Avec `name`, `chosen()` et `choose(vrai ou faux)`, la fenêtre du BAT propose « Page 2 : aucune / devis détaillé /
        `name` ». `layout(fenêtre principale, fenêtre du BAT, gravures, exec_dialog)` ouvre la fenêtre de mise en page de
        cette page ; `note(fenêtre principale, dessin, gravures)` → {'refus': '', 'rappels': []}, dit sous le choix : sans
        long calcul ; `prepare(fenêtre principale)`, appelée dans le fil de l'interface juste avant l'écriture, relève ce
        que `fn` ne peut pas lire (parcours FAO…) et rend, s'il faut, une fonction appelée après."""
        self._r.quote_pages.append(fn)
        self._r.quote_page_choices[fn] = {'name': name, 'chosen': chosen, 'choose': choose, 'layout': layout,
                                          'prepare': prepare, 'note': note}

    def add_blackbox_section(self, name: str, label: str, current: Callable) -> None:
        """Une section de la boîte noire du devis (demande du 08/12 : « boite noire à parametres figés pour le
        devisage, devis totalement programmable pour la direction, non pour users » ; `io.blackbox`) : les réglages
        de devis du plugin y sont scellés. `current(réglages)` → les réglages actuels du poste (dict JSON) : la première
        programmation les y reprend. Le plugin lit sa section par `blackbox.section(name)` (None sans boîte noire ;
        `BlackBoxError` : devis refusé, message clair), ne montre pas ses paramètres hors `blackbox.is_direction()`, et
        les y scelle en mode direction par `blackbox.program({name: …})`. Même nom : remplacée."""
        self._r.blackbox_sections[str(name)] = (str(label), current)

    def add_quote_labels(self, fn: Callable) -> None:
        """Les noms montrés des réglages du devis du plugin, quand un BAT propose de les garder (19/12) :
        `fn(clé, chemin)` → nom, ou None ; `chemin` : les champs dans le JSON du réglage, () pour un réglage simple.
        Des réglages de même nom sont montrés et gardés ensemble."""
        self._r.quote_labels.append(fn)

    def add_quote_options(self, key: str, fields=None) -> None:
        """Réglage d'affichage du devis (19/12) : changé depuis un BAT, il est retenu pour le suivant sans rien demander.
        `fields` : les champs de son JSON qui en sont (un nom, ou un chemin) ; sans eux, toute la clé (le choix de la
        page 2). Un réglage qu'on ne déclare pas est traité comme un prix : gardé sur demande seulement."""
        self._r.quote_options[str(key)] = None if fields is None else tuple(fields)

    def add_blackbox_fields(self, name: str, fields) -> None:
        """Les champs de la section `name` de la boîte noire du devis (réponse du 09/12 : « la direction doit pouvoir
        décider de ce qu'elle masque/affiche fixe le réglage ou laisse le champ à technicien ») : `fields` =
        [(clé, libellé)] ou [(clé, libellé, état d'office)] (`blackbox.HIDDEN` 'masque' d'office, `SHOWN` 'affiche',
        `FREE` 'technicien'). La direction donne un état à chacun (fenêtre « Champs des techniciens ») ; le plugin le
        lit par `blackbox.policy(name)` et l'applique dans ses fenêtres et ses textes. Même nom : remplacés."""
        from .io.blackbox import clean_fields
        self._r.blackbox_fields[str(name)] = clean_fields(fields)

    def add_translations(self, lang: str, table: dict) -> None:
        self._r.translations.setdefault(lang, {}).update(table)
        from . import i18n
        i18n.refresh_plugins()

    # --- FAO -------------------------------------------------------------------------
    def add_post(self, key: str, label: str, write: Callable) -> None:
        """Post-processeur : write(toolpaths, setup, *, title, machine, stem, box_mm) → PostResult. Paramètres
        facultatifs (donnés seulement s'il les a) : `machine_dir` (à l'écriture, le dossier tel que la machine le voit,
        s'il diffère), `doc`, `origin`, `preview`, `attach` (voir `cam.post.run`). Attributs facultatifs de `write` :
        `arcs` (parcours ajustés en arcs), `wire_edm` (électroérosion à fil), `program_zero`, `doc_operations`,
        `full_paths` (`machine_dir` toujours donné à l'écriture, en chemin complet : la correspondance, sinon le
        chemin absolu du dossier — pour une commande qui ne cherche pas un fichier cité par son nom seul ; en aperçu,
        comme les autres). Ces attributs doivent être portés par la fonction enregistrée elle-même (une lambda ou un
        `functools.partial` qui l'enveloppe les perd)."""
        self._r.posts[key] = (label, write)

    def add_operation_provider(self, key: str, provider) -> None:
        """Opérations du plugin dans la liste des opérations du panneau FAO, à leur place dans le programme (une liste
        unique : réponse du 17/11 à la question 48 ; `cam.external`). `provider.rows(dessin)` → [{'ref' (unique, gardé
        dans le dessin), 'label', 'tool', 'tip', 'enabled'}] ; facultatifs : `provider.label` (colonne Stratégie),
        `provider.posts` (clés des post-processeurs qui les écrivent ; vide : tous), `set_enabled(dessin, ref, oui)`,
        `edit(fenêtre, ref)` (double clic, Modifier), `reload(fenêtre, ref, identifiants des formes)` → vrai si fait
        (⟳), `remove(fenêtre, ref)` → vrai si retirée (Suppr), `rename(dessin, ref, nom)` → vrai si renommée (double
        clic sur le nom, Renommer… ; avec `renamable(dessin, ref)` → faux : la ligne ne se renomme pas et son double
        clic l'ouvre ; `name_of(dessin, ref)` : le nom proposé ; `undo_keys` : les clés de `doc.extra` que Ctrl+Z
        rend). Une ligne neuve s'ajoute en fin de liste ; ↑ / ↓ la
        placent entre les parcours ; le post-processeur reçoit, à son rang, un parcours dont le cycle est
        `{'kind': 'instruction', 'name': 'externe', 'params': {'provider', 'ref', …}}`. Le plugin rafraîchit la liste
        (`fenêtre.cam_panel.refresh()`) quand ses opérations changent."""
        self._r.op_providers[key] = provider

    def add_post_provider(self, provider) -> None:
        """Post-processeurs tirés de fichiers machine (fiches d'un dossier) :
        `provider.posts(dossier)` → {clé: libellé} ; `provider.resolve(clé)` →
        (clé d'un post-processeur, fiche machine) ou None ; facultatif :
        `provider.default_machines()` → dossier de fiches livré avec le plugin,
        pris quand l'utilisateur n'en a choisi aucun ; `provider.default_zero(clé)`
        → zéro des programmes qu'attend la machine de la fiche ('plaque_hg'…,
        `cam.post.ZEROS`), pris quand le dessin laisse le choix à la machine. Un
        post-processeur dit le sien par l'attribut `program_zero` de sa fonction."""
        self._r.post_providers.append(provider)

    def add_format(self, key: str, label: str, extensions, read: Callable | None = None,
                   write: Callable | None = None, *, export: Callable | None = None, machine: bool = False,
                   adopt: Callable | None = None) -> None:
        """Format de fichier (lecture, écriture ; `export(fenêtre, chemin)` :
        réglages demandés puis écriture ; `machine` : programme machine).
        `adopt(dessin, lu)` : le fichier est importé dans un dessin (ses calques
        y sont déjà) ; ajoute à `dessin.extra` ses outils et opérations s'ils y
        ont leur place — valeurs remplacées, jamais modifiées sur place, pour
        que Défaire les rende — et rend la phrase à dire."""
        exts = tuple(e.lower() if e.startswith('.') else '.' + e.lower() for e in extensions)
        self._r.formats.append(FormatSpec(key, label, exts, read, write, export, machine, self.info.name,
                                          adopt))

    def add_strategy(self, kind: str, label: str, fn: Callable) -> None:
        """Stratégie : fn(doc, setup, op, tool, toolpath, emitter, here)."""
        self._r.strategies[kind] = (label, fn)

    def add_cam_preset(self, key: str, label: str, kind: str, settings: dict | None = None,
                       tool_kind: str = 'fraise') -> None:
        """Bouton de la palette « Créer un parcours »."""
        self._r.cam_presets[key] = (label, kind, dict(settings or {}), tool_kind)

    def add_theme(self, theme: dict) -> None:
        """Thème de l'interface (format des fichiers de thème : key, name,
        dark, colors, canvas ; les couleurs absentes sont calculées)."""
        self._r.themes.append(dict(theme))

    def add_tool_library(self, name: str, loader: Callable) -> None:
        """Bibliothèque d'outils : loader() → [CamTool]."""
        self._r.tool_libraries[name] = loader

    def add_templates(self, kind: str, templates: dict) -> None:
        """Gabarits nommés (montages, gammes…) : genre → {nom: données JSON}."""
        self._r.templates.setdefault(kind, {}).update(templates)

    def set_defaults(self, family: str, values: dict) -> None:
        """Réglages par défaut d'une famille (« cljob », « datron »…)."""
        self._r.defaults.setdefault(family, {}).update(values)

    def add_work_folder(self, key: str, label: str, *, last_key: str = '', tip: str = '') -> None:
        """Une ligne de F10 › Dossiers de travail (dossiers clients…) : le dernier utilisé ou toujours ce dossier.
        Le plugin prend son dossier de départ par `vectordrive.ui.workdirs.start_folder(settings, key, …)` et retient
        son dernier dossier dans `last_key` (vide : « dossier/<key> »)."""
        from .ui import workdirs
        workdirs.register(key, label, last_key=last_key, tip=tip)

    # --- fichiers, distribution ----------------------------------------------------------
    def set_vnd_template(self, path) -> None:
        """VND de départ des dessins neufs enregistrés en VND."""
        self._r.vnd_template = str(path)

    def set_update_manifest(self, name: str) -> None:
        self._r.update_manifest = name

    def add_config_data(self, key: str, label: str, files: Callable[[], list[pathlib.Path]]) -> None:
        """Des fichiers de données du plugin emportés dans la configuration exportée (F10 › Mises à jour ›
        Configuration, fichier .vdparam ; demande du 27/11) : `files()` rend leurs chemins (existants ou non), sous
        `portable.data_dir()` ; rangés sous `donnees/<chemin relatif>`, rendus au même chemin à l'import (un fichier
        déjà là : d'abord copié dans la sauvegarde de l'import). Hors des données, lien, dossier, code : laissé, et
        dit. Chaque appel : une catégorie à elle (`plugin:<key>`, `label`), cochée d'office ; une erreur de `files()`
        n'empêche jamais l'export. Un second appel de même clé remplace le premier."""
        cat = 'plugin:' + str(key)
        self._r.config_data[:] = [c for c in self._r.config_data if c[0] != cat]
        self._r.config_data.append((cat, str(label), files, self.info.module))

    def add_autotest(self, name: str, fn: Callable) -> None:
        """Vérification de `--autotest` : fn() → texte du résultat (lève en cas d'échec)."""
        self._r.autotests.append((name, fn))

    # --- entre plugins (demande du 05/12 : plugins interconnectés) ----------------------------------------------------
    def provide(self, name: str, obj) -> None:
        """Offre aux autres plugins un point d'extension (objet, fonction, classe…) sous `name` (conseillé : préfixé
        du module, « demo_cnc.machines »). Un second appel du même plugin remplace ; un nom déjà offert par un autre
        plugin est refusé (ValueError, donc ce plugin en erreur s'il ne la rattrape pas)."""
        name = str(name)
        had = self._r.provided.get(name)
        if had is not None and had[1] != self.info.module:
            raise ValueError(f'point d’extension « {name} » déjà offert par {had[1]}')
        self._r.provided[name] = (obj, self.info.module)

    def require(self, name: str, default=_MISSING):
        """L'objet offert sous `name` par un autre plugin (`provide`). Absent : `default` s'il est donné, sinon
        LookupError — déclarer dans `depend` le plugin qui l'offre, pour qu'il soit chargé avant."""
        got = self._r.provided.get(str(name))
        if got is not None:
            return got[0]
        if default is not _MISSING:
            return default
        raise LookupError(f'point d’extension « {name} » absent (plugin qui l’offre non chargé : voir depend)')


# --- recherche et chargement ---------------------------------------------------------------

def search_dirs() -> list[pathlib.Path]:
    out = []
    try:
        from .portable import app_dir, data_dir
        a = app_dir()
        if a is not None:
            out.append(a / 'plugins')
        out.append(data_dir() / 'plugins')
    except Exception:                               # pragma: no cover - sans Qt
        pass
    for p in (os.environ.get(ENV_PATHS) or '').split(os.pathsep):
        if p.strip():
            out.append(pathlib.Path(p.strip()))
    try:                                            # dossiers choisis dans les options (F10)
        from .portable import settings
        for p in str(settings().value('plugins/dossiers', '') or '').split(';'):
            if p.strip():
                out.append(pathlib.Path(p.strip()))
    except Exception:                               # pragma: no cover - sans Qt
        pass
    return out


#: attente au plus (s) d'un dossier de plugins sur un partage réseau, au lancement (fenêtre pas encore montrée) ; le
#: dossier du programme lui-même (lancé de P:) : attendu sans délai — il vient de répondre
PLUGIN_WAIT = 4.0
#: dossiers de plugins d'un partage qui n'a pas répondu à temps : leurs plugins ne sont pas chargés, ce que la
#: fenêtre dit (relancer VectorDrive quand il sera joignable)
UNANSWERED: list = []


def _dir_ok(d) -> bool:
    """Le dossier de plugins est-il là ? Un partage réseau (F10 › Dossiers de plugins) : attendu `PLUGIN_WAIT` s au
    plus (15/12), puis noté dans `UNANSWERED` — « je ne sais pas » : dit, jamais pris pour un dossier vide."""
    from .core import netguard
    d = pathlib.Path(d)
    if not netguard.is_remote(d):
        return d.is_dir()
    if str(d) in UNANSWERED:
        return False
    try:
        from .portable import app_dir
        a = app_dir()
    except Exception:                               # noqa: BLE001 — sans Qt
        a = None
    if a is not None and (netguard.path_key(d) + os.sep).startswith(netguard.path_key(a).rstrip(os.sep) + os.sep):
        return d.is_dir()                           # le programme lancé de ce partage : il répond
    got = netguard.isdir(d, wait=PLUGIN_WAIT, default=netguard.UNKNOWN)
    if got is netguard.UNKNOWN:
        UNANSWERED.append(str(d))
        return False
    return bool(got)


def _candidates(d: pathlib.Path) -> list[tuple[pathlib.Path, str]]:
    """(dossier à mettre dans sys.path, nom du module) des plugins d'un
    dossier : `d` lui-même s'il est un paquet, sinon ses sous-paquets et
    ses archives .zip (un paquet à la racine)."""
    if not _dir_ok(d):
        return []
    if (d / '__init__.py').is_file():
        return [(d.parent, d.name)]
    out = []
    for c in sorted(d.iterdir()):
        if c.is_dir() and c.name != LIB and (c / '__init__.py').is_file():
            out.append((d, c.name))
        elif c.suffix.lower() == '.zip':
            import zipfile
            try:
                with zipfile.ZipFile(c) as z:
                    names = {n.split('/')[0] for n in z.namelist() if n.count('/') == 1 and n.endswith('/__init__.py')
                             and not n.startswith(LIB + '/')}
            except (OSError, *_zip_errors()):                # une archive abîmée n'empêche pas le démarrage
                continue
            out += [(c, n) for n in sorted(names)]
    return out


#: dossier des bibliothèques Python (paquets purs : openpyxl…) qu'un plugin apporte avec lui, à la racine de son
#: archive ou d'un dossier de plugins ; jamais pris pour un plugin
LIB = '_lib'


def _zip_names(archive) -> list[str]:
    import zipfile
    try:
        with zipfile.ZipFile(archive) as z:
            return z.namelist()
    except (OSError, *_zip_errors()):
        return []


def _add_libs(d: pathlib.Path) -> None:
    """Ajoute à la fin de sys.path (les bibliothèques du cœur restent prioritaires) le dossier `_lib` de `d` et celui
    de chaque archive .zip de `d` qui en a un."""
    if not _dir_ok(d):
        return
    libs = [d / LIB] if (d / LIB).is_dir() else []
    for c in _zips(d):
        if any(n.replace(chr(92), '/').startswith(LIB + '/') for n in _zip_names(c)):
            libs.append(c / LIB)
    for lib in libs:
        if str(lib) not in sys.path:
            sys.path.append(str(lib))


def disabled_names(settings=None) -> set[str]:
    """Modules des plugins décochés dans F10 › Plugins (réglage `OFF_KEY`, noms séparés par `;`) : ni importés ni
    chargés. `settings` : d'office ceux du profil ; illisibles : aucun."""
    try:
        if settings is None:
            from .portable import settings as profile
            settings = profile()
        raw = settings.value(OFF_KEY, '') or ''
    except Exception:                               # pragma: no cover - sans Qt
        return set()
    if isinstance(raw, (list, tuple)):              # QSettings rend une liste pour « a, b » écrit à la main
        raw = ';'.join(str(r) for r in raw)
    return {n.strip() for n in str(raw).replace(',', ';').split(';') if n.strip()}


def enable(names, settings=None) -> list[str]:
    """Retire `names` des plugins décochés (« Ajouter un plugin… » d'un plugin désactivé le réactive) ; rend ceux qui
    l'étaient. Réglage vidé : retiré."""
    try:
        if settings is None:
            from .portable import settings as profile
            settings = profile()
        off = disabled_names(settings)
        back = sorted(off & set(names))
        if back:
            off -= set(back)
            settings.setValue(OFF_KEY, ';'.join(sorted(off))) if off else settings.remove(OFF_KEY)
        return back
    except Exception:                               # pragma: no cover - sans Qt
        return []


def _off_for_load() -> set[str]:
    """Les plugins décochés pour ce `load` : lus dans le profil et retenus dans `ENV_OFF_SEEN` (« pid|a;b »), que les
    processus de calcul (multiprocessing) héritent et reprennent tels quels — décocher un plugin pendant la séance ne
    vaut, partout, qu'au prochain démarrage."""
    pid, _sep, names = os.environ.get(ENV_OFF_SEEN, '').partition('|')
    try:
        mp = sys.modules.get('multiprocessing')         # un processus de calcul l'a toujours chargé
        parent = mp.parent_process() if mp is not None else None
    except Exception:                               # pragma: no cover
        parent = None
    if parent is not None and pid == str(parent.pid):
        os.environ[ENV_OFF_SEEN] = f'{os.getpid()}|{names}'     # ses propres processus (petits-fils) : la même
        return {n for n in names.split(';') if n}
    off = disabled_names()
    os.environ[ENV_OFF_SEEN] = f'{os.getpid()}|' + ';'.join(sorted(off))     # jamais vide (Windows l'effacerait)
    return off


def version_tuple(text) -> tuple:
    """« 1.201.0 » → (1, 201) : les nombres du début, zéros de fin retirés (1.140 = 1.140.0) ; « v » en tête et ce qui
    suit les nombres (« 2.0b1 », « 1.81.0 (copie) ») ignorés. Illisible : ValueError."""
    import re
    m = re.match(r'\s*[vV]?(\d+(?:\.\d+)*)', str(text or ''))
    if m is None:
        raise ValueError(f'version illisible : « {text} »')
    t = [int(x) for x in m.group(1).split('.')]
    while len(t) > 1 and t[-1] == 0:
        t.pop()
    return tuple(t)


def version_ok(have, spec) -> bool:
    """La version `have` répond-elle à `spec` : « >=1.140 », « >=2.0,<3 » (toutes les conditions), « 1.140 » (comme
    « >=1.140 ») ; vide ou « * » : toujours. Version ou condition illisible : ValueError."""
    import operator
    spec = str(spec or '').strip()
    if spec in ('', '*'):
        return True
    v = version_tuple(have)
    ops = (('>=', operator.ge), ('<=', operator.le), ('==', operator.eq), ('!=', operator.ne), ('>', operator.gt),
           ('<', operator.lt))
    for part in spec.split(','):
        part = part.strip()
        test = operator.ge                          # sans opérateur : version minimale
        for sym, fn in ops:
            if part.startswith(sym):
                part, test = part[len(sym):], fn
                break
        if not test(v, version_tuple(part)):
            return False
    return True


def _core_refusal(meta: dict) -> str:
    """Le refus du manifeste `requiert` (version du cœur demandée) ; '' si rien ne s'y oppose."""
    req = meta.get('requiert')
    if not req:
        return ''
    spec = req.get('vectordrive', '') if isinstance(req, dict) else req
    from . import __version__
    try:
        if version_ok(__version__, spec):
            return ''
    except ValueError as ex:
        return f'requiert illisible ({ex})'
    return f'demande VectorDrive {str(spec).strip()}, version {__version__} présente'


def _wanted(meta: dict) -> dict:
    """Le manifeste `depend` : {module : condition de version} ; une liste ou un nom seul : sans condition."""
    dep = meta.get('depend') or {}
    if isinstance(dep, str):
        dep = [dep]
    if isinstance(dep, dict):
        return {str(k).strip(): str(v or '').strip() for k, v in dep.items()}
    return {str(k).strip(): '' for k in dep}


def _dep_refusal(deps: dict, waiting=None) -> str | None:
    """'' : chaque dépendance est chargée, à la bonne version ; None : l'une est encore attendue (absente de `REGISTRY`
    et dans `waiting` ; None : toute absente est attendue, la recherche n'est pas finie) ; sinon le refus."""
    by = {p.module: p for p in REGISTRY.plugins}
    wait = False
    for mod, spec in deps.items():
        p = by.get(mod)
        if p is None:
            if waiting is None or mod in waiting:
                wait = True
                continue
            return f'dépend de {mod}, absent'
        if p.disabled:
            return f'dépend de {mod}, désactivé'
        if p.error:
            return f'dépend de {mod}, en erreur'
        try:
            version_ok('0', spec)                   # la condition elle-même (le manifeste de ce plugin)
        except ValueError as ex:
            return f'depend illisible pour {mod} ({ex})'
        try:
            if not version_ok(p.version, spec):
                return f'dépend de {mod} {spec}, version {p.version} présente'
        except ValueError:                          # la dépendance n'a pas de version lisible
            return f'dépend de {mod} {spec}, version de {mod} inconnue (« {p.version} »)'
    return None if wait else ''


def _settle(pending: list, final: bool = False) -> None:
    """Charge (ou refuse) les plugins en attente dont les dépendances sont réglées, jusqu'à ce que rien ne bouge.
    `final` (recherche finie) : une dépendance ni chargée ni en attente est absente ; ceux qui ne font plus que
    s'attendre l'un l'autre sont refusés (dépendance circulaire)."""
    moved = True
    while moved and pending:
        moved = False
        for item in list(pending):
            why = _dep_refusal(item[2], {i.module for i, _r, _d in pending} if final else None)
            if why is not None:
                pending.remove(item)
                REGISTRY.plugins.append(_finish(item[0], item[1], why))
                moved = True
    if final and pending:                           # chacun attend un autre : il y a au moins un cycle
        edges = {i.module: [m for m in d if m in {j.module for j, _r, _d in pending}] for i, _r, d in pending}

        def reach(start: str) -> set:
            seen, todo = set(), list(edges[start])
            while todo:
                m = todo.pop()
                if m not in seen:
                    seen.add(m)
                    todo += edges.get(m, [])
            return seen

        far = {m: reach(m) for m in edges}
        ring_items = [x for x in pending if x[0].module in far[x[0].module]] or list(pending)
        for info, reg, _d in ring_items:            # les membres d'un cycle (garde : tous, s'il n'en est pas trouvé)
            ring = ', '.join(m for m in edges if m in far[info.module] and info.module in far[m])
            pending.remove((info, reg, _d))
            REGISTRY.plugins.append(_finish(info, reg, f'dépendance circulaire ({ring})'))
        _settle(pending, final=True)                # ceux qui en dépendent : « en erreur »


def load(dirs: list | None = None, *, force: bool = False) -> list[PluginInfo]:
    """Charge les plugins (une fois). Rend la liste des plugins vus, dans l'ordre de leur chargement : celui de la
    recherche, sauf un plugin qui attend une dépendance (`depend`) vue plus loin, chargé dès qu'elle l'est."""
    global _loaded
    if _loaded and not force:
        return REGISTRY.plugins
    _loaded = True
    if os.environ.get(ENV_OFF) == '1':
        return REGISTRY.plugins
    seen = {p.module for p in REGISTRY.plugins}
    off = _off_for_load()
    pending: list = []                              # (info, register, dépendances) : une dépendance pas encore vue
    for d in (dirs if dirs is not None else search_dirs()):
        _add_libs(pathlib.Path(d))
        for root, name in _candidates(pathlib.Path(d)):
            if name in seen:
                continue
            seen.add(name)
            if name in off:                         # décoché dans F10 › Plugins : pas même importé
                REGISTRY.plugins.append(PluginInfo(module=name, name=name, path=str(root), disabled=True))
                continue
            info, reg, deps = _import(name, root)
            why = '' if reg is None else _dep_refusal(deps)
            if why is None:
                pending.append((info, reg, deps))
                continue
            REGISTRY.plugins.append(_finish(info, reg, why))
            if pending:
                _settle(pending)
    _settle(pending, final=True)
    return REGISTRY.plugins


def _import(name: str, root=None) -> tuple:
    """Importe le plugin, lit son manifeste : (PluginInfo, register — None s'il est refusé ou en erreur —,
    dépendances)."""
    info = PluginInfo(module=name, path=str(root or ''))
    try:
        if root is not None and str(root) not in sys.path:
            sys.path.insert(0, str(root))
        mod = importlib.import_module(name)
        meta = getattr(mod, 'PLUGIN', {}) or {}
        info.name = str(meta.get('nom') or meta.get('name') or name)
        info.version = str(meta.get('version', ''))
        info.licence = str(meta.get('licence') or meta.get('license') or '')
        info.description = str(meta.get('description', ''))
        need = int(meta.get('api', API_VERSION))
        if need != API_VERSION:
            info.error = f'API {need} demandée, VectorDrive fournit l\'API {API_VERSION}'
            return info, None, {}
        info.error = _core_refusal(meta)
        if info.error:
            return info, None, {}
        deps = _wanted(meta)
        info.depends = tuple(deps)
        reg = getattr(mod, 'register', None)
        if not callable(reg):
            info.error = 'pas de fonction register(api)'
            return info, None, {}
        return info, reg, deps
    except Exception as ex:                         # un plugin ne casse jamais le démarrage
        info.error = f'{type(ex).__name__} : {ex}'
        info.description = info.description or traceback.format_exc(limit=3)
        return info, None, {}


def _finish(info: PluginInfo, reg, why: str = '') -> PluginInfo:
    """`register(api)` si rien ne s'y oppose (`why` vide), sinon le refus noté dans `info.error`."""
    if reg is None:
        return info
    if why:
        info.error = why
        return info
    try:
        reg(Api(REGISTRY, info))
    except Exception as ex:                         # un plugin ne casse jamais le démarrage
        info.error = f'{type(ex).__name__} : {ex}'
        info.description = info.description or traceback.format_exc(limit=3)
        for k in [k for k, v in REGISTRY.provided.items() if v[1] == info.module]:
            del REGISTRY.provided[k]                # ses points d'extension ne servent pas aux autres
        REGISTRY.options_pages[:] = [s for s in REGISTRY.options_pages if s.module != info.module]
    return info


def load_module(name: str, root=None) -> PluginInfo:
    """Importe et charge un plugin, comme `load` pour chacun ; ses dépendances (`depend`) doivent être déjà chargées.
    Ne le range pas dans `REGISTRY.plugins`."""
    info, reg, deps = _import(name, root)
    return _finish(info, reg, _dep_refusal(deps, ()) if reg is not None else '')


# --- ajout d'un plugin (« Ajouter un plugin… ») ---------------------------------------------------------------------

class ArchiveError(ValueError):
    """Archive de plugin refusée ; `kind` : 'illisible' (archive abîmée, chiffrée…), 'vide' (aucun plugin), 'reserve'
    (nom du cœur), 'chemin' (un chemin sortirait du dossier), 'paquet' (un paquet de la racine qui n'est pas un plugin :
    sa place est dans `_lib`), 'version' (il demande un autre VectorDrive) ; `detail` : le fichier, le nom ou le
    refus en cause."""

    def __init__(self, kind: str, detail: str = ''):
        super().__init__(f'{kind} : {detail}' if detail else kind)
        self.kind = kind
        self.detail = detail


def user_dir() -> pathlib.Path:
    """Le dossier où « Ajouter un plugin… » range les plugins : `plugins` des données de l'utilisateur."""
    from .portable import data_dir
    return data_dir() / 'plugins'


def _zip_errors() -> tuple:
    """Erreurs de lecture d'une archive (abîmée, chiffrée, compression inconnue, nom de membre mal encodé)."""
    import zipfile
    import zlib
    return (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error, UnicodeDecodeError)


def _zips(d: pathlib.Path) -> list[pathlib.Path]:
    """Archives .zip de `d` (« .ZIP » compris, comme `_candidates`, sous macOS aussi)."""
    if not _dir_ok(d):
        return []
    return sorted(c for c in d.iterdir() if c.suffix.lower() == '.zip' and c.is_file())


def _entries(z) -> list:
    """(membre, nom) de l'archive, le nom écrit avec « / » sur tous les systèmes (une archive faite sous Windows peut
    avoir des « \\ » : zipfile ne les change que sous Windows)."""
    return [(info, info.filename.replace(chr(92), '/')) for info in z.infolist()]


def _root_packages(z) -> dict:
    """{paquet de la racine de l'archive : est un plugin (son __init__.py nomme register)}, sans `_lib`."""
    import re
    out = {}
    for info, name in _entries(z):
        parts = name.split('/')
        if len(parts) == 2 and parts[1] == '__init__.py' and parts[0] not in ('', LIB):
            out[parts[0]] = re.search(r'\bregister\b', z.read(info).decode('utf-8', 'replace')) is not None
    return out


def _refusal_in(source: str) -> str:
    """Le refus que ce VectorDrive opposerait au plugin (`api`, `requiert`) d'après le texte de son `__init__.py`,
    jamais exécuté ; '' : aucun, ou un `PLUGIN` qui n'est pas écrit en clair (dit au chargement, comme avant)."""
    import ast
    try:
        for node in ast.parse(source).body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'PLUGIN' for t in node.targets):
                meta = ast.literal_eval(node.value)
                need = int(meta.get('api', API_VERSION))
                if need != API_VERSION:
                    return f'API {need} demandée, VectorDrive fournit l\'API {API_VERSION}'
                return _core_refusal(meta)
    except (SyntaxError, ValueError, TypeError, AttributeError, RecursionError, MemoryError):
        pass
    return ''


def archive_plugins(archive) -> list[str]:
    """Paquets de plugin d'une archive .zip : les dossiers de sa racine dont le `__init__.py` nomme `register` (pas
    `_lib`)."""
    import zipfile
    try:
        with zipfile.ZipFile(archive) as z:
            return sorted(n for n, plugin in _root_packages(z).items() if plugin)
    except (OSError, *_zip_errors()) as ex:
        raise ArchiveError('illisible', str(ex)) from ex


def archives_with(dest, pkgs) -> list[pathlib.Path]:
    """Archives .zip de `dest` qui apportent un des paquets `pkgs` (gardées par `install` quand elles apportent aussi
    un autre plugin)."""
    out = []
    for c in _zips(pathlib.Path(dest)):
        try:
            if set(archive_plugins(c)) & set(pkgs):
                out.append(c)
        except ArchiveError:
            continue
    return out


def _set_aside_name(c: pathlib.Path) -> pathlib.Path:
    """« X.zip.ancien », ou « X.zip.ancien2 »… si une copie est déjà gardée sous ce nom."""
    p, k = c.with_name(c.name + '.ancien'), 2
    while p.exists():
        p, k = c.with_name(f'{c.name}.ancien{k}'), k + 1
    return p


def _place(tmp: pathlib.Path, dest: pathlib.Path, pkgs: list[str]) -> None:
    """Les paquets et `_lib` décompressés dans `tmp` prennent leur place dans `dest`, d'un bloc : chaque entrée de la
    racine de `_lib` remplace la même (une bibliothèque, aussi ses anciens « .dist-info »), chaque paquet le même.
    Ce qui est remplacé est d'abord mis de côté dans un dossier « .anciens_… » de `dest` (sans __init__.py : jamais pris
    pour un plugin) ; si une pose échoue (fichier en service, antivirus…), tout est remis comme avant, et si même cela
    échoue, rien n'est effacé : l'ancienne version reste dans ce dossier, dit par l'erreur. Lève `OSError`."""
    import shutil
    import tempfile
    pairs = []                                       # (nouveau, sa place, ce qu'il remplace)
    lib = tmp / LIB
    if lib.is_dir():
        (dest / LIB).mkdir(exist_ok=True)
        for item in sorted(lib.iterdir()):
            old = [dest / LIB / item.name]
            if item.name.endswith('.dist-info'):
                old += sorted((dest / LIB).glob(item.name.split('-')[0] + '-*.dist-info'))
            pairs.append((item, dest / LIB / item.name, old))
    pairs += [(tmp / name, dest / name, [dest / name]) for name in pkgs]
    aside = pathlib.Path(tempfile.mkdtemp(prefix='.anciens_', dir=dest))
    moved, placed = [], []
    try:
        for src, target, old in pairs:
            for p in dict.fromkeys(old):
                if p.exists() or p.is_symlink():
                    keep = aside / str(len(moved))
                    p.replace(keep)
                    moved.append((p, keep))
            src.replace(target)
            placed.append((target, src))
    except OSError as ex:
        lost = []
        for target, src in reversed(placed):
            try:
                target.replace(src)
            except OSError:
                lost.append(target)
        for p, keep in reversed(moved):
            try:
                keep.replace(p)
            except OSError:
                lost.append(p)
        if lost:
            raise OSError(f'{ex} ; remise en place impossible ({", ".join(p.name for p in lost)}) : l’ancienne '
                          f'version est gardée dans {aside}') from ex
        shutil.rmtree(aside, ignore_errors=True)
        raise
    shutil.rmtree(aside, ignore_errors=True)


def install(archive, dest=None) -> list[str]:
    """Ajoute le plugin de l'archive .zip `archive` au dossier `dest` (d'office `user_dir()`) et rend les noms de ses
    paquets. Ses paquets et son dossier `_lib` sont décompressés (rien d'autre de l'archive), puis prennent la place de
    ceux du même nom (`_place`) ; une archive rangée dans `dest` qui n'apporte que ces paquets — celle choisie
    comprise — est renommée en « .zip.ancien » (sinon elle serait chargée à la place ; celle qui apporte aussi un
    autre plugin est gardée : `archives_with`). Le plugin est chargé au prochain démarrage, même s'il était décoché
    dans F10 › Plugins (`enable`). Lève `ArchiveError`
    (archive refusée, rien de changé) ou `OSError` (écriture impossible, voir `_place`)."""
    import shutil
    import tempfile
    import zipfile
    archive = pathlib.Path(archive)
    dest = pathlib.Path(dest) if dest is not None else user_dir()
    try:
        z = zipfile.ZipFile(archive)
    except (OSError, *_zip_errors()) as ex:
        raise ArchiveError('illisible', str(ex)) from ex
    with z:
        try:
            roots = _root_packages(z)
            pkgs = sorted(n for n, plugin in roots.items() if plugin)
            if not pkgs:
                raise ArchiveError('vide', archive.name)
            if 'vectordrive' in roots:
                raise ArchiveError('reserve', 'vectordrive')
            others = sorted(n for n, plugin in roots.items() if not plugin)
            if others:
                raise ArchiveError('paquet', ', '.join(others))
            for info, name in _entries(z):               # avant de remplacer un plugin qui marche
                if name.count('/') == 1 and name.endswith('/__init__.py') and name.split('/')[0] in pkgs:
                    why = _refusal_in(z.read(info).decode('utf-8-sig', 'replace'))
                    if why:
                        raise ArchiveError('version', why)
            keep = set(pkgs) | {LIB}
            members = []
            for info, name in _entries(z):
                parts = pathlib.PurePosixPath(name).parts
                if not parts or parts[0] not in keep:
                    continue
                if name.startswith('/') or '..' in parts or ':' in name:
                    raise ArchiveError('chemin', info.filename)
                members.append((info, parts, name.endswith('/')))
            dest.mkdir(parents=True, exist_ok=True)
            tmp = pathlib.Path(tempfile.mkdtemp(prefix='.ajout_', dir=dest))
            try:
                for info, parts, is_dir in members:      # un à un, sous le nom en « / » (pas z.extract)
                    target = tmp.joinpath(*parts)
                    if is_dir:
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(info) as src, open(target, 'wb') as out:
                        shutil.copyfileobj(src, out)
                _place(tmp, dest, pkgs)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        except _zip_errors() as ex:
            raise ArchiveError('illisible', str(ex)) from ex
    for c in archives_with(dest, pkgs):                  # après la fermeture de l'archive (Windows)
        try:
            if set(archive_plugins(c)) <= set(pkgs):
                c.replace(_set_aside_name(c))
        except (ArchiveError, OSError):
            continue
    enable(pkgs)                                    # ajouté : réactivé s'il était décoché
    return pkgs


# --- fabrication de l'archive d'un plugin (outils/plugin_zip.py) -----------------------------------------------------

#: extensions des fichiers compilés : propres à un système (Windows, macOS…), une bibliothèque qui en a ne marcherait pas
#: partout
COMPILED = ('.pyd', '.so', '.dylib', '.dll')


def _skipped(rel: pathlib.PurePath) -> bool:
    """Fichier laissé hors de l'archive : un « .pyc », un fichier caché (.DS_Store…) ou ce qui est dans `__pycache__`
    ou un dossier caché (.git…)."""
    return (rel.suffix.lower() in ('.pyc', '.pyo')
            or any(part == '__pycache__' or part.startswith('.') for part in rel.parts))


def _tree(top: pathlib.Path, arc: str) -> list:
    """(fichier, nom dans l'archive) des fichiers du dossier `top`, rangés sous `arc`, dans l'ordre."""
    out = []
    for f in sorted(top.rglob('*')):
        rel = f.relative_to(top)
        if f.is_file() and not _skipped(rel):
            out.append((f, f'{arc}/{rel.as_posix()}'))
    return out


#: noms que Windows réserve (avec ou sans extension) : un fichier de ce nom ne s'y écrit pas
_RESERVED = {'con', 'prn', 'aux', 'nul', *(f'{d}{i}' for d in ('com', 'lpt') for i in (*range(1, 10), '¹', '²', '³'))}


def _unportable(name: str) -> str:
    """Pourquoi le nom `name` (chemin en « / » de l'archive) ne se décompresserait pas partout — « Ajouter un
    plugin… » le refuserait, ou Windows ne pourrait pas l'écrire (une archive faite sous macOS ou Linux) ; '' s'il
    le peut."""
    for part in name.split('/'):
        if part in ('', '.', '..'):
            return 'chemin vide ou relatif'
        if any(c in '<>:"|?*' + chr(92) or ord(c) < 32 for c in part):
            return 'caractère interdit sous Windows'
        if part[-1] in ' .':
            return 'nom fini par un point ou une espace'
        if part.split('.')[0].rstrip(' ').lower() in _RESERVED:      # « con .txt » aussi (l'espace est ôtée)
            return 'nom réservé par Windows'
    return ''


def _case_clash(names) -> tuple:
    """Deux chemins de `names` (fichiers, ou leurs dossiers) qui ne diffèrent que par la casse — un seul sous Windows
    et macOS (`pkg/a` et `pkg/A/b.py` aussi) ; () s'il n'y en a pas."""
    seen = {}
    for name in names:
        parts = name.split('/')
        for k in range(1, len(parts) + 1):
            prefix = '/'.join(parts[:k])
            if seen.setdefault(prefix.lower(), prefix) != prefix:
                return seen[prefix.lower()], prefix
    return ()


def _true_name(folder: pathlib.Path) -> str:
    """Le nom du dossier tel qu'il est sur le disque, pas tel qu'il est tapé (Windows et macOS ignorent la casse) ;
    un lien symbolique garde son propre nom (pas celui de sa cible)."""
    p = pathlib.Path(os.path.abspath(folder))
    try:
        same = [c.name for c in p.parent.iterdir() if c.name.lower() == p.name.lower() and os.path.samefile(c, p)]
    except OSError:
        same = []
    return p.name if p.name in same or not same else same[0]


def _inside(path: pathlib.Path, folder: pathlib.Path) -> bool:
    """`path` est rangé dans `folder` (ou un de ses sous-dossiers) — liens et casse compris (le chemin tel qu'il est
    donné et tel que les liens le résolvent)."""
    given = pathlib.Path(os.path.abspath(path))
    for d in (*given.parents, *pathlib.Path(os.path.realpath(given)).parents):
        try:
            if d.exists() and os.path.samefile(d, folder):
                return True
        except OSError:
            continue
    return False


def _lib_files(name: str, memo: dict | None = None) -> list:
    """(fichier, nom dans l'archive) de la bibliothèque pure `name` (un module de premier niveau importable sur ce
    poste : openpyxl…) et de ses « .dist-info », rangés dans `_lib`. `memo` garde, le temps d'une archive, la table
    des distributions du poste (longue à lire). Lève `ValueError` : nom invalide, introuvable, bibliothèque standard,
    nom du cœur, bibliothèque compilée."""
    import importlib.metadata as md
    import importlib.util
    if not name.isidentifier():
        raise ValueError(f'{name} : nom de module attendu (openpyxl…)')
    if name.lower() in ('vectordrive', LIB):
        raise ValueError(f'{name} : nom réservé au cœur')
    if name in sys.stdlib_module_names or name in sys.builtin_module_names:
        raise ValueError(f'{name} : bibliothèque standard de Python, déjà dans VectorDrive')
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        raise ValueError(f'{name} : bibliothèque introuvable sur ce poste')

    def refuse(f: pathlib.Path):
        raise ValueError(f'{name} : bibliothèque compilée ({f.name}) — propre à un système, elle ne marcherait pas '
                         f'partout')

    if spec.submodule_search_locations:                      # un paquet (ou un paquet d'espace de noms)
        tops = [pathlib.Path(loc) for loc in spec.submodule_search_locations]
        for top in tops:
            if not top.is_dir():
                raise ValueError(f'{name} : bibliothèque hors d’un dossier ({top})')
            hit = next((f for f in top.rglob('*') if f.suffix.lower() in COMPILED), None)   # dès le premier
            if hit is not None:
                refuse(hit)
        out = [item for top in tops for item in _tree(top, f'{LIB}/{name}')]
        parent = tops[0].parent
    elif spec.origin and pathlib.Path(spec.origin).is_file():
        f = pathlib.Path(spec.origin)
        if f.suffix.lower() in COMPILED:
            refuse(f)
        out, parent = [(f, f'{LIB}/{f.name}')], f.parent
    else:
        raise ValueError(f'{name} : bibliothèque intégrée à Python, déjà dans VectorDrive')
    # ses « .dist-info » : celui à son nom à côté d'elle (openpyxl-3.1.5.dist-info), sinon ceux que lui attribue
    # importlib.metadata (PyYAML pour yaml… : plus long, toutes les bibliothèques du poste sont lues)
    dists = [md.PathDistribution(d) for d in sorted(parent.glob('*.dist-info'))
             if d.is_dir() and d.name.split('-')[0].lower() == name.lower()]
    if not dists:
        memo = {} if memo is None else memo
        if 'distributions' not in memo:
            memo['distributions'] = md.packages_distributions()
        for dist_name in dict.fromkeys(memo['distributions'].get(name, [])):
            try:
                dists.append(md.distribution(dist_name))
            except md.PackageNotFoundError:
                continue
    for dist in dists:
        for f in dist.files or []:
            rel = pathlib.PurePosixPath(str(f).replace(chr(92), '/'))     # RECORD aux barres inverses (certains pip)
            if len(rel.parts) > 1 and rel.parts[0].endswith('.dist-info'):
                p = pathlib.Path(dist.locate_file(rel.as_posix()))
                if p.is_file():
                    out.append((p, f'{LIB}/{rel.as_posix()}'))
    return out


def build_archive(package, out, libs=()) -> pathlib.Path:
    """Écrit `out`, l'archive .zip du plugin `package` à ajouter par « Ajouter un plugin… » (`install`), sous Windows
    comme sous macOS, et rend son chemin : le paquet (le dossier, dont le __init__.py nomme `register`) à la racine,
    sans `__pycache__`, « .pyc » ni fichiers cachés ; dans `_lib`, chaque bibliothèque de `libs` (modules de premier
    niveau importables sur ce poste, pures : openpyxl…) avec ses « .dist-info ». Le paquet prend le nom de son
    dossier sur le disque ; chaque nom de l'archive y est une fois (le premier) et doit pouvoir s'écrire partout
    (`_unportable`, casse comprise). L'archive est écrite à côté puis relue (`archive_plugins`) avant de prendre la
    place de `out`. Lève `ValueError` (rien d'écrit) : pas un plugin, nom réservé, bibliothèque introuvable, standard
    ou compilée (`COMPILED`), nom de fichier impossible ailleurs, sortie dans le paquet ; `OSError`."""
    import re
    import zipfile
    package, out = pathlib.Path(package), pathlib.Path(out)
    init = package / '__init__.py'
    if not init.is_file():
        raise ValueError(f'{package} : pas un paquet Python (pas de __init__.py)')
    name = _true_name(package)
    if not name.isidentifier() or name.lower() in ('vectordrive', LIB):     # « _Lib » : le même dossier ailleurs
        raise ValueError(f'{name} : nom de paquet invalide ou réservé au cœur')
    if re.search(r'\bregister\b', init.read_text(encoding='utf-8', errors='replace')) is None:
        raise ValueError(f'{name} : pas un plugin (son __init__.py ne définit pas register)')
    if _inside(out, package):
        raise ValueError(f'{out} : l’archive ne peut pas être rangée dans le paquet')
    files, memo = _tree(package, name), {}
    for lib in dict.fromkeys(libs):
        if lib == name:
            raise ValueError(f'{lib} : c’est le plugin lui-même')
        files += _lib_files(lib, memo)
    first = {}
    for f, arc in files:                                     # un nom une fois : le premier (deux bibliothèques d'une
        first.setdefault(arc, (f, arc))                      # même distribution ont les mêmes « .dist-info »)
    files = list(first.values())
    for f, arc in files:
        why = _unportable(arc)
        if why:
            raise ValueError(f'{arc} : {why} — l’archive ne s’ajouterait pas partout')
    clash = _case_clash(arc for _, arc in files)
    if clash:
        raise ValueError(f'{clash[1]} et {clash[0]} ne diffèrent que par la casse — un seul sous Windows et macOS')
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    try:
        # strict_timestamps=False : un fichier daté d'avant 1980 (copié d'une archive…) prend le 1/1/1980
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            for f, arc in files:
                z.write(f, arc)
        got = archive_plugins(tmp)
        if got != [name]:
            raise ValueError(f'{out.name} : l’archive relue apporte {got or "aucun plugin"} au lieu de {name}')
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


def reset() -> None:
    """Oublie les plugins chargés (tests)."""
    global _loaded
    REGISTRY.__init__()
    _loaded = False
    from . import i18n
    i18n.refresh_plugins()


def default(family: str, key: str, value):
    """Réglage par défaut d'une famille, éventuellement fourni par un plugin."""
    return REGISTRY.defaults.get(family, {}).get(key, value)
