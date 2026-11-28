"""Sélecteur de couleur avancé (demande du 17/11, ~19 h 50 : « Panneau couleur : double clic sur la couleur ouvre une
fenetre de selection beaucoup plus avancee que l'actuelle » ; réponse : « Roue + curseurs »).

- **La roue des teintes** : la teinte tourne autour du centre, la saturation va du centre (gris) au bord (pure) ;
  la **barre de luminosité** à côté règle la valeur (du noir à la couleur pleine). Clic ou glisser dans l'une ou
  l'autre.
- **Les curseurs et leurs champs** : RVB (0 à 255), TSV (teinte 0 à 359°, saturation et valeur 0 à 100 %), CMJN (0 à
  100 %), et le **code hexadécimal** (#RRVVBB, #RVB accepté). Tous suivent la couleur, quelle que soit la façon de la
  changer.
- **L'aperçu avant / après** : la couleur de départ et la nouvelle, côte à côte ; un clic sur la couleur de départ y revient.
- **La pipette « Prendre à l'écran »** (demande du 28/11 : « new color (pick on screen […]) ») : la fenêtre devient
  transparente, chaque écran est capturé une fois et sa capture figée montrée en plein écran par une fenêtre sans cadre
  (`EyeOverlay`, avec une loupe) : la couleur pointée suit le pointeur, un clic la prend, Échap, le clic droit ou une
  autre application activée reviennent à la couleur d'avant ; tout se referme et la fenêtre revient. Les clics ne
  partent jamais à une autre application (la prise de la souris ne traverse pas les processus sous Windows).

Il remplace la fenêtre de couleur de Qt pour les couleurs des outils (panneau Couleur : double clic ou clic droit ;
tableau des outils) et la couleur propre des objets (Édition › Couleur…). `get_color` : la fenêtre, puis la couleur
choisie ou None (Annuler). La fenêtre est détruite après usage (aucune fenêtre de dialogue ne reste en mémoire)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRect, QRectF, QRegularExpression, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor, QGuiApplication, QLinearGradient, QPainter, QPen,
                           QRadialGradient, QRegularExpressionValidator)
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QSlider, QSpinBox, QVBoxLayout, QWidget)

from ..i18n import tr

#: côté mini de la roue (px)
WHEEL = 200


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


class HueWheel(QWidget):
    """La roue : teinte = angle (0° à droite, sens trigonométrique), saturation = distance au centre."""

    picked = Signal(float, float)                        # teinte (0 à 360), saturation (0 à 1)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.h, self.s, self.v = 0.0, 0.0, 1.0
        self.setMinimumSize(WHEEL, WHEEL)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_hsv(self, h: float, s: float, v: float) -> None:
        self.h, self.s, self.v = h, s, v
        self.update()

    def _geometry(self) -> tuple:
        r = min(self.width(), self.height()) / 2 - 4
        return QPointF(self.width() / 2, self.height() / 2), max(r, 1.0)

    def point_of(self, h: float, s: float) -> QPointF:
        c, r = self._geometry()
        a = math.radians(h)
        return QPointF(c.x() + math.cos(a) * s * r, c.y() - math.sin(a) * s * r)

    def hs_at(self, x: float, y: float) -> tuple:
        """(teinte, saturation) du point (x, y) du widget ; hors de la roue : sur son bord."""
        c, r = self._geometry()
        dx, dy = x - c.x(), c.y() - y
        return math.degrees(math.atan2(dy, dx)) % 360.0, _clamp(math.hypot(dx, dy) / r)

    def paintEvent(self, _ev):                           # noqa: N802 (API Qt)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, r = self._geometry()
        rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        hue = QConicalGradient(c, 0.0)                   # 0° à droite, dans le sens trigonométrique comme `hs_at`
        for k in range(7):
            hue.setColorAt(k / 6, QColor.fromHsvF((k / 6) % 1.0, 1.0, 1.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(hue))
        p.drawEllipse(rect)
        white = QRadialGradient(c, r)                    # le centre gris (saturation nulle)
        white.setColorAt(0.0, QColor(255, 255, 255, 255))
        white.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(white))
        p.drawEllipse(rect)
        p.setBrush(QColor(0, 0, 0, int(round((1.0 - self.v) * 255))))   # la luminosité choisie
        p.drawEllipse(rect)
        m = self.point_of(self.h, self.s)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor('black'), 2))
        p.drawEllipse(m, 6, 6)
        p.setPen(QPen(QColor('white'), 1))
        p.drawEllipse(m, 7.5, 7.5)

    def _pick(self, ev) -> None:
        h, s = self.hs_at(ev.position().x(), ev.position().y())
        self.picked.emit(self.h if s <= 1e-9 else h, s)  # au centre exact : pas de teinte, la courante gardée

    def mousePressEvent(self, ev):                       # noqa: N802 (API Qt)
        if ev.button() == Qt.MouseButton.LeftButton:
            self._pick(ev)

    def mouseMoveEvent(self, ev):                        # noqa: N802 (API Qt)
        if ev.buttons() & Qt.MouseButton.LeftButton:
            self._pick(ev)


class ValueBar(QWidget):
    """La barre de luminosité (valeur) : la couleur pleine en haut, le noir en bas."""

    picked = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.h, self.s, self.v = 0.0, 0.0, 1.0
        self.setFixedWidth(26)
        self.setMinimumHeight(WHEEL)
        self.setCursor(Qt.CursorShape.SizeVerCursor)

    def set_hsv(self, h: float, s: float, v: float) -> None:
        self.h, self.s, self.v = h, s, v
        self.update()

    def _span(self) -> tuple:
        return 6.0, max(self.height() - 6.0, 7.0)

    def value_at(self, y: float) -> float:
        top, bottom = self._span()
        return _clamp((bottom - y) / (bottom - top))

    def paintEvent(self, _ev):                           # noqa: N802 (API Qt)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, bottom = self._span()
        g = QLinearGradient(0, top, 0, bottom)
        g.setColorAt(0.0, QColor.fromHsvF((self.h % 360.0) / 360.0, self.s, 1.0))
        g.setColorAt(1.0, QColor(0, 0, 0))
        p.setPen(QPen(QColor(120, 120, 120), 1))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(4, top, self.width() - 8, bottom - top), 3, 3)
        y = bottom - self.v * (bottom - top)
        p.setPen(QPen(QColor('black'), 2))
        p.setBrush(QColor('white'))
        p.drawRect(QRectF(1, y - 3, self.width() - 2, 6))

    def mousePressEvent(self, ev):                       # noqa: N802 (API Qt)
        if ev.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.value_at(ev.position().y()))

    def mouseMoveEvent(self, ev):                        # noqa: N802 (API Qt)
        if ev.buttons() & Qt.MouseButton.LeftButton:
            self.picked.emit(self.value_at(ev.position().y()))


#: les curseurs : (clé, maximum, suffixe)
CHANNELS = {'rvb': (('r', 255, ''), ('g', 255, ''), ('b', 255, '')),
            'tsv': (('h', 359, '°'), ('s', 100, ' %'), ('v', 100, ' %')),
            'cmjn': (('c', 100, ' %'), ('m', 100, ' %'), ('y', 100, ' %'), ('k', 100, ' %'))}


def channel_labels() -> dict:
    """Les libellés des curseurs (traduits à l'ouverture de la fenêtre)."""
    return {('rvb', 'r'): tr('Rouge'), ('rvb', 'g'): tr('Vert'), ('rvb', 'b'): tr('Bleu'),
            ('tsv', 'h'): tr('Teinte'), ('tsv', 's'): tr('Saturation'), ('tsv', 'v'): tr('Luminosité'),
            ('cmjn', 'c'): tr('Cyan'), ('cmjn', 'm'): tr('Magenta'), ('cmjn', 'y'): tr('Jaune'),
            ('cmjn', 'k'): tr('Noir')}


def capture_screen(screen):
    """La capture d'un écran entier (QPixmap), ou None."""
    pm = screen.grabWindow(0)
    return None if pm.isNull() else pm


class EyeOverlay(QWidget):
    """La pipette sur un écran : une fenêtre sans cadre, plein écran, au-dessus de tout, qui montre la capture figée
    de cet écran ; la loupe grossit les points autour du pointeur et donne le code du point pointé."""

    LOUPE, ZOOM = 11, 9                                  # 11 × 11 points, grossis 9 fois

    def __init__(self, picker, screen, pixmap):
        super().__init__(picker, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.picker, self.pixmap = picker, pixmap
        self.image = pixmap.toImage()
        self.area = screen.geometry()
        self.at = None                                   # le pointeur (coordonnées de la fenêtre)
        self.winId()                                     # la fenêtre native, posée sur son écran avant sa géométrie
        handle = self.windowHandle()
        if handle is not None:
            handle.setScreen(screen)
        self.setGeometry(self.area)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _size(self) -> tuple:
        """La taille réelle de la fenêtre (celle de l'écran tant qu'elle n'est pas faite)."""
        return (self.width() or self.area.width()), (self.height() or self.area.height())

    def _pixel(self, pos) -> tuple:
        w, h = self._size()
        return int(pos.x() * self.image.width() / max(1, w)), int(pos.y() * self.image.height() / max(1, h))

    def color_at(self, pos) -> QColor | None:
        """La couleur de la capture au point `pos` de la fenêtre (échelle de l'écran comprise), ou None."""
        img = self.image
        if img.isNull():
            return None
        x, y = self._pixel(pos)
        if not (0 <= x < img.width() and 0 <= y < img.height()):
            return None
        c = img.pixelColor(x, y)
        return QColor(c.red(), c.green(), c.blue())

    def closeEvent(self, ev):                            # noqa: N802 (API Qt)
        self.picker.stop_eyedropper(False)               # Alt+F4 : la pipette annulée, le sélecteur revient
        super().closeEvent(ev)

    def hideEvent(self, ev):                             # noqa: N802 (API Qt)
        if not ev.spontaneous():                         # cachée par le programme : annulée (sans effet si posée)
            self.picker.stop_eyedropper(False)
        super().hideEvent(ev)

    def paintEvent(self, _ev):                           # noqa: N802 (API Qt)
        p = QPainter(self)
        p.drawPixmap(self.rect(), self.pixmap)
        if self.at is None or self.image.isNull():
            return
        n, z = self.LOUPE, self.ZOOM
        cx, cy = self._pixel(self.at)
        size = n * z
        x, y = int(self.at.x()) + 24, int(self.at.y()) + 24
        if x + size > self.width():
            x = int(self.at.x()) - 24 - size
        if y + size + 22 > self.height():
            y = int(self.at.y()) - 24 - size - 22
        p.drawImage(QRect(x, y, size, size), self.image, QRect(cx - n // 2, cy - n // 2, n, n))
        p.setPen(QPen(QColor('black'), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRect(x, y, size, size))
        p.setPen(QPen(QColor('white'), 1))
        p.drawRect(QRect(x + (n // 2) * z, y + (n // 2) * z, z, z))
        c = self.color_at(self.at)
        if c is not None:
            p.fillRect(QRect(x, y + size, size, 22), QColor(30, 30, 30))
            p.drawText(QRect(x, y + size, size, 22), Qt.AlignmentFlag.AlignCenter, c.name())

    def mouseMoveEvent(self, ev):                        # noqa: N802 (API Qt)
        self.at = ev.position()
        c = self.color_at(self.at)
        if c is not None:
            self.picker.eyedropper_preview(c)
        self.update()

    def mousePressEvent(self, ev):                       # noqa: N802 (API Qt)
        if ev.button() == Qt.MouseButton.LeftButton:
            self.picker.stop_eyedropper(True, self.color_at(ev.position()))
        else:
            self.picker.stop_eyedropper(False)

    def keyPressEvent(self, ev):                         # noqa: N802 (API Qt)
        if ev.key() == Qt.Key.Key_Escape:
            self.picker.stop_eyedropper(False)
        elif ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.picker.stop_eyedropper(True)


class ColorPicker(QDialog):
    """La fenêtre : roue, barre de luminosité, curseurs RVB / TSV / CMJN, code hexadécimal, avant / après, pipette."""

    #: la pipette capture chaque écran par cette fonction (QScreen → QPixmap ou None) ; None : `capture_screen`
    #: (essais : une fonction à la place de la vraie capture)
    screen_capture = None

    def __init__(self, initial, parent=None, title: str = ''):
        super().__init__(parent)
        self.setWindowTitle(title or tr('Couleur'))
        start = QColor(initial) if initial is not None else QColor('#000000')
        if not start.isValid():
            start = QColor('#000000')
        self.before = QColor(start)
        self.h, self.s, self.v = self._hsv_of(start, 0.0)
        self._busy = False
        self.picking = False                             # la pipette en main
        self.overlays: list = []                         # ses fenêtres, une par écran
        self._eye_before = None                          # la couleur d'avant la pipette (Échap y revient)
        self._eye_capture = None
        self._eye_opacity = 1.0
        self._eye_timer = QTimer(self)                   # le temps que la fenêtre devenue transparente quitte l'écran
        self._eye_timer.setSingleShot(True)
        self._eye_timer.timeout.connect(self._eye_open)
        self.spins: dict = {}
        self.sliders: dict = {}
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.wheel = HueWheel()
        self.wheel.picked.connect(lambda h, s: self.set_hsv(h, s, self.v if self.v > 0 else 1.0, 'roue'))
        self.bar = ValueBar()
        self.bar.picked.connect(lambda v: self.set_hsv(self.h, self.s, v, 'barre'))
        top.addWidget(self.wheel, 1)
        top.addWidget(self.bar)
        side = QVBoxLayout()
        labels = channel_labels()
        for group, title_, chans in (('rvb', tr('RVB'), CHANNELS['rvb']), ('tsv', tr('TSV'), CHANNELS['tsv']),
                                     ('cmjn', tr('CMJN'), CHANNELS['cmjn'])):
            box = QGroupBox(title_)
            grid = QGridLayout(box)
            grid.setContentsMargins(6, 4, 6, 4)
            for row, (key, top_, suffix) in enumerate(chans):
                sl = QSlider(Qt.Orientation.Horizontal)
                sl.setRange(0, top_)
                sp = QSpinBox()
                sp.setRange(0, top_)
                sp.setSuffix(suffix)
                sl.valueChanged.connect(lambda val, g=group, k=key: self._channel(g, k, val))
                sp.valueChanged.connect(lambda val, g=group, k=key: self._channel(g, k, val))
                grid.addWidget(QLabel(labels[(group, key)]), row, 0)
                grid.addWidget(sl, row, 1)
                grid.addWidget(sp, row, 2)
                self.sliders[(group, key)], self.spins[(group, key)] = sl, sp
            side.addWidget(box)
        hexrow = QHBoxLayout()
        hexrow.addWidget(QLabel(tr('Code')))
        self.hex = QLineEdit()
        self.hex.setValidator(QRegularExpressionValidator(QRegularExpression(r'#?([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})')))
        self.hex.setToolTip(tr('Code hexadécimal : #RRVVBB (ou #RVB)'))
        self.hex.textEdited.connect(self._hex)
        hexrow.addWidget(self.hex, 1)
        side.addLayout(hexrow)
        self.eye_btn = QPushButton(tr('Prendre à l’écran'))
        self.eye_btn.setToolTip(tr('Pipette : la couleur sous le pointeur, n’importe où à l’écran ; un clic la prend, '
                                   'Échap ou clic droit revient à la couleur d’avant'))
        self.eye_btn.clicked.connect(lambda _=False: self.start_eyedropper())
        side.addWidget(self.eye_btn)
        self.eye_note = QLabel()                         # la pipette n'a pas pu capturer l'écran
        self.eye_note.setWordWrap(True)
        self.eye_note.hide()
        side.addWidget(self.eye_note)
        side.addStretch(1)
        top.addLayout(side)
        root.addLayout(top, 1)
        prev = QHBoxLayout()
        self.old_btn = QPushButton(tr('Couleur de départ'))
        self.old_btn.setToolTip(tr('Un clic revient à la couleur de départ'))
        self.old_btn.clicked.connect(lambda: self.set_color(self.before, 'avant'))
        self.new_lbl = QLabel(tr('Nouvelle couleur'))
        self.new_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (self.old_btn, self.new_lbl):
            w.setMinimumHeight(34)
            prev.addWidget(w, 1)
        self.old_btn.setStyleSheet(self._swatch_css(self.before))
        root.addLayout(prev)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)
        self._show('')

    # --- l'état
    @staticmethod
    def _hsv_of(c: QColor, keep_h: float) -> tuple:
        h, s, v, _a = c.getHsvF()
        h = keep_h if h < 0 else h * 360.0               # gris : Qt ne donne pas de teinte, la précédente est gardée
        return h % 360.0, _clamp(s), _clamp(v)

    def color(self) -> QColor:
        return QColor.fromHsvF((self.h % 360.0) / 360.0, _clamp(self.s), _clamp(self.v))

    def name(self) -> str:
        return self.color().name()

    def set_hsv(self, h: float, s: float, v: float, source: str = '') -> None:
        self.h, self.s, self.v = h % 360.0, _clamp(s), _clamp(v)
        self._show(source)

    def set_color(self, c, source: str = '') -> None:
        c = QColor(c)
        if not c.isValid():
            return
        h, s, v = self._hsv_of(c, self.h)
        if s <= 0.0 or v <= 0.0:                         # gris ou noir : teinte (et saturation au noir) gardées
            h = self.h
            if v <= 0.0:
                s = self.s
        self.h, self.s, self.v = h, s, v
        self._show(source, exact=c)

    @staticmethod
    def _swatch_css(c: QColor) -> str:
        text = '#000000' if c.lightnessF() > 0.55 else '#ffffff'
        return f'background: {c.name()}; color: {text}; border: 1px solid #777; border-radius: 3px;'

    def _show(self, source: str, exact: QColor | None = None) -> None:
        """Tous les éléments mis à la couleur courante, sauf celui d'où vient le changement (`source`)."""
        if self._busy:
            return
        self._busy = True
        try:
            c = QColor(exact) if exact is not None else self.color()
            self.wheel.set_hsv(self.h, self.s, self.v)
            self.bar.set_hsv(self.h, self.s, self.v)
            cc, mm, yy, kk, _a = c.getCmykF()
            values = {('rvb', 'r'): c.red(), ('rvb', 'g'): c.green(), ('rvb', 'b'): c.blue(),
                      ('tsv', 'h'): int(round(self.h)) % 360, ('tsv', 's'): int(round(self.s * 100)),
                      ('tsv', 'v'): int(round(self.v * 100)),
                      ('cmjn', 'c'): int(round(cc * 100)), ('cmjn', 'm'): int(round(mm * 100)),
                      ('cmjn', 'y'): int(round(yy * 100)), ('cmjn', 'k'): int(round(kk * 100))}
            for key, val in values.items():
                if source == key[0]:
                    continue
                for w in (self.sliders[key], self.spins[key]):
                    w.blockSignals(True)
                    w.setValue(val)
                    w.blockSignals(False)
            if source != 'hex':
                self.hex.setText(c.name())
            self.new_lbl.setStyleSheet(self._swatch_css(c))
            self.new_lbl.setText(tr('Nouvelle couleur') + '  ' + c.name())
        finally:
            self._busy = False

    # --- les changements
    def _channel(self, group: str, key: str, val: int) -> None:
        if self._busy:
            return
        for w in (self.sliders[(group, key)], self.spins[(group, key)]):     # le curseur et son champ ensemble
            if w.value() != val:
                w.blockSignals(True)
                w.setValue(val)
                w.blockSignals(False)
        if group == 'rvb':                               # RVB : entiers, exacts
            get = {k: sp.value() for (g, k), sp in self.spins.items() if g == group}
            self.set_color(QColor(get['r'], get['g'], get['b']), 'rvb')
        elif group == 'tsv':                             # les autres valeurs gardées exactes : pas de dérive d'arrondi
            h, s, v = self.h, self.s, self.v
            if key == 'h':
                h = float(val)
            elif key == 's':
                s = val / 100.0
            else:
                v = val / 100.0
            self.set_hsv(h, s, v, 'tsv')
        else:
            c, m, y, k, _a = self.color().getCmykF()
            cmyk = dict(zip('cmyk', (c, m, y, k)))
            cmyk[key] = val / 100.0
            self.set_color(QColor.fromCmykF(cmyk['c'], cmyk['m'], cmyk['y'], cmyk['k']), 'cmjn')

    def _hex(self, text: str) -> None:
        t = text.strip()
        if not t.startswith('#'):
            t = '#' + t
        if len(t) in (4, 7) and QColor(t).isValid():
            self.set_color(QColor(t), 'hex')

    # --- la pipette (demande du 28/11)
    def start_eyedropper(self, capture=None, delay: int = 150) -> None:
        """La pipette en main : la fenêtre transparente, puis (après `delay` ms, le temps qu'elle quitte l'écran) une
        capture figée de chaque écran montrée en plein écran (`EyeOverlay`). `capture` : QScreen → QPixmap (d'office
        `screen_capture` de la classe, sinon `capture_screen`)."""
        if self.picking:
            return
        self._eye_capture = capture or type(self).screen_capture or capture_screen
        self._eye_before = QColor(self.color())
        self.picking = True
        self.eye_note.hide()
        self.eye_btn.setDown(True)
        self._eye_opacity = self.windowOpacity() or 1.0
        self.setWindowOpacity(0.0)                       # pas cachée : cacher la fenêtre finirait sa boucle modale
        QGuiApplication.instance().applicationStateChanged.connect(self._eye_state)
        if delay > 0:
            self._eye_timer.start(int(delay))
        else:
            self._eye_open()

    def _eye_open(self) -> None:
        """Les captures et leurs fenêtres ; un écran dont la capture échoue (ou une erreur) annule toute la pipette,
        dit sous le bouton : aucun écran ne reste découvert."""
        if not self.picking or self.overlays:
            return
        try:
            shots = []
            for screen in QGuiApplication.screens():
                pm = self._eye_capture(screen)
                if pm is None or pm.isNull():
                    raise RuntimeError(screen.name())
                shots.append((screen, pm))
            if not shots:
                raise RuntimeError('')
            for screen, pm in shots:
                ov = EyeOverlay(self, screen, pm)
                self.overlays.append(ov)
                ov.show()
            here = QCursor.pos()
            ov = next((o for o in self.overlays if o.area.contains(here)), self.overlays[0])
            ov.raise_()
            ov.activateWindow()
            ov.setFocus()
        except Exception:                                # capture refusée : la pipette posée, rien de changé
            self.stop_eyedropper(False)
            self.eye_note.setText(tr('Capture de l’écran impossible : pipette annulée'))
            self.eye_note.show()

    def eyedropper_preview(self, c) -> None:
        """La couleur pointée par la pipette, montrée (pas encore prise)."""
        self.set_color(QColor(c), 'pipette')

    def _eye_state(self, state) -> None:
        if state != Qt.ApplicationState.ApplicationActive:     # une autre application activée : annulée
            self.stop_eyedropper(False)

    def stop_eyedropper(self, keep: bool = True, color=None) -> None:
        """La pipette posée : ses fenêtres fermées, la fenêtre revenue ; `keep` : `color` prise (None : la dernière
        pointée), sinon retour à la couleur d'avant la pipette."""
        if not self.picking:
            return
        self.picking = False
        self._eye_timer.stop()
        try:
            QGuiApplication.instance().applicationStateChanged.disconnect(self._eye_state)
        except (RuntimeError, TypeError):
            pass
        for ov in self.overlays:
            ov.hide()
            ov.deleteLater()
        self.overlays = []
        self.setWindowOpacity(self._eye_opacity)
        self.eye_btn.setDown(False)
        if keep and color is not None and QColor(color).isValid():
            self.set_color(QColor(color), 'pipette')
        elif not keep and self._eye_before is not None:
            self.set_color(self._eye_before, 'pipette')
        self._eye_before = None
        if self.isVisible():
            self.raise_()
            self.activateWindow()

    def keyPressEvent(self, ev):                         # noqa: N802 (API Qt)
        if self.picking:                                 # Échap : la pipette seule, la fenêtre reste
            if ev.key() == Qt.Key.Key_Escape:
                self.stop_eyedropper(False)
            return
        super().keyPressEvent(ev)

    def hideEvent(self, ev):                             # noqa: N802 (API Qt)
        self.stop_eyedropper(False)
        super().hideEvent(ev)


def get_color(initial, parent=None, title: str = '') -> QColor | None:
    """La fenêtre du sélecteur ; rend la couleur choisie, ou None (Annuler). La fenêtre est détruite après."""
    dlg = ColorPicker(initial, parent, title)
    try:
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        return dlg.color() if ok else None
    finally:
        dlg.deleteLater()
