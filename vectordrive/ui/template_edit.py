"""Modifier et dupliquer un modèle d'usinage (demande du 14/12 : « Parcours_modele : click droit modifier,
dupliquer »).

Clic droit sur un modèle, dans la colonne « FAO : parcours » (`cam_palette`) comme dans le panneau « Modèles FAO »
(`templates_panel`) :

- **Modifier…** : un modèle d'une seule opération (un modèle de parcours) s'ouvre dans le formulaire de son parcours,
  rempli de ses réglages et de son outil, sans rien ajouter au dessin ; OK le réécrit (même nom, même dossier, même
  place). Un modèle de plusieurs opérations (un process, une gamme) s'ouvre dans la fenêtre « Modifier le modèle » :
  sa description et ses opérations, chacune modifiable dans son formulaire (double clic), montée, descendue ou
  retirée ; OK l'enregistre. Annuler : rien d'écrit.
- Un modèle d'un plugin est en lecture seule : « Modifier une copie… » ouvre une copie, enregistrée parmi vos modèles
  à l'OK seulement.
- **Dupliquer** : la copie « … (copie) » à côté de l'original (`templates.duplicate`).

Le formulaire propose les outils du modèle, puis ceux du dessin (des copies : le dessin n'est jamais changé) et Mes
outils ; l'outil choisi est écrit dans le modèle, ceux que plus aucune opération n'emploie en sont retirés
(`templates.with_operation`)."""
from __future__ import annotations

import copy
import inspect

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from ..i18n import tr

#: champs d'une opération sans objet dans un modèle (les objets d'un dessin) : pas montrés au formulaire
HIDDEN_MORE = ('items', 'faces3d', 'contours3d')


def _tpl():
    from ..cam import templates as TPL
    return TPL


def copy_label(name: str) -> str:
    """« Gravure laiton (copie) » : le libellé de la copie du modèle `name` (celui d'un plugin : son nom entier)."""
    TPL = _tpl()
    found = TPL.all_templates().get(name)
    if found is not None and found[0] == 'utilisateur':
        label = TPL.label_of(found[1])
    else:
        label = str(name).replace(' / ', ' - ')
    return tr('{0} (copie)').format(label)


def _say(win, text: str) -> None:
    bar = getattr(win, 'statusBar', None)
    if callable(bar):
        bar().showMessage(text, 8000)


def _failed(win, ex, exec_dialog: bool) -> None:
    text = tr('Le modèle n’a pas pu être enregistré : {0}').format(ex)
    _say(win, text)
    if exec_dialog:
        QMessageBox.warning(win, tr('Modèles d\'usinage'), text)


def duplicate_template(win, name: str, exec_dialog: bool = True) -> str | None:
    """Copie du modèle `name` à côté de lui (`templates.duplicate`) ; la palette (et le panneau des modèles) refaite.
    Rend le nom de la copie (None : modèle inconnu, ou écriture impossible, dite)."""
    TPL = _tpl()
    try:
        new = TPL.duplicate(name, copy_label(name))
    except OSError as ex:
        _failed(win, ex, exec_dialog)
        return None
    if new:
        win.cam_panel._templates_changed()
        _say(win, tr('Modèle « {0} » dupliqué : « {1} »').format(name, new))
    return new


def _tools_of(tpl: dict) -> list:
    from ..cam import model
    return [model.CamTool.from_dict(copy.deepcopy(d)) for d in tpl.get('tools') or [] if isinstance(d, dict)]


def op_form(win, tpl: dict, index: int = 0, title: str = ''):
    """Le formulaire (non montré) de l'opération `index` du modèle `tpl` : (formulaire, opération, outils proposés).
    Outils : ceux du modèle, puis des copies de ceux du dessin (mêmes identifiants, absents du modèle) ; Mes outils
    comme d'habitude."""
    from ..cam import model
    from .cam_panel import FieldsDialog
    panel = win.cam_panel
    op = model.Operation.from_dict(copy.deepcopy(tpl['operations'][index]))
    tools = _tools_of(tpl)
    ids = {t.id for t in tools}
    tools += [model.CamTool.from_dict(t.to_dict()) for t in panel.setup().tools if t.id not in ids]
    hidden = tuple(inspect.signature(FieldsDialog.__init__).parameters['hidden'].default) + HIDDEN_MORE
    dlg = FieldsDialog(panel, title or tr('Modifier le modèle « {0} »').format(tpl.get('name', '')), op, panel.doc,
                       tools, hidden=hidden, library=panel.pick_library())
    return dlg, op, tools


def form_result(tpl: dict, index: int, dlg, op, tools) -> dict:
    """Le modèle `tpl` avec l'opération `index` telle que le formulaire `dlg` (validé) la donne. Les couleurs
    (`sources`) du modèle que le dessin ouvert n'a pas — la liste n'offre que les siennes — sont gardées : jamais
    perdues, et jamais une liste vidée (vide : toutes les couleurs) par un OK sans rien toucher."""
    dlg.apply()
    if 'sources' in getattr(dlg, 'widgets', {}):
        shown = {t.index for t in (dlg.doc.tools if dlg.doc is not None else [])}
        old = tpl['operations'][index].get('sources') or []
        kept = [i for i in old if i not in shown]
        if kept:
            op.sources = sorted(set(op.sources or []) | set(kept))
    return _tpl().with_operation(tpl, index, op, list(tools) + list(dlg.new_tools))


def with_values(tpl: dict, index: int, values: dict, tools=()) -> dict:
    """Le modèle `tpl` avec les champs `values` sur son opération `index` (sans formulaire : essais, scripts) ; un
    `tool_id` est cherché dans les outils du modèle, puis dans `tools`."""
    from ..cam import model
    op = model.Operation.from_dict(copy.deepcopy(tpl['operations'][index]))
    for k, v in (values or {}).items():
        setattr(op, k, v)
    return _tpl().with_operation(tpl, index, op, _tools_of(tpl) + list(tools))


#: modèle repris de TypeEdit qu'un nouvel import referait (`templates.reimport_erases`) : en modifier une copie, ou
#: lui-même (prévenu)
IMPORT_COPY, IMPORT_SELF = 'copie', 'lui'


def reimport_text(name: str) -> str:
    return tr('« {0} » vient de TypeEdit : un nouvel import des modèles de TypeEdit le refera, et vos modifications '
              'seront perdues. Une copie (Dupliquer) reste, elle.').format(name)


def ask_imported(win, name: str) -> str | None:
    """Modifier un modèle repris de TypeEdit : « Modifier une copie » (d'office), « Modifier quand même », ou Annuler
    (None)."""
    box = QMessageBox(win)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr('Modèle repris de TypeEdit'))
    box.setText(reimport_text(name))
    copy_b = box.addButton(tr('Modifier une copie'), QMessageBox.ButtonRole.AcceptRole)
    self_b = box.addButton(tr('Modifier quand même'), QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(copy_b)
    box.exec()
    return {id(copy_b): IMPORT_COPY, id(self_b): IMPORT_SELF}.get(id(box.clickedButton()))


def edit_template(win, name: str, exec_dialog: bool = True, values: dict | None = None,
                  index: int | None = None, description: str | None = None,
                  on_import: str | None = None) -> str | None:
    """« Modifier… » le modèle `name` (voir le module). `index` : cette opération-là dans son formulaire, même pour un
    modèle de plusieurs opérations. Sans fenêtre (`exec_dialog` faux) : les champs `values` mis sur l'opération
    `index` (la première d'office), la `description` changée. Un modèle d'un plugin : sa copie, enregistrée à la fin.
    Un modèle repris de TypeEdit qu'un nouvel import referait : `on_import` (`IMPORT_COPY`, `IMPORT_SELF`), sinon
    demandé (`ask_imported` ; sans fenêtre : lui-même) ; modifié lui-même, la barre d'état le rappelle.
    Rend le nom du modèle enregistré (None : inconnu, sans opération, annulé ou écriture impossible)."""
    TPL = _tpl()
    found = TPL.all_templates().get(name)
    if found is None:
        return None
    origin, tpl = found
    warn = ''
    if origin != 'utilisateur':                          # en lecture seule : une copie, à vous
        tpl = TPL.copy_of(name, copy_label(name))
    elif TPL.reimport_erases(tpl):                       # un nouvel import de TypeEdit le referait (14/12)
        choice = on_import or (ask_imported(win, name) if exec_dialog else IMPORT_SELF)
        if choice is None:
            return None
        if choice == IMPORT_COPY:
            tpl = TPL.copy_of(name, copy_label(name))
        else:
            warn = reimport_text(name)
            _say(win, warn)
    ops = tpl.get('operations') or []
    if not ops or not all(isinstance(d, dict) for d in ops):
        _say(win, tr('Ce modèle n’a aucune opération à modifier.'))
        return None
    if index is not None and not 0 <= index < len(ops):
        return None
    if not exec_dialog:
        new = with_values(tpl, index or 0, values, win.cam_panel.setup().tools) if values else copy.deepcopy(tpl)
        if description is not None:
            new['description'] = str(description)
    elif len(ops) == 1 or index is not None:
        dlg, op, tools = op_form(win, tpl, index or 0)
        if not dlg.exec():
            return None
        new = form_result(tpl, index or 0, dlg, op, tools)
    else:
        ed = TemplateEditor(win, tpl)
        if not ed.exec():
            return None
        new = ed.template()
    try:
        TPL.save_user(new)
    except OSError as ex:
        _failed(win, ex, exec_dialog)
        return None
    win.cam_panel._templates_changed()
    _say(win, tr('Modèle « {0} » enregistré').format(new['name']) + (' — ' + warn if warn else ''))
    return str(new['name'])


class TemplateEditor(QDialog):
    """« Modifier le modèle » d'un modèle de plusieurs opérations : sa description, ses opérations (double clic : son
    formulaire ; monter, descendre, retirer). Rien n'est écrit avant `template()` (lu à l'OK)."""

    def __init__(self, win, tpl: dict):
        super().__init__(win)
        self.win = win
        self.tpl = copy.deepcopy(tpl)
        self.setWindowTitle(tr('Modifier le modèle « {0} »').format(tpl.get('name', '')))
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.description = QLineEdit(str(tpl.get('description') or ''))
        form.addRow(tr('Description'), self.description)
        lay.addLayout(form)
        self.ops = QListWidget()
        self.ops.itemDoubleClicked.connect(lambda it: self.edit_op(self.ops.row(it)))
        lay.addWidget(self.ops, 1)
        row = QHBoxLayout()
        self.buttons = {}
        for key, text, tip in (('edit', tr('Modifier l’opération…'), tr('Son formulaire (double clic)')),
                               ('up', '↑', tr('Monter')), ('down', '↓', tr('Descendre')),
                               ('remove', tr('Retirer'), tr('Retirer cette opération du modèle'))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self.command(k))
            row.addWidget(b)
            self.buttons[key] = b
        row.addStretch(1)
        lay.addLayout(row)
        self.note = QLabel('')                           # avis : une opération liée sans rien avant elle
        self.note.setWordWrap(True)
        self.note.setStyleSheet('color: #e8590c;')
        self.note.setVisible(False)
        lay.addWidget(self.note)
        bb =QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        from .okcancel import prominent
        prominent(bb)
        lay.addWidget(bb)
        self.ops.currentRowChanged.connect(lambda _r: self._sync())
        self.fill()
        self.resize(560, 380)

    def fill(self, current: int = 0) -> None:
        from .templates_panel import op_label
        self.ops.clear()
        for d in self.tpl.get('operations') or []:
            it = QListWidgetItem(op_label(self.tpl, d))
            it.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            self.ops.addItem(it)
        if self.ops.count():
            self.ops.setCurrentRow(max(0, min(current, self.ops.count() - 1)))
        self._sync()

    def _sync(self) -> None:
        r, n = self.ops.currentRow(), self.ops.count()
        self.buttons['edit'].setEnabled(r >= 0)
        self.buttons['up'].setEnabled(r > 0)
        self.buttons['down'].setEnabled(0 <= r < n - 1)
        self.buttons['remove'].setEnabled(r >= 0 and n > 1)     # jamais un modèle vide
        note = self.link_note()
        self.note.setText(note)
        self.note.setVisible(bool(note))

    def command(self, key: str) -> None:
        r = self.ops.currentRow()
        {'edit': lambda: self.edit_op(r), 'up': lambda: self.move(r, -1), 'down': lambda: self.move(r, 1),
         'remove': lambda: self.remove(r)}[key]()

    def edit_op(self, row: int, exec_dialog: bool = True, values: dict | None = None) -> bool:
        """L'opération `row` dans son formulaire (sans fenêtre : les champs `values`) ; rend vrai si changée."""
        ops = self.tpl.get('operations') or []
        if not 0 <= row < len(ops):
            return False
        if exec_dialog:
            dlg, op, tools = op_form(self.win, self.tpl, row)
            if not dlg.exec():
                return False
            self.tpl = form_result(self.tpl, row, dlg, op, tools)
        else:
            self.tpl = with_values(self.tpl, row, values or {}, self.win.cam_panel.setup().tools)
        self.fill(row)
        return True

    def move(self, row: int, delta: int) -> bool:
        ops = self.tpl.get('operations') or []
        to = row + delta
        if not (0 <= row < len(ops) and 0 <= to < len(ops)):
            return False
        ops[row], ops[to] = ops[to], ops[row]
        self.fill(to)
        return True

    def remove(self, row: int) -> bool:
        ops = self.tpl.get('operations') or []
        if not 0 <= row < len(ops) or len(ops) < 2:
            return False
        self.tpl = _tpl().without_operation(self.tpl, row)   # l'outil qu'elle seule employait : retiré
        self.fill(row)
        return True

    def link_note(self) -> str:
        """L'avis du bas : la première opération liée à la précédente (une reprise montée au-dessus de son ébauche)
        n'a rien avant elle ; '' sinon."""
        ops = self.tpl.get('operations') or []
        if ops and isinstance(ops[0], dict) and ops[0].get('link_previous'):
            from .templates_panel import op_label
            return tr('« {0} » est liée à l’opération précédente, mais aucune ne vient avant elle.').format(
                op_label(self.tpl, ops[0]))
        return ''

    def template(self) -> dict:
        """Le modèle modifié (description comprise)."""
        out = copy.deepcopy(self.tpl)
        out['description'] = self.description.text().strip()
        return out
