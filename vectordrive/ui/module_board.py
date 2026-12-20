"""Formulaire par modules graphiques (demande du 15/12 : « Formulaire par modules graphiques, organisation
user+mémoire »).

Un `ModuleBoard` range des modules (`ModuleCard` : icône, titre, contenu) en grille, aux couleurs du thème. Le nombre de
colonnes suit la largeur ; chaque module se déplace par son titre, s'élargit par son bord droit, s'allonge par son bord
bas, se replie et se masque. L'organisation est gardée dans les réglages (une clé, en JSON) : illisible ou d'une autre
version, celle d'office la remplace, sans erreur.

    board = ModuleBoard(settings, 'bat/modules')
    f = board.form('page', tr('Mise en page'), 'plate')      # un QFormLayout à remplir
    board.restore()                                          # une fois tous les modules ajoutés
    VScroll(board)
"""
from __future__ import annotations

import json

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QFormLayout, QFrame, QHBoxLayout, QLabel, QLayout, QMenu, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget, QWidgetItem)

from ..i18n import tr

#: version de l'organisation gardée ; une autre : la disposition d'office
VERSION = 1
#: largeur d'office d'une colonne de la grille, écart entre deux modules (px)
COLUMN, GAP = 330, 8
#: le bord d'un module qui se tire (px)
EDGE = 5
#: largeur la plus grande d'un module, en colonnes
MAX_SPAN = 4
#: hauteur la plus grande donnée à la main (px)
MAX_TALL = 2000


def _whole(v, lo: int, hi: int, default: int = 0) -> int:
    """`v` lu d'une organisation gardée : un entier entre `lo` et `hi`, sinon `default`."""
    try:
        return min(hi, max(lo, int(v)))
    except (TypeError, ValueError, OverflowError):
        return default


def color(key: str) -> QColor:
    """Une couleur du thème appliqué (`themes.COLOR_ROLES`) ; un dégradé : sa première."""
    from .theme import current
    return QColor(str(current().colors.get(key) or '#8a919c').split(';')[0])


class _Head(QFrame):
    """Le titre d'un module : glissé, il le déplace ; double clic, il le replie ; clic droit, son menu."""

    def __init__(self, card: 'ModuleCard'):
        super().__init__(card)
        self.card = card
        self._from = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, ev) -> None:                # noqa: N802 (API Qt)
        self._from = ev.globalPosition().toPoint() if ev.button() == Qt.MouseButton.LeftButton else None
        ev.accept()

    def mouseMoveEvent(self, ev) -> None:                 # noqa: N802
        if self._from is None:
            return
        at = ev.globalPosition().toPoint()
        board = self.card.board
        if board.dragged is None and (at - self._from).manhattanLength() < QApplication.startDragDistance():
            return
        board.drag(self.card, board.mapFromGlobal(at))

    def mouseReleaseEvent(self, ev) -> None:              # noqa: N802
        self._from = None
        self.card.board.drop()
        ev.accept()

    def mouseDoubleClickEvent(self, ev) -> None:          # noqa: N802
        self._from = None
        self.card.board.fold(self.card.key)
        ev.accept()

    def contextMenuEvent(self, ev) -> None:               # noqa: N802
        self.card.board.card_menu(self.card.key).popup(ev.globalPos())


class ModuleCard(QFrame):
    """Un module : son titre (icône, replier, masquer) et son contenu `body`."""

    def __init__(self, board: 'ModuleBoard', key: str, title: str, icon_name: str, body: QWidget):
        super().__init__(board)
        from .icons import icon
        self.board, self.key, self.title, self.icon_name, self.body = board, key, title, icon_name, body
        self._pull = None                                # (bord tiré, point de départ, largeur, hauteur)
        self.aimed = False                               # glissé : son cadre est de la couleur d'accent
        self.setMouseTracking(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, EDGE)
        lay.setSpacing(0)
        self.head = _Head(self)
        self.head.setToolTip(tr('Glisser : déplacer le module ; double clic : le replier ; clic droit : sa largeur, sa '
                                'hauteur… Son bord droit et son bord bas se tirent'))
        row = QHBoxLayout(self.head)
        row.setContentsMargins(8, 3, 4, 3)
        row.setSpacing(6)
        pic = QLabel()
        pic.setPixmap(icon(icon_name).pixmap(20, 20))
        self.label = QLabel(title)
        f = self.label.font()
        f.setBold(True)
        self.label.setFont(f)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.fold_btn = QToolButton()
        self.fold_btn.clicked.connect(lambda _=False: self.board.fold(self.key))
        self.hide_btn = QToolButton()
        self.hide_btn.setText('✕')
        self.hide_btn.setToolTip(tr('Masquer ce module (il revient par le bouton « Modules » ; ses réglages restent '
                                    'appliqués)'))
        self.hide_btn.clicked.connect(lambda _=False: self.board.show_module(self.key, False))
        for b in (self.fold_btn, self.hide_btn):
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.ArrowCursor)
        row.addWidget(pic)
        row.addWidget(self.label, 1)
        row.addWidget(self.fold_btn)
        row.addWidget(self.hide_btn)
        lay.addWidget(self.head)
        body.setCursor(Qt.CursorShape.ArrowCursor)
        lay.addWidget(body, 1)
        self.set_folded(False)

    def set_folded(self, on: bool) -> None:
        self.body.setVisible(not on)
        self.fold_btn.setArrowType(Qt.ArrowType.RightArrow if on else Qt.ArrowType.DownArrow)
        self.fold_btn.setToolTip(tr('Déplier') if on else tr('Replier'))

    def height_for(self, width: int) -> int:
        """La hauteur du module à cette largeur : celle de son contenu, au moins."""
        lay = self.layout()
        h = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        return max(h, self.head.sizeHint().height())

    def settle(self) -> None:
        """Les tailles du contenu relues : rempli avant que la fenêtre soit montrée, il n'a pas encore dit la sienne."""
        inner = self.body.layout()
        if inner is not None:
            inner.activate()
        self.layout().invalidate()

    def least_width(self) -> int:
        return self.layout().totalMinimumSize().width()

    def paintEvent(self, _ev) -> None:                    # noqa: N802 (API Qt)
        """Le cadre, le fond et la bande du titre, aux couleurs du thème (peints, pas de feuille de style : elle
        changerait le dessin des cases et des champs du contenu)."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(box, 6, 6)
        p.fillPath(shape, color('window'))       # (celui de la fenêtre : les cases vides s’y voient)
        h = self.head.geometry().bottom() + 1
        p.save()
        p.setClipRect(0, 0, self.width(), h)
        p.fillPath(shape, color('checked'))
        p.restore()
        p.fillRect(QRect(1, h - 1, self.width() - 2, 2), color('accent'))
        p.setPen(QPen(color('accent' if self.aimed else 'border'), 2 if self.aimed else 1))
        p.drawPath(shape)
        p.end()

    # --- les bords tirés -------------------------------------------------------------------------------------------
    def edge_at(self, pos: QPoint) -> str:
        """Le bord sous la souris : 'droite', 'bas', 'coin' ou ''."""
        right = pos.x() >= self.width() - EDGE
        low = pos.y() >= self.height() - EDGE and not self.board.is_folded(self.key)
        return 'coin' if right and low else 'droite' if right else 'bas' if low else ''

    def mouseMoveEvent(self, ev) -> None:                 # noqa: N802
        if self._pull is None:
            shape = {'droite': Qt.CursorShape.SizeHorCursor, 'bas': Qt.CursorShape.SizeVerCursor,
                     'coin': Qt.CursorShape.SizeFDiagCursor}.get(self.edge_at(ev.position().toPoint()))
            self.setCursor(shape or Qt.CursorShape.ArrowCursor)
            return
        edge, start, w, h = self._pull
        d = ev.globalPosition().toPoint() - start
        self.board.resize_module(self.key, w + d.x() if edge != 'bas' else None,
                                 h + d.y() if edge != 'droite' else None)

    def mousePressEvent(self, ev) -> None:                # noqa: N802
        edge = self.edge_at(ev.position().toPoint()) if ev.button() == Qt.MouseButton.LeftButton else ''
        self._pull = (edge, ev.globalPosition().toPoint(), self.width(), self.height()) if edge else None
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:              # noqa: N802
        if self._pull is not None:
            self._pull = None
            self.board.keep()
        ev.accept()


class _Grid(QLayout):
    """La grille : des colonnes de même largeur, chaque module posé sous ceux de sa colonne (la sienne si l'utilisateur
    l'y a mis, sinon la moins haute)."""

    def __init__(self, board: 'ModuleBoard'):
        super().__init__(board)
        self.board = board
        self._items: list = []
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:                      # noqa: N802 (API Qt)
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):                             # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):                             # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):                        # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:                  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:          # noqa: N802
        return self.board.places(width)[1]

    def setGeometry(self, rect: QRect) -> None:           # noqa: N802
        super().setGeometry(rect)
        for card, r in self.board.places(rect.width())[0]:
            card.setGeometry(r.translated(rect.topLeft()))

    def minimumSize(self) -> QSize:                       # noqa: N802
        return QSize(self.board.column_width(), 1)

    def sizeHint(self) -> QSize:                          # noqa: N802
        w = max(self.board.width(), self.board.column_width())
        return QSize(w, self.heightForWidth(w))


class ModuleBoard(QWidget):
    """La grille de modules ; voir l'en-tête du fichier."""

    #: l'organisation a changé (déplacé, replié, masqué…)
    changed = Signal()

    def __init__(self, settings=None, key: str = '', parent: QWidget | None = None):
        super().__init__(parent)
        self.settings, self.key = settings, key
        self.cards: dict = {}                            # {clé : ModuleCard}, dans l'ordre d'office
        self.dragged: ModuleCard | None = None
        self._target = None                              # (clé devant laquelle poser ou None : au bout, colonne)
        #: ce que la fenêtre garde avec l'organisation (sa taille, ses volets) : {nom : nombres}
        self.window_state: dict = {}
        self._grid = _Grid(self)
        self.mark = QFrame(self)                         # où le module glissé se posera
        self.mark.setFixedHeight(4)
        self.mark.setAutoFillBackground(True)
        self.mark.hide()
        self._tabbed = 0                                 # le nombre de colonnes que suit la touche Tab
        self._blank()

    def resizeEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        super().resizeEvent(ev)
        if self.columns(self.width()) != self._tabbed:
            self._tabs()

    def _blank(self) -> None:
        self.order = list(self.cards)
        self.folded: set = set()
        self.hidden: set = set()
        self.span: dict = {}                             # {clé : largeur en colonnes}, si ce n'est pas 1
        self.tall: dict = {}                             # {clé : hauteur donnée à la main}
        self.cols: dict = {}                             # {nombre de colonnes : {clé : colonne}}, une fois déplacés

    # --- les modules -----------------------------------------------------------------------------------------------
    def add(self, key: str, title: str, icon_name: str, body: QWidget) -> ModuleCard:
        """Un module de plus, au bout de la grille."""
        card = ModuleCard(self, key, title, icon_name, body)
        self.cards[key] = card
        self.order.append(key)
        self._grid.addItem(QWidgetItem(card))
        return card

    def form(self, key: str, title: str, icon_name: str) -> QFormLayout:
        """Un module de plus ; rend son formulaire, à remplir."""
        body = QWidget()
        f = QFormLayout(body)
        f.setContentsMargins(10, 8, 10, 6)
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.add(key, title, icon_name, body)
        return f

    def shown(self) -> list:
        """Les clés des modules montrés, dans l'ordre."""
        return [k for k in self.order if k not in self.hidden]

    def is_folded(self, key: str) -> bool:
        return key in self.folded

    def column_width(self) -> int:
        """La plus petite largeur d'une colonne : celle du module le plus large, rien n'y est coupé."""
        return max([COLUMN] + [self.cards[k].least_width() for k in self.shown() if k not in self.folded])

    def columns(self, width: int) -> int:
        return max(1, (int(width) + GAP) // (self.column_width() + GAP))

    def places(self, width: int) -> tuple:
        """([(module, rectangle)], hauteur) pour cette largeur, sans rien déplacer."""
        n = self.columns(width)
        step = (width + GAP) / n
        low = [0] * n                                    # le bas de chaque colonne
        mine = self.cols.get(n, {})
        out = []
        for k in self.shown():
            card, span = self.cards[k], min(n, self.span.get(k, 1))
            c = mine.get(k)
            if c is None or c + span > n:
                c = min(range(n - span + 1), key=lambda i: (max(low[i:i + span]), i))
            x0, x1 = round(c * step), round((c + span) * step) - GAP
            h = card.height_for(x1 - x0)
            if k not in self.folded:
                h = max(h, self.tall.get(k, 0))
            y = max(low[c:c + span])
            out.append((card, QRect(x0, y, x1 - x0, h)))
            low[c:c + span] = [y + h + GAP] * span
        return out, max(0, max(low) - GAP)

    def _apply(self) -> None:
        """L'état mis en œuvre : montrés, repliés, places."""
        for k, card in self.cards.items():
            card.set_folded(k in self.folded)
            card.setVisible(k not in self.hidden)
            card.settle()
        self._grid.invalidate()
        self._grid.activate()
        self._tabs()
        self.updateGeometry()
        QApplication.postEvent(self, QEvent(QEvent.Type.LayoutRequest))      # le volet qui défile suit la hauteur

    def _tabs(self) -> None:
        """La touche Tab suit les modules comme on les voit : colonne par colonne, de haut en bas."""
        last, width = None, max(self.width(), self.column_width())
        self._tabbed = self.columns(width)
        for card, _r in sorted(self.places(width)[0],
                               key=lambda cr: (cr[1].x(), cr[1].y())):
            for w in card.body.findChildren(QWidget):
                if w.focusPolicy() & Qt.FocusPolicy.TabFocus and w.focusProxy() is None and w.window() is self.window():
                    if last is not None:
                        QWidget.setTabOrder(last, w)
                    last = w

    def keep(self) -> None:
        """L'état du moment mis en œuvre et gardé."""
        self._apply()
        self._write()
        self.changed.emit()

    # --- ce que fait l'utilisateur ---------------------------------------------------------------------------------
    def fold(self, key: str, on: bool | None = None) -> None:
        """Replie (`on`) ou déplie un module ; sans `on` : l'inverse de maintenant."""
        on = key not in self.folded if on is None else on
        (self.folded.add if on else self.folded.discard)(key)
        self.keep()

    def fold_all(self, on: bool) -> None:
        self.folded = set(self.cards) if on else set()
        self.keep()

    def show_module(self, key: str, on: bool = True) -> None:
        (self.hidden.discard if on else self.hidden.add)(key)
        if on:
            self.folded.discard(key)                     # redemandé : montré ouvert
        self.keep()

    def resize_module(self, key: str, width: int | None = None, height: int | None = None) -> None:
        """Un bord tiré jusqu'à cette largeur, cette hauteur (px) : la largeur se range sur les colonnes."""
        n = self.columns(self.width())
        step = (self.width() + GAP) / n
        if width is not None:
            self.set_span(key, max(1, min(n, round((width + GAP) / step))), keep=False)
        if height is not None:
            self.set_tall(key, height, keep=False)
        self._apply()

    def set_span(self, key: str, span: int, keep: bool = True) -> None:
        self.span.pop(key, None)
        if span > 1:
            self.span[key] = min(MAX_SPAN, int(span))
        if keep:
            self.keep()

    def set_tall(self, key: str, height: int, keep: bool = True) -> None:
        """La hauteur d'un module ; pas plus que son contenu : celle d'office."""
        self.tall.pop(key, None)
        card = self.cards[key]
        if height > card.height_for(max(card.width(), COLUMN)) + 2:
            self.tall[key] = min(MAX_TALL, int(height))
        if keep:
            self.keep()

    def _freeze(self) -> dict:
        """Chaque module fixé dans la colonne où il est : en déplacer un ne bouscule pas les autres."""
        width = max(self.width(), self.column_width())
        n = self.columns(width)
        step = (width + GAP) / n
        self.cols[n] = {card.key: round(r.x() / step) for card, r in self.places(width)[0]}
        return self.cols[n]

    def target(self, pos: QPoint, key: str) -> tuple:
        """Où le module `key` lâché en `pos` se pose : (clé du module qu'il précède, ou None : au bas de la colonne ;
        colonne ; rectangle du trait qui le montre)."""
        width = max(self.width(), self.column_width())
        n = self.columns(width)
        step = (width + GAP) / n
        col = max(0, min(n - 1, int(pos.x() / step)))
        x0, w = round(col * step), round(step) - GAP
        inside = [(c.key, r) for c, r in self.places(width)[0]
                  if c.key != key and r.left() < x0 + w and r.right() > x0]
        for k, r in sorted(inside, key=lambda kr: kr[1].y()):
            if pos.y() < r.center().y():
                return k, col, QRect(x0, max(0, r.y() - GAP // 2 - 2), w, 4)
        low = max((r.bottom() for _k, r in inside), default=0)
        return None, col, QRect(x0, low + 1, w, 4)

    def drag(self, card: ModuleCard, pos: QPoint) -> None:
        """Le module `card` glissé en `pos` : un trait montre où il se posera."""
        if self.dragged is None:
            self.dragged = card
            pal = self.mark.palette()
            pal.setColor(self.mark.backgroundRole(), color('accent'))
            self.mark.setPalette(pal)
            card.aimed = True
            card.update()
            card.head.setCursor(Qt.CursorShape.ClosedHandCursor)
        area = self.parentWidget().parentWidget() if self.parentWidget() is not None else None
        if isinstance(area, QScrollArea):                # au bord du volet, il défile
            area.ensureVisible(pos.x(), pos.y(), 0, 40)
        k, col, r = self.target(pos, card.key)
        self._target = (k, col)
        self.mark.setGeometry(r)
        self.mark.show()
        self.mark.raise_()

    def drop(self) -> None:
        """Le module glissé posé là où est le trait (rien de glissé : rien)."""
        card, self.dragged = self.dragged, None
        if card is None:
            return
        self.mark.hide()
        card.aimed = False
        card.update()
        card.head.setCursor(Qt.CursorShape.OpenHandCursor)
        if self._target is not None:
            self.move_module(card.key, *self._target)
        self._target = None

    def move_module(self, key: str, before: str | None, col: int) -> None:
        """Le module `key` posé devant `before` (None : après les autres) dans la colonne `col`."""
        cols = self._freeze()
        n = self.columns(max(self.width(), self.column_width()))
        cols[key] = max(0, min(int(col), n - min(n, self.span.get(key, 1))))
        self.order.remove(key)
        self.order.insert(self.order.index(before) if before in self.order else len(self.order), key)
        self.keep()

    def default_layout(self) -> None:
        """La disposition d'office : tous les modules montrés, ouverts, à leur place."""
        self._blank()
        self.keep()

    # --- menus -----------------------------------------------------------------------------------------------------
    def card_menu(self, key: str) -> QMenu:
        """Le menu d'un module (clic droit sur son titre), construit sans être montré."""
        m = QMenu(self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        m.addAction(tr('Déplier') if key in self.folded else tr('Replier'), lambda: self.fold(key))
        m.addAction(tr('Masquer'), lambda: self.show_module(key, False))
        m.addSeparator()
        for n in range(1, min(MAX_SPAN, max(1, self.columns(self.width()))) + 1):
            a = m.addAction(tr('Largeur : 1 colonne') if n == 1 else tr('Largeur : {0} colonnes').format(n),
                            lambda s=n: self.set_span(key, s))
            a.setCheckable(True)
            a.setChecked(self.span.get(key, 1) == n)
        a = m.addAction(tr('Hauteur du contenu'), lambda: self.set_tall(key, 0))
        a.setEnabled(key in self.tall)
        m.addSeparator()
        m.addAction(tr('Disposition d’office'), self.default_layout)
        return m

    def fill_menu(self, m: QMenu) -> QMenu:
        """Le menu du bouton « Modules » : chaque module montré ou non, tout replier, la disposition d'office."""
        from .icons import icon
        m.clear()
        for k, card in self.cards.items():
            a = m.addAction(icon(card.icon_name), card.title)
            a.setCheckable(True)
            a.setChecked(k not in self.hidden)
            a.toggled.connect(lambda on, key=k: self.show_module(key, on))
        m.addSeparator()
        m.addAction(tr('Tout déplier'), lambda: self.fold_all(False))
        m.addAction(tr('Tout replier'), lambda: self.fold_all(True))
        m.addAction(tr('Disposition d’office'), self.default_layout)
        return m

    def button(self) -> QToolButton:
        """Le bouton « Modules » de la fenêtre ; il dit combien sont masqués."""
        from .icons import icon
        b = QToolButton()
        b.setIcon(icon('grid'))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        b.setToolTip(tr('Montrer ou masquer les modules, tout replier, revenir à la disposition d’office'))
        m = QMenu(b)
        m.aboutToShow.connect(lambda: self.fill_menu(m))
        b.setMenu(m)

        def label() -> None:
            n = len(self.hidden)
            b.setText(tr('Modules ({0} masqué(s))').format(n) if n else tr('Modules'))
        self.changed.connect(label)
        label()
        return b

    # --- mémoire ---------------------------------------------------------------------------------------------------
    def state(self) -> dict:
        return {'v': VERSION, 'ordre': list(self.order), 'replies': sorted(self.folded),
                'masques': sorted(self.hidden), 'largeurs': dict(self.span), 'hauteurs': dict(self.tall),
                'colonnes': {str(n): dict(c) for n, c in self.cols.items()}, 'fenetre': dict(self.window_state)}

    def _write(self) -> None:
        if self.settings is not None and self.key:
            self.settings.setValue(self.key, json.dumps(self.state(), ensure_ascii=False))

    def restore(self) -> bool:
        """L'organisation gardée, remise ; rien de gardé, illisible ou d'une autre version : celle d'office. Rend vrai
        si une organisation a été reprise. Un module inconnu est ignoré, un module neuf vient au bout."""
        self._blank()
        self.window_state = {}
        ok = False
        try:
            d = json.loads(str(self.settings.value(self.key, '') or '{}')) if self.settings is not None else {}
        except (ValueError, TypeError, RecursionError):
            d = {}
        if isinstance(d, dict) and d.get('v') == VERSION:
            self._read(d)
            ok = True
        self._apply()
        self.changed.emit()
        return ok

    def _read(self, d: dict) -> None:
        def keys(name) -> list:
            v = d.get(name)
            return [k for k in dict.fromkeys(x for x in v if isinstance(x, str)) if k in self.cards] \
                if isinstance(v, list) else []

        def table(v) -> dict:
            return {k: x for k, x in v.items() if k in self.cards} if isinstance(v, dict) else {}
        order = keys('ordre')
        self.order = order + [k for k in self.cards if k not in order]
        self.folded, self.hidden = set(keys('replies')), set(keys('masques'))
        self.span = {k: s for k, v in table(d.get('largeurs')).items() if (s := _whole(v, 1, MAX_SPAN, 1)) > 1}
        self.tall = {k: h for k, v in table(d.get('hauteurs')).items() if (h := _whole(v, 0, MAX_TALL)) > 0}
        cols = d.get('colonnes')
        for n, t in (cols.items() if isinstance(cols, dict) else ()):
            n = _whole(n, 0, 50)
            if n:
                self.cols[n] = {k: _whole(c, 0, n - 1) for k, c in table(t).items()}
        win = d.get('fenetre')
        self.window_state = {str(k): [_whole(x, 0, 20000) for x in v] for k, v in win.items()
                             if isinstance(v, list)} if isinstance(win, dict) else {}
