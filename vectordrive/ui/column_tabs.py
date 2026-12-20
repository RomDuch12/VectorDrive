"""Les onglets des colonnes de panneaux : leur taille, leur dessin, leur survol (demande du 19/12 : « Grossir de 50 %
les onglets panels avec mise en avant visuelle et survol dynamique animé »).

- La taille (F10 › Apparence : 100, 125, 150 ou 175 % ; 150 d'office) est donnée à Qt par la feuille de style de la
  fenêtre (`sheet`, ajoutée à celle du thème) : la hauteur, l'icône et le texte suivent ; la disposition gardée
  (`saveState`) n'en dépend pas. Seules les barres d'onglets des panneaux ancrés (filles directes de la fenêtre) sont
  concernées : ni le ruban, ni les dessins ouverts.
- Colonne trop étroite pour tous les onglets (`TabGlow.level_for`) : leurs marges se resserrent, puis les onglets autres
  que le courant ne gardent que leur icône (leur titre reste en bulle) ; s'il en reste trop, les flèches de Qt les font
  défiler, comme avant. Les titres entiers (sans icône) : les marges, puis les flèches.
- Le dessin (`TabGlow.paint`) remplace celui de Qt : l'onglet courant teinté d'accent, texte gras, trait d'accent sur
  toute sa largeur ; au survol, en `DURATION` ms, la teinte se fond, le trait s'étend depuis le milieu et l'icône
  grandit un peu dans sa place : rien n'est mis en page, aucun voisin ne bouge. Pendant qu'un onglet est glissé, c'est
  Qt qui dessine (il fait coulisser les voisins), aux mêmes couleurs.
- Cliquer un onglet replie l'ancien et élargit le nouveau : un autre onglet peut venir sous la souris immobile. Un
  second appui au même endroit, dans le délai d'un double clic, ne l'ouvre pas (`TabGlow.slipped`).
- « Effets d'animation » éteints dans Windows : l'état final tout de suite. Au repos, ou la barre cachée, aucune
  minuterie ne tourne.
"""
from __future__ import annotations

import sys
import time

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontInfo, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication, QTabBar, QWidget

from . import themes as T

#: réglage (F10 › Apparence) : la taille des onglets des panneaux, en pour cent de celle d'avant
SIZE_KEY = 'vue/onglets_panneaux'
SIZES = (100, 125, 150, 175)
DEFAULT = 150
#: côté de l'icône à 100 % (px)
ICON = 16
#: marges d'un onglet à 100 %, selon la densité de l'interface : (haut + bas, gauche, resserrée)
PADDING = {'compacte': (6, 10, 5), 'normale': (10, 14, 6), 'aeree': (14, 18, 8)}
#: durée du survol (ms)
DURATION = 150
#: de combien l'icône grandit sous la souris
ZOOM = 0.14
#: propriété de la barre lue par la feuille de style : 0, marges entières ; 1, resserrées ; 2, icônes seules
LEVEL = 'vd_serrage'


def percent(settings) -> int:
    """La taille choisie ; celle d'office pour un réglage illisible."""
    from .options import value
    try:
        n = int(float(value(settings, SIZE_KEY)))
    except (TypeError, ValueError):
        return DEFAULT
    return n if n in SIZES else DEFAULT


def metrics(pct: int = DEFAULT, density: str = 'normale') -> dict:
    """Les mesures d'un onglet (px) : icône, trait d'accent, marges du haut, du bas, des côtés, resserrées ; écart
    entre l'icône et le texte. Le trait est pris sur la marge du bas : à 100 %, la hauteur d'avant."""
    k = pct / 100.0
    tall, side, tight = PADDING.get(density, PADDING['normale'])
    total = int(round(tall * k))
    accent = max(2, int(round(2 * k)))
    top = (total - accent + 1) // 2
    return {'k': k, 'icon': int(round(ICON * k)), 'accent': accent, 'top': top, 'bottom': total - accent - top,
            'side': side, 'tight': tight, 'gap': int(round(4 * k))}


def settings_metrics(settings) -> dict:
    from .options import value
    return metrics(percent(settings), value(settings, 'vue/densite'))


def colors(t: T.Theme) -> dict:
    """Les couleurs des onglets, tirées de celles du thème (un thème de plugin ou de l'utilisateur aussi) ; un texte
    trop peu lisible sur son fond passe au noir ou au blanc."""
    c = t.colors
    back = c['main'].split(';')[0]
    ink, accent = c['window_text'].split(';')[0], c['accent'].split(';')[0]
    rest, hover = T.mix(back, ink, 0.07), T.mix(T.mix(back, ink, 0.07), accent, 0.24)
    front = T.mix(T.mix(back, '#ffffff', 0.08 if t.dark else 0.6), accent, 0.36 if t.dark else 0.26)

    def legible(on, wanted):
        return wanted if T.contrast(on, wanted) >= 4.5 else T.readable(on)

    if T.contrast(accent, front) < 1.8:                  # un accent proche du fond : le trait doit se voir
        accent = T.mix(accent, T.readable(front), 0.45)
    return {'rest': rest, 'hover': hover, 'front': front, 'accent': accent, 'line': c['border'].split(';')[0],
            'text': legible(rest, T.mix(ink, back, 0.12)), 'text_hover': legible(hover, ink),
            'text_front': legible(front, c['tab_selected_text'].split(';')[0])}


def base_points() -> float:
    """La taille du texte de l'interface (points), même quand sa police est réglée en pixels."""
    f = QApplication.font()
    return f.pointSizeF() if f.pointSizeF() > 0 else QFontInfo(f).pointSizeF()


def sheet(t: T.Theme, pct: int = DEFAULT, density: str = 'normale', points: float = 9.0) -> str:
    """La feuille de style de ces seuls onglets : leurs mesures (Qt en tire leur place) et, pour l'onglet glissé que
    Qt dessine, les couleurs de `colors`."""
    m, c = metrics(pct, density), colors(t)
    bar = 'QMainWindow > QTabBar'
    pad = f'{m["top"]}px %dpx {m["bottom"]}px %dpx'
    size = f'font-size: {points * m["k"]:.2f}pt;'        # (redite au courant : Qt dessine l'onglet glissé à part)
    return '\n'.join((
        f'{bar} {{ icon-size: {m["icon"]}px; {size} }}',
        f'{bar}::tab {{ padding: {pad % ((m["side"],) * 2)}; background: {c["rest"]}; color: {c["text"]}; '
        f'border: none; border-bottom: {m["accent"]}px solid {c["rest"]}; }}',
        f'{bar}::tab:selected {{ background: {c["front"]}; color: {c["text_front"]}; font-weight: bold; '
        f'{size} border: none; border-bottom: {m["accent"]}px solid {c["accent"]}; }}',
        f'{bar}[{LEVEL}="1"]::tab, {bar}[{LEVEL}="2"]::tab {{ padding: {pad % ((m["tight"],) * 2)}; }}',
        f'{bar}[{LEVEL}="2"]::tab:!selected {{ max-width: {m["icon"]}px; }}')) + '\n'


def animations_on() -> bool:
    """Le réglage de Windows « Effets d'animation » (Accessibilité › Effets visuels ; « Afficher les animations »
    avant Windows 11) ; vrai si on ne peut pas le lire."""
    if sys.platform != 'win32':
        return True
    import ctypes
    on = ctypes.c_int(1)
    try:
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)   # SPI_GETCLIENTAREAANIMATION
    except (AttributeError, OSError):
        return True
    return bool(on.value) if ok else True


def _mix(a: str, b: str, t: float) -> QColor:
    return QColor(a if t <= 0 else b if t >= 1 else T.mix(a, b, t))


class TabGlow:
    """Le dessin et le survol d'une barre d'onglets de panneaux (`bar`, faite par Qt). `event` reçoit ses événements
    (`Columns.eventFilter`) ; `owner` : l'objet Qt qui possède l'animation (les colonnes)."""

    def __init__(self, bar: QTabBar, owner):
        self.bar, self.owner = bar, owner
        self.hover = -1                                  # l'onglet sous la souris
        self.levels: dict = {}                           # avancement du survol, par onglet : 0 (absent) à 1
        self.m = metrics()
        self._at: QPoint | None = None                   # la souris dans la barre
        self._from: dict = {}
        self._anim: QVariantAnimation | None = None      # faite au premier survol
        self._seen: tuple = ()
        self._fit_due = False
        self._press: tuple | None = None                 # le dernier appui : (heure, place, onglet)
        bar.setAttribute(Qt.WidgetAttribute.WA_Hover)
        bar.setProperty(LEVEL, '0')

    # --- les événements de la barre --------------------------------------------------------------------------------
    def event(self, ev) -> bool:
        """Vrai : l'événement est pris (la barre dessinée ici)."""
        t = ev.type()
        if t == QEvent.Type.Paint:
            self._check()
            if self.dragging() or not self._flat():
                return False                             # (Qt fait coulisser les voisins de l'onglet glissé)
            self.paint()
            return True
        if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) \
                and ev.button() == Qt.MouseButton.LeftButton:
            return self.slipped(ev.position().toPoint())
        if t in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove):
            self._at = ev.position().toPoint()
            self._over(self.bar.tabAt(self._at))
        elif t in (QEvent.Type.HoverLeave, QEvent.Type.Leave):
            self._at = None
            self._over(-1)
        elif t == QEvent.Type.Hide:
            self._at = None
            self.reset()
        return False

    def slipped(self, at: QPoint) -> bool:
        """Cet appui gauche suit le précédent de près, au même endroit, et l'onglet cliqué s'est dérobé (sa largeur et
        celle de l'ancien ont changé) : à ignorer, il ouvrirait un panneau que personne n'a visé."""
        now, i, last = time.monotonic(), self.bar.tabAt(at), self._press
        if last is not None and (now - last[0]) * 1000 <= QApplication.doubleClickInterval() and i != last[2] \
                and (at - last[1]).manhattanLength() < QApplication.startDragDistance():
            self._press = (now, last[1], last[2])        # (un troisième appui de même)
            return True
        self._press = (now, at, i)
        return False

    def _flat(self) -> bool:
        S = QTabBar.Shape
        return self.bar.shape() in (S.RoundedNorth, S.RoundedSouth, S.TriangularNorth, S.TriangularSouth)

    def dragging(self) -> bool:
        """Un onglet est glissé, ou finit de se poser : Qt montre alors un widget de plus par-dessus la barre."""
        return any(isinstance(w, QWidget) and w.isVisible() and not isinstance(w, QAbstractButton)
                   for w in self.bar.children())

    def _check(self) -> None:
        """Les onglets ont changé depuis le dernier dessin : un survol ne passe pas d'un panneau à l'autre ; la largeur,
        les titres ou les icônes ont changé : la place revue au tour suivant."""
        b = self.bar
        tabs = tuple((b.tabText(i), b.tabIcon(i).isNull()) for i in range(b.count()))
        if self._seen[1:2] != (tabs,):
            self.reset()
            if self._at is not None:
                self.hover = b.tabAt(self._at)
                if self.hover >= 0:
                    self.levels = {self.hover: 1.0}
        if self._seen != (b.width(), tabs):
            self._seen = (b.width(), tabs)
            if not self._fit_due:
                self._fit_due = True
                QTimer.singleShot(0, self.owner, self.fit)

    # --- le survol ---------------------------------------------------------------------------------------------------
    def running(self) -> bool:
        return self._anim is not None and self._anim.state() == QVariantAnimation.State.Running

    def reset(self) -> None:
        """Le survol oublié, l'animation arrêtée (barre cachée, onglets refaits)."""
        if self.running():
            self._anim.stop()
        self.hover, self.levels = -1, {}

    def _over(self, i: int) -> None:
        if i == self.hover:
            return
        self.hover = i
        if self._anim is None:
            self._anim = QVariantAnimation(self.owner)
            self._anim.setDuration(DURATION)
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.valueChanged.connect(lambda v: self._step(float(v)))
        self._anim.stop()
        self._from = dict(self.levels)                   # repris où il en est : la souris qui passe ne saute pas
        if self.bar.isVisible() and animations_on():
            self._anim.start()
        else:
            self._step(1.0)

    def _step(self, k: float) -> None:
        if self.hover >= self.bar.count():               # colonne cachée : Qt retire les onglets sans cacher la barre
            self.reset()
            return
        out, touched = {}, QRect()
        for i in set(self._from) | ({self.hover} if self.hover >= 0 else set()):
            a, b = self._from.get(i, 0.0), 1.0 if i == self.hover else 0.0
            v = a + (b - a) * k
            if v > 0:
                out[i] = v
            touched = touched.united(self.bar.tabRect(i))
        self.levels = out
        self.bar.update(touched)                         # redessiné seulement, jamais remis en page

    # --- la place ----------------------------------------------------------------------------------------------------
    def widths(self, level: int) -> int:
        """La largeur de tous les onglets ensemble au serrage `level` ; le courant y compte pour le plus long titre :
        passer d'un onglet à l'autre ne change pas de serrage."""
        b, m = self.bar, self.m
        bold = QFont(b.font())
        bold.setBold(True)
        fm, fb = QFontMetrics(b.font()), QFontMetrics(bold)
        pad = 2 * (m['side'] if level == 0 else m['tight'])
        total, extra = 0, 0
        for i in range(b.count()):
            icon = 0 if b.tabIcon(i).isNull() else m['icon'] + m['gap']
            mnem = Qt.TextFlag.TextShowMnemonic.value
            plain, strong = (f.size(mnem, b.tabText(i)).width() for f in (fm, fb))
            rest = m['icon'] + pad if level == 2 else icon + plain + pad + 4
            total += rest
            extra = max(extra, icon + strong + pad + 4 - rest)
        return total + extra

    def level_for(self, width: int) -> int:
        if self.widths(0) <= width:
            return 0
        icons = all(not self.bar.tabIcon(i).isNull() for i in range(self.bar.count()))
        return 1 if self.widths(1) <= width or not icons else 2

    def fit(self) -> None:
        """Le serrage qui convient à la largeur de la barre ; la barre remise en page seulement s'il change."""
        import shiboken6
        self._fit_due = False
        if not shiboken6.isValid(self.bar) or not self.bar.count():
            return
        if self.dragging():
            self._seen = ()                              # revu au premier dessin, une fois l'onglet posé
            return
        self.m = settings_metrics(self.owner.win.settings)
        level = str(self.level_for(self.bar.width()))
        if self.bar.property(LEVEL) != level:
            self.bar.setProperty(LEVEL, level)
            style = self.bar.style()
            style.unpolish(self.bar)
            style.polish(self.bar)
            QApplication.sendEvent(self.bar, QEvent(QEvent.Type.StyleChange))   # Qt refait la place des onglets

    # --- le dessin ---------------------------------------------------------------------------------------------------
    def paint(self) -> None:
        from .theme import current
        b, c = self.bar, colors(current())
        south = b.shape() in (QTabBar.Shape.RoundedSouth, QTabBar.Shape.TriangularSouth)
        p = QPainter(b)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.fillRect(QRect(0, 0 if south else b.height() - 1, b.width(), 1), QColor(c['line']))
            for i in range(b.count()):
                if b.isTabVisible(i) and b.tabRect(i).intersects(b.rect()):
                    self._tab(p, i, b.tabRect(i), c, south)
        finally:
            p.end()

    def _tab(self, p, i: int, r: QRect, c: dict, south: bool) -> None:
        b, m = self.bar, self.m
        front, t = i == b.currentIndex(), self.levels.get(i, 0.0)
        box = QRectF(r).adjusted(1, 0, -1, 0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c['front']) if front else _mix(c['rest'], c['hover'], t))
        # coins arrondis du côté libre ; l'autre bord, contre le panneau, dépasse de la barre et reste droit
        p.save()
        p.setClipRect(r, Qt.ClipOperation.IntersectClip)
        p.drawRoundedRect(box.adjusted(0, -8, 0, 0) if south else box.adjusted(0, 0, 0, 8), 4, 4)
        p.restore()
        grow = 1.0 if front else t                       # le trait d'accent : entier, ou étendu depuis le milieu
        if grow > 0:
            a = m['accent']
            full = box.width() - 8
            line = QRectF(0, 0, full * grow, a)
            line.moveCenter(box.center())
            line.moveTop(r.bottom() + 1 - a if south else r.top())
            shade = QColor(c['accent'])
            shade.setAlphaF(1.0 if front else 0.35 + 0.35 * t)
            p.setBrush(shade)
            p.drawRoundedRect(line, a / 2, a / 2)
        inner = r.adjusted(m['tight'] - 2, 0, 2 - m['tight'], -m['accent']) if south else \
            r.adjusted(m['tight'] - 2, m['accent'], 2 - m['tight'], 0)
        self._label(p, i, inner, front, t, _mix(c['text'], c['text_hover'], t) if not front
                    else QColor(c['text_front']))
        if front and b.hasFocus():                       # la barre a le clavier (Tab, puis flèches)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(c['accent']), 1, Qt.PenStyle.DotLine))
            p.drawRect(QRectF(inner).adjusted(0.5, 2.5, -0.5, -2.5))

    def _label(self, p, i: int, r: QRect, front: bool, t: float, ink: QColor) -> None:
        """L'icône et le texte, ensemble au milieu de `r` ; trop étroit pour deux lettres : l'icône seule."""
        b, m = self.bar, self.m
        ic = b.tabIcon(i)
        f = QFont(b.font())
        f.setBold(front)
        fm = QFontMetrics(f)
        mnem = Qt.TextFlag.TextShowMnemonic.value
        side = 0 if ic.isNull() else m['icon']
        lead = side + m['gap'] if side else 0
        room = r.width() - lead
        text = b.tabText(i)
        if side and (b.property(LEVEL) == '2' and not front or room < fm.horizontalAdvance('MM')):
            text, lead = '', side
        wide = fm.size(mnem, text).width() if text else 0
        if wide > room:
            text = fm.elidedText(text, Qt.TextElideMode.ElideRight, room, mnem)
            wide = fm.size(mnem, text).width()
        x = r.left() + max(0, (r.width() - lead - wide) // 2)
        if side:
            self._icon(p, ic, QRectF(x, r.top() + (r.height() - side) / 2, side, side), t)
        if text:
            p.setFont(f)
            p.setPen(ink)
            p.drawText(QRect(x + lead, r.top(), wide + 2, r.height()),
                       Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value
                       | Qt.TextFlag.TextHideMnemonic.value | Qt.TextFlag.TextSingleLine.value, text)

    def _icon(self, p, ic, box: QRectF, t: float) -> None:
        big = int(round(box.width() * (1 + ZOOM)))
        size = box.width() + (big - box.width()) * t
        at = QRectF(0, 0, size, size)
        at.moveCenter(box.center())
        if t <= 0 or t >= 1:                             # au repos : posée au pixel, nette
            at.moveTo(round(at.x()), round(at.y()))
        px = int(box.width()) if t <= 0 else big         # (en route : la grande, réduite)
        pm = ic.pixmap(QSize(px, px), self.bar.devicePixelRatioF())
        p.drawPixmap(at, pm, QRectF(pm.rect()))
