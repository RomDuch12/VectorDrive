"""Fenêtre « Réglages FAO » (demande du 07/12 : « FAO réglages doit ouvrir une fenetre plein écran ou fenestrable
contenant des boutons icones (avec ou sans libellés selon user_choice) »).

Le bouton « Réglage… » du panneau FAO ouvrait un menu (`CamPanel.setup_menu`) ; il ouvre maintenant cette fenêtre :
une grille de gros boutons à icônes, rangés par familles sous leur titre. Les boutons sont tirés du menu lui-même
(`setup_menu(exec_menu=False)`) : chaque bouton déclenche la commande du menu — même fonction, mêmes conditions
(grisé quand elle l'est, enfoncé quand c'est une case à cocher, un sous-menu montré sous son bouton ; ces états
recalculés quand la fenêtre est réactivée, `sync`) ; une commande
que le menu gagne plus tard paraît d'elle-même, dans la famille de sa voisine (sinon « Autres réglages »). Suivent
les réglages des plugins (`vectordrive.plugins.Api.add_cam_setting`), avec leur icône ou celle des options.

Fenêtre non modale (une `QDialog` montrée par `show`, jamais `exec`) : le dessin reste à portée et une case
cochée l'est aussitôt ; comme le menu, elle se ferme quand une commande est lancée (la fenêtre de la commande n'est
pas cachée derrière elle, en plein écran) — les cases à cocher la laissent ouverte. Plein écran ou fenêtrée (bouton,
F11), libellés sous les icônes ou non (case ; F10 › FAO) : retenus, comme la taille et la place de la fenêtre.
Clavier : flèches d'un bouton à l'autre, Entrée lance, Échap ferme.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr

LABELS_KEY = 'fao/reglages_libelles'             # option F10 : libellés sous les icônes
FULL_KEY = 'fao/reglages_plein_ecran'            # plein écran (vrai) ou fenêtrée, à la prochaine ouverture
GEOMETRY_KEY = 'fao/reglages_geometrie'          # taille et place de la fenêtre (fenêtrée), en base 64

#: les commandes du menu « Réglage… » (texte français de leur `tr`) → (clé, famille, icône) ; un texte à « {0} » est
#: reconnu par son début
CORE = (
    ('Appliquer un modèle d\'usinage', 'appliquer_modele', 'modeles', 'cam_import'),
    ('Enregistrer le réglage comme modèle…', 'modele_reglage', 'modeles', 'save'),
    ('Enregistrer l\'opération choisie comme modèle…', 'modele_operation', 'modeles', 'save'),
    ('Supprimer un de mes modèles…', 'supprimer_modele', 'modeles', 'delete'),
    ('Programmes en série (modèle d\'usinage)…', 'serie', 'modeles', 'batch'),
    ('Enregistrer les parcours cochés au format TypeEdit (.000, .001…)', 'parcours_typeedit', 'typeedit', 'cam_post'),
    ('Importer un modèle de parcours TypeEdit (.ttpl)…', 'importer_ttpl', 'typeedit', 'import'),
    ('Exporter l\'opération choisie en modèle TypeEdit (.ttpl)…', 'exporter_ttpl', 'typeedit', 'export'),
    ('Reprendre les modèles TypeEdit du poste ({0})', 'ttpl_poste', 'typeedit', 'import'),
    ('Broche : pince et écrou…', 'broche', 'programme', 'tools'),
    ('Arcs dans les programmes (G2 / G3)…', 'arcs', 'programme', 'to_arcs'),
    ('Orientation de sortie…', 'orientation', 'programme', 'rotate'),
    ('Zéro du programme…', 'zero', 'programme', 'origin'),
    ('Grouper les programmes…', 'grouper', 'programme', 'group'),
    ('Gamme de production…', 'gamme', 'programme', 'cam_new_gamme'),
    ('Fusionner avec les opérations du même outil', 'fusionner', 'operations', 'cam_merge'),
    ('Regrouper toutes les opérations par outil', 'regrouper', 'operations', 'combine'),
    ('Automatisme d\'usinage 3D…', 'auto3d', 'piece', 'cam3d_auto'),
    ('Brut de la pièce 3D…', 'brut3d', 'piece', 'bounding'),
    ('Brut du dessin 2D…', 'brut2d', 'piece', 'plate'),
    ('Plaque de reprise : trous de fixation des bruts…', 'reprise_trous', 'piece', 'holes'),
    ('Plaque de reprise : taraudage des bruts…', 'reprise_taraudage', 'piece', 'thread'),
    ('Espace de travail (étau, mandrin, brides)…', 'espace', 'piece', 'view_3d'),
    ('Coupon d\'essai laser…', 'coupon', 'laser', 'laser_coupon'),
    ('Vérifier avant d\'écrire le programme', 'verifier', 'controles', 'check'),
    ('Tenir un journal des exports (à côté du programme)', 'journal', 'controles', 'news'),
    ('Dates des textes mises au jour du calcul', 'dates', 'controles', 'clock'),
    ('Importer un réglage FAO…', 'importer_reglage', 'fichier', 'open'),
    ('Exporter le réglage FAO…', 'exporter_reglage', 'fichier', 'export'),
)
DEFAULT_ICON = 'options'                         # commande inconnue, plugin sans icône
LABEL_W, LABEL_CHARS, ICON_PX = 132, 18, 44      # bouton avec libellé : largeur, signes par ligne ; taille des icônes
BARE = 68                                        # bouton sans libellé (carré)


def families() -> list[tuple[str, str]]:
    """Les familles de la fenêtre, dans leur ordre : (clé, titre traduit)."""
    return [('modeles', tr('Modèles d\'usinage')), ('typeedit', tr('TypeEdit')),
            ('programme', tr('Programme machine')), ('operations', tr('Opérations')),
            ('piece', tr('Pièce, brut et montage')), ('laser', tr('Laser')),
            ('controles', tr('Contrôles et journal')), ('fichier', tr('Fichier de réglage FAO')),
            ('autres', tr('Autres réglages'))]


@dataclass
class Entry:
    """Un bouton de la fenêtre : la commande du menu (`action`, `menu` pour un sous-menu) ou d'un plugin (`slot`)."""
    key: str
    family: str
    label: str
    tip: str
    icon: str
    button: QToolButton | None = None
    action: object = None                        # QAction du menu « Réglage… »
    menu: object = None                          # QMenu d'un sous-menu (montré sous le bouton)
    slot: Callable | None = None                 # slot(window) d'un plugin
    plugin: str = ''


def wrap(text: str, width: int = LABEL_CHARS, lines: int = 3) -> str:
    """Le libellé coupé aux espaces en `lines` lignes de `width` signes au plus (la dernière tronquée par « … »)."""
    out: list[str] = []
    for word in text.split():
        if out and len(out[-1]) + 1 + len(word) <= width:
            out[-1] += ' ' + word
        else:
            out.append(word)
    if len(out) > lines:
        last = ' '.join(out[lines - 1:])
        out = out[:lines - 1] + [last[:width - 1].rstrip() + '…']
    return '\n'.join(out)


def _match(text: str) -> tuple | None:
    """(clé, famille, icône) d'une commande du menu d'après son texte affiché (langue choisie, aux « & » et « … »
    près : une commande qui gagne ou perd ses points de suspension est reconnue), ou None."""
    for fr, key, fam, ico in CORE:
        t = tr(fr)
        head = t.split('{0}')[0]
        if _same(text, t) or ('{0}' in t and head and text.startswith(head)):
            return key, fam, ico
    return None


def plugin_specs(win) -> list:
    """Les réglages FAO des plugins chargés, montrés pour la machine du dessin (`posts` vide : toujours) : sa clé de
    post-processeur, sa famille ou la clé de sa machine, comme les commandes des plugins (`machine_changed`)."""
    from ..plugins import REGISTRY
    seen = {getattr(win, '_machine', '') or '', getattr(win, '_machine_key', '') or ''}
    try:
        seen.add(win.cam_panel.setup().post or '')
    except Exception:                            # pas de réglage FAO lisible (comme `MainWindow`) : sans la machine
        pass
    seen.discard('')
    return [s for s in getattr(REGISTRY, 'cam_settings', ()) if not s.posts or seen & set(s.posts)]


def _same(a: str, b: str) -> bool:
    """Même texte, aux « & » et points de suspension près (la bulle d'office d'une commande est son texte)."""
    def plain(s):
        return s.replace('&', '').strip(' .…')
    return plain(a) == plain(b)


class CamSettingsWindow(QDialog):
    """« Réglages FAO » : les boutons à icônes des réglages du panneau FAO `panel`, par familles."""

    def __init__(self, panel):
        super().__init__(getattr(panel, 'win', None) or panel)
        self.panel = panel
        self.settings = panel.win.settings
        self.setWindowTitle(tr('Réglages FAO'))
        self.setAccessibleName(tr('Réglages FAO'))
        self.setModal(False)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint
                            | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowMinimizeButtonHint)
        self.entries: list[Entry] = []
        self.rows: list[list[QToolButton]] = []  # les boutons rangés comme à l'écran (flèches du clavier)
        self._grids: list[tuple[QGridLayout, list[QToolButton]]] = []
        self._cols = 0
        self._menu = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.labels_box = QCheckBox(tr('Libellés sous les icônes'))
        self.labels_box.setToolTip(tr('Le nom de chaque réglage sous son icône ; sans : dans sa bulle d’aide '
                                      '(retenu ; aussi dans F10 › FAO)'))
        self.labels_box.setChecked(self.labels_shown())
        self.labels_box.toggled.connect(lambda on: self.set_labels(on))
        top.addWidget(self.labels_box)
        top.addStretch(1)
        from .icons import icon
        b = self.full_btn = QToolButton()
        b.setCheckable(True)
        b.setIcon(icon('full_screen'))
        b.setText(tr('Plein écran'))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setToolTip(tr('Plein écran ou fenêtre (F11) ; retenu pour la prochaine ouverture'))
        b.setAccessibleName(tr('Plein écran'))
        b.toggled.connect(lambda on: self.set_full_screen(on))
        top.addWidget(b)
        b = QPushButton(tr('Fermer'))
        b.setAutoDefault(False)                  # Entrée lance le bouton choisi, pas « Fermer »
        b.clicked.connect(lambda _=False: self.close())
        top.addWidget(b)
        lay.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        lay.addWidget(self.scroll, 1)

    # --- réglages retenus --------------------------------------------------------------------------------------
    def labels_shown(self) -> bool:
        from .options import value
        return bool(value(self.settings, LABELS_KEY))

    def full_wanted(self) -> bool:
        return self.settings.value(FULL_KEY, False) in (True, 'true', 1, '1')

    def _remember_geometry(self) -> None:
        if self.isVisible() and not self.isFullScreen() and not self.isMinimized():
            self.settings.setValue(GEOMETRY_KEY, bytes(self.saveGeometry().toBase64()).decode('ascii'))

    def _restore_geometry(self) -> None:
        raw = str(self.settings.value(GEOMETRY_KEY, '') or '')
        if raw and self.restoreGeometry(QByteArray.fromBase64(raw.encode('ascii'))):
            return
        self.resize(980, 660)                    # la première fois : au milieu de la fenêtre principale
        par = self.parentWidget()
        if par is not None:
            self.move(par.frameGeometry().center() - self.rect().center())

    # --- contenu -----------------------------------------------------------------------------------------------
    def refresh(self) -> None:
        """Les boutons refaits d'après le menu « Réglage… » d'à présent (commandes grisées ou cochées selon le
        dessin) et les réglages des plugins."""
        self._take_menu(self.panel.setup_menu(exec_menu=False))
        self.entries = self._core_entries(self._menu) + self._plugin_entries()
        self._sync_labels_box()
        self._fill()
        self._fresh = True                       # tout juste refaite : l'activation de l'ouverture n'y revient pas
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._unfresh)

    def _unfresh(self) -> None:
        self._fresh = False

    def _sync_labels_box(self) -> None:
        """La case « Libellés » d'après l'option (elle a pu changer dans F10), sans en refaire l'effet."""
        self.labels_box.blockSignals(True)
        self.labels_box.setChecked(self.labels_shown())
        self.labels_box.blockSignals(False)

    def _take_menu(self, menu) -> None:
        """Le menu dont les boutons déclenchent les commandes : gardé jusqu'au suivant, l'ancien libéré."""
        old, self._menu = self._menu, menu
        if old is not None:
            old.deleteLater()

    def sync(self) -> None:
        """La fenêtre réactivée : les états des commandes (grisée, cochée) recalculés d'après le dessin d'à présent,
        par un menu neuf ; ses commandes ou les réglages des plugins ont changé (texte, nombre, machine) : boutons
        refaits ; l'option des libellés changée (F10) : case et boutons la suivent."""
        menu = self.panel.setup_menu(exec_menu=False)
        fresh = self._core_entries(menu)
        core = [e for e in self.entries if not e.plugin]
        mine = [(e.plugin, e.key) for e in self.entries if e.plugin]
        if [e.label for e in fresh] != [e.label for e in core] \
                or [(s.plugin, s.key) for s in plugin_specs(self.panel.win)] != mine:
            menu.deleteLater()
            self.refresh()
            return
        if self.labels_box.isChecked() != self.labels_shown():
            self._sync_labels_box()
            self._cols = 0
            self._apply_labels()
        self._take_menu(menu)
        for e, f in zip(core, fresh):
            e.action, e.menu = f.action, f.menu
            b = e.button
            if b is None:
                continue
            b.setEnabled(f.action.isEnabled())
            if b.isCheckable():
                b.blockSignals(True)
                b.setChecked(f.action.isChecked())
                b.blockSignals(False)

    def changeEvent(self, ev) -> None:           # noqa: N802 (API Qt)
        super().changeEvent(ev)
        if ev.type() == QEvent.Type.ActivationChange and self.isVisible() and self.isActiveWindow() and self.entries \
                and not getattr(self, '_fresh', False):
            self.sync()

    def _core_entries(self, menu) -> list[Entry]:
        out: list[Entry] = []
        fam = ''                                 # famille de la commande d'avant, dans le même bloc du menu
        heads: list[Entry] = []                  # commandes inconnues en tête de bloc : famille de la suivante
        for n, act in enumerate(menu.actions()):
            if act.isSeparator():
                fam = ''
                heads = []
                continue
            text = act.text()
            hit = _match(text)
            if hit is not None:
                key, fam, ico = hit
                for h in heads:
                    h.family = fam
                heads = []
            else:                                # commande venue après cette fenêtre : avec sa voisine
                key, ico = f'commande_{n}', DEFAULT_ICON
            tip = act.toolTip()
            e = Entry(key, fam or 'autres', text, '' if _same(tip, text) else tip, ico, action=act, menu=act.menu())
            if hit is None and not fam:
                heads.append(e)
            out.append(e)
        return out

    def _plugin_entries(self) -> list[Entry]:
        known = {k: k for k, _t in families()} | {t: k for k, t in families()}
        out = []
        for s in plugin_specs(self.panel.win):
            fam = s.family or 'autres'
            out.append(Entry(s.key, known.get(fam, known.get(tr(fam), tr(fam))), tr(s.label), tr(s.tip) if s.tip
                             else '', s.icon or DEFAULT_ICON, slot=s.slot, plugin=s.plugin))
        return out

    def _icons(self) -> dict:
        """(plugin, clé) du bouton → nom de l'icône : celle de sa table quand elle existe, une variante faite au vol
        (même dessin, une marque de plus : `icons.free_variant`) quand un autre bouton de la fenêtre l'a déjà."""
        from .icons import ICONS, free_variant
        used: set = set()
        out = {}
        for e in self.entries:
            name = e.icon if e.icon in ICONS else DEFAULT_ICON
            if name in used:                     # (clé d'un plugin préfixée : jamais celle d'une commande du cœur)
                name = free_variant('fao_reglages_' + (f'{e.plugin}:{e.key}' if e.plugin else e.key), name, e.label)
            used.add(name)
            out[(e.plugin, e.key)] = name
        return out

    def _fill(self) -> None:
        from .icons import icon
        names = self._icons()
        box = QWidget()
        lay = QVBoxLayout(box)
        self._grids = []
        order = [k for k, _t in families()]
        titles = dict(families())
        for e in self.entries:                   # familles d'un plugin : après celles du cœur
            if e.family not in order:
                order.append(e.family)
                titles[e.family] = e.family
        bold = QFont(self.font())
        bold.setBold(True)
        if bold.pointSizeF() > 0:                # (police réglée en pixels : taille d'office)
            bold.setPointSizeF(bold.pointSizeF() * 1.15)
        for fam in order:
            mine = [e for e in self.entries if e.family == fam]
            if not mine:
                continue
            title = QLabel(titles[fam])
            title.setFont(bold)
            lay.addWidget(title)
            holder = QWidget()
            grid = QGridLayout(holder)
            grid.setContentsMargins(8, 0, 0, 6)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            buttons = []
            for e in mine:
                e.button = self._button(e, icon(names[(e.plugin, e.key)]))
                buttons.append(e.button)
            lay.addWidget(holder)
            self._grids.append((grid, buttons))
        lay.addStretch(1)
        self.scroll.setWidget(box)
        self._cols = 0
        self._apply_labels()

    def _button(self, e: Entry, ico) -> QToolButton:
        b = QToolButton()
        b.setIcon(ico)
        b.setIconSize(QSize(ICON_PX, ICON_PX))
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        b.setAccessibleName(e.label)
        b.setAccessibleDescription(e.tip)
        b.setProperty('vd_key', e.key)
        act = e.action
        if act is not None:
            b.setEnabled(act.isEnabled())
            if act.isCheckable():
                b.setCheckable(True)
                b.setChecked(act.isChecked())
                b.toggled.connect(lambda on, x=e: x.action.setChecked(on))   # (l'action d'à présent : `sync`)
        b.clicked.connect(lambda _=False, x=e: self.launch(x))
        b.installEventFilter(self)
        return b

    def set_labels(self, on: bool) -> None:
        """Libellés sous les icônes, ou les icônes seules (le libellé dans la bulle d'aide) ; retenu."""
        self.settings.setValue(LABELS_KEY, bool(on))
        if self.labels_box.isChecked() != bool(on):
            self.labels_box.setChecked(bool(on))
        self._cols = 0
        self._apply_labels()

    def _apply_labels(self) -> None:
        shown = self.labels_shown()
        for e in self.entries:
            b = e.button
            if b is None:
                continue
            tip = e.label + ('\n' + e.tip if e.tip else '')
            if shown:
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                b.setText(wrap(e.label))
                b.setFixedSize(LABEL_W, ICON_PX + 20 + b.fontMetrics().lineSpacing() * 3)
                b.setToolTip(tip)                # (le libellé entier : coupé sous l'icône au-delà de trois lignes)
            else:
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                b.setText('')
                b.setFixedSize(BARE, BARE)
                b.setToolTip(tip)
        self._relayout()

    def _relayout(self) -> None:
        """Les boutons de chaque famille sur autant de colonnes que la largeur en tient ; `rows` suit."""
        step = (LABEL_W if self.labels_shown() else BARE) + 6
        width = max(self.scroll.viewport().width(), self.width() - 40, step)
        cols = max(1, (width - 24) // step)
        if cols == self._cols and self.rows:
            return
        self._cols = cols
        self.rows = []
        for grid, buttons in self._grids:
            while grid.count():
                grid.takeAt(0)
            for i, b in enumerate(buttons):
                grid.addWidget(b, i // cols, i % cols)
                if i % cols == 0:
                    self.rows.append([])
                self.rows[-1].append(b)

    def resizeEvent(self, ev) -> None:           # noqa: N802 (API Qt)
        super().resizeEvent(ev)
        self._relayout()

    # --- ouvrir, lancer, fermer --------------------------------------------------------------------------------
    def open_window(self) -> None:
        """Montrée (non modale) plein écran ou à sa taille et sa place retenues, le premier bouton actif choisi ;
        déjà montrée : seulement remise devant (sa taille et sa place d'à présent gardées), rouverte si elle était
        réduite (plein écran ou non, selon son bouton)."""
        if self.isVisible() and self.isMinimized():
            if self.full_btn.isChecked():
                self.showFullScreen()
            else:
                self.showNormal()
        elif not self.isVisible():
            self.full_btn.blockSignals(True)
            self.full_btn.setChecked(self.full_wanted())
            self.full_btn.blockSignals(False)
            if self.full_wanted():
                self.showFullScreen()
            else:
                self._restore_geometry()
                self.showNormal()
            main = self.parentWidget()
            if main is not None and not getattr(self, '_watching', False):
                main.installEventFilter(self)    # l'application fermée : la taille et la place retenues
                self._watching = True
        self.raise_()
        self.activateWindow()
        first = next((b for row in self.rows for b in row if b.isEnabled()), None)
        if first is not None:
            first.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_full_screen(self, on: bool) -> None:
        """Plein écran ou fenêtrée (retenu) ; la taille et la place de la fenêtre gardées pour le retour."""
        on = bool(on)
        self.settings.setValue(FULL_KEY, on)
        if self.full_btn.isChecked() != on:
            self.full_btn.blockSignals(True)
            self.full_btn.setChecked(on)
            self.full_btn.blockSignals(False)
        if not self.isVisible():
            return
        if on and not self.isFullScreen():
            self._remember_geometry()
            self.showFullScreen()
        elif not on and self.isFullScreen():
            self.showNormal()
            self._restore_geometry()

    def launch(self, e: Entry, exec_menu: bool = True):
        """Le bouton `e` : sa commande (la fenêtre fermée d'abord, comme le menu), son sous-menu montré sous lui
        (rendu, sans être montré, si `exec_menu` est faux), rien de plus pour une case (cochée par son bouton)."""
        if e.menu is not None:
            if exec_menu and e.button is not None:
                from PySide6.QtWidgets import QMenu
                pick = QMenu(self)                # ses lignes, pour fermer la fenêtre avant d'appliquer le choix
                pick.setToolTipsVisible(True)
                origin = {}                       # ligne montrée → commande d'origine du sous-menu
                for a in e.menu.actions():
                    if a.isSeparator():
                        pick.addSeparator()
                        continue
                    c = pick.addAction(a.icon(), a.text())
                    c.setToolTip(a.toolTip())
                    c.setEnabled(a.isEnabled())
                    origin[c] = a
                chosen = origin.get(pick.exec(e.button.mapToGlobal(e.button.rect().bottomLeft())))
                pick.deleteLater()
                if chosen is not None:
                    self.close()
                    chosen.trigger()
            return e.menu
        if e.action is not None and e.action.isCheckable():
            return None
        self.close()
        if e.action is not None:
            e.action.trigger()
        elif e.slot is not None:
            e.slot(self.panel.win)
        return None

    def done(self, r) -> None:                   # Échap, « Fermer », la croix, une commande lancée
        self._remember_geometry()
        super().done(r)

    def keyPressEvent(self, ev) -> None:         # noqa: N802 (API Qt)
        if ev.key() == Qt.Key.Key_F11 and ev.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.set_full_screen(not self.isFullScreen() if self.isVisible() else not self.full_wanted())
            return
        super().keyPressEvent(ev)

    def eventFilter(self, obj, ev) -> bool:      # noqa: N802 (API Qt)
        """Sur un bouton : flèches vers le bouton voisin, Entrée le lance. La fenêtre principale fermée (l'application
        quittée) pendant que celle-ci est montrée : sa taille et sa place retenues."""
        if obj is self.parentWidget() and ev.type() == QEvent.Type.Close:
            self._remember_geometry()
            return False
        if ev.type() != QEvent.Type.KeyPress or not isinstance(obj, QToolButton):
            return False
        k = ev.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if obj.isEnabled():
                obj.click()
            return True
        moves = {Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1), Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_Down: (1, 0)}
        if k in moves and ev.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
            nxt = self.neighbour(obj, *moves[k])
            if nxt is not None:
                nxt.setFocus(Qt.FocusReason.TabFocusReason)
                self.scroll.ensureWidgetVisible(nxt)
            return True
        return False

    def neighbour(self, b: QToolButton, dr: int, dc: int) -> QToolButton | None:
        """Le bouton à côté de `b` : à gauche ou à droite dans l'ordre de lecture (d'une ligne à l'autre), au-dessus
        ou au-dessous dans la même colonne (la plus proche sur une ligne plus courte) ; None au bord."""
        flat = [x for row in self.rows for x in row]
        if b not in flat:
            return None
        if dc:
            i = flat.index(b) + dc
            return flat[i] if 0 <= i < len(flat) else None
        r = next(i for i, row in enumerate(self.rows) if b in row)
        c = self.rows[r].index(b)
        r += dr
        if not 0 <= r < len(self.rows):
            return None
        return self.rows[r][min(c, len(self.rows[r]) - 1)]
