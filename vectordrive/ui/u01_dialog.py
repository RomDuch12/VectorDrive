"""Électroérosion à fil : les réglages du programme U01 du dessin (demande du 06/12 : « avec les réglages hauteurs, u
et v (user décide si le forcage u et v dure jusqu'à la prochaine déclaration) »).

Hauteurs (épaisseur, plan de programmation, distance entre guides ; « celle de l'opération » d'office), U V proposés
pour un forçage, durée du forçage (jusqu'à la prochaine déclaration, ou sur ce point seulement — puis les U V d'avant,
ou U0 V0, fil droit), et les points forcés (ligne du programme, U, V, durée, et le point X Y de la ligne, qui la
vérifie : un programme refait autrement ne reçoit pas le forçage à l'aveugle), récrits à chaque génération du
programme. Gardés dans le dessin (`CamSetup.post_options['robocut_u01']`, voir `cam.post.robocut_u01`), annulables.

Demande du 07/12 (« Le bouton réglage est alors dispo pour dessiner, modifier, visualiser etc. ») : la fenêtre a aussi
l'extension du fichier, les parcours qui ne sont pas de l'électroérosion à fil, l'état du calque du programme (écrit,
modifié depuis l'écriture, périmé, avertissements) et les commandes du programme (`commands`) : le poser dans son
calque sans rien écrire, écrire le fichier (le texte du calque retouché, ou le programme refait), garder l'ancien ISO
(dessin passé de lui-même au U01), puis celles que les plugins déclarent pour la machine Fanuc Robocut (éditeur lié
au calque — modifier, montrer, forcer U V, DAT —…) ; lancées une fois les réglages retenus et la fenêtre fermée
(`run_command`).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..i18n import tr

#: les réglages tenus par la fenêtre
KEYS = ('epaisseur', 'plan', 'guides', 'u', 'v', 'uv_mode', 'uv_retour', 'forcages', 'extension', 'autres_parcours',
        'uv_sur', 'hauteurs_g92')
#: les clés de post-processeur de la machine Fanuc Robocut : leurs commandes de plugin dans la fenêtre
MACHINE_POSTS = ('robocut', 'robocut_u01')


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
    """Les réglages `values` gardés dans le dessin de la fenêtre (annulable) ; rend les réglages retenus. Les mêmes
    qu'avant (OK sans rien changer, un bouton du programme) : rien — ni pas d'annulation, ni dessin modifié (07/12)."""
    from ..cam import model
    from ..cam.post import robocut_u01 as U
    doc = win.canvas.doc
    s, panel = _setup(win)
    before, opts = current(s), s.post_options
    old = dict((s.post_options or {}).get(U.KEY) or {})
    new = {**old, **{k: v for k, v in values.items() if k in KEYS}}
    s.post_options = {**(s.post_options or {}), U.KEY: new}
    got = {k: U.options_of(s)[k] for k in KEYS}
    if got == before:
        s.post_options = opts
        return got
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


def layer_status(win) -> str:
    """L'état du calque du dernier programme principal, pour la fenêtre : écrit ou non, modifié depuis l'écriture,
    périmé (parcours recalculés depuis la pose, dessin changé depuis le calcul), ses avertissements."""
    from ..cam import fanuc_u01
    found = fanuc_u01.main_layers(win.canvas.doc)
    if not found:
        return tr('aucun calque — « Poser le programme dans son calque » le fait d’après les parcours calculés')
    rec = fanuc_u01.record(found[-1]) or {}
    path = str(rec.get('chemin') or '')
    if not path:
        state = tr('pas encore écrit')
    else:
        state = tr('fichier {0}').format(path)
        if 'ecrit' in rec and rec.get('texte') != rec.get('ecrit'):    # (calque du 06/12 : rien à comparer)
            state += ' ' + tr('(modifié depuis l’écriture)')
    out = tr('calque « {0} », {1}').format(found[-1].name, state)
    cp = getattr(win, 'cam_panel', None)
    if cp is not None and getattr(cp, 'doc', None) is win.canvas.doc:
        now = sorted(str(getattr(tp, 'uid', '')) for tp in cp._writable(cp.checked_paths()))
        if now and rec.get('parcours') is not None and sorted(rec['parcours']) != now:
            out += ' — ' + tr('périmé : parcours recalculés depuis (« Poser le programme dans son calque » le refait)')
        elif now and cp.outdated():
            out += ' — ' + tr('périmé : le dessin a changé depuis le calcul')
    warns = [str(w) for w in rec.get('avertissements') or ()]
    if warns:
        out += '\n' + tr('{0} avertissement(s)').format(len(warns)) + ' :' + ''.join('\n• ' + w for w in warns[:8])
    return out


def commands(win) -> list:
    """Les commandes du programme dans la fenêtre : [(clé, libellé, bulle)] — poser le programme dans son calque (sans
    rien écrire), écrire le fichier, garder l'ancien ISO (dessin passé de lui-même au U01), puis les actions que les
    plugins déclarent pour la machine Fanuc Robocut."""
    out = [('poser', tr('Poser le programme dans son calque'),
            tr('Le programme U01 des parcours calculés, posé dans son calque sans rien enregistrer (refait à neuf)')),
           ('ecrire', tr('Écrire le fichier…'),
            tr('Le post-traitement : le fichier du programme (contrôles, journal), son calque mis à jour'))]
    from ..cam.post import robocut_u01 as U
    s = _setup(win)[0]
    if s.post == U.KEY and U.migrated_here(s):
        out.append(('iso', tr('Garder le programme ISO (.nc) pour ce dessin'),
                    tr('Ce dessin est passé de lui-même de l’ancien programme ISO (.nc) au U01 : y revenir, pour lui '
                       'seul')))
    from ..plugins import REGISTRY
    acts = getattr(win, 'A', None) or {}
    for spec in REGISTRY.actions:
        if spec.key in acts and spec.key != 'robocut_u01_reglages' and set(spec.posts or ()) & set(MACHINE_POSTS):
            out.append((spec.key, acts[spec.key].text().replace('&', ''), acts[spec.key].toolTip()))
    return out


def run_command(win, key: str, choice: str | None = None, path: str | None = None):
    """La commande `key` de la fenêtre : 'poser' (le programme dans son calque, montré ; rend les calques), 'ecrire'
    (le calque retouché : `choice` 'calque' — son texte écrit tel quel, `path` sinon demandé —, 'refaire' — le
    post-traitement —, sinon demandé ; pas retouché : le post-traitement), 'iso' (garder l'ancien ISO), sinon l'action
    de plugin de cette clé (rend l'action)."""
    from ..cam import fanuc_u01
    cp = getattr(win, 'cam_panel', None)
    if key == 'poser':
        made = cp.u01_now() if cp is not None else []
        win.statusBar().showMessage(tr('Programme U01 posé dans le calque « {0} »').format(made[0].name) if made else
                                    tr('Rien à poser : calculez d’abord les parcours (machine Fanuc Robocut)'), 8000)
        return made
    if key == 'ecrire':
        if cp is None:
            return None
        from . import write_window as WW
        if choice is None and path is None and WW.wanted():      # la fenêtre d'écriture pose elle-même la question
            return cp.post_process()
        found = fanuc_u01.main_layers(win.canvas.doc)
        if found and fanuc_u01.retouched(found[-1]):
            if choice is None:
                choice = _ask_write(win)
            if choice == 'calque':
                return cp.write_layer_text(found[-1], path)
            if choice != 'refaire':
                return None
            return cp.post_process(choice='refaire')     # (déjà répondu : pas deux fois la question)
        return cp.post_process()
    if key == 'iso':
        return cp.keep_iso() if cp is not None else False
    act = (getattr(win, 'A', None) or {}).get(key)
    if act is not None:
        act.trigger()
    return act


def ask_write_text() -> str:
    """La question sur un calque retouché."""
    return tr('Le programme du calque a été retouché (texte ou points déplacés). Écrire ce texte tel quel, ou refaire '
              'le programme d’après les parcours (les retouches du texte sont perdues ; les U V forcés des réglages '
              'sont gardés) ?')


def _ask_write(win) -> str:
    """Le calque retouché : écrire son texte, ou refaire le programme ? ('calque', 'refaire' ou '')."""
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Icon.Question, tr('Écrire le fichier…'), ask_write_text(),
                      QMessageBox.StandardButton.Cancel, win)
    layer = box.addButton(tr('Écrire le texte du calque'), QMessageBox.ButtonRole.AcceptRole)
    again = box.addButton(tr('Refaire le programme'), QMessageBox.ButtonRole.DestructiveRole)
    box.exec()
    hit = box.clickedButton()
    box.deleteLater()
    return 'calque' if hit is layer else 'refaire' if hit is again else ''


class U01Dialog(QDialog):
    MODES = (('modal', 'Jusqu’à la prochaine déclaration'), ('ponctuel', 'Sur ce point seulement'))
    BACKS = (('precedent', 'Les U V d’avant le point (U0 V0 si aucun n’était déclaré, hors dépouille)'),
             ('zero', 'U0 V0 (fil droit)'))
    OTHERS = (('tracer', 'Tracés et contours : le fil sur leur tracé (comme une fiche machine TypeEdit)'),
              ('tous', 'Tous : aussi les gravures, poches… (le fil sur leur tracé)'),
              ('ignorer', 'Pas écrits'))
    SUR = (('guides', 'Écart de la tête du haut sur la distance entre guides'),
           ('epaisseur', 'Écart du fil sur l’épaisseur de la pièce (mode de dépouille 11 : M15 P11, G92 I J)'))
    COLS = ('ligne', 'u', 'v', 'mode', 'x', 'y')
    KEPT = ('retour', 'avant')

    def __init__(self, parent, values: dict, program: str = '', commands=(), status: str = ''):
        super().__init__(parent)
        self.program = program
        self.after = ''                                  # la commande lancée une fois la fenêtre fermée par elle
        self.commands = {}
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
        from ..cam.post import robocut_u01 as U
        self.cb_ext = QComboBox()
        self.cb_ext.setEditable(True)
        self.cb_ext.addItems(list(U.EXTENSIONS))
        self.cb_ext.setCurrentText(str(values.get('extension') or U.OPTIONS['extension']))
        self.cb_ext.setToolTip(tr('.U01 comme FANUC TAPE CUT ; .NC si la machine le demande (même contenu)'))
        form.addRow(tr('Extension du fichier'), self.cb_ext)
        self.cb_others = self._combo(self.OTHERS, values.get('autres_parcours') or 'tracer')
        self.cb_others.setToolTip(tr('Un tracé, un contour… sur la Robocut : le fil passe sur leur tracé, enfilé au '
                                     'départ, fil droit, sans décalage — comme une fiche machine TypeEdit ; les '
                                     'gravures, poches… seulement avec « Tous »'))
        form.addRow(tr('Parcours qui ne sont pas de l’électroérosion à fil'), self.cb_others)
        self.cb_sur = self._combo(self.SUR, values.get('uv_sur') or 'guides')
        self.cb_sur.setToolTip(tr('Contours haut et bas : le manuel de la Robocut compte les U V d’un programme sur '
                                  'l’épaisseur de la pièce, du plan de programmation à l’autre face (mode de dépouille '
                                  '11) ; l’écart de la tête du haut sur la distance entre guides est l’écriture '
                                  'd’avant — à confirmer sur la machine'))
        form.addRow(tr('U V des contours haut et bas'), self.cb_sur)
        self.ck_g92 = QCheckBox(tr('Épaisseur et plan de programmation sur chaque G92 (I J)'))
        self.ck_g92.setToolTip(tr('Aussi en dépouille par angle ; sinon la commande prend ceux de son écran de '
                                  'dépouille'))
        self.ck_g92.setChecked(bool(values.get('hauteurs_g92')))
        form.addRow('', self.ck_g92)
        lay.addLayout(form)
        lay.addWidget(QLabel(tr('Points forcés (récrits à chaque génération du programme, si leur ligne va encore au '
                                'point X Y) :')))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr('Ligne'), 'U', 'V', tr('Durée du forçage'), 'X', 'Y'])
        from .fields import NumberCells
        for c, key in enumerate(self.COLS):
            if key != 'mode':
                self.table.setItemDelegateForColumn(c, NumberCells(self.table, empty=True))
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
        if commands:                                     # le programme : le poser, l'écrire, l'éditer… (07/12)
            self.status = QLabel(tr('Programme : {0}').format(status) if status else tr('Programme :'))
            self.status.setWordWrap(True)
            lay.addWidget(self.status)
            row2 = QHBoxLayout()
            for key, label, tip in commands:
                b = QPushButton(label)
                b.setToolTip(tip)
                b.clicked.connect(lambda _=False, k=key: self.run_after(k))
                row2.addWidget(b)
                self.commands[key] = b
            row2.addStretch(1)
            lay.addLayout(row2)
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

    def run_after(self, key: str) -> None:
        """Un bouton du programme : les réglages retenus (comme OK), puis sa commande, la fenêtre fermée."""
        self.after = key
        self.accept()

    def _extension(self) -> str:
        t = self.cb_ext.currentText().strip()
        return t if not t or t.startswith('.') else '.' + t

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
                'forcages': sorted(rows.values(), key=lambda g: g['ligne']),
                'extension': self._extension(), 'autres_parcours': self.cb_others.currentData(),
                'uv_sur': self.cb_sur.currentData(), 'hauteurs_g92': self.ck_g92.isChecked()}


def edit(win, params: dict | None = None, exec_dialog: bool = True):
    """La fenêtre des réglages U01 du dessin ; `params` (essais) : ces réglages retenus sans fenêtre (rend les
    réglages retenus) ; `exec_dialog` faux : la fenêtre rendue sans être ouverte (OK la fait retenir, un bouton du
    programme aussi, puis lance sa commande). Ouverte : détruite après, rend vrai si OK ; la commande d'un bouton du
    programme lancée ensuite (`run_command`)."""
    if params is not None:
        return store(win, params)
    dlg = U01Dialog(win, current(_setup(win)[0]), program_text(win.canvas.doc), commands(win), layer_status(win))
    dlg.accepted.connect(lambda: store(win, dlg.values()))
    if not exec_dialog:
        dlg.accepted.connect(lambda: run_command(win, dlg.after) if dlg.after else None)
        return dlg
    ok = bool(dlg.exec())
    after = dlg.after
    dlg.deleteLater()
    if ok and after:
        run_command(win, after)
    return ok
