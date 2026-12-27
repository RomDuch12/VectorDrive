"""Choix de l'outil d'une opération par dossiers.

Une bibliothèque de plusieurs centaines d'outils ne tient pas dans une
liste déroulante. La liste de l'opération ne montre que les outils du
document (et celui choisi) ; sa dernière ligne, « Choisir dans Mes
outils… », ouvre l'arborescence des dossiers de Mes outils, avec une
recherche (nom, référence, fabricant, Ø) et la silhouette de l'outil.
L'outil choisi rejoint la liste (et le document à la validation du
formulaire, comme avant).

Demande du 29/11 (« choix outil reprend la disposition/affichage de mes
outils ») : l'arbre est celui de la bibliothèque d'outils — « ★ Favoris »,
puis « 📚 » chaque bibliothèque : celles des plugins (tous leurs outils) et
les outils du document par famille, Mes outils par dossier dans leur ordre
rangé, dossiers vides compris — et il en prend les réglages : colonnes et
largeurs, tri, dossiers ouverts (ceux que l'utilisateur ouvre ou ferme ici
sont retenus pour les deux fenêtres, pas ceux que la fenêtre déplie d'elle-même).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..cam import model

from ..cam import toollib, toolprefs
from ..i18n import tr
from .toollib_dialog import DOC, LAST_FOLDER, LAST_LIST, MINE, SORT, VIEW

PICK = '__choisir__'
ROLE = Qt.ItemDataRole.UserRole
#: les colonnes, le tri (`SORT`) et l'affichage (`VIEW`, tree_memory) : ceux de la bibliothèque d'outils (demande du
#: 29/11), partagés d'une fenêtre à l'autre et retrouvés à la prochaine ouverture
COLUMNS_KEY = 'outils/bibliotheque_colonnes'
#: les réglages propres au choix d'avant le 29/11 : repris une fois dans ceux de la bibliothèque, là où ils sont vides
OLD_KEYS = ((('outils/choix_colonnes/entete', COLUMNS_KEY + '/entete'),
             ('outils/choix_colonnes/cles', COLUMNS_KEY + '/cles')),
            (('outils/choix_tri', SORT),),
            (('outils/choix_affichage', VIEW),))
OLD_DONE = 'outils/choix_repris'
#: le dossier du dernier outil choisi : « bibliothèque<tabulation>dossier » (avant le 29/11 : un dossier de Mes outils)
FOLDER = 'fao/dossier_outil'
#: sur la ligne d'un dossier : « bibliothèque<tabulation>dossier »
FOLDER_ROLE = ROLE + 3


def lib_label(t) -> str:
    return f'📁 {toollib.folder_of(t)} — {t.name}'


def _empty(v) -> bool:
    return v is None or (hasattr(v, '__len__') and len(v) == 0)


def adopt_old_settings(settings) -> bool:
    """Une fois (demande du 29/11) : les colonnes, le tri et l'affichage propres à « Choisir un outil » d'avant repris
    dans ceux de la bibliothèque d'outils, là où ceux-ci sont vides. Rend vrai si quelque chose a été repris."""
    if settings is None or settings.value(OLD_DONE, ''):
        return False
    if all(_empty(settings.value(old, None)) for group in OLD_KEYS for old, _new in group):
        return False                                     # rien d'avant : rien à retenir non plus
    took = False
    for group in OLD_KEYS:
        old, new = group[0]
        if not _empty(settings.value(old, None)) and _empty(settings.value(new, None)):
            for o, n in group:
                if not _empty(settings.value(o, None)):
                    settings.setValue(n, settings.value(o, None))
            took = True
    settings.setValue(OLD_DONE, 1)
    return took


class ToolPickerDialog(QDialog):
    """Arbre des dossiers de Mes outils (et des outils du document) ; rend
    la clé choisie : id d'un outil du document ou « lib:<id> »."""

    #: outils du document modifiables dans la fiche de droite (pas pour l'outil d'un programme lu)
    doc_editable = True

    def __init__(self, parent, doc_tools, library: dict, current=None, settings=None, op_kind: str = '',
                 machine: tuple = ('', '')):
        super().__init__(parent)
        self.setWindowTitle(tr('Choisir un outil'))
        self.machine = tuple(machine or ('', ''))
        self.setSizeGripEnabled(True)
        self.resize(720, 560)
        self.settings = settings
        self.library = library
        self.op_kind = op_kind
        self._doc = {t.id: t for t in doc_tools}
        self._doc_list = list(doc_tools)
        self._current_key = current
        adopt_old_settings(settings)                       # les réglages du choix d'avant le 29/11, une fois
        lay = QVBoxLayout(self)
        from .tool_filters import FilterBar, open_large
        self.filters = FilterBar(settings, self)
        self.filters.op.hide()                              # la stratégie : celle de l'opération
        self.filters.set_tools(list(library.values()) + list(doc_tools))
        self.filters.set_machine(self.machine[0], self.machine[1], library.values())
        self.filters.changed.connect(lambda: self._filter(self.search.text()))
        self.search = self.filters.text
        self.search.setPlaceholderText(tr('Chercher (nom, référence, fabricant, Ø) — les dossiers s\'ouvrent'))
        lay.addWidget(self.filters)
        row = QHBoxLayout()
        self.only = QCheckBox(tr('Seulement les outils adaptés'))
        pref = toolprefs.pref_for(op_kind, toolprefs.load(settings)) if op_kind else None
        self.only.setVisible(bool(pref and pref['rules']))
        self.only.setChecked(bool(pref and pref['mode'] == 'seuls'))
        if op_kind:
            self.only.setToolTip(tr('Les outils proposés pour : {0}').format(
                tr(model.op_kinds().get(op_kind, op_kind)).split(' (')[0]))
        self.only.toggled.connect(lambda _c: self._filter(self.search.text()))
        row.addWidget(self.only)
        row.addStretch(1)
        self.prefs_btn = QPushButton(tr('Régler les propositions…'))
        self.prefs_btn.setToolTip(tr('Quels outils proposer, et dans quel ordre, pour chaque type d\'opération'))
        self.prefs_btn.clicked.connect(lambda: self.tool_prefs())
        row.addWidget(self.prefs_btn)
        full = QPushButton('⛶')
        full.setToolTip(tr('Plein écran (F11)'))
        full.setShortcut('F11')
        full.clicked.connect(lambda: self.toggle_full_screen())
        row.addWidget(full)
        lay.addLayout(row)
        open_large(self, settings, 'outils/choix_agrandi', full=True)
        row = QHBoxLayout()
        from . import tool_favorites as FAV                # une étoile devant chaque outil, les favoris en tête
        self.tree = FAV.FavoriteTree(self._favorites_moved)
        self.stars = FAV.StarDelegate(self.tree)
        self.tree.setItemDelegateForColumn(0, self.stars)
        self.stars.toggled.connect(self._star_clicked)
        self._opening = False                            # (dépliage fait par la liste elle-même : pas retenu)
        self._user_folds: dict = {}                      # dossiers ouverts / fermés à la main ici (`shared_view`)
        self._moved = False                              # un outil montré par l'utilisateur (pas d'office)
        self.tree.itemExpanded.connect(lambda it: self._folded(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._folded(it, False))
        from .tool_columns import install                 # colonnes arrangeables, n° T dans la sienne (cachée)
        install(self.tree, settings, COLUMNS_KEY)          # un en-tête neuf : ses signaux branchés après
        self.tree.header().sortIndicatorChanged.connect(lambda c, _o: self._lock_favorites(c))
        from .tool_filters import sortable
        sortable(self.tree, lambda: self._refill(), settings, SORT)   # clic sur un titre : trier (retenu) ;
        # troisième clic : l'ordre d'origine
        self.tree.header().setToolTip(tr('Clic sur un titre : trier (croissant, décroissant, puis l’ordre d’origine)'))
        from PySide6.QtCore import QSize
        self.tree.setIconSize(QSize(14, 26))
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._pick(it))
        self.tree.currentItemChanged.connect(self._current)
        row.addWidget(self.tree, 1)
        from .tool_sheet import ToolSheet                 # colonne de droite : la fiche modifiable, DXF et STEP
        self.sheet = ToolSheet(self, self.tree, settings, COLUMNS_KEY)
        self.sheet.shared_key = self._key_shared         # une copie renommée : l'original reste favori
        self.sheet.setMinimumWidth(340)
        self.sheet.saved.connect(self._sheet_saved)
        self.preview = self.sheet.preview                  # la silhouette
        self.info = QLabel()                                # la fiche résumée : en infobulle de la silhouette
        self.info.hide()
        self._mine = None
        #: une fiche a été enregistrée (la liste « Outil » du formulaire suit)
        self.edited = False
        row.addWidget(self.sheet)
        lay.addLayout(row, 1)
        self.none = QLabel()                             # liste vide, ou rien de choisi à OK : dit sous la liste
        self.none.setWordWrap(True)
        self.none.hide()
        lay.addWidget(self.none)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(lambda: self._pick(self.tree.currentItem()))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.choice = None
        from . import tree_memory as TM                   # l'affichage de la dernière fois
        self._view = TM.load(settings, VIEW)
        self._was_q = False                              # une recherche est tapée
        self._fill(doc_tools, current)
        self._filter('')
        self._opened_on = (current, self._asked())       # comme à l'ouverture : OK garde l'outil de l'opération, même
        self.search.setFocus()                           # réservé à une autre machine (`_pick`)

    def _group(self, nodes: dict, name: str, root=None) -> QTreeWidgetItem:
        from .tool_filters import group_item
        parts = toollib.folder_parts(name) or [name]
        parent = root
        for i, part in enumerate(parts):
            key = toollib.SEP.join(parts[:i + 1])
            it = nodes.get(key)
            if it is None:
                it = nodes[key] = group_item(['📁 ' + part])
                it.setData(0, ROLE + 1, key)
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
                (self.tree.addTopLevelItem(it) if parent is None else parent.addChild(it))
            parent = it
        return parent

    def _libraries(self, doc_tools) -> list:
        """Les bibliothèques de l'arbre, dans l'ordre de la bibliothèque d'outils (`ToolLibraryDialog._sources`) :
        celles des plugins, les outils du document, puis Mes outils (toujours, même vides) — [(clé, libellé,
        [(outil, dossier, clé de la ligne)], 'plugin' | 'doc' | 'mine')]. Un plugin montre tous ses outils, comme la
        bibliothèque, même ceux que `toollib.with_plugins` a écartés parce qu'ils sont déjà dans Mes outils : leur
        ligne désigne alors celui de Mes outils (`_alias`). Sans aucun outil de plugin dans `library` (outils par
        opération ouverts sur Mes outils), un plugin dont des outils manqueraient n'est pas montré."""
        from ..plugins import REGISTRY
        mine = [t for t in self.library.values() if not getattr(t, 'plugin_folder', '')]
        copies = [t for t in self.library.values() if getattr(t, 'plugin_folder', '')]
        by_id = {t.id: t for t in copies}
        used: set = set()
        self._alias = {}
        plugins: dict = {}
        for name, loader in list(REGISTRY.tool_libraries.items()):
            try:
                raw = list(loader() or [])
            except Exception:                              # bibliothèque d'un plugin en défaut : vide, comme la bibli
                raw = []
            own = [c for c in copies if (toollib.folder_parts(c.folder) or [''])[0] == str(name)]
            own_ids = {c.id for c in own}
            rows, missing = [], 0
            for t in raw:
                c = by_id.get(t.id) if t.id else None
                if c is None or c.id not in own_ids:      # copie renommée, ou outil déjà dans Mes outils
                    c = toollib.find_match(t, [x for x in own if x.id not in used]) or toollib.find_match(t, mine)
                if c is None:                             # la liste reçue n'a pas les outils de ce plugin
                    missing += 1
                    continue
                used.add(c.id)
                if t.id and t.id != c.id:
                    self._alias[t.id] = c.id
                rows.append((t, 'lib:' + (t.id or c.id)))
            if copies or not missing:
                plugins[str(name)] = rows
        for c in copies:                                  # copies d'un plugin absent (ou non retrouvées) : sous son nom
            if c.id not in used:
                plugins.setdefault((toollib.folder_parts(c.folder) or [''])[0], []).append((c, 'lib:' + c.id))
        out = []
        for name, rows in plugins.items():
            keys = {id(t): k for t, k in rows}
            out.append((name, tr(name), [(t, toollib.join_folder(*parts), keys[id(t)])
                                         for t, parts in toollib.by_family([t for t, _k in rows])], 'plugin'))
        out.append((DOC, tr('Outils du document'), [(t, toollib.join_folder(*parts), t.id)
                                                    for t, parts in toollib.by_family(list(doc_tools))], 'doc'))
        out.append((MINE, tr('Mes outils'), [(t, toollib.folder_of(t), 'lib:' + t.id) for t in mine], 'mine'))
        return out

    def _lib_id(self, key: str) -> str:
        """L'outil de `library` d'une ligne « lib:<id> » (celle d'un outil d'un plugin déjà dans Mes outils : celui de
        Mes outils)."""
        return getattr(self, '_alias', {}).get(key[4:], key[4:])

    def _open_default(self, lib_nodes: dict, folder_rows: dict) -> None:
        """D'office, comme la bibliothèque (`ToolLibraryDialog._open`) : la dernière bibliothèque utilisée — Mes outils
        en entier, une autre sur ses familles — et son dernier dossier ouverts ; l'affichage retenu passe par-dessus."""
        st = self.settings
        cur = str(st.value(LAST_LIST, '') or '') if st is not None else ''
        cur = cur if cur in lib_nodes else MINE
        node = lib_nodes.get(cur)
        if node is None:
            return
        if cur == MINE:
            self.tree.expandRecursively(self.tree.indexFromItem(node))
        else:
            node.setExpanded(True)
            for j in range(node.childCount()):
                node.child(j).setExpanded(True)
        hit = folder_rows.get((cur, str(st.value(LAST_FOLDER, '') or ''))) if st is not None else None
        while hit is not None:
            hit.setExpanded(True)
            hit = hit.parent()

    def _refill(self) -> None:
        """L'ordre d'origine (tri retiré), la même recherche."""
        doc_tools, current = getattr(self, '_fill_args', ((), None))
        it = self.tree.currentItem()                       # l'outil choisi le reste
        key = it.data(0, ROLE) if it is not None else None
        self._fill(doc_tools, key or current)
        self._filter(self.search.text())
        self._select_key(key)

    def _select_key(self, key) -> None:
        rows = [i for i in self._items() if key and i.data(0, ROLE) == key and not i.isHidden()]
        g = self.favorites_group()
        if g is not None and not g.isExpanded():          # favoris pliés : la ligne de l'outil hors du groupe
            rows = [i for i in rows if i.parent() is not g] + [i for i in rows if i.parent() is g]
        it = next(iter(rows), None)
        if it is not None and self.tree.currentItem() is not it:
            self._opening = True                          # (Qt déplie les dossiers de la ligne : pas retenu)
            try:
                self.tree.setCurrentItem(it)
            finally:
                self._opening = False

    def _fill(self, doc_tools, current) -> None:
        """La liste refaite (`_fill_tree`) : ce qu'elle déplie d'elle-même n'est pas un geste de l'utilisateur."""
        was, self._opening = self._opening, True
        try:
            self._fill_tree(doc_tools, current)
        finally:
            self._opening = was

    def _fill_tree(self, doc_tools, current) -> None:
        from . import tool_favorites as FAV
        from .tool_filters import group_item
        self._fill_args = (list(doc_tools), current)
        from . import tree_memory as TM
        if self.tree.topLevelItemCount() and not self.search.text().strip():
            self._view = TM.capture(self.tree)           # l'affichage d'avant : gardé quand la liste se refait
        self.tree.clear()
        cur_item = None
        self._fav_keys = set(FAV.load(self.settings))
        fav_group, fav_rows = None, []
        favs = FAV.ordered(self.settings, list(doc_tools) + list(self.library.values()))
        if favs:                                          # ★ Favoris en tête, dans leur ordre (glisser : le changer)
            fav_group = group_item([tr('★ Favoris') + f'  ({len(favs)})'])
            f = fav_group.font(0)
            f.setBold(True)
            fav_group.setFont(0, f)
            fav_group.setData(0, ROLE + 2, 'favoris')
            fav_group.setToolTip(0, tr('Les outils étoilés : un clic sur l’étoile d’un outil l’ajoute ou le retire ; '
                                       'les glisser pour les ranger'))
            self.tree.addTopLevelItem(fav_group)
            for t in favs:
                it = self._row(t, t.id if t.id in self._doc else 'lib:' + t.id)
                fav_group.addChild(it)
                fav_rows.append(it)
            fav_group.setExpanded(FAV.is_open(self.settings))
        prefs = toolprefs.load(self.settings)
        if self.op_kind and toolprefs.customized(self.op_kind, prefs):     # réglée : les proposés en tête
            best = toolprefs.ordered(list(doc_tools) + list(self.library.values()), self.op_kind, prefs, only=True)
            if best:
                g = group_item([tr('Proposés pour : {0}').format(
                    tr(model.op_kinds().get(self.op_kind, self.op_kind)).split(' (')[0])])
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                g.setData(0, ROLE + 2, 'proposes')
                self.tree.addTopLevelItem(g)
                for t in best[:toolprefs.LIST_PROPOSALS * 2]:
                    key = t.id if t.id in self._doc else 'lib:' + t.id
                    g.addChild(self._row(t, key))
                g.setExpanded(True)
        lib_nodes: dict = {}                              # bibliothèque (MINE, DOC, nom du plugin) → ligne « 📚 »
        folder_rows: dict = {}                            # (bibliothèque, dossier) → sa ligne
        for src, label, entries, kind in self._libraries(doc_tools):
            # comme la bibliothèque d'outils (demande du 29/11) : « 📚 » chaque bibliothèque et son nombre d'outils
            node = group_item(['📚 ' + label + f'  ({len(entries)})'])
            f = node.font(0)
            f.setBold(True)
            node.setFont(0, f)
            node.setData(0, ROLE + 2, kind)
            self.tree.addTopLevelItem(node)
            lib_nodes[src] = node
            nodes: dict = {}
            for t, path, key in entries:
                g = self._group(nodes, path, node)
                it = self._row(t, key)
                g.addChild(it)
                if key == current:
                    cur_item = it
            if kind == 'mine':                            # dossiers créés, encore vides (comme la bibliothèque)
                for name in toollib.load_folders(toollib.default_path()):
                    self._group(nodes, name, node)
            for path, g in nodes.items():
                g.setData(0, FOLDER_ROLE, src + '\t' + path)
                folder_rows[(src, path)] = g
        self._open_default(lib_nodes, folder_rows)
        last = str(self.settings.value(FOLDER, '') or '') if self.settings is not None else ''
        src, _tab, path = last.partition('\t') if '\t' in last else (MINE, '', last)
        hit = folder_rows.get((src, path)) if last else None
        if hit is not None:
            p = hit
            while p is not None:
                p.setExpanded(True)
                p = p.parent()
        if cur_item is not None:
            p = cur_item.parent()
            while p is not None:
                p.setExpanded(True)
                p = p.parent()
            self.tree.setCurrentItem(cur_item)
        first = not getattr(self, '_filled', False)
        self._filled = True
        view = getattr(self, '_view', None)
        if view:                                         # l'affichage d'avant (ou de la dernière fois) par-dessus ;
            # l'outil de l'opération reste choisi, et en vue
            TM.restore(self.tree, view, current=first and current is None, reveal=current is not None)
        # seuls les favoris se glissent, et seulement dans leur groupe (pas quand la liste est triée par une colonne)
        FAV.lock_drops(self.tree, fav_group, fav_rows, draggable=self.tree.sortColumn() < 0)

    def _row(self, t, key) -> QTreeWidgetItem:
        """Ligne d'un outil : silhouette, « nom — Ø2 L4 » et une cellule par colonne (`tool_columns`), fiche en
        infobulle."""
        from .tool_columns import COLUMNS, row
        from .tool_filters import machine_labels, tool_icon
        from .tool_favorites import STAR_ROLE
        it = row(t)
        it.setData(0, ROLE, key)
        it.setData(0, STAR_ROLE, toollib.favorite_key(t) in getattr(self, '_fav_keys', ()))     # ★ ou ☆
        it.setIcon(0, tool_icon(t, 14, 26))
        if not hasattr(self, '_mlabels'):
            self._mlabels = machine_labels()
        tip = toollib.summary(t, self._mlabels)
        for c in range(len(COLUMNS)):
            it.setToolTip(c, tip)
        return it

    def _items(self):
        from .tree_memory import items                   # (jamais de QTreeWidgetItemIterator : voir `items`)
        return items(self.tree)

    def _filter(self, text: str) -> None:
        q = text.strip().lower()
        was = getattr(self, '_was_q', False)
        self._was_q = bool(q)
        if q and not was and self.tree.topLevelItemCount():
            from . import tree_memory as TM               # avant la recherche : l'affichage à remettre après elle
            self._view = TM.capture(self.tree)
        shown = set()
        tools = 0
        prefs = toolprefs.load(self.settings)
        only = bool(self.op_kind) and not self.only.isHidden() and self.only.isChecked()
        for it in self._items():
            key = it.data(0, ROLE)
            if not key:
                continue
            tools += 1
            t = self._tool(key)
            if t is None:
                ok = not q
            else:
                ok = self.filters.accepts(t) and (not only or toolprefs.suits(t, self.op_kind, prefs))
            it.setHidden(not ok)
            if ok:
                p = it.parent()
                while p is not None:
                    shown.add(id(p))
                    if q:
                        p.setExpanded(True)
                    p = p.parent()
        filtering = bool(q) or only or self.filters.active()
        for it in self._items():
            if not it.data(0, ROLE):                      # dossier, groupe : caché sans outil montré ; sans filtre, une
                kept = not it.childCount() or (it.parent() is None and   # bibliothèque, un dossier vide restent
                                               it.data(0, ROLE + 2) in ('plugin', 'doc', 'mine'))
                it.setHidden(id(it) not in shown and (filtering or not kept))
        if q:
            first = next((it for it in self._items() if it.data(0, ROLE) and not it.isHidden()), None)
            if first is not None:
                self.tree.setCurrentItem(first)
        elif was and getattr(self, '_view', None):       # recherche effacée : l'affichage d'avant elle (l'outil
            from . import tree_memory as TM               # trouvé reste choisi, sans rouvrir son dossier)
            self._opening = True
            try:
                TM.restore(self.tree, self._view, current=False)
            finally:
                self._opening = False
        self._say(self._nothing_shown() if tools and not shown else '')

    def _asked(self) -> tuple:
        """Ce que demandent la recherche, les filtres et « Seulement les outils adaptés »."""
        f = self.filters
        return (self.search.text().strip(), f.kind.currentData(), f.dmin.value(), f.dmax.value(),
                f.vendor.currentData(), f.mach.isChecked(), self.only.isChecked())

    def _say(self, text: str) -> None:
        """Une phrase sous la liste ('' : aucune)."""
        self.none.setText(text)
        self.none.setVisible(bool(text))

    def _nothing_shown(self) -> str:
        """Pourquoi la liste est vide, et comment revoir les outils."""
        text = tr('Aucun outil ne correspond : ✕ efface la recherche et les filtres')
        for box in (self.filters.mach, self.only):
            if not box.isHidden() and box.isChecked():
                text += tr(' ; décochez « {0} » pour en voir plus').format(box.text())
        return text

    def _tool(self, key):
        if isinstance(key, str) and key.startswith('lib:'):
            return self.library.get(self._lib_id(key))
        return getattr(self, '_doc', {}).get(key) if hasattr(self, '_doc') else None

    # --- favoris (demande du 15/11) -----------------------------------------------------------------------------
    def _star_clicked(self, index) -> None:
        """Clic sur l'étoile d'un outil : basculée une fois l'événement de la souris fini (la liste est refaite)."""
        it = self.tree.itemFromIndex(index)
        key = it.data(0, ROLE) if it is not None else None
        if key:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, lambda k=key: self.toggle_favorite(k))

    def toggle_favorite(self, key):
        """L'outil `key` favori, ou plus ; la liste refaite (même recherche, même outil choisi). Rend son nouvel état
        (None : outil inconnu)."""
        from . import tool_favorites as FAV
        t = self._tool(key)
        if t is None:
            return None
        on = FAV.toggle(self.settings, t)
        self._refill()
        return on

    def _key_shared(self, tool, key) -> bool:
        """Un autre outil de la liste (copie dans le document, original d'une bibliothèque) a la clé de favori `key`."""
        doc = getattr(self, '_fill_args', ((), None))[0]
        return any(x is not tool and toollib.favorite_key(x) == key for x in list(doc) + list(self.library.values()))

    def favorites_group(self):
        """Le groupe « ★ Favoris » (None : aucun favori parmi ces outils)."""
        return next((self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())
                     if self.tree.topLevelItem(i).data(0, ROLE + 2) == 'favoris'), None)

    def _favorites_moved(self) -> None:
        """Favoris glissés dans leur groupe : leur nouvel ordre retenu, la liste refaite après le dépôt."""
        from . import tool_favorites as FAV
        from PySide6.QtCore import QTimer
        g = self.favorites_group()
        if g is None:
            return
        if self.tree.sortColumn() >= 0:                   # triée par une colonne : l'ordre retenu ne change pas
            QTimer.singleShot(0, self, self._refill)
            return
        tools = [self._tool(g.child(i).data(0, ROLE)) for i in range(g.childCount())]
        FAV.reorder(self.settings, [t for t in tools if t is not None])
        QTimer.singleShot(0, self, self._refill)

    def _lock_favorites(self, col=None) -> None:
        """Tri par une colonne : plus rien ne se glisse ; tri retiré : les favoris se rangent de nouveau."""
        from . import tool_favorites as FAV
        g = self.favorites_group()
        rows = [g.child(i) for i in range(g.childCount())] if g is not None else []
        FAV.lock_drops(self.tree, g, rows, draggable=(self.tree.sortColumn() if col is None else col) < 0)

    def _fav_folded(self, it, on: bool) -> None:
        """Groupe « Favoris » plié ou déplié à la main : retenu (pas pendant une recherche, qui ouvre les dossiers, ni
        quand la liste déplie elle-même la ligne choisie)."""
        busy = self._opening or bool(self.search.text().strip())
        if it is not None and it.data(0, ROLE + 2) == 'favoris' and not busy:
            from . import tool_favorites as FAV
            FAV.set_open(self.settings, on)

    def _folded(self, it, on: bool) -> None:
        """Un dossier ouvert ou fermé : le groupe Favoris retenu (`_fav_folded`) ; à la main (ni pendant une recherche,
        ni quand la liste déplie elle-même) : gardé pour l'affichage partagé avec la bibliothèque (`shared_view`)."""
        self._fav_folded(it, on)
        if it is not None and not self._opening and not self.search.text().strip():
            from .tree_memory import key_of
            self._user_folds[key_of(it)] = on

    def toggle_full_screen(self) -> bool:
        from .tool_filters import toggle_full_screen
        return toggle_full_screen(self)

    def done(self, r) -> None:                                  # noqa: D401 — API Qt
        from .tool_filters import remember_large
        remember_large(self, self.settings, 'outils/choix_agrandi', full=True)
        from . import tree_memory as TM                   # l'affichage partagé avec la bibliothèque
        TM.save(self.settings, VIEW, self.shared_view())
        super().done(r)

    def shared_view(self) -> dict:
        """Ce que le choix laisse à l'affichage partagé avec la bibliothèque : l'affichage retenu, plus les dossiers
        que l'utilisateur a lui-même ouverts ou fermés ici et l'outil qu'il y a montré — pas ce que la fenêtre a déplié
        d'elle-même (dernière bibliothèque, outil de l'opération), que la bibliothèque rouvrirait sinon."""
        from . import tree_memory as TM
        state = dict(TM.load(self.settings, VIEW) or {})
        if self._user_folds:
            opened = [k for k in state.get('ouverts') or [] if isinstance(k, list)]
            closed = [k for k in state.get('fermes') or [] if isinstance(k, list)]
            for path, on in self._user_folds.items():
                p = list(path)
                opened = [k for k in opened if k != p]
                closed = [k for k in closed if k != p]
                (opened if on else closed).append(p)
            state['ouverts'], state['fermes'] = opened, closed
        cur = self.tree.currentItem()
        if self._moved and cur is not None and cur.data(0, ROLE):
            state['choisi'] = list(TM.key_of(cur))
        return state

    def tool_prefs(self, exec_dialog: bool = True):
        """Régler les outils proposés (pour la stratégie de l'opération), puis
        la liste refaite."""
        from .toolprefs_dialog import ToolPrefsDialog
        dlg = ToolPrefsDialog(self, self.settings, list(self.library.values()), kind=self.op_kind)
        if not exec_dialog:
            return dlg
        if dlg.exec():
            self.refresh()
        return dlg

    def refresh(self) -> None:
        pref = toolprefs.pref_for(self.op_kind, toolprefs.load(self.settings)) if self.op_kind else None
        self.only.setVisible(bool(pref and pref['rules']))
        self._fill(self._doc_list, self._current_key)
        self._filter(self.search.text())

    def _current(self, it, _prev=None) -> None:
        if not self._opening:                             # montré par l'utilisateur (clic, clavier, recherche)
            self._moved = True
        key = it.data(0, ROLE) if it is not None else None
        t = self._tool(key) if key else None
        sheet = self.sheet
        if sheet.modified and sheet.tool is not None and sheet.tool is not t and sheet.save(emit=False):
            self.edited = True                             # fiche modifiée, un autre outil montré : enregistrée
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, lambda k=key: self._refresh(k))
        if t is None:
            sheet.show_tool(None)
            self.info.clear()
            return
        self._say('')
        sheet.show_tool(t, self._source(key))
        from .tool_filters import machine_labels
        if not hasattr(self, '_mlabels'):
            self._mlabels = machine_labels()
        self.info.setText(toollib.summary(t, self._mlabels))
        self.preview.setToolTip(self.info.text())

    def _source(self, key) -> str:
        """D'où vient l'outil `key` : du document, de Mes outils (même id, sinon le même outil : fichier sans
        identifiants), ou d'une bibliothèque de plugin (lecture seule)."""
        from .tool_sheet import DOC, DOC_RO, MINE, PLUGIN
        if not (isinstance(key, str) and key.startswith('lib:')):
            return DOC if self.doc_editable else DOC_RO
        if self._mine is None:
            self._mine = toollib.library()
        lid = self._lib_id(key)
        t = self.library.get(lid)
        if any(x.id == lid for x in self._mine) or (t is not None and toollib.find_match(t, self._mine)):
            return MINE
        return PLUGIN

    def _refresh(self, key) -> None:
        """Fiche enregistrée : la liste refaite (fabricants compris), l'outil `key` choisi, la même recherche."""
        if key:
            self._current_key = key
        self.filters.set_tools(list(self.library.values()) + list(self._doc_list))
        self._fill(self._doc_list, key)
        self._filter(self.search.text())
        self._select_key(key)

    def _sheet_saved(self, t) -> None:
        self.edited = True
        self._refresh(t.id if t.id in self._doc else 'lib:' + t.id)

    def _pick(self, it) -> None:
        hidden = it is not None and it.isHidden() and (it.data(0, ROLE), self._asked()) != self._opened_on
        if it is None or hidden:                         # rien de choisi, ou un outil que la recherche ou un filtre
            t = self._tool(it.data(0, ROLE)) if hidden else None     # cache : jamais pris sans qu'on le voie
            if not self.none.text():
                self._say(tr('« {0} » est caché par la recherche ou les filtres : choisissez un outil dans la liste')
                          .format(t.name) if t is not None else tr('Choisissez un outil dans la liste'))
            return
        if self.sheet.modified and self.sheet.save(emit=False):    # fiche modifiée : enregistrée avant de choisir
            self.edited = True
        key = it.data(0, ROLE) if it is not None else None
        if not key:
            if it is not None:
                it.setExpanded(not it.isExpanded())
            return
        if isinstance(key, str) and key.startswith('lib:'):
            key = 'lib:' + self._lib_id(key)                # un outil d'un plugin déjà dans Mes outils : celui-ci
        self.choice = key
        where = it.parent().data(0, FOLDER_ROLE) if it.parent() is not None else None
        if self.settings is not None and where:           # son dossier, rouvert la prochaine fois (pas les favoris)
            self.settings.setValue(FOLDER, where)
        self.accept()


class ToolCombo(QComboBox):
    """Liste des outils du document ; « Choisir dans Mes outils… » ouvre
    ToolPickerDialog. `findData('lib:<id>')` et `findText('📁 dossier —
    nom')` ajoutent au besoin l'outil de Mes outils demandé."""

    def __init__(self, library: dict, doc_tools, settings=None, parent=None, op_kind: str = '',
                 machine: tuple = ('', '')):
        super().__init__(parent)
        self.machine = tuple(machine or ('', ''))
        self.library = library
        self.doc_tools = doc_tools
        self.settings = settings
        self.op_kind = op_kind
        #: outils de Mes outils proposés directement dans la liste (ids)
        self.proposals: list[str] = []
        self._last = 0
        self.activated.connect(self._activated)
        self.currentIndexChanged.connect(self._remember)

    def finish(self) -> None:
        """Après les outils du document : la ligne qui ouvre Mes outils."""
        if self.library:
            if self.proposals:
                self.insertSeparator(self.count())
                for tid in self.proposals:
                    t = self.library.get(tid)
                    if t is not None:
                        from .tool_filters import tool_icon
                        self.addItem(tool_icon(t), lib_label(t) + f' ({toollib.specs(t)})', 'lib:' + t.id)
                        self.setItemData(self.count() - 1, tr('Proposé de Mes outils (copié dans le document '
                                                              'si choisi)'), Qt.ItemDataRole.ToolTipRole)
            self.insertSeparator(self.count())
            self.addItem(tr('📁 Choisir un outil (Mes outils, bibliothèques)…'), PICK)
            self.setToolTip(tr('Outils du document ; la dernière ligne ouvre Mes outils et les bibliothèques des '
                               'plugins, rangés par dossiers (l’outil choisi est copié dans le document)'))

    def _pick_index(self) -> int:
        return QComboBox.findData(self, PICK)

    def _remember(self, i: int) -> None:
        if i >= 0 and self.itemData(i) != PICK:
            self._last = i

    def add_library(self, tid: str) -> int:
        """Ligne de l'outil `tid` de Mes outils (ajoutée avant « Choisir… »)."""
        i = QComboBox.findData(self, 'lib:' + tid)
        if i >= 0:
            return i
        t = self.library.get(tid)
        if t is None:
            return -1
        at = self._pick_index()
        if at < 0:
            at = self.count()
        else:
            at -= 1                                        # avant le séparateur
        self.insertItem(at, lib_label(t), 'lib:' + t.id)
        return at

    def findData(self, data, *args, **kwargs) -> int:          # noqa: N802 — API Qt
        i = QComboBox.findData(self, data, *args, **kwargs)
        if i < 0 and isinstance(data, str) and data.startswith('lib:'):
            i = self.add_library(data[4:])
        return i

    def findText(self, text, *args, **kwargs) -> int:          # noqa: N802 — API Qt
        i = QComboBox.findText(self, text, *args, **kwargs)
        if i < 0:
            t = next((t for t in self.library.values() if lib_label(t) == text), None)
            if t is not None:
                i = self.add_library(t.id)
        return i

    def choose(self, exec_dialog: bool = True):
        """Fenêtre des dossiers ; rend la clé choisie (ou la fenêtre, sans
        l'ouvrir, si `exec_dialog` est faux)."""
        cur = self.itemData(self._last) if 0 <= self._last < self.count() else None
        dlg = ToolPickerDialog(self, self.doc_tools, self.library, cur, self.settings, op_kind=self.op_kind,
                               machine=self.machine)
        if not exec_dialog:
            return dlg
        ok = dlg.exec() == QDialog.DialogCode.Accepted and dlg.choice
        edited = getattr(dlg, 'edited', False)
        dlg.deleteLater()
        if edited:                                       # fiche modifiée dans la fenêtre : textes à jour
            self.refresh_labels()
        if not ok:
            self.setCurrentIndex(self._last)
        else:
            self.set_key(dlg.choice)
        if edited:                                       # le formulaire relit l'outil (valeurs des champs à 0)
            self.currentIndexChanged.emit(self.currentIndex())
        return dlg.choice if ok else None

    def refresh_labels(self) -> None:
        """Textes des outils de la liste, d'après leurs fiches (une fiche modifiée dans « Choisir un outil »)."""
        docs = {t.id: t for t in self.doc_tools}
        num = toollib.shows_number(self.machine[0], self.settings)     # Datron, Tau… : sans « T127 » (14/12)
        num = num and not str(self.op_kind or '').startswith('laser')
        labels = dict(zip(docs, toollib.list_labels(docs.values(), num)))   # homonymes départagés
        for i in range(self.count()):
            d = self.itemData(i)
            if isinstance(d, str) and d in docs:
                self.setItemText(i, labels[d])
            elif isinstance(d, str) and d.startswith('lib:') and d[4:] in self.library:
                t = self.library[d[4:]]
                self.setItemText(i, lib_label(t) + (f' ({toollib.specs(t)})' if self.itemText(i).endswith(')')
                                                    else ''))

    def set_key(self, key) -> None:
        i = self.findData(key)
        self.setCurrentIndex(i if i >= 0 else self._last)

    def _activated(self, i: int) -> None:
        if self.itemData(i) == PICK:
            self.choose()


def program_label(info) -> str:
    """« nom » — référence — T…, ce que le programme dit de son outil."""
    info = info if isinstance(info, dict) else {}
    name = str(info.get('name') or '').strip()
    out = [f'« {name} »' if name else tr('sans nom')]
    if str(info.get('ref') or '').strip():
        out.append(str(info['ref']).strip())
    if info.get('number'):
        out.append(f'T{info["number"]}')
    return ' — '.join(out)


class ProgramToolDialog(ToolPickerDialog):
    """« Choisir un outil existant » à la place de l'outil d'un programme lu : l'arbre de « Choisir un outil »
    (document, Mes outils, bibliothèques des plugins) et la case « Retenir ce choix pour les prochaines fois »."""

    #: le choix « Créer l'outil d'après le programme »
    CREATE = 'creer'
    #: les outils du document se modifient dans la liste des outils de la FAO (le réglage n'est pas enregistré ici)
    doc_editable = False

    def __init__(self, parent, doc_tools, library: dict, current=None, settings=None, info=None,
                 machine: tuple = ('', ''), can_create: bool = False):
        super().__init__(parent, doc_tools, library, current, settings, machine=machine)
        self.setWindowTitle(tr('Outil du programme : choisir un outil existant'))
        lay = self.layout()
        head = QLabel(tr('À la place de l’outil du programme : {0}').format(program_label(info)))
        head.setWordWrap(True)
        lay.insertWidget(0, head)
        self.remember = QCheckBox(tr('Retenir ce choix pour les prochaines fois'))
        self.remember.setChecked(True)
        self.remember.setToolTip(tr('Cochée : les programmes lus ensuite avec le même outil (même référence, sinon même '
                                    'nom ou même numéro) prennent celui-ci. Décochée : pour cette fois, et une '
                                    'association retenue avant est oubliée. Double-clic sur l’outil d’un parcours lu '
                                    '(calque Trajectoires) : en changer.'))
        lay.insertWidget(lay.count() - 1, self.remember)
        self.create_button = None
        if can_create:                                   # outil inconnu : aussi le créer d'après le programme
            self.create_button = QPushButton(tr('Créer l’outil d’après le programme…'))
            self.create_button.setToolTip(tr('Outil inconnu des bibliothèques : le créer d’après le programme (référence ou '
                                      'numéro, broche et avances préremplies), dans Mes outils'))
            self.create_button.clicked.connect(self._create)
            lay.insertWidget(lay.count() - 1, self.create_button)

    def _create(self) -> None:
        self.choice = self.CREATE
        self.accept()


def target_label(target) -> str:
    """L'outil retenu (`ncread.tool_target`) en clair : nom — référence — Ø."""
    target = target if isinstance(target, dict) else {}
    out = [str(target.get('name') or '').strip() or tr('sans nom')]
    if str(target.get('ref') or '').strip():
        out.append(str(target['ref']).strip())
    try:
        d = float(target.get('diameter') or 0.0)
    except (TypeError, ValueError):
        d = 0.0
    if d > 0:
        out.append(f'Ø{d:g}')
    return ' — '.join(out)


class ProgramAliasesDialog(QDialog):
    """Les outils retenus à la place de ceux des programmes lus (case « Retenir ce choix pour les prochaines fois ») :
    la liste, et « Oublier » pour les choisis. En changer : double-clic sur l'outil d'un parcours lu."""

    def __init__(self, parent=None, path=None):
        super().__init__(parent)
        from ..cam import ncread
        self.path = path or ncread.alias_path()
        self.setWindowTitle(tr('Outils des programmes lus'))
        self.setSizeGripEnabled(True)
        self.resize(720, 420)
        lay = QVBoxLayout(self)
        head = QLabel(tr('Les outils choisis à la place de ceux des programmes lus, retenus pour les prochaines fois. '
                         'Pour en changer : double-clic sur l’outil d’un parcours lu (calque Trajectoires).'))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels([tr('Outil du programme'), tr('Outil retenu')])
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.itemSelectionChanged.connect(self._update)
        lay.addWidget(self.tree, 1)
        self.state = QLabel('')
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        row = QHBoxLayout()
        self.forget_button = QPushButton(tr('Oublier'))
        self.forget_button.setToolTip(tr('Les associations choisies sont oubliées : la prochaine lecture propose de '
                                         'nouveau l’outil du programme'))
        self.forget_button.clicked.connect(self.forget_selected)
        row.addWidget(self.forget_button)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)
        self.reload()

    def reload(self) -> None:
        """La liste relue du fichier ; abîmé ou inaccessible : dit, et rien ne peut être oublié (rien n'est réécrit)."""
        from ..cam import ncread
        self.tree.clear()
        self.ok = True
        try:
            items = ncread.load_aliases(self.path, strict=True)
        except ValueError:
            items, self.ok = [], False
            self.state.setText(tr('Fichier des associations abîmé : {0} — il sera mis de côté au prochain choix '
                                  'retenu').format(self.path))
        except OSError as e:
            items, self.ok = [], False
            self.state.setText(tr('Fichier des associations inaccessible : {0}').format(e))
        for a in items:
            it = QTreeWidgetItem([program_label(a['programme']), target_label(a['outil'])])
            it.setData(0, ROLE, a['programme'])
            it.setToolTip(0, str(self.path))
            self.tree.addTopLevelItem(it)
        if self.ok:
            self.state.setText(tr('{0} association(s) — {1}').format(len(items), self.path) if items else
                               tr('Aucun outil retenu'))
        self._update()

    def _update(self) -> None:
        self.forget_button.setEnabled(self.ok and bool(self.tree.selectedItems()))

    def forget_selected(self) -> int:
        """Oublie les associations choisies ; rend leur nombre."""
        from ..cam import ncread
        keys = [it.data(0, ROLE) for it in self.tree.selectedItems()]
        n = 0
        try:
            for k in keys:
                n += ncread.forget(k, self.path)
        except OSError as e:
            self.reload()
            self.state.setText(tr('Fichier des associations inaccessible : {0}').format(e))
            return n
        self.reload()
        return n


class UnknownToolsDialog(QDialog):
    """À la lecture d'un programme : ses outils inconnus des bibliothèques, chacun à créer d'après le programme ou à
    remplacer par un outil existant. Non modale : fermée, les outils restent inconnus (« ? » dans le calque
    Trajectoires, où le double-clic les propose encore)."""

    def __init__(self, panel, tps):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle(tr('Outils inconnus du programme'))
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)     # fermée : libérée (et ses parcours avec)
        lay = QVBoxLayout(self)
        head = QLabel(tr('Ces outils du programme ne sont dans aucune bibliothèque : créez-les d’après le programme '
                         '(référence ou numéro, broche et avances préremplies), ou choisissez un outil existant à '
                         'leur place.'))
        head.setWordWrap(True)
        lay.addWidget(head)
        grid = QGridLayout()
        self.rows = []
        for i, tp in enumerate(tps):
            what = QLabel(program_label(getattr(tp, 'tool_info', None) or {}) + f'  ({tp.name or "—"})')
            what.setWordWrap(True)
            create = QPushButton(tr('Créer l’outil…'))
            pick = QPushButton(tr('Choisir un outil existant…'))
            state = QLabel('')
            create.clicked.connect(lambda _=False, k=i: self.create(k))
            pick.clicked.connect(lambda _=False, k=i: self.pick(k))
            for c, w in enumerate((what, create, pick, state)):
                grid.addWidget(w, i, c)
            self.rows.append((tp, create, pick, state))
        grid.setColumnStretch(0, 1)
        lay.addLayout(grid)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText(tr('Plus tard'))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def create(self, k: int, exec_dialog: bool = True):
        """Créer l'outil de la ligne `k` ; rend l'outil (ou la fenêtre sans l'ouvrir)."""
        tp = self.rows[k][0]
        got = self.panel.create_program_tool(tp, exec_dialog)
        if not exec_dialog:                                 # après la fenêtre du panneau (reliée avant)
            got.finished.connect(lambda r: r == QDialog.DialogCode.Accepted and self.solved(k))
            return got
        if got is not None:
            self.solved(k)
        return got

    def pick(self, k: int, exec_dialog: bool = True):
        """Un outil existant pour la ligne `k` ; rend l'outil (ou la fenêtre sans l'ouvrir)."""
        tp = self.rows[k][0]
        got = self.panel.choose_program_tool(tp, exec_dialog)
        if not exec_dialog:                                 # après la fenêtre du panneau (reliée avant)
            got.finished.connect(lambda r: r == QDialog.DialogCode.Accepted and self.solved(k))
            return got
        if got is not None:
            self.solved(k)
        return got

    def solved(self, k: int) -> None:
        tp, create, pick, state = self.rows[k]
        t = getattr(tp, 'tool_guess', None)
        if t is None or not getattr(tp, 'tool_source', ''):         # toujours inconnu (enregistrement en défaut)
            return
        try:
            create.setEnabled(False)
            pick.setText(tr('Changer…'))
            state.setText('✓ ' + (t.name if t is not None else ''))
        except RuntimeError:                             # fenêtre fermée (libérée) pendant le choix
            pass
