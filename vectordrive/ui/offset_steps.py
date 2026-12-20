"""Décaler : plusieurs décalages enchaînés, et les suites gardées comme boutons (demande du 16/12).

`ChainBox` est la partie basse de la fenêtre Décaler : une case, les étapes (fois × distance), et les boutons des suites
gardées, dans cette fenêtre seulement. Le calcul est dans `core.offsetchain`."""
from __future__ import annotations

import json

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMenu, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..core import offsetchain as OC
from ..i18n import tr

KEY = 'decalage/suites'                                  # les boutons (JSON)
KEY_LAST = 'decalage/suite'                              # la dernière suite saisie (JSON)
ROWS_SHOWN = 5                                           # au-delà, les étapes (ou les boutons) défilent
COLUMNS = 2                                              # boutons par rangée
NAME_PX = 190                                            # largeur du nom sur un bouton, coupé (…) au-delà


def _plain(text: str, fn, tip: str = '') -> QPushButton:
    """Un bouton qu'Entrée ne déclenche jamais à la place de OK."""
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setToolTip(tip)
    b.clicked.connect(lambda _=False: fn())
    return b


class ChainBox(QWidget):
    """Les étapes et les suites gardées. `first()` : (fois, distance) du décalage simple, la première étape proposée ;
    `recipe()` : jonction et réunion choisies dans la fenêtre ; `restore(suite)` : les y remettre (Modifier)."""
    toggled = Signal(bool)                               # la case « Enchaîner plusieurs décalages »
    changed = Signal()                                   # les étapes ont changé (OK possible ou non)
    applied = Signal(dict)                               # un bouton de suite cliqué

    def __init__(self, parent, settings, first, recipe, restore):
        super().__init__(parent)
        self.settings, self._first, self._recipe, self._restore = settings, first, recipe, restore
        self.suites = OC.load(self._get(KEY))
        self.editing: int | None = None                  # la suite en cours de modification
        self.rows: list[tuple] = []                      # (fois, distance) : les champs de chaque étape
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        self.check = QCheckBox(tr('Enchaîner plusieurs décalages'))
        self.check.setToolTip(tr('Plusieurs décalages l’un après l’autre, chacun à partir du résultat du précédent : '
                                 '1x+8 puis 1x−5 arrondit les coins et bouche les creux étroits'))
        self.check.toggled.connect(lambda on: self._toggle(on))
        lay.addWidget(self.check)

        self.panel = QFrame()
        box = QVBoxLayout(self.panel)
        box.setContentsMargins(18, 0, 0, 0)
        self.list = QWidget()
        self.grid = QGridLayout(self.list)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(4)
        self.grid.setVerticalSpacing(3)
        self.scroll = self._scroller(self.list)
        box.addWidget(self.scroll)
        line = QHBoxLayout()
        self.b_add = _plain(tr('Ajouter une étape'), lambda: self.add_step())
        self.b_save = _plain('', lambda: self.save_suite(), tr('Un bouton à votre nom, dans cette fenêtre seulement : un '
                                                              'clic applique la suite. Clic droit sur lui : renommer, '
                                                              'modifier, déplacer, supprimer'))
        line.addWidget(self.b_add)
        line.addStretch(1)
        line.addWidget(self.b_save)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        box.addLayout(line)
        self.between = QCheckBox(tr('Garder les contours intermédiaires'))
        self.between.setToolTip(tr('Décoché : seul le contour du dernier décalage est gardé'))
        box.addWidget(self.between)
        self.panel.hide()
        lay.addWidget(self.panel)

        self.mine = QWidget()                            # « Mes suites » : les boutons gardés (caché sans bouton)
        mb = QVBoxLayout(self.mine)
        mb.setContentsMargins(0, 4, 0, 0)
        mb.addWidget(QLabel(tr('Mes suites (clic : appliquer ; clic droit : changer)')))
        self.holder = QWidget()
        self.bgrid = QGridLayout(self.holder)
        self.bgrid.setContentsMargins(0, 0, 0, 0)
        self.bgrid.setSpacing(4)
        self.buttons: list[QPushButton] = []
        self.bscroll = self._scroller(self.holder)
        mb.addWidget(self.bscroll)
        lay.addWidget(self.mine)
        self._labels()
        self._show_suites()

    # --- réglages -------------------------------------------------------------------------------------------------
    def _get(self, key: str) -> str:
        return str(self.settings.value(key, '') or '') if self.settings is not None else ''

    def _set(self, key: str, text: str) -> None:
        if self.settings is not None:
            self.settings.setValue(key, text)

    def _last(self) -> dict:
        try:
            d = json.loads(self._get(KEY_LAST) or '{}')
        except (ValueError, RecursionError):
            return {}
        return d if isinstance(d, dict) else {}

    def remember(self) -> None:
        """La suite saisie revient la prochaine fois que la case est cochée."""
        self._set(KEY_LAST, json.dumps({'etapes': self.steps(), 'intermediaires': self.between.isChecked()}))

    # --- étapes ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _scroller(inside: QWidget) -> QScrollArea:
        a = QScrollArea()
        a.setWidgetResizable(True)
        a.setFrameShape(QFrame.Shape.NoFrame)
        a.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        a.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        a.setWidget(inside)
        return a

    @staticmethod
    def _empty(grid: QGridLayout) -> None:
        while grid.count():
            w = grid.takeAt(0).widget()
            w.setProperty('vd_gone', True)               # détruit au prochain tour : ne reparaît pas d'ici là
            w.hide()
            w.deleteLater()

    @staticmethod
    def _fit(scroll: QScrollArea, inside: QWidget, rows: int) -> None:
        """La hauteur de `rows` rangées, ROWS_SHOWN au plus."""
        for w in inside.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if not w.property('vd_gone'):
                w.show()                                 # (ajouté à une fenêtre montrée, il ne compterait qu'après coup)
        inside.layout().activate()
        h, n = inside.sizeHint().height(), max(1, rows)
        scroll.setFixedHeight(h if n <= ROWS_SHOWN else round(h * ROWS_SHOWN / n))
        bar = scroll.verticalScrollBar().sizeHint().width() if n > ROWS_SHOWN else 0
        scroll.setMinimumWidth(inside.sizeHint().width() + bar)

    def steps(self) -> list:
        """Les étapes saisies, celles à zéro de côté."""
        return OC.clean([(n.value(), d.value()) for n, d in self.rows if abs(d.value()) > 1e-6])

    def set_steps(self, steps, focus: int | None = None) -> None:
        """Les rangées d'étapes refaites ; `focus` : celle dont la distance prend la frappe."""
        self._empty(self.grid)
        self.rows = []
        steps = list(steps) or [(1, 1.0)]
        last = len(steps) - 1
        for c, text in ((0, tr('Fois')), (1, tr('Distance (+ extérieur, − intérieur)'))):
            self.grid.addWidget(QLabel(text), 0, c)
        for i, (times, dist) in enumerate(steps):
            n = QSpinBox()
            n.setRange(1, OC.MAX_TIMES)
            n.setValue(int(times))
            n.setSuffix(' x')
            d = QDoubleSpinBox()
            d.setDecimals(3)
            d.setRange(-OC.MAX_DISTANCE, OC.MAX_DISTANCE)
            d.setValue(float(dist))
            d.setSuffix(' mm')
            d.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            for sb in (n, d):
                sb.valueChanged.connect(lambda _=0: self._labels())
            self.grid.addWidget(n, i + 1, 0)
            self.grid.addWidget(d, i + 1, 1)
            for c, (text, tip, fn, on) in enumerate((
                    ('▲', tr('Monter'), lambda i=i: self.move_step(i, -1), i > 0),
                    ('▼', tr('Descendre'), lambda i=i: self.move_step(i, 1), i < last),
                    ('✕', tr('Retirer'), lambda i=i: self.remove_step(i), last > 0)), 2):
                b = QToolButton()
                b.setText(text)
                b.setToolTip(tip)
                b.setAccessibleName(tip)
                b.setAutoRaise(True)
                b.setEnabled(on)
                b.clicked.connect(lambda _=False, fn=fn: fn())
                self.grid.addWidget(b, i + 1, c)
            self.rows.append((n, d))
        self.grid.setColumnStretch(1, 1)
        self._fit(self.scroll, self.list, len(steps) + 1)
        self.b_add.setEnabled(len(steps) < OC.MAX_STEPS)
        if self.panel.isVisible():
            self._resize()
        if focus is not None:
            d = self.rows[focus][1]
            d.setFocus()
            d.selectAll()
            self.scroll.ensureWidgetVisible(d)
        self._labels()

    def _values(self) -> list:
        return [(n.value(), d.value()) for n, d in self.rows]

    def add_step(self) -> None:
        v = self._values()
        self.set_steps(v + [(1, -v[-1][1] if v and v[-1][1] else 1.0)], focus=len(v))

    def remove_step(self, i: int) -> None:
        v = self._values()
        if len(v) > 1:
            self.set_steps(v[:i] + v[i + 1:], focus=min(i, len(v) - 2))

    def move_step(self, i: int, by: int) -> None:
        v, j = self._values(), i + by
        if 0 <= j < len(v):
            v[i], v[j] = v[j], v[i]
            self.set_steps(v, focus=j)

    def _toggle(self, on: bool) -> None:
        if on and not self.rows:
            last = self._last()
            steps = OC.clean(last.get('etapes'))
            self.between.setChecked(last.get('intermediaires') is True)
            self.set_steps(steps or [self._first()], focus=0)
        elif on:
            self.set_steps(self._values(), focus=0)
        else:
            self.editing = None
        self.panel.setVisible(on)
        self._labels()
        self.toggled.emit(on)
        self._resize()

    def _resize(self) -> None:
        w = self.window()
        if w is not self and w.layout() is not None:
            w.layout().activate()
            h = w.sizeHint()                             # (adjustSize s'arrêterait aux deux tiers de l'écran)
            w.resize(max(w.width(), h.width()), h.height())

    def _labels(self) -> None:
        steps = self.steps()
        self.summary.setText(self._label(steps) if steps else tr('Donnez une distance à une étape au moins.'))
        name = self.suites[self.editing]['nom'] if self.editing is not None else None
        self.b_save.setText(tr('Enregistrer comme bouton…') if name is None else tr('Enregistrer « {0} »').format(
            QFontMetrics(self.b_save.font()).elidedText(name, Qt.TextElideMode.ElideRight, NAME_PX)))
        self.b_save.setEnabled(bool(steps))
        self.changed.emit()

    # --- suites gardées -------------------------------------------------------------------------------------------
    def _show_suites(self) -> None:
        self._empty(self.bgrid)
        self.buttons = []
        joins = {'round': tr('Arrondie'), 'miter': tr('Angle vif'), 'bevel': tr('Chanfreinée')}
        for i, s in enumerate(self.suites):
            b = _plain('', lambda i=i: self.applied.emit(self.suites[i]))
            b.setText(b.fontMetrics().elidedText(s['nom'], Qt.TextElideMode.ElideRight, NAME_PX).replace('&', '&&'))
            b.setToolTip('\n'.join([s['nom'], self._label(s['etapes']), tr('Jonctions') + ' : '
                                    + joins[s['jonction']]]
                                   + ([tr('Garder les contours intermédiaires')] if s['intermediaires'] else [])
                                   + ([] if s['reunir'] else [tr('Décalages qui se croisent : non réunis')])))
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, i=i, b=b: self.suite_menu(i).exec(b.mapToGlobal(pos)))
            self.bgrid.addWidget(b, i // COLUMNS, i % COLUMNS)
            self.buttons.append(b)
        for c in range(COLUMNS):
            self.bgrid.setColumnStretch(c, 1)
        self.mine.setVisible(bool(self.suites))
        if self.suites:
            self._fit(self.bscroll, self.holder, (len(self.suites) + COLUMNS - 1) // COLUMNS)
        self._labels()

    def _write(self) -> None:
        self._set(KEY, OC.dump(self.suites))
        self._show_suites()
        self._resize()

    @staticmethod
    def _label(steps) -> str:
        """« 1x+8 puis 1x−0,5 » : la virgule ou le point des champs de distance (réglages de Windows)."""
        return OC.label(steps, tr('puis'), QLocale().decimalPoint() or '.')

    def _ask_name(self, start: str) -> str | None:
        """Le nom d'un bouton ; le champ s'arrête à la longueur permise (avant : coupé sans le dire)."""
        top = OC.MAX_NAME - 5                            # (place pour « (2) »)
        dlg = QInputDialog(self)
        dlg.setWindowTitle(tr('Mes suites'))
        dlg.setLabelText(tr('Nom ({0} caractères au plus) :').format(top))
        dlg.setTextValue(start[:top])
        edit = dlg.findChild(QLineEdit)
        if edit is not None:
            edit.setMaxLength(top)
        return dlg.textValue() if dlg.exec() else None

    def _free_name(self, name: str, skip: int | None = None) -> str:
        """`name` nettoyé, suivi de (2), (3)… s'il est déjà pris."""
        name = ' '.join(str(name).split())[:OC.MAX_NAME - 5]
        taken = {s['nom'] for k, s in enumerate(self.suites) if k != skip}
        out, n = name, 2
        while out in taken:
            out, n = f'{name} ({n})', n + 1
        return out

    def save_suite(self, name: str | None = None) -> bool:
        """Les étapes affichées, avec la jonction et les cases, gardées comme bouton : un nouveau, nommé, ou celui en
        cours de modification."""
        steps = self.steps()
        if not steps:
            return False
        suite = {'etapes': steps, 'intermediaires': self.between.isChecked(), **self._recipe()}
        if self.editing is not None:
            self.suites[self.editing] = {'nom': self.suites[self.editing]['nom'], **suite}
            self.editing = None
        else:
            name = self._ask_name(self._label(steps)) if name is None else name
            if not name or not name.strip():
                return False
            self.suites.append({'nom': self._free_name(name), **suite})
        self._write()
        return True

    def suite_menu(self, i: int) -> QMenu:
        m = QMenu(self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        m.addAction(tr('Renommer…'), lambda: self.rename_suite(i))
        m.addAction(tr('Modifier'), lambda: self.edit_suite(i))
        m.addSeparator()
        m.addAction(tr('Monter'), lambda: self.move_suite(i, -1)).setEnabled(i > 0)
        m.addAction(tr('Descendre'), lambda: self.move_suite(i, 1)).setEnabled(i < len(self.suites) - 1)
        m.addSeparator()
        m.addAction(tr('Supprimer'), lambda: self.delete_suite(i))
        return m

    def rename_suite(self, i: int, name: str | None = None) -> None:
        name = self._ask_name(self.suites[i]['nom']) if name is None else name
        if name and name.strip():
            self.suites[i]['nom'] = self._free_name(name, i)
            self._write()

    def edit_suite(self, i: int) -> None:
        """Les étapes du bouton dans la liste ; « Enregistrer « nom » » les y remet."""
        s = self.suites[i]
        self._restore(s)
        self.check.setChecked(True)
        self.editing = i
        self.between.setChecked(s['intermediaires'])
        self.set_steps(s['etapes'], focus=0)
        self._resize()

    def move_suite(self, i: int, by: int) -> None:
        j = i + by
        if 0 <= j < len(self.suites):
            self.suites[i], self.suites[j] = self.suites[j], self.suites[i]
            if self.editing in (i, j):
                self.editing = j if self.editing == i else i
            self._write()

    def delete_suite(self, i: int) -> None:
        del self.suites[i]
        if self.editing is not None:
            self.editing = None if self.editing == i else self.editing - (self.editing > i)
        self._write()
