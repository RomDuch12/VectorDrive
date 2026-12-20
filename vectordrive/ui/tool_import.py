"""Import d'outils en deux temps : voir d'abord, puis importer ce qu'on a
choisi, là où on le range.

Les outils lus (un ou plusieurs fichiers, ou tout un dossier) s'affichent
dans l'arborescence de leur fichier — dossiers d'une base TypeEdit
compris —, chacun avec sa silhouette et sa fiche. Les doublons sont
repérés : ceux déjà dans Mes outils, et ceux répétés dans l'import même
(une base de plusieurs centaines d'outils en contient souvent). Ils sont
décochés d'office. On coche ce qu'on veut (un dossier coche tout son
contenu), on choisit le dossier où ranger l'import, et on importe la
sélection.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..cam import toollib
from ..i18n import tr

ROLE_TOOL = Qt.ItemDataRole.UserRole
ROLE_FOLDER = Qt.ItemDataRole.UserRole + 1
#: racine de Mes outils (le dossier de l'import y est créé tel quel)
ROOT = ''


class ToolImportDialog(QDialog):
    """`imported` : {dossier: [CamTool]} (toollib.import_tree / import_files) ;
    `library` : Mes outils, pour repérer les doublons."""

    def __init__(self, parent, imported: dict, library: list, notes=(), errors=()):
        super().__init__(parent)
        from .fit import no_hscroll
        no_hscroll(self)
        self.setWindowTitle(tr('Importer des outils'))
        self.setSizeGripEnabled(True)
        avail = self.screen().availableGeometry() if self.screen() is not None else None
        self.resize(min(1100, avail.width() - 40) if avail else 1000, min(720, avail.height() - 60) if avail else 680)
        self.imported = imported
        self.library = list(library)
        self.tools = {t.id: t for ts in imported.values() for t in ts}
        self.dups: dict[str, str] = {}                  # id → raison
        self.updates: dict[str, str] = {}               # id → outil d'un import d'avant qu'il remplace (01/12)
        self.changed: dict = {}                         # id → l'outil de Mes outils dont il est le retour, changé
        batch = list(self.tools.values())
        seen: list = []
        tpls = self._process_templates()
        for ts in imported.values():
            for t in ts:
                from ..cam import tauprocess, tauretour
                old, others = tauprocess.reimport(t, self.library, tpls, batch)
                back = tauprocess.already(t, self.library, batch) if old is None and not others else None
                mine = others[0] if old is None and others else old      # 17/12 : l'outil d'un import d'avant
                again = toollib.find_duplicate(t, self._comparable(t, seen)) if mine is not None else None
                if mine is not None and again is None and tauretour.differences(mine, t):   # aussi ; proposé
                    self.changed[t.id] = mine
                    self.updates[t.id] = tr('diffère de {0} ({1}) : {2}').format(
                        mine.name, toollib.folder_of(mine), self._difference(mine, t))
                    seen.append(t)
                    continue
                d = back or (toollib.find_duplicate(t, self._comparable(t, self.library)) if old is None else None)
                if d is not None and back is None and d.kind == 'laser' and tauprocess.import_keys([t]) \
                        and tauretour.differences(d, t):
                    self.changed[t.id] = d               # un homonyme réglé autrement n'est pas un doublon
                    self.updates[t.id] = tr('diffère de {0} ({1}) : {2}').format(
                        d.name, toollib.folder_of(d), self._difference(d, t))
                    seen.append(t)
                    continue
                again = toollib.find_duplicate(t, self._comparable(t, seen)) if d is None else None
                if d is not None:
                    self.dups[t.id] = tr('déjà dans Mes outils : {0} ({1})').format(d.name, toollib.folder_of(d))
                elif again is not None:                 # répété dans l'import, même s'il en remplace un (01/12)
                    self.dups[t.id] = tr('répété dans l\'import : {0}').format(toollib.folder_of(again))
                elif old is not None:                   # process de TauDrive réimporté : coché, il le remplace
                    self.updates[t.id] = tr('remplace celui d’un import d’avant : {0} ({1})').format(
                        old.name, toollib.folder_of(old))
                seen.append(t)
        lay = QVBoxLayout(self)
        n = len(self.tools)
        head = QLabel(tr('{0} outil(s) lu(s) dans {1} dossier(s), dont {2} doublon(s) (décochés). Cochez ce qu\'il '
                         'faut importer.').format(n, len(imported), len(self.dups)))
        head.setWordWrap(True)
        lay.addWidget(head)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr('Chercher (nom, référence, fabricant, Ø)'))
        self.filter.textChanged.connect(self._filter)
        row.addWidget(self.filter, 1)
        for text, slot in ((tr('Tout cocher'), lambda: self.check_all(True)),
                           (tr('Tout décocher'), lambda: self.check_all(False)),
                           (tr('Décocher les doublons'), self.uncheck_duplicates)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=slot: f())
            row.addWidget(b)
        lay.addLayout(row)
        split = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr('Outil'), 'Ø', tr('Fabricant'), tr('Référence'), tr('Remarque')])
        hh = self.tree.header()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setStretchLastSection(False)
        self.tree.currentItemChanged.connect(self._current)
        split.addWidget(self.tree)
        side = QWidget()
        sl = QVBoxLayout(side)
        self.preview = QLabel()
        from .toollib_dialog import PREVIEW
        self.preview.setFixedSize(*PREVIEW)
        sl.addWidget(self.preview)
        self.card = QLabel()
        self.card.setWordWrap(True)
        self.card.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.card)
        sl.addStretch(1)
        split.addWidget(side)
        split.setSizes([700, 260])
        lay.addWidget(split, 1)
        dest = QHBoxLayout()
        dest.addWidget(QLabel(tr('Ranger dans')))
        self.dest = QComboBox()
        self.dest.setEditable(True)
        self.dest.addItem(tr('(Mes outils, à la racine)'), ROOT)
        for f in toollib.folders(self.library):
            if f != toollib.NO_FOLDER:
                self.dest.addItem('📁 ' + f, f)
        self.dest.setToolTip(tr('Dossier de Mes outils où ranger l\'import ; un nom nouveau crée le dossier'))
        dest.addWidget(self.dest, 1)
        self.keep_tree = QCheckBox(tr('Garder l\'arborescence du fichier'))
        self.keep_tree.setChecked(True)
        self.keep_tree.setToolTip(tr('Décoché : tous les outils cochés vont directement dans le dossier choisi'))
        dest.addWidget(self.keep_tree)
        lay.addLayout(dest)
        self.replace_box = QCheckBox(tr('Outils laser qui diffèrent : remplacer les réglages de ceux de Mes outils '
                                        '(décoché : garder les deux)'))
        self.replace_box.setToolTip(tr('Coché : l’outil de Mes outils prend les réglages du fichier, et garde son '
                                       'dossier, son Ø, sa fiche et son historique. Décoché : l’outil du fichier est '
                                       'ajouté à côté. Pour un outil seulement : ne cocher que lui dans la liste'))
        self.replace_box.setVisible(bool(self.changed))
        lay.addWidget(self.replace_box)
        if notes or errors:
            extra = QLabel('\n'.join([tr('Non lus : {0}').format(len(errors))] * bool(errors) + list(errors)[:4]
                                     + list(notes)[:4]))
            extra.setWordWrap(True)
            extra.setStyleSheet('color: #868e96;')
            lay.addWidget(extra)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.addButton(tr('Importer la sélection'), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.count = QLabel()
        lay.addWidget(self.count)
        self._fill()
        self.tree.itemChanged.connect(lambda *_a: self._update_count())
        self._update_count()

    def _process_templates(self) -> dict:
        """Mes modèles, s'il y a dans l'import des process de TauDrive (`cam.tauprocess`) et dans Mes outils un outil
        importé par la 1.86.0, lié à son modèle (`tauprocess.legacy_templates`) ; sinon {}."""
        from ..cam import tauprocess
        if not tauprocess.import_keys([t for ts in self.imported.values() for t in ts]):
            return {}
        return tauprocess.legacy_templates(self.library)

    @staticmethod
    def _process_name(t):
        """La clé du process d'un outil repris de TauDrive (`tauprocess.key_of`) ; None pour un autre outil."""
        from ..cam import tauprocess
        return tauprocess.key_of(t)

    def _comparable(self, t, pool):
        """Les outils de `pool` dont `t` peut être le doublon (`toollib.find_duplicate`) : deux outils de process de
        TauDrive ne le sont que pour le même process (« Laiton/Poli » et « Inox/Poli » ont le même nom d'outil,
        01/12)."""
        key = self._process_name(t)
        return pool if key is None else [x for x in pool if self._process_name(x) in (None, key)]

    @staticmethod
    def _difference(old, new) -> str:
        """« Puissance 80 → 20 % », deux au plus."""
        from ..cam import tauretour
        bits = [f'{tr(lab)} {a} → {b} {unit}'.strip() for lab, a, b, unit in tauretour.differences(old, new)]
        return ', '.join(bits[:2]) + (' …' if len(bits) > 2 else '')

    def replacing(self) -> dict:
        """{identifiant d'un outil coché: l'outil de Mes outils qui prend ses réglages} ; {} : garder les deux."""
        if not self.replace_box.isChecked():
            return {}
        ids = set(self.checked_ids())
        return {k: x for k, x in self.changed.items() if k in ids}

    def beside(self) -> dict:
        """{identifiant d'un outil coché réglé autrement: l'outil de Mes outils, gardé aussi} : Garder les deux."""
        if self.replace_box.isChecked():
            return {}
        ids = set(self.checked_ids())
        return {k: x for k, x in self.changed.items() if k in ids}

    # --- arbre ---------------------------------------------------------------------------------
    def _folder(self, nodes: dict, name: str) -> QTreeWidgetItem:
        parts = toollib.folder_parts(name) or [name]
        parent = None
        for i, part in enumerate(parts):
            key = toollib.SEP.join(parts[:i + 1])
            it = nodes.get(key)
            if it is None:
                it = nodes[key] = QTreeWidgetItem(['📁 ' + part])
                it.setData(0, ROLE_FOLDER, key)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                it.setCheckState(0, Qt.CheckState.Checked)
                (self.tree.addTopLevelItem(it) if parent is None else parent.addChild(it))
            parent = it
        return parent

    def _fill(self) -> None:
        self.tree.blockSignals(True)
        nodes: dict = {}
        red = QBrush(QColor('#c92a2a'))
        for folder, ts in self.imported.items():
            g = self._folder(nodes, folder)
            for t in ts:
                why = self.dups.get(t.id, '')
                it = QTreeWidgetItem([t.name, f'{t.diameter:g}', t.vendor, t.ref, why or self.updates.get(t.id, '')])
                it.setData(0, ROLE_TOOL, t.id)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Unchecked if why else Qt.CheckState.Checked)
                if why:
                    it.setForeground(4, red)
                g.addChild(it)
        self.tree.expandAll()
        self.tree.blockSignals(False)

    def _tool_items(self):
        from .tree_memory import items                   # (jamais de QTreeWidgetItemIterator : voir `items`)
        return (it for it in items(self.tree) if it.data(0, ROLE_TOOL))

    def check_all(self, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setCheckState(0, state)

    def uncheck_duplicates(self) -> None:
        for it in self._tool_items():
            if it.data(0, ROLE_TOOL) in self.dups:
                it.setCheckState(0, Qt.CheckState.Unchecked)

    def set_checked(self, tool_ids, on: bool = True) -> None:
        ids = set(tool_ids)
        for it in self._tool_items():
            if it.data(0, ROLE_TOOL) in ids:
                it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _filter(self, text: str) -> None:
        q = text.strip().lower()
        for it in self._tool_items():
            t = self.tools[it.data(0, ROLE_TOOL)]
            it.setHidden(bool(q) and q not in f'{t.name} {t.ref} {t.vendor} {t.diameter:g}'.lower())

    def _current(self, it, _prev=None) -> None:
        tid = it.data(0, ROLE_TOOL) if it is not None else None
        t = self.tools.get(tid)
        if t is None:
            self.preview.clear()
            self.card.setText('')
            return
        from .toollib_dialog import silhouette
        self.preview.setPixmap(silhouette(t))
        laser = t.kind == 'laser'                        # ni numéro ni broche : puissance, couple F-T, vitesse
        lines = [f'<b>{t.name}</b>', ('' if laser else f'T{t.number} — ') + f'{tr(t.kind)} Ø {t.diameter:g}']
        if laser:
            from ..cam.model import couple
            lines.append(' — '.join(x for x in (f'{t.power:g} %', f'F-T {couple(t)}' if couple(t) else '',
                                                f'{t.feed:g} mm/min') if x))
        if t.kind == 'conique':
            lines.append(tr('Angle {0:g}°, pointe {1:g} mm').format(t.angle, t.tip))
        if t.ref or t.vendor:
            lines.append(f'{t.vendor} {t.ref}'.strip())
        if not laser and (t.feed or t.spindle):
            lines.append(tr('Avance {0:g} mm/min, broche {1:g} tr/min').format(t.feed, t.spindle))
        if tid in self.dups:
            lines.append(f'<span style="color:#c92a2a">{self.dups[tid]}</span>')
        self.card.setText('<br>'.join(lines))

    def _update_count(self) -> None:
        n = len(self.checked_ids())
        self.count.setText(tr('{0} outil(s) coché(s)').format(n))
        self.ok.setEnabled(n > 0)

    # --- résultat ----------------------------------------------------------------------------------
    def checked_ids(self) -> list[str]:
        return [it.data(0, ROLE_TOOL) for it in self._tool_items() if it.checkState(0) == Qt.CheckState.Checked]

    def destination(self) -> str:
        i = self.dest.currentIndex()
        text = self.dest.currentText().strip()
        if i >= 0 and self.dest.itemText(i) == text:
            return self.dest.itemData(i) or ROOT
        return toollib.join_folder(text.lstrip('📁').strip())

    def chosen(self) -> dict:
        """{dossier de Mes outils: [outils cochés]}."""
        ids = set(self.checked_ids())
        dest = self.destination()
        out: dict = {}
        for folder, ts in self.imported.items():
            keep = [t for t in ts if t.id in ids]
            if not keep:
                continue
            name = toollib.join_folder(dest, folder) if self.keep_tree.isChecked() else (dest or folder)
            out.setdefault(name or toollib.NO_FOLDER, []).extend(keep)
        return out


class ReturnDialog(QDialog):
    """Import direct, sans aperçu, de process de TauDrive revenus réglés autrement (décision du 17/12) : la question
    de l'aperçu, une fenêtre pour tout le lot — la différence de chacun, Remplacer ou Garder les deux par process et
    pour tous. Échap ou Annuler : rien n'est importé."""

    def __init__(self, parent, rows):
        """`rows` : [(identifiant de l'outil importé, son nom et sa différence)]."""
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout, QScrollArea
        self.setWindowTitle(tr('Process revenus de TauDrive'))
        lay = QVBoxLayout(self)
        head = QLabel(tr('{0} process du fichier sont réglés autrement que leur outil de Mes outils. Remplacer : '
                         'l’outil de Mes outils prend les réglages du fichier et garde son dossier, son nom, sa fiche '
                         'et la note écrite ici. Garder les deux : l’outil du fichier est ajouté à côté, dans '
                         'le même dossier.').format(len(rows)))
        head.setWordWrap(True)
        lay.addWidget(head)
        inner = QWidget()
        grid = QGridLayout(inner)
        self.boxes: dict = {}
        for i, (tid, text) in enumerate(rows):
            label = QLabel(text)
            label.setWordWrap(True)
            grid.addWidget(label, i, 0)
            box = QComboBox()
            box.addItem(tr('Garder les deux'), False)
            box.addItem(tr('Remplacer'), True)
            grid.addWidget(box, i, 1, Qt.AlignmentFlag.AlignTop)
            self.boxes[tid] = box
        grid.setColumnStretch(0, 1)
        grid.setRowStretch(len(rows), 1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        lay.addWidget(area, 1)
        line = QHBoxLayout()
        for text, value in ((tr('Tout remplacer'), True), (tr('Tout garder les deux'), False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, v=value: self.set_all(v))
            line.addWidget(b)
        line.addStretch(1)
        lay.addLayout(line)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr('Importer'))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Annuler'))
        bb.accepted.connect(lambda: self.accept())
        bb.rejected.connect(lambda: self.reject())
        lay.addWidget(bb)
        self.resize(760, min(560, 220 + 56 * len(rows)))

    def set_all(self, replace: bool) -> None:
        """« Tout remplacer », « Tout garder les deux »."""
        for box in self.boxes.values():
            box.setCurrentIndex(box.findData(replace))

    def choices(self) -> dict:
        """{identifiant de l'outil importé: vrai pour Remplacer}."""
        return {tid: bool(box.currentData()) for tid, box in self.boxes.items()}
