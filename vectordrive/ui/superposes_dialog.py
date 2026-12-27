"""Le rapport des contours superposés avant de les retirer (demande du 17/12 : « contours superposés popup rapport
nb contours effacés choix ok (suppr) déplace dans new calque »).

« Superposés » (à) cherche d'abord, sans rien changer ; puis cette fenêtre dit combien de contours partiraient,
calque par calque, et à part les cas à vérifier (son double est sur un autre outil, ou l'écart est proche de la
tolérance). Ils sont surlignés dans le dessin le temps de la fenêtre (aperçu hors du document). Trois choix :
OK (supprimer, Entrée), Déplacer dans un nouveau calque (masqué : rien n'est gravé deux fois, rien n'est perdu),
Annuler (Échap, rien ne change). Rien trouvé : un simple message, sans fenêtre.
"""
from __future__ import annotations

import weakref
from collections import Counter

from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel, QPushButton, QVBoxLayout)
from PySide6.QtCore import Qt

from ..i18n import tr

#: clé de l'aperçu sur le canevas (`Canvas.set_overlay`)
OVERLAY_KEY = 'superposes'
#: au plus tant de contours surlignés (au-delà : les premiers ; le compte reste juste)
OVERLAY_MAX = 5000
#: au plus tant de calques nommés dans la fenêtre (les autres : « … et n autre(s) calque(s) »)
LAYERS_MAX = 10
#: codes rendus par `exec()` : OK (supprimer), déplacer dans un nouveau calque (Annuler : 0)
DELETE, MOVE = 1, 2
#: couleurs du surlignage : ce qui part, ce qui est à vérifier (et leurs versions pour daltoniens)
COLORS = {'': '#e03131', 'doute': '#9c36b5'}
COLORS_CB = {'': '#d55e00', 'doute': '#cc79a7'}
#: largeur de la fenêtre au plus (px) ; au moins : celle des boutons
WIDTH = 860


def _wrapped(text: str) -> QLabel:
    w = QLabel(text)
    w.setWordWrap(True)
    return w


def layer_name(names, base: str) -> str:
    """`base`, ou « base 2 », « base 3 »… : le premier nom qu'aucun calque `names` ne porte."""
    taken = set(names)
    if base not in taken:
        return base
    return next(f'{base} {i}' for i in range(2, len(taken) + 3) if f'{base} {i}' not in taken)


def main_tool(items) -> int:
    """L'outil du calque neuf : celui de la majorité des objets déplacés (à égalité : le premier vu)."""
    count = Counter(getattr(it, 'tool', 0) for it in items)
    return count.most_common(1)[0][0] if count else 0


def summary(found, layer_of: dict) -> dict:
    """Le compte de `found` (`cleanup.Overlap`) : total, par calque (`layer_of` : id de la forme → nom du calque,
    dans l'ordre des calques), cas à vérifier par raison."""
    per = Counter(layer_of.get(id(o.shape), '') for o in found)
    return {'total': len(found), 'layers': list(per.items()),
            'doubts': Counter(o.doubt for o in found if o.doubt)}


class Highlight:
    """L'aperçu des contours trouvés, peint par-dessus le dessin (rouge : ils partent ; violet : à vérifier) ;
    seulement sur le dessin d'où ils viennent (le canevas est partagé par les onglets)."""

    def __init__(self, doc, found):
        from .canvas import to_qpath
        from ..core.geom import Path
        self.doc = weakref.ref(doc)
        self.paths = {'': QPainterPath(), 'doute': QPainterPath()}
        for o in found[:OVERLAY_MAX]:
            self.paths['doute' if o.doubt else ''].addPath(to_qpath(Path([o.contour])))

    def paint(self, p, canvas) -> None:
        if canvas.doc is not self.doc():
            return
        from .cam_panel import COLOUR_BLIND
        colors = COLORS_CB if COLOUR_BLIND['on'] else COLORS
        p.setTransform(canvas.view())
        p.setBrush(Qt.BrushStyle.NoBrush)
        for key, qp in self.paths.items():
            if qp.isEmpty():
                continue
            pen = QPen(QColor(colors[key]), 4.0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawPath(qp)


class SuperposesDialog(QDialog):
    """Le rapport : combien, où, les cas à vérifier ; OK (supprimer), Déplacer dans un nouveau calque, Annuler.
    `exec()` rend DELETE, MOVE ou 0 ; `keep_doubtful()` : laisser en place les cas à vérifier."""

    def __init__(self, parent, info: dict, *, selection: bool = False, tol: float = 0.01, across: bool = False,
                 where: str = ''):
        super().__init__(parent)
        self.setWindowTitle(tr('Contours superposés'))
        lay = QVBoxLayout(self)
        head = QLabel(tr('{0} contour(s) superposé(s) trouvé(s)').format(info['total']))
        f = head.font()
        f.setBold(True)
        if f.pointSizeF() > 0:
            f.setPointSizeF(f.pointSizeF() * 1.2)
        head.setFont(f)
        head.setObjectName('superposes_total')
        lay.addWidget(head)
        self.setMaximumWidth(WIDTH)                      # les textes vont à la ligne (écran de 1366 px)
        where = where or (tr('Sur la sélection') if selection else
                          tr('Sur tout le dessin (calques visibles et non verrouillés)'))
        lay.addWidget(_wrapped(tr('{0} ; tolérance {1} mm{2}.').format(
            where, f'{tol:g}', tr(', comparés aussi entre calques') if across else '')))
        rows = info['layers']
        if len(rows) > 1 or (rows and rows[0][0]):
            lines = [tr('Calque « {0} » : {1}').format(name or '—', n) for name, n in rows[:LAYERS_MAX]]
            if len(rows) > LAYERS_MAX:
                lines.append(tr('… et {0} autre(s) calque(s) : {1}').format(
                    len(rows) - LAYERS_MAX, sum(n for _name, n in rows[LAYERS_MAX:])))
            per = _wrapped('\n'.join(lines))
            per.setObjectName('superposes_layers')
            lay.addWidget(per)
        doubts = info['doubts']
        self.w_keep = None
        if doubts:
            text = [tr('À vérifier :')]
            if doubts.get('outil') == 1:
                text.append(tr('1 sur un autre outil que son double (un même dessin gravé puis découpé est '
                               'souvent voulu)'))
            elif doubts.get('outil'):
                text.append(tr('{0} sur un autre outil que leur double (un même dessin gravé puis découpé est '
                               'souvent voulu)').format(doubts['outil']))
            if doubts.get('ecart'):
                text.append(tr('{0} presque superposé(s) : écart proche de la tolérance').format(doubts['ecart']))
            doubt = _wrapped('\n'.join(text))
            doubt.setObjectName('superposes_doubts')
            lay.addWidget(doubt)
            self.w_keep = QCheckBox(tr('Laisser en place les cas à vérifier'))
            lay.addWidget(self.w_keep)
            note = tr('Surlignés dans le dessin : en rouge ceux qui partent, en violet ceux à vérifier.')
        else:
            note = tr('Surlignés en rouge dans le dessin.')
        lay.addWidget(_wrapped(note))
        lay.addWidget(_wrapped(tr('Déplacer : dans un calque neuf, masqué (rien n’est gravé deux fois, rien n’est '
                                'perdu). Ctrl+Z défait l’un comme l’autre.')))
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = box.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(tr('OK (supprimer)'))
        box.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Annuler'))
        self.b_move = QPushButton(tr('Déplacer dans un nouveau calque'))
        self.b_move.setAutoDefault(False)
        box.addButton(self.b_move, QDialogButtonBox.ButtonRole.ActionRole)
        from .okcancel import MIN_HEIGHT, prominent
        prominent(box)
        ok.setMinimumWidth(max(ok.minimumWidth(),                  # texte en gras et marges du style : en entier
                               int(ok.fontMetrics().horizontalAdvance(ok.text()) * 1.15) + 64))
        self.b_move.setMinimumHeight(MIN_HEIGHT)
        box.accepted.connect(lambda: self.done(DELETE))
        box.rejected.connect(self.reject)
        self.b_move.clicked.connect(lambda _=False: self.done(MOVE))
        lay.addWidget(box)
        ok.setDefault(True)
        ok.setFocus()

    def keep_doubtful(self) -> bool:
        return bool(self.w_keep is not None and self.w_keep.isChecked())
