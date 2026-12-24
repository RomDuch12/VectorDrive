"""Le formulaire de l'usinage trochoïdal (`cam.trochoidal`) : l'essentiel d'abord, le reste replié ; le pas en % du
diamètre, en mm ou par l'angle d'engagement (l'un calcule l'autre) ; un dessin de la boucle qui suit les valeurs ; ce
que donnent les réglages (engagement, copeau, débit, temps) ; l'avance proposée d'après le copeau visé ; trois recettes
de départ. En mode automatique (d'office) : l'outil, la profondeur, un curseur d'agressivité ; ae et ap montrés,
modifiables, rendus par « Auto » ; la matière du dessin choisit les crans du curseur (`ui.trochoidal_notches`), que
l'opération garde. Branché par `cam_panel.FieldsDialog` : `attach` une fois, `sync` à chaque changement, `fill` avec ses
champs."""
from __future__ import annotations

import copy
import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
                               QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QSlider, QSpinBox, QToolButton, QWidget)

from ..cam import trochoidal as T
from ..i18n import tr

#: les deux sections du formulaire
MAIN, MORE = 'Trochoïdal', 'Trochoïdal : tous les réglages'
#: l'essentiel : six lignes au plus (le côté dépend de la géométrie ; le pas tient sur une ligne)
MAIN_FIELDS = ('troch_mode', 'troch_geom', 'troch_side', 'troch_push', 'troch_slot', 'troch_by', 'troch_pct',
               'troch_pitch', 'troch_angle', 'troch_down')
MORE_FIELDS = ('troch_entry', 'troch_loop', 'troch_return', 'troch_lift', 'troch_chip', 'troch_entry_angle',
               'troch_entry_d', 'troch_exit', 'troch_fin_n', 'troch_fin_e', 'troch_corner_step', 'troch_corner_feed',
               'troch_reverse')
#: champs communs montrés avec eux
SHARED = frozenset({'side', 'climb', 'stock', 'start_policy', 'tabs', 'tab_spacing', 'tab_gap', 'tab_max', 'tab_width',
                    'tab_height', 'small_first'})
FIELDS = frozenset(MAIN_FIELDS) | frozenset(MORE_FIELDS) | SHARED
#: libellés
LABELS = {
    'troch_mode': 'Réglage', 'troch_push': 'Agressivité', 'troch_geom': 'Usiner', 'troch_side': 'Côté du tracé',
    'troch_slot': 'Largeur de la rainure (mm)',
    'troch_by': 'Avance par boucle (ae)', 'troch_pct': 'Pas par boucle (% du Ø)', 'troch_pitch': 'Pas par boucle (mm)',
    'troch_angle': 'Angle d’engagement (°)',
    'troch_down': 'Profondeur par passe (ap, mm)', 'troch_entry': 'Entrée dans la matière',
    'troch_loop': 'Forme de la boucle', 'troch_return': 'Avance du retour (mm/min)',
    'troch_lift': 'Relevage au retour (mm)', 'troch_chip': 'Épaisseur de copeau visée (mm)',
    'troch_entry_angle': 'Pente de l’entrée (°)', 'troch_entry_d': 'Diamètre du trou d’entrée (mm)',
    'troch_exit': 'Sortie', 'troch_fin_n': 'Passes de finition', 'troch_fin_e': 'Épaisseur d’une finition (mm)',
    'troch_corner_step': 'Pas dans les angles (%)', 'troch_corner_feed': 'Avance dans les angles (%)',
    'troch_reverse': 'Parcourir dans l’autre sens',
}
#: listes
CHOICES = {
    'troch_mode': {'auto': 'Automatique', 'manuel': 'Manuel'},
    'troch_geom': {'rainure': 'Rainure le long du tracé', 'detourage': 'Détourage', 'poche': 'Poche (îlots gardés)'},
    'troch_side': {'axe': 'Sur le tracé', 'gauche': 'À gauche du tracé', 'droite': 'À droite du tracé'},
    'troch_by': {'pct': '% du Ø', 'mm': 'mm', 'angle': 'angle (°)'},
    'troch_loop': {'d': 'En D (retour droit)', 'cercle': 'Cercle'},
    'troch_entry': {'helice': 'Hélice', 'rampe': 'Rampe', 'trou': 'Trou déjà percé', 'dehors': 'Par l’extérieur'},
    'troch_exit': {'centre': 'Décollée de la paroi', 'place': 'Sur place'},
}
#: bulles : ce que fait le réglage, sa borne
TIPS = {
    'troch_mode': 'Automatique : choisir l’outil et la profondeur, le reste est calculé. Manuel : tous les réglages',
    'troch_push': 'De 0 (prudent) à 100 (poussé) ; 50 : courant. Règle ensemble l’avance par boucle, la profondeur par '
                  'passe, l’avance et le ralentissement dans les angles, sans dépasser la longueur utile de l’outil ni '
                  'le copeau de sa fiche',
    'troch_geom': 'Rainure : le long d’un tracé ouvert ou fermé. Détourage : autour ou dans un contour fermé. Poche : '
                  'tout l’intérieur, les îlots gardés',
    'troch_side': 'De quel côté du tracé, dans son sens. À gauche ou à droite, le bord de la rainure suit le tracé',
    'troch_slot': 'Plus large que l’outil : au moins 1,06 × son Ø, plus les surépaisseurs. 0 : 1,5 × le Ø',
    'troch_by': 'De combien l’outil avance à chaque boucle. En %, en mm ou par l’angle : changer d’unité garde le même '
                'pas',
    'troch_pct': 'Part du diamètre avancée à chaque boucle. 0 : 10 %. Borné pour rester sous 120° d’engagement',
    'troch_pitch': 'Avance à chaque boucle. 0 : 10 % du Ø. Borné pour rester sous 120° d’engagement',
    'troch_angle': 'La plus grande part du tour de l’outil dans la matière, de 5 à 120°. Le pas en est tiré ; il se '
                   'réduit dans les angles et dans les poches pour ne jamais la dépasser',
    'troch_down': 'Le trochoïdal travaille profond, avec toute l’arête. 0 : la longueur utile de l’outil',
    'troch_entry': 'Hélice et rampe : l’outil doit couper en bout. Trou déjà percé : le cercle du dessin d’où partir '
                   '(au moins 10 % plus gros que l’outil). Par l’extérieur : la première boucle part hors de la plaque',
    'troch_loop': 'En D : l’outil revient tout droit dans le vide déjà fait, plus court. Cercle : il finit le tour, '
                  'plus doux pour une machine lente à changer de sens',
    'troch_return': 'L’outil ne coupe pas pendant le retour : souvent 1,5 à 2 fois l’avance de coupe. 0 : la même',
    'troch_lift': 'L’outil se soulève un peu pendant le retour, pour ne pas frotter le fond. 0 : aucun ; 0,1 à 0,3 '
                  'suffit',
    'troch_chip': 'Une avance est proposée pour ce copeau, amincissement compris, d’après les dents et la broche de '
                  'l’outil. Sa valeur vient du fabricant de l’outil. 0 : rien de proposé',
    'troch_entry_angle': 'Descente en hélice ou en rampe : de 0,2 à 45°',
    'troch_entry_d': 'Hélice : 0 prend le plus grand trou sans noyau (environ 1,9 × le Ø, selon la place). Trou déjà '
                     'percé : 0 prend le cercle du dessin ; sinon, le Ø percé au départ du tracé',
    'troch_exit': 'Où l’outil remonte à la fin : décollé de la paroi, ou là où il est',
    'troch_fin_n': 'Passes le long du bord fini, à l’avance de finition. 0 : aucune, le bord garde de très légères '
                   'vagues',
    'troch_fin_e': 'Matière laissée à chaque passe de finition. 0 : 2 % du Ø',
    'troch_corner_step': 'Un pas plus court là où le tracé tourne : 100 = le même. De 10 à 100',
    'troch_corner_feed': 'Une avance plus lente là où le tracé tourne : 100 = la même. De 10 à 100',
    'troch_reverse': 'Commence par l’autre bout du tracé ; avalant ou opposition ne change pas',
}
#: bornes et décimales des nombres
RANGES = {
    'troch_push': (0, 100, 0),
    'troch_slot': (0, 1000, 3), 'troch_pct': (0, 100, 2), 'troch_pitch': (0, 100, 3),
    'troch_angle': (0, T.ANGLE_MAX, 1), 'troch_down': (0, 500, 3), 'troch_return': (0, 100000, 0),
    'troch_lift': (0, 50, 3), 'troch_chip': (0, 2, 4),
    'troch_entry_angle': (0.2, 45, 1), 'troch_entry_d': (0, 1000, 3), 'troch_fin_n': (0, 20, 0),
    'troch_fin_e': (0, 20, 3), 'troch_corner_step': (10, 100, 0), 'troch_corner_feed': (10, 100, 0),
}
#: les crans du curseur, et les recettes du mode manuel : ce qu'ils veulent dire
NOTCH_TIPS = {
    'prudent': 'Pour un premier essai, une matière dure ou une machine légère',
    'courant': 'Le réglage le plus commun',
    'pousse': 'Pour une machine raide et un outil court, une fois le réglage courant vérifié',
}


def _n(v: float, d: int = 3) -> str:
    from .cam_panel import _num
    return _num(round(float(v), d))


def probe(dlg) -> tuple:
    """(l'opération telle que le formulaire la montre, son outil ou None)."""
    op = copy.copy(dlg.obj)
    dlg._fill(op)
    return op, dlg.current_tool()


# --- la matière et ses crans ----------------------------------------------------------------------
def adopt(doc, ops, settings) -> None:
    """Les opérations trochoïdales neuves `ops` prennent les crans de la matière du dessin."""
    for o in ops:
        if o.kind == 'trochoidal':
            o.troch_table = T.adopted(doc, settings)


def registered(dlg) -> bool:
    """L'opération du formulaire est-elle déjà un usinage trochoïdal du dessin ? Elle garde alors ses crans."""
    extra = getattr(dlg.doc, 'extra', None)
    fao = extra.get('fao') if isinstance(extra, dict) else None
    ops = fao.get('operations') if isinstance(fao, dict) else None
    return any(isinstance(o, dict) and o.get('id') == dlg.obj.id and o.get('kind') == 'trochoidal' for o in ops or ())


def table_of(dlg) -> dict:
    """Les crans que montre le formulaire (`Operation.troch_table`)."""
    ui = dlg.troch
    if ui.table is None:
        kept = registered(dlg) or dlg.obj.troch_table         # un modèle, une étape : ses crans à lui
        ui.table = copy.deepcopy(dlg.obj.troch_table) if kept else T.adopted(dlg.doc, dlg._settings())
    return ui.table


def fill(dlg, op):
    """Ce que le formulaire donne à `op` sans champ à lui : ses crans et le plafond d'avance d'aujourd'hui ; rend
    `op`."""
    if getattr(dlg, 'troch', None) is not None and getattr(op, 'kind', '') == 'trochoidal':
        op.troch_table = copy.deepcopy(table_of(dlg))
        op.troch_rule = T.Operation.troch_rule
    return op


def _values(table: dict) -> dict:
    return T.clean_row(table)


def wanted(dlg) -> dict:
    """La ligne du tableau d'aujourd'hui qui va à l'opération : la matière du dessin, sinon la sienne."""
    table = T.load_table(dlg._settings())
    said = T.drawing_material(dlg.doc)
    return T.taken(T.material_row(said, table) if said else table_of(dlg).get('mat', ''), table)


def use_material(dlg, name: str) -> None:
    """Les crans de la matière `name`, tels qu'ils sont dans le tableau."""
    dlg.troch.table = T.taken(name, T.load_table(dlg._settings()))
    dlg._changed()


def take_table(dlg) -> None:
    """« Reprendre le tableau »."""
    dlg.troch.table = wanted(dlg)
    dlg._changed()


def open_table(dlg, exec_dialog: bool = True):
    """Le tableau des crans par matière. Validé, une opération neuve le suit ; une opération enregistrée garde ses
    valeurs, et peut les reprendre."""
    from .trochoidal_notches import NotchTable
    w = NotchTable(dlg, dlg._settings(), table_of(dlg).get('mat', ''))

    def done(ok) -> None:
        if ok and not registered(dlg):
            use_material(dlg, table_of(dlg).get('mat', ''))
        elif ok:
            dlg._changed()
    if exec_dialog:
        done(w.exec())
    else:
        w.finished.connect(done)
    return w


def _material_row(dlg, form) -> None:
    """La ligne « Matière » : celle dont le curseur prend les crans, et le tableau."""
    ui, w = dlg.troch, QWidget()
    ui.table = None
    row = QGridLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    ui.material = QComboBox()
    ui.material.setToolTip(tr('La matière dont le curseur prend les crans. Celle du dessin est prise d’office ; en '
                              'choisir une autre ne change pas le dessin'))
    ui.material.activated.connect(lambda _i: use_material(dlg, ui.material.currentData() or ''))
    b = QPushButton(tr('Tableau…'))
    b.setAutoDefault(False)
    b.setToolTip(tr('Régler, pour chaque matière, ce que valent Prudent, Courant et Poussé'))
    b.clicked.connect(lambda _=False: open_table(dlg))
    ui.retake = QPushButton(tr('Reprendre le tableau'))
    ui.retake.setAutoDefault(False)
    ui.retake.clicked.connect(lambda _=False: take_table(dlg))
    ui.material_note = QLabel()
    ui.material_note.setWordWrap(True)
    row.addWidget(ui.material, 0, 0)
    row.addWidget(b, 0, 1)
    row.addWidget(ui.material_note, 1, 0, 1, 2)
    row.addWidget(ui.retake, 2, 0, 1, 2)
    row.setColumnStretch(0, 1)
    ui.material_label = QLabel(tr('Matière'))
    form.insertRow(form.getWidgetPosition(dlg.rows['troch_push'][1])[0] + 1, ui.material_label, w)
    ui.material_box = w


def _sync_material(dlg) -> None:
    """La ligne « Matière » à jour : ce que dit le dessin, et si l'opération s'en écarte."""
    from .trochoidal_notches import label
    ui, mine, table = dlg.troch, table_of(dlg), T.load_table(dlg._settings())
    name, said = str(mine.get('mat', '') or ''), T.drawing_material(dlg.doc)
    names = list(table) + ([name] if name not in table else [])
    if [ui.material.itemData(i) for i in range(ui.material.count())] != names:
        ui.material.clear()
        for n in names:
            ui.material.addItem(label(n), n)
    ui.material.setCurrentIndex(names.index(name))
    row = T.material_row(said, table)
    text = tr('Matière du dessin : {0}').format(said) if said else tr('Le dessin ne dit pas sa matière')
    if said and not row:
        text += ' ; ' + tr('elle n’est pas dans le tableau')
    if said and row != name:
        text += ' ; ' + tr('cette opération est réglée pour : {0}').format(label(name))
    changed = _values(mine) != _values(wanted(dlg))
    if changed:
        text += '. ' + tr('Cette opération garde ses propres crans, différents de ceux du tableau')
    ui.material_note.setText(text)
    ui.retake.setVisible(changed)
    ui.retake.setToolTip(tr('Prendre pour cette opération les crans du tableau : {0}').format(
        label(wanted(dlg)['mat'])))


def shows(dlg, name: str) -> bool:
    """Ce champ a-t-il un sens avec la géométrie et l'entrée choisies ?"""
    def now(n):
        w = dlg.widgets.get(n)
        return w.currentData() if isinstance(w, QComboBox) else None
    geom, entry = now('troch_geom'), now('troch_entry')
    auto = now('troch_mode') != 'manuel'
    if name == 'troch_push':
        return auto
    if auto and (name in MORE_FIELDS or name == 'troch_slot'):
        return False
    if name == 'troch_side':
        return geom == 'rainure'
    if name == 'side':
        return geom == 'detourage'
    if name == 'troch_slot' or name.startswith('tab') or name in ('start_policy', 'troch_reverse'):
        return geom != 'poche'
    if name == 'small_first':
        return geom == 'detourage'
    if name == 'troch_entry_angle':
        return entry in ('helice', 'rampe', 'dehors')    # (par l'extérieur : l'hélice des pontets, ou de secours)
    if name == 'troch_entry_d':
        return entry != 'dehors'
    if name == 'troch_fin_e':
        w = dlg.widgets.get('troch_fin_n')
        return w is None or w.value() > 0
    return True


# --- pose ---------------------------------------------------------------------------------------
def attach(dlg) -> None:
    """Pose, dans le formulaire `dlg`, ce qui ne vient pas des champs : une seule ligne pour le pas, les recettes, les
    résultats, le repli, l'avance proposée, le tutoriel."""
    for n, (lo, hi, dec) in RANGES.items():
        w = dlg.widgets.get(n)
        if isinstance(w, QDoubleSpinBox):
            w.setDecimals(dec)
        if isinstance(w, (QDoubleSpinBox, QSpinBox)):
            w.setRange(lo, hi)
            w.setValue(getattr(dlg.obj, n))
    for n, tip in TIPS.items():
        if n in dlg.widgets:
            dlg.widgets[n].setToolTip(tr(tip))
            if n in dlg.rows:
                dlg.rows[n][0].setToolTip(tr(tip))
    form = dlg.widgets['troch_geom'].parent().layout()
    more = dlg.widgets['troch_loop'].parent()
    ui = dlg.troch = _Ui()
    ui.more = more
    # le pas : la valeur et son unité sur une ligne
    line = QWidget()
    row = QHBoxLayout(line)
    row.setContentsMargins(0, 0, 0, 0)
    at = form.getWidgetPosition(dlg.widgets['troch_by'])[0]
    for n in ('troch_pct', 'troch_pitch', 'troch_angle', 'troch_by'):
        got = form.takeRow(dlg.widgets[n])
        lab, w = got.labelItem.widget(), got.fieldItem.widget()
        if n == 'troch_by':
            form.insertRow(at, lab, line)
            dlg.rows[n] = (lab, line)
        else:
            lab.setParent(line)
            lab.hide()
            dlg.rows.pop(n, None)
        row.addWidget(w, 1 if n != 'troch_by' else 0)
    ui.auto = {}
    row.addWidget(_auto_button(dlg, 'troch_by'))
    got = form.takeRow(dlg.widgets['troch_down'])
    lab, w, at = got.labelItem.widget(), QWidget(), form.getWidgetPosition(line)[0] + 1
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(got.fieldItem.widget(), 1)
    row.addWidget(_auto_button(dlg, 'troch_down'))
    form.insertRow(at, lab, w)
    dlg.rows['troch_down'] = (lab, w)
    _push_row(dlg, form)
    _material_row(dlg, form)
    ui.by = dlg.widgets['troch_by'].currentData()
    dlg.widgets['troch_by'].currentIndexChanged.connect(lambda _i: _unit_changed(dlg))
    # recettes de départ (mode manuel)
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    ui.recipes = {}
    for key, name, _v in T.NOTCHES:
        b = QPushButton(tr(name))
        b.setToolTip(tr(NOTCH_TIPS[key]) + ' — ' + tr('un point de départ à vérifier : ni la broche ni l’avance de '
                                                      'coupe ne changent'))
        b.clicked.connect(lambda _=False, k=key: use_recipe(dlg, k))
        row.addWidget(b)
        ui.recipes[key] = b
    ui.recipe_label = QLabel(tr('Recette de départ'))
    form.addRow(ui.recipe_label, box)
    ui.recipe_box = box
    # ce que donnent les réglages
    ui.info = QLabel()
    ui.info.setWordWrap(True)
    ui.info.setToolTip(tr('Un petit engagement donne un copeau plus mince que celui de la fiche : en automatique, '
                          'l’avance '
                          'est relevée d’autant, au plus 2 fois. Le copeau de la fiche n’est jamais dépassé'))
    ui.info.setTextFormat(Qt.TextFormat.RichText)
    form.addRow(ui.info)
    ui.fold = QToolButton()
    ui.fold.setCheckable(True)
    ui.fold.setAutoRaise(True)
    ui.fold.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    ui.fold.setText(tr('Tous les réglages'))
    ui.fold.toggled.connect(lambda _on: dlg._changed())
    form.addRow(ui.fold)
    # l'avance proposée, sous le copeau visé
    lay = more.layout()
    if isinstance(lay, QFormLayout):
        ui.take = QPushButton()
        ui.take.clicked.connect(lambda _=False: take_feed(dlg))
        lay.insertRow(lay.getWidgetPosition(dlg.widgets['troch_chip'])[0] + 1, ui.take)
    ui.tutorial = dlg.actions_box.addButton(tr('Tutoriel'), QDialogButtonBox.ButtonRole.HelpRole)
    ui.tutorial.setToolTip(tr('L’usinage trochoïdal expliqué : à quoi il sert, pas à pas, chaque réglage. '
                              'Aussi dans le guide (F1)'))
    ui.tutorial.clicked.connect(lambda _=False: open_tutorial(dlg))


def _auto_button(dlg, name: str) -> QToolButton:
    b = QToolButton()
    b.setText(tr('Auto'))
    b.setToolTip(tr('Rendre cette valeur au calcul'))
    b.clicked.connect(lambda _=False: give_back(dlg, name))
    dlg.troch.auto[name] = b
    return b


def give_back(dlg, name: str) -> None:
    """« Auto » : ae ou ap rendu au calcul (0)."""
    for n in T.STEP_FIELDS.values() if name == 'troch_by' else (name,):
        dlg.widgets[n].setValue(0)
    dlg._changed()


class PushSlider(QSlider):
    """Le curseur : la molette ne le bouge que s'il a le clavier ; sinon le formulaire défile."""

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(0, 100)
        self.setSingleStep(5)
        self.setPageStep(25)
        self.setTickInterval(50)
        self.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, ev) -> None:                    # noqa: N802 — API Qt
        if self.hasFocus():
            super().wheelEvent(ev)
        else:
            ev.ignore()


def _push_row(dlg, form) -> None:
    """La ligne du curseur d'agressivité : le curseur, sa valeur, ses trois crans dessous."""
    ui, spin = dlg.troch, dlg.widgets['troch_push']
    at = form.getWidgetPosition(spin)[0]
    got = form.takeRow(spin)
    lab, w = got.labelItem.widget(), QWidget()
    grid = QGridLayout(w)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setVerticalSpacing(0)
    w.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
    ui.slider = PushSlider()
    ui.slider.setValue(spin.value())
    ui.slider.setAccessibleName(tr('Agressivité'))
    ui.slider.setToolTip(spin.toolTip())
    spin.setSuffix(' %')
    spin.setSpecialValueText('')
    grid.addWidget(ui.slider, 0, 0, 1, 3)
    grid.addWidget(spin, 0, 3)
    ui.notches = {}
    for k, (key, name, at_push) in enumerate(T.NOTCHES):
        b = QToolButton()
        b.setAutoRaise(True)
        b.setMaximumHeight(18)
        b.setText(tr(name))
        b.setToolTip(tr(NOTCH_TIPS[key]))
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda _=False, v=at_push: spin.setValue(v))
        side = (Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignRight)[k]
        grid.addWidget(b, 1, k, side)
        grid.setColumnStretch(k, 1)
        ui.notches[key] = b
    form.insertRow(at, lab, w)
    dlg.rows['troch_push'] = (lab, w)
    ui.slider.valueChanged.connect(lambda v: spin.setValue(v) if spin.value() != v else None)
    spin.valueChanged.connect(lambda v: ui.slider.setValue(v) if ui.slider.value() != v else None)


class _Ui:
    """Ce que `attach` a posé."""


def open_tutorial(dlg):
    """Le tutoriel dans sa fenêtre, à côté du formulaire."""
    from .trochoidal_guide import TutorialWindow
    if getattr(dlg.troch, 'window', None) is None:
        dlg.troch.window = TutorialWindow(dlg)
    dlg.troch.window.show()
    dlg.troch.window.raise_()
    return dlg.troch.window


def _unit_changed(dlg) -> None:
    """L'unité du pas changée : le même pas, écrit dans la nouvelle."""
    ui, by = dlg.troch, dlg.widgets['troch_by'].currentData()
    was, ui.by = ui.by, by
    if was == by or getattr(dlg, '_filling_troch', False):
        return
    op, tool = probe(dlg)
    if tool is None or tool.diameter <= 0:
        return
    op.troch_by = was
    s = T.settings(op, tool)
    v = {'pct': 100 * s.step / s.D, 'mm': s.step, 'angle': s.angle}[by] \
        if getattr(op, T.STEP_FIELDS[was]) > 0 else 0        # rendu au calcul : il le reste
    dlg.widgets[T.STEP_FIELDS[by]].setValue(v)
    dlg._changed()


def use_recipe(dlg, key: str) -> bool:
    """Mode manuel : partir d'un cran du curseur ; ses valeurs écrites dans les champs, à retoucher."""
    at = next(v for k, _name, v in T.NOTCHES if k == key)
    op, tool = probe(dlg)
    if tool is None or tool.diameter <= 0:
        return False
    op.troch_mode, op.troch_push, W = 'auto', at, dlg.widgets
    op.troch_pct = op.troch_pitch = op.troch_angle = op.troch_down = 0.0
    s = T.settings(op, tool)
    dlg._filling_troch = True
    W['troch_by'].setCurrentIndex(W['troch_by'].findData('pct'))
    dlg._filling_troch = False
    W['troch_pct'].setValue(100 * s.step / s.D)
    W['troch_slot'].setValue(T.WIDTH_RATIO * s.D)
    W['troch_down'].setValue(s.down)
    W['troch_return'].setValue(round(s.push.back * s.sheet) if s.push.back > 1 else 0)
    W['troch_corner_feed'].setValue(round(100 * s.push.corner))
    W['troch_fin_n'].setValue(1)
    if s.teeth and s.spindle and s.sheet > 0:            # le copeau de la fiche : l'avance qui le garde est proposée
        W['troch_chip'].setValue(s.push.chip * s.sheet / (s.teeth * s.spindle))
    dlg._changed()
    return True


def take_feed(dlg) -> float:
    """L'avance proposée, écrite dans l'avance d'ébauche de l'opération."""
    op, tool = probe(dlg)
    v = round(T.settings(op, tool).advice) if tool is not None else 0
    if v > 0:
        dlg.widgets['feed'].setValue(v)
    return v


# --- à jour --------------------------------------------------------------------------------------
def _length(dlg, op) -> tuple:
    """(longueur à suivre, aire à vider) des objets de l'opération, gardées tant qu'ils ne changent pas."""
    from ..cam import strategies as S
    ids = (tuple(op.items or ()), tuple(op.sources or ()))
    ui = dlg.troch
    if getattr(ui, 'measured', (None,))[0] != ids:
        length = area = 0.0
        if dlg.doc is not None:
            try:
                geoms = [g for it in S.source_items(dlg.doc, op) if (g := S.item_geometry(it))]
                length = sum(math.dist(a[:2], b[:2]) for pts, _c in S.polylines(geoms, 0.05)
                 for a, b in zip(pts, pts[1:]))
                area = float(S.region(geoms, 0.05).area) if geoms else 0.0
            except Exception:                            # formes impossibles : le calcul le dira
                length = area = 0.0
        ui.measured = (ids, length, area)
    return ui.measured[1:]


def _clock(seconds: float) -> str:
    m = int(round(seconds / 60))
    if seconds < 60:
        return tr('{0} s').format(max(1, int(round(seconds))))
    return tr('{0} min').format(m) if m < 60 else tr('{0} h {1:02d}').format(m // 60, m % 60)


def pace(s) -> float:
    """Le temps vrai d'une boucle sur celui de `cam.trochoidal.loop_seconds` : les accélérations comptées comme le
    fait le temps d'un parcours (`cam.timing`), sur quelques boucles en ligne droite."""
    ideal = T.loop_seconds(s)
    if ideal <= 0:
        return 1.0
    return _pace(*(round(float(v), 6) for v in (s.loop, s.step, s.feed, s.back, s.lift)), s.shape, ideal)


@lru_cache(maxsize=512)
def _pace(loop, step, feed, back, lift, shape, ideal) -> float:
    from types import SimpleNamespace

    from ..cam import model, timing
    b = math.asin(min(1.0, step / (2 * loop)))
    dx, dy = loop * math.sin(b), loop * math.cos(b)
    em = SimpleNamespace(moves=[], pos=(0.0, 0.0, -1.0))
    w = T.Writer(em, SimpleNamespace(back=back, feed=feed, lift=lift, corner_feed=1.0, enter=feed))
    w.line(-dx, -dy, -1.0)
    for k in range(6):
        w.arc(k * step - dx, dy, -1.0, k * step, 0.0, True)
        if shape == 'd':
            w.retour((k + 1) * step - dx, -dy, -1.0)
        else:
            w.tour(k * step - dx, -dy, -1.0, k * step, 0.0, True)
            w.line((k + 1) * step - dx, -dy, -1.0)
    setup = model.CamSetup()
    tool = model.CamTool(feed=feed)
    setup.tools = [tool]
    path = model.Toolpath(op_id='', tool_id=tool.id, name='', moves=em.moves)
    return max(1.0, timing.path_seconds(path, setup) / (6 * ideal))


def feed_lines(op, tool, s) -> list:
    """Le calcul de l'avance automatique, en clair ; une opération d'avant le plafond d'aujourd'hui : ce qui change."""
    if not s.auto or s.sheet <= 0 or op.feed > 0:
        return []
    if s.thin > s.thin_max + 1e-9:
        by = tr('{0} (plafond ; l’amincissement du copeau à {1}° demanderait {2})').format(
            _n(s.thin_max, 1), _n(s.angle, 1), _n(s.thin, 2))
    else:
        by = tr('{0} (amincissement du copeau à {1}° ; au plus {2})').format(
            _n(s.thin, 2), _n(s.angle, 1), _n(s.thin_max, 1))
    text = tr('Avance = fiche de l’outil {0} × {1}').format(_n(s.sheet, 0), by)
    if abs(s.push.chip - 1) > 1e-9:
        text += ' × ' + tr('{0} (curseur)').format(_n(s.push.chip, 2))
    return [text + ' = ' + _n(s.feed, 0)]


def results(dlg) -> tuple:
    """(lignes à montrer, avertissements, réglages) : ce que donne le formulaire."""
    op, tool = probe(dlg)
    if tool is None:
        return [tr('Choisir un outil : les valeurs d’office viennent de lui.')], [], None
    s = T.settings(op, tool)
    if s.error:
        return [], [s.error[0].upper() + s.error[1:]], s
    bad = [t[0].upper() + t[1:] for t in s.notes]
    out = []
    if s.auto:
        slim = _n(max(tool.cut_length, getattr(tool, 'stickout', 0) or 0) / s.D, 1)
        if s.push.held:
            out.append((tr('Fraise longue ({0} × le Ø) : curseur tenu à {1} %') if s.push.why == 'longue' else
                        tr('Fraise fine ({2} mm) : curseur tenu à {1} %')).format(slim, s.push.most, _n(s.D)))
        hand = [n for n, own in (('ae', s.own_step), ('ap', s.own_down)) if own]
        if op.feed > 0:
            hand.append(tr('l’avance'))
        if hand:
            out.append(tr('Donné à la main : {0} ; le curseur règle le reste').format(', '.join(hand)))
    out.append(tr('ae {0} mm ({1} % du Ø), engagement {2}° au plus ; ap {3} mm, {4} passe(s)').format(
        _n(s.step), _n(100 * s.step / s.D, 1), _n(s.angle, 1), _n(s.ap), s.passes_z))
    if s.feed > 0:
        out.append(tr('Avance {0} mm/min, retour {1}, entrée {2}').format(
            _n(s.feed, 0), _n(s.back, 0), _n(s.enter, 0)))
        out += feed_lines(op, tool, s)
        if dlg.obj.id in T.aged([dlg.obj]) and registered(dlg):
            was = T.settings(dlg.obj, tool).feed
            if abs(was - s.feed) > 0.5:
                out.append(tr('Son parcours enregistré est à {0} mm/min : l’avance change au prochain calcul').format(
                    _n(was, 0)))
    text = tr('Copeau {0} mm').format(_n(s.thick, 3)) if s.teeth and s.spindle else \
        tr('Copeau inconnu (dents ou broche absentes de la fiche de l’outil)')
    if s.depth > 0 and s.feed > 0:
        k = pace(s)
        length, area = _length(dlg, op)
        if s.geom == 'poche':
            t = area * s.depth / 1000 / T.removal(s) * 60 * k if area > 0 else 0.0
        else:                                            # sous la hauteur des pontets : un niveau de plus
            tabs = 1 if (op.tabs or op.tab_spacing or op.tab_gap) and op.tab_height > 0 else 0
            t = length / s.step * T.loop_seconds(s) * k * (s.passes_z + tabs)
        t += s.passes * length * s.passes_z / (float(op.finish_feed or tool.finish_feed or 0) or s.feed) * 60
        text += ' ; ' + tr('débit {0} cm³/min').format(_n(T.removal(s) / k, 2))
        if t > 0:
            text += ' ; ' + tr('environ {0} de coupe').format(_clock(t))
    out.append(text)
    if tool.cut_length > 0 and s.depth > tool.cut_length:
        bad.append(tr('Outil trop court : {0} mm de profondeur pour {1} mm de longueur utile').format(
            _n(s.depth), _n(tool.cut_length)))
    elif tool.cut_length > 0 and s.down > tool.cut_length + 1e-9:
        bad.append(tr('Profondeur par passe de {0} mm : plus que la longueur utile de l’outil ({1} mm)').format(
            _n(s.down), _n(tool.cut_length)))
    if s.lift > 0 and s.lift >= s.depth > 0:
        bad.append(tr('Relevage plus grand que la profondeur'))
    return out, bad, s


def sync(dlg, kind: str) -> None:
    """Le formulaire à jour : appelé par `FieldsDialog._changed`, après la visibilité des champs."""
    ui = getattr(dlg, 'troch', None)
    if ui is None:
        return
    on = kind == 'trochoidal'
    ui.tutorial.setVisible(on)
    auto_mode = dlg.widgets['troch_mode'].currentData() != 'manuel'
    ui.info.setVisible(on)
    for w in (ui.recipe_label, ui.recipe_box, ui.fold):
        w.setVisible(on and not auto_mode)
    for w in (ui.material_label, ui.material_box):
        w.setVisible(on)
    ui.more.setVisible(on and not auto_mode and ui.fold.isChecked())
    ui.fold.setArrowType(Qt.ArrowType.DownArrow if ui.fold.isChecked() else Qt.ArrowType.RightArrow)
    if not on:
        return
    by = dlg.widgets['troch_by'].currentData()
    for n, unit in (('troch_pct', 'pct'), ('troch_pitch', 'mm'), ('troch_angle', 'angle')):
        dlg.widgets[n].setVisible(unit == by)
    _sync_material(dlg)
    good, bad, s = results(dlg)
    ui.settings = s
    ui.info.setText('<br>'.join(good + [f'<span style="color:#c92a2a"><b>{t}</b></span>' for t in bad]))
    auto = {}
    op, tool = probe(dlg)
    if s is not None and s.D > 0:                        # ce que donne chaque champ laissé au calcul
        op.troch_pct = op.troch_pitch = op.troch_angle = op.troch_down = 0.0
        free = T.settings(op, tool)
        auto = {'troch_slot': T.WIDTH_RATIO * s.D, 'troch_pct': 100 * free.step / s.D, 'troch_pitch': free.step,
                'troch_angle': free.angle, 'troch_down': free.ap, 'troch_return': s.feed, 'troch_fin_e': 0.02 * s.D,
                'troch_entry_d': 1.9 * s.D if s.entry != 'trou' else 0}
        if s.geom != 'poche' and s.entry != 'trou':
            auto['troch_entry_d'] = min(1.9 * s.D, 2 * (max(s.loop, 0) + s.R))
    ui.auto['troch_by'].setEnabled(dlg.widgets[T.STEP_FIELDS[by]].value() > 0)
    ui.auto['troch_down'].setEnabled(dlg.widgets['troch_down'].value() > 0)
    for n in ('troch_slot', 'troch_pct', 'troch_pitch', 'troch_angle', 'troch_down', 'troch_return', 'troch_fin_e',
              'troch_entry_d'):
        w = dlg.widgets[n]
        v = auto.get(n, 0)
        text = tr('auto : {0}').format(_n(v)) if v > 0 else tr('auto')
        if w.specialValueText() != text:
            w.setSpecialValueText(text)
    for n in ('troch_lift', 'troch_chip'):
        if not dlg.widgets[n].specialValueText():
            dlg.widgets[n].setSpecialValueText(tr('aucun'))
    chip = s is not None and s.chip > 0
    ui.take.setVisible(chip)
    if chip:
        ui.take.setEnabled(s.advice > 0)
        ui.take.setText(tr('Prendre l’avance proposée : {0} mm/min').format(_n(s.advice, 0)) if s.advice > 0 else
                        tr('Avance non proposée : dents ou broche absentes de la fiche de l’outil'))
        ui.take.setToolTip(tr('Copeau × dents × broche, corrigé de l’amincissement : l’avance qui donne ce copeau à '
                              'l’engagement réglé'))


# --- le dessin de la boucle ---------------------------------------------------------------------------
INK, CUT, BACK, HOT = '#1c3d6e', '#e8590c', '#2f9e44', '#c92a2a'


def loop_path(cx, cy, r, step: float, shape: str) -> tuple:
    """(arc de coupe, retour) d'une boucle avalante dont l'axe va vers la droite, en unités de dessin (y vers le
    bas)."""
    b = math.degrees(math.asin(min(1.0, step / (2 * r)))) if r > 0 else 0.0
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    cut, back = QPainterPath(), QPainterPath()
    cut.arcMoveTo(rect, -90 - b)
    cut.arcTo(rect, -90 - b, 180 + 2 * b)
    back.moveTo(cut.currentPosition())
    if shape == 'cercle':
        back.arcTo(rect, 90 + b, 180 - 2 * b)
        back.lineTo(QPointF(cut.elementAt(0).x + step, cut.elementAt(0).y))
    else:
        back.lineTo(QPointF(cut.elementAt(0).x + step, cut.elementAt(0).y))
    return cut, back


def draw_loop(p, box: QRectF, D: float, width: float, step: float, angle: float, shape: str, ink: str = INK,
              matter: str = '#ced4da', free: str = '#ffffff') -> None:
    """La rainure vue de dessus, à l'échelle : la matière, ce qui est dégagé, la boucle en cours (coupe orange, retour
    vert), l'outil et sa part dans la matière (rouge)."""
    R, r = D / 2, max((width - D) / 2, 0.01 * D)
    k = min(box.height() / (width * 1.25), box.width() / (2.4 * D + 2 * r + 2 * step))
    cx, cy = box.left() + box.width() * 0.5, box.center().y()
    p.save()
    p.setClipRect(box)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(matter))
    p.drawRect(box)
    p.setBrush(QColor(free))
    done = QPainterPath()
    done.addRect(QRectF(box.left() - 1, cy - (r + R) * k, cx - step * k - box.left() + 1, 2 * (r + R) * k))
    p.drawPath(done)
    p.drawEllipse(QPointF(cx - step * k, cy), (r + R) * k, (r + R) * k)
    for i in range(1, 7):                                # les boucles d'avant
        p.setPen(QPen(QColor(CUT).lighter(165), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(loop_path(cx - i * step * k, cy, r * k, step * k, shape)[0])
    cut, back = loop_path(cx, cy, r * k, step * k, shape)
    p.setPen(QPen(QColor(CUT), 2))
    p.drawPath(cut)
    p.setPen(QPen(QColor(BACK), 1.6, Qt.PenStyle.DashLine))
    p.drawPath(back)
    x = cx + r * k                                       # l'outil au milieu de la coupe
    p.setPen(QPen(QColor(ink), 1.3))
    p.setBrush(QColor(28, 61, 110, 28))
    p.drawEllipse(QPointF(x, cy), R * k, R * k)
    d = r + step
    c = max(-1.0, min(1.0, ((r + R) ** 2 - d * d - R * R) / (2 * d * R)))
    a = math.degrees(math.acos(c))                       # la matière commence là
    arc = QRectF(x - R * k, cy - R * k, 2 * R * k, 2 * R * k)
    pen = QPen(QColor(HOT), 4)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.drawArc(arc, 0, int(16 * min(a, 180)))             # l'outil monte : seul l'avant coupe
    p.restore()


def paint(illustration, p) -> None:
    """Le schéma du formulaire : la boucle à l'échelle, puis la coupe en profondeur."""
    W, H = illustration.width(), illustration.height()
    ui = getattr(illustration.d, 'troch', None)
    s = getattr(ui, 'settings', None)
    small = p.font()
    p.setPen(QColor('#495057'))
    p.drawText(QRectF(8, 4, W - 16, 18), Qt.AlignmentFlag.AlignLeft, tr('Une boucle, vue de dessus'))
    if s is None or s.D <= 0:
        p.drawText(QRectF(12, 30, W - 24, 60), Qt.TextFlag.TextWordWrap, tr('Choisir un outil'))
        return
    top = QRectF(10, 26, W - 20, H * 0.44)
    if s.error:
        p.setPen(QColor(HOT))
        p.drawText(top, int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap),
                   tr('Rainure trop étroite pour cet outil') if s.loop < 0.03 * s.D else tr('Outil à changer'))
    else:
        width = 2 * (s.loop + s.R)
        draw_loop(p, top, s.D, width, s.step, s.angle, s.shape)
    y = top.bottom() + 6
    fm = p.fontMetrics()
    for color, text in ((CUT, tr('coupe')), (BACK, tr('retour, sans matière')),
                        (HOT, tr('engagement {0}°').format(_n(s.angle, 1)))):
        p.setPen(QPen(QColor(color), 3))
        p.drawLine(QPointF(14, y + 7), QPointF(30, y + 7))
        p.setPen(QColor('#495057'))
        p.setFont(small)
        p.drawText(QRectF(36, y, W - 44, fm.height()), Qt.AlignmentFlag.AlignLeft, text)
        y += fm.height() + 1
    # la profondeur
    sec = QRectF(16, y + 8, W - 32, H - y - 34)
    if sec.height() < 40 or s.depth <= 0:
        return
    k = min((sec.height() - 14) / max(s.depth, 0.1), (sec.width() * 0.8) / max(2 * (s.loop + s.R), 0.1))
    x0, wide = sec.center().x(), 2 * (max(s.loop, 0) + s.R) * k
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#ced4da'))
    p.drawRect(QRectF(sec.left(), sec.top() + 6, sec.width(), s.depth * k + 8))
    p.setBrush(QColor('#ffffff'))
    p.drawRect(QRectF(x0 - wide / 2, sec.top() + 6, wide, s.depth * k))
    p.setPen(QPen(QColor(CUT), 1, Qt.PenStyle.DashLine))
    n = max(1, min(60, math.ceil(s.depth / s.down - 1e-9))) if s.down > 0 else 1
    for i in range(1, n + 1):
        yy = sec.top() + 6 + s.depth * k * i / n
        p.drawLine(QPointF(x0 - wide / 2, yy), QPointF(x0 + wide / 2, yy))
    p.setPen(QColor('#495057'))
    p.drawText(QRectF(8, H - 20, W - 16, 18), Qt.AlignmentFlag.AlignLeft,
               tr('{0} passe(s) de {1} mm').format(n, _n(s.depth / n)))
