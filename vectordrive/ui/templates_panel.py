"""Panneau « Modèles FAO » (demande du 07/12 : « appliquer un modèle doit être une fenetre avec arborescence et
défilement dans une colonne, replis groupes possibles ordonnancement et manipulation complète modèles et leur
affichage »).

Il remplace le sous-menu « Appliquer un modèle d'usinage » du bouton Réglage… de la FAO : un panneau de colonne
(`modeles_fao`), son onglet dans le groupe d'onglets de sa colonne comme les autres (`show_panel` : la première fois à
droite, ensuite à la place qu'on lui a donnée), son contenu fait la première fois qu'il paraît. Ses lignes, dans un
arbre qui défile :

- vos modèles et leurs groupes, à la racine : les groupes sont les dossiers des modèles (le champ `dossier`, ceux
  créés vides compris) ; un modèle d'avant, sans dossier, reste à la racine ;
- « Mes process » : vos process (plusieurs opérations, ou marqués process : `cam_palette.is_process`) et leurs
  groupes, à part comme dans la palette — un groupe de modèles et un groupe de process du même nom sont deux groupes,
  rangés, renommés, supprimés chacun sans l'autre (`which` des fonctions de dossiers de `cam.templates`) ;
- « Fournis par les plugins » : les modèles des plugins, en lecture seule comme avant (ni renommés, ni déplacés, ni
  supprimés ; dupliqués, la copie est à vous).

Chaque groupe se replie ou se déplie, et reste comme on l'a laissé (`OPEN_KEY`). L'ordre est le vôtre : glisser-déposer
(dans un groupe, d'un groupe à l'autre, hors de tout groupe — jamais d'un côté à l'autre entre modèles et process),
↑ ↓ ou Ctrl+↑ / Ctrl+↓ (au bout d'un groupe, la ligne en sort ; contre un groupe déplié, elle y entre), « Trier par
nom » ; retenu dans le fichier `.ordre` à côté des modèles (`templates.order`). Double clic, Entrée ou ▶ : la fenêtre
« Modèle d'usinage » d'avant (`CamPanel.apply_template`), les mêmes opérations créées. Nouveau modèle (les opérations
choisies du dessin, sinon toutes), nouveau groupe, renommer (F2), dupliquer, supprimer (Suppr, après confirmation : un
modèle est un fichier, sa suppression ne se défait pas par Ctrl+Z), déplacer dans un groupe, importer et exporter
(JSON des modèles ; .ttpl de TypeEdit à l'import). Jamais un modèle n'en écrase un autre (un nom pris, ou un même
fichier : un numéro est ajouté, ou le rangement est refusé) ; une écriture qui échoue est dite, rien n'est perdu.
Affichage : les opérations de chaque modèle en sous-lignes, ses outils, sa machine ; un filtre (tous les mots, sans
casse ni accents, dans le nom, le groupe, la description, les outils et les opérations). Clic droit sur toute ligne :
les mêmes commandes, puis « Disposition › »."""
from __future__ import annotations

import json
import pathlib

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QDockWidget, QFileDialog, QInputDialog, QLabel, QLineEdit, QMenu,
                               QMessageBox, QStyle, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from .flow import PANEL_NATURAL, RowFlow

#: nom du panneau (objet du QDockWidget) : ses réglages de colonne sont sous `panneaux_colonnes/…/modeles_fao`
DOCK_NAME = 'modeles_fao'
#: réglage : les lignes dépliées (clés des groupes, des modèles aux opérations montrées), JSON
OPEN_KEY = 'fao/modeles_panneau/ouverts'
#: réglages de l'affichage : ce que montre chaque ligne de modèle (clé → réglage, valeur d'office)
SHOW = {'operations': ('fao/modeles_panneau/operations', False), 'outils': ('fao/modeles_panneau/outils', True),
        'machine': ('fao/modeles_panneau/machine', False)}
#: la clé de la ligne : 'm:<nom>' (modèle ou process), 'g:<chemin>' (groupe de modèles), 'q:<chemin>' (groupe de
#: process), 'r:' (« Mes process »), 'p:' (les modèles des plugins), 'p:<chemin>' (un de leurs dossiers),
#: 'o:<nom>' (une opération du modèle <nom>)
ROLE_KEY = Qt.ItemDataRole.UserRole
ROLE_ORIGIN = Qt.ItemDataRole.UserRole + 1     # 'utilisateur' ou 'plugin'
PLUGIN_ROOT, PROCESS_ROOT = 'p:', 'r:'
#: les deux côtés de vos modèles : 'g' (modèles, à la racine) et 'q' (process, sous « Mes process »)
ZONES = ('g', 'q')
#: format d'un fichier de plusieurs modèles exportés (un modèle seul : son JSON, comme dans `modeles_fao`)
EXPORT_FORMAT = 'vectordrive-modeles-fao'


def _tpl():
    from ..cam import templates as TPL
    return TPL


def _folder(path) -> str:
    return '/'.join(_tpl().folder_parts(path))


def _parent(path: str) -> str:
    return '/'.join(_tpl().folder_parts(path)[:-1])


def _leaf(path: str) -> str:
    parts = _tpl().folder_parts(path)
    return parts[-1] if parts else ''


def _full(folder: str, label: str) -> str:
    return f'{folder} / {label}' if folder else label


def process_check():
    """Le test de la palette (« Mes process ») : (modèle) → vrai pour un process."""
    from .cam_palette import is_process, preset_of
    from .cam_panel import presets
    kinds = {}
    for key, (_label, kind, _kw, _tk) in presets().items():
        kinds.setdefault(kind, key)
    return lambda tpl: is_process(tpl, preset_of(tpl, kinds))


def tool_names(tpl: dict) -> list[str]:
    """« T3 Fraise 2 » : les outils du modèle."""
    return [f"T{t.get('number', 0)} {t.get('name', '')}".strip() for t in tpl.get('tools') or [] if isinstance(t, dict)]


def op_label(tpl: dict, d: dict) -> str:
    """« Contour — T1 Fraise 2 — 3 mm » : une opération du modèle."""
    from ..cam import model
    kind = str(d.get('kind') or '')
    text = str(d.get('name') or '').strip() or tr(model.op_kinds().get(kind, kind))
    tool = next((t for t in tpl.get('tools') or [] if isinstance(t, dict) and t.get('id') == d.get('tool_id')), None)
    if tool is not None:
        text += f" — T{tool.get('number', 0)} {tool.get('name', '')}".rstrip()
    try:
        depth = float(d.get('depth') or 0)
    except (TypeError, ValueError):
        depth = 0.0
    if depth:
        text += f' — {depth:g} mm'
    return text


def haystack(tpl: dict, name: str) -> str:
    """Le texte où cherche le filtre : nom, groupe, description, outils, opérations, machine."""
    from .template_picker import search_fold
    parts = [name, str(tpl.get('dossier') or ''), str(tpl.get('description') or ''), str(tpl.get('machine') or ''),
             str(tpl.get('post') or '')] + tool_names(tpl)
    parts += [op_label(tpl, d) for d in tpl.get('operations') or [] if isinstance(d, dict)]
    return search_fold(' '.join(parts))


class ModelTree(QTreeWidget):
    """L'arbre des modèles : le glisser-déposer range (le panneau refait l'arbre et retient l'ordre, `move_keys`), les
    touches F2, Suppr, Entrée, Ctrl+↑ et Ctrl+↓ passent avant les raccourcis de la fenêtre quand il a la main."""

    KEYS = {(Qt.Key.Key_F2, Qt.KeyboardModifier.NoModifier): 'rename',
            (Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier): 'delete',
            (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier): 'apply',
            (Qt.Key.Key_Enter, Qt.KeyboardModifier.NoModifier): 'apply',
            (Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier): 'up',
            (Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier): 'down'}

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setExpandsOnDoubleClick(False)              # un double clic applique ; un groupe : déplié par le panneau
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def command(self, ev) -> str | None:
        mods = ev.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        return self.KEYS.get((Qt.Key(ev.key()), mods))

    def event(self, ev):
        if ev.type() == QEvent.Type.ShortcutOverride and self.command(ev):
            ev.accept()                                  # la touche est pour l'arbre, pas pour un raccourci
            return True
        return super().event(ev)

    def keyPressEvent(self, ev) -> None:
        cmd = self.command(ev)
        if cmd:
            ev.accept()
            self.panel.key_command(cmd)
            return
        super().keyPressEvent(ev)

    def startDrag(self, actions) -> None:
        self.drag_keys = self.panel.movable_keys()       # les lignes déplacées : lues une fois, pas à chaque mouvement
        try:
            super().startDrag(actions)
        finally:
            self.drag_keys = None

    def dragged(self) -> list[str]:
        keys = getattr(self, 'drag_keys', None)
        return keys if keys is not None else self.panel.movable_keys()

    def dragMoveEvent(self, ev) -> None:
        super().dragMoveEvent(ev)
        if self.panel.drop_target(self.itemAt(ev.position().toPoint()), self.dropIndicatorPosition()) is None \
                or not self.dragged():
            ev.ignore()

    def dropEvent(self, ev) -> None:
        where = self.panel.drop_target(self.itemAt(ev.position().toPoint()), self.dropIndicatorPosition())
        keys = list(self.dragged())
        ev.setDropAction(Qt.DropAction.IgnoreAction)     # l'arbre n'est pas touché par Qt : le panneau le refait
        ev.accept()
        if where is not None and keys:
            zone, folder, before = where
            QTimer.singleShot(0, self, lambda: self.panel.move_keys(keys, folder, before, zone=zone))


class TemplatesPanel(QWidget):
    """Le contenu du panneau « Modèles FAO » (voir le module)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self._busy = False                               # arbre en cours de remplissage : replis non retenus
        self._syncing = False                            # la palette refaite par nous : elle ne nous refait pas
        self._fresh = False                              # rempli à l'instant : l'apparition qui suit ne le refait pas
        self._every = None                               # les modèles lus pour le filtre (relus par `refresh`)
        self._proc = process_check()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        row = RowFlow()                                  # à la ligne quand la colonne est étroite
        row.natural = PANEL_NATURAL
        self.buttons = {}
        for key, text, tip in (
                ('apply', tr('▶ Appliquer'), tr('Appliquer le modèle au dessin (double clic, Entrée)')),
                ('new', tr('＋ Modèle'), tr('Nouveau modèle : les opérations choisies du dessin, sinon toutes')),
                ('group', tr('＋ Groupe'), tr('Nouveau groupe, dans le groupe choisi')),
                ('rename', '✎', tr('Renommer (F2)')),
                ('duplicate', '⧉', tr('Dupliquer')),
                ('delete', '✕', tr('Supprimer (Suppr)')),
                ('up', '↑', tr('Monter (Ctrl+↑) ; en tête d’un groupe : en sortir')),
                ('down', '↓', tr('Descendre (Ctrl+↓) ; en bas d’un groupe : en sortir'))):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, k=key: self.key_command(k))
            row.addWidget(b)
            self.buttons[key] = b
        more = self.more_btn = QToolButton()
        more.setText('⋯')
        more.setToolTip(tr('Déplacer, trier, importer, exporter, affichage'))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(more)
        self.more_menu.aboutToShow.connect(lambda: self.fill_menu(self.more_menu, more=True))
        more.setMenu(self.more_menu)
        row.addWidget(more)
        lay.addLayout(row)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr('Filtrer les modèles…'))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(lambda _t: self.apply_filter())
        lay.addWidget(self.filter)
        self.tree = ModelTree(self)
        self.tree.itemDoubleClicked.connect(lambda item, _c=0: self.activate(item))
        self.tree.itemExpanded.connect(lambda item: self._folded(item, True))
        self.tree.itemCollapsed.connect(lambda item: self._folded(item, False))
        self.tree.itemSelectionChanged.connect(self._sync_buttons)
        self.tree.currentItemChanged.connect(lambda _c, _p: self._sync_buttons())   # « ＋ Groupe » : selon le côté
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(lambda pos: self.menu(pos))
        lay.addWidget(self.tree, 1)
        self.note = QLabel('')
        self.note.setWordWrap(True)
        self.note.setStyleSheet('color: #868e96;')
        lay.addWidget(self.note)
        self.refresh()

    # --- réglages ------------------------------------------------------------------------------------
    def shown(self, which: str) -> bool:
        key, default = SHOW[which]
        v = self.win.settings.value(key, default)
        return v in (True, 'true') if not isinstance(v, bool) else v

    def set_shown(self, which: str, on: bool) -> None:
        self.win.settings.setValue(SHOW[which][0], bool(on))
        self.refresh()

    def opened(self) -> set:
        try:
            v = json.loads(str(self.win.settings.value(OPEN_KEY, '') or '[]'))
        except ValueError:
            return set()
        return {k for k in v if isinstance(k, str)} if isinstance(v, list) else set()

    def _save_opened(self, keys) -> None:
        self.win.settings.setValue(OPEN_KEY, json.dumps(sorted(keys), ensure_ascii=False))

    def _folded(self, item, expanded: bool) -> None:
        """Un groupe déplié ou replié par l'utilisateur : retenu (pas pendant un remplissage ni un filtre)."""
        if self._busy or self.filter.text().strip():
            return
        keys = self.opened()
        k = str(item.data(0, ROLE_KEY) or '')
        if expanded:
            keys.add(k)
        else:
            keys.discard(k)
        self._save_opened(keys)

    def _failed(self, ex) -> None:
        """Une écriture qui échoue (disque plein, fichier en lecture seule, dossier réseau perdu) : dite, rien perdu."""
        msg = tr('Écriture impossible : {0}').format(ex)
        self.note.setText(msg)
        QMessageBox.warning(self, tr('Modèles FAO'), msg)

    # --- remplissage ---------------------------------------------------------------------------------
    def items(self):
        """Toutes les lignes, parents avant enfants (jamais par un itérateur de Qt : `tree_memory.items`)."""
        from .tree_memory import items
        return items(self.tree)

    def find(self, key: str):
        return next((it for it in self.items() if it.data(0, ROLE_KEY) == key), None)

    def zone_of(self, tpl: dict) -> str:
        """'q' : un process (« Mes process ») ; 'g' : un modèle."""
        return 'q' if self._proc(tpl) else 'g'

    def which(self, zone: str):
        """Les modèles d'un côté (`which` des fonctions de dossiers de `cam.templates`)."""
        return (lambda t: self._proc(t)) if zone == 'q' else (lambda t: not self._proc(t))

    def refresh(self) -> None:
        """Refait l'arbre (relu du disque) : modèles et groupes dans l'ordre retenu, « Mes process », puis les modèles
        des plugins ; la sélection et le défilement gardés."""
        TPL = _tpl()
        self._proc = process_check()
        self._every = None
        current = [str(it.data(0, ROLE_KEY)) for it in self.tree.selectedItems()]
        scroll = self.tree.verticalScrollBar().value()
        self._busy = True
        try:
            self.tree.clear()
            users = TPL.user_templates()
            plugins = {n: t for n, t in TPL.plugin_templates().items() if n not in users}
            pos = {k: i for i, k in enumerate(TPL.order())}
            entries = {z: {'': []} for z in ZONES}

            def chain(zone: str, folder: str) -> None:
                parts = TPL.folder_parts(folder)
                for i in range(1, len(parts) + 1):
                    path = '/'.join(parts[:i])
                    if path not in entries[zone]:
                        entries[zone].setdefault('/'.join(parts[:i - 1]), []).append((f'{zone}:{path}', parts[i - 1],
                                                                                       True))
                        entries[zone][path] = []
            for f in TPL.empty_folders():                # créés vides : des groupes de modèles (comme la palette)
                chain('g', f)
            for name, t in users.items():
                z, f = self.zone_of(t), _folder(t.get('dossier'))
                chain(z, f)
                entries[z][f].append(('m:' + name, TPL.label_of(t), False))
            opened = self.opened()
            big = len(pos) + 1

            def fill(parent, zone: str, folder: str) -> None:
                rows = sorted(entries[zone].get(folder, []), key=lambda e: (pos.get(e[0], big), not e[2],
                                                                            e[1].lower()))
                for key, label, is_group in rows:
                    if is_group:
                        g = self._group_item(parent, key, label, 'utilisateur')
                        fill(g, zone, key[2:])
                        g.setText(0, f'{label}  ({self._count(g)})')
                    else:
                        self._model_item(parent, key[2:], users[key[2:]], 'utilisateur')
            root = self.tree.invisibleRootItem()
            fill(root, 'g', '')
            if len(entries['q']) > 1 or entries['q']['']:
                r = self._group_item(root, PROCESS_ROOT, tr('Mes process'), 'utilisateur')
                r.setFlags(r.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
                fill(r, 'q', '')
                r.setText(0, f"{tr('Mes process')}  ({self._count(r)})")
            if plugins:
                proot = self._group_item(root, PLUGIN_ROOT, tr('Fournis par les plugins'), 'plugin')
                nodes = {'': proot}

                def node(folder: str):
                    if folder not in nodes:
                        nodes[folder] = self._group_item(node(_parent(folder)), PLUGIN_ROOT + folder, _leaf(folder),
                                                         'plugin')
                    return nodes[folder]
                for name, t in sorted(plugins.items(), key=lambda kv: kv[0].lower()):
                    self._model_item(node(_folder(t.get('dossier'))), name, t, 'plugin')
                for f, g in nodes.items():
                    g.setText(0, f"{tr('Fournis par les plugins') if not f else _leaf(f)}  ({self._count(g)})")
            for it in self.items():
                if it.childCount():
                    it.setExpanded(str(it.data(0, ROLE_KEY)) in opened)
            sel = [it for it in (self.find(k) for k in current) if it is not None]
            for it in sel:
                it.setSelected(True)
            if sel:
                self.tree.setCurrentItem(sel[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
        finally:
            self._busy = False
        self.apply_filter()
        self._sync_buttons()
        self.tree.verticalScrollBar().setValue(scroll)

    def _count(self, group) -> int:
        """Le nombre de modèles du groupe (sous-groupes compris)."""
        n = 0
        stack = [group.child(i) for i in range(group.childCount())]
        while stack:
            it = stack.pop()
            if str(it.data(0, ROLE_KEY)).startswith('m:'):
                n += 1
            elif not str(it.data(0, ROLE_KEY)).startswith('o:'):
                stack.extend(it.child(i) for i in range(it.childCount()))
        return n

    def _group_item(self, parent, key: str, label: str, origin: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem(parent, [label])
        it.setData(0, ROLE_KEY, key)
        it.setData(0, ROLE_ORIGIN, origin)
        it.setIcon(0, self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if origin == 'utilisateur':
            flags |= Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
        it.setFlags(flags)
        return it

    def _model_item(self, parent, name: str, tpl: dict, origin: str) -> QTreeWidgetItem:
        TPL = _tpl()
        text = TPL.label_of(tpl) if origin == 'utilisateur' else name
        tools = tool_names(tpl)
        if self.shown('outils') and tools:
            text += f'  — {tools[0]}' + (f' (+{len(tools) - 1})' if len(tools) > 1 else '')
        machine = str(tpl.get('machine') or tpl.get('post') or '')
        if self.shown('machine') and machine:
            text += f'  [{machine}]'
        it = QTreeWidgetItem(parent, [text])
        it.setData(0, ROLE_KEY, 'm:' + name)
        it.setData(0, ROLE_ORIGIN, origin)
        from . import icons
        it.setIcon(0, icons.icon('new_from_template'))
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if origin == 'utilisateur':
            flags |= Qt.ItemFlag.ItemIsDragEnabled
        it.setFlags(flags)
        ops = [d for d in tpl.get('operations') or [] if isinstance(d, dict)]
        tip = [str(tpl.get('description') or name), tr('{0} opération(s), {1} outil(s)').format(len(ops), len(tools))]
        tip += ['• ' + op_label(tpl, d) for d in ops]
        if machine:
            tip.append(tr('Machine : {0}').format(machine))
        if origin == 'plugin':
            tip.append(tr('Fourni par un plugin : en lecture seule (dupliquez-le pour le modifier)'))
        it.setToolTip(0, '\n'.join(tip))
        if self.shown('operations'):
            for d in ops:
                o = QTreeWidgetItem(it, [op_label(tpl, d)])
                o.setData(0, ROLE_KEY, 'o:' + name)
                o.setData(0, ROLE_ORIGIN, origin)
                o.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
        return it

    # --- filtre --------------------------------------------------------------------------------------
    def apply_filter(self) -> None:
        """Seuls les modèles qui ont tous les mots du filtre (et leurs groupes, dépliés) ; vide : tout, les replis
        retenus."""
        from .template_picker import search_fold
        words = search_fold(self.filter.text()).split()
        if not words:
            self._every = None
        elif self._every is None:                        # lus une fois pour tout le filtrage, pas à chaque touche
            self._every = {n: t for n, (_o, t) in _tpl().all_templates().items()}
        every = self._every or {}
        self._busy = True
        try:
            def walk(it, inherited: bool) -> bool:
                key = str(it.data(0, ROLE_KEY) or '')
                if key.startswith('o:'):
                    it.setHidden(False)
                    return True
                if key.startswith('m:'):
                    t = every.get(key[2:], {})
                    ok = inherited or not words or all(w in haystack(t, key[2:]) for w in words)
                    for i in range(it.childCount()):
                        walk(it.child(i), True)
                    it.setHidden(not ok)
                    return ok
                own = bool(words) and all(w in search_fold(it.text(0)) for w in words)
                seen = False
                for i in range(it.childCount()):
                    seen = walk(it.child(i), inherited or own) or seen
                ok = not words or inherited or own or seen
                it.setHidden(not ok)
                if words and seen:
                    it.setExpanded(True)
                return ok
            root = self.tree.invisibleRootItem()
            for i in range(root.childCount()):
                walk(root.child(i), False)
            if not words:
                opened = self.opened()
                for it in self.items():
                    if it.childCount():
                        it.setExpanded(str(it.data(0, ROLE_KEY)) in opened)
        finally:
            self._busy = False
        self._sync_buttons()                             # une ligne choisie vient d'être cachée, ou de revenir

    # --- lignes choisies -----------------------------------------------------------------------------
    @staticmethod
    def key_of(it) -> str:
        """La clé de la ligne ; une opération : celle de son modèle."""
        k = str(it.data(0, ROLE_KEY) or '')
        return 'm:' + k[2:] if k.startswith('o:') else k

    @staticmethod
    def seen(it) -> bool:
        """La ligne n'est pas cachée par le filtre (ni elle, ni son modèle, ni son groupe)."""
        while it is not None:
            if it.isHidden():
                return False
            it = it.parent()
        return True

    def selected_keys(self) -> list[str]:
        """Les lignes choisies, celles que le filtre cache exceptées : aucune commande ne vise ce qu'on ne voit pas
        (Supprimer efface les fichiers). Elles redeviennent choisies quand le filtre est effacé."""
        out = []
        for it in self.items():
            if it.isSelected() and self.seen(it):
                k = self.key_of(it)
                if k not in out:
                    out.append(k)
        cur = self.tree.currentItem()
        if not out and cur is not None and self.seen(cur):
            out.append(self.key_of(cur))
        return out

    def origin(self, key: str) -> str:
        it = self.find(key)
        return str(it.data(0, ROLE_ORIGIN) or '') if it is not None else ''

    def zone_of_key(self, key: str) -> str | None:
        """Le côté d'une ligne de vos modèles ('g' ou 'q'), None ailleurs."""
        if key[:2] in ('g:', 'q:'):
            return key[0]
        if key == PROCESS_ROOT:
            return 'q'
        if key.startswith('m:'):
            t = _tpl().user_templates().get(key[2:])
            return self.zone_of(t) if t is not None else None
        return None

    def movable_keys(self) -> list[str]:
        """Les lignes choisies qui se rangent : vos modèles et vos groupes (pas ceux d'un groupe choisi aussi)."""
        TPL = _tpl()
        users = TPL.user_templates()
        keys = [k for k in self.selected_keys() if self.origin(k) == 'utilisateur' and k[:2] in ('m:', 'g:', 'q:')
                and (not k.startswith('m:') or k[2:] in users)]
        groups = [(k[0], k[2:]) for k in keys if k[:2] in ('g:', 'q:')]

        def inside(k: str) -> bool:
            if k[:2] in ('g:', 'q:'):
                return any(z == k[0] and g != k[2:] and TPL._in(k[2:], g) for z, g in groups)
            t = users[k[2:]]
            f = _folder(t.get('dossier'))
            return bool(f) and any(z == self.zone_of(t) and TPL._in(f, g) for z, g in groups)
        return [k for k in keys if not inside(k)]

    def location(self, it) -> tuple | None:
        """(côté, groupe) où est la ligne ('' : la racine de son côté) ; None : chez les plugins."""
        p = it.parent()
        if p is None:
            return 'g', ''
        k = str(p.data(0, ROLE_KEY) or '')
        if k == PROCESS_ROOT:
            return 'q', ''
        return (k[0], k[2:]) if k[:2] in ('g:', 'q:') else None

    def current_folder(self, zone: str = 'g') -> str:
        """Le groupe de la ligne choisie, s'il est du côté `zone` : le groupe lui-même, ou celui du modèle ('' : la
        racine de ce côté)."""
        cur = self.tree.currentItem()
        if cur is None or cur.data(0, ROLE_ORIGIN) != 'utilisateur':
            return ''
        k = self.key_of(cur)
        if k[:2] in ('g:', 'q:'):
            return k[2:] if k[0] == zone else ''
        loc = self.location(cur)
        return loc[1] if loc is not None and loc[0] == zone else ''

    def current_zone(self) -> str | None:
        """Le côté de la ligne courante : 'g' (modèles, ou rien de choisi), 'q' (« Mes process »), None (plugins)."""
        cur = self.tree.currentItem()
        if cur is None:
            return 'g'
        k = self.key_of(cur)
        if k == PROCESS_ROOT or k[:2] in ('g:', 'q:'):
            return 'q' if k == PROCESS_ROOT else k[0]
        loc = self.location(cur)
        return loc[0] if loc is not None else None

    def folders(self, zone: str) -> list[str]:
        """Les groupes d'un côté, tels que l'arbre les montre."""
        keys = (str(it.data(0, ROLE_KEY)) for it in self.items())
        return [k[2:] for k in keys if k.startswith(zone + ':')]

    def group_taken(self, zone: str, path: str, old: str | None = None) -> bool:
        """Un autre groupe de ce côté porte-t-il déjà ce chemin (casse ignorée, comme les fichiers sous Windows) ?"""
        p = _folder(path).casefold()
        return any(f.casefold() == p and f != old for f in self.folders(zone))

    def group_clashes(self, zone: str, old: str, path: str) -> list[str]:
        """Les modèles du groupe `old` (de son côté) qui ne pourraient pas aller dans `path` : un nom, ou un fichier,
        déjà pris là-bas. Vide : le groupe passe en entier ; sinon rien n'est déplacé (jamais une partie seulement)."""
        return _tpl().folder_clashes(old, path, which=self.which(zone))

    def group_refusal(self, old: str, names: list) -> str:
        TPL = _tpl()
        users = TPL.user_templates()
        labels = [TPL.label_of(users[n]) if n in users else n for n in names]
        return tr('Groupe « {0} » laissé en place : déjà un modèle du même nom là-bas ({1}).').format(
            _leaf(old), ', '.join(labels))

    def select(self, key: str) -> None:
        it = self.find(key)
        if it is None:
            return
        self.tree.clearSelection()
        p = it.parent()
        while p is not None:
            p.setExpanded(True)
            p = p.parent()
        it.setSelected(True)
        self.tree.setCurrentItem(it)
        self.tree.scrollToItem(it)

    def _sync_buttons(self) -> None:
        keys = self.selected_keys()
        user = [k for k in keys if self.origin(k) == 'utilisateur' and k != PROCESS_ROOT]
        models = [k for k in keys if k.startswith('m:')]
        self.buttons['apply'].setEnabled(bool(models))
        self.buttons['group'].setEnabled(self.current_zone() != 'q')     # un groupe de process : en rangeant
        self.buttons['rename'].setEnabled(len(user) == 1)
        self.buttons['duplicate'].setEnabled(bool(models))
        self.buttons['delete'].setEnabled(bool(user))
        self.buttons['up'].setEnabled(bool(user))
        self.buttons['down'].setEnabled(bool(user))

    def _changed(self) -> None:
        """Les modèles ont changé : la palette FAO refaite (sans qu'elle nous refasse), puis l'arbre."""
        pal = getattr(self.win, 'cam_palette', None)
        if pal is not None:
            self._syncing = True
            try:
                pal.refresh()
            finally:
                self._syncing = False
        self.refresh()

    # --- ordre ---------------------------------------------------------------------------------------
    def displayed_keys(self) -> list[str]:
        """Vos groupes et modèles dans l'ordre de l'arbre (l'ordre à retenir)."""
        return [str(it.data(0, ROLE_KEY)) for it in self.items()
                if it.data(0, ROLE_ORIGIN) == 'utilisateur' and str(it.data(0, ROLE_KEY))[:2] in ('m:', 'g:', 'q:')]

    def siblings(self, it) -> list:
        """Les voisines rangeables de la ligne (ni « Mes process », ni les plugins)."""
        p = it.parent() or self.tree.invisibleRootItem()
        return [c for c in (p.child(i) for i in range(p.childCount()))
                if c.data(0, ROLE_ORIGIN) == 'utilisateur' and str(c.data(0, ROLE_KEY))[:2] in ('m:', 'g:', 'q:')]

    def drop_target(self, target, where) -> tuple | None:
        """(côté, groupe, clé de la ligne devant laquelle déposer ou None : à la fin) d'un dépôt sur `target` ;
        None : refusé (chez les plugins)."""
        P = QAbstractItemView.DropIndicatorPosition
        if target is None or where == P.OnViewport:
            return 'g', '', None
        if str(target.data(0, ROLE_KEY) or '').startswith('o:'):
            target, where = target.parent(), P.BelowItem
        if target.data(0, ROLE_ORIGIN) != 'utilisateur':
            return None
        key = str(target.data(0, ROLE_KEY))
        if key == PROCESS_ROOT:
            return ('g', '', None) if where == P.AboveItem else ('q', '', None)
        if key[:2] in ('g:', 'q:') and where == P.OnItem:
            return key[0], key[2:], None
        loc = self.location(target)
        if loc is None:
            return None
        if where == P.AboveItem:
            return loc[0], loc[1], key
        sib = self.siblings(target)
        i = sib.index(target)
        return loc[0], loc[1], (str(sib[i + 1].data(0, ROLE_KEY)) if i + 1 < len(sib) else None)

    def move_keys(self, keys: list, folder: str, before: str | None = None, zone: str = 'g') -> list[str]:
        """Range les lignes `keys` dans le groupe `folder` du côté `zone` ('' : sa racine), devant la ligne `before`
        (None : à la fin) ; l'ordre est retenu. Refusés : une ligne de l'autre côté, un groupe dans lui-même ou sur
        un groupe du même nom, un modèle dont le nom (ou le fichier) est pris là-bas. Rend les nouvelles clés."""
        TPL = _tpl()
        folder = _folder(folder)
        self.refresh()                                   # relu du disque : l'ordre retenu est celui d'aujourd'hui
        users = TPL.user_templates()
        TPL.set_order(self.displayed_keys())
        new_keys, refused, side, clashes = [], [], [], []
        try:
            for k in keys:
                if k.startswith('m:'):
                    t = users.get(k[2:])
                    if t is None:
                        continue
                    if self.zone_of(t) != zone:
                        side.append(TPL.label_of(t))
                        continue
                    new = TPL.set_folder(k[2:], folder)
                    if new is None:
                        refused.append(TPL.label_of(t))
                        continue
                    new_keys.append('m:' + new)
                elif k[:2] in ('g:', 'q:'):
                    old = k[2:]
                    path = '/'.join(TPL.folder_parts(folder) + [_leaf(old)])
                    if k[0] != zone:
                        side.append(_leaf(old))
                        continue
                    if TPL._in(folder, old) or (path != old and self.group_taken(zone, path, old)):
                        refused.append(_leaf(old))
                        continue
                    taken = self.group_clashes(zone, old, path) if path != old else []
                    if taken:
                        clashes.append((old, taken))
                        continue
                    if path != old:
                        TPL.rename_folder(old, path, which=self.which(zone), order_prefix=zone + ':')
                        self._open_renamed(zone + ':', old, path)
                    new_keys.append(f'{zone}:{path}')
        except OSError as ex:
            self._failed(ex)
            failed = True
        else:
            failed = False
        if new_keys:
            lst = [x for x in TPL.order() if x not in new_keys]
            at = lst.index(before) if before in lst else len(lst)
            lst[at:at] = new_keys
            TPL.set_order(lst)
        notes = []
        if refused:
            notes.append(tr('Déjà un modèle ou un groupe de ce nom là-bas, laissé en place : {0}').format(
                ', '.join(refused)))
        if side:
            notes.append(tr('Les modèles et les process sont rangés à part : un modèle ne va pas dans « Mes process », '
                            'ni un process parmi les modèles. Laissé en place : {0}').format(', '.join(side)))
        for old, taken in clashes:
            notes.append(self.group_refusal(old, taken))
        if notes and not failed:
            self.note.setText('\n'.join(notes))
        self._changed()
        if new_keys:
            self.select(new_keys[0])
        return new_keys

    def _open_renamed(self, prefix: str, old: str, new: str) -> None:
        """Les replis d'un groupe renommé ou déplacé (et de ses sous-groupes) le suivent."""
        TPL = _tpl()
        keys = set()
        for k in self.opened():
            if k.startswith(prefix) and TPL._in(k[len(prefix):], old):
                k = prefix + (new + k[len(prefix) + len(_folder(old)):]).strip('/')
            keys.add(k)
        self._save_opened(keys)

    def move(self, delta: int, key: str | None = None) -> str | None:
        """Monte (-1) ou descend (+1) la ligne choisie parmi ses voisines ; en tête (en bas) d'un groupe, elle en
        sort, devant (après) lui ; contre un groupe déplié, elle y entre, à la fin (en tête). Rend sa nouvelle clé."""
        TPL = _tpl()
        key = key or next(iter(self.movable_keys()), None)
        if not key:
            return None
        self.refresh()                                   # relu du disque
        it = self.find(key)
        loc = self.location(it) if it is not None else None
        if loc is None:
            return None
        sib = self.siblings(it)
        if it not in sib:
            return None
        j = sib.index(it) + delta
        if 0 <= j < len(sib):
            other = sib[j]
            ok = str(other.data(0, ROLE_KEY))
            if ok[:2] in ('g:', 'q:') and other.isExpanded():   # contre un groupe déplié : dedans
                kids = self.siblings(other.child(0)) if other.childCount() else []
                first = str(kids[0].data(0, ROLE_KEY)) if kids and delta > 0 else None
                return next(iter(self.move_keys([key], ok[2:], first, zone=ok[0])), None)
            lst = [x for x in self.displayed_keys() if x != key]
            at = lst.index(ok) + (1 if delta > 0 else 0)
            lst.insert(at, key)
            TPL.set_order(lst)
            self.refresh()
            self.select(key)
            return key
        parent = it.parent()
        if parent is None or parent.data(0, ROLE_KEY) == PROCESS_ROOT:    # au bout de la racine de son côté
            return key
        outer = self.location(parent)
        if delta < 0:
            before = str(parent.data(0, ROLE_KEY))
        else:
            psib = self.siblings(parent)
            k = psib.index(parent)
            before = str(psib[k + 1].data(0, ROLE_KEY)) if k + 1 < len(psib) else None
        return next(iter(self.move_keys([key], outer[1], before, zone=outer[0])), None)

    def sort_by_name(self, key: str | None = None) -> None:
        """Les voisines de la ligne choisie (le contenu du groupe choisi) triées par nom : groupes, puis modèles."""
        TPL = _tpl()
        key = key or next(iter(self.selected_keys()), None)
        self.refresh()
        it = self.find(key) if key else None
        if it is None:
            parent = self.tree.invisibleRootItem()
        elif str(it.data(0, ROLE_KEY))[:2] in ('g:', 'q:', 'r:') and it.isExpanded():
            parent = it
        else:
            parent = it.parent() or self.tree.invisibleRootItem()
        kids = [parent.child(i) for i in range(parent.childCount())]
        names = [str(k.data(0, ROLE_KEY)) for k in kids if k.data(0, ROLE_ORIGIN) == 'utilisateur'
                 and str(k.data(0, ROLE_KEY))[:2] in ('m:', 'g:', 'q:')]
        lst = self.displayed_keys()
        spots = sorted(lst.index(k) for k in names if k in lst)
        users = TPL.user_templates()

        def label(k: str) -> str:
            return _leaf(k[2:]) if k[:2] in ('g:', 'q:') else TPL.label_of(users.get(k[2:]) or {'name': k[2:]})
        ordered = sorted(names, key=lambda k: (k.startswith('m:'), label(k).lower()))
        for at, k in zip(spots, ordered):
            lst[at] = k
        TPL.set_order(lst)
        self.refresh()

    # --- commandes -----------------------------------------------------------------------------------
    def key_command(self, cmd: str) -> None:
        """Une commande d'un bouton ou d'une touche de l'arbre."""
        {'apply': lambda: self.apply(), 'new': lambda: self.new_template(), 'group': lambda: self.new_group(),
         'rename': lambda: self.rename(), 'duplicate': lambda: self.duplicate(), 'delete': lambda: self.delete(),
         'up': lambda: self.move(-1), 'down': lambda: self.move(1)}[cmd]()

    def activate(self, item) -> None:
        """Double clic : un groupe se replie ou se déplie, un modèle (ou une de ses opérations) s'applique."""
        key = self.key_of(item)
        if key.startswith('m:'):
            self.apply(key)
        elif item.childCount():
            item.setExpanded(not item.isExpanded())

    def apply(self, key: str | None = None, **kw) -> list:
        """Applique le modèle choisi, comme le sous-menu d'avant : `CamPanel.apply_template` (sa fenêtre, d'office ;
        `exec_dialog=False` et ses autres choix passent tels quels). Rend son compte rendu."""
        key = key or next((k for k in self.selected_keys() if k.startswith('m:')), None)
        if not key or not key.startswith('m:'):
            return []
        return self.win.cam_panel.apply_template(key[2:], **kw)

    def _free_name(self, folder: str, label: str, prefixed: bool = True) -> str:
        """Un nom libre (`label` dans `folder`, ou `label` seul) : ni pris par un modèle, ni par son fichier (le
        fichier est tiré du nom : `templates._clash`) ; sinon suivi d'un numéro."""
        TPL = _tpl()
        users = TPL.user_templates()

        def make(lab: str) -> str:
            return _full(folder, lab) if prefixed else lab
        name, n = make(label), 2
        while name in users or TPL._clash(name):
            name = make(f'{label} ({n})')
            n += 1
        return name

    def _insert_after(self, key: str, new_key: str) -> None:
        TPL = _tpl()
        self.refresh()
        lst = [x for x in self.displayed_keys() if x != new_key]
        at = lst.index(key) + 1 if key in lst else len(lst)
        lst.insert(at, new_key)
        TPL.set_order(lst)

    def new_template(self, name: str | None = None, description: str = '') -> str | None:
        """Nouveau modèle, dans le groupe choisi (de son côté : modèle ou process) : les opérations choisies dans la
        liste des opérations du dessin, sinon toutes (et leurs outils). Sans `name`, le demande. Rend son nom (None :
        rien d'enregistré)."""
        from ..cam import model
        TPL = _tpl()
        cp = self.win.cam_panel
        s = cp.setup()
        if not s.operations:
            self.note.setText(tr('Aucune opération dans le dessin : rien à enregistrer.'))
            return None
        rows = sorted({i.row() for i in cp.ops.selectedIndexes() if i.row() < len(s.operations)})
        if name is None:
            name, ok = QInputDialog.getText(self, tr('Nouveau modèle'), tr('Nom du modèle') + (
                tr(' ({0} opération(s) choisie(s))').format(len(rows)) if rows else ''))
            if not ok or not name.strip():
                return None
        label = name.strip().replace(' / ', ' - ')
        one = model.CamSetup.from_dict(s.to_dict())
        if rows:
            keep = {s.operations[r].id for r in rows}
            one.operations = [o for o in one.operations if o.id in keep]
        tpl = TPL.from_setup(one, label, description)
        folder = self.current_folder(self.zone_of(tpl))
        full = self._free_name(folder, label)
        tpl['name'], tpl['dossier'] = full, folder
        cur = self.tree.currentItem()                    # juste après le modèle choisi, sinon à la fin du groupe
        near = self.key_of(cur) if cur is not None and cur.data(0, ROLE_ORIGIN) == 'utilisateur' else ''
        try:
            TPL.save_user(tpl)
        except OSError as ex:
            self._failed(ex)
            return None
        self._insert_after(near if near.startswith('m:') else '', 'm:' + full)
        self.note.setText(tr('Modèle « {0} » enregistré : {1} opération(s)').format(label, len(one.operations)))
        self._changed()
        self.select('m:' + full)
        return full

    def new_group(self, name: str | None = None, parent: str | None = None) -> str | None:
        """Nouveau groupe de modèles dans `parent` (d'office : le groupe de modèles choisi), déplié. Rend son chemin
        (None : rien). (Un groupe de process naît d'un process rangé : un groupe vide est un groupe de modèles.)"""
        TPL = _tpl()
        if parent is None and self.current_zone() == 'q':
            self.note.setText(tr('Un groupe de process se crée en rangeant un process : « Déplacer dans un groupe… », '
                                 'puis un nom de groupe neuf.'))
            return None
        parent = self.current_folder('g') if parent is None else _folder(parent)
        if name is None:
            name, ok = QInputDialog.getText(self, tr('Nouveau groupe'), tr('Nom du groupe'))
            if not ok:
                return None
        leaf = str(name or '').replace('/', '-').strip()
        if not leaf:
            return None
        path = '/'.join(TPL.folder_parts(parent) + [leaf])
        same = next((f for f in self.folders('g') if f.casefold() == path.casefold()), None)
        if same is not None:
            self.note.setText(tr('Le groupe « {0} » existe déjà.').format(_leaf(same)))
            self.select('g:' + same)
            return same
        try:
            TPL.add_folder(path)
        except OSError as ex:
            self._failed(ex)
            return None
        self._save_opened(self.opened() | {'g:' + path} | ({'g:' + parent} if parent else set()))
        self._changed()
        self.select('g:' + path)
        return path

    def rename(self, key: str | None = None, label: str | None = None) -> str | None:
        """Renomme le modèle ou le groupe choisi (dans son groupe). Sans `label`, le demande. Rend sa nouvelle clé
        (None : rien, ou le nom déjà pris)."""
        TPL = _tpl()
        key = key or next(iter(self.selected_keys()), None)
        if not key or self.origin(key) != 'utilisateur' or key[:2] not in ('m:', 'g:', 'q:'):
            return None
        if key.startswith('m:'):
            tpl = TPL.user_templates().get(key[2:])
            if tpl is None:
                return None
            current = TPL.label_of(tpl)
        else:
            current = _leaf(key[2:])
        if label is None:
            label, ok = QInputDialog.getText(self, tr('Renommer'), tr('Nouveau nom'), text=current)
            if not ok:
                return None
        label = str(label or '').strip()
        if not label or label == current:
            return None
        try:
            if key.startswith('m:'):
                new = TPL.rename_template(key[2:], label)
                if new is None:
                    self.note.setText(tr('Un modèle porte déjà ce nom dans ce groupe.'))
                    return None
                new_key = 'm:' + new
            else:
                zone, old = key[0], key[2:]
                path = '/'.join(TPL.folder_parts(_parent(old)) + [label.replace('/', '-')])
                if self.group_taken(zone, path, old):
                    self.note.setText(tr('Le groupe « {0} » existe déjà.').format(label))
                    return None
                taken = self.group_clashes(zone, old, path)
                if taken:                                # tout ou rien : jamais une partie du groupe renommée
                    self.note.setText(self.group_refusal(old, taken))
                    return None
                TPL.rename_folder(old, path, which=self.which(zone), order_prefix=zone + ':')
                self._open_renamed(zone + ':', old, path)
                new_key = f'{zone}:{path}'
        except OSError as ex:
            self._failed(ex)
            self._changed()
            return None
        self._changed()
        self.select(new_key)
        return new_key

    def duplicate(self, keys: list | None = None) -> list[str]:
        """Copie des modèles choisis, juste après eux (celle d'un modèle d'un plugin : à vous, à la racine). Rend
        les noms des copies."""
        TPL = _tpl()
        every = TPL.all_templates()
        out = []
        try:
            for k in keys if keys is not None else self.selected_keys():
                if not k.startswith('m:') or k[2:] not in every:
                    continue
                origin = every[k[2:]][0]
                from .template_edit import copy_label
                new = TPL.copy_of(k[2:], copy_label(k[2:]))   # la règle de la colonne (14/12)
                name = new['name']
                TPL.save_user(new)
                self._insert_after(k if origin == 'utilisateur' else '', 'm:' + name)
                out.append(name)
        except OSError as ex:
            self._failed(ex)
        if out:
            self._changed()
            self.select('m:' + out[-1])
        return out

    def edit(self, key: str | None = None, index: int | None = None, **kw) -> str | None:
        """« Modifier… » (14/12) : le modèle choisi dans son formulaire ou sa fenêtre « Modifier le modèle » ; sur une
        ligne d'opération (affichage « Opérations de chaque modèle ») : le formulaire de cette opération ; un modèle
        d'un plugin : sa copie (`template_edit.edit_template`). Rend le nom enregistré, choisi dans l'arbre."""
        if key is None:
            models = [k for k in self.selected_keys() if k.startswith('m:')]
            if len(models) != 1:
                return None
            key = models[0]
            cur = self.tree.currentItem()
            if index is None and cur is not None and str(cur.data(0, ROLE_KEY) or '') == 'o:' + key[2:] \
                    and cur.parent() is not None:
                index = cur.parent().indexOfChild(cur)
        if not key.startswith('m:'):
            return None
        from .template_edit import edit_template
        new = edit_template(self.win, key[2:], index=index, **kw)
        if new:
            self.refresh()
            self.select('m:' + new)
        return new

    def delete(self, keys: list | None = None, confirm: bool = True) -> int:
        """Supprime vos modèles, process et groupes choisis (un groupe : avec ce qu'il contient de son côté — un
        groupe de modèles n'emporte pas les process d'un dossier du même nom), après confirmation (Non d'office) :
        les fichiers sont effacés, Ctrl+Z ne les rend pas. Rend le nombre de modèles supprimés."""
        TPL = _tpl()
        users = TPL.user_templates()
        keys = [k for k in (keys if keys is not None else self.selected_keys())
                if (k[:2] in ('g:', 'q:') and k[2:]) or (k.startswith('m:') and k[2:] in users)]
        groups = [(k[0], k[2:]) for k in keys if k[:2] in ('g:', 'q:')]

        def in_groups(t: dict) -> bool:
            f = _folder(t.get('dossier'))
            return bool(f) and any(z == self.zone_of(t) and TPL._in(f, g) for z, g in groups)
        models = [k[2:] for k in keys if k.startswith('m:') and not in_groups(users[k[2:]])]
        victims = set(models) | {n for n, t in users.items() if in_groups(t)}
        if not groups and not models:
            return 0
        n_proc = sum(1 for n in victims if self._proc(users[n]))
        if confirm:
            text = tr('Supprimer {0} modèle(s), {1} process et {2} groupe(s) ? Les fichiers sont effacés : Ctrl+Z ne '
                      'les rend pas.').format(len(victims) - n_proc, n_proc, len(groups))
            yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
            if QMessageBox.question(self, tr('Supprimer'), text, yes | no, no) != yes:
                return 0
        n = 0
        try:
            for z, g in groups:
                n += TPL.delete_folder(g, which=self.which(z))
            for m in models:
                n += TPL.delete_user(m)
        except OSError as ex:
            self._failed(ex)                             # sa note reste : elle dit ce qui n'a pas pu être effacé
        else:
            self.note.setText(tr('{0} modèle(s) supprimé(s)').format(n))
        self._changed()
        return n

    def move_to_group(self, keys: list | None = None, folder: str | None = None) -> list[str]:
        """Range les lignes choisies dans un groupe de leur côté (demandé sans `folder`, un nom neuf crée le groupe ;
        '' : la racine), à la fin."""
        keys = keys if keys is not None else self.movable_keys()
        zone = next((z for z in (self.zone_of_key(k) for k in keys) if z), None)
        if not keys or zone is None:
            return []
        if folder is None:
            root = tr('(racine)')
            names = [root] + sorted(self.folders(zone), key=str.lower)
            got, ok = QInputDialog.getItem(self, tr('Déplacer dans un groupe'), tr('Groupe'), names, 0, True)
            if not ok:
                return []
            folder = '' if got == root else _folder(got)
            folder = next((f for f in self.folders(zone) if f.casefold() == folder.casefold()), folder)
        return self.move_keys(keys, folder, None, zone=zone)

    def expand_all(self, on: bool) -> None:
        """Tous les groupes dépliés (ou repliés), retenu."""
        keys = set()
        for it in self.items():
            if it.childCount():
                it.setExpanded(on)
                if on:
                    keys.add(str(it.data(0, ROLE_KEY)))
        self._save_opened(keys)

    # --- import, export ------------------------------------------------------------------------------
    def import_files(self, paths: list | None = None) -> list[str]:
        """Modèles lus dans des fichiers : JSON d'un modèle (celui de `modeles_fao`, ou d'un export) ou de plusieurs
        (`EXPORT_FORMAT`) ; .ttpl de TypeEdit (comme `CamPanel.import_ttpl`). Rangés dans leur groupe, sinon dans le
        groupe choisi ; un nom (ou un fichier) déjà pris est suivi d'un numéro. Rend les noms enregistrés."""
        TPL = _tpl()
        if paths is None:
            paths, _f = QFileDialog.getOpenFileNames(self, tr('Importer des modèles'), '',
                                                     tr('Modèles FAO (*.json *.ttpl)'))
        out, bad, failed = [], [], False
        try:
            for p in paths or []:
                p = pathlib.Path(p)
                if p.suffix.lower() == '.ttpl':
                    from ..cam import ttpl as TT
                    try:
                        tpl = TT.read(str(p))
                    except (OSError, ValueError):            # fichier illisible : les autres continuent
                        bad.append(p.name)
                        continue
                    tpl['dossier'] = self.win.cam_panel.TTPL_FOLDER      # rangé à part, comme `import_ttpl`
                    tpl['name'] = self._free_name('', 'TypeEdit : ' + str(tpl['name']), prefixed=False)
                    TPL.save_user(tpl)
                    out.append(tpl['name'])
                    continue
                try:
                    data = json.loads(p.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    bad.append(p.name)
                    continue
                if isinstance(data, dict) and isinstance(data.get('modeles'), list):
                    data = data['modeles']
                for tpl in data if isinstance(data, list) else [data]:
                    if not (isinstance(tpl, dict) and tpl.get('name') and isinstance(tpl.get('operations'), list)):
                        bad.append(p.name)
                        continue
                    if 'dossier' in tpl:
                        folder, label = _folder(tpl.get('dossier')), TPL.label_of(tpl)
                    else:
                        folder, label = self.current_folder(self.zone_of(tpl)), str(tpl['name']).replace(' / ', ' - ')
                    name = self._free_name(folder, label)
                    TPL.save_user(dict(tpl, name=name, dossier=folder))
                    out.append(name)
        except OSError as ex:                            # une écriture qui échoue : dite, l'import s'arrête là
            self._failed(ex)
            failed = True
        if not failed:
            self.note.setText(tr('{0} modèle(s) importé(s)').format(len(out)) + (
                tr(' ; illisibles : {0}').format(', '.join(sorted(set(bad)))) if bad else ''))
        self._changed()
        return out

    def export(self, keys: list | None = None, path: str | None = None) -> pathlib.Path | None:
        """Les modèles choisis (ceux des groupes choisis compris, de leur côté) dans un fichier JSON : un modèle seul
        tel quel, plusieurs en `EXPORT_FORMAT`. Rend le chemin écrit."""
        TPL = _tpl()
        every = TPL.all_templates()
        users = TPL.user_templates()
        names = []
        for k in keys if keys is not None else self.selected_keys():
            if k.startswith('m:') and k[2:] in every:
                names.append(k[2:])
            elif k[:2] in ('g:', 'q:'):
                names += [n for n, t in users.items() if self.zone_of(t) == k[0]
                          and _folder(t.get('dossier')) and TPL._in(_folder(t.get('dossier')), k[2:])]
        names = list(dict.fromkeys(names))
        if not names:
            return None
        tpls = [every[n][1] for n in names]
        if path is None:
            stem = TPL.label_of(tpls[0]) if len(tpls) == 1 else tr('modeles_fao')
            path, _f = QFileDialog.getSaveFileName(self, tr('Exporter des modèles'), f'{stem}.json',
                                                   tr('Modèles FAO (*.json)'))
            if not path:
                return None
        data = tpls[0] if len(tpls) == 1 else {'format': EXPORT_FORMAT, 'version': 1, 'modeles': tpls}
        out = pathlib.Path(path)
        from ..io.registry import write_whole_text
        try:
            write_whole_text(out, json.dumps(data, ensure_ascii=False, indent=1))
        except OSError as ex:
            self._failed(ex)
            return None
        self.note.setText(tr('{0} modèle(s) exporté(s) : {1}').format(len(tpls), out.name))
        return out

    # --- menus ---------------------------------------------------------------------------------------
    def fill_menu(self, m: QMenu, more: bool = False) -> QMenu:
        """Les commandes des lignes choisies (clic droit, bouton ⋯) ; `more` : le bouton ⋯ (sans celles des
        boutons du panneau)."""
        for old in m.findChildren(QMenu, 'affichage', Qt.FindChildOption.FindDirectChildrenOnly):
            old.setObjectName('')                        # le sous-menu d'avant (bouton ⋯ rempli à chaque fois)
            old.deleteLater()
        m.clear()
        keys = self.selected_keys()
        user = [k for k in keys if self.origin(k) == 'utilisateur' and k != PROCESS_ROOT]
        models = [k for k in keys if k.startswith('m:')]
        if not more:
            a = m.addAction(tr('Appliquer au dessin…'), lambda: self.apply())
            a.setEnabled(bool(models))
            m.addSeparator()
            m.addAction(tr('Nouveau modèle depuis les opérations…'), lambda: self.new_template())
            a = m.addAction(tr('Nouveau groupe…'), lambda: self.new_group())
            a.setEnabled(self.current_zone() != 'q')
            one = models[0] if len(models) == 1 else ''
            a = m.addAction(tr('Modifier une copie…') if one and self.origin(one) == 'plugin' else tr('Modifier…'),
                            lambda: self.edit())
            a.setEnabled(bool(one))
            a = m.addAction(tr('Renommer…'), lambda: self.rename())
            a.setShortcut(QKeySequence('F2'))
            a.setEnabled(len(user) == 1)
            a = m.addAction(tr('Dupliquer'), lambda: self.duplicate())
            a.setEnabled(bool(models))
            a = m.addAction(tr('Supprimer…'), lambda: self.delete())
            a.setShortcut(QKeySequence(QKeySequence.StandardKey.Delete))
            a.setEnabled(bool(user))
            m.addSeparator()
            a = m.addAction(tr('Monter'), lambda: self.move(-1))
            a.setShortcut(QKeySequence('Ctrl+Up'))
            a.setEnabled(bool(user))
            a = m.addAction(tr('Descendre'), lambda: self.move(1))
            a.setShortcut(QKeySequence('Ctrl+Down'))
            a.setEnabled(bool(user))
        a = m.addAction(tr('Déplacer dans un groupe…'), lambda: self.move_to_group())
        a.setEnabled(bool(self.movable_keys()))
        m.addAction(tr('Trier par nom'), lambda: self.sort_by_name())
        m.addSeparator()
        m.addAction(tr('Importer des modèles…'), lambda: self.import_files())
        a = m.addAction(tr('Exporter…'), lambda: self.export())
        a.setEnabled(bool(models) or any(k[:2] in ('g:', 'q:') for k in user))
        m.addSeparator()
        view = m.addMenu(tr('Affichage'))
        view.setObjectName('affichage')
        for which, text in (('operations', tr('Opérations de chaque modèle')), ('outils', tr('Outils')),
                            ('machine', tr('Machine'))):
            a = view.addAction(text)
            a.setCheckable(True)
            a.setChecked(self.shown(which))
            a.setData(which)
            a.toggled.connect(lambda on, w=which: self.set_shown(w, on))
        view.addSeparator()
        view.addAction(tr('Tout déplier'), lambda: self.expand_all(True))
        view.addAction(tr('Tout replier'), lambda: self.expand_all(False))
        m.addAction(tr('Actualiser'), lambda: self.refresh())
        return m

    def menu(self, pos, exec_menu: bool = True) -> QMenu:
        """Clic droit sur une ligne (ou le fond) : ses commandes, puis « Disposition › » (la place du panneau)."""
        item = self.tree.itemAt(pos)
        if item is not None and not item.isSelected():
            self.tree.setCurrentItem(item)               # clic droit hors de la sélection : cette ligne seule
        m = self.fill_menu(QMenu(self))
        from .columns import add_layout_menu
        add_layout_menu(m, self.tree)
        if exec_menu:
            m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)  # menu ponctuel : libéré une fois fermé
            m.popup(self.tree.viewport().mapToGlobal(pos))
        return m


# --- le panneau de colonne -------------------------------------------------------------------------------
def make_dock(win) -> QDockWidget:
    """Le panneau de colonne « Modèles FAO » (à droite d'office), masqué tant qu'on ne le demande pas, son contenu
    fait la première fois qu'il paraît (la session peut le remontrer) ; rangé dans `win.dock_templates`."""
    d = QDockWidget(tr('Modèles FAO'), win)
    d.setObjectName(DOCK_NAME)
    d.setProperty('vd_court', tr('Modèles'))           # le libellé de son onglet
    win.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.setVisible(False)
    d.visibilityChanged.connect(lambda on: _appeared(win) if on else None)
    win.dock_templates = d
    return d


def _alive(win):
    from shiboken6 import isValid
    p = getattr(win, '_templates_panel', None)
    return p if p is not None and isValid(p) else None


def _appeared(win) -> None:
    """Le panneau paraît : fait la première fois (un remplissage), relu ensuite — sauf s'il vient de l'être."""
    p = _alive(win)
    if p is None:
        panel_of(win)
    elif not p._fresh:
        p.refresh()


def panel_of(win) -> TemplatesPanel:
    """Le contenu du panneau, fait une seule fois."""
    p = _alive(win)
    if p is None:
        p = win._templates_panel = TemplatesPanel(win)
        win.dock_templates.setWidget(p)
    return p


def palette_changed(win) -> None:
    """La palette FAO refaite (ses modèles ont pu changer) : le panneau affiché la suit, sauf quand c'est lui qui l'a
    refaite."""
    p = _alive(win)
    d = getattr(win, 'dock_templates', None)
    if p is not None and not p._syncing and d is not None and d.isVisible():
        p.refresh()


def show_panel(win, exec_dialog: bool = True) -> TemplatesPanel:
    """« Appliquer un modèle d'usinage » : le panneau montré et mis devant dans sa colonne — la première fois en
    onglet dans la colonne de droite, ensuite à la place qu'on lui a donnée (son onglet, comme tout panneau qui
    paraît) ; seulement rendu (relu) si `exec_dialog` est faux. Un seul remplissage. Rend son contenu."""
    d = win.dock_templates
    existed = _alive(win) is not None
    p = panel_of(win)
    if existed:
        p.refresh()
    p._fresh = True                                      # l'apparition qui suit ne le refait pas
    QTimer.singleShot(0, p, lambda: setattr(p, '_fresh', False))
    if exec_dialog:
        cols = getattr(win, 'columns', None)
        if cols is not None and not d.isFloating() \
                and not win.settings.value(f'panneaux_colonnes/place/{DOCK_NAME}', ''):
            cols.move(d, cols.side(d) or 'droite')       # la première fois : en onglet dans sa colonne, retenu
        else:
            d.setVisible(True)
            d.raise_()
    return p
