"""Les ensembles liés marqués dans une liste du panneau FAO (demande du 08/12 : « Encadrer les ensembles liés » ;
réponse du 09/12 : « Opération liée à toutes celles utilisées ») : un calque transparent posé sur la zone visible de la
liste. Les membres d'un ensemble ne se suivent pas forcément (`cam.linked_sets`) : un cadre autour de la suite des
lignes ferait croire qu'une ligne du milieu en est. Chaque ensemble a donc sa couleur et sa voie dans la marge de
gauche : une barre pleine sur ses lignes membres seulement, un pointillé de la même couleur qui les relie par-dessus les
lignes qui n'en sont pas, et un fond léger de sa couleur sur ses lignes. Deux ensembles entrelacés prennent deux voies
et deux couleurs ; ceux qui ne se chevauchent pas reprennent la première voie. Orangé : un ensemble à moitié actif. Le
calque ne prend ni la souris ni le clavier : les clics, bulles et menus restent ceux de la liste."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

#: couleurs des ensembles, d'un ensemble au suivant (deux ensembles entrelacés ne se confondent pas ; pas d'orangé)
COLORS = ('#7048e8', '#1c7ed6', '#2f9e44', '#c2255c', '#0c8599', '#9c36b5')
#: ensemble à moitié actif (un dessin d'avant) : orangé, comme le bouton marche/arrêt « en partie »
HALF = '#e8590c'
#: largeur d'une barre (px)
BAR = 3
#: d'une voie à la suivante (px)
LANE = 5
#: opacité du fond des lignes membres (sur 255)
TINT = 34


class LinkFrames(QWidget):
    """Les ensembles liés de la liste `view` (QTableWidget ou QListWidget). `marks()` rend, par ensemble,
    (rangs des lignes membres, à moitié actif)."""

    def __init__(self, view, marks):
        super().__init__(view)                           # sur la liste, pas dans sa zone qui défile
        self.view, self.marks = view, marks
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.viewport().installEventFilter(self)
        view.verticalScrollBar().valueChanged.connect(self._scrolled)     # (méthode : débranchée avec le calque)
        view.horizontalScrollBar().valueChanged.connect(self._scrolled)
        self.place()
        self.show()                                      # (posé sur une liste déjà montrée : montré lui aussi)

    def _scrolled(self, _value: int) -> None:
        """La liste a défilé : les marques redessinées à la place de leurs lignes."""
        self.update()

    def place(self) -> None:
        """Sur la zone visible de la liste, au-dessus d'elle."""
        self.setGeometry(self.view.viewport().geometry())
        self.raise_()

    def eventFilter(self, obj, ev) -> bool:                       # noqa: N802 — API Qt
        if ev.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show):
            self.place()
        return False

    def sets(self) -> list:
        """[(lignes membres triées, couleur, voie)] : un par ensemble d'au moins une ligne de la liste. La voie : la
        première libre sur toute l'étendue de l'ensemble (de sa première à sa dernière ligne)."""
        n = self.view.model().rowCount()
        out, ends = [], []                               # ends[voie] : dernière ligne occupée
        for k, (rows, half) in enumerate(self.marks() or ()):
            rows = sorted({r for r in rows if 0 <= r < n})
            if not rows:
                continue
            lane = next((i for i, e in enumerate(ends) if e < rows[0]), len(ends))
            if lane == len(ends):
                ends.append(rows[-1])
            else:
                ends[lane] = rows[-1]
            out.append((rows, HALF if half else COLORS[k % len(COLORS)], lane))
        return out

    def _runs(self, rows) -> list:
        """Les suites de lignes membres qui se touchent, montrées : [(rectangle de la première, de la dernière)]."""
        m = self.view.model()
        out, cur = [], []
        for r in rows:
            rect = self.view.visualRect(m.index(r, 0))
            if rect.isEmpty():                           # ligne cachée (filtre) : coupe la suite
                cur = []
                continue
            if cur and r == cur[-1][0] + 1:
                cur.append((r, rect))
            else:
                cur = [(r, rect)]
                out.append(cur)
        return [(c[0][1], c[-1][1]) for c in out]

    def rects(self) -> list:
        """[(rectangle, couleur)] : les barres pleines, une par suite de lignes membres, dans la voie de l'ensemble."""
        out = []
        for rows, color, lane in self.sets():
            for ra, rb in self._runs(rows):
                out.append((QRect(lane * LANE, ra.top(), BAR, rb.bottom() - ra.top() + 1), color))
        return out

    def dashes(self) -> list:
        """[(x, haut, bas, couleur)] : les pointillés qui relient deux suites d'un même ensemble, par-dessus les
        lignes qui n'en sont pas."""
        out = []
        for rows, color, lane in self.sets():
            runs = self._runs(rows)
            x = lane * LANE + BAR // 2
            out += [(x, a[1].bottom() + 1, b[0].top() - 1, color) for a, b in zip(runs, runs[1:])]
        return out

    def tints(self) -> list:
        """[(rectangle, couleur)] : le fond léger des lignes membres, sur toute la largeur."""
        out = []
        for rows, color, _lane in self.sets():
            for ra, rb in self._runs(rows):
                out.append((QRect(0, ra.top(), self.width(), rb.bottom() - ra.top() + 1), color))
        return out

    def paintEvent(self, _ev) -> None:                             # noqa: N802 — API Qt
        bars = self.rects()
        if not bars:
            return
        p = QPainter(self)
        for r, color in self.tints():
            c = QColor(color)
            c.setAlpha(TINT)
            p.fillRect(r, c)
        for x, top, bottom, color in self.dashes():
            pen = QPen(QColor(color), 1, Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.drawLine(x, top, x, bottom)
        for r, color in bars:
            p.fillRect(r, QColor(color))
        p.end()
