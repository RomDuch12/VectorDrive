"""Mise en page qui passe à la ligne (barres d'outils qui tiennent dans une
fenêtre étroite) et étiquette tronquée (texte long qui n'élargit pas la
fenêtre)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QGroupBox, QLabel, QLayout, QSizePolicy, QWidget, QWidgetItem


#: la largeur souhaitée d'un panneau de colonne fait de rangées à la ligne (`RowFlow.natural`, `FlowBox.natural`) :
#: celle que la fenêtre donne d'office à la palette FAO (06/12)
PANEL_NATURAL = 300


class FlowLayout(QLayout):
    """Éléments les uns après les autres, à la ligne quand la place manque."""

    def __init__(self, parent=None, spacing: int = 4):
        super().__init__(parent)
        self._items: list = []
        self.setSpacing(spacing)

    def addItem(self, item) -> None:
        self._items.append(item)

    def addWidget(self, w, stretch: int = 0) -> None:     # stretch : sans objet ici (signature des QBoxLayout)
        self.addChildWidget(w)
        self.addItem(QWidgetItem(w))

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect) -> None:
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        s = QSize()
        for it in self._items:
            if not it.isEmpty():
                s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect, apply: bool) -> int:
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line = r.x(), r.y(), 0
        sp = self.spacing()
        for it in self._items:
            if it.isEmpty():
                continue
            hint = it.sizeHint()
            if x + hint.width() > r.right() + 1 and line > 0:
                x, y, line = r.x(), y + line + sp, 0
            if apply:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + sp
            line = max(line, hint.height())
        return y + line - rect.y() + m.bottom()


class RowFlow(FlowLayout):
    """Une rangée qui passe à la ligne comme `FlowLayout` (29/11 : la rangée du haut de la fenêtre Programme), mais
    dont la largeur naturelle (`sizeHint`) est celle d'une seule ligne ; dans chaque ligne, les éléments sont centrés
    en hauteur et ceux ajoutés avec un `stretch` prennent ce qui reste de la largeur (le choix de machine). `natural`
    (un attribut, 06/12) : cette largeur naturelle bornée à elle (ou à la largeur minimale) — la rangée d'un panneau de
    colonne (`PANEL_NATURAL`) ne fait pas une colonne vide plus large qu'une colonne par défaut."""
    natural: int | None = None

    def __init__(self, parent=None, spacing: int = 4):
        super().__init__(parent, spacing)
        self._stretch: dict = {}                         # id de l'élément → son étirement

    def addWidget(self, w, stretch: int = 0) -> None:
        super().addWidget(w)
        if stretch > 0:
            self._stretch[id(self._items[-1])] = stretch

    def takeAt(self, i: int):
        it = super().takeAt(i)
        if it is not None:
            self._stretch.pop(id(it), None)
        return it

    def sizeHint(self) -> QSize:
        shown = [it for it in self._items if not it.isEmpty()]
        m = self.contentsMargins()
        w = sum(it.sizeHint().width() for it in shown) + self.spacing() * max(0, len(shown) - 1)
        h = max((it.sizeHint().height() for it in shown), default=0)
        width = w + m.left() + m.right()
        if self.natural and width > self.natural:
            width = max(self.natural, self.minimumSize().width())
            return QSize(width, self.heightForWidth(width))
        return QSize(width, h + m.top() + m.bottom())

    def _place(self, rect, apply: bool) -> int:
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        sp = self.spacing()
        lines, cur, x = [], [], r.x()
        for it in self._items:                           # les lignes, comme `FlowLayout`
            if it.isEmpty():
                continue
            hint = it.sizeHint()
            if x + hint.width() > r.right() + 1 and cur:
                lines.append(cur)
                cur, x = [], r.x()
            cur.append(it)
            x += hint.width() + sp
        if cur:
            lines.append(cur)
        y = r.y()
        for i, line in enumerate(lines):
            height = max(it.sizeHint().height() for it in line)
            if apply:
                used = sum(it.sizeHint().width() for it in line) + sp * (len(line) - 1)
                weights = sum(self._stretch.get(id(it), 0) for it in line)
                extra = max(0, r.width() - used)
                x = r.x()
                for it in line:
                    hint = it.sizeHint()
                    share = extra * self._stretch.get(id(it), 0) // weights if weights else 0
                    width = min(hint.width() + share, max(hint.width(), it.maximumSize().width()))
                    it.setGeometry(QRect(QPoint(x, y + (height - hint.height()) // 2), QSize(width, hint.height())))
                    x += width + sp
            y += height + (sp if i < len(lines) - 1 else 0)
        return y - rect.y() + m.bottom()


class ElideLabel(QLabel):
    """Étiquette d'une ligne, tronquée (…) à la place disponible ; le texte
    entier en bulle d'aide."""

    def __init__(self, text: str = '', parent=None):
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text if text else '')

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        r = self.contentsRect()
        txt = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, r.width())
        p.drawText(r, int(self.alignment()) | int(Qt.AlignmentFlag.AlignVCenter), txt)


class FlowBox(QWidget):
    """Un bloc dont la hauteur minimale suit sa largeur : ses rangées `RowFlow` / `FlowLayout` passées à la ligne y
    tiennent même quand son parent ne demande pas la hauteur selon la largeur (un `QSplitter`, une `QDockWidget`). Pour
    les panneaux FAO (06/12) : leurs rangées de boutons passent à la ligne au lieu d'élargir la colonne. `natural` (un
    attribut, `PANEL_NATURAL` pour un panneau de colonne) : sa largeur souhaitée bornée à elle (ou à sa largeur
    minimale) — un panneau qui paraît dans une colonne vide ne la fait pas plus large."""
    natural: int | None = None

    def sizeHint(self) -> QSize:                         # noqa: N802 (API Qt)
        s = super().sizeHint()
        if self.natural and s.width() > self.natural:
            s.setWidth(max(self.natural, self.minimumSizeHint().width()))
            lay = self.layout()
            if lay is not None and lay.hasHeightForWidth():
                s.setHeight(max(s.height(), lay.totalHeightForWidth(s.width())))
        return s

    def minimumSizeHint(self) -> QSize:                  # noqa: N802 (API Qt)
        s = super().minimumSizeHint()
        lay = self.layout()
        if lay is not None and lay.hasHeightForWidth() and self.width() > 0:
            s.setHeight(max(s.height(), lay.totalMinimumHeightForWidth(self.width())))
        return s

    def resizeEvent(self, e) -> None:                    # noqa: N802 (API Qt)
        super().resizeEvent(e)
        if e.oldSize().width() != e.size().width():
            self.updateGeometry()                        # sa hauteur minimale à cette largeur


class ElideGroupBox(QGroupBox):
    """Un cadre dont le titre se tronque (…) à sa largeur au lieu de l'imposer à la colonne (06/12 : « FAO :
    opérations ») ; tronqué, le titre entier en bulle d'aide."""

    def __init__(self, title: str = '', parent=None):
        super().__init__(title, parent)
        self._full = title

    def title(self) -> str:
        return self._full

    def setTitle(self, title: str) -> None:              # noqa: N802 (API Qt)
        self._full = title
        self._elide()

    def minimumSizeHint(self) -> QSize:                  # noqa: N802 (API Qt) — la largeur de son contenu seul
        return QSize(QWidget.minimumSizeHint(self).width(), super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:                         # noqa: N802 (API Qt) — de même, pas celle du titre entier
        return QSize(QWidget.sizeHint(self).width(), super().sizeHint().height())

    def resizeEvent(self, e) -> None:                    # noqa: N802 (API Qt)
        super().resizeEvent(e)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, self.width() - 24))
        if shown != QGroupBox.title(self):
            QGroupBox.setTitle(self, shown)
        self.setToolTip(self._full if shown != self._full else '')
