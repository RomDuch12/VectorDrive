"""Panneau « Couleur » (demande du 15/11, 20 h 02 : « fenetre apposable en colonne : accrochage […] couleur
Défaire/refaire (gauche par défaut) » ; réponse du 17/11 à la question 46 : « la palette ») : la palette des couleurs
(les outils) du dessin. Un clic sur une couleur colore les objets sélectionnés (un pas d'annulation) et en fait la
couleur courante, celle que prennent les objets dessinés ensuite ; sans sélection, il choisit seulement la couleur
courante, sans rien changer au dessin. Choisir un autre calque reprend sa couleur.
Chaque ligne dit combien d'objets portent cette couleur ; la couleur courante est en gras, celles de la sélection
cochées. Clic droit : changer la couleur de l'outil.

Le bouton « Pinceau » (demande du 26/11 : « couleurs : creer outil pinceau pour colorier manuellement les contours au
clic ») prend le pinceau de couleur (`tools.ColorBrushTool`) : chaque clic sur un contour lui donne la couleur
courante, comme un clic de la palette la donne à la sélection ; une autre couleur choisie pendant ce temps devient
celle du pinceau, sans recolorer la sélection.

Sous les couleurs du dessin (demande du 28/11 : « Panneau couleur, proposer 1000 couleurs liste + new color (pick on
screen, générateur de couleur avec plusieurs curseurs) ») : « Mes couleurs », les couleurs créées par « Nouvelle
couleur… » (le sélecteur avancé et sa pipette « Prendre à l'écran »), retenues d'une session à l'autre et retirables ;
puis le nuancier de 1000 couleurs nommées (`nuancier`), en grille ou en liste nommée, cherchable par nom ou code,
filtrable par famille. Un clic sur l'une d'elles fait comme un clic sur une couleur du dessin. Avec une sélection :
l'outil de cette couleur s'il y en a un, sinon un outil du nuancier dont tous les objets sont sélectionnés, recoloré,
sinon un outil neuf (le premier numéro libre), dans le même pas d'annulation que la sélection recolorée. Sans
sélection, rien ne change au dessin : la couleur devient la couleur courante « en attente », et son outil n'est fait
qu'au premier tracé (dans le pas d'annulation de ce tracé).

Un panneau de colonne comme les autres (à gauche d'office, masqué tant qu'on ne le demande pas). Il ne prend pas le
clavier : les raccourcis restent au dessin."""
from __future__ import annotations

import json
import weakref

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMenu, QSplitter, QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr

#: les couleurs créées par « Nouvelle couleur… » (liste JSON de codes « #rrggbb », la plus récente d'abord)
MINE_KEY = 'couleur/mes_couleurs'
#: au plus tant de couleurs retenues
MINE_MAX = 64
#: le nuancier en liste nommée (sinon en grille de pastilles)
NAMED_KEY = 'couleur/nuancier_liste'
#: côté des pastilles du nuancier et de « Mes couleurs » (px)
SW = 16
#: la recherche attend tant de millisecondes après la dernière touche
SEARCH_DELAY = 150


def chip(code: str) -> QIcon:
    """La pastille d'une couleur, cerclée d'un trait fin (le blanc et les très pâles se voient)."""
    pm = QPixmap(SW, SW)
    pm.fill(QColor(code))
    p = QPainter(pm)
    p.setPen(QColor(0, 0, 0, 110))
    p.drawRect(0, 0, SW - 1, SW - 1)
    p.end()
    return QIcon(pm)


def _leaves_of(items) -> list:
    from .canvas import _leaves
    return list(_leaves(items))


class ColorPanel(QWidget):
    """`win` : la fenêtre principale (son dessin, sa sélection, `push_undo`)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.signature = None
        self._later = QTimer(self)                       # les rafraîchissements d'un même geste réunis en un
        self._later.setSingleShot(True)
        self._later.setInterval(0)
        self._later.timeout.connect(lambda: self.sync(force=False, now=True))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        row = QHBoxLayout()                              # le pinceau de couleur (demande du 26/11)
        self.brush_button = QToolButton()
        self.brush_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.brush_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        act = getattr(win, 'A', {}).get('tool_color_brush')
        if act is not None:
            self.brush_button.setDefaultAction(act)      # coché tant que l'outil est pris
        row.addWidget(self.brush_button)
        row.addStretch(1)
        lay.addLayout(row)
        row2 = QHBoxLayout()                             # le générateur de couleur (demande du 28/11), sur sa ligne
        self.new_button = QToolButton()
        self.new_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.new_button.setText(tr('Nouvelle couleur…'))
        self.new_button.setToolTip(tr('Créer une couleur : roue, curseurs TSV, RVB et CMJN, code #RRVVBB, pipette '
                                      '« Prendre à l’écran » ; retenue dans « Mes couleurs » et donnée à la sélection'))
        self.new_button.clicked.connect(lambda _=False: self.new_color())
        row2.addWidget(self.new_button)
        row2.addStretch(1)
        lay.addLayout(row2)
        #: une couleur du nuancier choisie sans sélection : (référence faible au dessin, numéro réservé, code), son
        #: outil fait au premier tracé
        self.pending = None
        self._made: list = []                            # [(référence faible au dessin, numéro, code)] : ses outils
        self._icons: dict = {}
        self._grid_filled = False
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DELAY)
        self._search_timer.timeout.connect(lambda: self.filter_grid())
        self.list = QListWidget()
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)             # le clavier reste au dessin
        self.list.setToolTip(tr('Un clic : les objets sélectionnés prennent cette couleur, qui devient la couleur '
                                'courante (celle des objets dessinés ensuite) ; double clic ou clic droit : '
                                'changer la couleur'))
        self.list.itemClicked.connect(self._clicked)
        #: demande du 17/11 soir : « double clic sur la couleur ouvre une fenetre de selection beaucoup plus avancee ».
        #: Le simple clic attend la durée d'un double clic : un double clic ne recolore pas la sélection (et la liste
        #: n'est pas refaite entre les deux clics, ce qui empêchait Qt de voir le double clic).
        self._click_index = None
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._click_now)
        self._dbl_at = None
        self.list.itemDoubleClicked.connect(self._double_clicked)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.split = QSplitter(Qt.Orientation.Vertical)  # les couleurs du dessin, puis les miennes et le nuancier
        self.split.setChildrenCollapsible(True)
        self.split.addWidget(self.list)
        self.split.addWidget(self._swatches_box())
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 2)
        lay.addWidget(self.split, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)

    # --- l'état
    def doc(self):
        return self.win.canvas.doc

    def current(self) -> int:
        return int(getattr(self.win.canvas, 'current_tool_index', 0) or 0)

    def brush_active(self) -> bool:
        """Le pinceau de couleur est-il l'outil en cours ?"""
        return getattr(self.win.canvas, 'tool', None) == 'color_brush'

    def brush_color(self) -> str:
        """La couleur du pinceau : la couleur courante (« #rrggbb » ; celle en attente, s'il y en a une)."""
        p = self.pending_here()
        return p[2] if p is not None else self.doc().tool_color(self.current())

    def pending_here(self):
        """La couleur en attente si c'est la couleur courante de ce dessin, sinon None."""
        p = self.pending
        if p is None or p[0]() is not self.doc() or p[1] != self.current():
            return None
        return None if any(t.index == p[1] for t in self.doc().tools) else p

    def _made_code(self, doc, index: int) -> str | None:
        """Le code d'un outil fait (ou réservé) par le nuancier dans `doc`, ou None."""
        return next((m[2] for m in self._made if m[0]() is doc and m[1] == index), None)

    def _remember(self, doc, index: int, code: str) -> None:
        self._made = [m for m in self._made if m[0]() is not None and not (m[0]() is doc and m[1] == index)]
        self._made.append((weakref.ref(doc), index, code))

    def _cam_tools(self) -> set:
        """Les numéros d'outils visés par une opération FAO du dessin (sans faire de réglage FAO s'il n'y en a pas) :
        jamais pris ni recolorés par le nuancier (ce qu'on tracerait partirait en silence dans l'opération)."""
        doc = self.doc()
        if not isinstance(getattr(doc, 'extra', None), dict) or not doc.extra.get('fao'):
            return set()
        from ..cam import model
        out = set()
        try:
            for op in model.setup_of(doc).operations:
                for k in op.sources or ():
                    try:
                        out.add(int(k))
                    except (TypeError, ValueError):
                        pass
        except Exception:                                # réglage illisible : rien de plus
            return out
        return out

    def counts(self) -> dict:
        """{outil : nombre d'objets du dessin de cette couleur}."""
        out: dict = {}
        for it in self.doc().iter_leaves():
            t = getattr(it, 'tool', None)
            if t is not None:
                out[t] = out.get(t, 0) + 1
        return out

    def chosen(self) -> set:
        """Les couleurs des objets sélectionnés."""
        return {x.tool for x in _leaves_of(self.win.canvas.selection) if getattr(x, 'tool', None) is not None}

    def sync(self, force: bool = False, now: bool = False) -> None:
        """La palette à jour, refaite seulement si ce qu'elle montre a changé (et qu'elle est à l'écran) ; sans
        `force` ni `now`, un peu après (les appels d'un même geste n'en font qu'un)."""
        if not force and not self.isVisible():
            return
        if not force and not now:
            self._later.start()
            return
        self._later.stop()
        doc = self.doc()
        counts = self.counts()
        sig = ([(t.index, t.color, t.name) for t in doc.tools], counts, self.current(), sorted(self.chosen()), id(doc),
               self.brush_active(), self.pending_here())
        if not force and sig == self.signature:
            return
        self.signature = sig
        from .layers import swatch
        chosen, cur = set(sig[3]), self.current()
        self.list.clear()
        for t in doc.tools:
            n = counts.get(t.index, 0)
            text = f'{t.index} — {t.name or tr("Outil {0}").format(t.index)}'   # numérotés comme les calques
            if n:
                text += f'   ({n})'
            if t.index in chosen:
                text = '✓ ' + text
            it = QListWidgetItem(swatch(t.color, 18), text)
            it.setData(Qt.ItemDataRole.UserRole, t.index)
            if t.index == cur:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            it.setToolTip(t.color)
            self.list.addItem(it)
        sel = len(self.win.canvas.selection)
        if sig[5]:
            self.note.setText(tr('Pinceau : un clic sur un contour du dessin lui donne la couleur courante (en gras) ; '
                                 'un clic ici choisit celle du pinceau ; clic droit ou Échap : quitter'))
            return
        if sig[6] is not None and not sel:              # une couleur du nuancier en attente (demande du 28/11)
            from . import nuancier as N
            self.note.setText(tr('Couleur courante en attente : {0} {1} — le prochain tracé la prend').format(
                N.name_of(sig[6][2]), sig[6][2]))
            return
        self.note.setText(tr('{0} objet(s) sélectionné(s) : un clic les colore').format(sel) if sel else
                          tr('Rien de sélectionné : un clic choisit la couleur courante'))

    def showEvent(self, ev):                             # noqa: N802 (API Qt)
        super().showEvent(ev)
        self.sync(force=True)
        if not self._grid_filled:                        # le nuancier fait la première fois qu'il paraît
            self.fill_grid()

    # --- « Mes couleurs » et le nuancier (demande du 28/11)
    def _swatches_box(self) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 2, 0, 0)
        v.setSpacing(2)
        self.mine_label = QLabel()
        self.mine_label.setWordWrap(True)
        v.addWidget(self.mine_label)
        self.mine = self._swatch_view()
        self.mine.setFixedHeight(2 * (SW + 4) + 6)       # deux rangs de pastilles, puis la barre de défilement
        v.addWidget(self.mine)
        self.search = QLineEdit()
        self.search.setFocusPolicy(Qt.FocusPolicy.ClickFocus)        # le clavier au dessin, sauf un clic ici
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(tr('Chercher : nom ou #code'))
        self.search.setToolTip(tr('Un nom (« bleu pâle », « gris ») ou « # » et un bout de code ; un code complet '
                                  'sans couleur à ce code donne les plus proches ; Entrée : ce code exact, ou la '
                                  'première couleur trouvée'))
        self.search.textChanged.connect(lambda _='': self._search_timer.start())
        self.search.returnPressed.connect(self._enter)
        v.addWidget(self.search)
        from . import nuancier as N
        row = QHBoxLayout()
        self.family = QComboBox()
        self.family.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.family.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.family.setMinimumContentsLength(6)
        self.family.addItem(tr('Toutes les familles'), '')
        for f in N.families():
            self.family.addItem(tr(f), f)
        self.family.currentIndexChanged.connect(lambda _=0: self.filter_grid())
        row.addWidget(self.family, 1)
        self.named = QToolButton()
        self.named.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.named.setCheckable(True)
        self.named.setText(tr('Noms'))
        self.named.setToolTip(tr('Le nuancier en liste nommée (sinon en grille de pastilles)'))
        st = getattr(self.win, 'settings', None)
        self.named.setChecked(st is not None and str(st.value(NAMED_KEY, '') or '') in ('1', 'true'))
        self.named.toggled.connect(lambda on: self.set_named(on))
        row.addWidget(self.named)
        v.addLayout(row)
        self.grid = self._swatch_view()
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)   # la plus proche d'un code
        self.grid.setMinimumHeight(SW + 8)
        v.addWidget(self.grid, 1)
        self.grid_note = QLabel()
        self.grid_note.setWordWrap(True)
        v.addWidget(self.grid_note)
        self._grid_mode(self.named.isChecked())
        self.fill_mine()
        return box

    def _swatch_view(self) -> QListWidget:
        """Une grille de pastilles (bulle : nom et code) ; un clic choisit la couleur, clic droit : son menu."""
        v = QListWidget()
        v.setViewMode(QListView.ViewMode.IconMode)
        v.setIconSize(QSize(SW, SW))
        v.setGridSize(QSize(SW + 4, SW + 4))
        v.setResizeMode(QListView.ResizeMode.Adjust)
        v.setMovement(QListView.Movement.Static)
        v.setWrapping(True)
        v.setUniformItemSizes(True)
        v.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        v.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        v.itemClicked.connect(lambda it: self.use_color(str(it.data(Qt.ItemDataRole.UserRole))))
        v.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        v.customContextMenuRequested.connect(lambda pos, w=v: self._swatch_menu(w, pos))
        return v

    def _swatch_item(self, code: str, name: str) -> QListWidgetItem:
        icon = self._icons.get(code)
        if icon is None:
            icon = self._icons[code] = chip(code)
        it = QListWidgetItem(icon, '')
        it.setData(Qt.ItemDataRole.UserRole, code)
        it.setData(Qt.ItemDataRole.UserRole + 1, name)
        it.setToolTip(f'{name}\n{code}')
        return it

    def _grid_mode(self, named: bool) -> None:
        g = self.grid
        if named:                                        # une ligne par couleur : pastille et nom
            g.setViewMode(QListView.ViewMode.ListMode)
            g.setGridSize(QSize())
            g.setWrapping(False)
        else:
            g.setViewMode(QListView.ViewMode.IconMode)
            g.setGridSize(QSize(SW + 4, SW + 4))
            g.setWrapping(True)
        for k in range(g.count()):
            it = g.item(k)
            it.setText(str(it.data(Qt.ItemDataRole.UserRole + 1)) if named else '')

    def set_named(self, on: bool) -> None:
        """Le nuancier en liste nommée (`on`) ou en grille de pastilles ; retenu."""
        if self.named.isChecked() != bool(on):
            self.named.setChecked(bool(on))              # (rappelle set_named)
            return
        st = getattr(self.win, 'settings', None)
        if st is not None:
            st.setValue(NAMED_KEY, '1' if on else '')
        self._grid_mode(bool(on))

    def fill_grid(self) -> int:
        """Le nuancier, fait une fois (les 1000 couleurs dans leur ordre), puis filtré ; rend le nombre montré."""
        from . import nuancier as N
        if not self._grid_filled:
            self._grid_filled = True
            self.grid.setUpdatesEnabled(False)
            for c in N.COLORS:
                self.grid.addItem(self._swatch_item(c.hex, N.label(c)))
            self._grid_mode(self.named.isChecked())
            self.grid.setUpdatesEnabled(True)
        return self.filter_grid()

    def filter_grid(self) -> int:
        """Les couleurs de la recherche et de la famille montrées, les autres cachées (rien n'est refait) ; un code
        complet : la plus proche choisie et montrée. Rend le nombre de couleurs montrées."""
        from . import nuancier as N
        self._search_timer.stop()
        if not self._grid_filled:
            return self.fill_grid()
        text = self.search.text().strip()
        got = N.search(text, self.family.currentData() or None)
        shown = {c.hex for c in got}
        g = self.grid
        g.setUpdatesEnabled(False)
        for k in range(g.count()):
            g.setRowHidden(k, g.item(k).data(Qt.ItemDataRole.UserRole) not in shown)
        g.setUpdatesEnabled(True)
        g.clearSelection()
        bit = text.lstrip('#').lower()
        code = N.full_code(text) if len(bit) == 6 else None
        near = code is not None and bool(got) and not any(bit in c.hex for c in got)   # les plus proches
        if code is not None and got:
            best = min(got, key=lambda c: N.distance(c.hex, code))
            it = next((g.item(k) for k in range(g.count()) if g.item(k).data(Qt.ItemDataRole.UserRole) == best.hex),
                      None)
            if it is not None:
                g.setCurrentItem(it)
                g.scrollToItem(it)
        self.grid_note.setText(tr('Aucune couleur à ce code : les {0} plus proches').format(len(got)) if near else
                               tr('{0} couleur(s) sur {1}').format(len(got), len(N.COLORS)))
        return len(got)

    def shown_codes(self) -> list:
        """Les codes montrés par le nuancier, dans son ordre."""
        g = self.grid
        return [g.item(k).data(Qt.ItemDataRole.UserRole) for k in range(g.count()) if not g.isRowHidden(k)]

    def _enter(self) -> None:
        """Entrée dans la recherche : un code complet tel quel (« #RVB », « #RRVVBB », ou 6 chiffres hexadécimaux
        qu'aucun nom ne contient), sinon la première couleur trouvée ; le clavier rendu au dessin."""
        from . import nuancier as N
        text = self.search.text().strip()
        code = N.full_code(text) if text.startswith('#') or (len(text) == 6 and not N.by_name(text)) else None
        if code is not None:
            self.use_color(code)
        else:
            if self._search_timer.isActive() or not self._grid_filled:     # la frappe pas encore filtrée
                self.filter_grid()
            shown = self.shown_codes()
            if shown:
                self.use_color(shown[0])
        canvas = getattr(self.win, 'canvas', None)
        if canvas is not None:
            canvas.setFocus()

    def mine_colors(self) -> list:
        """Les couleurs retenues (« #rrggbb »), la plus récente d'abord."""
        from . import nuancier as N
        st = getattr(self.win, 'settings', None)
        try:
            raw = json.loads(str(st.value(MINE_KEY, '') or '[]')) if st is not None else []
        except ValueError:
            raw = []
        out = []
        for c in raw if isinstance(raw, list) else []:
            code = N.full_code(c)
            if code and code not in out:
                out.append(code)
        return out

    def _set_mine(self, colors) -> None:
        st = getattr(self.win, 'settings', None)
        if st is not None:
            st.setValue(MINE_KEY, json.dumps(list(colors)[:MINE_MAX]))
        self.fill_mine()

    def add_mine(self, color: str) -> bool:
        """`color` retenue en tête de « Mes couleurs » ; rend faux si le code est illisible."""
        from . import nuancier as N
        code = N.full_code(color)
        if code is None:
            return False
        self._set_mine([code] + [c for c in self.mine_colors() if c != code])
        return True

    def remove_mine(self, color: str) -> bool:
        """`color` retirée de « Mes couleurs » ; rend vrai si elle y était."""
        from . import nuancier as N
        old, code = self.mine_colors(), N.full_code(color)
        if code not in old:
            return False
        self._set_mine([c for c in old if c != code])
        return True

    def clear_mine(self, confirm=None) -> int:
        """« Mes couleurs » vidée, après confirmation (`confirm` : fonction qui rend vrai pour vider ; d'office une
        question). Rend le nombre de couleurs retirées."""
        old = self.mine_colors()
        if not old:
            return 0
        if confirm is None:
            from PySide6.QtWidgets import QMessageBox
            confirm = lambda: QMessageBox.question(          # noqa: E731
                self, tr('Mes couleurs'), tr('Retirer les {0} couleurs de « Mes couleurs » ?').format(len(old))) \
                == QMessageBox.StandardButton.Yes
        if not confirm():
            return 0
        self._set_mine([])
        return len(old)

    def fill_mine(self) -> None:
        from . import nuancier as N
        mine = self.mine_colors()
        self.mine.clear()
        for code in mine:
            self.mine.addItem(self._swatch_item(code, N.name_of(code)))
        self.mine.setVisible(bool(mine))
        self.mine_label.setText(tr('Mes couleurs ({0})').format(len(mine)) if mine else
                                tr('Mes couleurs : « Nouvelle couleur… » en crée une, retenue ici'))

    def _free_index(self) -> int:
        """Le premier numéro d'outil libre : ni outil, ni objet, ni calque, ni opération FAO, ni couleur en attente
        (les outils de TypeEdit sont 0 à 9 : les trous d'abord)."""
        doc = self.doc()
        taken = {t.index for t in doc.tools}
        taken |= {int(x.tool) for x in doc.iter_leaves() if getattr(x, 'tool', None) is not None}
        taken |= {int(L.tool) for L in doc.layers}
        taken |= self._cam_tools()
        if self.pending is not None and self.pending[0]() is doc:
            taken.add(self.pending[1])
        k = 0
        while k in taken:
            k += 1
        return k

    def _reusable(self) -> int | None:
        """Un outil fait par le nuancier dans ce dessin dont tous les objets sont sélectionnés (il serait vidé) :
        recoloré plutôt qu'un outil de plus. Jamais un outil sans objet, la couleur d'un calque ni un outil visé par une
        opération FAO. None : aucun."""
        doc = self.doc()
        chosen = {id(x) for x in _leaves_of(self.win.canvas.selection)}
        cam = self._cam_tools()
        for t in doc.tools:
            if self._made_code(doc, t.index) is None or t.index in cam \
                    or any(int(L.tool) == t.index for L in doc.layers):
                continue
            on = [x for x in doc.iter_leaves() if getattr(x, 'tool', None) == t.index]
            if on and all(id(x) in chosen for x in on):
                return t.index
        return None

    def _tool_name(self, code: str) -> str:
        from . import nuancier as N
        known = N.find(code)
        return N.label(known) if known is not None else code

    def _warn_tools(self, index: int) -> None:
        """Un outil au-delà du 10e : TypeEdit ne le connaît pas (barre d'état)."""
        from ..io.colors import MAX_TOOLS
        if index >= MAX_TOOLS and hasattr(self.win, 'statusBar'):
            self.win.statusBar().showMessage(tr('Couleur sur l’outil {0} : TypeEdit n’a que {1} outils (0 à {2})')
                                             .format(index, MAX_TOOLS, MAX_TOOLS - 1), 8000)

    def use_color(self, color: str) -> int:
        """Une couleur du nuancier ou de « Mes couleurs » choisie, comme un clic sur une couleur du dessin : l'outil de
        cette couleur s'il y en a un. Sinon, avec une sélection : un outil du nuancier dont tous les objets sont
        sélectionnés, recoloré et renommé, ou un outil neuf, dans le même pas d'annulation que la sélection recolorée ;
        sans sélection (ou le pinceau en main), rien ne change au dessin : la couleur courante « en attente », son
        outil fait au premier tracé. Rend le nombre d'objets recolorés (-1 : code illisible)."""
        from ..core.document import Tool
        from . import nuancier as N
        code = N.full_code(color)
        if code is None:
            return -1
        win, doc = self.win, self.doc()
        same = next((t.index for t in doc.tools if str(t.color).lower() == code), None)
        if same is not None:
            return self.apply(same)
        if not win.canvas.selection or self.brush_active():
            index = self._free_index() if self.pending_here() is None else self.pending[1]
            self.pending = (weakref.ref(doc), index, code)
            self._remember(doc, index, code)
            win.canvas.current_tool_index = index
            if self.brush_active():
                tool = win.canvas.tool_obj
                if hasattr(tool, 'colour_changed'):
                    tool.colour_changed()
            self.sync(force=True)
            return 0
        if hasattr(win, 'finish_typing'):               # une saisie en cours : son pas d'annulation d'abord
            win.finish_typing()
        win.push_undo(tr('Couleur'))
        index = self._reusable()
        if index is not None:
            tool = next(t for t in doc.tools if t.index == index)
            tool.color, tool.name = code, self._tool_name(code)
        else:                                            # le numéro réservé par une couleur en attente, sinon libre
            p = self.pending_here()
            index = p[1] if p is not None else self._free_index()
            doc.tools.append(Tool(index, code, self._tool_name(code)))
            doc.tools.sort(key=lambda t: t.index)
            self._warn_tools(index)
        self._remember(doc, index, code)
        self.pending = None
        win.canvas.invalidate()
        win._on_doc_changed()
        return self.apply(index, undo=False)

    def doc_changed(self) -> None:
        """Le dessin a changé (appelé par la fenêtre) : la couleur en attente prend son outil au premier objet tracé
        avec elle (dans le pas d'annulation du tracé) ; un pas défait qui retire un outil du nuancier encore couleur
        courante la remet en attente (la couleur courante reste la même)."""
        from ..core.document import Tool
        doc = self.doc()
        have = {t.index for t in doc.tools}
        p = self.pending
        if p is not None and p[0]() is doc:
            if p[1] in have:                             # ce numéro pris entre-temps (collage, import) : dit
                self.pending = None
                if hasattr(self.win, 'statusBar'):
                    self.win.statusBar().showMessage(
                        tr('Couleur en attente {0} abandonnée : l’outil {1} vient d’arriver dans le dessin, avec sa '
                           'couleur {2}').format(p[2], p[1], doc.tool_color(p[1])), 8000)
            elif any(getattr(x, 'tool', None) == p[1] for x in doc.iter_leaves()):
                doc.tools.append(Tool(p[1], p[2], self._tool_name(p[2])))
                doc.tools.sort(key=lambda t: t.index)
                self.pending = None
                self._warn_tools(p[1])
            return
        cur = self.current()
        code = self._made_code(doc, cur)
        if code is not None and cur not in have:
            self.pending = (weakref.ref(doc), cur, code)

    def new_color(self, params: str | None = None, start: str | None = None) -> str | None:
        """« Nouvelle couleur… » : le sélecteur avancé (roue, curseurs TSV / RVB / CMJN, code, avant / après, pipette
        « Prendre à l'écran »), parti de `start` (d'office la couleur courante) ; la couleur créée est retenue dans
        « Mes couleurs » et choisie comme d'un clic (`use_color`). `params` : la couleur, sans fenêtre (essais). Rend
        son code, ou None (Annuler)."""
        from . import nuancier as N
        if params is None:
            from .color_picker import get_color
            got = get_color(start or self.brush_color(), self, tr('Nouvelle couleur'))
            if got is None:
                return None
            params = got.name()
        code = N.full_code(params)
        if code is None:
            return None
        self.add_mine(code)
        self.use_color(code)
        return code

    def _swatch_menu(self, view, pos, exec_menu: bool = True):
        """Clic droit dans « Mes couleurs » ou le nuancier : sur une pastille, la choisir, en partir pour une nouvelle
        couleur, la retenir ou la retirer, et « Disposition › » ; ailleurs, le menu du panneau. Rend le menu."""
        from .columns import add_layout_menu, panel_menu
        item = view.itemAt(pos)
        if item is None:
            m = panel_menu(view)
            if m is not None and view is self.mine and self.mine_colors():
                m.addSeparator()
                m.addAction(tr('Vider « Mes couleurs »…'), lambda: self.clear_mine())
        else:
            code = str(item.data(Qt.ItemDataRole.UserRole))
            m = QMenu(self)
            m.addAction(tr('Utiliser cette couleur'), lambda: self.use_color(code))
            m.addAction(tr('Nouvelle couleur à partir de celle-ci…'), lambda: self.new_color(start=code))
            if view is self.mine:
                m.addAction(tr('Retirer de « Mes couleurs »'), lambda: self.remove_mine(code))
            else:
                m.addAction(tr('Ajouter à « Mes couleurs »'), lambda: self.add_mine(code))
            add_layout_menu(m, view)
        if m is not None and exec_menu:
            m.exec(view.mapToGlobal(pos))
            m.deleteLater()
        return m

    # --- les gestes
    def _clicked(self, item) -> None:
        from PySide6.QtWidgets import QApplication
        gap = QApplication.doubleClickInterval()
        if self._dbl_at is not None and self._dbl_at.elapsed() < gap:     # le relâché du double clic
            return
        self._click_index = int(item.data(Qt.ItemDataRole.UserRole))
        self._click_timer.start(gap)

    def _click_now(self) -> None:
        index, self._click_index = self._click_index, None
        if index is not None:
            self.apply(index)

    def _double_clicked(self, item) -> None:
        from PySide6.QtCore import QElapsedTimer
        self._click_timer.stop()                         # le simple clic qui précède n'a pas lieu
        self._click_index = None
        self._dbl_at = QElapsedTimer()
        self._dbl_at.start()
        self.pick_color(int(item.data(Qt.ItemDataRole.UserRole)))
        self._dbl_at.restart()

    def apply(self, index: int, undo: bool = True) -> int:
        """La couleur `index` : donnée aux objets sélectionnés (un pas d'annulation), et couleur courante — celle des
        objets dessinés ensuite, gardée tant qu'on ne choisit pas un autre calque. Sans sélection, le dessin ne change
        pas. Rend le nombre d'objets recolorés ; `undo` faux : sans pas d'annulation à lui (celui de
        l'appelant)."""
        win, doc = self.win, self.doc()
        if not any(t.index == index for t in doc.tools):
            return 0
        self.pending = None                              # une couleur du dessin : plus rien en attente
        win.canvas.current_tool_index = index
        if self.brush_active():                          # le pinceau en main : la couleur du pinceau, rien d'autre
            tool = win.canvas.tool_obj
            if hasattr(tool, 'colour_changed'):
                tool.colour_changed()
            self.sync(force=True)
            return 0
        return self.recolor(list(win.canvas.selection), index, undo=undo)

    def brush(self, items) -> int:
        """Pinceau de couleur : les objets cliqués `items` (une forme, ou un groupe avec Maj) prennent la couleur
        courante, en un pas d'annulation ; rend le nombre de formes recoloriées."""
        index = self.current()
        p = self.pending_here()
        if p is not None and items:                      # la couleur en attente : son outil dans le pas du pinceau
            from ..core.document import Tool
            if hasattr(self.win, 'finish_typing'):
                self.win.finish_typing()
            self.win.push_undo(tr('Pinceau de couleur'))
            self.doc().tools.append(Tool(p[1], p[2], self._tool_name(p[2])))
            self.doc().tools.sort(key=lambda t: t.index)
            self.pending = None
            self._warn_tools(p[1])
            return self.recolor(items, index, undo=False)
        if not any(t.index == index for t in self.doc().tools):
            return 0
        return self.recolor(items, index, tr('Pinceau de couleur'))

    def recolor(self, items, index: int, label: str | None = None, undo: bool = True) -> int:
        """Les objets `items` (groupes compris, et leurs formes) à la couleur `index` (leur outil), en un pas
        d'annulation nommé `label` (« Couleur » d'office) ; ceux qui l'ont déjà ne changent pas (rien à changer : aucun
        pas). Rend le nombre de formes recoloriées."""
        win = self.win
        leaves = [x for x in _leaves_of(items) if getattr(x, 'tool', None) is not None and x.tool != index]
        tops = [t for t in items if getattr(t, 'tool', None) is not None and t.tool != index]
        if not leaves and not tops:
            self.sync(force=True)
            return 0
        if undo and hasattr(win, 'finish_typing'):      # une saisie en cours : son pas d'annulation d'abord
            win.finish_typing()
        if undo:
            win.push_undo(label or tr('Couleur'))
        for t in tops:
            t.tool = index
        for x in leaves:
            x.tool = index
        win.canvas.invalidate()
        win._on_selection()
        win._on_doc_changed()
        win.canvas.current_tool_index = index           # (un rafraîchissement des calques l'aurait remise)
        self.sync(force=True)
        return len(leaves)

    def _menu(self, pos, exec_menu: bool = True):
        """Clic droit sur une couleur : la changer, et « Disposition › » ; ailleurs, le menu du panneau (demande du
        27/11). Rend le menu (None : hors d'une colonne, sans couleur)."""
        from .columns import add_layout_menu, panel_menu
        item = self.list.itemAt(pos)
        if item is None:
            m = panel_menu(self.list)
        else:
            index = int(item.data(Qt.ItemDataRole.UserRole))
            m = QMenu(self)
            m.addAction(tr('Changer la couleur…'), lambda: self.pick_color(index))
            m.addAction(tr('Ajouter à « Mes couleurs »'), lambda: self.add_mine(self.doc().tool_color(index)))
            add_layout_menu(m, self.list)
        if m is not None and exec_menu:
            m.exec(self.list.mapToGlobal(pos))
            m.deleteLater()
        return m

    def pick_color(self, index: int) -> bool:
        tool = next((t for t in self.doc().tools if t.index == index), None)
        if tool is None:
            return False
        from .color_picker import get_color
        c = get_color(tool.color, self, tr('Couleur de l’outil {0}').format(index))
        return c is not None and self.set_tool_color(index, c.name())

    def set_tool_color(self, index: int, color: str) -> bool:
        """La couleur de l'outil `index` changée (un pas d'annulation) ; rend vrai si elle a changé."""
        tool = next((t for t in self.doc().tools if t.index == index), None)
        if tool is None or str(tool.color).lower() == str(color).lower():
            return False
        self.win.push_undo(tr('Couleur de l’outil'))
        tool.color = color
        self.win.canvas.invalidate()
        self.win._on_doc_changed()
        self.sync(force=True)
        return True
