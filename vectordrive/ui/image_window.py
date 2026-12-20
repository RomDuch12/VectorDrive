"""Fenêtre « Images du dessin » (demande du 19/12) : non bloquante, à côté du dessin. Une image à la fois — celle de la
sélection, ou choisie dans la liste, même verrouillée : opacité, sous les contours, verrou, calage sur le dessin par
deux points — et la comparaison (contours en filaire au-dessus des images, leur couleur). Et `ImageFitTool`, l'outil de
calage. Les commandes sont dans `mainwin/images.py`."""
from __future__ import annotations

import math
import weakref

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPolygonF, QTransform
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QSpinBox, QVBoxLayout, QWidget)

from ..core import underlay as U
from ..i18n import tr
from .tools import Tool, _cc, _pen


class ImageFitTool(Tool):
    #: écart minimal des deux repères, et de leurs places (pixels de l'écran) : en dessous, l'échelle et la rotation
    #: ne seraient que le tremblement de la main
    MIN_PX = 5.0

    """Caler une image : un point de l'image, sa place sur le dessin, un second point de l'image, sa place. Les points
    de l'image se cliquent librement (l'accrochage tirerait vers un contour voisin), ceux du dessin s'accrochent (F3).
    Entrée après la première paire : déplacement seul ; Maj au dernier clic : sans changer l'échelle.
    `apply(m, échelle, rotation)` fait le calage."""

    def __init__(self, canvas, image, apply):
        super().__init__(canvas)
        self.image, self.callback = image, apply
        self.pts: list = []
        self.cur = None
        self.say()

    def on_image(self) -> bool:
        """Le prochain clic désigne-t-il un point de l'image ?"""
        return len(self.pts) % 2 == 0

    def say(self) -> None:
        steps = (tr('Calage : cliquez un premier repère sur l’image'),
                 tr('Cliquez sa place sur le dessin (accrochage F3)'),
                 tr('Cliquez un second repère sur l’image, loin du premier (Entrée : déplacer seulement)'),
                 tr('Cliquez sa place sur le dessin (Maj : sans changer l’échelle)'))
        self.c.measured.emit(steps[min(len(self.pts), 3)])

    def _point(self, sp, dp):
        if not self.on_image():
            return dp
        self.c._snap_hit = None                          # point de l'image : ni accroché, ni marqué comme tel
        return self.c.to_doc(sp)

    def snap_exclude(self):
        """L'image calée part avec le calage : ses propres coins n'attirent pas les places."""
        return [self.image]

    def _too_near(self, q) -> bool:
        """Le point `q` est-il trop près de celui de la première paire (repère ou place) pour donner une direction ?"""
        n = len(self.pts)
        return n >= 2 and math.dist(q, self.pts[n - 2]) * self.c.scale < self.MIN_PX

    @staticmethod
    def _shift(ev) -> bool:
        return ev is not None and bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)

    def press(self, sp, dp, ev):
        q = self._point(sp, dp)
        if self._too_near(q):
            self.c.measured.emit(tr('Trop près du premier point : cliquez plus loin, ou rapprochez la vue'))
            return
        self.pts.append(q)
        if len(self.pts) == 4:
            self.finish(not self._shift(ev))
            return
        self.say()
        self.c.overlay_update()

    def finish(self, scale: bool = True) -> None:
        pts, self.pts, self.cur = self.pts, [], None
        self.callback(*U.fit(*pts, scale=scale))
        self.c.toolFinished.emit()

    def key(self, ev):
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and len(self.pts) in (2, 3):
            self.pts = self.pts[:2]
            self.finish()
            return True
        return False

    def move(self, sp, dp, ev):
        self.cur = self._point(sp, dp)
        if len(self.pts) == 3 and not self._too_near(self.cur):
            try:
                _m, k, turn = U.fit(*self.pts, self.cur, scale=not self._shift(ev))
                self.c.measured.emit(tr('Échelle × {0:.4f}, rotation {1:.2f}°').format(k, turn))
            except ValueError:
                pass
        self.c.overlay_update()

    def paint(self, p: QPainter):
        if not self.pts:
            return
        pts = list(self.pts) + ([self.cur] if self.cur is not None else [])
        p.setPen(_pen(_cc('measure'), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i, q in enumerate(pts):                      # rond : repère de l'image ; carré : sa place
            s = self.c.to_screen(*q)
            if i % 2:
                p.drawRect(QRectF(s.x() - 4, s.y() - 4, 8, 8))
                p.drawLine(self.c.to_screen(*pts[i - 1]), s)
            else:
                p.drawEllipse(s, 5, 5)
        if len(pts) == 2 or (len(pts) == 4 and not self._too_near(self.cur)):      # son cadre, où elle irait
            try:
                m = U.fit(*pts)[0]
            except ValueError:
                return
            p.setPen(_pen(_cc('preview'), 1, Qt.PenStyle.DashLine))
            p.drawPolygon(QPolygonF([QPointF(self.c.to_screen(*m.apply(q))) for q in self.image.corners()]))

    def cancel(self):
        self.pts, self.cur = [], None


class GapOverlay:
    """Les écarts entre une image et les contours, par-dessus le dessin (hors du document) : rouge, de l'encre sans
    contour ; bleu, un contour sans encre. Refaits peu après chaque changement du dessin ou de l'image."""

    def __init__(self, win, image):
        self.win, self.image = win, image
        self.doc = weakref.ref(win.canvas.doc)
        self.at = U.rank(win.canvas.doc, image)
        self.small = (None, None)                        # (octets, image réduite) : décodée une fois
        self.ink = (None, None)                          # (octets et réglages, son encre)
        self.key = self.picture = self.wanted = None
        self.shares = (0.0, 0.0)
        self.timer = QTimer(win)
        self.timer.setSingleShot(True)
        self.timer.setInterval(200)
        self.timer.timeout.connect(lambda: self.refresh())

    #: au-delà, la carte se calcule hors du fil de l'interface, avec l'avancement et Annuler (en deçà : 0,1 s)
    MANY_PATHS = 3000

    def stop(self) -> None:
        self.timer.stop()
        self.timer.deleteLater()

    def _image(self):
        return U.find(self.doc(), self.image, self.at)[1] if self.doc() is self.win.canvas.doc else None

    def _shown(self, im) -> bool:
        """L'image se voit-elle (elle, son groupe, son calque) ?"""
        c = self.win.canvas
        top = U.find(c.doc, im)[0]
        return im.visible and top.visible and any(c.layer_shown(L) and any(t is top for t in L.items)
                                                  for L in c.doc.layers)

    def _state(self, im):
        w = self.win
        c = w.canvas
        return (getattr(w, '_undo_pushes', 0), len(w._undo), len(w._redo), id(im.data), im.matrix.to_tuple(),
                tuple(U.view_of(im).values()), c.solo_layer, tuple((L.id, L.visible) for L in c.doc.layers))

    def _reduce(self, im) -> bool:
        """L'image réduite, lue hors du fil de l'interface ; faux : abandonnée par l'utilisateur."""
        from . import progress, raster_ops
        e = self.win.canvas._images.get(id(im.data))     # déjà décodée pour le plan de travail ?
        q = e[1] if e is not None and e[0] is im.data else None
        try:
            self.small = (im.data, progress.run(self.win, tr('Écarts image / contours'), raster_ops.reduced, im, q))
        except progress.Cancelled:
            return False
        return True

    def refresh(self) -> bool:
        from . import progress, raster_ops
        im = self._image()
        if im is None:
            return False
        if progress.busy():                              # un calcul est en cours : après lui
            self.timer.start()
            return False
        self.key = self._state(im)
        if self.small[0] is not im.data and not self._reduce(im):
            return False
        small, view = self.small[1], U.view_of(im)
        got = None
        if small is not None and not small.isNull():
            dark = (im.data, view['lumiere'], view['contraste'], view['seuil'], view['inverser'])
            if self.ink[0] != dark:
                self.ink = (dark, raster_ops.ink_of(small, view))
            paths = self.win.canvas.shown_paths(im.bbox())
            kw = {'ink': self.ink[1], 'ready': self.win.canvas._cache}
            if len(paths) <= self.MANY_PATHS:
                got = raster_ops.gaps(im, paths, view, **kw)
            else:
                try:
                    got = progress.run(self.win, tr('Écarts image / contours'), raster_ops.gaps, im, paths, view, **kw)
                except progress.Cancelled:
                    return False
        self.picture = got[0] if got else None
        self.shares = got[1:] if got else (0.0, 0.0)
        self.win.canvas.overlay_update()
        box = getattr(self.win, '_image_window', None)
        if box is not None:
            box.show_gap(self)
        return got is not None

    def paint(self, p: QPainter, canvas) -> None:
        im = self._image()
        if im is None or not self._shown(im):
            return
        now = self._state(im)
        if now != self.key and (now != self.wanted or not self.timer.isActive()):
            self.wanted = now                            # encore un changement (curseur glissé) : on attend la fin
            self.timer.start()
        if self.picture is None:
            return
        m, w, h = im.matrix, self.picture.width(), self.picture.height()
        p.setTransform(QTransform(m.a / w, m.b / w, m.c / h, m.d / h, m.e, m.f) * canvas.view())
        p.drawImage(0, 0, self.picture)


class ImageWindow(QWidget):
    vd_keep = True                                       # réemployée : pas libérée à la fermeture

    def __init__(self, win):
        super().__init__(win, Qt.WindowType.Tool)
        self.win = win
        self.setWindowTitle(tr('Images du dessin'))
        self._filling = False
        self._kept: list = []                            # [(image, rang)] de la liste
        lay = QVBoxLayout(self)
        self.which = QComboBox()
        self.which.setToolTip(tr('L’image réglée : celle de la sélection, ou choisie ici (même verrouillée)'))
        self.which.currentIndexChanged.connect(lambda _i: self._load())
        lay.addWidget(self.which)
        self.none = QLabel(tr('Aucune image dans ce dessin : « Importer » (Ctrl+I) pose un fichier PNG, JPEG, TIFF, '
                              'BMP, GIF, WebP ou HEIC.'))
        self.none.setWordWrap(True)
        lay.addWidget(self.none)
        self.box = QGroupBox(tr('Cette image'))
        form = QFormLayout(self.box)
        self.opacity, row = self._slider(int(U.MIN_OPACITY * 100), 100, ' %', lambda v: self._set(opacite=v / 100.0))
        self.opacity.setToolTip(tr('100 % : pleine ; moins : le fond se voit au travers, à l’écran comme dans '
                                   'les images exportées, le PDF et le BAT'))
        form.addRow(tr('Opacité'), row)
        self.under = QCheckBox(tr('Sous les contours'))
        self.under.setToolTip(tr('Dessinée sous tous les contours, quel que soit son calque ; décoché : à son rang '
                                 'dans le dessin. De même dans les images exportées, le PDF et le BAT, sauf que, '
                                 'posée sur une surface pleine, elle y reste au-dessus d’elle'))
        self.under.toggled.connect(lambda on: self._set(dessus=not on))
        form.addRow(self.under)
        self.lock = QCheckBox(tr('Verrouillée'))
        self.lock.toggled.connect(lambda on: self._lock(on))
        form.addRow(self.lock)
        self.light, row = self._slider(-100, 100, '', lambda v: self._set(lumiere=v))
        form.addRow(tr('Luminosité'), row)
        self.contrast, row = self._slider(-100, 100, '', lambda v: self._set(contraste=v))
        form.addRow(tr('Contraste'), row)
        self.cut, row = self._slider(0, 99, ' %', lambda v: self._set(seuil=v))
        self.cut.setSpecialValueText(tr('aucun'))
        self.cut.setToolTip(tr('Noir et blanc : plus sombre que le seuil, noir ; plus clair, blanc'))
        form.addRow(tr('Seuil'), row)
        self.flip = QCheckBox(tr('Inversée (négatif)'))
        self.flip.toggled.connect(lambda on: self._set(inverser=on))
        self.plain = QPushButton(tr('Image d’origine'))
        self.plain.setToolTip(tr('Luminosité, contraste, seuil et négatif remis à zéro : ils ne changent que '
                                 'l’affichage, jamais les pixels ni les fichiers écrits (exports, BAT)'))
        self.plain.clicked.connect(lambda _=False: self._plain())
        row = QHBoxLayout()
        row.addWidget(self.flip, 1)
        row.addWidget(self.plain)
        form.addRow(row)
        self.crop = QPushButton(tr('Rogner…'))
        self.crop.setToolTip(win.A['image_crop'].toolTip())
        self.crop.clicked.connect(lambda _=False: self.win.image_crop(self.current()))
        form.addRow(self.crop)
        self.fit = QPushButton(tr('Caler sur le dessin (2 points)…'))
        self.fit.setToolTip(tr('Un repère de l’image puis sa place sur le dessin, deux fois : l’image est déplacée, '
                               'tournée et mise à l’échelle. Entrée après la première paire : déplacée seulement'))
        self.fit.clicked.connect(lambda _=False: self.win.image_fit(self.current()))
        form.addRow(self.fit)
        lay.addWidget(self.box)
        g = QGroupBox(tr('Comparer'))
        v = QVBoxLayout(g)
        self.compare = QCheckBox(tr('Contours en filaire au-dessus des images'))
        self.compare.setToolTip(win.A['image_compare'].toolTip())
        self.compare.toggled.connect(lambda on: win.A['image_compare'].setChecked(on))
        win.A['image_compare'].toggled.connect(lambda _on=False: self._sync_compare())
        v.addWidget(self.compare)
        from .theme_editor import ColorButton
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('Couleur des contours')))
        self.color = ColorButton(win.canvas.image_ink, allow_empty=False)
        self.color.changed.connect(lambda c: win.set_image_ink(c))
        row.addWidget(self.color, 1)
        v.addLayout(row)
        self.gap = QCheckBox(tr('Écarts entre l’image et les contours'))
        self.gap.setToolTip(win.A['image_gap'].toolTip())
        self.gap.toggled.connect(lambda on: win.toggle_image_gap(on, self.current()))
        v.addWidget(self.gap)
        self.gap_text = QLabel()
        self.gap_text.setWordWrap(True)
        self.gap_text.setVisible(False)
        v.addWidget(self.gap_text)
        lay.addWidget(g)
        lay.addStretch(1)
        win.canvas.selectionChanged.connect(self._follow)
        self.sync()

    def _slider(self, lo: int, hi: int, suffix: str, changed):
        """Un curseur et sa valeur ; rend (le champ, la ligne à poser)."""
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        s, n = QSlider(Qt.Orientation.Horizontal), QSpinBox()
        for w in (s, n):
            w.setRange(lo, hi)
        n.setSuffix(suffix)
        s.setMinimumWidth(140)
        n.setMinimumWidth(66)
        s.valueChanged.connect(n.setValue)
        n.valueChanged.connect(s.setValue)
        n.valueChanged.connect(changed)
        s.sliderReleased.connect(lambda: self.win.image_step_end())
        h.addWidget(s, 1)
        h.addWidget(n)
        return n, row

    # --- l'image montrée ---------------------------------------------------------------
    def current(self):
        """L'image montrée, telle qu'elle est dans le dessin (annuler pose des copies) ; None : aucune."""
        i = self.which.currentIndex()
        return U.find(self.win.canvas.doc, *self._kept[i])[1] if 0 <= i < len(self._kept) else None

    def current_id(self):
        im = self.current()
        return None if im is None else im.id

    def _images(self) -> list:
        return U.images(self.win.canvas.doc)

    @staticmethod
    def label(im) -> str:
        c = im.corners()
        w, h = math.dist(c[0], c[1]), math.dist(c[0], c[3])
        return '{0} — {1:.1f} × {2:.1f} mm'.format(im.name or tr('Image'), w, h)

    def sync(self, follow: bool = False) -> None:
        """La liste et les réglages d'après le dessin (objet ajouté, annuler, autre onglet…) ; `follow` : l'image de la
        sélection, s'il y en a une, sinon celle déjà montrée (choisie dans la liste)."""
        found = self._images()
        rows = [(self.label(im), im.id) for _top, im in found]
        want = self.current()
        if follow or want is None:
            chosen = {id(x) for x in self.win.canvas.selection}
            want = next((im for top, im in found if id(top) in chosen), want)
        self._filling = True
        seen: dict = {}
        self._kept = []
        for _top, im in found:
            self._kept.append((im, seen.get(im.id, 0)))
            seen[im.id] = seen.get(im.id, 0) + 1
        if rows != [(self.which.itemText(i), self.which.itemData(i)) for i in range(self.which.count())]:
            self.which.clear()
            for label, k in rows:
                self.which.addItem(label, k)
        if found:
            self.which.setCurrentIndex(next((i for i, (_top, im) in enumerate(found) if im is want), 0))
        self._filling = False
        self._load()
        self._sync_compare()

    def _load(self) -> None:
        if self._filling:
            return
        top, im = U.find(self.win.canvas.doc, self.current())
        self.none.setVisible(im is None)
        self.which.setVisible(im is not None)
        self.box.setEnabled(im is not None)
        self._filling = True
        view = U.view_of(im) if im is not None else dict(U.DEFAULTS)
        self.opacity.setValue(round(view['opacite'] * 100))
        self.under.setChecked(not view['dessus'])
        for field, k in ((self.light, 'lumiere'), (self.contrast, 'contraste'), (self.cut, 'seuil')):
            field.setValue(view[k])
        self.flip.setChecked(view['inverser'])
        alone = im is not None and top is im
        self.lock.setEnabled(alone)
        self.lock.setChecked(bool(alone and im.locked))
        self.lock.setToolTip(tr('Ni choisie ni déplacée par un clic (comme Geler), ni calée, ni rognée ; son affichage '
                                'se règle toujours ici') if alone or im is None
                             else tr('Image dans un groupe : dégroupez d’abord, ou gelez le groupe'))
        self._filling = False

    def _sync_compare(self) -> None:
        self.compare.blockSignals(True)
        self.compare.setChecked(self.win.A['image_compare'].isChecked())
        self.compare.blockSignals(False)
        self.color.setValue(self.win.canvas.image_ink)
        gap = self.win.canvas.overlays.get('ecarts_image')
        self.show_gap(gap if gap is not None and gap.doc() is self.win.canvas.doc else None)

    def _plain(self) -> None:
        self.win.image_step_end()
        self.win.set_image_view(self.current(), lumiere=0, contraste=0, seuil=0, inverser=False)
        self.win.image_step_end()
        self._load()

    def show_gap(self, overlay) -> None:
        """La case et le compte rendu des écarts (`overlay` None : éteints)."""
        self.gap.blockSignals(True)
        self.gap.setChecked(overlay is not None)
        self.gap.blockSignals(False)
        self.gap_text.setVisible(overlay is not None)
        if overlay is not None:
            self.gap_text.setText(tr('Rouge : encre sans contour ({0:.1f} %). Bleu : contour sans encre ({1:.1f} %).')
                                  .format(*(100.0 * v for v in overlay.shares)))

    def _follow(self) -> None:
        if self.isVisible():
            self.sync(follow=True)

    def _set(self, **values) -> None:
        if not self._filling:
            self.win.set_image_view(self.current(), **values)

    def _lock(self, on: bool) -> None:
        if not self._filling:
            self.win.lock_image(self.current(), on)

    def showEvent(self, ev) -> None:                     # noqa: N802 (API Qt)
        super().showEvent(ev)
        self.sync(follow=True)

    def event(self, ev) -> bool:
        if ev.type() in (QEvent.Type.Enter, QEvent.Type.WindowActivate):
            self.sync()                                  # le dessin a pu changer (annuler, autre onglet, import)
        return super().event(ev)

    def reject(self) -> None:
        """Échap : ferme la fenêtre."""
        self.close()

    def keyPressEvent(self, ev) -> None:                 # noqa: N802 (API Qt)
        if ev.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(ev)
