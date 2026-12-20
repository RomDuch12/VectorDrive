"""La passe en Z d'une gravure, mise en valeur à côté de sa profondeur (demande du 19/12 : « Passe en Z de la gravure
mis en valeur plus haut dans le form avec icone HD représentant la passe en Z »).

- `PassBox` : un bloc du formulaire d'opération, cadre et fond de la couleur d'accent du thème ; l'icône, le champ et
  son libellé en gras, puis ce que l'outil fera, refait à chaque frappe.
- `PassIcon` : dessinée à la taille et à la finesse de l'écran (aucune image agrandie) ; autant de paliers que de
  passes, `STAIRS` au plus.
- Les cotes viennent de `strategies.levels`, la fonction que la gravure appelle elle-même : ni le nombre de passes ni
  leur épaisseur ne sont recalculés ici.
- La profondeur atteinte (`plan`) : bornée par le corps de l'outil dans certains modes, par le nombre de passes limité
  dans d'autres. C'est le calcul de la gravure qui la donne, fait sur un rectangle assez large pour l'outil (quelques
  millisecondes, gardé tant que rien n'y change) : aucune de ses règles n'est recopiée ici."""
from __future__ import annotations

import functools
import math

from PySide6.QtCore import QLocale, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QGridLayout, QLabel, QSizePolicy, QWidget

from ..cam import model, strategies
from ..i18n import tr
from . import themes as T

#: côté de l'icône (px de l'interface)
SIDE = 48
#: largeur du bloc et celle du champ (px) : entier, flèches comprises, dans la colonne d'un écran de 1366 px
WIDE, FIELD = 460, 112
#: paliers dessinés au plus : au-delà, ils ne se distinguent plus
STAIRS = 5
#: part d'accent dans le fond du bloc
TINT = 0.10
#: écart (mm) entre la passe demandée et celle du calcul, au-dessous duquel il n'est pas dit
SAME = 0.002
#: au-delà, pas de calcul d'essai pendant la frappe (il reste sous 100 ms) : rayon du cône en surface (mm), retraits
#: le long d'un flanc (avec un nombre de passes limité : la limite, et deux de plus)
WIDEST, OFFSETS = 20.0, 30
#: ce qui décide de la profondeur atteinte, hors profondeur, outil et nombre de passes : réglages et règles de calcul
DECIDING = ('vcarve_mode', 'vcarve_offset', 'vcarve_edges_only', 'vcarve_walls', 'resolution', 'gravure_rule',
            'finish_rule', 'gamme_rule')


def cuts(depth: float, step: float) -> list[float]:
    """L'épaisseur (mm) de chaque passe de la gravure, d'après les cotes du calcul."""
    zs = [0.0] + strategies.levels(depth, max(0.0, step))
    return [a - b for a, b in zip(zs, zs[1:])]


def mm(v: float) -> str:
    """Une cote : deux décimales, trois s'il le faut (0,25 ; 0,50 ; 0,167), au séparateur des champs."""
    s = f'{v:.3f}'
    return (s[:-1] if s.endswith('0') else s).replace('.', QLocale().decimalPoint())


@functools.lru_cache(maxsize=256)
def _reach(depth: float, tip: float, angle: float, body: float, limit: int, options: tuple) -> float:
    """La cote la plus basse (mm, positive) du parcours que le calcul donne à ces réglages, les formes ne gênant pas ;
    0 : pas de parcours, ou un essai trop long pour la frappe."""
    from ..core import geom
    from ..core.document import Document, Layer, Shape
    kw = dict(options)
    top = tip / 2 + depth * math.tan(math.radians(angle) / 2)            # sert à la taille du rectangle seulement
    if top > WIDEST:
        return 0.0
    if limit <= 0:
        kw['resolution'] = max(kw.get('resolution') or 0.0, top / 4)     # sans limite, le pas ne change pas le fond
    elif top / max(0.01, kw.get('resolution') or 0.05) > OFFSETS:
        return 0.0
    kw['stepover_mm'] = top                              # le fond à grands pas : sa profondeur est la même
    w = 2.1 * (top + abs(kw.get('vcarve_offset') or 0.0)) + 0.1
    doc, setup = Document(), model.CamSetup()
    doc.layers = [Layer(name='essai', items=[Shape(path=geom.Path([geom.rect(0, 0, 1.5 * w, w)]))])]
    setup.tools = [model.CamTool(id='essai', kind='conique', tip=tip, angle=angle, diameter=body)]
    op = model.Operation(kind='vcarve', tool_id='essai', depth=depth, vcarve_max_steps=limit, **kw)
    try:
        tp = strategies.compute(doc, setup, op)
    except Exception:                                    # réglages en cours de saisie : rien à annoncer de plus
        return 0.0
    return -min((m.z for m in tp.moves if m.kind != 'rapid'), default=0.0)


def plan(depth: float, tool, limit: int = 0, options=()) -> tuple[float, str]:
    """(la profondeur que l'outil atteint, ce qui l'arrête avant `depth` : '', 'outil' ou 'passes'). Une fiche d'outil
    incomplète (pointe, angle ou diamètre vide, nul) n'empêche jamais le formulaire de s'ouvrir : (`depth`, '')."""
    try:
        if depth <= 0 or tool is None or tool.kind != 'conique' or not 0 < tool.angle < 180:
            return depth, ''
        key = (float(tool.tip), float(tool.angle), float(tool.body_diameter()))
        step = max(0.01, dict(options).get('resolution') or 0.05)
        options = tuple(sorted(dict(options).items()))
        whole = _reach(float(depth), *key, 0, options)
        deep = near = whole
        if limit > 0 and whole > 0:                      # la limite s'arrête-t-elle avant deux retraits de plus ?
            near = min(whole, (limit + 2) * step / math.tan(math.radians(key[1]) / 2))
            deep = _reach(near, *key, limit, options)
    except Exception:
        return depth, ''
    if whole <= 0:
        return depth, ''
    if 0 < deep < near - SAME:
        return deep, 'passes'
    return (whole, 'outil') if whole < depth - SAME else (depth, '')


def describe(depth: float, step: float, deep: float | None = None, why: str = '', limit: int = 0,
             linked: bool = False) -> str:
    """Ce que l'outil fera, en clair. Profondeur à 0 ou moins : la gravure la tire de l'outil au moment du calcul.
    `deep`, `why` : ce que dit `plan` ; `linked` : liée au parcours précédent, une passe peut n'avoir rien à
    enlever."""
    if depth <= 0:
        if step <= 0:
            return tr('Profondeur automatique : 1 seule passe')
        return tr('Profondeur automatique : passes de {0} mm au plus, leur nombre est fixé au calcul').format(mm(step))
    deep = depth if deep is None or not why else deep
    hs = cuts(deep, step)
    if len(hs) == 1:
        text = tr('1 seule passe de {0} mm').format(mm(hs[0]))
    elif abs(hs[-1] - hs[0]) > SAME:
        text = tr('{0} passes de {1} mm, la dernière de {2} mm → {3} mm').format(len(hs), mm(hs[0]), mm(hs[-1]),
                                                                                 mm(deep))
    else:
        text = (tr('{0} passes au plus de {1} mm → {2} mm') if linked else
                tr('{0} passes de {1} mm → {2} mm')).format(len(hs), mm(hs[0]), mm(deep))
    if why == 'outil':
        return text + ' ' + tr('— limité par l’outil ({0} mm demandés)').format(mm(depth))
    if why == 'passes':
        return text + ' ' + tr('— nombre de passes limité à {0} ({1} mm demandés)').format(limit, mm(depth))
    if len(hs) > 1 and abs(hs[-1] - hs[0]) <= SAME < abs(step - hs[0]):   # la profondeur partagée en passes égales
        text += ' ' + tr('({0} mm au plus, en passes égales)').format(mm(step))
    return text


def feeds_text(op, tool) -> str:
    """L'avance de chaque passe, celle du calcul et du programme (`model.pass_feeds`) ; '' : pas d'avance connue."""
    rough, fin = model.pass_feeds(op, tool)
    if rough <= 0:
        return ''
    if fin is not None and op.kind == 'poche' and getattr(op, 'sweep_texture', False) and \
            getattr(op, 'pocket_mode', 'concentrique') == 'balayage':
        return ''                                        # en texture, seul le parcours calculé le dit (fiche, rapport)
    if fin is not None and abs(fin - rough) > 1e-9:
        text = tr('Avance : passes d’ébauche à {0} mm/min, passe de finition à {1} mm/min').format(num(rough), num(fin))
        if model.may_cycle(op):                          # le post-processeur choisira : dit, sans l'affirmer
            text += ' ' + tr('(rectangle ou rond fait par le cycle de la machine : une seule avance, {0} '
                             'mm/min)').format(num(rough))
        return text
    if getattr(op, 'feed_frame', 'ebauche') == 'finition' and fin is None:
        return tr('Avance : toutes les passes à {0} mm/min (cadre Finition actif)').format(num(rough))
    return tr('Avance : toutes les passes à {0} mm/min').format(num(rough))


def num(v: float) -> str:
    """Une avance : sans décimale inutile, au séparateur des champs."""
    return f'{v:g}'.replace('.', QLocale().decimalPoint()) if v < 1e5 else f'{v:.0f}'


def colors() -> dict:
    """Les couleurs du bloc, tirées du thème : encre, accent, fond du bloc, matière."""
    from .theme import current
    c = current().colors
    plain = {k: str(c.get(k) or d).split(';')[0] for k, d in
             (('window', '#f3f3f3'), ('window_text', '#202020'), ('accent', '#1971c2'))}
    back = T.mix(plain['window'], plain['accent'], TINT)
    return {'ink': plain['window_text'], 'accent': plain['accent'], 'back': back,
            'stock': T.mix(back, plain['window_text'], 0.28)}


def paint_icon(p: QPainter, n: int, c: dict) -> None:
    """Coupe en long, dans un carré de 48 : `n` paliers creusés dans la matière, le cône au fond du dernier."""
    n = max(1, min(int(n), STAIRS))
    top, deep, left, right, cx = 15.0, 25.0, 5.0, 32.0, 38.0
    xs = [left + (right - left) * k / n for k in range(n + 1)]
    ys = [top + deep * k / n for k in range(n + 1)]
    stair = [QPointF(left, top)]
    for k in range(n):
        stair += [QPointF(xs[k], ys[k + 1]), QPointF(xs[k + 1] if k < n - 1 else cx, ys[k + 1])]
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c['stock']))
    p.drawPolygon(QPolygonF([QPointF(1, 47), QPointF(1, top), *stair, QPointF(47, top + deep), QPointF(47, 47)]))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(c['accent']), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline(QPolygonF(stair))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c['ink']))
    tip = top + deep - 1.6
    p.drawPolygon(QPolygonF([QPointF(*xy) for xy in ((cx - 7, 1), (cx + 7, 1), (cx + 7, 20), (cx + 1, tip),
                                                     (cx - 1, tip), (cx - 7, 20))]))


class PassIcon(QWidget):
    """L'icône de la passe en Z : `passes` paliers."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.passes = 1
        self.setFixedSize(QSize(SIDE, SIDE))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_passes(self, n: int) -> None:
        if n != self.passes:
            self.passes = n
            self.update()

    def paintEvent(self, _e) -> None:                      # noqa: N802 — API Qt
        p = QPainter(self)
        p.scale(self.width() / 48.0, self.height() / 48.0)
        paint_icon(p, self.passes, colors())
        p.end()


class PassBox(QWidget):
    """Le bloc du formulaire : l'icône, le libellé `label` et le champ `field` (ceux du formulaire), ce que fera
    l'outil. `follow` le met à jour."""

    def __init__(self, label: QLabel, field: QWidget, parent=None):
        super().__init__(parent)
        self.label, self.field = label, field
        self.icon = PassIcon()
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(2 * self.note.fontMetrics().lineSpacing())   # rien ne bouge pendant la frappe
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        label.setWordWrap(True)
        self.setToolTip(tr('Jusqu’où l’outil descend à chaque passe. Une forme trop étroite pour la profondeur est '
                           'gravée moins profond, et peut demander moins de passes'))
        self.marked = True
        #: la profondeur atteinte (mm), montrée aussi par le schéma du formulaire
        self.deep = 0.0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(10, 6, 8, 6)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(3)
        self.grid.addWidget(self.icon, 0, 0, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        field.setMaximumWidth(FIELD)
        self.grid.addWidget(label, 0, 1, 1, 2)
        self.grid.addWidget(field, 1, 1)
        self.grid.addWidget(self.note, 1, 2)
        #: l'avance de chaque passe (demande du 19/12)
        self.feeds = QLabel()
        self.feeds.setWordWrap(True)
        self.feeds.setMinimumHeight(self.feeds.fontMetrics().lineSpacing())
        self.feeds.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.grid.addWidget(self.feeds, 2, 0, 1, 3)
        self.grid.setColumnStretch(2, 1)

    def sizeHint(self) -> QSize:                           # noqa: N802 — API Qt
        return QSize(WIDE, super().sizeHint().height())

    def follow(self, marked: bool, depth: float, step: float, tool=None, limit: int = 0, linked: bool = False,
               options=(), feeds: str = '') -> None:
        """Le bloc suit le formulaire : caché avec son champ ; `marked` False (la stratégie d'un plugin, dont on ne
        sait pas ce qu'elle fait du champ) : le champ seul, sans cadre, ni icône, ni annonce. `options` : les réglages
        `DECIDING` ; `feeds` : l'avance de chaque passe (`feeds_text`)."""
        self.setVisible(not self.field.isHidden())
        self.icon.setVisible(marked)
        self.note.setVisible(marked)
        self.feeds.setVisible(marked and bool(feeds))
        self.feeds.setText(feeds)
        if marked:
            self.deep, why = plan(depth, tool, limit, options)
            self.icon.set_passes(len(cuts(self.deep, step)) if depth > 0 else STAIRS if step > 0 else 1)
            self.note.setText(describe(depth, step, self.deep, why, limit, linked))
        if marked != self.marked:
            self.marked = marked
            self.update()

    def paintEvent(self, _e) -> None:                      # noqa: N802 — API Qt
        if not self.marked:
            return
        c = colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(c['accent']), 1.4))
        p.setBrush(QColor(c['back']))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 5, 5)
        p.end()
