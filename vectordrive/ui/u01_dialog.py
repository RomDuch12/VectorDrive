"""Électroérosion à fil : les réglages du programme U01 du dessin (demande du 06/12 : « avec les réglages hauteurs, u
et v (user décide si le forcage u et v dure jusqu'à la prochaine déclaration) »).

Hauteurs (épaisseur, plan de programmation, distance entre guides ; « celle de l'opération » d'office), U V proposés
pour un forçage, durée du forçage (jusqu'à la prochaine déclaration, ou sur ce point seulement — puis les U V d'avant,
ou U0 V0, fil droit), et les points forcés (ligne du programme, U, V, durée, et le point X Y de la ligne, qui la
vérifie : un programme refait autrement ne reçoit pas le forçage à l'aveugle), récrits à chaque génération du
programme. Gardés dans le dessin (`CamSetup.post_options['robocut_u01']`, voir `cam.post.robocut_u01`), annulables.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..i18n import tr

#: les réglages tenus par la fenêtre
KEYS = ('epaisseur', 'plan', 'guides', 'u', 'v', 'uv_mode', 'uv_retour', 'forcages')


def current(setup) -> dict:
    """Les réglages U01 du dessin (valeurs d'office complétées)."""
    from ..cam.post import robocut_u01 as U
    o = U.options_of(setup)
    return {k: o[k] for k in KEYS}


def _setup(win):
    """(réglage FAO du dessin, panneau FAO lié ou None) : celui du panneau s'il montre ce dessin (le post des Options
    d'un dessin sans réglage compris)."""
    from ..cam import model
    doc = win.canvas.doc
    panel = getattr(win, 'cam_panel', None)
    if panel is not None and getattr(panel, 'doc', None) is doc:
        return panel.setup(), panel
    return model.setup_of(doc), None


def store(win, values: dict) -> dict:
    """Les réglages `values` gardés dans le dessin de la fenêtre (annulable) ; rend les réglages retenus."""
    from ..cam import model
    from ..cam.post import robocut_u01 as U
    doc = win.canvas.doc
    s, panel = _setup(win)
    old = dict((s.post_options or {}).get(U.KEY) or {})
    new = {**old, **{k: v for k, v in values.items() if k in KEYS}}
    s.post_options = {**(s.post_options or {}), U.KEY: new}
    got = {k: U.options_of(s)[k] for k in KEYS}
    s.post_options[U.KEY] = {**old, **got}
    win.push_undo(tr('Réglages du programme U01'), with_cam=True)
    if panel is not None:
        panel.save(s)
    else:
        model.store(doc, s)
        win.modified = True
    return got


def forcing_of(setup, line: int) -> dict | None:
    """Le point forcé des réglages sur la ligne `line`, ou None."""
    return next((f for f in current(setup)['forcages'] if int(f.get('ligne', 0)) == int(line)), None)


def add_forcing(win, line: int, u: float, v: float, mode: str = '', point=None, retour: str = '',
                avant=Ellipsis) -> dict:
    """Un point forcé ajouté aux réglages (celui de la même ligne remplacé), gardé dans le dessin ; `mode`,
    `retour` : sa durée et son retour ('' : ceux du programme) ; `point` (x, y) : le point où va la ligne, qui la
    vérifie à chaque génération ; `avant` ((u, v) ou None) : les U V du point avant tout forçage (un second forçage
    de la même ligne, dans l'éditeur, en repart)."""
    vals = current(_setup(win)[0])
    rest = [f for f in vals['forcages'] if int(f.get('ligne', 0)) != int(line)]
    f = {'ligne': int(line), 'u': float(u), 'v': float(v), 'mode': str(mode or '')}
    if retour:
        f['retour'] = str(retour)
    if point is not None:
        f.update(x=round(float(point[0]), 6), y=round(float(point[1]), 6))
    if avant is not Ellipsis:
        f['avant'] = None if avant is None else [float(avant[0]), float(avant[1])]
    rest.append(f)
    vals['forcages'] = sorted(rest, key=lambda g: int(g['ligne']))
    return store(win, vals)


def program_text(doc) -> str:
    """Le texte du dernier programme U01 principal posé dans le dessin (son calque ; pas celui des attaches, où les
    points forcés ne s'appliquent pas), ou ''."""
    from ..cam import fanuc_u01
    found = fanuc_u01.main_layers(doc)
    return str((fanuc_u01.record(found[-1]) or {}).get('texte') or '') if found else ''


class U01Dialog(QDialog):
    MODES = (('modal', 'Jusqu’à la prochaine déclaration'), ('ponctuel', 'Sur ce point seulement'))
    BACKS = (('precedent', 'Les U V d’avant le point (U0 V0 si aucun n’était déclaré, hors dépouille)'),
             ('zero', 'U0 V0 (fil droit)'))
    COLS = ('ligne', 'u', 'v', 'mode', 'x', 'y')
    KEPT = ('retour', 'avant')

    def __init__(self, parent, values: dict, program: str = ''):
        super().__init__(parent)
        self.program = program
        self.setWindowTitle(tr('Réglages du programme U01'))
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.sp_t = self._spin(0.0, 1000.0, values['epaisseur'], tr('celle de l’opération'))
        self.sp_plan = self._spin(-1.0, 1000.0, values['plan'], tr('celui de l’opération'))
        self.sp_g = self._spin(0.0, 2000.0, values['guides'], tr('celle de l’opération'))
        form.addRow(tr('Épaisseur de la pièce (mm)'), self.sp_t)
        form.addRow(tr('Plan de programmation, au-dessus du dessous de la pièce (mm)'), self.sp_plan)
        form.addRow(tr('Distance entre les guides (mm)'), self.sp_g)
        self.sp_u = self._spin(-1000.0, 1000.0, values['u'])
        self.sp_v = self._spin(-1000.0, 1000.0, values['v'])
        uv = QHBoxLayout()
        for lab, sp in (('U', self.sp_u), ('V', self.sp_v)):
            uv.addWidget(QLabel(lab))
            uv.addWidget(sp)
        form.addRow(tr('U V forcés proposés (mm)'), uv)
        self.cb_mode = self._combo(self.MODES, values['uv_mode'])
        self.cb_mode.setToolTip(tr('Un U V forcé dure-t-il jusqu’à la prochaine déclaration U V, ou seulement sur '
                                   'son point (la ligne de mouvement suivante redéclare alors les U V choisis '
                                   'ci-dessous) ?'))
        form.addRow(tr('Durée du forçage'), self.cb_mode)
        self.cb_back = self._combo(self.BACKS, values['uv_retour'])
        form.addRow(tr('Après un forçage sur un point seul'), self.cb_back)
        lay.addLayout(form)
        lay.addWidget(QLabel(tr('Points forcés (récrits à chaque génération du programme, si leur ligne va encore au '
                                'point X Y) :')))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr('Ligne'), 'U', 'V', tr('Durée du forçage'), 'X', 'Y'])
        for f in values['forcages']:
            self.add_row(f)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        b_add = QPushButton(tr('Ajouter un point'))
        b_add.clicked.connect(lambda _=False: self.add_row())
        b_del = QPushButton(tr('Retirer'))
        b_del.clicked.connect(lambda _=False: self.table.removeRow(self.table.currentRow()))
        row.addWidget(b_add)
        row.addWidget(b_del)
        row.addStretch(1)
        lay.addLayout(row)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    @staticmethod
    def _spin(lo: float, hi: float, value: float, special: str = '') -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setDecimals(3)
        if special:
            sp.setSpecialValueText(special)
        sp.setValue(float(value))
        return sp

    @staticmethod
    def _combo(choices, value: str) -> QComboBox:
        cb = QComboBox()
        for key, label in choices:
            cb.addItem(tr(label), key)
        cb.setCurrentIndex(max(0, cb.findData(value)))
        return cb

    def add_row(self, f: dict | None = None) -> None:
        f = f or {'ligne': 1, 'u': self.sp_u.value(), 'v': self.sp_v.value(), 'mode': ''}
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, key in enumerate(self.COLS):
            if key == 'mode':
                continue
            val = f.get(key, '')
            self.table.setItem(r, c, QTableWidgetItem('' if val is None else str(val)))
        kept = {k: f[k] for k in self.KEPT if k in f}    # retour, U V d'avant : gardés avec la rangée
        self.table.item(r, 0).setData(Qt.ItemDataRole.UserRole, kept)
        cb = QComboBox()
        cb.addItem(tr('Celle du programme'), '')
        for key, label in self.MODES:
            cb.addItem(tr(label), key)
        cb.setCurrentIndex(max(0, cb.findData(f.get('mode') or '')))
        self.table.setCellWidget(r, self.COLS.index('mode'), cb)

    def _num(self, r: int, key: str):
        it = self.table.item(r, self.COLS.index(key))
        t = it.text().strip().replace(',', '.') if it is not None else ''
        return float(t) if t else None

    def values(self) -> dict:
        from ..cam import fanuc_u01
        rows = {}                                        # une rangée par ligne du programme : la dernière gagne
        for r in range(self.table.rowCount()):
            try:
                n, u, v = self._num(r, 'ligne'), self._num(r, 'u'), self._num(r, 'v')
                if n is None or u is None or v is None:
                    continue                             # ligne incomplète : laissée de côté
                kept = self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                f = {**(kept if isinstance(kept, dict) else {}), 'ligne': int(n), 'u': u, 'v': v,
                     'mode': self.table.cellWidget(r, self.COLS.index('mode')).currentData() or ''}
                x, y = self._num(r, 'x'), self._num(r, 'y')
                if (x is None or y is None) and self.program:   # le point de la ligne dans le programme posé
                    p = fanuc_u01.point_of(self.program, f['ligne'])
                    x, y = (p if p is not None else (None, None))
                if x is not None and y is not None:
                    f.update(x=x, y=y)
                rows.pop(f['ligne'], None)
                rows[f['ligne']] = f
            except (AttributeError, ValueError):
                continue
        return {'epaisseur': self.sp_t.value(), 'plan': self.sp_plan.value(), 'guides': self.sp_g.value(),
                'u': self.sp_u.value(), 'v': self.sp_v.value(), 'uv_mode': self.cb_mode.currentData(),
                'uv_retour': self.cb_back.currentData(),
                'forcages': sorted(rows.values(), key=lambda g: g['ligne'])}


def edit(win, params: dict | None = None, exec_dialog: bool = True):
    """La fenêtre des réglages U01 du dessin ; `params` (essais) : ces réglages retenus sans fenêtre (rend les
    réglages retenus) ; `exec_dialog` faux : la fenêtre rendue sans être ouverte (OK la fait retenir). Ouverte :
    détruite après, rend vrai si OK."""
    if params is not None:
        return store(win, params)
    dlg = U01Dialog(win, current(_setup(win)[0]), program_text(win.canvas.doc))
    dlg.accepted.connect(lambda: store(win, dlg.values()))
    if not exec_dialog:
        return dlg
    ok = bool(dlg.exec())
    dlg.deleteLater()
    return ok
