"""« Garder pour les prochains devis » (19/12) : les tarifs et montants changés depuis un BAT ouvert, montrés un par
un (avant → après, et celui du poste s'il a changé entre-temps), avant d'être écrits sur le poste (`io.quote_hold`)."""
from __future__ import annotations

import json

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QHeaderView, QLabel,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import portable
from ..i18n import tr
from ..io.quote_hold import ABSENT, label_of

#: longueur montrée d'une valeur ; la suite est dans l'infobulle
SHORT = 60
_GESTURES = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.KeyPress, QEvent.Type.Wheel,
             QEvent.Type.TouchBegin, QEvent.Type.Drop)


def shown(v, other=None) -> str:
    """Une valeur, lisible ; d'une liste de fiches (outils, suppléments), ce qui diffère de `other`."""
    if v is ABSENT or v is None or v == '':
        return '—'
    if isinstance(v, bool):
        return tr('oui') if v else tr('non')
    if isinstance(v, (int, float)):
        return f'{v:.10g}'.replace('.', ',')
    if isinstance(v, list) and isinstance(other, list) and len(v) == len(other) \
            and all(isinstance(x, dict) for x in (*v, *other)):
        return ' ; '.join(' '.join([str(x.get('name', i + 1)), *(f'{k} {shown(x.get(k, ABSENT))}' for k in {**x, **y}
                                                                 if x.get(k, ABSENT) != y.get(k, ABSENT))])
                          for i, (x, y) in enumerate(zip(v, other)) if x != y) or '—'
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)


def lines(changes: list) -> list:
    """[(nom, [Change])] : les changements de même nom (un seul choix, plusieurs réglages) vont ensemble."""
    out: dict = {}
    for c in changes:
        out.setdefault(label_of(c), []).append(c)
    return list(out.items())


def _names(changes: list) -> str:
    names = [name for name, _cs in lines(changes)]
    return ', '.join(names[:3]) + (' …' if len(names) > 3 else '')


def reminder(changes: list) -> str:
    """La ligne dite quand un BAT se ferme sans que ses tarifs soient gardés ; '' s'il n'y en a pas."""
    return tr('Tarifs changés dans ce BAT, pas gardés pour les prochains devis : {0}').format(_names(changes)) \
        if changes else ''


def kept_note(changes: list) -> str:
    """La ligne dite quand la validation du BAT a gardé ses tarifs (F10 › BAT, 20/12) ; '' : rien n'avait changé."""
    return tr('Tarifs gardés : {0} (pour les prochains devis)').format(_names(changes)) if changes else ''


def kept_alone(settings) -> bool:
    """F10 › BAT : les tarifs changés dans un BAT sont gardés à sa validation, sans le bouton."""
    from .options import value
    return value(settings, 'bat/garde_tarifs') == 'validation'


def _all(values) -> str:
    return ' ; '.join(dict.fromkeys(values))


class KeepQuote(QDialog):
    """La liste, chaque ligne cochée ; `chosen()` : les changements des lignes cochées. `why` : pourquoi elle
    revient."""

    def __init__(self, parent, changes: list, why: str = ''):
        super().__init__(parent)
        #: gardés à la validation (F10 › BAT) : tout décocher est une réponse, « aucun », pas un oubli (20/12)
        self.alone = kept_alone(portable.base_settings())
        off = getattr(getattr(parent, 'quote', None), 'declined', ()) if self.alone else ()
        self.setWindowTitle(tr('Garder pour les prochains devis'))
        lay = QVBoxLayout(self)
        text = QLabel(tr('Tarifs et montants changés depuis ce BAT. Cochés, ils deviennent ceux de ce poste pour les '
                         'prochains devis ; les autres ne valent que pour ce BAT.'))
        text.setWordWrap(True)
        lay.addWidget(text)
        self.why = QLabel(why)
        self.why.setWordWrap(True)
        self.why.setStyleSheet('color: #c92a2a;')
        self.why.setVisible(bool(why))
        lay.addWidget(self.why)
        self.rows = lines(changes)
        t = self.table = QTableWidget(len(self.rows), 4)
        t.setHorizontalHeaderLabels([tr('Réglage'), tr('Avant'), tr('Après'), tr('Sur le poste maintenant')])
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        t.verticalHeader().setVisible(False)
        # une case décochée est un choix : en thème sombre, son contour ne se voyait pas
        t.setStyleSheet('QTableWidget::indicator:unchecked { width: 11px; height: 11px; border: '
                        '1px solid palette(text); border-radius: 2px; }')
        for r, (name, cs) in enumerate(self.rows):
            moved = [c for c in cs if c.moved]
            for i, v in enumerate((name, _all(shown(c.before, c.after) for c in cs),
                                   _all(shown(c.after, c.before) for c in cs),
                                   tr('remplace {0}').format(_all(shown(c.now, c.after) for c in moved))
                                   if moved else '')):
                it = QTableWidgetItem(v if len(v) <= SHORT else v[:SHORT - 1] + '…')
                it.setToolTip(v)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                if i == 0:
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(Qt.CheckState.Unchecked if all((c.key, c.path, c.after) in off for c in cs)
                                     else Qt.CheckState.Checked)
                elif i == 3 and moved:                   # changé ailleurs : ce serait écrasé
                    font = it.font()
                    font.setBold(True)
                    it.setFont(font)
                    it.setToolTip(v + '\n' + tr('Changé depuis l’ouverture de ce BAT : garder « Après » le remplace'))
                t.setItem(r, i, it)
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        t.itemChanged.connect(lambda _it: self._ready())
        lay.addWidget(t)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr('Garder'))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._ready()
        self.resize(760, min(520, 190 + 30 * len(self.rows)))

    def _ready(self) -> None:
        ok, some = self.buttons.button(QDialogButtonBox.StandardButton.Ok), bool(self.chosen())
        ok.setEnabled(some or self.alone)
        ok.setText(tr('Garder') if some or not self.alone else tr('Ne rien garder'))

    def chosen(self) -> list:
        return [c for r, (_name, cs) in enumerate(self.rows)
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked for c in cs]


def ask(parent, changes: list, why: str = '') -> list | None:
    """Montre la liste ; rend les changements à garder ([] : aucun ; None : refermée)."""
    dlg = KeepQuote(parent, changes, why)
    try:
        return dlg.chosen() if dlg.exec() == QDialog.DialogCode.Accepted else None
    finally:
        dlg.deleteLater()


class FirstGesture(QObject):
    """Appelle `fn` au premier geste de l'utilisateur (hors d'un calcul suivi, dont la fenêtre a Annuler), puis
    s'arrête : la fenêtre du devis est ouverte, ce qu'elle écrit ensuite est de lui."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        QApplication.instance().installEventFilter(self)

    def stop(self) -> None:
        QApplication.instance().removeEventFilter(self)

    def eventFilter(self, _obj, ev) -> bool:
        if ev.type() in _GESTURES:
            from . import progress
            if not progress.busy():
                self.stop()
                self.fn()
        return False
