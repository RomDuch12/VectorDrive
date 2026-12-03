"""Fenêtre « Plaque de reprise : trous de fixation des bruts » (`cam.fixture`, demande du 14/11) : le calque de la
plaque, les bruts (formes choisies ou un calque), les trous de la plaque retenus, les vis par brut, la marge, le
filetage et sa profondeur, le brut retourné ou non pour son taraudage. Le compte des trous suit chaque réglage.
La fiche de la plaque (`cam.fixture.PlateProfile` : filet d'après le Ø dessiné, trou du zéro, espace de travail) est
montrée, et se règle (`PlateProfileDialog`)."""
from __future__ import annotations

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel,
                               QSpinBox, QVBoxLayout)

from ..cam import fixture as FX
from ..i18n import tr

#: retournement du brut pour son taraudage (miroir autour de son centre)
MIRRORS = {'': 'Non, taraudé tel qu\'il est posé', 'x': 'Oui, retourné de gauche à droite',
           'y': 'Oui, retourné de haut en bas'}
#: où vont les vis quand des gravures sont découpées dans le brut (question 45 : selon le cahier des charges du client)
SCREWS = {'': 'Partout sous le brut', 'squelette': 'Dans le squelette, hors de la découpe des gravures',
          'gravures': 'Dans les gravures, taraudées au dos de chacune'}
#: le filet d'un trou de la plaque (fiche de la plaque)
THREAD_RULES = {'': 'La vis passe dans le trou dessiné (Ø 3,2 → M3)',
                'plages': 'Le Ø dessiné donne le filet (Ø 3,2 → M4)'}
#: le coin du trou de zéro
CORNERS = {'haut-gauche': 'En haut à gauche', 'haut-droite': 'En haut à droite', 'bas-gauche': 'En bas à gauche',
           'bas-droite': 'En bas à droite'}


def mm(value: float) -> str:
    """Une cote dans la langue de l'interface (3,5 en français)."""
    return QLocale().toString(float(value), 'g', 6)


def describe_profile(p) -> str:
    """La fiche d'une plaque en une phrase ; « aucune fiche » sans fiche."""
    if p is None or p.empty():
        return tr('Aucune fiche : la vis passe dans le trou dessiné.')
    parts = [tr(THREAD_RULES.get(p.threads, THREAD_RULES['']))]
    if p.ranges:
        parts.append(', '.join(tr('Ø {0} à {1} → {2}').format(mm(lo), mm(hi), t) for lo, hi, t in p.ranges))
    if p.zero_diameter > 0:
        parts.append(tr('zéro au trou Ø {0} {1}').format(mm(p.zero_diameter),
                                                          tr(CORNERS.get(p.zero_corner, CORNERS['haut-gauche'])).lower()))
    b = p.box()
    if b is not None:
        parts.append(tr('espace de travail {0} × {1} × {2}').format(mm(b[2]), mm(b[3]), mm(b[4])))
    return (p.name + ' : ' if p.name else '') + ' ; '.join(parts)


class PlateProfileDialog(QDialog):
    """La fiche d'une plaque de reprise (`cam.fixture.PlateProfile`) : le filet d'après le Ø dessiné, le trou du zéro,
    l'espace de travail au repère du zéro."""

    def __init__(self, parent, profile):
        super().__init__(parent)
        from .fit import release
        release(self)
        self.setWindowTitle(tr('Fiche de la plaque'))
        self.name = profile.name
        self.ranges = list(profile.ranges)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.threads = QComboBox()
        for k, text in THREAD_RULES.items():
            self.threads.addItem(tr(text), k)
        self.threads.setCurrentIndex(max(0, self.threads.findData(profile.threads)))
        form.addRow(tr('Filet des trous'), self.threads)
        self.zero = QDoubleSpinBox()
        self.zero.setRange(0.0, 100.0)
        self.zero.setDecimals(2)
        self.zero.setSpecialValueText(tr('aucun'))
        self.zero.setValue(float(profile.zero_diameter))
        form.addRow(QLabel(tr('Trou du zéro : Ø (mm)')), self.zero)
        self.corner = QComboBox()
        for k, text in CORNERS.items():
            self.corner.addItem(tr(text), k)
        self.corner.setCurrentIndex(max(0, self.corner.findData(profile.zero_corner)))
        form.addRow(tr('Trou du zéro : coin'), self.corner)
        b = profile.box()
        self.has_ws = QCheckBox(tr('Espace de travail (au repère du zéro)'))
        self.has_ws.setChecked(b is not None)
        form.addRow(self.has_ws)
        self.ws = []
        for label, v, lo in ((tr('X mini (mm)'), 0.0, -10000.0), (tr('Y mini (mm)'), 0.0, -10000.0),
                             (tr('Largeur (mm)'), 0.0, 0.0), (tr('Hauteur (mm)'), 0.0, 0.0),
                             (tr('Épaisseur (mm)'), 0.0, 0.0)):
            sp = QDoubleSpinBox()
            sp.setRange(lo, 10000.0)
            sp.setDecimals(3)
            sp.setValue(b[len(self.ws)] if b is not None else v)
            form.addRow(QLabel(label), sp)
            self.ws.append(sp)
        self.has_ws.toggled.connect(lambda on: [sp.setEnabled(on) for sp in self.ws])
        for sp in self.ws:
            sp.setEnabled(b is not None)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def profile(self) -> FX.PlateProfile:
        ws = tuple(float(sp.value()) for sp in self.ws) if self.has_ws.isChecked() else ()
        return FX.PlateProfile(name=self.name, threads=self.threads.currentData() or '', ranges=list(self.ranges),
                               zero_diameter=float(self.zero.value()), zero_corner=self.corner.currentData() or '',
                               workspace=ws)


class FixtureDialog(QDialog):
    """`doc` : le dessin ; `spec` : le dernier réglage (`cam.fixture.Spec`) ; `selection` : les objets choisis (les
    bruts, d'office, s'il y a parmi eux des formes fermées)."""

    def __init__(self, parent, doc, spec: FX.Spec, selection=(), placer=None, settings=None, thickness=None):
        super().__init__(parent)
        from .fit import release
        release(self)                                    # fermée : détruite, pas gardée par son parent
        self.setWindowTitle(tr('Plaque de reprise : trous de fixation des bruts'))
        self.doc = doc
        self.placer, self.settings = placer, settings    # placer(chemin) → calque de la plaque posée, ou None
        self.selection = list(selection or [])
        lay = QVBoxLayout(self)
        intro = QLabel(tr('Les bruts posés sur le dessin de la plaque de reprise y sont vissés par-dessous : sous '
                          'chaque brut, les trous de la plaque qu\'il couvre (à la marge de son bord près) sont les '
                          'places de ses vis. Les plus écartés sont gardés, puis le brut est percé et taraudé à ces '
                          'places. Les trous ajoutés au dessin se déplacent ou s\'effacent ensuite comme les autres '
                          'objets : les opérations les suivent.'))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.plate = QComboBox()
        self.blank_src = QComboBox()
        self._cache: dict = {}
        best, best_n = None, 0
        for L in doc.layers:
            found = FX.plate_holes(L.items, spec.min_diameter, spec.max_diameter)
            self.plate.addItem(tr('{0} ({1} trous)').format(L.name, len(found)), L.id)
            self.blank_src.addItem(L.name, L.id)
            made = bool(L.extra.get(FX.MADE_KEY))       # un calque de trous de fixation déjà ajouté
            rank = (FX.is_plate_layer(L), len(found))    # une plaque posée passe avant les autres calques
            if found and not made and (best is None or rank > best_n):
                best, best_n = L.id, rank
        if best is not None:
            self.plate.setCurrentIndex(self.plate.findData(best))
        plate = self._layer(best)
        sel_blanks = FX.find_blanks(self.selection, plate.items if plate is not None else [], spec.min_diameter,
                                    spec.max_diameter) if self.selection else []
        if sel_blanks:                                   # les formes choisies d'abord
            self.blank_src.insertItem(0, tr('Les formes choisies ({0})').format(len(sel_blanks)), '')
            self.blank_src.setCurrentIndex(0)
        else:                                            # sinon le premier autre calque
            k = next((i for i in range(self.blank_src.count()) if self.blank_src.itemData(i) != best), 0)
            self.blank_src.setCurrentIndex(k)
        form.addRow(tr('Calque de la plaque'), self.plate)
        from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.library = QComboBox()
        for name, path in FX.plate_files(FX.plate_folders(settings)):
            self.library.addItem(name, str(path))
        self.library.setToolTip(tr('Les plaques des dossiers de plaques : le dernier choisi, puis ceux des modules'))
        self.place_btn = QPushButton(tr('Poser'))
        self.place_btn.setToolTip(tr('La plaque sur un calque à elle, verrouillé, jamais usiné : un repère pour poser '
                                     'les bruts'))
        self.place_btn.clicked.connect(lambda: self.place(self.library.currentData()))
        self.other_btn = QPushButton(tr('Autre fichier…'))
        self.other_btn.clicked.connect(lambda: self.place_other())
        h.addWidget(self.library, 1)
        h.addWidget(self.place_btn)
        h.addWidget(self.other_btn)
        form.addRow(tr('Poser une plaque'), row)
        prow = QWidget()                                 # la fiche de la plaque (demande du 02/12)
        ph = QHBoxLayout(prow)
        ph.setContentsMargins(0, 0, 0, 0)
        self.profile_info = QLabel()
        self.profile_info.setWordWrap(True)
        self.profile_btn = QPushButton(tr('Régler…'))
        self.profile_btn.setToolTip(tr('La fiche de la plaque : le filet d’après le Ø dessiné, le trou du zéro, '
                                       'l’espace de travail'))
        self.profile_btn.clicked.connect(lambda: self.edit_profile())
        ph.addWidget(self.profile_info, 1)
        ph.addWidget(self.profile_btn)
        form.addRow(tr('Fiche de la plaque'), prow)
        form.addRow(tr('Bruts'), self.blank_src)
        self.dmin, self.dmax = self._spin(spec.min_diameter, 0.0, 100.0), self._spin(spec.max_diameter, 0.0, 100.0)
        form.addRow(QLabel(tr('Trous de la plaque : Ø de (mm)')), self.dmin)
        form.addRow(QLabel(tr('à (mm)')), self.dmax)
        self.common = QCheckBox(tr('Seulement les trous du diamètre le plus fréquent'))
        self.common.setToolTip(tr('Les autres trous de la plaque (sa fixation sur la table, des alésages) ne sont pas des places de vis'))
        self.common.setChecked(bool(spec.common_only))
        self.common.toggled.connect(lambda _on: self.refresh())
        form.addRow(self.common)
        self.per_blank = QSpinBox()
        self.per_blank.setRange(0, 99)
        self.per_blank.setSpecialValueText(tr('tous'))
        self.per_blank.setValue(spec.per_blank)
        self.per_blank.valueChanged.connect(lambda _v: self.refresh())
        form.addRow(tr('Vis par brut'), self.per_blank)
        self.margin = self._spin(spec.margin, 0.0, 100.0)
        form.addRow(QLabel(tr('Marge au bord du brut (mm)')), self.margin)
        self.screws_in = QComboBox()                     # question 45 : la découpe des gravures ne touche pas les vis
        for k, text in SCREWS.items():
            self.screws_in.addItem(tr(text), k)
        self.screws_in.setToolTip(tr('Des gravures découpées dans le brut (la découpe suit le cadre de chacune) : '
                                     'les vis vont dans le squelette qui reste, ou au dos de chaque gravure, selon '
                                     'le cahier des charges du client'))
        self.screws_in.setCurrentIndex(max(0, self.screws_in.findData(spec.screws_in)))
        self.screws_in.currentIndexChanged.connect(lambda _i: self.refresh())
        form.addRow(tr('Les vis vont'), self.screws_in)
        self.cut_width = self._spin(spec.cut_width, 0.0, 50.0)
        self.cut_width.setToolTip(tr('Autour du cadre de chaque gravure : le Ø de l’outil de découpe'))
        form.addRow(QLabel(tr('Largeur de la découpe des gravures (mm)')), self.cut_width)
        self.thread = QComboBox()
        self.thread.addItem(tr('D\'après les trous de la plaque'), '')
        from ..cam.model import THREADS
        for name in THREADS:
            self.thread.addItem(name, name)
        self.thread.setCurrentIndex(max(0, self.thread.findData(spec.thread)))
        self.thread.currentIndexChanged.connect(lambda _i: self.refresh())
        form.addRow(tr('Filetage'), self.thread)
        if thickness is None:                            # sans réglage FAO : la plaque du dessin
            plate_doc = getattr(doc, 'plate', None)
            thickness = float(getattr(plate_doc, 'thickness', 0.0) or 0.0) if plate_doc is not None else 0.0
        #: l'épaisseur du brut ; 0 : inconnue
        self.thickness = max(0.0, float(thickness))
        self.too_thin = False
        self.auto_depth = QCheckBox(tr('Profondeur d’après l’épaisseur du brut'))
        self.auto_depth.setToolTip(tr('Ce qui reste sous l’usinage de la face, moins 0,5 mm, 6 mm au plus : 3,5 mm pour un brut de 7 mm, 6 mm pour 10 mm. Sans effet tant que l’épaisseur du brut n’est pas connue.'))
        self.auto_depth.setChecked(bool(spec.auto_depth))
        self.auto_depth.toggled.connect(lambda _on: self.refresh())
        form.addRow(self.auto_depth)
        self.machined = self._spin(spec.machined, 0.0, 100.0)
        form.addRow(QLabel(tr('Usiné en face (mm)')), self.machined)
        self._depth_set = float(spec.depth)              # la profondeur réglée à la main, gardée sous la case
        self.depth = self._spin(spec.depth, 0.1, 100.0)
        form.addRow(QLabel(tr('Profondeur taraudée (mm)')), self.depth)
        self.extra = self._spin(spec.extra_drill, 0.0, 50.0)
        form.addRow(QLabel(tr('Perçage plus profond de (mm)')), self.extra)
        self.mirror = QComboBox()
        for k, text in MIRRORS.items():
            self.mirror.addItem(tr(text), k)
        self.mirror.setCurrentIndex(max(0, self.mirror.findData(spec.mirror)))
        self.mirror.currentIndexChanged.connect(lambda _i: self.refresh())
        form.addRow(tr('Brut retourné pour son taraudage'), self.mirror)
        lay.addLayout(form)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.plate.currentIndexChanged.connect(lambda _i: self.refresh())
        self.blank_src.currentIndexChanged.connect(lambda _i: self.refresh())
        self.placement = None
        self._sync_place()
        self.refresh()

    def _spin(self, value: float, lo: float, hi: float) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setDecimals(2)
        sp.setValue(float(value))
        sp.valueChanged.connect(lambda _v: self.refresh())
        return sp

    def place(self, path) -> bool:
        """La plaque `path` posée (par `placer`) : son calque devient celui de la plaque ; faux si rien n'est posé."""
        if not path or self.placer is None:
            return False
        layer = self.placer(str(path))
        if layer is None:
            return False
        found = FX.plate_holes(layer.items, float(self.dmin.value()), float(self.dmax.value()))
        self.plate.addItem(tr('{0} ({1} trous)').format(layer.name, len(found)), layer.id)
        self.blank_src.addItem(layer.name, layer.id)
        self.plate.setCurrentIndex(self.plate.count() - 1)
        self._cache.clear()
        self.refresh()
        return True

    def place_other(self) -> bool:
        """« Autre fichier… » : une plaque choisie dans la fenêtre de fichiers ; son dossier est retenu."""
        from PySide6.QtWidgets import QFileDialog
        folders = FX.plate_folders(self.settings)
        path, _ = QFileDialog.getOpenFileName(self, tr('Plaque de reprise'), str(folders[0]) if folders else '',
                                              tr('Plaques ({0})').format(' '.join('*' + e for e in FX.PLATE_EXTS)))
        if not path:
            return False
        if not self.place(path):
            return False
        import pathlib
        if self.settings is not None:                    # posée : son dossier retenu, la liste relue
            self.settings.setValue(FX.FOLDER_KEY, str(pathlib.Path(path).parent))
            self.library.clear()
            for name, p in FX.plate_files(FX.plate_folders(self.settings)):
                self.library.addItem(name, str(p))
            self.library.setCurrentIndex(max(0, self.library.findData(str(pathlib.Path(path)))))
            self._sync_place()
        return True

    def _layer(self, layer_id):
        return next((L for L in self.doc.layers if L.id == layer_id), None)

    def plate_layer(self):
        return self._layer(self.plate.currentData())

    def profile(self):
        """La fiche de la plaque choisie (`cam.fixture.layer_profile`) ; None : aucune."""
        return FX.layer_profile(self.plate_layer())

    def edit_profile(self, exec_dialog: bool = True, profile=None):
        """« Régler… » : la fiche de la plaque choisie, gardée sur son calque (Ctrl+Z la rend) — et, pour une plaque
        posée d'un fichier, sur le poste à la validation de la fenêtre (OK, `save_profiles` : la fois suivante, elle
        est posée avec ; Annuler n'y écrit rien). Rend la fiche, None si rien n'est changé."""
        import pathlib
        L = self.plate_layer()
        if L is None:
            return None
        if profile is None:
            src = FX.plate_file(L)
            cur = self.profile() or FX.PlateProfile(name=pathlib.Path(src).stem if src else L.name)
            dlg = PlateProfileDialog(self, cur)
            if exec_dialog:
                if not dlg.exec():
                    return None
            profile = dlg.profile()
            if not exec_dialog:
                dlg.deleteLater()
        win = getattr(self.parent(), 'win', None)
        if win is not None and hasattr(win, 'push_undo'):
            win.push_undo(tr('Fiche de la plaque'))
        L.extra[FX.PROFILE_KEY] = profile.to_dict()
        if win is not None:
            win.modified = True
        if FX.plate_file(L):                             # le poste : à la validation seulement
            self.pending_profiles = dict(getattr(self, 'pending_profiles', {}) or {})
            self.pending_profiles[FX.plate_file(L)] = profile
        self.refresh()
        return profile

    def save_profiles(self) -> int:
        """Les fiches réglées par « Régler… » gardées sur le poste (fenêtre validée) ; rend leur nombre."""
        pending = dict(getattr(self, 'pending_profiles', {}) or {})
        self.pending_profiles = {}
        if self.settings is None:
            return 0
        for path, prof in pending.items():
            FX.save_profile(self.settings, path, prof)
        return len(pending)

    def accept(self) -> None:
        self.save_profiles()
        super().accept()

    def skip(self) -> set:
        """Les cercles des bruts (dans le groupe d'un brut) : pas des trous de la plaque."""
        src = self.blank_src.currentData()
        L = self._layer(src) if src else None
        plate = self.plate_layer()
        where = list(self.selection if not src else (L.items if L is not None else []))
        where += list(plate.items) if plate is not None and plate is not L else []   # les alésages posés sur la plaque
        return FX.skip_for(where, self.blanks())

    def blanks(self) -> list:
        """Les bruts de la source choisie (gardés tant que la source, la plaque et les Ø ne changent pas)."""
        src = self.blank_src.currentData()
        plate = self.plate_layer()
        key = (src, plate.id if plate is not None else '', float(self.dmin.value()), float(self.dmax.value()))
        if key not in self._cache:
            if not src:
                items = self.selection
            else:
                L = self._layer(src)
                items = L.items if L is not None else []
            self._cache[key] = FX.find_blanks(items, plate.items if plate is not None else [], key[2], key[3])
        return self._cache[key]

    def spec(self) -> FX.Spec:
        depth = float(self.depth.value()) if self.depth.isEnabled() else self._depth_set
        return FX.Spec(min_diameter=float(self.dmin.value()), max_diameter=float(self.dmax.value()),
                       per_blank=int(self.per_blank.value()), margin=float(self.margin.value()),
                       mirror=self.mirror.currentData() or '', thread=self.thread.currentData() or '',
                       depth=depth, extra_drill=float(self.extra.value()),
                       common_only=self.common.isChecked(), auto_depth=self.auto_depth.isChecked(),
                       machined=float(self.machined.value()), screws_in=self.screws_in.currentData() or '',
                       cut_width=float(self.cut_width.value()))

    def _sync_depth(self) -> None:
        """Sous la case « d'après l'épaisseur », l'épaisseur connue : la profondeur calculée, montrée, non
        modifiable (`too_thin` : rien à tarauder) ; la profondeur réglée à la main est gardée et revient quand la
        case est décochée."""
        on = self.auto_depth.isChecked() and self.thickness > 0
        auto = FX.depth_for(self.thickness, float(self.machined.value())) if on else 0.0
        self.too_thin = on and not auto
        self.depth.blockSignals(True)
        if on:
            if self.depth.isEnabled():
                self._depth_set = float(self.depth.value())
            if auto:
                self.depth.setValue(auto)
        elif not self.depth.isEnabled():
            self.depth.setValue(self._depth_set)
        self.depth.setEnabled(not on)
        self.depth.blockSignals(False)
        self.machined.setEnabled(on)

    def refresh(self) -> None:
        self._sync_depth()
        plate = self.plate_layer()
        self.profile_info.setText(describe_profile(self.profile()) if plate is not None else '')
        self.profile_btn.setEnabled(plate is not None)
        blanks = self.blanks()
        if plate is None or not blanks:
            self.placement = None
            self.info.setText(tr('Choisissez les bruts (formes fermées choisies sur le dessin, ou leur calque) et le '
                                 'calque de la plaque de reprise.'))
            self.ok.setEnabled(False)
            return
        spec = self.spec()
        pl = FX.layout(blanks, plate.items, spec, self.skip(), logos=FX.engraving_items(self.doc),
                       profile=self.profile())
        self.placement = pl
        self.cut_width.setEnabled(bool(spec.screws_in))
        if pl.screws_in == 'gravures' and pl.frames:
            text = tr('{0} gravures : {1} trous de vis, filetage {2}.').format(len(pl.frames), pl.count(),
                                                                          pl.thread or tr('aucun'))
            if pl.bare():
                text += ' ' + tr('{0} gravures sans aucun trou de la plaque dessous (trop petites, ou à déplacer).').format(len(pl.bare()))
        else:
            text = tr('{0} bruts : {1} trous de vis, filetage {2}.').format(len(pl.blanks), pl.count(),
                                                                           pl.thread or tr('aucun'))
            if pl.screws_in == 'squelette' and pl.frames:
                text += ' ' + tr('{0} gravures découpées : les vis restent hors de leur découpe.').format(len(pl.frames))
        if pl.empty() and not (pl.screws_in == 'gravures' and pl.frames):
            text += ' ' + tr('{0} bruts sans aucun trou de la plaque dessous (trop petits, ou à déplacer).').format(
                len(pl.empty()))
        if not pl.count() and spec.common_only:
            text += ' ' + tr('Si les places de vis ne sont pas les trous les plus nombreux de la plaque, décochez « Seulement les trous du diamètre le plus fréquent ».')
        if pl.count() and not pl.thread:
            text += ' ' + tr('Aucun filetage ne passe dans ces trous : choisissez-le.')
        elif pl.count() and self.too_thin:
            text += ' ' + tr('Le brut ({0} mm) est trop mince pour être taraudé sous {1} mm usinés en face : décochez la profondeur d’après l’épaisseur pour la régler à la main.').format(mm(self.thickness), mm(spec.machined))
        elif pl.count() and FX.predrilled(pl.thread):
            text += ' ' + tr('{0} : perçage à la fraise à {1} mm, puis taraudage à {2} mm.').format(
                pl.thread, mm(spec.drill_on(self.thickness)), mm(spec.depth_on(self.thickness)))
        elif pl.count():
            text += ' ' + tr('{0} : une seule opération à {1} mm, la fraise à fileter perce.').format(
                pl.thread, mm(spec.depth_on(self.thickness)))
        self.extra.setEnabled(not pl.thread or FX.predrilled(pl.thread))     # pas de perçage à part sous M6
        self.info.setText(text)
        self.ok.setEnabled(bool(pl.count() and pl.thread and not self.too_thin))

    def _sync_place(self) -> None:
        self.place_btn.setEnabled(self.placer is not None and self.library.count() > 0)
        self.other_btn.setEnabled(self.placer is not None)
