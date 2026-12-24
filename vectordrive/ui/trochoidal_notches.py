"""Le tableau des crans d'agressivité de l'usinage trochoïdal, par matière : pour chaque matière et chaque cran
(Prudent, Courant, Poussé), l'avance par boucle (ae, % du diamètre) et la profondeur par passe (ap, % de la longueur
utile de l'outil). Ouvert par « Tableau… » dans le formulaire ; gardé dans les réglages (`cam.trochoidal.save_table`).
Une opération déjà enregistrée garde les valeurs qu'elle a prises."""
from __future__ import annotations

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..cam import trochoidal as T
from ..i18n import tr

#: les colonnes : (clé de `T.PUSH`, rang du cran, bornes et décimales de la saisie, en %)
COLUMNS = tuple((key, k) for k in range(len(T.NOTCHES)) for key in ('pct', 'down'))
LIMITS = {'pct': (*T.TABLE_LIMITS['pct'], 2), 'down': tuple(100 * v for v in T.TABLE_LIMITS['down']) + (1,)}
#: nom d'une matière ajoutée : au plus tant de caractères
LONGEST = 60


def label(name: str) -> str:
    """La matière `name` du tableau, telle qu'on la montre."""
    if not name:
        return tr('Autre matière')
    return tr(name) if name in T.MATERIALS else name


def _shown(key: str, v: float) -> float:
    return round(v if key == 'pct' else 100 * v, 3)


class _Percent(QStyledItemDelegate):
    """La saisie d'une case : un nombre borné, en %."""

    def displayText(self, value, locale) -> str:         # noqa: N802 — API Qt
        text = f'{float(value):.2f}'.rstrip('0').rstrip('.')
        return text.replace('.', QLocale().decimalPoint()) + ' %'

    def createEditor(self, parent, option, index):       # noqa: N802 — API Qt
        lo, hi, dec = LIMITS[COLUMNS[index.column() - 1][0]]
        w = QDoubleSpinBox(parent)
        w.setDecimals(dec)
        w.setRange(lo, hi)
        w.setSuffix(' %')
        return w

    def setEditorData(self, editor, index) -> None:      # noqa: N802 — API Qt
        editor.setValue(float(index.data(Qt.ItemDataRole.EditRole)))
        editor.selectAll()

    def setModelData(self, editor, model, index) -> None:    # noqa: N802 — API Qt
        editor.interpretText()
        model.setData(index, editor.value(), Qt.ItemDataRole.EditRole)


class NotchTable(QDialog):
    """La fenêtre du tableau ; `row` : la matière à montrer d'abord. Rien n'est gardé avant OK."""

    def __init__(self, parent, settings, row: str = ''):
        super().__init__(parent)
        from .fit import release
        release(self)                                    # fermée : détruite, pas gardée par son parent
        self.setWindowTitle(tr('Trochoïdal : crans d’agressivité par matière'))
        self.setSizeGripEnabled(True)
        self.settings = settings
        self.table = T.load_table(settings)
        lay = QVBoxLayout(self)
        lay.addWidget(self._text(tr(
            'Pour chaque matière : l’avance par boucle (ae, en % du diamètre de l’outil) et la profondeur par passe '
            '(ap, en % de sa longueur utile) aux trois crans. Entre deux crans, le curseur prend une valeur '
            'intermédiaire.')))
        lay.addWidget(self._text(tr(
            'Toutes les matières partent des mêmes valeurs : ce ne sont pas des valeurs de coupe. Mettez-y celles de '
            'vos essais ou du fabricant de l’outil. En gras : ce que vous avez changé.')))
        self.grid = QTableWidget(0, 1 + len(COLUMNS))
        self.grid.setHorizontalHeaderLabels([tr('Matière')] + [
            tr(T.NOTCHES[k][1]) + '\n' + (tr('ae (% du Ø)') if key == 'pct' else tr('ap (% utile)'))
            for key, k in COLUMNS])
        self.grid.verticalHeader().hide()
        self.grid.setItemDelegate(_Percent(self.grid))
        self.grid.setItemDelegateForColumn(0, QStyledItemDelegate(self.grid))
        self.grid.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.grid.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.grid.itemChanged.connect(lambda it: self._edited(it))
        self.grid.currentCellChanged.connect(lambda *_a: self._sync())
        lay.addWidget(self.grid, 1)
        self.note = self._text('')
        lay.addWidget(self.note)
        line = QHBoxLayout()
        self.buttons = {}
        for key, text, tip, slot in (
                ('add', tr('Ajouter une matière…'), tr('Une ligne de plus, avec les valeurs d’origine. Son nom est '
                                                       'cherché dans la matière du dessin'), lambda: self.ask_name()),
                ('remove', tr('Retirer'), tr('Retirer la matière choisie (seulement une matière que vous avez '
                                             'ajoutée)'), lambda: self.remove_row()),
                ('reset', tr('Valeurs d’origine de la ligne'), tr('La matière choisie reprend les valeurs d’origine'),
                 lambda: self.reset_row()),
                ('reset_all', tr('Tout remettre'), tr('Toutes les matières reprennent les valeurs d’origine ; celles '
                                                      'que vous avez ajoutées restent dans le tableau'),
                 lambda: self.reset_all())):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, f=slot: f())
            line.addWidget(b)
            self.buttons[key] = b
        line.addStretch(1)
        lay.addLayout(line)
        lay.addWidget(self._text(tr('Les opérations déjà enregistrées ne changent pas : leur formulaire propose de '
                                    'reprendre le tableau.')))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._rows(row)
        self.resize(820, 620)
        area = self.screen().availableGeometry() if self.screen() is not None else None
        if area is not None:
            self.resize(min(820, area.width() - 40), min(620, area.height() - 60))

    @staticmethod
    def _text(text: str) -> QLabel:
        w = QLabel(text)
        w.setWordWrap(True)
        return w

    # --- lignes
    def names(self) -> list:
        """Les matières, dans l'ordre des lignes."""
        return list(self.table)

    def current(self) -> str | None:
        r = self.grid.currentRow()
        return self.names()[r] if 0 <= r < len(self.table) else None

    def _rows(self, name: str | None = None) -> None:
        """Les lignes refaites, `name` choisie."""
        self.grid.blockSignals(True)
        self.grid.setRowCount(len(self.table))
        for r, n in enumerate(self.table):
            it = QTableWidgetItem(label(n))
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            if not n:
                it.setToolTip(tr('Servie quand le dessin ne dit pas sa matière, ou une matière absente du tableau'))
            self.grid.setItem(r, 0, it)
            for c, (key, k) in enumerate(COLUMNS, 1):
                self.grid.setItem(r, c, QTableWidgetItem())
            self._show(r)
        self.grid.blockSignals(False)
        at = self.names().index(name) if name in self.table else 0
        self.grid.setCurrentCell(at, 1)
        self._sync()

    def _show(self, r: int) -> None:
        row = self.table[self.names()[r]]
        for c, (key, k) in enumerate(COLUMNS, 1):
            it = self.grid.item(r, c)
            it.setData(Qt.ItemDataRole.EditRole, _shown(key, row[key][k]))
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            f = it.font()
            f.setBold(abs(row[key][k] - T.PUSH[key][k]) > 1e-9)
            it.setFont(f)

    def _edited(self, it) -> None:
        if it.column() < 1:
            return
        key, k = COLUMNS[it.column() - 1]
        try:
            v = float(it.data(Qt.ItemDataRole.EditRole))
        except (TypeError, ValueError):                  # pas un nombre : la valeur d'avant remise
            v = float('nan')
        self.set_value(self.names()[it.row()], key, k, v if key == 'pct' else v / 100)

    def set_value(self, name: str, key: str, k: int, v: float) -> None:
        """Une case : bornée ; pas un nombre : inchangée."""
        row = self.table[name]
        new = list(row[key])
        new[k] = v
        self.table[name] = T.clean_row({**row, key: new}, row)
        self.grid.blockSignals(True)
        self._show(self.names().index(name))
        self.grid.blockSignals(False)
        self._sync()

    def _sync(self) -> None:
        name = self.current()
        row = self.table.get(name) if name is not None else None
        self.buttons['remove'].setEnabled(bool(name) and name not in T.MATERIALS)
        self.buttons['reset'].setEnabled(row is not None and row != T.plain_row())
        self.buttons['reset_all'].setEnabled(any(v != T.plain_row() for v in self.table.values()))
        odd = [label(n) for n, v in self.table.items()
               if any(a > b + 1e-9 for vals in v.values() for a, b in zip(vals, vals[1:]))]
        self.note.setText(tr('Un cran plus prudent y prend plus de matière que le suivant : {0}').format(', '.join(odd))
                          if odd else '')
        self.note.setVisible(bool(odd))

    # --- boutons
    def ask_name(self) -> None:
        name, ok = QInputDialog.getText(self, tr('Ajouter une matière'), tr('Nom de la matière'))
        if ok:
            self.add_row(name)

    def add_row(self, name: str) -> bool:
        """Une matière de plus ; déjà là : sa ligne est montrée."""
        name = ' '.join(str(name or '').split())[:LONGEST].strip()
        if not name:
            return False
        same = next((n for n in self.table if n and T.folded(name) in (T.folded(n), T.folded(label(n)))), None)
        if same is not None:
            self._rows(same)
            return False
        self.table = T.ordered_table({**self.table, name: T.plain_row()})
        self._rows(name)
        return True

    def remove_row(self) -> None:
        name = self.current()
        if name and name not in T.MATERIALS:
            del self.table[name]
            self._rows()

    def reset_row(self) -> None:
        name = self.current()
        if name is not None:
            self.table[name] = T.plain_row()
            self._rows(name)

    def reset_all(self) -> None:
        name = self.current()
        self.table = {n: T.plain_row() for n in self.table}
        self._rows(name)

    def accept(self) -> None:
        T.save_table(self.settings, self.table)
        super().accept()
