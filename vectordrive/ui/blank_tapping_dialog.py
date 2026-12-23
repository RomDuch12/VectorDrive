"""Fenêtre « Plaque de reprise : taraudage des bruts » (`cam.blank_tapping`, demande du 02/12) : la plaque, les bruts,
les pièces posées sur eux ; les vis sous chaque pièce, un programme de taraudage par motif de trous au repère du brut
(retourné, couché d'un quart de tour s'il est posé en hauteur), la profondeur bornée par l'épaisseur des bruts, la
fiche de l'opérateur. Les programmes sont écrits par le module de la machine (`blank_tapping.writers`) ; la fiche
s'enregistre en page HTML ou en texte. Le choix gardé dans le dessin s'annule (Ctrl+Z)."""
from __future__ import annotations

from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..cam import blank_tapping as BT
from ..cam import fixture as FX
from ..i18n import tr
from .fixture_dialog import MIRRORS, describe_profile, mm


class BlankTappingDialog(QDialog):
    """`doc` : le dessin ; `settings` : les réglages du poste (le dernier réglage, le dernier dossier) ; `thickness` :
    l'épaisseur des bruts (0 : inconnue) ; le parent (le panneau FAO) donne la fenêtre principale (`parent.win`) :
    pas d'annulation, dessin marqué modifié."""

    #: réglage : le dernier réglage (`TapSpec`, JSON) et le dernier dossier des programmes
    SPEC_KEY = 'fao/taraudage_bruts'
    FOLDER_KEY = 'fao/taraudage_bruts_dossier'

    def __init__(self, parent, doc, settings=None, thickness: float = 0.0):
        super().__init__(parent)
        from .fit import release
        release(self)
        self.setWindowTitle(tr('Plaque de reprise : taraudage des bruts'))
        self.doc, self.settings = doc, settings
        self.win = getattr(parent, 'win', None)
        self.stored = False                              # le choix a été gardé dans le dessin
        self.written: list = []                          # les programmes écrits
        self.current = None
        spec = self._last_spec()
        if thickness and float(thickness) > 0:           # l'épaisseur du dessin, connue : toujours elle (jamais celle
            spec.thickness = float(thickness)            # retenue d'un autre travail)
        lay = QVBoxLayout(self)
        intro = QLabel(tr('Chaque pièce posée sur un brut y reste vissée une fois découpée : une ou deux vis selon sa '
                          'taille, aux trous de la plaque qu’elle couvre. Les vis sont regroupées par brut, au repère '
                          'du brut (son centre), tel qu’il est taraudé : retourné, et couché d’un quart de tour s’il '
                          'est posé en hauteur. Les bruts aux mêmes trous ont le même programme.'))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        plate0, blanks0, pieces0 = BT.layers_of(doc)
        self.plate, self.blank_src, self.piece_src = QComboBox(), QComboBox(), QComboBox()
        best, best_rank = None, None
        for L in doc.layers:
            n = len(FX.plate_holes(L.items, spec.min_diameter, spec.max_diameter))
            self.plate.addItem(tr('{0} ({1} trous)').format(L.name, n), L.id)
            self.blank_src.addItem(L.name, L.id)
            self.piece_src.addItem(L.name, L.id)
            rank = (FX.is_plate_layer(L), n)
            if n and not L.extra.get(FX.MADE_KEY) and (best_rank is None or rank > best_rank):
                best, best_rank = L.id, rank
        plate_id = plate0.id if plate0 is not None else best
        self._select(self.plate, plate_id)
        guess_b, guess_p = self._guess(plate_id)
        self._select(self.blank_src, blanks0.id if blanks0 is not None else guess_b)
        self._select(self.piece_src, pieces0.id if pieces0 is not None else guess_p)
        form.addRow(tr('Calque de la plaque'), self.plate)
        self.profile_info = QLabel()
        self.profile_info.setWordWrap(True)
        form.addRow(tr('Fiche de la plaque'), self.profile_info)
        form.addRow(tr('Calque des bruts'), self.blank_src)
        form.addRow(tr('Calque des pièces'), self.piece_src)
        self.margin = self._spin(spec.margin, 0.0, 50.0)
        form.addRow(QLabel(tr('Marge au bord de la pièce (mm)')), self.margin)
        self.two_from = self._spin(spec.two_from, 0.0, 1000.0)
        self.two_from.setToolTip(tr('Une pièce dont le grand côté a au moins ceci prend deux vis, sinon une'))
        form.addRow(QLabel(tr('Deux vis à partir de (mm)')), self.two_from)
        self.entraxe = self._spin(spec.entraxe, 0.0, 1000.0)
        self.entraxe.setSpecialValueText(tr('les plus écartées'))
        self.entraxe.setToolTip(tr('Deux vis : l’entraxe cherché d’abord, le même d’un brut à l’autre (un seul '
                                   'programme pour des bruts différents)'))
        form.addRow(QLabel(tr('Entraxe des deux vis (mm)')), self.entraxe)
        self.mirror = QComboBox()
        for k, text in MIRRORS.items():
            self.mirror.addItem(tr(text), k)
        self._select(self.mirror, spec.mirror)
        form.addRow(tr('Brut retourné pour son taraudage'), self.mirror)
        self.rotate = QCheckBox(tr('Brut posé en hauteur : taraudé couché, grand côté en X (quart de tour)'))
        self.rotate.setChecked(bool(spec.rotate))
        form.addRow(self.rotate)
        self.thread = QComboBox()
        self.thread.addItem(tr('D\'après les trous de la plaque'), '')
        from ..cam.model import THREADS
        for name in THREADS:
            self.thread.addItem(name, name)
        self._select(self.thread, spec.thread)
        form.addRow(tr('Filetage'), self.thread)
        self.thickness = self._spin(spec.thickness, 0.0, 1000.0)
        self.thickness.setSpecialValueText(tr('inconnue'))
        self.thickness.setToolTip(tr('L’épaisseur des bruts (pas celle de la plaque de reprise) : la profondeur '
                                     'taraudée en garde 0,5 mm, le taraudage ne débouche pas'))
        form.addRow(QLabel(tr('Épaisseur des bruts (mm)')), self.thickness)
        self.auto_depth = QCheckBox(tr('Profondeur d’après l’épaisseur du brut'))
        self.auto_depth.setChecked(bool(spec.auto_depth))
        form.addRow(self.auto_depth)
        self.machined = self._spin(spec.machined, 0.0, 100.0)
        form.addRow(QLabel(tr('Usiné en face (mm)')), self.machined)
        self.depth = self._spin(spec.depth, 0.5, 100.0)
        form.addRow(QLabel(tr('Profondeur taraudée (mm)')), self.depth)
        lay.addLayout(form)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.jobs = self._table([tr('Programme'), tr('Format'), tr('Fois'), tr('Trous (repère du brut)')])
        lay.addWidget(self.jobs)
        self.sheet = self._table([tr('Programme'), tr('Brut'), tr('Rangée'), tr('Orientation'), tr('Vis')])
        lay.addWidget(self.sheet, 1)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.writer = QComboBox()
        for key, label, _fn in BT.writers():
            self.writer.addItem(tr(label), key)
        self.write_btn = QPushButton(tr('Écrire les programmes…'))
        self.save_btn = QPushButton(tr('Enregistrer la fiche…'))
        h.addWidget(self.writer, 1)
        h.addWidget(self.write_btn)
        h.addWidget(self.save_btn)
        lay.addWidget(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        # tous les champs faits : les signaux branchés (aucun ne joue sur un champ pas encore créé)
        for sp in (self.margin, self.two_from, self.entraxe, self.thickness, self.machined, self.depth):
            sp.valueChanged.connect(lambda _v: self.refresh())
        for c in (self.plate, self.blank_src, self.piece_src, self.mirror, self.thread):
            c.currentIndexChanged.connect(lambda _i: self.refresh())
        for b in (self.rotate, self.auto_depth):
            b.toggled.connect(lambda _on: self.refresh())
        self.write_btn.clicked.connect(lambda: self.write_programs())
        self.save_btn.clicked.connect(lambda: self.save_sheet())
        self.refresh()

    # -------------------------------------------------------------- réglages
    def _last_spec(self) -> BT.TapSpec:
        """Le réglage gardé dans le dessin, sinon le dernier du poste — sans son épaisseur (celle des bruts d'un autre
        travail)."""
        import json
        d = BT.stored(self.doc).get('spec')
        if not isinstance(d, dict) and self.settings is not None:
            try:
                d = json.loads(str(self.settings.value(self.SPEC_KEY, '') or '{}'))
            except (TypeError, ValueError):
                d = {}
            if isinstance(d, dict):
                d.pop('thickness', None)
        return BT.TapSpec.from_dict(d if isinstance(d, dict) else {})

    def _guess(self, plate_id):
        """(calque des bruts, calque des pièces) d'office : parmi les calques non vides, hors plaques, celui dont le
        nom dit « brut », puis celui qui dit « pièce » ou « découpe » ; sinon les premiers, dans l'ordre."""
        import unicodedata

        def fold(s):
            return ''.join(c for c in unicodedata.normalize('NFD', str(s).lower()) if not unicodedata.combining(c))
        cand = [L for L in self.doc.layers if L.id != plate_id and L.items and not FX.is_plate_layer(L)
                and not L.extra.get(FX.MADE_KEY)]
        b = next((L for L in cand if 'brut' in fold(L.name)), cand[0] if cand else None)
        rest = [L for L in cand if L is not b]
        p = next((L for L in rest if 'piece' in fold(L.name) or 'decoup' in fold(L.name)), rest[0] if rest else None)
        return (b.id if b is not None else None), (p.id if p is not None else None)

    @staticmethod
    def _select(combo, data) -> None:
        k = combo.findData(data) if data is not None else -1
        if k >= 0:
            combo.setCurrentIndex(k)

    @staticmethod
    def _spin(value: float, lo: float, hi: float) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setDecimals(3)
        sp.setValue(float(value))
        return sp

    @staticmethod
    def _table(head) -> QTableWidget:
        t = QTableWidget(0, len(head))
        t.setHorizontalHeaderLabels(head)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setStretchLastSection(True)
        return t

    def _layer(self, combo):
        lid = combo.currentData()
        return next((L for L in self.doc.layers if L.id == lid), None)

    def layers(self):
        """(calque de la plaque, des bruts, des pièces) choisis."""
        return self._layer(self.plate), self._layer(self.blank_src), self._layer(self.piece_src)

    def spec(self) -> BT.TapSpec:
        return BT.TapSpec(margin=float(self.margin.value()), two_from=float(self.two_from.value()),
                          entraxe=float(self.entraxe.value()), mirror=self.mirror.currentData() or '',
                          rotate=self.rotate.isChecked(), thread=self.thread.currentData() or '',
                          depth=float(self.depth.value()), thickness=float(self.thickness.value()),
                          auto_depth=self.auto_depth.isChecked(), machined=float(self.machined.value()))

    # -------------------------------------------------------------- le plan
    def plan(self):
        """Le plan d'après le choix ; None : il manque la plaque ou les bruts."""
        plate, blanks, pieces = self.layers()
        if plate is None or blanks is None or blanks is plate:
            return None
        return BT.plan_layers(plate, blanks, pieces if pieces is not plate else None, self.spec())

    def refresh(self) -> None:
        auto = self.auto_depth.isChecked() and self.thickness.value() > 0
        self.depth.setEnabled(not auto)                  # d'après l'épaisseur : calculée
        self.machined.setEnabled(self.thickness.value() > 0)   # la face usinée borne aussi la profondeur réglée
        plate = self._layer(self.plate)
        self.profile_info.setText(describe_profile(FX.layer_profile(plate)) if plate is not None else '')
        p = self.current = self.plan()
        self.jobs.setRowCount(0)
        self.sheet.setRowCount(0)
        if p is None or not p.jobs:
            self.info.setText(tr('Choisissez le calque de la plaque, celui des bruts et celui des pièces posées sur '
                                 'les bruts.') if p is None else
                              ' '.join([tr('Aucun trou de la plaque sous les bruts.')] + BT.warnings(p, mm)))
            self._sync_buttons()
            return
        text = tr('{0} programmes, {1} bruts, {2} vis {3}.').format(len(p.jobs), p.blanks(), p.screws(),
                                                                    p.thread or tr('aucun'))
        if not p.too_thin():
            text += ' ' + tr('Taraudage à {0} mm.').format(mm(p.depth))
        self.info.setText(' '.join([text] + BT.warnings(p, mm)))
        for r in BT.job_rows(p, mm):
            self._row(self.jobs, [r['program'], r['format'], str(r['runs']), r['holes']])
        for r in BT.sheet_rows(p, mm):
            self._row(self.sheet, [r['program'], r['blank'], r['row'], r['orientation'], str(r['screws'])])
        self.jobs.resizeColumnsToContents()
        self.sheet.resizeColumnsToContents()
        self._sync_buttons()

    @staticmethod
    def _row(table, cells) -> None:
        k = table.rowCount()
        table.insertRow(k)
        for c, text in enumerate(cells):
            table.setItem(k, c, QTableWidgetItem(text))

    def _sync_buttons(self) -> None:
        ok = self.current is not None and bool(self.current.jobs)
        self.write_btn.setEnabled(ok and bool(self.current.thread) and not self.current.too_thin()
                                  and self.writer.count() > 0)
        self.writer.setEnabled(self.writer.count() > 0)
        self.save_btn.setEnabled(ok)
        if not self.writer.count():
            self.write_btn.setToolTip(tr('Aucun module de machine n’écrit ces programmes : la fiche seulement.'))

    def keep(self) -> str:
        """Le choix gardé dans le dessin (une gamme refait le plan sans fenêtre ; Ctrl+Z le retire, le dessin est
        marqué modifié) et le réglage sur le poste. Une épaisseur tapée autre que celle du dessin va dans le dessin
        (`blank_tapping.set_blank_thickness`, même pas d'annulation) : la gamme et la fois suivante la reprennent. Rend
        le message à ajouter ('' : rien de tel)."""
        import json
        plate, blanks, pieces = self.layers()
        spec = self.spec()
        choice = {'plaque': getattr(plate, 'id', ''), 'bruts': getattr(blanks, 'id', ''),
                  'pieces': getattr(pieces, 'id', ''), 'spec': spec.to_dict()}
        real = BT.blank_thickness(self.doc)
        src = BT.thickness_source(self.doc)
        retype = bool(src) and spec.thickness > 0 and abs(spec.thickness - real) > 1e-6
        note = ''
        if BT.stored(self.doc) != choice or retype:
            if self.win is not None:
                keys = (BT.STORE_KEY,) + (('fao',) if retype and src == 'brut' else ())   # le brut 2D : dans 'fao'
                self.win.push_undo(tr('Taraudage des bruts'), keys=keys)
            BT.store(self.doc, plate, blanks, pieces, spec)
            if retype and BT.set_blank_thickness(self.doc, spec.thickness):
                note = tr('Épaisseur des bruts du dessin mise à {0} mm.').format(mm(spec.thickness))
            if self.win is not None:
                self.win.modified = True
        self.stored = True
        if self.settings is not None:                    # le poste : jamais l'épaisseur (propre à ce travail)
            d = spec.to_dict()
            d.pop('thickness', None)
            self.settings.setValue(self.SPEC_KEY, json.dumps(d))
        return note

    # -------------------------------------------------------------- écrire
    def _ask_overwrite(self, paths) -> bool:
        """Des programmes déjà là, différents : les remplacer ?"""
        import pathlib
        from PySide6.QtWidgets import QMessageBox
        names = ', '.join(pathlib.Path(x).name for x in paths)
        got = QMessageBox.question(self, tr('Programmes de taraudage'),
                                   tr('Ces programmes existent déjà, différents : {0}. Les remplacer ?').format(names))
        return got == QMessageBox.StandardButton.Yes

    def write_programs(self, folder: str | None = None, key: str | None = None, confirm=None) -> list:
        """Les programmes écrits dans `folder` (demandé sinon) par l'écriture `key` (celle choisie sinon) ; un
        programme déjà là et différent : `confirm(chemins)` (sinon la question) dit s'il est remplacé. Rend les
        chemins écrits."""
        p = self.current
        if p is None or not p.jobs or p.too_thin():
            return []
        key = key or self.writer.currentData()
        fn = next((f for k, _lab, f in BT.writers() if k == key), None)
        if fn is None:
            return []
        from . import write_window as WW
        cam = getattr(self.win, 'cam_panel', None)
        if folder is None and cam is not None and WW.wanted():       # dossier et remplacement dans la même fenêtre
            return WW.write_tapping(cam, self, key)
        if folder is None:
            from PySide6.QtWidgets import QFileDialog
            folder = QFileDialog.getExistingDirectory(self, tr('Dossier des programmes de taraudage'),
                                                      self._last_folder())
            if not folder:
                return []
        try:
            paths = [str(x) for x in (fn(p, folder, self.spec(), confirm=confirm or self._ask_overwrite) or [])]
        except Exception as ex:                          # noqa: BLE001 — l'écriture d'un module : dite, pas fatale
            self.info.setText(tr('Programmes non écrits : {0}').format(ex))
            return []
        if not paths:
            self.info.setText(tr('Rien n’est écrit : les programmes déjà là sont gardés.'))
            return []
        if self.settings is not None:
            self.settings.setValue(self.FOLDER_KEY, str(folder))
        note = self.keep()
        self.written = paths
        self.info.setText(' '.join(x for x in (tr('{0} programmes écrits dans {1}.').format(len(paths), folder), note)
                                   if x))
        return paths

    def _last_folder(self) -> str:
        return str(self.settings.value(self.FOLDER_KEY, '') or '') if self.settings is not None else ''

    def sheet_path(self) -> str:
        """Le nom proposé pour la fiche : dans le dossier des programmes (le dernier), sinon celui du dessin."""
        import pathlib
        name = tr('taraudage des bruts.html')
        folder = self._last_folder()
        if not folder:
            src = str(getattr(self.doc, 'source_path', '') or '')
            folder = str(pathlib.Path(src).parent) if src else ''
        return str(pathlib.Path(folder) / name) if folder else name

    def save_sheet(self, path: str | None = None) -> str:
        """La fiche de l'opérateur enregistrée (HTML, ou texte pour un .txt) ; rend le chemin ('' : rien)."""
        import pathlib
        p = self.current
        if p is None or not p.jobs:
            return ''
        if path is None:
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getSaveFileName(self, tr('Fiche de l’opérateur'), self.sheet_path(),
                                                  tr('Page HTML (*.html);;Texte (*.txt)'))
            if not path:
                return ''
        target = pathlib.Path(path)
        text = BT.sheet_text(p, mm) if target.suffix.lower() == '.txt' else BT.sheet_html(p, mm)
        from ..io.registry import write_whole_text
        try:
            write_whole_text(target, text)
        except OSError as ex:                            # dossier en lecture seule, fichier ouvert ailleurs…
            self.info.setText(tr('Fiche non enregistrée : {0}').format(ex))
            return ''
        note = self.keep()
        self.info.setText(' '.join(x for x in (tr('Fiche enregistrée : {0}').format(target.name), note) if x))
        return str(target)
