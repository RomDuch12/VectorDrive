"""Options de cotation : d'une cote posée (double-clic, aperçu en direct)
ou des prochaines cotes (clic droit sur le bouton Cote, Coter ou Cotation
rapide : flèches, textes, décalages, unités et cotation rapide, gardés dans
le profil ; demande du 02/12)."""
from __future__ import annotations

import copy
import json
from dataclasses import fields

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QLineEdit, QSpinBox, QVBoxLayout)

from ..core import dims as D
from ..i18n import tr

LABELS = {
    'start': 'Symbole au départ', 'end': 'Symbole à l\'arrivée', 'symbol': 'Taille des symboles (mm)',
    'line': 'Ligne de cote', 'outside': 'Longueur à l\'extérieur (mm)', 'ext_lines': 'Lignes d\'attache',
    'ext_beyond': 'Débord au-delà de la ligne de cote (mm)', 'ext_gap': 'Écart à l\'objet coté (mm)',
    'font': 'Police', 'text_height': 'Hauteur du texte (mm)', 'text_offset': 'Écart du texte à la ligne (0 : dans la ligne)',
    'orientation': 'Orientation du texte', 'prefix': 'Préfixe', 'suffix': 'Suffixe', 'unit': 'Unité affichée',
    'decimals': 'Décimales', 'diameter': 'Cote radiale : le diamètre (Ø)',
    'inspect': 'Cote d\'inspection', 'inspect_label': 'Libellé (à gauche de la valeur)',
    'inspect_rate': 'Taux d\'inspection (à droite, ex. 100%)',
    'arrow_angle': 'Ouverture des flèches (°, 0 : celle d’origine)', 'text_pos': 'Position du texte',
    'zeros': 'Zéros de fin (12,50 ; décoché : 12,5)', 'sep': 'Séparateur décimal', 'unit_show': 'Afficher l’unité',
}
CHOICES = {'start': D.SYMBOLS, 'end': D.SYMBOLS, 'line': D.LINES, 'orientation': D.ORIENT, 'unit': D.UNITS,
           'inspect': D.INSPECT, 'text_pos': D.TEXT_POS, 'sep': D.SEPS}
GROUPS = (('Flèches', ('start', 'end', 'symbol', 'arrow_angle', 'line', 'outside')),
          ('Lignes d’attache et décalages', ('ext_lines', 'ext_beyond', 'ext_gap')),
          ('Texte', ('font', 'text_height', 'text_pos', 'text_offset', 'orientation', 'prefix', 'suffix', 'diameter')),
          ('Unités', ('unit', 'unit_show', 'decimals', 'zeros', 'sep')),
          ('Inspection', ('inspect', 'inspect_label', 'inspect_rate')))
#: propres à une cote : ni dans les options des prochaines cotes, ni gardés pour elles
OWN = ('inspect', 'inspect_label', 'inspect_rate')
#: gardés de chaque cote quand les réglages vont aux cotes sélectionnées (un rayon reste un rayon)
KEEP = OWN + ('diameter',)
#: réglages de la cotation rapide (ceux de sa fenêtre, `MainWindow._ask('quick_dims', …)`)
QUICK_KEY = 'cad/quick_dims'
QUICK = {'mode': 'chaine', 'gap': 8.0, 'step': 0.0}
#: réglages des cotes automatiques de Coter (ceux de sa fenêtre, `MainWindow._ask('cotes_auto', …)`)
FRAME_KEY = 'cad/cotes_auto'
FRAME_MODELS = 'cotes_auto/modeles'                      # (`MainWindow.FRAME_DIMS_TEMPLATES`)
FRAME_SIDES = {'h_side': ('dessous', 'dessus'), 'v_side': ('gauche', 'droite')}


def frame_settings(settings) -> dict:
    """Réglages retenus des cotes automatiques (`core.dims.FrameDims`) : largeur, hauteur, leurs côtés, écart au
    cadre, chaque objet à part, diamètre des cercles."""
    v = settings.value(FRAME_KEY, None) if settings is not None else None
    models = settings.value(FRAME_MODELS, {}) if settings is not None else {}
    tpl = v.get('template') if isinstance(v, dict) else None
    if tpl and isinstance(models, dict) and isinstance(models.get(tpl), dict):
        v = {**v, **models[tpl]}                         # le modèle choisi impose les siens (comme Coter)
    out = D.asdict(D.FrameDims())
    for k, d in list(out.items()):
        if not isinstance(v, dict) or k not in v:
            continue
        x = v[k]
        try:
            if isinstance(d, bool):                      # (un INI peut rendre « true » en texte)
                out[k] = x.lower() in ('true', '1') if isinstance(x, str) else bool(x)
            else:
                out[k] = type(d)(x)
        except (TypeError, ValueError):
            pass
    for k, ok in FRAME_SIDES.items():
        out[k] = out[k] if out[k] in ok else ok[0]
    return out


def save_frame(settings, f: dict | None) -> None:
    """Gardés pour Coter ; sans modèle choisi (un modèle imposerait les siens). `f` None : rien de changé."""
    if settings is not None and f:
        last = settings.value(FRAME_KEY, None)
        settings.setValue(FRAME_KEY, {**(last if isinstance(last, dict) else {}), **f, 'template': '', 'save_as': ''})


def quick_settings(settings) -> dict:
    """Réglages retenus de la cotation rapide : mode ('chaine' ou 'base'), distance à l'objet, pas des cotes
    empilées (0 : 2,2 × la hauteur du texte)."""
    v = settings.value(QUICK_KEY, None) if settings is not None else None
    out = dict(QUICK)
    for k, d in QUICK.items():
        try:
            out[k] = type(d)(v[k]) if isinstance(v, dict) and k in v else d
        except (TypeError, ValueError):
            out[k] = d
    if out['mode'] not in ('chaine', 'base'):
        out['mode'] = 'chaine'
    return out


def save_quick(settings, q: dict | None) -> None:
    """Gardés pour la cotation rapide ; `q` None (rien de changé) : rien d'écrit."""
    if settings is not None and q:
        last = settings.value(QUICK_KEY, None)
        settings.setValue(QUICK_KEY, {**(last if isinstance(last, dict) else {}), **q})


def restyled(old: D.DimStyle, new: D.DimStyle, kind: str = '', changed=()) -> D.DimStyle:
    """Les réglages `new` pour une cote (de type `kind`) qui avait `old` : ce qui est propre à elle (inspection,
    diamètre) gardé ; son préfixe et son suffixe aussi, sauf ceux changés dans la fenêtre (`changed`, vides
    compris : on peut les effacer) ; le texte d'un repère (dans son préfixe) toujours."""
    st = copy.deepcopy(new)
    for k in KEEP:
        setattr(st, k, getattr(old, k))
    for k in ('prefix', 'suffix'):
        if kind == 'repere' or k not in changed:
            setattr(st, k, getattr(old, k))
    if kind == 'radiale' and st.text_pos in ('dessus', 'dessous') and old.text_pos in ('dessus', 'dessous'):
        st.text_pos = old.text_pos                       # un côté à la place d'un côté : le sien (même dessin)
    return st


def _saved(settings) -> dict:
    raw = settings.value('cotes/style', '') if settings is not None else ''
    try:
        d = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def default_style(settings, text_height: float | None = None) -> D.DimStyle:
    d = _saved(settings)
    st = D.style_from_dict(d)
    if 'text_height' not in d and text_height:
        st.text_height = float(text_height)
    return st


def save_style(settings, st: D.DimStyle, keep=()) -> None:
    """Tout `st` gardé pour les prochaines cotes, sauf les réglages `keep`, laissés tels qu'ils étaient."""
    if settings is not None:
        old = _saved(settings)
        d = {k: v for k, v in D.asdict(st).items() if k not in OWN and k not in keep}
        settings.setValue('cotes/style', json.dumps({**d, **{k: old[k] for k in keep if k in old}}))


def save_changes(settings, changes: dict) -> None:
    """Seuls les réglages changés dans la fenêtre gardés, les autres tels qu'ils étaient (une hauteur de texte non
    gardée suit toujours celle des options)."""
    new = {k: v for k, v in (changes or {}).items() if k not in OWN}
    if settings is not None and new:                     # rien de changé : rien d'écrit
        settings.setValue('cotes/style', json.dumps({**_saved(settings), **new}))


class DimDialog(QDialog):
    def __init__(self, parent, style: D.DimStyle, *, dim: D.Dim | None = None, on_change=None,
                 quick: dict | None = None, apply_count: int = 0, frame: dict | None = None):
        super().__init__(parent)
        from .fit import no_hscroll
        no_hscroll(self)
        self.setWindowTitle(tr('Options de cotation') if dim is None else tr(D.KINDS.get(dim.kind, 'Cote')))
        self.dim = copy.deepcopy(dim)
        self.style0 = copy.deepcopy(style)
        self.on_change = on_change
        lay = QVBoxLayout(self)
        self.widgets = {}
        if dim is not None:
            g = QGroupBox(tr('Cote'))
            f = QFormLayout(g)
            if dim.kind in ('libre', 'horizontale', 'verticale'):
                k = QComboBox()
                for key in ('libre', 'horizontale', 'verticale'):
                    k.addItem(tr(D.KINDS[key]), key)
                k.setCurrentIndex(max(0, k.findData(dim.kind)))
                k.currentIndexChanged.connect(lambda _i: self._changed())
                f.addRow(tr('Type'), k)
                self.widgets['kind'] = k
            o = QDoubleSpinBox()
            o.setRange(-1e5, 1e5)
            o.setDecimals(3)
            o.setValue(dim.offset)
            o.valueChanged.connect(lambda _v: self._changed())
            f.addRow(tr('Rayon de l\'arc (mm)') if dim.kind in ('angulaire', 'arc') else
                     tr('Débord de la ligne (mm)') if dim.kind == 'radiale' else tr('Position de la ligne de cote (mm)'), o)
            self.widgets['offset'] = o
            lay.addWidget(g)
        grid = QGridLayout()                             # les groupes sur deux colonnes
        lay.addLayout(grid)
        shown = 0
        for title, names in GROUPS:
            if title == 'Inspection' and (dim is None or dim.kind not in D.INSPECTED):
                continue
            g = QGroupBox(tr(title))
            grid.addWidget(g, shown // 2, shown % 2)
            shown += 1
            f = QFormLayout(g)
            for name in names:
                v = getattr(style, name)
                if name in CHOICES:
                    w = QComboBox()
                    for key, text in CHOICES[name].items():
                        if name == 'text_pos' and key in ('dessus', 'dessous') and dim is not None \
                                and dim.kind == 'radiale':
                            continue                     # côtés sans objet pour un rayon
                        w.addItem(tr(text), key)
                    w.setCurrentIndex(max(0, w.findData(v)))
                    w.currentIndexChanged.connect(lambda _i: self._changed())
                elif name == 'font':
                    from PySide6.QtWidgets import QFontComboBox
                    from PySide6.QtGui import QFont
                    w = QFontComboBox()
                    w.setCurrentFont(QFont(v))
                    w.currentFontChanged.connect(lambda _f: self._changed())
                elif isinstance(v, bool):
                    w = QCheckBox()
                    w.setChecked(v)
                    w.toggled.connect(lambda _b: self._changed())
                elif isinstance(v, int):
                    w = QSpinBox()
                    w.setRange(0, 6)
                    w.setValue(v)
                    w.valueChanged.connect(lambda _v: self._changed())
                elif isinstance(v, float):
                    w = QDoubleSpinBox()
                    w.setRange(0.0, 170.0 if name == 'arrow_angle' else 1000.0)
                    w.setDecimals(3)
                    w.setValue(v)
                    w.valueChanged.connect(lambda _v: self._changed())
                else:
                    w = QLineEdit(str(v))
                    w.textChanged.connect(lambda _t: self._changed())
                f.addRow(tr(LABELS[name]), w)
                self.widgets[name] = w
        self.quick = None
        if quick is not None:                            # la cotation rapide : mode, distance à l'objet, pas
            g = QGroupBox(tr('Cotation rapide'))
            f = QFormLayout(g)
            mode = QComboBox()
            for key, text in (('chaine', tr('En chaîne')), ('base', tr('Depuis une ligne de base'))):
                mode.addItem(text, key)
            mode.setCurrentIndex(max(0, mode.findData(quick.get('mode', 'chaine'))))
            f.addRow(tr('Cotes'), mode)
            self.quick = {'mode': mode}
            for key, label in (('gap', tr('Distance de la ligne de cote à l’objet (mm)')),
                               ('step', tr('Pas entre cotes empilées (mm, 0 : 2,2 × la hauteur du texte)'))):
                w = QDoubleSpinBox()
                w.setRange(0.0, 1000.0)
                w.setDecimals(3)
                w.setValue(float(quick.get(key, QUICK[key])))
                f.addRow(label, w)
                self.quick[key] = w
            grid.addWidget(g, shown // 2, shown % 2)
            shown += 1
        self.frame = None
        if frame is not None:                            # les cotes automatiques de Coter (un cadre choisi)
            g = QGroupBox(tr('Cotes automatiques'))
            f = QFormLayout(g)
            self.frame = {}
            for key, label in (('width', tr('Largeur')), ('height', tr('Hauteur'))):
                w = QCheckBox()
                w.setChecked(bool(frame.get(key, True)))
                f.addRow(label, w)
                self.frame[key] = w
            for key, label, items in (('h_side', tr('Largeur placée'), (('dessous', tr('Dessous')),
                                                                         ('dessus', tr('Dessus')))),
                                      ('v_side', tr('Hauteur placée'), (('gauche', tr('À gauche')),
                                                                         ('droite', tr('À droite'))))):
                w = QComboBox()
                for k, text in items:
                    w.addItem(text, k)
                w.setCurrentIndex(max(0, w.findData(frame.get(key))))
                f.addRow(label, w)
                self.frame[key] = w
            w = QDoubleSpinBox()
            w.setRange(-1e7, 1e7)                        # comme la fenêtre de Coter
            w.setDecimals(4)
            w.setValue(float(frame.get('gap', 8.0)))
            f.addRow(tr('Écart au cadre (mm)'), w)
            self.frame['gap'] = w
            for key, label in (('each', tr('Chaque objet coté à part (sinon l\'ensemble)')),
                               ('circles', tr('Diamètre des cercles'))):
                w = QCheckBox()
                w.setChecked(bool(frame.get(key)))
                f.addRow(label, w)
                self.frame[key] = w
            grid.addWidget(g, shown // 2, shown % 2)
            shown += 1
        self.apply_sel = None
        if apply_count:                                  # des cotes choisies : leur appliquer ces réglages
            self.apply_sel = QCheckBox(tr('Appliquer aussi aux {0} cote(s) sélectionnée(s)').format(apply_count))
            lay.addWidget(self.apply_sel)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._sync()
        self.initial = self.style()                      # ce que la fenêtre montre en s'ouvrant (`changed`)
        self.frame0 = self.frame_values()                # (`frame_changed`)
        self.quick0 = self.quick_values()                # (`quick_changed`)

    def style(self) -> D.DimStyle:
        st = copy.deepcopy(self.style0)
        for f in fields(D.DimStyle):
            w = self.widgets.get(f.name)
            if w is None:
                continue
            if isinstance(w, QComboBox) and f.name != 'font':
                setattr(st, f.name, w.currentData())
            elif f.name == 'font':
                setattr(st, f.name, w.currentFont().family())
            elif isinstance(w, QCheckBox):
                setattr(st, f.name, w.isChecked())
            elif isinstance(w, QLineEdit):
                setattr(st, f.name, w.text())
            else:
                setattr(st, f.name, type(getattr(st, f.name))(w.value()))
        if self.dim is not None and self.dim.kind == 'radiale' and st.text_pos == '' \
                and self.style0.text_pos in ('dessus', 'dessous'):
            st.text_pos = self.style0.text_pos           # côté absent du choix d'un rayon : le sien (même dessin)
        return st

    def changed(self) -> dict:
        """Les réglages changés dans la fenêtre depuis son ouverture : {nom : valeur}."""
        now, was = D.asdict(self.style()), D.asdict(self.initial)
        return {k: v for k, v in now.items() if v != was.get(k)}

    def frame_changed(self) -> dict | None:
        """Les réglages des cotes automatiques s'ils ont changé depuis l'ouverture ; None sinon."""
        now = self.frame_values()
        return now if now is not None and now != self.frame0 else None

    def frame_values(self) -> dict | None:
        """Réglages des cotes automatiques de la fenêtre ; None sans eux."""
        if self.frame is None:
            return None
        return {k: (w.isChecked() if isinstance(w, QCheckBox) else w.currentData() if isinstance(w, QComboBox)
                    else float(w.value())) for k, w in self.frame.items()}

    def quick_changed(self) -> dict | None:
        """Les réglages de la cotation rapide s'ils ont changé depuis l'ouverture ; None sinon."""
        now = self.quick_values()
        return now if now is not None and now != self.quick0 else None

    def quick_values(self) -> dict | None:
        """Réglages de la cotation rapide de la fenêtre ; None sans eux."""
        if self.quick is None:
            return None
        return {'mode': self.quick['mode'].currentData(), 'gap': float(self.quick['gap'].value()),
                'step': float(self.quick['step'].value())}

    def value(self) -> D.Dim | None:
        if self.dim is None:
            return None
        d = copy.deepcopy(self.dim)
        d.style = self.style()
        if 'kind' in self.widgets:
            d.kind = self.widgets['kind'].currentData()
        d.offset = self.widgets['offset'].value()
        return d

    def set_field(self, name: str, v) -> None:
        w = self.widgets[name]
        if isinstance(w, QComboBox) and name != 'font':
            w.setCurrentIndex(max(0, w.findData(v)))
        elif isinstance(w, QCheckBox):
            w.setChecked(bool(v))
        elif isinstance(w, QLineEdit):
            w.setText(str(v))
        else:
            w.setValue(v)

    def _sync(self) -> None:
        st = self.style()
        if 'outside' in self.widgets:
            self.widgets['outside'].setEnabled(st.line == 'exterieure')
        for n in ('ext_beyond', 'ext_gap'):
            self.widgets[n].setEnabled(st.ext_lines)
        for n in ('inspect_label', 'inspect_rate'):
            if n in self.widgets:
                self.widgets[n].setEnabled(bool(st.inspect))
        heads = ('pleine', 'ouverte')
        if 'arrow_angle' in self.widgets:
            self.widgets['arrow_angle'].setEnabled(st.start in heads or st.end in heads)
        if 'unit_show' in self.widgets:
            self.widgets['unit_show'].setEnabled(bool(st.unit))
        if 'text_offset' in self.widgets:
            self.widgets['text_offset'].setEnabled(st.text_pos not in ('ligne', 'centre'))

    def _changed(self) -> None:
        self._sync()
        if self.on_change is not None and self.dim is not None:
            try:
                self.on_change(self.value())
            except (ValueError, ZeroDivisionError):
                pass
