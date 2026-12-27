"""La fenêtre d'écriture des programmes machine : une seule, à la taille de la fenêtre principale (demande du 22/12 :
« Réunir les popups successives en une vue d'ensemble interactive […] info opés non actives, barres de chargement,
demande chemin en champ, info post-traitement »).

À gauche les opérations et leur état — inactives comprises, à activer là ; à droite le contrôle avant l'écriture, puis,
au même endroit, le compte rendu ; dessous le fichier (un champ, « Parcourir… »), les fichiers qui seront écrits, une
barre par étape (calcul, contrôle, écriture) et les questions, dans un bandeau.

Le programme n'est pas fait ici : la fenêtre conduit le même moteur que les questions une par une (`Popups`) —
`cam_panel._post_prepare`, `preflight_data`, `_post_write` — et lui répond (`ask`). Rien n'est écrit avant « Écrire le
programme » ; fermer ou annuler n'écrit rien. Les calculs passent par `ui.progress.run`, dont la fenêtre montre
l'avancement (`progress.HOSTS`) : l'interface reste vivante, « Annuler » répond.

    from . import write_window as WW
    if WW.wanted(window):
        WW.write_program(cam_panel)

Chaque écriture est une `Source` : `prepare(win)` rend un `Job`, `write(win, job, chemin)` l'écrit. L'export propre
d'une machine (plugin, `Api.add_post_export`) peut donner son dossier au champ de la fenêtre par l'attribut
`dossier_ecriture` de sa fonction : `f(panneau)` le rend, `f(panneau, dossier)` le change.
"""
from __future__ import annotations

import contextvars
import html
import os
import pathlib
from dataclasses import dataclass, field

from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPalette, QWindow
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
                               QSplitter, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout)

from ..core.progress import Cancelled
from ..i18n import tr
from . import progress, words

STEPS = ('calcul', 'controle', 'ecriture')
#: caractères qu'un nom de fichier Windows refuse
BAD = '<>:"|?*'


def wanted(window: bool | None = None) -> bool:
    """La fenêtre d'écriture plutôt que les questions une par une ? `window` : la réponse ; None : oui, sauf hors écran
    (une fenêtre modale y attendrait sans fin) et hors du fil de l'interface."""
    if window is not None:
        return bool(window)
    import threading
    return QGuiApplication.platformName() != 'offscreen' and threading.current_thread() is threading.main_thread()


class Popups:
    """Les questions une par une, dans leurs fenêtres : ce que faisait l'écriture avant le 22/12."""

    def __init__(self, cam):
        self.cam = cam

    def inform(self, title: str, text: str) -> None:
        QMessageBox.information(self.cam, title, text)

    def warn(self, title: str, text: str) -> None:
        QMessageBox.warning(self.cam, title, text)

    def nothing(self) -> None:
        """Rien à écrire : le panneau le dit déjà."""

    def work(self, _title: str, fn):
        return fn()

    def save(self, fn):
        return fn()

    def retouch(self, text: str, choices: tuple) -> str:
        return self.cam._retouch_dialog(text, choices)

    def replace(self, _out, results, others: list, joined: list) -> bool:
        """Remplacer les fichiers qui existent ? (celui qu'on a choisi : déjà confirmé par la fenêtre du système)"""
        return not (others and (len(results) > 1 or joined)) or QMessageBox.question(
            self.cam, tr('Programme machine'), tr('Ces fichiers existent déjà. Les remplacer ?') + '\n\n'
            + '\n'.join(others[:20])) == QMessageBox.StandardButton.Yes

    def report(self, title: str, text: str, path):
        from .reveal import done_message
        return done_message(self.cam, title, text, path)


#: pendant un calcul de la fenêtre : (dessin, tous ses parcours calculés) — un post de plugin les lit ici, jamais dans
#: les fenêtres, qu'on ne touche pas hors du fil de l'interface
KNOWN = contextvars.ContextVar('parcours_connus', default=None)


@dataclass
class Job:
    """Une écriture prête : ce que la fenêtre montre, et de quoi l'écrire."""
    payload: object = None
    start: str = ''                                      # le chemin proposé
    ext: str = ''
    pick: str = 'fichier'                                # 'fichier', 'dossier', '' : pas de choix (`start` montré)
    data: object = None                                  # `cam_panel.preflight_data`, None : rien à contrôler
    names: object = None                                 # f(chemin) → [chemins qui seront écrits], None : pas connus
    notes: list = field(default_factory=list)            # à lire avant d'écrire
    kind: str = ''


def memory_key() -> str:
    """La même mémoire de dossier que la fenêtre « Enregistrer » du post-traitement (`ui.pathmemory`)."""
    import hashlib
    where = 'vectordrive.ui.cam_panel.CamPanel.post_process|save|' + tr('Programme machine')
    return hashlib.sha1(where.encode('utf-8')).hexdigest()[:16]


def proposed(cam, start: str) -> str:
    """Le chemin que la fenêtre « Enregistrer » aurait proposé pour `start` (dossier retenu…)."""
    from . import pathmemory
    try:
        return str(pathlib.Path(pathmemory.propose(memory_key(), start, 'save', cam.win.settings)))
    except Exception:                                    # noqa: BLE001 — sans mémoire : tel quel
        return start


# --- les écritures ---------------------------------------------------------------------------------------------------
class Source:
    """Une sorte d'écriture : `prepare(win)` → `Job` ou None (dit par `win`), `write(win, job, chemin)` → vrai si c'est
    écrit."""
    toggles = True                                       # les opérations s'activent dans la fenêtre
    show_ops = True

    def __init__(self, cam, title: str, go: str = ''):
        self.cam, self.title, self.go = cam, title, go or tr('Écrire le programme')
        self.dates = []

    def dates_notes(self) -> list:
        """Les dates remises au jour ou restées d'avant (`cam_panel.dates_note`), redites après chaque « Recalculer » ;
        puis la date écrite (23/12)."""
        for line in self.cam.dates_note().split('\n'):
            if line and line not in self.dates:
                self.dates.append(line)
        return self.dates + [x for x in (self.cam.dates_written(),) if x]

    def prepare(self, win):
        raise NotImplementedError

    def write(self, win, job, path: str) -> bool:
        raise NotImplementedError


class Program(Source):
    """« Post-traitement » : le programme machine du dessin."""

    def __init__(self, cam, choice=None, retouch=None):
        super().__init__(cam, tr('Écrire le programme'))
        self.choice, self.retouch = choice, retouch

    def prepare(self, win):
        cam = self.cam
        layer = cam.retouched_layer() if self.choice != 'refaire' else None
        if layer is not None:                            # programme U01 dont le calque a été retouché
            from .u01_dialog import ask_write_text
            if self.choice is None:
                self.choice = win.ask(ask_write_text(), [
                    ('calque', tr('Écrire le texte du calque')), ('refaire', tr('Refaire le programme')),
                    ('', tr('Annuler'))])
            if self.choice == 'calque':
                start, ext = cam.layer_start(layer)
                return Job(layer, start, ext, kind='calque', names=lambda out: [out], notes=[
                    tr('Le texte du calque « {0} » est écrit tel quel.').format(layer.name)])
            if self.choice != 'refaire':
                self.choice = None
                win.say(tr('Rien n’est écrit.'))
                return None
        retouch, self.retouch = self.retouch, None       # la réponse ne vaut que pour ces parcours-là
        got = cam._post_prepare(win, retouch)
        if got is None:
            return None
        win.step('controle')
        data = cam.preflight_data(got.tps, got.probe.warnings, got.probe.files) if got.tps else None
        job = Job(got, '', got.probe.extension, data=data, notes=self.dates_notes())
        if got.mine_note:
            job.notes.append(got.mine_note)
        if got.plan:
            job.notes.append(tr('Le programme a été retouché à la main : la retouche est écrite telle quelle.'))
        special = cam.special_export(got.key)
        if special is not None:                          # la machine a son propre export : son dossier, s'il le donne
            folder = getattr(special, 'dossier_ecriture', None)
            job.kind, job.pick = 'machine', 'dossier' if folder is not None else ''
            job.start = str(folder(cam) or '') if folder is not None else ''
            job.notes.append(tr('Cette machine a son propre export : il écrit ses fichiers lui-même.'))
            return job
        return self._ordinary(job)

    def _ordinary(self, job):
        job.kind, job.pick, job.start = '', 'fichier', proposed(self.cam, self.cam._post_start(job.payload))
        job.names = self._names(job.payload)
        return job

    def _names(self, got):
        """Les fichiers qui seront écrits, d'après le premier programme et les groupes."""
        groups = [suffix for suffix, _part in self.cam._post_groups(got)]
        ext, probe = got.probe.extension, [str(n) for n, _t in got.probe.files]

        def names(out: pathlib.Path) -> list:
            stems = [f'{out.stem}_{suffix}' if suffix else out.stem for suffix in groups] or [out.stem]
            if len(stems) == 1:
                return [out.with_name(n.replace('programme', stems[0], 1) if n.startswith('programme') else n)
                        for n in probe]
            return [out.with_name(s + ext) for s in stems]
        return names

    def write(self, win, job, path: str) -> bool:
        cam = self.cam
        if job.kind == 'calque':
            out = pathlib.Path(path)
            if not win.free([out]):
                return False
            made = cam.write_layer_text(job.payload, path)
            if made:
                win.report(self.title, tr('Programme écrit : {0}').format(out.name) + '\n'
                         + tr('Dossier : {0}').format(out.parent), out)
            return bool(made)
        if job.kind == 'machine':
            folder = getattr(cam.special_export(job.payload.key), 'dossier_ecriture', None)
            if folder is not None and path and pathlib.Path(path) != pathlib.Path(str(folder(cam) or '')):
                folder(cam, path)
            if cam._post_special(job.payload):
                if not win.reported and not win.band.isVisibleTo(win):
                    win.say(tr('L’export de la machine n’a pas dit avoir écrit de fichier.'), 'attention')
                return win.reported
            self._ordinary(job)                          # l'ordinaire suit, comme sans cet export
            win.show_job(job)
            win.say(tr('L’export de la machine a rendu la main : choisir le fichier, puis écrire.'), 'attention')
            return False
        return cam._post_write(job.payload, path, win) is not None


def panel_files(out: pathlib.Path, panels) -> list:
    """Les fichiers déjà là qu'un programme par panneau pourrait remplacer : « nom_P01… » et le rapport."""
    marks = tuple(f'{out.stem}_P{p.rank:02d}'.casefold() for p in panels)
    report = f'{out.stem}_panneaux.txt'.casefold()
    try:
        return sorted(f for f in out.parent.iterdir()
                      if f.name.casefold().startswith(marks) or f.name.casefold() == report)
    except OSError:
        return []


class Panels(Source):
    """« Parcellisation » : un programme par panneau et leur rapport."""
    toggles = False                                      # les panneaux sont réglés d'après ces parcours-là

    def __init__(self, cam, key, tps, panels, values, bounds, name):
        super().__init__(cam, tr('Programmes des panneaux'), tr('Écrire les programmes'))
        self.args = (key, tps, panels, values, bounds, name)

    def prepare(self, win):
        from ..cam import post
        cam = self.cam
        key, tps, panels, values, _bounds, name = self.args
        s, box, origin = cam.setup(), cam._stock_box(), cam.program_origin()
        probe = win.work(tr('Préparation du programme'), lambda: post.run(
            key, tps, s, title=name, stem='programme', box_mm=box, origin=origin))
        if not probe.files:
            win.warn(self.title, tr('Aucun programme écrit.') + '\n\n' + '\n'.join('• ' + w
                                                                                for w in probe.warnings[:20]))
            return None
        win.step('controle')
        return Job(None, proposed(cam, str(cam.program_dir() / (name + probe.extension))), probe.extension,
                   data=cam.preflight_data(tps, cam.panel_notes(tps, panels, values) + probe.warnings, drawn=True),
                   notes=self.dates_notes() + [tr('Jusqu’à {0} programme(s) : le nom choisi, suivi de « _P01 », « _P02 »…, et un rapport.')
                          .format(len(panels))])

    def write(self, win, job, path: str) -> bool:
        key, tps, panels, values, bounds, _name = self.args
        made = self.cam.write_panels(key, tps, panels, values, path, bounds, confirm=win.confirm, work=win.work)
        if made:
            self.cam.win.settings.setValue('dossier/programmes', str(pathlib.Path(path).parent))
        return bool(made)


class Production(Source):
    """« Gamme de production » : les fichiers du plan déjà contrôlé par sa fenêtre."""
    toggles = False

    def __init__(self, dialog, plan, paths, warns, write):
        super().__init__(dialog.cam, tr('Gamme de production'), tr('Écrire les programmes'))
        self.dialog, self.plan, self.paths, self.warns, self._write = dialog, plan, paths, warns, write
        self.tried = False

    def prepare(self, win):
        if self.tried:                                   # le dessin est revenu tel qu'il était : la refaire
            win.say(tr('Fermer cette fenêtre, puis « Écrire » dans la gamme.'))
            return None
        win.step('controle')
        plan = self.plan
        folder = pathlib.Path(plan.folder)
        return Job(None, str(folder), pick='', names=lambda _out: [folder / f.name for f in plan.files],
                   data=self.cam.preflight_data(self.paths, self.warns, [(f.name, f.text) for f in plan.files]),
                   notes=self.dates_notes())

    def write(self, win, job, path: str) -> bool:
        ok = self._write(win)
        self.tried = True
        text = self.dialog.report.toPlainText()
        if ok:
            win.report(self.title, text, pathlib.Path(self.plan.folder) / self.plan.files[0].name)
        else:
            win.job = None
            win.say(text.splitlines()[0] if text else tr('Rien n’est écrit.'), 'attention')
        return ok


class Tapping(Source):
    """Les programmes de taraudage des bruts (`ui.blank_tapping_dialog`) : le dossier, les fichiers remplacés."""
    toggles = show_ops = False

    def __init__(self, cam, dialog, key):
        super().__init__(cam, tr('Programmes de taraudage'), tr('Écrire les programmes'))
        self.dialog, self.key, self.paths = dialog, key, []

    def prepare(self, win):
        win.step('controle')
        return Job(None, self.dialog._last_folder(), pick='dossier', notes=[self.dialog.info.text()])

    def write(self, win, job, path: str) -> bool:
        dlg = self.dialog
        self.paths = dlg.write_programs(path, self.key,
                                        confirm=lambda paths: win.confirm([pathlib.Path(x) for x in paths]))
        if not self.paths:
            win.say(dlg.info.text(), 'attention')
            return False
        win.report(self.title, dlg.info.text() + '\n\n' + '\n'.join(pathlib.Path(p).name for p in self.paths),
                 pathlib.Path(self.paths[0]))
        return True


# --- la fenêtre ------------------------------------------------------------------------------------------------------
class WriteWindow(QDialog):
    """La fenêtre d'une `Source`. Elle parle à l'opérateur pour le moteur (mêmes appels que `Popups`) et montre
    l'avancement des calculs (`progress.HOSTS`)."""

    def __init__(self, cam, source: Source, parent=None):
        super().__init__(parent or cam.win)
        self.cam, self.source = cam, source
        self.job = None
        self.reported = False                            # le compte rendu est montré : c'est fini
        self.path = None                                 # ce que « Ouvrir le dossier » montre
        self._busy = self._firm = self._loading = False  # au travail ; fichiers en cours d'écriture ; cases remplies
        self._leave = False                              # fermée pendant un travail : dès qu'il rend la main
        self._typed = False                              # le chemin a été changé à la main
        self._task = self._loop = None
        self._answer = ''
        self._step = 'calcul'
        self._replaced: list = []
        self._later: list = []                           # les avis du calcul, remontrés à la fermeture
        self.setWindowTitle(source.title)
        self.setObjectName('fenetre_ecriture')
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setSizeGripEnabled(True)
        self._build()
        self.fill_ops()
        self._cover()
        self._again = QTimer(self)                       # une opération activée : refait un instant après
        self._again.setSingleShot(True)
        self._again.setInterval(400)
        self._again.timeout.connect(lambda: self.prepare())
        self._look = QTimer(self)                        # le chemin tapé : ses fichiers regardés après la frappe
        self._look.setSingleShot(True)
        self._look.setInterval(350)
        self._look.timeout.connect(lambda: self.show_files())
        self._sync()

    # --- construction ------------------------------------------------------------------------------------------------
    def _build(self) -> None:
        from .okcancel import GREEN, STYLE
        self._styles = STYLE.format(*GREEN), STYLE.format('#b45309', '#8a3f06')      # écrire ; écrire quand même
        lay = QVBoxLayout(self)
        self.head = QLabel()
        f = self.head.font()
        if f.pointSizeF() > 0:
            f.setPointSizeF(f.pointSizeF() * 1.3)
        f.setBold(True)
        self.head.setFont(f)
        self.head.setWordWrap(True)
        src = self.cam.win.path or self.cam.doc.source_path
        name = pathlib.Path(src).stem if src else tr('dessin sans nom')
        machine = '' if not self.source.show_ops else self.cam.post.currentText()
        self.head.setText(' — '.join(x for x in (self.source.title, name, machine) if x))
        lay.addWidget(self.head)

        split = self.split = QSplitter()
        box = self.ops_box = QGroupBox(tr('Opérations'))
        bl = QVBoxLayout(box)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([words.label(tr('Opération')), tr('Outil'), tr('État'), tr('Durée')])
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAccessibleName(tr('Opérations'))
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(lambda it: self._checked(it))
        bl.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.total = QLabel()
        self.total.setWordWrap(True)
        row.addWidget(self.total, 1)
        self.all_btn = QPushButton(tr('Tout activer'))
        self.all_btn.setToolTip(tr('Mettre au programme toutes les opérations inactives ou à l’arrêt'))
        self.all_btn.clicked.connect(lambda _=False: self.activate_all())
        row.addWidget(self.all_btn)
        bl.addLayout(row)
        box.setVisible(self.source.show_ops)
        split.addWidget(box)
        self.info_box = QGroupBox(tr('Contrôle avant écriture'))
        il = QVBoxLayout(self.info_box)
        self.text = QTextBrowser()
        self.text.setAccessibleName(tr('Contrôle avant écriture'))
        il.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.skip = QCheckBox(tr('Ne plus vérifier avant d\'écrire (FAO ▸ Réglage pour le rétablir)'))
        row.addWidget(self.skip, 1)
        self.stops_btn = QPushButton(tr('Ajouter les arrêts'))
        self.stops_btn.setToolTip(tr('Une instruction « Retournement de la pièce » (broche coupée, attente de '
                                     'l’opérateur) avant chaque usinage de la pièce tournée autrement ; le programme '
                                     'est ensuite recalculé et recontrôlé'))
        self.stops_btn.clicked.connect(lambda _=False: self.add_stops())
        row.addWidget(self.stops_btn)
        il.addLayout(row)
        split.addWidget(self.info_box)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        grid = QGridLayout()
        self.path_label = QLabel(tr('Fichier'))
        self.edit = QLineEdit()
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(lambda _t: self._edited())
        self.path_label.setBuddy(self.edit)
        self.browse = QPushButton(tr('Parcourir…'))
        self.browse.setAutoDefault(False)
        self.browse.clicked.connect(lambda _=False: self.choose())
        self.files = QLabel()
        self.files.setWordWrap(True)
        self.files.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(self.path_label, 0, 0)
        grid.addWidget(self.edit, 0, 1)
        grid.addWidget(self.browse, 0, 2)
        grid.addWidget(self.files, 1, 1, 1, 2)
        labels = {'calcul': tr('Calcul'), 'controle': tr('Contrôle'), 'ecriture': tr('Écriture')}
        self.bars, self.states = {}, {}
        for i, key in enumerate(STEPS):
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setAccessibleName(labels[key])
            state = QLabel('—')
            state.setMinimumWidth(260)
            grid.addWidget(QLabel(labels[key]), 2 + i, 0)
            grid.addWidget(bar, 2 + i, 1)
            grid.addWidget(state, 2 + i, 2)
            self.bars[key], self.states[key] = bar, state
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        self.band = QFrame()
        self.band.setObjectName('bandeau')
        bl = QHBoxLayout(self.band)
        self.band_text = QLabel()
        self.band_text.setWordWrap(True)
        self.band_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(self.band_text, 1)
        self.band_row = QHBoxLayout()
        bl.addLayout(self.band_row)
        self.band.hide()
        lay.addWidget(self.band)

        row = QHBoxLayout()
        self.folder_btn = QPushButton(tr('Ouvrir le dossier'))
        self.folder_btn.setAutoDefault(False)
        self.folder_btn.clicked.connect(lambda _=False: self.open_folder())
        row.addWidget(self.folder_btn)
        row.addStretch(1)
        self.redo = QPushButton(tr('Recalculer'))
        self.redo.setToolTip(tr('Refaire le calcul et le contrôle'))
        self.redo.setAutoDefault(False)
        self.redo.clicked.connect(lambda _=False: self.prepare())
        row.addWidget(self.redo)
        self.cancel = QPushButton(tr('Annuler'))
        self.cancel.setMinimumSize(130, 38)
        self.cancel.clicked.connect(lambda _=False: self.reject())
        row.addWidget(self.cancel)
        self.go = QPushButton(self.source.go)
        self.go.setMinimumSize(220, 38)
        self.go.setStyleSheet(self._styles[0])
        self.go.clicked.connect(lambda _=False: self.write())
        row.addWidget(self.go)
        lay.addLayout(row)
        for w in (self.all_btn, self.stops_btn, self.go, self.cancel):
            w.setAutoDefault(False)

    def _cover(self) -> None:
        """À la place exacte de la fenêtre principale ; agrandie si elle l'est."""
        win = self.cam.win
        self.resize(win.size())
        if win.isVisible():
            self.setGeometry(win.geometry())
            if win.isMaximized() or win.isFullScreen():
                self.setWindowState(Qt.WindowState.WindowMaximized)

    # --- ce qu'elle montre -------------------------------------------------------------------------------------------
    def fill_ops(self) -> None:
        """Les opérations dans leur ordre, puis les parcours sans opération ; la case : au programme ou non."""
        if not self.source.show_ops:
            return
        from ..cam import external
        from ..cam import timing as TM
        cam = self.cam
        s = cam.setup()
        secs: dict = {}
        for tp, sec in (getattr(cam, 'last_estimate', None) or {}).get('paths') or ():
            secs[tp.op_id or id(tp)] = secs.get(tp.op_id or id(tp), 0.0) + sec
        rows, off = [], 0
        grey = self.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
        paths: dict = {}
        for tp in cam.toolpaths:
            paths.setdefault(tp.op_id, []).append(tp)
        for o in s.operations:
            mine = paths.get(o.id, [])
            on = [tp for tp in mine if getattr(tp, 'on', True)]
            outside = external.is_external(o) and external.active(o, s.post)
            if not o.enabled:
                state, check = tr('Inactive : hors du programme'), Qt.CheckState.Unchecked
            elif mine and not on:
                state, check = tr('À l’arrêt : hors du programme'), Qt.CheckState.Unchecked
            elif len(on) < len(mine):
                state, check = tr('En partie à l’arrêt'), Qt.CheckState.PartiallyChecked
            else:
                state = (tr('Écrite par la machine') if outside else tr('Calculée') if mine else
                         tr('Sans parcours') if self.job is not None else tr('À calculer'))
                check = Qt.CheckState.Checked
            t = s.tool(o.tool_id)
            tool = f'T{t.number} {t.name}'.strip() if t is not None else ''
            rows.append((cam.op_label(o), tool, state, secs.get(o.id), check))
        for i in getattr(cam, '_loose', []):
            if 0 <= i < len(cam.toolpaths):
                tp = cam.toolpaths[i]
                on = bool(getattr(tp, 'on', True))
                rows.append((tp.name or '—', '', tr('Parcours sans opération') if on else
                             tr('À l’arrêt : hors du programme'), secs.get(id(tp)),
                             Qt.CheckState.Checked if on else Qt.CheckState.Unchecked))
        self._loading = True
        try:
            self.table.setRowCount(len(rows))
            for r, (name, tool, state, sec, check) in enumerate(rows):
                out = check == Qt.CheckState.Unchecked
                off += out
                for c, text in enumerate((name, tool, state, TM.format_duration(sec) if sec else '')):
                    it = QTableWidgetItem(text)
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    if c == 0:
                        it.setCheckState(check)
                        it.setBackground(self.palette().button())       # une case vide se voit en thème sombre
                        if self.source.toggles and not self.reported:
                            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                            it.setToolTip(tr('Cocher : au programme ; décocher : hors du programme'))
                    if out:
                        it.setForeground(grey)
                        f = it.font()
                        f.setItalic(True)
                        it.setFont(f)
                    self.table.setItem(r, c, it)
        finally:
            self._loading = False
        self.inactive = off
        est = getattr(cam, 'last_estimate', None) or {}
        text = tr('{0} au programme, {1} hors du programme').format(len(rows) - off, off)
        if self.job is not None and est.get('total'):
            text += ' — ' + tr('temps estimé : ~{0}').format(TM.format_duration(est['total']))
        self.total.setText(text)

    def show_job(self, job) -> None:
        """Ce qui est prêt à écrire : le chemin, les fichiers, le contrôle."""
        self.job = job
        if job is None:
            self._sync()
            return
        self.path_label.setText(tr('Fichier') if job.pick == 'fichier' else tr('Dossier'))
        if not self._typed or getattr(self, '_pick', job.pick) != job.pick:
            self.edit.setText(job.start)
            self._typed = False
        self._pick = job.pick
        self.edit.setReadOnly(job.pick == '')
        self.edit.setPlaceholderText(tr('choisir le dossier') if job.pick == 'dossier' else '')
        for w in (self.path_label, self.edit):
            w.setVisible(bool(job.pick or job.start))
        self.browse.setVisible(bool(job.pick))
        self._show_check()
        self.show_files()
        self._sync()

    def _show_check(self) -> None:
        from ..cam import preflight as PF
        job = self.job
        data = job.data
        kind = getattr(data, 'kind', '')
        head, color, body = '', '', ''
        if kind == 'rapport':
            rep = data.report
            n = len(rep.blocking())
            if rep.locked:
                color = '#c92a2a'
                head = tr('Sortie bloquée : {0} déplacement(s) rapide(s) suspect(s) (F10 › FAO › Vérification des '
                          'rapides : bloquer la sortie). Corrigez-les, ou changez ce réglage.').format(len(rep.locked))
            elif n:
                color = '#c92a2a'
                head = tr('{0} point(s) bloquant(s), en tête de la liste : à corriger avant d\'écrire — ou '
                          'écrire quand même, la décision vous revient.').format(n)
            else:
                head = tr('Ce que le programme contient, et ce qui mérite un regard. Rien n\'est bloqué : '
                          'la décision vous revient.')
            body = PF.summary_html(rep, tr)
        elif kind == 'rapides':
            color, head = '#c92a2a', tr('Sortie bloquée par la vérification des rapides (F10 › FAO) :')
        elif kind == 'securite':
            color = '#c92a2a'
            head = tr('La vérification avant l\'écriture est coupée, mais ceci rendrait le programme faux :')
        elif kind == 'annulee':
            head = tr('Contrôle annulé : « Recalculer » le refait.')
        elif job.kind not in ('calque',):
            head = tr('Rien de particulier à signaler.')
        if kind in ('rapides', 'securite'):
            body = ''.join(f'<p>• {html.escape(t)}</p>' for t in data.texts)
        ink = f'color:{color};' if color else ''
        out = f'<p style="{ink}font-weight:bold">{html.escape(head)}</p>' if head else ''
        out += ''.join(f'<p>ℹ {html.escape(t)}</p>' for t in job.notes if t)
        self.info_box.setTitle(tr('Contrôle avant écriture'))
        self.text.setHtml(out + body)

    def forced(self) -> bool:
        """Des points bloquants : l'opérateur peut encore écrire, en le voulant."""
        data = getattr(self.job, 'data', None)
        return getattr(data, 'kind', '') == 'securite' or \
            getattr(data, 'kind', '') == 'rapport' and bool(data.report.blocking())

    def locked(self) -> bool:
        """La sortie est refusée : rien à écrire, contrôle annulé, rapides bloqués par F10."""
        data = getattr(self.job, 'data', None)
        kind = getattr(data, 'kind', '')
        return self.job is None or kind in ('annulee', 'rapides') or kind == 'rapport' and bool(data.report.locked)

    def _sync(self) -> None:
        """Les boutons d'après l'état."""
        idle = not self._busy and self._loop is None and not self.reported
        data = getattr(self.job, 'data', None)
        self.go.setVisible(not self.reported)
        self.go.setEnabled(idle and not self.locked())
        anyway = self.forced() and not self.locked()
        self.go.setText(tr('Écrire quand même') if anyway else self.source.go)
        if self.go.styleSheet() != self._styles[anyway]:
            self.go.setStyleSheet(self._styles[anyway])
        self.redo.setVisible(not self.reported and self.source.show_ops)
        self.redo.setEnabled(idle)
        for w in (self.edit, self.browse):
            w.setEnabled(idle)
        self.table.setEnabled(idle or self.reported)
        self.all_btn.setVisible(self.source.toggles and not self.reported)
        self.all_btn.setEnabled(idle and bool(getattr(self, 'inactive', 0)))
        self.stops_btn.setVisible(bool(getattr(data, 'missing', False)) and not self.reported)
        self.stops_btn.setEnabled(idle)
        self.skip.setVisible(getattr(data, 'kind', '') == 'rapport' and not self.reported)
        self.skip.setEnabled(idle)
        self.folder_btn.setVisible(self.path is not None)
        self.cancel.setText(tr('Fermer') if self.reported else tr('Annuler'))
        self.cancel.setEnabled(not self._firm)
        main = self.cancel if self.reported or self.forced() or self.locked() else self.go
        for b in (self.go, self.cancel):                 # Entrée : écrire, ou renoncer s'il y a un point bloquant
            b.setDefault(b is main and idle or b is main and self.reported)

    def say(self, text: str, level: str = '') -> None:
        """Le bandeau, sans question ; '' : retiré."""
        self._band(text, level)

    def _band(self, text: str, level: str = '') -> None:
        while self.band_row.count():
            w = self.band_row.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.band_text.setText(text)
        edge = {'attention': '#e67700', 'question': '#1971c2'}.get(level, '#868e96')
        self.band.setStyleSheet(f'#bandeau {{ border: 2px solid {edge}; border-radius: 6px; }}')
        self.band.setVisible(bool(text))

    def ask(self, text: str, choices: list) -> str:
        """Une question dans le bandeau : [(clé, libellé)], la dernière pour renoncer (Échap, fermeture) ; rend la
        clé."""
        if self._leave:
            return choices[-1][0]
        self._band(text, 'question')
        self._answer = choices[-1][0]
        loop = QEventLoop()

        def pick(key: str) -> None:
            self._answer = key
            loop.quit()
        self.buttons = {}
        for key, label in choices:
            b = QPushButton(label)
            b.setAutoDefault(False)
            b.setMinimumHeight(32)
            b.clicked.connect(lambda _=False, k=key: pick(k))
            self.band_row.addWidget(b)
            self.buttons[key] = b
        self._loop = loop
        self._sync()
        self.buttons[choices[-1][0]].setDefault(True)
        self.buttons[choices[-1][0]].setFocus()
        try:
            loop.exec()
        finally:
            self._loop = None
            self._band('')
            self._sync()
        return self._answer

    # --- le moteur lui parle (comme à `Popups`) ----------------------------------------------------------------------
    def inform(self, _title: str, text: str) -> None:
        self.say(text)

    def warn(self, _title: str, text: str) -> None:
        self.say(text, 'attention')

    def nothing(self) -> None:
        self.say(self.cam.info.text() or tr('Rien à écrire.'))

    def work(self, title: str, fn):
        """Un calcul, hors du fil de l'interface ; `Cancelled` si « Annuler »."""
        token = KNOWN.set((self.cam.doc, list(getattr(self.cam, 'toolpaths', None) or [])))
        try:
            return progress.run(self, title, fn)
        finally:
            KNOWN.reset(token)

    def save(self, fn):
        """Des fichiers écrits, hors du fil de l'interface ; ne s'annule pas : jamais un fichier à moitié écrit."""
        self._firm = True
        self._sync()
        try:
            return progress.run(self, tr('Écriture des fichiers'), fn)
        finally:
            self._firm = False
            self._sync()

    def retouch(self, text: str, choices: tuple) -> str:
        labels = {'ecrire': tr('Écrire la retouche quand même'), 'reprendre': tr('Reprendre le programme calculé'),
                  'annuler': tr('Annuler')}
        return self.ask(text, [(c, labels[c]) for c in choices])

    def replace(self, out, results, _others: list, _joined: list) -> bool:
        """Tous les fichiers qui existent déjà, fichiers joints compris, demandés en une fois."""
        from ..cam import post
        paths = [out.with_name(n) for _p, r in results for n, _t in r.files]
        paths += [f for _p, r in results for f, _d in post.attachment_paths(r, out.parent)]
        return self.free(paths)

    def free(self, paths) -> bool:
        """Aucun de ces fichiers n'existe, ou l'opérateur les remplace."""
        paths = list(dict.fromkeys(paths))
        there = self.work(tr('Recherche des fichiers déjà là'), lambda: [f for f in paths if os.path.exists(f)])
        return not there or self.confirm(there)

    def confirm(self, files) -> bool:
        """Remplacer ces fichiers (chemins ou noms) ?"""
        names = [pathlib.Path(f).name for f in files]
        more = [tr('… et {0} autre(s)').format(len(names) - 20)] if len(names) > 20 else []
        ok = self.ask(tr('Ces fichiers existent déjà. Les remplacer ?') + '\n' + '\n'.join(names[:20] + more),
                      [('oui', tr('Remplacer')), ('', tr('Ne rien écrire'))]) == 'oui'
        self._replaced = names if ok else []
        return ok

    def report(self, title: str, text: str, path) -> None:
        """Le compte rendu, à la place du contrôle."""
        self.reported = True
        self.path = pathlib.Path(path) if path else None
        if self._replaced:
            text += '\n\n' + tr('Fichiers remplacés : {0}').format(', '.join(self._replaced))
        self.files.setText('')                          # (le compte rendu les nomme)
        self.info_box.setTitle(tr('Compte rendu'))
        self.text.setAccessibleName(tr('Compte rendu'))
        lines = html.escape(text).split('\n')
        self.text.setHtml(f'<p style="font-weight:bold">{html.escape(title)}</p><p>' + '<br>'.join(lines) + '</p>')

    # --- l'avancement (`ui.progress.HOSTS`) --------------------------------------------------------------------------
    def step(self, key: str) -> None:
        """L'étape `key` commence : celles d'avant sont faites."""
        if key == self._step:
            return
        for k in STEPS[:STEPS.index(key)]:
            self._ended(k)
        self._step = key
        self.bars[key].setValue(0)
        self.states[key].setText(tr('en cours…'))

    def _ended(self, key: str, text: str = '') -> None:
        self.bars[key].setRange(0, 1000)
        self.bars[key].setValue(0 if text else 1000)
        self.states[key].setText(text or tr('fait'))

    def begin(self, title: str, task) -> None:
        self._task = task
        self.states[self._step].setText(title)
        if not self._firm:
            self.cancel.setFocus()

    def progress(self, task, ms: float) -> None:
        bar = self.bars[self._step]
        if task.fraction < 0 or ms > 1000 and not task.fraction:     # durée inconnue : la barre bouge quand même
            bar.setRange(0, 0)
        else:
            bar.setRange(0, 1000)
            bar.setValue(int(task.fraction * 1000))
        secs = int(ms / 1000)
        self.states[self._step].setText(' — '.join(x for x in (task.title, task.text, f'{secs} s' if secs >= 2 else '')
                                                   if x))

    def end(self, _task) -> None:
        self._task = None
        self.bars[self._step].setRange(0, 1000)

    def lets(self, obj, ev) -> bool:
        """Pendant un calcul : « Annuler » (et Échap) seulement ; les événements de la fenêtre native passent, ses
        éléments les filtrent."""
        if isinstance(obj, QWindow):
            return obj is self.windowHandle()
        if obj is self.cancel:
            return True
        return obj is self and ev.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) \
            and ev.key() == Qt.Key.Key_Escape

    # --- préparer, écrire --------------------------------------------------------------------------------------------
    def _working(self, fn) -> None:
        """`fn()` au travail : les boutons suivent ; annulé, refusé, en défaut : dit ici, rien n'est écrit de plus."""
        if self._busy or self.reported:
            return
        self._busy = True
        self._band('')
        self._sync()
        error = None
        try:
            fn()
        except Cancelled:
            self._ended(self._step, tr('annulé'))
            self.say(tr('Annulé : rien n’est écrit.'))
        except Exception as ex:                          # noqa: BLE001 — dite ici ; un défaut va aussi au journal
            from ..cam.post import PostError
            self._ended(self._step, tr('arrêté'))
            written = getattr(getattr(self.job, 'payload', None), 'written', None) or []
            self.say(tr('Écriture impossible : {0}').format(ex) if isinstance(ex, OSError) else
                     tr('Programme impossible : {0}').format(ex), 'attention')
            if written:
                self.band_text.setText(self.band_text.text() + '\n' + tr('Fichiers déjà écrits : {0}').format(
                    ', '.join(written)))
            error = None if isinstance(ex, (OSError, PostError)) else ex
        finally:
            self._busy = False
            self._sync()
        if self._leave:
            self.done_with()
        if error is not None:
            raise error

    def prepare(self) -> None:
        """Le calcul et le contrôle, sans rien écrire."""
        self._again.stop()
        self._working(self._prepare)

    def _prepare(self) -> None:
        self.job = None
        self._step = 'calcul'
        for key in STEPS:
            self._ended(key, '—')
        self.states['calcul'].setText(tr('en cours…'))
        self.text.setHtml('')
        self.files.setText('')
        before = set(map(id, self._notices()))
        try:
            job = self.source.prepare(self)
            if job is not None and self._leave:
                job = None
        finally:
            self._tame(before)
            self.fill_ops()
        if job is None:
            self._ended(self._step, tr('arrêté'))
            return
        self._ended('calcul')
        self._ended('controle', tr('annulé') if getattr(job.data, 'kind', '') == 'annulee' else '')
        self.show_job(job)
        self.fill_ops()

    def write(self) -> None:
        """« Écrire le programme »."""
        if not self.locked():
            self._working(self._write)

    def _write(self) -> None:
        job = self.job
        path = self._checked_path(job)
        if path is None:
            return
        if getattr(job.data, 'kind', '') == 'rapport' and self.skip.isChecked():
            self.cam.win.settings.setValue('fao/verifier', False)
        self._replaced = []
        if job.payload is not None and hasattr(job.payload, 'written'):
            job.payload.written = []                     # (ceux d'un essai d'avant)
        self.step('ecriture')
        if job.pick == 'fichier':
            self.cam.chosen_program = path               # (un plugin retient le dossier choisi)
        ok = self.source.write(self, job, path)
        if ok:
            self._ended('ecriture')
            if job.pick == 'fichier':
                self._remember(path)
            self.fill_ops()
        else:
            self._ended('ecriture', tr('rien d’écrit'))
            self._step = 'controle'
            if not self.band.isVisibleTo(self):
                self.say(tr('Rien n’est écrit.'))

    # --- le chemin ---------------------------------------------------------------------------------------------------
    def resolved(self, job=None) -> tuple:
        """(chemin, ce qui ne va pas) d'après le champ, sans regarder le disque : un nom seul va dans le dossier des
        programmes, l'extension du post est ajoutée si elle manque."""
        job = job or self.job
        text = self.edit.text().strip().strip('"').strip()
        if job.pick == '':
            return text, ''
        if not text:
            return '', tr('Choisir le dossier.') if job.pick == 'dossier' else tr('Donner un nom au fichier.')
        p = pathlib.Path(text)
        if any(c in part for part in p.parts[1 if p.drive or p.root else 0:] for c in BAD):
            return '', tr('Un nom de fichier ne peut pas contenir {0}').format(' '.join(BAD))
        if not p.is_absolute():
            p = pathlib.Path(job.start).parent / p if job.pick == 'fichier' else p
        if not p.is_absolute():
            return '', tr('Donner le chemin entier du dossier.')
        if job.pick == 'fichier':
            if not p.name or text.endswith(('/', '\\')):
                return '', tr('Donner un nom au fichier.')
            if job.ext and not p.suffix[1:2].isalpha():
                p = p.with_name(p.name + job.ext)
        return str(p), ''

    def _checked_path(self, job) -> str | None:
        """Le chemin à écrire, son dossier vérifié hors du fil de l'interface (un partage peut tarder : « Annuler »
        répond) ; None : dit, rien n'est écrit."""
        path, why = self.resolved(job)
        if not why and job.pick == 'dossier' and job.kind != 'machine':       # (l'export de la machine : le sien)
            why = '' if self.work(tr('Recherche du dossier'), lambda: os.path.isdir(path)) else \
                tr('Dossier introuvable : {0}').format(path)
        elif not why and job.pick == 'fichier':
            bare = path[:-len(job.ext)] if job.ext and path.endswith(job.ext) else path      # (l'extension ajoutée)
            state = self.work(tr('Recherche du dossier'), lambda: (
                os.path.isdir(os.path.dirname(path)), os.path.isdir(path) or os.path.isdir(bare)))
            why = tr('Dossier introuvable : {0}').format(os.path.dirname(path)) if not state[0] else \
                tr('C’est un dossier, pas un fichier : {0}').format(bare) if state[1] else ''
        if why:
            self.say(why, 'attention')
            self.edit.setFocus()
            return None
        return path

    def _edited(self) -> None:
        self._typed = True
        self._look.start()

    def choose(self) -> None:
        """« Parcourir… » : la fenêtre du système, sans sa question sur un fichier qui existe (posée ici, une fois)."""
        job = self.job
        if job is None or not job.pick:
            return
        start = self.resolved(job)[0] or job.start or str(self.cam.program_dir())
        if job.pick == 'dossier':
            got = QFileDialog.getExistingDirectory(self, tr('Dossier'), start)
        else:
            got, _ = QFileDialog.getSaveFileName(self, tr('Programme machine'), start,
                                                 tr('Programme ({0})').format('*' + job.ext),
                                                 options=QFileDialog.Option.DontConfirmOverwrite)
        if got:
            self.edit.setText(str(pathlib.Path(got)))
            self._typed = True
            self.show_files()

    def show_files(self) -> None:
        """Sous le champ : les fichiers qui seront écrits, ceux qui existent déjà."""
        job = self.job
        if job is None or self.reported:
            return
        from ..core import netguard
        path, why = self.resolved(job)
        if why:
            self.files.setText('⚠ ' + why)
            return
        lines = []
        folder = os.path.dirname(path) if job.pick == 'fichier' else ''
        if folder:
            there = netguard.isdir(folder, default=netguard.UNKNOWN)
            if there is netguard.UNKNOWN:
                lines.append('⚠ ' + tr('Le dossier ne répond pas pour l’instant : {0}').format(folder))
            elif not there:
                lines.append('⚠ ' + tr('Dossier introuvable : {0}').format(folder))
        if job.names is not None:
            names = job.names(pathlib.Path(path))
            shown = [f.name + (' ' + tr('(existe déjà)') if netguard.exists(f) else '') for f in names[:12]]
            if len(names) > 12:
                shown.append(tr('… et {0} autre(s)').format(len(names) - 12))
            lines.append(tr('Fichiers à écrire : {0}').format(', '.join(shown)))
        self.files.setText('\n'.join(lines))

    def _remember(self, path: str) -> None:
        from . import pathmemory
        try:
            pathmemory.remember(memory_key(), path, 'save', self.cam.win.settings)
        except Exception:                                # noqa: BLE001 — un confort
            pass

    # --- les opérations ----------------------------------------------------------------------------------------------
    def _checked(self, item) -> None:
        if self._loading or self._busy or item.column() != 0:
            return
        self.set_on([item.row()], item.checkState() == Qt.CheckState.Checked)

    def activate_all(self) -> None:
        self.set_on([r for r in range(self.table.rowCount())
                     if self.table.item(r, 0).checkState() != Qt.CheckState.Checked], True)

    def set_on(self, rows, on: bool) -> None:
        """Des opérations au programme ou hors de lui, comme leur bouton marche/arrêt du panneau (l'ensemble lié avec
        elles) ; le calcul et le contrôle suivent."""
        if self._busy or self.reported or not self.source.toggles or not rows:
            return
        self.cam.set_rows_on(rows, on, compute=False)    # calculées ensuite, avec le reste
        self.job = None
        self._ended('controle', tr('à refaire'))
        QTimer.singleShot(0, self, lambda: self.fill_ops())     # (pas pendant le signal de la case)
        self._sync()
        self._again.start()

    def add_stops(self) -> None:
        """« Ajouter les arrêts » entre les prises, puis le calcul et le contrôle refaits."""
        if self.job is None or self._busy:
            return
        tps = getattr(self.job.payload, 'tps', None) or (self.source.args[1] if isinstance(self.source, Panels)
                                                         else getattr(self.source, 'paths', None))
        self._working(lambda: self.cam.add_stops(tps))
        if isinstance(self.source, Program):
            self.prepare()
        else:                                            # les parcours donnés ne sont plus ceux du dessin
            self.job = None
            self.say(tr('Arrêts ajoutés : fermer cette fenêtre et relancer l’écriture.'), 'attention')
            self._sync()

    # --- les avis que le calcul ouvre à part -------------------------------------------------------------------------
    @staticmethod
    def _notices() -> list:
        return [w for w in QApplication.topLevelWidgets()
                if isinstance(w, QDialog) and w.isVisible() and not w.isModal()]

    def _tame(self, before: set) -> None:
        """Les avis non bloquants ouverts par le calcul (îles, poches, chutes) : ils resteraient bloqués derrière cette
        fenêtre ; leur texte est montré ici, et eux à la fermeture."""
        from shiboken6 import isValid
        self._later = [w for w in self._later if isValid(w)]
        for w in self._notices():
            if id(w) in before or w is self:
                continue
            w.hide()
            self._later.append(w)
        text = '\n'.join(w.text() if isinstance(w, QMessageBox) else
                         tr('« {0} » s’ouvrira à la fermeture de cette fenêtre.').format(w.windowTitle())
                         for w in self._later)
        if text and not self.band.isVisibleTo(self):
            self.say(text, 'attention')

    # --- fin ---------------------------------------------------------------------------------------------------------
    def open_folder(self) -> bool:
        from .reveal import reveal
        if self.path is None:
            return False
        if not reveal(self.path):
            self.say(tr('Dossier introuvable : {0}').format(self.path.parent), 'attention')
            return False
        return True

    def reject(self) -> None:
        """Annuler, Échap, croix : rien n'est écrit. Pendant un calcul, il s'arrête et la fenêtre reste ; pendant une
        question, la réponse est « non » ; pendant l'écriture des fichiers, sans effet."""
        if self._firm:
            return
        if self._loop is not None:
            self._loop.quit()
            return
        if self._task is not None:
            self._task.cancel()
            return
        if self._busy:
            self._leave = True
            return
        self.done_with()

    def done_with(self) -> None:
        """La fenêtre fermée, les avis mis de côté remontrés."""
        self._again.stop()
        self._look.stop()
        super().reject()
        from shiboken6 import isValid
        later, self._later = self._later, []
        for w in later:
            if isValid(w):
                w.show()

    def run_modal(self) -> bool:
        """Montrée jusqu'à sa fermeture ; vrai si quelque chose a été écrit."""
        progress.HOSTS.append(self)
        QTimer.singleShot(0, self, lambda: self.prepare())
        try:
            self.exec()
        finally:
            progress.HOSTS.remove(self)
        self.deleteLater()
        return self.reported


def told(title: str, text: str) -> bool:
    """Un message d'un plugin pendant son export : montré par la fenêtre d'écriture ouverte ; faux : aucune."""
    host = progress.HOSTS[-1] if progress.HOSTS else None
    if host is None:
        return False
    host.warn(title, text)
    return True


# --- les entrées -----------------------------------------------------------------------------------------------------
def write_program(cam, choice=None, retouch=None) -> bool:
    return WriteWindow(cam, Program(cam, choice, retouch)).run_modal()


def write_panels(cam, key, tps, panels, values, bounds, name) -> bool:
    return WriteWindow(cam, Panels(cam, key, tps, panels, values, bounds, name)).run_modal()


def write_production(dialog, plan, paths, warns, write) -> bool:
    """La gamme : rend vrai si l'écriture a été tentée (la gamme a alors fait son compte rendu)."""
    source = Production(dialog, plan, paths, warns, write)
    WriteWindow(dialog.cam, source, dialog).run_modal()
    return source.tried


def write_tapping(cam, dialog, key) -> list:
    source = Tapping(cam, dialog, key)
    WriteWindow(cam, source, dialog).run_modal()
    return source.paths
