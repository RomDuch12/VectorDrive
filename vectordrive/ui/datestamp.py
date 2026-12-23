"""Date automatique (reprise de TauDrive, `engrave/datestamp.py`, même auteur) : un bouton pose la date du jour, son clic
droit règle comment.

La date est posée en champ variable (`|Date yyMMdd|`, `core.variables`), pas en texte figé : elle est remise à la date du
moment au calcul des parcours et à l'écriture du programme. Une plaque préparée lundi et gravée mercredi porte la date
de mercredi.

Les réglages (format, police, ajustement, valeurs) sont retenus dans `texte/date_auto`."""
from __future__ import annotations

import datetime
import json

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel,
                               QLineEdit)

from ..core import text as TX
from ..core import variables as V
from ..core.document import Text
from ..core.geom import Affine
from ..i18n import tr

KEY = 'texte/date_auto'
#: formats proposés (ceux de TauDrive) : nom, codes de `variables.format_datetime`
FORMATS = (('aammjj', 'yyMMdd'), ('jj/mm/aa', 'dd/MM/yy'), ('jj/mm/aaaa', 'dd/MM/yyyy'), ('aaaa-mm-jj', 'yyyy-MM-dd'),
           ('jj.mm.aa', 'dd.MM.yy'), ('mm/aaaa', 'MM/yyyy'), ('aaaa', 'yyyy'), ('jj/mm/aa hh:mm', 'dd/MM/yy HH:mm'))
FITS = ('height', 'width', 'box')
#: `font` vide : la police des nouveaux textes
DEFAULTS = {'format': 'yyMMdd', 'font': '', 'fit': 'height', 'size': 5.0, 'width': 30.0}


def valid_format(fmt: str) -> bool:
    """Un format utilisable dans une marque : quelque chose à écrire, sans « | » ni retour à la ligne."""
    return bool(fmt.strip()) and not set(fmt) & set('|\r\n')


def load(settings) -> dict:
    """Les réglages retenus ; ce qui manque ou ne vaut rien : celui de départ."""
    try:
        got = json.loads(str(settings.value(KEY, '') or '{}'))
    except ValueError:
        got = {}
    out = dict(DEFAULTS)
    if not isinstance(got, dict):
        return out
    if isinstance(got.get('format'), str) and valid_format(got['format']):
        out['format'] = got['format'].strip()
    if isinstance(got.get('font'), str):
        out['font'] = got['font']
    if got.get('fit') in FITS:
        out['fit'] = got['fit']
    for k in ('size', 'width'):
        v = got.get(k)
        if isinstance(v, (int, float)) and 0.05 <= v <= 2000.0:
            out[k] = float(v)
    return out


def save(settings, values: dict) -> None:
    settings.setValue(KEY, json.dumps({k: values.get(k, v) for k, v in DEFAULTS.items()}, ensure_ascii=False))


def sample(fmt: str, now: datetime.datetime | None = None) -> str:
    """Ce que donne le format aujourd'hui."""
    return V.format_datetime(fmt, now or datetime.datetime.now())


def build(values: dict, font: str, at=(0.0, 0.0), tool: int = 0, now: datetime.datetime | None = None) -> Text:
    """Le texte de la date, centré sur `at` ; `font` : la police quand les réglages n'en nomment pas. Largeur imposée ou
    boîte : la taille suit le texte, refaite à chaque date (`text.fit_size`)."""
    t = Text(font=values['font'] or font, size=float(values['size']), tool=tool)
    t.extra['template'] = f'|Date {values["format"].strip()}|'
    t.text = V.render(t.extra['template'], {}, now)
    if values['fit'] != 'height':
        t.extra['fit'] = {'width': float(values['width']), 'mode': 'size'}
        if values['fit'] == 'box':
            t.extra['fit']['height'] = float(values['size'])
    t.outline = TX.outline_for(t)
    b = t.bbox()
    t.matrix = Affine.translation(at[0] - (b[0] + b[2]) / 2.0, at[1] - (b[1] + b[3]) / 2.0)
    t.outline = TX.outline_for(t)
    return t


class DateDialog(QDialog):
    """Format, police et taille de la date automatique. « Poser » les retient et pose la date (`place`)."""

    def __init__(self, parent, values: dict, font: str):
        super().__init__(parent)
        from .dialogs import FontBox
        self.setWindowTitle(tr('Date auto'))
        self.place = False
        self.new_font = font
        form = QFormLayout(self)
        head = QLabel(tr('La date du jour, remise à jour au calcul des parcours et à l’écriture du programme : une '
                         'plaque préparée lundi et gravée mercredi porte la date de mercredi.'))
        head.setWordWrap(True)
        form.addRow(head)
        now = datetime.datetime.now()
        self.format = QComboBox(self)
        for name, fmt in FORMATS:
            self.format.addItem(f'{name}   ({sample(fmt, now)})', fmt)
        self.format.addItem(tr('Autre format…'), '')
        i = self.format.findData(values['format'])
        self.format.setCurrentIndex(i if i >= 0 else self.format.count() - 1)
        form.addRow(tr('Format'), self.format)
        self.free = QLineEdit(values['format'], self)
        self.free.setToolTip(tr('Jour : d, dd, ddd, dddd ; mois : M, MM, MMM, MMMM ; année : yy, yyyy ; heure : HH, '
                                'mm, ss. Le reste est écrit tel quel.'))
        form.addRow(tr('Autre format'), self.free)
        self.same_font = QCheckBox(tr('Celle des nouveaux textes ({0})').format(font), self)
        self.same_font.setChecked(not values['font'])
        form.addRow(tr('Police'), self.same_font)
        self.font_box = FontBox(self)
        self.font_box.setEditText(values['font'] or font)
        form.addRow('', self.font_box)
        self.fit = QComboBox(self)
        for k, label in zip(FITS, (tr('Hauteur imposée'), tr('Largeur imposée'), tr('Dans une boîte'))):
            self.fit.addItem(label, k)
        self.fit.setCurrentIndex(self.fit.findData(values['fit']))
        form.addRow(tr('Ajustement'), self.fit)
        self.size = self._spin(values['size'])
        self.width_mm = self._spin(values['width'])
        form.addRow(tr('Hauteur'), self.size)
        form.addRow(tr('Largeur'), self.width_mm)
        self.note = QLabel(self)
        self.note.setWordWrap(True)
        form.addRow(self.note)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=self)
        self.ok = box.button(QDialogButtonBox.StandardButton.Ok)
        self.put = box.addButton(tr('Poser la date'), QDialogButtonBox.ButtonRole.ActionRole)
        self.put.setToolTip(tr('Retient ces réglages et pose la date dans le dessin'))
        self.put.clicked.connect(lambda _=False: self._place())
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self.format.currentIndexChanged.connect(lambda _i: self._refresh())
        self.fit.currentIndexChanged.connect(lambda _i: self._refresh())
        self.free.textChanged.connect(lambda _t: self._refresh())
        self.same_font.toggled.connect(lambda _on: self._refresh())
        self.font_box.currentTextChanged.connect(lambda _t: self._refresh())
        self.size.valueChanged.connect(lambda _v: self._refresh())
        self.width_mm.valueChanged.connect(lambda _v: self._refresh())
        self._refresh()

    def _spin(self, value: float) -> QDoubleSpinBox:
        w = QDoubleSpinBox(self)
        w.setRange(0.05, 2000.0)
        w.setDecimals(3)
        w.setSuffix(' mm')
        w.setValue(float(value))
        return w

    def _place(self) -> None:
        self.place = True
        self.accept()

    def values(self) -> dict:
        return {'format': (self.format.currentData() or self.free.text()).strip(),
                'font': '' if self.same_font.isChecked() else self.font_box.currentText().strip(),
                'fit': self.fit.currentData(), 'size': self.size.value(), 'width': self.width_mm.value()}

    def _refresh(self) -> None:
        v = self.values()
        self.free.setEnabled(not self.format.currentData())
        self.font_box.setEnabled(not self.same_font.isChecked())
        self.size.setEnabled(v['fit'] != 'width')
        self.width_mm.setEnabled(v['fit'] != 'height')
        good = valid_format(v['format'])
        self.ok.setEnabled(good)
        self.put.setEnabled(good)
        if not good:
            self.note.setText(tr('Écrire un format, sans « | ».'))
            return
        try:
            b = build(v, self.new_font).bbox()
        except Exception:                                # noqa: BLE001 — police illisible : la date sans ses mesures
            self.note.setText(tr('Aujourd’hui : {0}').format(sample(v['format'])))
            return
        self.note.setText(tr('Aujourd’hui : {0} — {1} × {2} mm').format(
            sample(v['format']), f'{b[2] - b[0]:.2f}', f'{b[3] - b[1]:.2f}'))
