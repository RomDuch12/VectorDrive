"""Le couple F-T d'un laser, proposé d'après la table de la source (`cam.waveforms`, demande du 15/12).

Un seul réglage par grandeur : les champs durée d'impulsion (T) et fréquence (F) de la fiche reçoivent chacun la liste
de la table, ouverte par leur flèche ; on peut aussi y taper une valeur, « hors table » s'écrit alors dans le champ.
`CoupleBox`, dessous, dit le couple « F-T », l'énergie par tir et ce que la source en fera — sur un bandeau de couleur
si elle ne le suit pas. Rien n'est corrigé. Les programmes n'écrivent pas la durée : la machine la prend dans son
magasin laser, à l'entrée de l'outil (son numéro) ; c'est dit aussi, avec la valeur que cette entrée doit avoir.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractSpinBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..cam import waveforms as W
from ..i18n import tr

#: fond du bandeau selon le niveau (`waveforms.diagnose`), texte blanc : lisible en clair comme en sombre
COLORS = {'avis': '#b8470b', 'alarme': '#c92a2a'}


def _arrow() -> QIcon:
    """La flèche d'une liste, à l'encre des icônes du thème."""
    from .icons import _inks
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(_inks()[0]), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawPolyline([QPointF(8, 12), QPointF(16, 21), QPointF(24, 12)])
    p.end()
    return QIcon(pm)


def _khz(v: float) -> str:
    return f'{v:g} kHz'.replace('.', ',')


class CoupleBox(QWidget):
    """`frequency`, `pulse`, `power` : les champs (QDoubleSpinBox, QSpinBox) de la fiche, lus et écrits ; `settings` :
    où garder la source du poste (30 ou 20 W) ; `entry` : l'entrée du magasin laser de l'outil — (numéro, donné d'office
    ou non)."""

    def __init__(self, frequency, pulse, power=None, settings=None, entry=None):
        super().__init__()
        self.entry = entry
        self.frequency, self.pulse, self.power, self.settings = frequency, pulse, power, settings
        self.source, self.level = W.source_key(settings), ''
        self._unit = pulse.suffix()
        for w, text in ((pulse, f'65535{self._unit} — ' + tr('hors table')),
                        (frequency, '4000,000' + frequency.suffix())):
            w.setMinimumWidth(w.fontMetrics().horizontalAdvance(text) + 44)      # la valeur entière et sa flèche
        self.t_list = self._add_list(pulse, self.durations, tr(
            'La flèche : les seize durées T de la source, avec la coupure de chacune — la fréquence à partir de '
            'laquelle la source donne toute la puissance réglée. Une autre valeur peut être tapée : « hors table »')
            + '\n' + W.reference())
        self.f_list = self._add_list(frequency, self.frequencies, tr(
            'La flèche : les fréquences F de la durée choisie. À la coupure, le plus d’énergie par tir ; au-dessus, la '
            'même puissance en tirs plus petits ; au-dessous, la puissance baisse. Une autre valeur peut être tapée'))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.note)
        self.s_box = QComboBox()
        self.s_box.setToolTip(tr('La source du poste : sa coupure et son énergie par tir changent avec sa puissance'))
        for k in W.SOURCES:
            self.s_box.addItem(tr('Source de {0} W').format(k), k)
        self.s_box.setCurrentIndex(max(0, self.s_box.findData(self.source)))
        self.s_box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.s_box.wheelEvent = lambda ev: ev.ignore()   # (la molette fait défiler la fiche)
        row = QHBoxLayout()
        row.addWidget(self.s_box)
        row.addStretch(1)
        lay.addLayout(row)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        policy.setHeightForWidth(True)                   # la fiche plus haute que ses lignes : pas de vide autour
        self.setSizePolicy(policy)
        self.s_box.activated.connect(lambda _i: self.set_source(self.s_box.currentData()))
        for w in (frequency, pulse, power):
            if w is not None:
                w.valueChanged.connect(lambda _v: self.sync())
        self.sync()

    # --- les listes ---------------------------------------------------------------------------------------------
    def _add_list(self, spin, choices, tip: str) -> QMenu:
        """La flèche, dans le champ `spin`, qui ouvre la liste `choices()` : [(texte, valeur)]."""
        spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        spin.setToolTip('\n'.join(x for x in (spin.toolTip(), tip) if x))
        menu = QMenu(spin)
        act = spin.lineEdit().addAction(_arrow(), QLineEdit.ActionPosition.TrailingPosition)
        act.setToolTip(tr('Choisir dans la table'))

        def fill() -> None:
            menu.clear()
            for text, value in choices():
                a = menu.addAction(text)
                a.setCheckable(True)
                a.setChecked(abs(spin.value() - value) < 1e-9)
                a.triggered.connect(lambda _on=False, v=value: spin.setValue(type(spin.value())(v)))
            if menu.isEmpty():
                menu.addAction(tr('Choisissez d’abord une durée T de la table')).setEnabled(False)

        def show() -> None:
            if spin.isEnabled() and not spin.isReadOnly():
                fill()
                menu.setMinimumWidth(spin.width())
                menu.popup(spin.mapToGlobal(spin.rect().bottomLeft()))
        act.triggered.connect(lambda _on=False: show())
        menu.fill = fill
        return menu

    def durations(self) -> list:
        return [(tr('{0} ns — coupure {1}').format(w.pulse, _khz(w.cutoff)), w.pulse) for w in W.waves(self.source)]

    def frequencies(self) -> list:
        t, p = self.pulse.value(), self._power()
        wave = W.wave(t, self.source)
        out = []
        for v in W.proposals(t, self.source):
            uj = W.shot_text(v, wave, p if p > 0 else 100.0, self.source)
            out.append((tr('{0} — coupure, {1}').format(_khz(v), uj) if v == wave.cutoff else f'{_khz(v)} — {uj}', v))
        return out

    def _power(self) -> float:
        return float(self.power.value()) if self.power is not None else 100.0

    def set_source(self, key: str) -> None:
        """La source du poste, retenue ; les valeurs de la fiche ne changent pas."""
        if key in W.SOURCES:
            self.source = key
            if self.settings is not None:
                self.settings.setValue(W.SETTING, key)
            self.sync()

    def store_text(self, pulse: int) -> str:
        """D'où la machine prend la durée : l'entrée de l'outil dans son magasin laser, et ce qu'elle doit y valoir."""
        n, auto = self.entry() if self.entry is not None else (None, False)
        if n is None:
            return ''
        if n <= 0:
            return tr('Le programme n’écrit pas la durée : la machine la prend dans son magasin laser. L’entrée de cet '
                      'outil n’est pas réglée (fiche de l’outil).')
        out = tr('À condition que l’entrée n° {0} du magasin laser de la machine vaille {1} ns : le programme n’écrit '
                 'pas la durée, la machine la prend là.').format(n, pulse) if pulse > 0 else \
            tr('La machine prendra la durée de l’entrée n° {0} de son magasin laser.').format(n)
        return out + (' ' + tr('Ce numéro a été donné d’office : à vérifier dans la fiche de l’outil.') if auto else '')

    def sync(self) -> None:
        """Le couple et son message d'après les champs de la fiche (leurs valeurs ne sont pas touchées)."""
        f, t = float(self.frequency.value()), int(self.pulse.value())
        out = t > 0 and bool(W.waves(self.source)) and W.wave(t, self.source) is None
        unit = self._unit + (' — ' + tr('hors table') if out else '')
        if self.pulse.suffix() != unit:
            self.pulse.setSuffix(unit)
        self.level, text = W.diagnose(f, t, self._power(), self.source)
        head = tr('Couple F-T {0}').format(W.couple(f, t)) if t > 0 and f > 0 else ''
        text = ' — '.join(x for x in (f'<b>{head}</b>' if head else '', text) if x)
        self.note.setText('<br>'.join(x for x in (text, self.store_text(t)) if x))
        color = COLORS.get(self.level)
        self.note.setStyleSheet(f'background: {color}; color: #ffffff; border-radius: 4px; padding: 5px 7px;'
                                if color else '')
