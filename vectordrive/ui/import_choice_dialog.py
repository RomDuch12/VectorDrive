"""Quelles versions importer ? (demande du 19/12 : « popup import si plusieurs choix possible, option import plusieurs
versions »). Montrée quand un AI ou un PDF s'importe vraiment de plusieurs façons (`io/import_choice`) et que le réglage
F10 › Fichiers › Importer est « Demander » : une case par version (le filaire, les contours de l'épaisseur du trait ;
les deux : chacun dans son calque, à la même place), une case par page, un aperçu de ce qui vient, et « Ne plus
demander », qui garde le choix dans le réglage. Demandée exprès (`open_versions`, 20/12) : montrée dans tous les cas."""
from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..core.document import Image, Shape
from ..core.geom import Contour, Path
from ..i18n import tr
from ..io.import_choice import Choice, Page, Probe

#: les contours de l'épaisseur, dans l'aperçu et devant leur case
STROKE_COLOR = '#e8710a'
#: au-delà, l'aperçu ne dessine que les premiers objets (la fenêtre reste vive)
PREVIEW_MAX = 6000
#: segments dessinés au plus : un dessin plus lourd est montré en lignes brisées, un point gardé sur plusieurs
PREVIEW_SEGMENTS = 12000
#: un tracé plus long (segments) est dessiné par morceaux : le temps est regardé entre deux
PREVIEW_PIECE = 200
#: temps passé au plus à dessiner l'aperçu (s) : un poste lent en montre une partie
PREVIEW_SECONDS = 0.2
#: la fenêtre change de taille : l'aperçu est étiré, puis redessiné quand elle ne bouge plus (ms)
SHARPEN_MS = 150
CAPS = (Qt.PenCapStyle.FlatCap, Qt.PenCapStyle.RoundCap, Qt.PenCapStyle.SquareCap)
JOINS = (Qt.PenJoinStyle.MiterJoin, Qt.PenJoinStyle.RoundJoin, Qt.PenJoinStyle.BevelJoin)


class Preview(QWidget):
    """Les versions cochées, superposées : les traits à leur épaisseur, le filaire par-dessus."""

    def __init__(self, probe: Probe, doc, shown: dict | None = None, parent=None):
        super().__init__(parent)
        self.probe = probe
        self.shown = shown or {}                         # tracés d'affichage déjà faits (`files.paint_entries`)
        self.visible = {id(it) for it in doc.iter_leaves(visible_only=True)}
        if not self.visible:                             # tout est masqué dans le fichier : montré quand même ici
            self.visible = {id(it) for it in doc.iter_leaves()}
        self.state = ('filaire', None)
        self._pix = None                                 # (état, taille) → image
        self._coarse: dict = {}                          # (tracé, pas) → sa ligne brisée
        self._sharpen = QTimer(self)
        self._sharpen.setSingleShot(True)
        self._sharpen.setInterval(SHARPEN_MS)
        self._sharpen.timeout.connect(lambda: self._redraw())
        self.setMinimumSize(340, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def show_choice(self, c: Choice) -> None:
        self.state = (c.traits, c.pages)
        self.update()

    def _qpath(self, path):
        got = self.shown.get(id(path))
        if got is not None and got[0] is path:
            return got[1]
        from .canvas import _cull_rect, to_qpath
        q = to_qpath(path)
        self.shown[id(path)] = (path, q, _cull_rect(q))
        return q

    def _box(self, it):
        """L'encombrement d'un objet ; celui de son tracé d'affichage s'il est fait : l'exact, sur 240 000 courbes,
        prend une seconde."""
        got = self.shown.get(id(it.path)) if isinstance(it, Shape) else None
        if got is None or got[0] is not it.path:
            return it.bbox()
        r = got[1].controlPointRect()
        return r.left(), r.top(), r.right(), r.bottom()

    @staticmethod
    def _segments(path) -> int:
        return sum(len(c.segments) for c in path.contours) if path else 0

    def _light(self, path, step: int) -> list:
        """Les morceaux du tracé d'affichage ; `step` > 1 (dessin lourd) : des lignes brisées, un point gardé sur
        `step`."""
        if step <= 1 and self._segments(path) <= PREVIEW_PIECE:
            return [self._qpath(path)]
        key = (id(path), step)
        out = self._coarse.get(key)
        if out is None and step <= 1:
            from .canvas import to_qpath
            out = []
            for c in path.contours:
                segs = (c.close() if c.closed else c).segments
                if len(segs) <= PREVIEW_PIECE:
                    out.append(to_qpath(Path([c])))
                else:
                    out += [to_qpath(Path([Contour(segs[i:i + PREVIEW_PIECE], False)]))
                            for i in range(0, len(segs), PREVIEW_PIECE)]
            self._coarse[key] = out
        elif out is None:
            out = []
            for c in path.contours[::step if len(path.contours) > PREVIEW_SEGMENTS // 4 else 1]:
                n = len(c.segments)
                if not n:
                    continue
                keep = min(n, max(4, n // step))
                pts = [c.segments[i * n // keep].start for i in range(keep)]
                pts.append(pts[0] if c.closed else c.segments[-1].end)
                pts = [QPointF(a[0], a[1]) for a in pts]
                for i in range(0, len(pts) - 1, PREVIEW_PIECE):
                    q = QPainterPath()
                    q.addPolygon(QPolygonF(pts[i:i + PREVIEW_PIECE + 1]))
                    out.append(q)
            self._coarse[key] = out
        return out

    def _draw(self, p: QPainter, w: int, h: int) -> None:
        end = time.perf_counter() + PREVIEW_SECONDS
        from .canvas import canvas_background
        from .theme import canvas_colors, ink
        cc = canvas_colors()
        p.fillRect(0, 0, w, h, canvas_background(cc, h))
        traits, pages = self.state
        taken = [pg for pg in self.probe.pages if pages is None or pg.number in pages]
        items = [it for pg in taken for it in pg.items if id(it) in self.visible][:PREVIEW_MAX]
        boxes = [b for b in (self._box(it) for it in items) if b]
        if not boxes or not traits:
            return
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        pad = self.probe.thick / 2
        x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
        k = min((w - 16) / max(x1 - x0, 1e-6), (h - 16) / max(y1 - y0, 1e-6))
        view = QTransform(k, 0, 0, -k, w / 2 - (x0 + x1) / 2 * k, h / 2 + (y0 + y1) / 2 * k)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setTransform(view)
        wires = [(it, it.path if isinstance(it, Shape) else getattr(it, 'outline', None)) for it in items]
        strokes = [s for pg in taken for s in pg.strokes if id(s[0]) in self.visible] if traits != 'filaire' else []
        step = -(-(sum(self._segments(path) for _it, path in wires) + sum(self._segments(s[1]) for s in strokes))
                 // PREVIEW_SEGMENTS)
        replaced = set()
        if strokes:
            color = QColor(STROKE_COLOR)
            color.setAlpha(150)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for it, path, width, cap, join in strokes:
                if not it.filled and 'pdf_blanc' not in it.extra:
                    replaced.add(id(it))                 # « contours » seuls : à la place du tracé
                pen = QPen(color, max(width, 2.0 / k))   # un filet se voit encore
                pen.setCapStyle(CAPS[cap] if 0 <= cap < 3 else CAPS[0])
                pen.setJoinStyle(JOINS[join] if 0 <= join < 3 else JOINS[0])
                p.setPen(pen)
                for q in self._light(path, step) if time.perf_counter() < end else ():
                    if time.perf_counter() > end:
                        break
                    p.drawPath(q)
        pen = QPen(QColor(ink('#000000')), 0)
        pen.setCosmetic(True)
        p.setPen(pen)
        end = max(end, time.perf_counter() + PREVIEW_SECONDS / 2)        # le filaire, même après de longs contours
        for it, path in wires:
            if traits == 'contours' and id(it) in replaced:
                continue
            if time.perf_counter() > end:
                break
            if path:
                for q in self._light(path, step):
                    if time.perf_counter() > end:
                        break
                    p.drawPath(q)
            elif isinstance(it, Image):
                b = it.bbox()
                p.drawRect(QRectF(b[0], b[1], b[2] - b[0], b[3] - b[1]))

    def _redraw(self) -> None:
        self._pix = None
        self.update()

    def paintEvent(self, _ev) -> None:                   # noqa: N802 (API Qt)
        dpr = self.devicePixelRatioF()
        state, size = self.state, (self.width(), self.height(), dpr)
        if self._pix is None or self._pix[0] != state:
            pm = QPixmap(max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)))
            pm.setDevicePixelRatio(dpr)
            q = QPainter(pm)
            try:
                self._draw(q, self.width(), self.height())
            finally:
                q.end()
            self._pix = (state, size, pm)
        elif self._pix[1] != size:                       # redimensionnée : étirée, nette ensuite
            self._sharpen.start()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(self.rect(), self._pix[2])
        p.end()


def _mm(v: float) -> str:
    """Une épaisseur : deux décimales, trois sous le dixième."""
    from PySide6.QtCore import QLocale
    return QLocale().toString(v, 'f', 3 if v < 0.1 else 2)


class ImportChoiceDialog(QDialog):
    """`choice()` : ce qui est coché ; `never()` : le garder sans plus demander (pas proposé si `once` : la fenêtre
    vient d'être demandée, et elle dit aussi quand il n'y a qu'une version)."""

    def __init__(self, parent, name: str, probe: Probe, doc, shown: dict | None = None, *, opening: bool = False,
                 once: bool = False):
        super().__init__(parent)
        wire_only = not probe.read and not probe.pages   # un .ai d'avant la version 9 : lu sans relevé, montré ici
        if wire_only:
            probe = Probe([Page(1, list(doc.iter_leaves()))])
        self.probe = probe
        self.setWindowTitle(tr('Ouvrir : quelles versions ?') if opening else tr('Importer : quelles versions ?'))
        lay = QVBoxLayout(self)
        head = QLabel(name)
        head.setTextFormat(Qt.TextFormat.PlainText)      # un nom de fichier, jamais du texte mis en forme
        f = head.font()
        f.setBold(True)
        head.setFont(f)
        head.setWordWrap(True)
        lay.addWidget(head)
        row = QHBoxLayout()
        lay.addLayout(row, 1)
        left = QVBoxLayout()
        row.addLayout(left)
        self.w_wire = self.w_strokes = self.w_pages = self.w_alone = None
        if not probe.several():
            self.w_alone = QLabel(
                tr('Ce format ne vient qu’en filaire (un AI d’avant la version 9, en PostScript) : rien à choisir.')
                if wire_only else
                tr('Une seule version dans ce fichier : il n’a ni trait épais, ni plusieurs pages dessinées. Il vient '
                   'tel quel.'))
            self.w_alone.setWordWrap(True)
            left.addWidget(self.w_alone)
        if probe.count:
            note = QLabel(tr('Ce fichier a des traits épais. Cochez une version ou plusieurs : chacune vient dans son '
                             'calque, à la même place.'))
            note.setWordWrap(True)
            left.addWidget(note)
            self.w_wire = QCheckBox(tr('Filaire : le tracé seul'))
            self.w_wire.setChecked(True)
            left.addWidget(self.w_wire)
            a, b = _mm(probe.thin), _mm(probe.thick)
            self.w_strokes = QCheckBox(tr('Contours de l’épaisseur du trait'))
            left.addWidget(self.w_strokes)
            size = QLabel(tr('{0} trait(s) de {1} mm').format(probe.count, a) if a == b else
                          tr('{0} trait(s) de {1} à {2} mm').format(probe.count, a, b))
            size.setContentsMargins(24, 0, 0, 0)
            size.setStyleSheet(f'color: {STROKE_COLOR};')
            left.addWidget(size)
            for w in (self.w_wire, self.w_strokes):
                w.toggled.connect(lambda _=False: self._changed())
        if len(probe.pages) > 1:
            box = QGroupBox(tr('Pages ou plans de travail'))
            bl = QVBoxLayout(box)
            self.w_pages = QListWidget()
            for pg in probe.pages:
                it = QListWidgetItem(tr('Page {0} : {1} objet(s)').format(pg.number, len(pg.items)))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                it.setData(Qt.ItemDataRole.UserRole, pg.number)
                self.w_pages.addItem(it)
            self.w_pages.itemChanged.connect(lambda _it: self._changed())
            bl.addWidget(self.w_pages)
            buttons = QHBoxLayout()
            for text, on in ((tr('Toutes'), True), (tr('Aucune'), False)):
                b = QPushButton(text)
                b.setAutoDefault(False)
                b.clicked.connect(lambda _=False, v=on: self.check_pages(v))
                buttons.addWidget(b)
            bl.addLayout(buttons)
            left.addWidget(box, 1)
        else:
            left.addStretch(1)
        self.preview = Preview(probe, doc, shown)
        row.addWidget(self.preview, 1)
        self.w_never = QCheckBox(tr('Ne plus demander, garder ce choix'))
        self.w_never.setToolTip(tr('Se change dans F10 › Fichiers › Importer › « Traits des PDF et AI ». Toutes les '
                                   'pages d’un fichier viennent alors'))
        self.w_never.setVisible(not once)
        lay.addWidget(self.w_never)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.b_ok = self.box.button(QDialogButtonBox.StandardButton.Ok)
        self.b_ok.setText(tr('Ouvrir') if opening else tr('Importer'))
        self.box.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Annuler'))
        from .okcancel import prominent
        prominent(self.box)
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        lay.addWidget(self.box)
        self.b_ok.setDefault(True)
        self.resize(760, 420)
        self._changed()

    def check_pages(self, on: bool) -> None:
        self.w_pages.blockSignals(True)
        for i in range(self.w_pages.count()):
            self.w_pages.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.w_pages.blockSignals(False)
        self._changed()

    def choice(self) -> Choice | None:
        """Ce qui est coché ; None : rien à prendre."""
        wire = self.w_wire is None or self.w_wire.isChecked()
        strokes = self.w_strokes is not None and self.w_strokes.isChecked()
        if not wire and not strokes:
            return None
        pages = None
        if self.w_pages is not None:
            rows = [self.w_pages.item(i) for i in range(self.w_pages.count())]
            on = tuple(r.data(Qt.ItemDataRole.UserRole) for r in rows if r.checkState() == Qt.CheckState.Checked)
            if not on:
                return None
            pages = None if len(on) == len(rows) else on
        return Choice('les_deux' if wire and strokes else 'contours' if strokes else 'filaire', pages)

    def never(self) -> bool:
        return self.w_never.isChecked()

    def _changed(self) -> None:
        c = self.choice()
        self.b_ok.setEnabled(c is not None)
        self.preview.show_choice(c if c is not None else Choice(''))
