"""Les ensembles liés marqués dans une liste du panneau FAO (demande du 08/12 : « Encadrer les ensembles liés » ;
réponse du 09/12 : « Opération liée à toutes celles utilisées ») : un calque transparent posé sur la zone visible de la
liste. Les membres d'un ensemble ne se suivent pas forcément (`cam.linked_sets`) : un cadre autour de la suite des
lignes ferait croire qu'une ligne du milieu en est. Chaque ensemble a donc sa couleur et sa voie dans la marge de
gauche : une barre pleine sur ses lignes membres seulement, un pointillé de la même couleur qui les relie par-dessus les
lignes qui n'en sont pas, et un fond léger de sa couleur sur ses lignes. Deux ensembles entrelacés prennent deux voies
et deux couleurs ; ceux qui ne se chevauchent pas reprennent la première voie. Orangé : un ensemble à moitié actif. Le
calque ne prend ni la souris ni le clavier : les clics, bulles et menus restent ceux de la liste.

Demande du 14/12 (« plusieurs groupes liés plusieurs cadres différenciés couleurs ») : chaque suite de lignes membres
est aussi dans un cadre de la couleur de son ensemble (`frames`) ; la couleur vient de l'appelant (`colors` :
`cam.linked_sets.colors`, stable et gardée dans le dessin), sinon de son rang ; sur un fond sombre, elle est éclaircie
(`shade`)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QWidget

from ..cam.linked_sets import PALETTE, PALETTE_DARK

#: couleurs des ensembles, d'un ensemble au suivant (deux ensembles entrelacés ne se confondent pas ; pas d'orangé)
COLORS = PALETTE
#: ensemble à moitié actif (un dessin d'avant) : orangé, comme le bouton marche/arrêt « en partie »
HALF = '#e8590c'
#: largeur d'une barre (px)
BAR = 3
#: d'une voie à la suivante (px)
LANE = 5
#: opacité du fond des lignes membres (sur 255)
TINT = 34
#: épaisseur du cadre d'une suite de lignes membres (px)
FRAME = 2
#: sur un fond sombre : la couleur de chacune (`cam.linked_sets.PALETTE_DARK` ; l'orangé : le même, plus clair)
ON_DARK = dict(zip(PALETTE, PALETTE_DARK), **{HALF: '#ff922b'})
#: sur un fond sombre, une autre couleur (gardée d'une version d'avant…) : part de blanc mêlée
LIFT = 0.4


def shade(color: str, dark: bool) -> str:
    """La couleur peinte : telle quelle sur un fond clair ; sur un fond sombre, sa sœur plus claire (`ON_DARK`), ou
    mêlée de `LIFT` de blanc (lisible)."""
    if not dark:
        return color
    if str(color).lower() in ON_DARK:
        return ON_DARK[str(color).lower()]
    c = QColor(color)
    return QColor(*(round(v + (255 - v) * LIFT) for v in (c.red(), c.green(), c.blue()))).name()


class LinkFrames(QWidget):
    """Les ensembles liés de la liste `view` (QTableWidget ou QListWidget). `marks()` rend, par ensemble,
    (rangs des lignes membres, à moitié actif) ; `colors()`, s'il est donné, la couleur de chacun, dans le même
    ordre (vide : celle de son rang)."""

    def __init__(self, view, marks, colors=None):
        super().__init__(view)                           # sur la liste, pas dans sa zone qui défile
        self.view, self.marks, self.colors = view, marks, colors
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
        given = list(self.colors() or ()) if callable(self.colors) else []
        for k, (rows, half) in enumerate(self.marks() or ()):
            rows = sorted({r for r in rows if 0 <= r < n})
            if not rows:
                continue
            lane = next((i for i, e in enumerate(ends) if e < rows[0]), len(ends))
            if lane == len(ends):
                ends.append(rows[-1])
            else:
                ends[lane] = rows[-1]
            own = given[k] if k < len(given) and given[k] else COLORS[k % len(COLORS)]
            out.append((rows, HALF if half else own, lane))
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

    def frames(self) -> list:
        """[(rectangle, couleur)] : le cadre de chaque suite de lignes membres, de la voie de son ensemble au bord
        droit (14/12 : un cadre de sa couleur par ensemble)."""
        out = []
        for rows, color, lane in self.sets():
            for ra, rb in self._runs(rows):
                x = lane * LANE
                out.append((QRect(x, ra.top(), max(1, self.width() - x), rb.bottom() - ra.top() + 1), color))
        return out

    def dark(self) -> bool:
        """La liste a-t-elle un fond sombre (thème sombre) ?"""
        return self.view.palette().color(QPalette.ColorRole.Base).lightness() < 128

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
        dark = self.dark()
        p = QPainter(self)
        for r, color in self.tints():
            c = QColor(shade(color, dark))
            c.setAlpha(TINT)
            p.fillRect(r, c)
        for r, color in self.frames():                   # (14/12) : le cadre de sa couleur
            p.setPen(QPen(QColor(shade(color, dark)), FRAME))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(FRAME // 2, FRAME // 2, -FRAME // 2, -FRAME // 2))
        for x, top, bottom, color in self.dashes():
            pen = QPen(QColor(shade(color, dark)), 1, Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.drawLine(x, top, x, bottom)
        for r, color in bars:
            p.fillRect(r, QColor(shade(color, dark)))
        p.end()
