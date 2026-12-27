"""Fenêtre principale : classes et fonctions d'aide de `ui/main_window.py` dont se servent aussi les modules
de `mainwin` (texte inchangé ; `main_window` les importe d'ici, mêmes objets)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout, QLabel, QLineEdit, QWidget, QDialog, QDialogButtonBox

from ...core.document import Plate, Text
from ...i18n import tr


class ReferenceGrid(QWidget):
    """Les 9 points de référence d'un cadre : on clique le point dont X et Y donnent la position, et autour duquel
    se font largeur, hauteur, rotation et échelle."""

    #: (fraction de la largeur, fraction de la hauteur), de haut en bas, y vers le haut comme le dessin
    POINTS = (((0.0, 1.0), 'Haut gauche'), ((0.5, 1.0), 'Haut centre'), ((1.0, 1.0), 'Haut droite'),
              ((0.0, 0.5), 'Milieu gauche'), ((0.5, 0.5), 'Centre'), ((1.0, 0.5), 'Milieu droite'),
              ((0.0, 0.0), 'Bas gauche'), ((0.5, 0.0), 'Bas centre'), ((1.0, 0.0), 'Bas droite'))
    #: touche du pavé numérique (avec Ctrl) de chaque point, dans l'ordre de POINTS : disposées comme le pavé
    KEYS = (7, 8, 9, 4, 5, 6, 1, 2, 3)
    SIZE = 15

    @classmethod
    def point_of_key(cls, digit: int):
        """Le point de référence de la touche `digit` du pavé numérique (None : pas une touche de 1 à 9)."""
        return cls.POINTS[cls.KEYS.index(digit)][0] if digit in cls.KEYS else None

    def __init__(self, changed, parent=None):
        from PySide6.QtWidgets import QButtonGroup, QGridLayout, QToolButton
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(1, 1, 1, 1)
        grid.setSpacing(5)                                          # le cadre, tracé derrière, se voit entre les cases
        self.buttons = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for i, (pt, label) in enumerate(self.POINTS):
            b = QToolButton()
            b.setCheckable(True)
            b.setFixedSize(self.SIZE, self.SIZE)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)                # le clavier reste dans le plan de travail
            b.setToolTip(tr('{0} (Ctrl + {1} du pavé numérique)').format(tr(label), self.KEYS[i]))
            b.setAccessibleName(tr(label))
            b.setStyleSheet('QToolButton{border:2px solid #495057;border-radius:3px;background:#ffffff;}'
                            'QToolButton:hover{border-color:#1971c2;background:#d0ebff;}'
                            'QToolButton:checked{border:2px solid #0b4f8a;background:#1971c2;}'
                            'QToolButton:disabled{border-color:#adb5bd;background:#f1f3f5;}')
            b.clicked.connect(lambda _=False, p=pt: changed(p))
            self._group.addButton(b)
            grid.addWidget(b, i // 3, i % 3)
            self.buttons[pt] = b
        grid.setColumnStretch(3, 1)
        self.set_point((0.5, 0.5))

    def paintEvent(self, ev) -> None:                              # noqa: N802 — API Qt
        """Le cadre de la sélection, tracé derrière les neuf cases : on lit d'un coup d'œil que c'est lui."""
        from PySide6.QtGui import QColor, QPainter, QPen
        a, b = self.buttons[(0.0, 1.0)].geometry().center(), self.buttons[(1.0, 0.0)].geometry().center()
        p = QPainter(self)
        p.setPen(QPen(QColor('#495057' if self.isEnabled() else '#adb5bd'), 2))
        p.drawRect(a.x(), a.y(), b.x() - a.x(), b.y() - a.y())
        p.end()

    def point(self) -> tuple[float, float]:
        return next((p for p, b in self.buttons.items() if b.isChecked()), (0.5, 0.5))

    def set_point(self, pt) -> None:
        self.buttons.get(tuple(pt), self.buttons[(0.5, 0.5)]).setChecked(True)


class DimSpinBox(QDoubleSpinBox):
    """Largeur et hauteur du panneau Dimensions (F2) : une cote en mm, ou un pourcentage de la cote affichée —
    « 120% » agrandit, « 80% » réduit, « +20% » et « -20% » ajoutent ou retirent."""

    @staticmethod
    def percent(text: str):
        """Le facteur d'un pourcentage écrit (« 120% » : 1,2 ; « +20 % » : 1,2 ; « -20% » : 0,8) ; None : pas un
        pourcentage valable."""
        import math
        t = str(text).replace('mm', '').replace(' ', '').replace(' ', '').replace(',', '.')
        if not t.endswith('%') or len(t) < 2:
            return None
        t = t[:-1]
        try:
            v = float(t)
        except ValueError:
            return None
        k = 1 + v / 100 if t[0] in '+-' else v / 100
        return k if math.isfinite(k) and k > 0 else None

    def validate(self, text, pos):                              # noqa: D401 — API Qt
        from PySide6.QtGui import QValidator
        if '%' in text:
            ok = self.percent(text) is not None
            return QValidator.State.Acceptable if ok else QValidator.State.Intermediate, text, pos
        return super().validate(text, pos)

    def valueFromText(self, text):                              # noqa: N802 — API Qt
        k = self.percent(text) if '%' in text else None
        if k is not None:
            return self.value() * k
        return super().valueFromText(text)


class PlateDialog(QDialog):
    """Plaque : dimensions, coins, épaisseur, matière ; plaques enregistrées
    (réglages de l'utilisateur) ; ajustement au dessin avec une marge."""

    def __init__(self, plate: Plate | None, parent=None, *, settings=None, drawing_bbox=None, part_note=None):
        super().__init__(parent)
        from ..fit import no_hscroll
        no_hscroll(self)                                 # pas de défilement horizontal à l'ouverture
        self.setWindowTitle(tr('Plaque'))
        self.settings = settings
        self.drawing_bbox = drawing_bbox
        p = plate or Plate()
        self.visible = p.visible
        form = QFormLayout(self)
        from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton
        row = QHBoxLayout()
        self.presets = QComboBox()
        self.presets.setMinimumWidth(180)
        self._load_presets()
        self.presets.activated.connect(self._apply_preset)
        save = QPushButton(tr('Enregistrer'))
        save.clicked.connect(self._save_preset)
        rem = QPushButton(tr('Supprimer'))
        rem.clicked.connect(self._remove_preset)
        row.addWidget(self.presets, 1)
        row.addWidget(save)
        row.addWidget(rem)
        form.addRow(tr('Plaques enregistrées'), row)
        self.w = self._spin(p.width)
        self.h = self._spin(p.height)
        self.r = self._spin(p.corner_radius)
        self.t = self._spin(p.thickness or 0.0)
        self.x = self._spin(p.x, neg=True)
        self.y = self._spin(p.y, neg=True)
        self.mat = QLineEdit(p.material)
        self.old = p
        mg = list(p.margins or [0.0] * 4) + [0.0] * 4
        self.margins = [self._spin(float(v)) for v in mg[:4]]
        form.addRow(tr('Largeur'), self.w)
        form.addRow(tr('Hauteur'), self.h)
        form.addRow(tr('Rayon des coins'), self.r)
        form.addRow(tr('Épaisseur'), self.t)
        form.addRow(tr('Origine X'), self.x)
        form.addRow(tr('Origine Y'), self.y)
        form.addRow(tr('Matière'), self.mat)
        mrow = QHBoxLayout()
        for lab, sp in zip((tr('G'), tr('D'), tr('B'), tr('H')), self.margins):
            mrow.addWidget(QLabel(lab))
            mrow.addWidget(sp)
        form.addRow(tr('Marges (gauche, droite, bas, haut)'), mrow)
        from PySide6.QtWidgets import QCheckBox
        from PySide6.QtWidgets import QComboBox as _QCB
        self.zero = _QCB()
        for k, lab in Plate.ZEROS:
            self.zero.addItem(tr(lab), k)
        form.addRow(tr('Point zéro (origine des coordonnées)'), self.zero)
        self.adjust = QCheckBox(tr('Ajuster la composition à la nouvelle taille'))
        self.keep_ratio = QCheckBox(tr('Conserver les proportions'))
        self.keep_ratio.setChecked(True)
        self.adjust.setEnabled(plate is not None and bool(drawing_bbox))
        form.addRow(self.adjust)
        form.addRow(self.keep_ratio)
        self.part_note = None
        if part_note:                                    # pièce 3D : ce que l'ajustement fait au dessin posé dessus
            self.part_note = QLabel('⚠ ' + part_note)
            self.part_note.setWordWrap(True)
            self.part_note.setVisible(False)
            self.adjust.toggled.connect(self.part_note.setVisible)
            form.addRow(self.part_note)
        fit_row = QHBoxLayout()
        self.margin = self._spin(5.0)
        fit = QPushButton(tr('Ajuster au dessin'))
        fit.setEnabled(bool(drawing_bbox))
        fit.clicked.connect(self.fit_drawing)
        fit_row.addWidget(QLabel(tr('Marge')))
        fit_row.addWidget(self.margin)
        fit_row.addWidget(fit)
        form.addRow(fit_row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    @staticmethod
    def _spin(v, neg=False):
        s = QDoubleSpinBox()
        s.setDecimals(3)
        s.setRange(-1e5 if neg else 0, 1e5)
        s.setSuffix(' mm')
        s.setValue(v)
        return s

    def plate(self) -> Plate:
        return Plate(self.w.value(), self.h.value(), self.r.value(), self.mat.text(),
                     self.x.value(), self.y.value(), self.visible, self.t.value(),
                     [sp.value() for sp in self.margins])

    def adjust_matrix(self):
        """Ajuster la composition (TypeEdit) : la transformation qui porte
        l'ancienne plaque sur la nouvelle (proportions gardées au besoin,
        centrée), ou None."""
        from ...core.geom import Affine
        if not self.adjust.isChecked() or self.old is None or self.old.width <= 0 or self.old.height <= 0:
            return None
        new = self.plate()
        if new.width <= 0 or new.height <= 0:            # une cote à 0 écrasait tout le dessin en un point (26/12)
            return None
        sx, sy = new.width / self.old.width, new.height / self.old.height
        if self.keep_ratio.isChecked():
            sx = sy = min(sx, sy)
        ocx, ocy = self.old.x + self.old.width / 2, self.old.y + self.old.height / 2
        ncx, ncy = new.x + new.width / 2, new.y + new.height / 2
        if abs(sx - 1) < 1e-12 and abs(sy - 1) < 1e-12 and abs(ncx - ocx) < 1e-12 and abs(ncy - ocy) < 1e-12:
            return None
        return Affine.translation(ncx, ncy) @ Affine(sx, 0, 0, sy, 0, 0) @ Affine.translation(-ocx, -ocy)

    def fit_drawing(self) -> None:
        """Plaque autour du dessin, à la marge indiquée."""
        if not self.drawing_bbox:
            return
        x0, y0, x1, y1 = self.drawing_bbox
        m = self.margin.value()
        self.x.setValue(x0 - m)
        self.y.setValue(y0 - m)
        self.w.setValue(x1 - x0 + 2 * m)
        self.h.setValue(y1 - y0 + 2 * m)

    # --- plaques enregistrées (réglages) ---------------------------------------
    def _presets(self) -> list[dict]:
        import json
        if self.settings is None:
            return []
        try:
            v = json.loads(self.settings.value('plaques/liste', '[]') or '[]')
            return [p for p in v if isinstance(p, dict) and p.get('nom')]
        except ValueError:
            return []

    def _store(self, lst) -> None:
        import json
        if self.settings is not None:
            self.settings.setValue('plaques/liste', json.dumps(lst, ensure_ascii=False))

    def _load_presets(self) -> None:
        self.presets.clear()
        self.presets.addItem(tr('—'), None)
        for p in self._presets():
            self.presets.addItem(p['nom'], p)

    def _apply_preset(self, i: int) -> None:
        p = self.presets.itemData(i)
        if not p:
            return
        self.w.setValue(float(p.get('largeur', self.w.value())))
        self.h.setValue(float(p.get('hauteur', self.h.value())))
        self.r.setValue(float(p.get('rayon', 0.0)))
        self.t.setValue(float(p.get('epaisseur', 0.0)))
        self.mat.setText(p.get('matiere', ''))

    def save_preset(self, name: str) -> None:
        lst = [p for p in self._presets() if p['nom'] != name]
        lst.append({'nom': name, 'largeur': self.w.value(), 'hauteur': self.h.value(), 'rayon': self.r.value(),
                    'epaisseur': self.t.value(), 'matiere': self.mat.text()})
        lst.sort(key=lambda p: p['nom'].lower())
        self._store(lst)
        self._load_presets()
        self.presets.setCurrentIndex(max(0, self.presets.findText(name)))

    def _save_preset(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        default = f'{self.w.value():g} × {self.h.value():g}' + (f' {self.mat.text()}' if self.mat.text() else '')
        name, ok = QInputDialog.getText(self, tr('Plaques enregistrées'), tr('Nom'), text=default)
        if ok and name.strip():
            self.save_preset(name.strip())

    def _remove_preset(self) -> None:
        p = self.presets.currentData()
        if p:
            self._store([q for q in self._presets() if q['nom'] != p['nom']])
            self._load_presets()


class _LogoSignals(QObject):
    """Relais entre le fil qui copie les logos d'un partage dans « Logos BAT » et l'interface (round 1164)."""
    done = Signal(object)


def io_colors_keep() -> bool:
    """Couleurs des fichiers lus (et des SVG collés) gardées (F10 › Fichiers) ?"""
    from ...io import colors
    return bool(colors.KEEP)


class _ShowWatch(QObject):
    """Le temps d'une commande : une fenêtre, une question ou un menu s'est-il
    montré ? (une commande qui ouvre une fenêtre n'est pas muette, même
    annulée)"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.shown = False

    def eventFilter(self, obj, ev):                       # noqa: N802 (API Qt)
        if not self.shown and ev.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow() \
                and type(obj).__name__ != 'QTipLabel':
            self.shown = True
        return False


def _align_box(it):
    """L'englobant qui sert à aligner. Une variable s'aligne sur sa ligne de base : son contenu change d'une ligne à
    l'autre, et ses jambages ne doivent pas la décaler. Texte tourné ou sur plusieurs lignes : son englobant."""
    from ...core.variables import uses_variables
    bb = it.bbox()
    if bb and isinstance(it, Text) and uses_variables([it]) and '\n' not in it.text:
        m = it.matrix
        if abs(m.b) < 1e-9 and abs(m.c) < 1e-9 and m.d > 0:
            y = m.apply((0.0, 0.0))[1]
            return (bb[0], y, bb[2], y + it.size * m.d)
    return bb
