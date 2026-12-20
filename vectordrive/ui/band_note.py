"""La petite notification du rectangle de sélection (demande du 19/12 : « en cours de maintien click notif de bascule
idem vectorcraft (objets touchés E: entièrement inclus) »).

Pendant que le bouton est tenu, près du pointeur : ce que le rectangle prend, et la touche E qui en change. Posée par le
plan de travail (`Canvas._paint_gesture`) par-dessus le dessin : opaque, aux couleurs des bulles du thème, lisible en
clair comme en sombre ; jamais sous le pointeur, jamais hors de la vue (`note_rect`)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from ..i18n import tr
from .theme import current

#: place laissée au pointeur (px), dont la pointe est en haut à gauche : à droite, à gauche, dessous, dessus
RIGHT, LEFT, BELOW, ABOVE = 16, 10, 24, 10
EDGE = 4                         # entre la notification et le bord de la vue
PAD = 8
STRIPE = 4                       # le trait à la couleur du rectangle


def note_texts(touch: bool, boxes: bool = False) -> tuple[str, str]:
    """(ce que le rectangle prend, la bascule) ; `boxes` : Maj tenue au départ, les cadres englobants (sans bascule)."""
    if boxes:
        return tr('Cadres englobants touchés'), tr('Maj')
    if touch:
        return tr('Objets touchés'), tr('E : entièrement inclus')
    return tr('Objets entièrement inclus'), tr('E : objets touchés')


def note_rect(x: float, y: float, w: float, h: float, view_w: float, view_h: float) -> QRectF:
    """La place d'une notification w × h pour un pointeur en (x, y) dans une vue view_w × view_h : en bas à droite du
    pointeur, sinon de l'autre côté ; le pointeur hors de la vue (bouton tenu) : au bord le plus proche."""
    left = x + RIGHT
    if left + w > view_w - EDGE:
        left = x - LEFT - w
    top = y + BELOW
    if top + h > view_h - EDGE:
        top = y - ABOVE - h
    return QRectF(max(EDGE, min(left, view_w - EDGE - w)), max(EDGE, min(top, view_h - EDGE - h)), w, h)


def paint_note(p: QPainter, widget, at: QPointF, color, touch: bool, boxes: bool = False) -> QRectF:
    """Peint la notification pour un pointeur en `at` (px de `widget`), un trait à la couleur `color` du rectangle à
    gauche ; rend sa place."""
    title, hint = note_texts(touch, boxes)
    bold = QFont(widget.font())
    bold.setBold(True)
    fb, fm = QFontMetricsF(bold), QFontMetricsF(widget.font())
    wt, wh = fb.horizontalAdvance(title), fm.horizontalAdvance(hint)
    r = note_rect(at.x(), at.y(), STRIPE + wt + wh + 3 * PAD + 2, fm.height() + 8, widget.width(), widget.height())
    c = current().colors                                 # (la palette du widget ne suit pas toujours le thème)
    text = QColor(c['tooltip_text'])
    edge = QColor(text)
    edge.setAlpha(130)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(edge, 1))
    p.setBrush(QColor(c['tooltip']))
    p.drawRoundedRect(r, 4, 4)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(r.x() + 3, r.y() + 4, STRIPE, r.height() - 8), 2, 2)
    p.setPen(text)
    flags = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    x = r.x() + STRIPE + PAD
    p.setFont(bold)
    p.drawText(QRectF(x, r.y(), wt + 2, r.height()), flags, title)
    p.setFont(widget.font())
    p.drawText(QRectF(x + wt + PAD, r.y(), wh + 2, r.height()), flags, hint)
    p.restore()
    return r
