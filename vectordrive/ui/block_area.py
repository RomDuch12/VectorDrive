"""Une fenêtre faite de blocs que l'utilisateur range lui-même (15/12 : « agrandir fenetre voire plein écran,
disposition full réglable + mémoire ») : des colonnes côte à côte, dans chacune des blocs l'un sous l'autre.

* redimensionner : les séparateurs, entre deux colonnes et entre deux blocs ;
* déplacer : glisser le titre d'un bloc au-dessus ou au-dessous d'un autre, ou au bord d'une colonne (une colonne de
  plus) ; au clavier ou sans glisser : le menu du titre (⋮ ou clic droit) ;
* replier (▾, il ne reste que le titre), masquer (✕ ; `blocks_menu` le remontre à sa place), agrandir pour un moment
  (⤢ ou double clic sur le titre : seul dans la fenêtre, puis rendu à sa place).

`state()` rend la disposition en types simples (JSON), `restore()` la remet : une disposition abîmée ou d'une autre
version est refusée (faux) sans rien changer ; un bloc inconnu y est sauté, un bloc absent reprend sa place d'office.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QScrollArea, QSizePolicy, QSplitter,
                               QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr

VERSION = 1
MAX_COLUMNS = 5
MIN_W, MIN_H = 170, 44                                   # une colonne, le contenu d'un bloc (px)
EDGE = 36                                                # bord d'une colonne où lâcher un bloc en fait une autre


class _Title(QFrame):
    """Le titre d'un bloc : repli, nom, état ; se glisse pour déplacer le bloc."""

    def __init__(self, block):
        super().__init__(block)
        self.setObjectName('vd_block_title')
        self.block = block
        self._press = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(tr('Glisser : déplacer ce bloc ; double clic : l’agrandir, puis le rendre à sa place ; clic '
                           'droit : toutes les actions'))

    def mousePressEvent(self, ev) -> None:               # noqa: N802 (API Qt)
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press = ev.globalPosition().toPoint()

    def mouseMoveEvent(self, ev) -> None:                # noqa: N802
        if self._press is None:
            return
        area, pos = self.block.area, ev.globalPosition().toPoint()
        if area.dragging is None and (pos - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        if area.dragging is None and not area.start_drag(self.block.key):
            self._press = None
            return
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        area.drag_to(area.host.mapFromGlobal(pos))

    def mouseReleaseEvent(self, ev) -> None:             # noqa: N802
        self._press = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if ev.button() == Qt.MouseButton.LeftButton:
            self.block.area.drop()

    def mouseDoubleClickEvent(self, ev) -> None:         # noqa: N802
        self._press = None
        if ev.button() == Qt.MouseButton.LeftButton:
            self.block.area.toggle_solo(self.block.key)

    def contextMenuEvent(self, ev) -> None:              # noqa: N802
        self.block.area.block_menu(self.block.key).exec(ev.globalPos())


class Block(QFrame):
    """Un bloc : son titre, son contenu."""

    def __init__(self, area, key: str, title: str, widget: QWidget):
        super().__init__(area.host)
        self.area, self.key, self.widget = area, key, widget
        self.setObjectName('vd_block')
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = _Title(self)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(2, 1, 2, 1)
        row.setSpacing(2)
        self.fold = self._button('▾', tr('Replier ou déplier ce bloc'), lambda: area.set_folded(key, not self.folded))
        row.addWidget(self.fold)
        self.title = QLabel(title)
        self.title.setObjectName('vd_block_name')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self.title, 1)
        self.menu = self._button('⋮', tr('Déplacer, replier, masquer ce bloc'), lambda: area.block_menu(key).exec(
            self.menu.mapToGlobal(QPoint(0, self.menu.height()))))
        self.big = self._button('⤢', tr('Agrandir ce bloc à toute la fenêtre, puis le rendre à sa place'),
                                lambda: area.toggle_solo(key))
        self.close_ = self._button('✕', tr('Masquer ce bloc (le bouton « Blocs » le remontre)'),
                                   lambda: area.hide_block(key))
        for b in (self.menu, self.big, self.close_):
            row.addWidget(b)
        lay.addWidget(self.bar)
        widget.setMinimumHeight(max(MIN_H, widget.minimumHeight()))
        lay.addWidget(widget, 1)
        self.folded = False

    def _button(self, text, tip, slot) -> QToolButton:
        b = QToolButton(self.bar)
        b.setText(text)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.setCursor(Qt.CursorShape.ArrowCursor)
        b.setFixedSize(22, 20)
        b.clicked.connect(lambda _=False: slot())
        return b

    def look(self, on: bool) -> None:
        """Montré replié (`on`) ou entier ; `folded`, l'état gardé, ne change pas (bloc agrandi pour un moment)."""
        self.fold.setText('▸' if on else '▾')
        self.widget.setVisible(not on)
        self.setMaximumHeight(self.bar.sizeHint().height() + 2 if on else 16777215)

    def minimumSizeHint(self) -> QSize:                  # noqa: N802 — le contenu défile : il n'impose pas sa largeur
        h = self.bar.sizeHint().height() + 2
        return QSize(MIN_W, h if self.folded else h + self.widget.minimumHeight())


class _Marker(QWidget):
    """Où le bloc glissé ira : un trait ou une bande à la couleur de la sélection, par-dessus les blocs."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAutoFillBackground(True)
        self.setBackgroundRole(self.palette().ColorRole.Highlight)
        self.hide()


class BlockArea(QScrollArea):
    """Les blocs et leurs colonnes. `changed` : la disposition a changé (déplacé, replié, masqué, montré)."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)                    # une fenêtre très petite : on défile, rien n'est coupé
        self.host = QWidget()
        self._lay = QVBoxLayout(self.host)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self.setWidget(self.host)
        self.blocks: dict = {}                           # clé → Block, dans l'ordre d'ajout
        self._cols: list = []                            # [{'w': largeur, 'keys': [clés]}] : les blocs montrés
        self._h: dict = {}                               # clé → hauteur
        self._hidden: dict = {}                          # clé → (colonne, rang, seul dans sa colonne)
        self._default: dict = {}
        self.solo_key = ''                               # bloc agrandi pour un moment
        self.dragging = None                             # (clé, cible) pendant un glisser
        self.split = None
        self._filled = False
        self._marker = _Marker(self.host)

    # --- contenu
    def add_block(self, key: str, title: str, widget: QWidget) -> Block:
        self.blocks[key] = Block(self, key, title, widget)
        return self.blocks[key]

    def set_default(self, columns, hidden=()) -> None:
        """La disposition d'office : `columns` [(largeur, [(clé, hauteur)…])…], montrée aussitôt ; `hidden` : les clés
        masquées d'office."""
        self._default = {'v': VERSION, 'colonnes': [{'l': w, 'blocs': [[k, h, False] for k, h in rows]}
                                                    for w, rows in columns],
                         'masques': [[k, 0, 0, False] for k in hidden]}
        self.reset()

    def reset(self) -> None:
        """La disposition d'office remise."""
        self.restore(self._default)

    # --- état gardé
    def state(self) -> dict:
        self._capture()
        return {'v': VERSION,
                'colonnes': [{'l': c['w'], 'blocs': [[k, self._h[k], self.blocks[k].folded] for k in c['keys']]}
                             for c in self._cols],
                'masques': [[k, *v] for k, v in self._hidden.items()]}

    def restore(self, st) -> bool:
        """La disposition `st` (`state`) remise ; faux, sans rien changer, si elle est abîmée ou d'une autre
        version."""
        try:
            if st['v'] != VERSION:
                return False
            seen, cols, hs, folded = set(), [], {}, set()
            for c in st['colonnes'][:MAX_COLUMNS]:
                keys = []
                for k, h, f in c['blocs']:
                    if k in self.blocks and k not in seen:
                        seen.add(k)
                        keys.append(k)
                        hs[k] = min(10000, max(MIN_H, int(h)))
                        if f is True:
                            folded.add(k)
                if keys:
                    cols.append({'w': min(10000, max(MIN_W, int(c['l']))), 'keys': keys})
            hidden = {}
            for k, col, row, alone in st['masques']:
                if k in self.blocks and k not in seen:
                    seen.add(k)
                    hidden[k] = (max(0, int(col)), max(0, int(row)), alone is True)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            return False
        if not cols:                                     # rien de montré : illisible pour l'utilisateur
            return False
        self.solo_key = ''
        self._cols, self._hidden = cols, hidden
        self._h = {k: hs.get(k, self._h.get(k, 160)) for k in self.blocks}
        for k in self.blocks:                            # un bloc neuf : à sa place d'office
            if k not in seen:
                i, j, h = next(((i, j, b[1]) for i, c in enumerate(self._default.get('colonnes', []))
                                for j, b in enumerate(c['blocs']) if b[0] == k), (0, 0, 160))
                self._h[k] = h
                col = self._cols[min(i, len(self._cols) - 1)]['keys']
                col.insert(min(j, len(col)), k)
        for k, b in self.blocks.items():
            b.folded = k in folded
        self._rebuild()
        return True

    def _capture(self) -> None:
        """Les tailles des séparateurs notées (fenêtre déjà mise en page, aucun bloc agrandi)."""
        if self.split is None or self.solo_key or not self._filled:
            return
        sizes = self.split.sizes()
        if len(sizes) != len(self._cols) or sum(sizes) <= 0:
            return
        for c, w, col in zip(self._cols, sizes, [self.split.widget(i) for i in range(len(sizes))], strict=True):
            c['w'] = max(MIN_W, w)
            for k, h in zip(c['keys'], col.sizes(), strict=False):
                if not self.blocks[k].folded and h > 0:  # replié : la hauteur d'avant
                    self._h[k] = h

    # --- construction
    def _rebuild(self) -> None:
        """Les séparateurs refaits d'après la disposition ; les blocs (leur contenu, leur saisie) sont les mêmes."""
        focus = QApplication.focusWidget()
        old = self.split
        shown = [{'w': 100, 'keys': [self.solo_key]}] if self.solo_key else self._cols
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(6)
        placed = set()
        for c in shown:
            col = QSplitter(Qt.Orientation.Vertical)
            col.setChildrenCollapsible(False)
            col.setHandleWidth(6)
            for k in c['keys']:
                b = self.blocks[k]
                placed.add(k)
                col.addWidget(b)
                b.look(b.folded and not self.solo_key)
                b.show()
                b.big.setText('⤡' if self.solo_key else '⤢')
                b.fold.setEnabled(not self.solo_key)
            filler = QWidget()                           # tous les blocs repliés : il prend le reste
            filler.setVisible(not self.solo_key and all(self.blocks[k].folded for k in c['keys']))
            col.addWidget(filler)
            split.addWidget(col)
        for k, b in self.blocks.items():
            if k not in placed:
                b.hide()
                b.setParent(self.host)
        self._lay.addWidget(split)
        self.split = split
        if old is not None:
            self._lay.removeWidget(old)
            old.hide()
            old.deleteLater()
        split.setGeometry(self.host.rect())              # sa place tout de suite (Qt la lui donnerait plus tard, et
        split.show()                                     # les tailles posées avant seraient étirées)
        self._marker.raise_()
        self._filled = False
        self._apply_sizes()
        QTimer.singleShot(0, self, self._settle)         # une fois la mise en page faite
        if focus is not None and self.isAncestorOf(focus) and focus.isVisibleTo(self):
            focus.setFocus(Qt.FocusReason.OtherFocusReason)

    def _apply_sizes(self) -> None:
        """Largeurs et hauteurs gardées, à l'échelle de la place d'aujourd'hui."""
        if self.split is not None and not self.solo_key:
            self._lay.activate()                         # le séparateur neuf à sa place, avant d'y répartir les blocs
            self.split.setSizes(self._scaled([c['w'] for c in self._cols],
                                             self.split.width() - 6 * (len(self._cols) - 1)))
            for i, c in enumerate(self._cols):
                col = self.split.widget(i)
                bar = self.blocks[c['keys'][0]].bar.sizeHint().height() + 2
                fold = [self.blocks[k].folded for k in c['keys']]
                room = max(0, col.height() - bar * sum(fold) - 6 * (len(fold) - 1))
                open_ = iter(self._scaled([self._h[k] for k, f in zip(c['keys'], fold, strict=True) if not f], room))
                col.setSizes([bar if f else next(open_) for f in fold] + [room if all(fold) else 0])

    def _settle(self) -> None:
        """Fenêtre montrée et mise en page : les tailles posées pour de bon (une fois par disposition) ; dès lors les
        séparateurs font foi."""
        if self._filled or not self.isVisible():
            return
        self._apply_sizes()
        self._filled = True

    @staticmethod
    def _scaled(values, room: int) -> list:
        total = sum(values)
        return [max(1, round(v * room / total)) for v in values] if total > 0 and room > 0 else list(values)

    def showEvent(self, ev) -> None:                     # noqa: N802
        super().showEvent(ev)
        QTimer.singleShot(0, self, self._settle)

    # --- actions
    def place_of(self, key: str):
        """(colonne, rang) du bloc, ou None s'il est masqué."""
        return next(((i, c['keys'].index(key)) for i, c in enumerate(self._cols) if key in c['keys']), None)

    def columns(self) -> list:
        """Les clés des blocs montrés, par colonne."""
        return [list(c['keys']) for c in self._cols]

    def hidden(self) -> list:
        return list(self._hidden)

    def is_shown(self, key: str) -> bool:
        return self.place_of(key) is not None

    def _changed(self) -> None:
        self._rebuild()
        self.changed.emit()

    def _take(self, key: str):
        """Le bloc retiré de sa colonne (disparue si elle est vide) ; rend (colonne, rang, seul)."""
        i, j = self.place_of(key)
        self._cols[i]['keys'].remove(key)
        alone = not self._cols[i]['keys']
        if alone:
            del self._cols[i]
        return i, j, alone

    def move_block(self, key: str, col: int, row: int | None = None) -> bool:
        """Le bloc `key` mis dans la colonne `col` au rang `row` (rangs et colonnes d'avant le déplacement) ; `row`
        None : seul dans une colonne neuve, avant la colonne `col`. Rend faux si rien ne change."""
        at = self.place_of(key)
        if at is None:
            return False
        before = self.columns()
        alone = len(before[at[0]]) == 1
        if row is None and (len(before) - alone >= MAX_COLUMNS or (alone and col in (at[0], at[0] + 1))):
            return False
        if row is not None and not 0 <= col < len(before):
            return False
        self._capture()
        self.solo_key = ''
        width = self._cols[at[0]]['w']
        i, j, gone = self._take(key)
        own = gone and row is not None and col == i
        if gone and i < col:
            col -= 1
        elif row is not None and col == i and not gone and j < row:
            row -= 1
        if row is None:
            mean = round(sum(c['w'] for c in self._cols) / len(self._cols)) if self._cols else width
            self._cols.insert(min(max(0, col), len(self._cols)), {'w': width if gone else mean, 'keys': [key]})
        elif own:                                        # (seul, dans sa propre colonne : elle revient)
            self._cols.insert(i, {'w': width, 'keys': [key]})
        else:
            keys = self._cols[col]['keys']
            keys.insert(min(max(0, row), len(keys)), key)
        if self.columns() == before:
            self._rebuild()
            return False
        self._changed()
        return True

    def hide_block(self, key: str) -> bool:
        """Le bloc masqué (sa place est retenue) ; le dernier montré ne se masque pas."""
        if self.place_of(key) is None or sum(len(c['keys']) for c in self._cols) < 2:
            return False
        self._capture()
        self.solo_key = ''
        self._hidden[key] = self._take(key)
        self._changed()
        return True

    def show_block(self, key: str) -> bool:
        """Le bloc masqué remis à sa place (sa colonne refaite s'il y était seul) ; déplié."""
        if key not in self._hidden:
            return False
        self._capture()
        self.solo_key = ''
        i, j, alone = self._hidden.pop(key)
        if alone and len(self._cols) < MAX_COLUMNS:
            mean = round(sum(c['w'] for c in self._cols) / len(self._cols))
            self._cols.insert(min(i, len(self._cols)), {'w': mean, 'keys': [key]})
        else:
            keys = self._cols[min(i, len(self._cols) - 1)]['keys']
            keys.insert(min(j, len(keys)), key)
        self.blocks[key].folded = False
        self._changed()
        return True

    def set_folded(self, key: str, on: bool) -> None:
        self._capture()
        self.solo_key = ''
        self.blocks[key].folded = bool(on)
        self._changed()

    def reveal(self, key: str) -> None:
        """Le bloc montré et déplié, où qu'il en soit (un champ qu'on veut voir)."""
        if self.solo_key and self.solo_key != key:
            self.solo('')
        if key in self._hidden:
            self.show_block(key)
        elif self.blocks[key].folded and not self.solo_key:
            self.set_folded(key, False)

    def solo(self, key: str = '') -> None:
        """Le bloc `key` seul dans toute la fenêtre, pour un moment ; '' : chacun à sa place."""
        if key == self.solo_key or (key and self.place_of(key) is None):
            return
        self._capture()
        self.solo_key = key
        self._rebuild()

    def toggle_solo(self, key: str) -> None:
        self.solo('' if self.solo_key else key)

    # --- menus (construits sans être montrés)
    def block_menu(self, key: str) -> QMenu:
        """Les actions du bloc `key`."""
        m = QMenu(self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        at, n = self.place_of(key), len(self._cols)
        b = self.blocks[key]

        def act(text, slot, on=True):
            a = m.addAction(text)
            a.setEnabled(bool(on))
            a.triggered.connect(lambda _=False: slot())
        act(tr('Rendre à sa place') if self.solo_key else tr('Agrandir à toute la fenêtre'),
            lambda: self.toggle_solo(key))
        if at is None or self.solo_key:
            return m
        act(tr('Déplier') if b.folded else tr('Replier'), lambda: self.set_folded(key, not b.folded))
        act(tr('Masquer'), lambda: self.hide_block(key), sum(len(c['keys']) for c in self._cols) > 1)
        m.addSeparator()
        i, j = at
        alone = len(self._cols[i]['keys']) == 1
        act(tr('Monter'), lambda: self.move_block(key, i, j - 1), j > 0)
        act(tr('Descendre'), lambda: self.move_block(key, i, j + 2), j < len(self._cols[i]['keys']) - 1)
        act(tr('Dans la colonne de gauche'), lambda: self.move_block(key, i - 1, 9999), i > 0)
        act(tr('Dans la colonne de droite'), lambda: self.move_block(key, i + 1, 9999), i < n - 1)
        act(tr('Nouvelle colonne à gauche'), lambda: self.move_block(key, i), not alone and n < MAX_COLUMNS)
        act(tr('Nouvelle colonne à droite'), lambda: self.move_block(key, i + 1), not alone and n < MAX_COLUMNS)
        return m

    def blocks_menu(self, menu: QMenu) -> QMenu:
        """`menu` rempli : un bloc par ligne, coché s'il est montré."""
        menu.clear()
        for key, b in self.blocks.items():
            a = menu.addAction(self.name_of(key))
            a.setCheckable(True)
            a.setChecked(self.is_shown(key))
            a.setEnabled(not self.is_shown(key) or sum(len(c['keys']) for c in self._cols) > 1)
            a.toggled.connect(lambda on, k=key: self.show_block(k) if on else self.hide_block(k))
        return menu

    def name_of(self, key: str) -> str:
        return str(self.blocks[key].property('vd_name') or self.blocks[key].title.text())

    # --- glisser
    def start_drag(self, key: str) -> bool:
        if self.solo_key or self.place_of(key) is None:
            return False
        self._capture()
        self.dragging = (key, None)
        return True

    def target_at(self, pos: QPoint):
        """La cible d'un bloc lâché en `pos` (repère de `host`) : (colonne, rang ou None pour une colonne neuve avant
        celle-ci, rectangle à montrer), ou None hors des colonnes."""
        n = len(self._cols)
        for i in range(n):
            col = self.split.widget(i)
            r = QRect(col.mapTo(self.host, QPoint(0, 0)), col.size())
            if not r.adjusted(-3, 0, 3, 0).contains(pos):
                continue
            edge = min(EDGE, r.width() // 5)
            if pos.x() < r.left() + edge and n < MAX_COLUMNS:
                return i, None, QRect(max(0, r.left() - 3), r.top(), 6, r.height())
            if pos.x() > r.right() - edge and n < MAX_COLUMNS:
                return i + 1, None, QRect(min(self.host.width() - 6, r.right() - 2), r.top(), 6, r.height())
            y = r.top()
            for j, k in enumerate(self._cols[i]['keys']):
                b = self.blocks[k]
                q = QRect(b.mapTo(self.host, QPoint(0, 0)), b.size())
                if pos.y() < q.center().y():
                    return i, j, QRect(r.left(), max(0, q.top() - 3), r.width(), 5)
                y = q.bottom()
            return i, len(self._cols[i]['keys']), QRect(r.left(), min(self.host.height() - 5, y), r.width(), 5)
        return None

    def drag_to(self, pos: QPoint) -> None:
        if self.dragging is None:
            return
        got = self.target_at(pos)
        self.dragging = (self.dragging[0], got)
        self._marker.setVisible(got is not None)
        if got is not None:
            self._marker.setGeometry(got[2])
            self._marker.raise_()

    def cancel_drag(self) -> bool:
        """Le glisser abandonné (Échap) ; faux s'il n'y en avait pas."""
        on, self.dragging = self.dragging is not None, None
        self._marker.hide()
        return on

    def drop(self) -> bool:
        """Le bloc glissé posé sur sa cible ; faux sans glisser ni cible."""
        got = self.dragging
        self.cancel_drag()
        if got is None or got[1] is None:
            return False
        return self.move_block(got[0], got[1][0], got[1][1])
