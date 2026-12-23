"""La fenêtre de la gamme de production (`cam.production`) : les lots nommés d'opérations, les étapes du programme
principal dans l'ordre, le dossier ; « Contrôler » et « Écrire » (seuls les fichiers qui changent sont réécrits).

Ouverte par le panneau FAO (menu Réglage › Gamme de production…). Chaque changement est gardé dans le dessin
(Ctrl+Z le rend, un pas pour la fenêtre). « Contrôler » ne change pas le dessin : les étapes de la machine y sont
préparées pour voir ce qui serait écrit, puis le dessin revient tel qu'il était ; « Écrire » les garde (un pas
d'annulation, seulement si quelque chose a changé)."""
from __future__ import annotations

import copy
import pathlib

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QToolButton, QVBoxLayout,
                               QWidget)

from ..cam import production as G
from ..cam.preflight import ATTENTION, BLOQUANT
from ..i18n import tr

ROLE = Qt.ItemDataRole.UserRole


class ProductionDialog(QDialog):
    def __init__(self, cam):
        super().__init__(cam)
        self.cam, self.win = cam, cam.win
        self.doc = cam.doc
        self.g = G.load(self.doc)
        self._pushed = False
        self._loading = False
        self.last_plan = None
        self.setWindowTitle(tr('Gamme de production'))
        self.resize(980, 640)
        lay = QVBoxLayout(self)
        top = QFormLayout()
        self.main = QLineEdit(self.g['main'])
        self.main.setToolTip(tr('Nom du programme principal, qui appelle les lots'))
        self.main.editingFinished.connect(self._main_changed)
        top.addRow(tr('Programme principal'), self.main)
        row = QHBoxLayout()
        self.folder = QLineEdit(self.g['folder'] or str(cam.program_dir()))
        self.folder.setToolTip(tr('Le programme principal et ses lots, dans ce dossier (les appels : chemin de la '
                                  'machine, F10 › FAO › Programmes appelés)'))
        self.folder.editingFinished.connect(self._folder_changed)
        browse = QToolButton()
        browse.setText('…')
        browse.clicked.connect(self._browse)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        top.addRow(tr('Dossier'), row)
        top.addRow(QLabel(tr('Brut : la plaque du dessin, la même dans tous les fichiers.')))
        lay.addLayout(top)

        split = QSplitter()
        # --- les lots
        box = QGroupBox(tr('Lots'))
        bl = QVBoxLayout(box)
        self.lots = QListWidget()
        self.lots.currentRowChanged.connect(lambda _r: self._fill_lot_ops())
        bl.addWidget(self.lots)
        brow = QHBoxLayout()
        self.lot_new = QPushButton(tr('Nouveau lot'))
        self.lot_new.clicked.connect(lambda: self.new_lot())
        self.lot_rename = QPushButton(tr('Renommer…'))
        self.lot_rename.clicked.connect(lambda: self.rename_lot())
        self.lot_remove = QPushButton(tr('Retirer'))
        self.lot_remove.clicked.connect(lambda: self.remove_lot())
        for b in (self.lot_new, self.lot_rename, self.lot_remove):
            brow.addWidget(b)
        bl.addLayout(brow)
        bl.addWidget(QLabel(tr('Opérations du lot (cochées) :')))
        self.lot_ops = QListWidget()
        self.lot_ops.itemChanged.connect(self._lot_op_toggled)
        bl.addWidget(self.lot_ops, 2)
        split.addWidget(box)
        # --- les étapes
        box = QGroupBox(tr('Étapes du programme principal'))
        sl = QVBoxLayout(box)
        self.steps = QListWidget()
        self.steps.currentRowChanged.connect(lambda _r: self._build_form())
        sl.addWidget(self.steps, 1)
        arow = QHBoxLayout()
        self.add_kind = QComboBox()
        for label, data in self._kinds():
            self.add_kind.addItem(label, data)
        self.add_btn = QPushButton(tr('Ajouter'))
        self.add_btn.clicked.connect(lambda: self.add_step())
        self.up = QToolButton()
        self.up.setText('↑')
        self.up.setToolTip(tr('Monter l\'étape'))
        self.up.clicked.connect(lambda: self.move_step(-1))
        self.down = QToolButton()
        self.down.setText('↓')
        self.down.setToolTip(tr('Descendre l\'étape'))
        self.down.clicked.connect(lambda: self.move_step(1))
        self.del_btn = QPushButton(tr('Retirer'))
        self.del_btn.clicked.connect(lambda: self.remove_step())
        for w in (self.add_kind, self.add_btn, self.up, self.down, self.del_btn):
            arow.addWidget(w)
        sl.addLayout(arow)
        self.form_host = QWidget()
        self.form_lay = QVBoxLayout(self.form_host)
        self.form_lay.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(self.form_host, 1)
        split.addWidget(box)
        lay.addWidget(split, 3)

        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlaceholderText(tr('« Contrôler » : ce que la gamme écrirait, et ce qui ne va pas'))
        lay.addWidget(self.report, 1)
        brow = QHBoxLayout()
        self.check_btn = QPushButton(tr('Contrôler'))
        self.check_btn.clicked.connect(lambda: self.run(write=False))
        self.write_btn = QPushButton(tr('Écrire les programmes'))
        self.write_btn.setDefault(True)
        self.write_btn.clicked.connect(lambda: self.run(write=True))
        close = QPushButton(tr('Fermer'))
        close.clicked.connect(self.accept)
        brow.addStretch(1)
        for b in (self.check_btn, self.write_btn, close):
            brow.addWidget(b)
        lay.addLayout(brow)
        self._fill_lots()
        self._fill_steps()

    # --- état ------------------------------------------------------------------------------------------------
    def setup(self):
        return self.cam.setup()

    def post_key(self) -> str:
        return self.cam.post_key()

    def _kinds(self) -> list:
        out = [(tr('Lot'), ('lot', '')), (tr('Pause'), ('pause', '')), (tr('Opérations de la liste'), ('operations', ''))]
        for key, spec in G.machine_steps(self.post_key()).items():
            out.append((tr(str(spec.get('label') or key)), ('machine', key)))
        return out

    def commit(self) -> None:
        """La gamme gardée dans le dessin (un pas d'annulation pour la fenêtre) ; rien si elle n'a pas changé."""
        if G.normalized(self.g) == G.load(self.doc):
            return
        if not self._pushed:
            push = getattr(self.win, 'push_undo', None)
            if push is not None:
                push(tr('Gamme de production'), keys=(G.KEY,))
            self._pushed = True
        G.store(self.doc, self.g)
        self.win.modified = True

    def _main_changed(self) -> None:
        name = self.main.text().strip() or 'Main'
        if name != self.g['main']:
            self.g['main'] = name
            self.commit()

    def _folder_changed(self) -> None:
        if self.folder.text().strip() != self.g['folder']:
            self.g['folder'] = self.folder.text().strip()
            self.commit()

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr('Dossier des programmes'), self.folder.text())
        if d:
            self.folder.setText(d)
            self._folder_changed()

    # --- lots ------------------------------------------------------------------------------------------------
    def _fill_lots(self, select: str = '') -> None:
        cur = select or (self.lots.currentItem().data(ROLE) if self.lots.currentItem() else '')
        self.lots.blockSignals(True)
        self.lots.clear()
        s = self.setup()
        for x in self.g['lots']:
            it = QListWidgetItem(tr('{0}  ({1} opération(s))').format(x['name'], len(G.lot_ops(s, self.g, x['name']))))
            it.setData(ROLE, x['name'])
            self.lots.addItem(it)
        names = G.lot_names(self.g)
        self.lots.setCurrentRow(names.index(cur) if cur in names else (0 if names else -1))
        self.lots.blockSignals(False)
        self._fill_lot_ops()

    def current_lot(self) -> str:
        it = self.lots.currentItem()
        return it.data(ROLE) if it is not None else ''

    def _fill_lot_ops(self) -> None:
        self._loading = True
        self.lot_ops.clear()
        name = self.current_lot()
        for o in self.setup().operations:
            other = G.lot_of(self.g, o.id)
            text = o.name or o.kind
            if other and other != name:
                text += '  ' + tr('(lot « {0} »)').format(other)
            if not o.enabled:
                text += '  ' + tr('(désactivée)')
            it = QListWidgetItem(text)
            it.setData(ROLE, o.id)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if name and other == name else Qt.CheckState.Unchecked)
            if not name:
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.lot_ops.addItem(it)
        self._loading = False

    def _lot_op_toggled(self, it) -> None:
        if self._loading:
            return
        name = self.current_lot()
        if not name:
            return
        on = it.checkState() == Qt.CheckState.Checked
        G.set_lot(self.g, [it.data(ROLE)], name if on else '')
        self.commit()
        row = self.steps.currentRow()                    # la liste est vidée et remplie après le signal (pas pendant
        QTimer.singleShot(0, lambda: self._refill(name, row))   # son propre itemChanged : l'élément vivrait encore)

    def _refill(self, name: str, row: int) -> None:
        self._fill_lots(select=name)
        self._fill_steps(row)

    def new_lot(self, name: str | None = None) -> str:
        if name is None:
            name, ok = QInputDialog.getText(self, tr('Nouveau lot'), tr('Nom du lot (et de son programme)'),
                                            text=tr('Lot'))
            if not ok:
                return ''
        name = G.add_lot(self.g, name)
        self.commit()
        self._fill_lots(select=name)
        return name

    def rename_lot(self, new: str | None = None) -> bool:
        old = self.current_lot()
        if not old:
            return False
        if new is None:
            new, ok = QInputDialog.getText(self, tr('Renommer le lot'), tr('Nom du lot'), text=old)
            if not ok:
                return False
        if not G.rename_lot(self.g, old, new):
            self.report.setPlainText(tr('Nom vide ou déjà pris par un autre lot'))
            return False
        self.commit()
        self._fill_lots(select=' '.join(new.split()))
        self._fill_steps(self.steps.currentRow())
        return True

    def remove_lot(self) -> bool:
        name = self.current_lot()
        if not name or not G.remove_lot(self.g, name):
            return False
        self.commit()
        self._fill_lots()
        self._fill_steps()
        return True

    # --- étapes ----------------------------------------------------------------------------------------------
    def step_text(self, i: int, st: dict) -> str:
        k = st['kind']
        z = '  ' + tr('(zéro à {0} mm)').format(f'{st["z"]:g}') if k in G.LEVELLED and st.get('z') else ''
        if k == 'lot':
            n = len(G.lot_ops(self.setup(), self.g, st['lot']))
            head = tr('Lot « {0} » : son programme, appelé ({1} opération(s))').format(st['lot'] or '?', n)
        elif k == 'operations':
            ops = G.step_ops(self.setup(), st)
            head = tr('Opérations : {0}').format(', '.join(o.name or o.kind for o in ops[:4]) or '—')
        elif k == 'machine':
            spec = G.machine_steps(self.post_key()).get(st['action'], {})
            label = tr(str(spec.get('label') or st.get('label') or st['action']))
            head = tr('{0} — calque « {1} » ({2} opération(s))').format(label, st['layer'], len(st['refs']))
        else:
            bits = [tr('parking')] * bool(st['park']) + [tr('outil suivant chargé')] * bool(st['preload']) + \
                [tr('préchauffage')] * bool(st['warmup'])
            head = tr('Pause : « {0} »').format(st['message']) + (f'  ({", ".join(bits)})' if bits else '')
        return f'{i + 1}. {head}{z}'

    def _fill_steps(self, select: int | None = None) -> None:
        self.steps.blockSignals(True)
        self.steps.clear()
        for i, st in enumerate(self.g['steps']):
            self.steps.addItem(self.step_text(i, st))
        n = len(self.g['steps'])
        row = select if select is not None and 0 <= select < n else (n - 1 if n else -1)
        self.steps.setCurrentRow(row)
        self.steps.blockSignals(False)
        self._build_form()

    def current_step(self) -> dict | None:
        r = self.steps.currentRow()
        return self.g['steps'][r] if 0 <= r < len(self.g['steps']) else None

    def add_step(self, kind: str | None = None, action: str = '') -> dict:
        if kind is None:
            kind, action = self.add_kind.currentData()
        prev = [s for s in self.g['steps'] if s['kind'] in G.LEVELLED]
        z = prev[-1]['z'] if prev else 0.0
        if kind == 'lot':
            names = G.lot_names(self.g)
            free = [n for n in names if not any(s['kind'] == 'lot' and s['lot'] == n for s in self.g['steps'])]
            st = G.new_step('lot', lot=(free or names or [''])[0], z=z)
        elif kind == 'machine':
            spec = G.machine_steps(self.post_key()).get(action, {})
            st = G.new_step('machine', action=action, layer=str(spec.get('layer') or ''),
                            label=str(spec.get('label') or action), z=z)
        elif kind == 'operations':
            st = G.new_step('operations', z=z)
        else:
            st = G.new_step('pause')
        at = self.steps.currentRow() + 1 if self.steps.currentRow() >= 0 else len(self.g['steps'])
        self.g['steps'].insert(at, st)
        self.commit()
        self._fill_steps(at)
        return st

    def move_step(self, d: int) -> bool:
        r = self.steps.currentRow()
        if not (0 <= r < len(self.g['steps'])) or not 0 <= r + d < len(self.g['steps']):
            return False
        s = self.g['steps']
        s[r], s[r + d] = s[r + d], s[r]
        self.commit()
        self._fill_steps(r + d)
        return True

    def remove_step(self) -> bool:
        r = self.steps.currentRow()
        if not 0 <= r < len(self.g['steps']):
            return False
        del self.g['steps'][r]
        self.commit()
        self._fill_steps(min(r, len(self.g['steps']) - 1))
        return True

    def _step_changed(self) -> None:
        if self._loading:
            return
        self.commit()
        r = self.steps.currentRow()
        if 0 <= r < self.steps.count():
            self.steps.item(r).setText(self.step_text(r, self.g['steps'][r]))

    def _build_form(self) -> None:
        while self.form_lay.count():
            w = self.form_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.fields = {}
        st = self.current_step()
        if st is None:
            return
        self._loading = True
        host = QWidget()
        f = QFormLayout(host)
        f.setContentsMargins(0, 0, 0, 0)
        k = st['kind']
        if k == 'lot':
            cb = QComboBox()
            cb.addItems(G.lot_names(self.g))
            cb.setCurrentIndex(max(0, cb.findText(st['lot'])))

            def lot_set(_i):
                st['lot'] = cb.currentText()
                self._step_changed()
            cb.currentIndexChanged.connect(lot_set)
            f.addRow(tr('Lot'), cb)
            self.fields['lot'] = cb
        if k == 'operations':
            lst = QListWidget()
            s = self.setup()
            elsewhere = {}                               # déjà dans un lot ou une autre étape : usinée deux fois
            for j, other in enumerate(self.g['steps'], 1):
                if other is not st and other['kind'] in ('operations', 'machine'):
                    for o in G.step_ops(s, other):
                        elsewhere.setdefault(o.id, tr('étape {0}').format(j))
            for o in s.operations:
                it = QListWidgetItem(o.name or o.kind)
                where = G.lot_of(self.g, o.id)
                where = tr('(lot « {0} »)').format(where) if where else \
                    ('(' + elsewhere[o.id] + ')' if o.id in elsewhere else '')
                if where:
                    it.setText(f'{o.name or o.kind}  {where}')
                it.setData(ROLE, o.id)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if o.id in st['ops'] else Qt.CheckState.Unchecked)
                lst.addItem(it)

            def ops_set(_it):
                if self._loading:
                    return
                ids = [lst.item(i).data(ROLE) for i in range(lst.count())
                       if lst.item(i).checkState() == Qt.CheckState.Checked]
                st['ops'] = [i for i in st['ops'] if i in ids] + [i for i in ids if i not in st['ops']]
                self._step_changed()
            lst.itemChanged.connect(ops_set)
            f.addRow(tr('Opérations écrites dans le programme principal'), lst)
            self.fields['ops'] = lst
        if k == 'machine':
            cb = QComboBox()
            cb.setEditable(True)
            cb.addItems([L.name for L in self.doc.layers])
            cb.setCurrentText(st['layer'])

            def layer_set(*_a):                          # le nom validé (Entrée, sortie du champ, choix dans la
                text = ' '.join(cb.currentText().split())   # liste) : pas à chaque frappe ; rien n'est préparé ici
                if text != st['layer']:
                    st['layer'] = text
                    self._step_changed()
            cb.activated.connect(layer_set)
            cb.lineEdit().editingFinished.connect(layer_set)
            f.addRow(tr('Calque des formes'), cb)
            btn = QPushButton(tr('Préparer depuis le calque'))
            btn.setToolTip(tr('Les opérations de la machine créées ou mises à jour d\'après les formes du calque '
                              '(fait aussi à chaque écriture ; un calque introuvable : rien n\'est changé)'))
            btn.clicked.connect(lambda: self.prepare_step(st))
            f.addRow('', btn)
            self.fields['layer'], self.fields['prepare'] = cb, btn
        if k in G.LEVELLED:
            sp = QDoubleSpinBox()
            sp.setDecimals(3)
            sp.setRange(-100.0, 100.0)
            sp.setSingleStep(0.01)
            sp.setSuffix(' mm')
            sp.setValue(float(st['z']))
            sp.setToolTip(tr('Z du zéro des opérations de cette étape, depuis le zéro de départ (après un surfaçage '
                             'de 0,06 : −0,06). Les décalages d\'origine sont écrits d\'après lui ; le zéro revient à '
                             'son départ avant chaque pause et en fin de programme.'))

            def z_set(v):
                st['z'] = round(float(v), 6)
                self._step_changed()
            sp.valueChanged.connect(z_set)
            f.addRow(tr('Niveau du zéro'), sp)
            self.fields['z'] = sp
        if k == 'pause':
            msg = QLineEdit(st['message'])

            def msg_set():
                st['message'] = msg.text().strip() or tr('Continuer l\'usinage ?')
                self._step_changed()
            msg.editingFinished.connect(msg_set)
            f.addRow(tr('Question à l\'opérateur'), msg)
            self.fields['message'] = msg
            for key, label in (('park', tr('Position de parking')), ('preload', tr('Charger l\'outil suivant')),
                               ('warmup', tr('Préchauffer la broche à la reprise'))):
                c = QCheckBox(label)
                c.setChecked(bool(st[key]))
                c.toggled.connect(lambda on, key=key: (st.__setitem__(key, bool(on)), self._step_changed()))
                f.addRow('', c)
                self.fields[key] = c
            note = QLabel(tr('Sur Non, la machine saute ce qui suit (jusqu\'à la pause suivante, ou jusqu\'à la fin). '
                             'Avant chaque pause et en fin de programme, le zéro revient à son départ : le cumul des '
                             'décalages est nul quelle que soit la réponse.'))
            note.setWordWrap(True)
            f.addRow(note)
        self.form_lay.addWidget(host)
        self._loading = False

    # --- préparer, contrôler, écrire --------------------------------------------------------------------------
    def _undo_keys(self) -> tuple:
        from ..cam import external
        keys = [G.KEY]
        for p in external.providers().values():
            for k in getattr(p, 'undo_keys', ()) or ():
                if str(k) not in keys:
                    keys.append(str(k))
        return tuple(keys)

    def _state(self) -> dict:
        """Ce que préparer les étapes de la machine peut changer dans le dessin (la gamme, le réglage FAO, les
        opérations de la machine) : {clé de `doc.extra` : copie}."""
        return {k: copy.deepcopy(self.doc.extra.get(k)) for k in self._undo_keys() + ('fao',)}

    def _put(self, state: dict) -> None:
        for k, v in state.items():
            if v is None:
                self.doc.extra.pop(k, None)
            else:
                self.doc.extra[k] = copy.deepcopy(v)

    def _prepare(self, steps: list) -> tuple:
        """Les étapes de la machine préparées : rend (messages, échecs, (avant, après, modifié avant)). Le réglage
        n'est enregistré que s'il change."""
        before, was = self._state(), self.win.modified
        s = self.setup()
        s0 = s.to_dict()
        lines, failed = [], []
        for st in steps:
            ok, msg = G.prepare(self.doc, s, st, self.post_key(), self.cam.program_origin())
            if not ok:
                failed.append(msg)
            elif msg:
                lines.append(msg)
        if s.to_dict() != s0:
            self.cam.save(s, step=False)                 # (`_settle` pose le pas)
        if G.normalized(self.g) != G.load(self.doc):
            G.store(self.doc, self.g)
        return lines, failed, (before, self._state(), was)

    def _settle(self, snap: tuple, keep: bool) -> bool:
        """Après `_prepare` : `keep`, un pas d'annulation (l'état d'avant) si le dessin a changé ; sinon le dessin
        revient tel qu'il était, et n'est pas marqué modifié. Rend vrai si le dessin a changé et le garde."""
        before, after, was = snap
        if after == before:
            self.win.modified = was
            return False
        self._put(before)
        if keep:
            push = getattr(self.win, 'push_undo', None)
            if push is not None:
                push(tr('Gamme de production'), with_cam=True, keys=self._undo_keys())
            self._put(after)
            self.win.modified = True
        else:
            self.win.modified = was
            self.g = G.load(self.doc)
        for name in ('refresh', '_program_changed'):    # la liste FAO et la fenêtre du programme suivent
            fn = getattr(self.cam, name, None)
            if fn is not None:
                fn()
        return keep

    def prepare_step(self, st: dict, push: bool = True) -> str:
        lines, failed, snap = self._prepare([st])
        self._settle(snap, keep=True)
        self._fill_steps(self.steps.currentRow())
        msg = '\n'.join(['⛔ ' + m for m in failed] + lines)
        self.report.setPlainText(msg)
        return msg

    def ask_overwrite(self, names: list) -> bool:
        """Remplacer des fichiers qui existent, diffèrent et ne sont pas ceux que la gamme y a écrits ?"""
        return QMessageBox.question(
            self, tr('Gamme de production'),
            tr('Ces fichiers existent déjà et ne sont pas ceux que la gamme y a écrits. Les remplacer ?') + '\n\n' +
            '\n'.join(names[:20])) == QMessageBox.StandardButton.Yes

    def run(self, write: bool = True, force: bool = False, window: bool | None = None):
        """Contrôle (et écriture, `write`) : rend le plan (`cam.production.Plan`), None si rien n'a été tenté.
        `window` : la vérification et l'écriture dans la fenêtre d'écriture (`ui.write_window`), comme
        `cam_panel.post_process`."""
        self._main_changed()
        self._folder_changed()
        machine = [st for st in self.g['steps'] if st['kind'] == 'machine']
        lines, failed, snap = self._prepare(machine) if machine else ([], [], None)
        lines = ['• ' + m for m in lines]
        self.cam._dates_done = []
        tps = self.cam.current_paths()
        s = self.setup()
        src = self.win.path or self.doc.source_path
        title = pathlib.Path(src).stem if src else ''
        from ..cam.post import PostError
        try:
            plan = G.generate(self.doc, s, self.g, self.post_key(), tps, self.folder.text().strip(), title=title,
                              box_mm=self.cam._stock_box(), origin=self.cam.program_origin(),
                              linked=self.cam._place())
        except PostError as ex:
            plan = None
            err = tr('Le post-processeur refuse : {0}').format(ex)
        except Exception as ex:                          # noqa: BLE001 — un post en défaut ne ferme pas la fenêtre
            plan = None
            err = tr('Erreur du post-processeur : {0}').format(ex)

        def settle(keep: bool) -> None:
            """La préparation des étapes de la machine gardée (un pas d'annulation) si des fichiers sont écrits ;
            sinon (« Contrôler », blocage, refus, erreur) le dessin revient tel qu'il était."""
            if snap is not None:
                self._settle(snap, keep=keep)
                self._fill_steps(self.steps.currentRow())

        def stop(head: str, result):
            settle(False)
            lines.insert(0, head)
            self.report.setPlainText('\n'.join(lines))
            return result
        if plan is None:
            self.last_plan = None
            lines.insert(0, '⛔ ' + err)
            return stop(tr('Rien n\'est écrit : corriger d\'abord ce qui bloque.'), None)
        plan.issues = [(BLOQUANT, m) for m in failed] + plan.issues
        self.last_plan = plan
        marks = {BLOQUANT: '⛔ ', ATTENTION: '⚠ '}
        lines += [marks.get(lv, '• ') + t for lv, t in plan.issues]
        if plan.files:
            lines.append(tr('Fichiers : {0}').format(', '.join(f.name for f in plan.files)))
        for f in plan.files:
            lines += [f'  {f.name} : {w}' for w in f.warnings[:8]]
        if plan.blocking():
            return stop(tr('Rien n\'est écrit : corriger d\'abord ce qui bloque.'), plan)
        if not write:
            _todo, _same, foreign = G.pending(plan, self.g, force)
            if foreign:
                lines.append('⚠ ' + tr('Fichiers qui existent et seraient remplacés (demandé à l\'écriture) : {0}')
                             .format(', '.join(foreign)))
            return stop(tr('Contrôle : la gamme peut s\'écrire.'), plan)
        paths = [tp for f in plan.files for tp in f.paths]             # tous les fichiers, le principal compris :
        warns = [w for f in plan.files for w in f.warnings]            # rapides dans la matière, arrêts, sécurité
        from . import write_window as WW
        if WW.wanted(window):
            if not WW.write_production(self, plan, paths, warns, lambda ask: self._write_plan(
                    plan, force, None, s, lines, settle, stop, ask) is plan and self.last_written is plan):
                stop(tr('Écriture abandonnée à la vérification.'), plan)
            return plan
        if not self.cam.preflight(paths, warns, files=[(f.name, f.text) for f in plan.files]):
            return stop(tr('Écriture abandonnée à la vérification.'), plan)
        return self._write_plan(plan, force, self.ask_overwrite, s, lines, settle, stop)

    #: le dernier plan écrit
    last_written = None

    def _write_plan(self, plan, force: bool, confirm, s, lines: list, settle, stop, ask=None):
        """Le plan vérifié écrit, ses fichiers relus, le compte rendu montré ; rend le plan. `ask` : la fenêtre
        d'écriture, qui demande avant de remplacer et écrit hors du fil de l'interface."""
        try:
            if ask is None:
                got = G.write(plan, self.g, force, confirm=confirm)
            else:
                foreign = ask.work(tr('Contrôle avant écriture'), lambda: G.pending(plan, self.g, force)[2])
                got = ask.save(lambda: G.write(plan, self.g, force)) if not foreign or ask.confirm(foreign) else None
        except OSError as ex:
            return stop(tr('Écriture impossible : {0}').format(ex), plan)
        if got is None:
            return stop(tr('Écriture abandonnée : les fichiers existants sont gardés.'), plan)
        written, same = got
        self.last_written = plan
        settle(True)
        self.commit()
        from ..cam import postcheck
        for f in plan.files:                             # chaque fichier relu et comparé à ses parcours
            if not f.check:
                continue
            try:
                lines += [f'  {f.name} : {w}' for w in postcheck.verify(f.check, f.paths, s,
                                                                          self.cam.program_origin())]
            except Exception as ex:                      # noqa: BLE001 — la relecture seule
                lines.append(f'  {f.name} : {ex}')
        head = [tr('Écrits : {0}').format(', '.join(written) or '—')]
        if same:
            head.append(tr('Inchangés, pas réécrits : {0}').format(', '.join(same)))
        head.append(tr('Dossier : {0}').format(plan.folder))
        self.report.setPlainText('\n'.join(head + lines))
        self.cam.win.settings.setValue('dossier/programmes', plan.folder)
        return plan
