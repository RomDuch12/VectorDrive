"""Fenêtre principale : ouvrir, récents, polices manquantes, enregistrement automatique, import, session.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `FilesMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import copy
import os
import pathlib

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.document import Group, Text
from ...io import registry
from ...i18n import tr


def after_read(doc, path: str, tol: float | None) -> None:
    """Traitements à l'ouverture selon les options, sans Qt (fil de calcul) : contours des DXF raccordés à `tol`
    (None : pas de raccord) ; ceux que leurs couleurs laissent ouverts sont dits."""
    if tol is None:
        return
    from ...core import chain as CH
    j, c, _ = CH.chain_layers(doc.layers, tol)
    if j:
        doc.report.append(tr('{0} raccord(s), {1} contour(s) fermé(s)').format(j, c))
    _joins, left = CH.between_colours(doc.layers, tol)
    if left:
        doc.report.append(tr('{0} contour(s) de plusieurs couleurs laissé(s) ouvert(s) : les sélectionner, puis '
                             'Raccorder, pour les fermer').format(left))


def read_ready(path: str, tol: float | None, with_companion: bool = True, preread=None):
    """Le document de `path` prêt à montrer (fil de calcul, 15/12) : lu (sauf `preread`, déjà lu par `open_paths`),
    raccordé (`after_read`), son compagnon repris hors .vdz (ses remarques en tête si `with_companion`, comme à
    l'ouverture ; tues sinon, comme à l'import), ses cadres calculés (`registry.warm`). Avant, tout cela
    sauf la lecture se faisait dans le fil de l'interface : 1 à 2 s figées pour 20 000 objets. Lecture de l'original
    (`import_choice.original`) : sans son compagnon."""
    from ...io import companion, import_choice
    doc = preread if preread is not None else registry.open_document(path)
    after_read(doc, path, tol)
    if pathlib.Path(path).suffix.lower() != '.vdz' and not import_choice.original():
        notes = companion.apply(doc, path)
        if with_companion:
            doc.report[:0] = notes
    from ...core import safe_image
    safe_image.prepare(doc)
    registry.warm(doc)
    return doc


def paint_entries(doc) -> dict:
    """Les tracés d'affichage du plan de travail, comme les fait `Canvas._entry` ({id du tracé : (tracé,
    QPainterPath, rectangle de tri)}), construits ici dans le fil de calcul (un QPainterPath s'y construit sans
    risque) : le premier repeint d'un grand dessin ouvert les prend tout faits — c'était plus de la moitié de son temps,
    dans le fil de l'interface (15/12). Formes et textes déjà tracés (le tracé tardif d'un texte demande ses
    polices : laissé au repeint)."""
    from ...core import progress as P
    from ...core.document import Shape
    from ..canvas import _cull_rect, to_qpath
    out: dict = {}
    for n, leaf in enumerate(doc.iter_leaves()):
        if n % 2000 == 0:
            P.check()
        src = leaf.path if isinstance(leaf, Shape) else getattr(leaf, 'outline', None) if isinstance(leaf, Text) \
            else None
        if src and id(src) not in out:
            q = to_qpath(src)
            out[id(src)] = (src, q, _cull_rect(q))
    return out


def _remote_twin(path):
    """Fil de calcul, un .vdz d'un partage (15/12) : le fichier est-il là — OSError sinon (partage muet : erreur
    réseau) — et, s'il est un compagnon, le fichier qu'il accompagne (`companion.twin_of`) ; None sinon."""
    from ...io import companion
    os.stat(path)
    if companion.is_companion(path):
        return companion.twin_of(path)
    return None


def _flat_box(boxes):
    """Réunion de cadres (x0, y0, x1, y1), ou à six valeurs pour un volume ; None s'il n'y en a pas."""
    flat = [(b[0], b[1], b[3], b[4]) if len(b) == 6 else tuple(b) for b in boxes if b]
    if not flat:
        return None
    return (min(b[0] for b in flat), min(b[1] for b in flat), max(b[2] for b in flat), max(b[3] for b in flat))


def _corner(x: float, y: float):
    from PySide6.QtCore import QPointF
    return QPointF(x, y)


def _empty_why(doc) -> str:
    """Pourquoi un fichier lu n'apporte rien au dessin (17/12 : un DXF de lignes de construction seules disait
    « Rien à importer » avec « reprises en guides »)."""
    if doc.extra.get('guides'):
        return tr('ce fichier ne contient que des lignes de construction (guides), aucune forme : l’ouvrir (Ctrl+O) '
                  'pour les voir')
    return (doc.report[:1] or [tr('ce fichier ne contient aucun dessin')])[0]


def _not_read(path) -> str:
    """Pourquoi un fichier lâché ou collé n'est pas pris, sans le lire."""
    if os.path.isdir(path):
        return tr('c’est un dossier')
    return tr('format non pris en charge ({0})').format(pathlib.Path(path).suffix or tr('sans extension'))


class FilesMixin:
    """Méthodes de la fenêtre principale : ouvrir, récents, polices manquantes, enregistrement automatique, import,
    session."""

    def _last_dir(self, key: str) -> str:
        """Le dossier de départ d'une fenêtre de fichiers : le dossier de travail fixé (F10 › Dossiers de travail)
        s'il est là, sinon le dernier utilisé (`_remember_dir`, toujours retenu), sinon le dossier personnel."""
        from ..workdirs import start_folder
        return start_folder(self.settings, key, str(pathlib.Path.home()))

    def _remember_dir(self, key: str, path: str) -> None:
        self.settings.setValue(f'dossier/{key}', str(pathlib.Path(path).parent))

    def open_dialog(self) -> None:
        """Un ou plusieurs dessins, chacun dans son onglet : navigateur à
        vignettes (option), sinon la boîte du système — aperçus allumés pour
        la séance : boîte avec l'aperçu du fichier pointé, sa taille retenue
        et les derniers dossiers dans « Regarder dans »."""
        from ..filetypes import answering_folders
        from ..options import value
        from ..recent import DIALOG_KEY, open_file_dialog, previews_on, recent_folders
        if value(self.settings, 'ouvrir/navigateur'):
            self.file_browser()
            return
        silent = ''                                      # partage du dernier dossier, s'il n'a pas répondu
        if not previews_on():
            paths, _ = QFileDialog.getOpenFileNames(self, tr('Ouvrir'), self._last_dir('ouvrir'),
                                                    registry.filter_string())
        else:
            dlg = open_file_dialog(self, tr('Ouvrir'), self._last_dir('ouvrir'), registry.filter_string())
            silent = dlg.silent_share
            dlg.setHistory(answering_folders(recent_folders(self.settings)))
            saved = self.settings.value(DIALOG_KEY)
            if saved:
                dlg.restoreGeometry(saved)
            paths = dlg.selectedFiles() if dlg.exec() else []
            self.settings.setValue(DIALOG_KEY, dlg.saveGeometry())
            self._check_quietly('file_previews', previews_on())     # coupés dans la boîte ?
        if paths and not silent:                         # (partage muet : ouvert ailleurs pour cette fois seulement)
            self._remember_dir('ouvrir', paths[0])
        self.open_paths(paths, ask=True)

    def open_paths(self, paths, ask: bool = False) -> int:
        """Plusieurs dessins, chacun dans son onglet ; lus d'abord ensemble —
        sur plusieurs processus quand la lecture s'annonce longue (gros DXF) —
        puis ouverts comme `open_path`. `ask` : l'utilisateur est là ; un
        fichier seul demande ses versions (19/12), un lot suit le réglage.
        Rend le nombre ouverts."""
        paths, aside = self._without_mac([str(p) for p in paths])
        pre: dict = {}
        if len(paths) > 1:
            from ...core import workers
            from ..progress import Cancelled, run
            todo = [p for p in paths if self.tab_of(p) < 0 and pathlib.Path(p).suffix.lower() != '.vdz'
                    and not self._program_only(p)]
            if len(todo) > 1:
                from ...io import pdf_stroke
                try:
                    docs = run(self, tr('Ouverture de {0} fichiers').format(len(todo)), workers.adaptive_map,
                               registry.read_for_open, [(p, pdf_stroke.MODE) for p in todo],
                               text='Fichier {0} sur {1}')
                except Cancelled:
                    return 0
                except Exception:                        # noqa: BLE001 — processus en défaut : un par un
                    docs = []
                pre = dict(zip(todo, docs))
        self._oda_shown = False                          # DWG sans convertisseur : proposé une fois
        try:
            with self._one_message(len(paths) > 1):     # les refus du lot : un message (17/12)
                if ask and len(paths) == 1:
                    return int(self.open_chosen(paths[0]))
                return sum(bool(self.open_path(p, preread=pre.get(p))) for p in paths)
        finally:
            self._oda_shown = None
            self._say_aside(aside)

    #: temps laissé aux autres lancements d'un même « Ouvrir avec » (ms) quand un fichier peut demander ses versions
    RECEIVED_WAIT_MS = 400

    def receive_files(self, paths) -> None:
        """Fichiers passés par d'autres lancements (`ui.instance`) : une pièce jointe est copiée tout de suite, et le
        lanceur peut partir ; ils sont ouverts au tour de boucle suivant. « Ouvrir avec » sur plusieurs fichiers lance
        une commande par fichier : ceux qui arrivent ensemble sont ouverts ensemble, sans fenêtre des versions (19/12)."""
        from ...io.import_choice import may_ask
        items = self._secured([os.path.abspath(str(p)) for p in paths if p])
        held = getattr(self, '_held_received', None)
        if held is not None:                             # onglets en cours de restauration : à la suite
            held.extend(items)
            return
        self._waiting_received = getattr(self, '_waiting_received', []) + items
        self._open_waiting_later(self.RECEIVED_WAIT_MS if any(may_ask(p) for p, _c in items) else 0)

    def _open_waiting_later(self, ms: int) -> None:
        timer = getattr(self, '_received_timer', None)
        if timer is None:
            timer = self._received_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self._open_waiting())
        timer.start(max(ms, timer.remainingTime()))

    def _open_waiting(self) -> None:
        """Les fichiers reçus en attente, ouverts ensemble ; jamais sous la fenêtre des versions d'un autre fichier."""
        from .. import progress
        if getattr(self, '_closing', False) or not getattr(self, '_waiting_received', None):
            return
        if progress.RUNNING:                             # un calcul tient les clics : la fenêtre des versions, ouverte
            self._open_waiting_later(100)                # par-dessus, ne répondrait pas
            return
        if getattr(self, '_versions_shown', False) or getattr(self, '_opening_received', False):
            return                                       # repris quand elle se ferme
        self._opening_received = True
        try:
            self._open_waiting_now(ask=True)
        finally:
            self._opening_received = False
            if self._waiting_received:
                self._open_waiting_later(0)

    def _open_waiting_now(self, ask: bool = False) -> int:
        """Les fichiers en attente ouverts tout de suite ; sans question à la fermeture de la fenêtre : leur lanceur
        a eu son accusé, ils reviennent avec la session."""
        items, self._waiting_received = getattr(self, '_waiting_received', None) or [], []
        if not items:
            return 0
        copies = dict(items)
        paths, aside = self._without_mac([p for p, _c in items])
        n = self._open_received([(p, copies[p]) if p in copies else self._secured([p])[0] for p in paths], ask=ask)
        self._say_aside(aside)
        return n

    def _open_before_closing(self) -> list:
        """Début de la fermeture : les fichiers en attente ouverts sans rien demander ni montrer (`_silent`). Ceux qui
        n'ont pas pu l'être — illisible, DWG sans convertisseur, fiche de Mac — vont dans le journal des erreurs : un
        message retiendrait la fenêtre. Rend ces refus [(fichier, pourquoi)]."""
        from ... import journal
        was, self._refused, self._silent = getattr(self, '_refused', None), [], True
        try:
            while getattr(self, '_waiting_received', None):      # (d'autres arrivent pendant une lecture)
                self._open_waiting_now()
        except Exception as ex:                          # noqa: BLE001 — jamais une fermeture sans session pour cela
            journal.record(type(ex), ex, ex.__traceback__, where='fichiers reçus à la fermeture')
        finally:
            refused, self._refused, self._silent = self._refused, was, False
        for path, why in refused:
            ex = why if isinstance(why, BaseException) else OSError(str(why))
            journal.record(type(ex), ex, ex.__traceback__, where=f'reçu à la fermeture, non ouvert : {path}')
        return refused

    def _secured(self, paths) -> list:
        """[(fichier, copie)] : copie False pour un fichier ordinaire, None si elle est impossible."""
        from ...io import file_check, received
        if getattr(self, '_copies_made', None) is None:
            self._copies_made = set()                    # faites par cette fenêtre : effacées si on annule
        return [(p, received.secure(p, made=self._copies_made)
                 if received.is_transient(p) and not file_check.mac_files([p]) else False) for p in paths]

    def open_received(self, paths, ask: bool = True) -> int:
        """Fichiers passés par un autre programme (double clic, « Ouvrir avec », lancement suivant ; pièce jointe
        ouverte depuis MailCraft, Outlook…, demande du 13/12). Un fichier d'un dossier temporaire ou de messagerie
        (`io.received`) est d'abord copié dans les données de VectorDrive — la messagerie peut l'effacer, il est
        souvent en lecture seule — et c'est la copie qui s'ouvre : la pièce 3D d'un STEP reste lisible, le .vdz
        enregistré ne vise jamais le dossier temporaire ; son onglet n'a pas de fichier (Ctrl+S demande où
        l'enregistrer ; « Enregistrer sous » propose son nom, son format si .vdz/.vnd). Les autres : `open_paths`. Pendant la
        restauration des onglets du lancement (`hold_received`) : copiés tout de suite, ouverts après. `ask` : quelqu'un
        est là, un fichier seul peut demander ses versions (19/12). Rend le nombre ouverts."""
        paths, aside = self._without_mac([os.path.abspath(str(p)) for p in paths if p])     # (avant la copie : le
        items = self._secured(paths)                     # vrai fichier est à côté de la fiche, pas de sa copie)
        held = getattr(self, '_held_received', None)
        if held is not None:                             # onglets en cours de restauration : à la suite
            held.extend(items)
            return 0
        n = self._open_received(items, ask)
        self._say_aside(aside)
        return n

    def hold_received(self, on: bool, ask: bool = False) -> int:
        """Lancement (13/12) : les fichiers passés par d'autres lancements pendant la restauration des onglets
        (session, mise à jour, onglets gardés) attendent sa fin (`on` vrai) ; `on` faux : ouverts, dans l'ordre
        reçu ; `ask` : un fichier seul peut demander ses versions. Rend le nombre ouverts."""
        if on:
            self._held_received = []
            return 0
        held, self._held_received = getattr(self, '_held_received', None) or [], None
        return self._open_received(held, ask) if held else 0

    def _open_received(self, items, ask: bool = False) -> int:
        """`items` : [(fichier, copie)] ; copie False : fichier ordinaire, None : copie impossible."""
        from ..doctabs import same_file
        ask = ask and len(items) == 1
        if all(c is False for _p, c in items):
            return self.open_paths([p for p, _c in items], ask=ask)
        n = 0
        for p, copy in items:
            if copy is False:
                n += bool(self.open_path(p))
                continue
            target = str(copy) if copy is not None else p
            self._open_cancelled = False
            if not (self.open_chosen(target) if ask else self.open_path(target)):
                again = (getattr(self, '_waiting_received', None) or []) + (getattr(self, '_held_received', None) or [])
                if self._open_cancelled and target in (getattr(self, '_copies_made', None) or ()) \
                        and all(str(c) != target for _p, c in again):      # (la même pièce, reçue deux fois, attend)
                    self._copies_made.discard(target)    # annulé : la copie faite pour rien ne reste pas (19/12) ; un
                    try:                                 # fichier illisible garde la sienne, le mail peut s'effacer
                        os.unlink(target)
                    except OSError:
                        pass
                continue
            (getattr(self, '_copies_made', None) or set()).discard(target)     # ouverte : gardée
            n += 1
            mine = same_file(self.path, target) or same_file(getattr(self.canvas.doc, 'source_path', None), target)
            if mine and 0 <= self.doc_index < len(self.docs):
                self.docs[self.doc_index].received = p  # Enregistrer sous : son nom (pas « (2) »), son format
            if mine and self.path:                       # .vdz, VND : jamais réenregistré là d'un Ctrl+S
                self.path = None
                self._store_current()
                self._title()
                self._sync_tabs()
            where =(tr('copie gardée dans {0}').format(copy.parent) if copy is not None else
                     tr('copie impossible : enregistrez-le ailleurs avant de fermer la messagerie'))
            self.statusBar().showMessage(tr('{0} vient d’un dossier temporaire (pièce jointe) : {1} ; Ctrl+S demande '
                                            'où l’enregistrer').format(pathlib.Path(p).name, where), 15000)
        return n

    def file_browser(self, exec_dialog: bool = True, folder: str | None = None, exts=None,
                     remember: bool = True):
        """Navigateur à vignettes (ui.file_browser) : les fichiers choisis
        ouverts chacun dans son onglet, ou posés dans le dessin. Rend la
        fenêtre sans l'ouvrir si `exec_dialog` est faux ; `folder` : le
        dossier montré (sinon le dernier vu) ; `exts` : les extensions
        montrées cette fois (le filtre retenu n'est pas changé) ;
        `remember` : le dernier dossier vu, ou celui du fichier ouvert, retenu
        pour la prochaine ouverture."""
        from ..file_browser import FileBrowser
        dlg = FileBrowser(self, folder or self._last_dir('ouvrir'))
        if exts:
            want = [e.lower() for e in exts]
            i = next((k for k in range(dlg.filter.count())
                      if sorted(e.lower() for e in dlg.filter.itemData(k)) == sorted(want)), -1)
            dlg.filter.blockSignals(True)                # pas enregistré comme filtre retenu
            if i >= 0:
                dlg.filter.setCurrentIndex(i)
            dlg.filter.blockSignals(False)
            dlg.panel.set_exts(list(exts))
        if not exec_dialog:
            return dlg
        ok = dlg.exec()
        paths, insert, versions = dlg.paths, dlg.insert, getattr(dlg, 'versions', False)
        seen = getattr(getattr(dlg, 'panel', None), '_folder', None)
        dlg.deleteLater()
        if remember and seen is not None:                # même sans rien ouvrir : on y revient
            self.settings.setValue('dossier/ouvrir', str(seen))
        if not ok or not paths:
            return None
        if remember:
            self._remember_dir('ouvrir', paths[0])
        if versions:                                     # « Choisir les versions… » : un seul AI ou PDF (20/12)
            from ...io.import_choice import ALWAYS
            self._import_file(paths[0], ask=ALWAYS) if insert else self.open_versions(paths[0])
            return None
        from ..nc_preview import is_program
        drawings = []
        for path in paths:
            if is_program(path):                         # programme machine : visualiseur, ou ajouté aux parcours
                self.open_nc_program(path) if insert else self.view_nc_program(path)
            elif insert and len(paths) == 1:
                self._panel_activated(path)              # un seul dessin : posé d'un clic (réglage de la bibliothèque)
            elif insert:
                self.insert_symbol(path)
            else:
                drawings.append(path)
        if drawings:
            self.open_paths(drawings, ask=True)          # plusieurs : lus ensemble
        return None

    def _offer_oda(self, ex) -> bool:
        """DWG sans ODA File Converter sur le poste : le message, avec sa page de téléchargement et le choix du
        programme (retenu dans F10 > Fichiers). Rend vrai s'il s'agissait de cela."""
        from ...io import dwg
        if not isinstance(ex, dwg.ConverterMissing) or getattr(self, '_silent', False):
            return False
        if getattr(self, '_oda_shown', None) is True:    # plusieurs DWG à la fois : proposé une fois
            return True
        if getattr(self, '_oda_shown', None) is False:
            self._oda_shown = True
        box =QMessageBox(QMessageBox.Icon.Warning, tr('ODA File Converter'), str(ex), parent=self)
        page = box.addButton(tr('Page de téléchargement'), QMessageBox.ButtonRole.ActionRole)
        pick = box.addButton(tr('Choisir ODAFileConverter.exe…'), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is page:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(dwg.URL))
        elif box.clickedButton() is pick:
            exe, _f = QFileDialog.getOpenFileName(self, tr('ODA File Converter'), os.environ.get('ProgramFiles', ''),
                                                  'ODAFileConverter (ODAFileConverter*);;' + tr('Programmes')
                                                  + (' (*.exe)' if os.name == 'nt' else ' (*)'))
            if exe:
                self.settings.setValue(dwg.SETTING, exe)
                self.statusBar().showMessage(tr('ODA File Converter retenu : recommencez'), 8000)
        return True

    def _after_read(self, doc, path: str) -> None:
        """Traitements à l'ouverture selon les options : contours des DXF
        raccordés (une entité DXF par droite ou arc)."""
        after_read(doc, path, self._chain_tol(path))

    def _chain_tol(self, path: str) -> float | None:
        """Tolérance des raccords à l'ouverture de `path` (DXF, DWG, option `import/raccord_dxf`), None sinon ; lue
        ici, dans le fil de l'interface (réglages), pour `after_read` dans le fil de calcul."""
        if pathlib.Path(path).suffix.lower() in ('.dxf', '.dwg') and \
                self.settings.value('import/raccord_dxf', 'true') in (True, 'true'):
            return float(self.settings.value('raccord/tolerance', 0.01))
        return None

    @staticmethod
    def _program_only(path) -> bool:
        """Programme machine (.iso, .nc… et ceux des lecteurs des plugins)
        qu'aucun format de dessin ne lit : il s'ouvre dans le visualiseur."""
        from ..nc_preview import is_program
        f = registry.by_extension(path)
        return (f is None or f.reader is None) and is_program(path)

    def open_chosen(self, path: str) -> bool:
        """`open_path` d'un fichier que l'utilisateur vient de choisir (récents, panneaux) : ses versions lui sont
        demandées s'il en a plusieurs (19/12). Les ouvertures sans lui (session, scripts, assistant) : `open_path`."""
        from ...io.import_choice import may_ask
        return bool(self.open_path(path, ask=True) if may_ask(path) else self.open_path(path))

    def open_versions(self, path: str) -> bool:
        """`open_path` en choisissant les versions d'un AI ou d'un PDF : pour un bouton « Choisir les versions… »
        (20/12), jamais pour une ouverture sans l'utilisateur. La fenêtre vient, même si F10 ne demande plus."""
        from ...io.import_choice import ALWAYS, may_ask
        return bool(self.open_path(path, ask=ALWAYS) if may_ask(path) else self.open_path(path))

    def _read_versions(self, title: str, path: str, work, ask: bool | str, opening: bool = False):
        """`work()` (la lecture de `path`, son dessin et ses tracés d'affichage) dans le fil de calcul. `ask`, réglage
        F10 « Demander » : lu en filaire, et si le fichier s'importe de plusieurs façons (traits épais, plusieurs
        pages : `io.import_choice`), la fenêtre les propose ; un autre choix que le filaire entier : relu ainsi. Annuler
        dans la fenêtre : `Cancelled`, comme pendant la lecture. `ask` à `ALWAYS` : montrée dans tous les cas. Un
        fichier déjà travaillé (son compagnon .vdz, et lui inchangé depuis) : le travail ; avec `ALWAYS`, au choix le
        travail ou l'original (`_read_original` vrai alors)."""
        from ...io import companion
        from ...io import import_choice as IC
        from ..options import value
        from ..progress import Cancelled, run
        self._read_original, original, always = False, False, ask == IC.ALWAYS

        def read(choice=None, probe=None):
            def job():
                with IC.reading(choice, probe, original):
                    return work()
            got = run(self, title, job)
            self._read_original = original               # (après la lecture : la fenêtre vivait)
            return got
        if not (ask and IC.may_ask(path) and (always or value(self.settings, 'import/traits') == IC.ASK)):
            return read()
        if run(self, title, companion.worked, path):     # (fichier changé depuis : il fait foi, donc au choix)
            answer = self._ask_worked(path, opening) if always else 'travail'
            if answer is None:
                raise Cancelled
            if answer == 'travail':
                return read()
            original = True
        probe = IC.Probe()
        got = read(probe=probe)
        doc = got[0]
        if not (always or probe.several()):
            return got
        choice = self._ask_versions(path, probe, doc, got[1], opening, always)
        if choice is None:
            raise Cancelled
        return got if choice == IC.Choice() else read(choice)

    def _ask_worked(self, path: str, opening: bool) -> str | None:
        """Un AI ou un PDF déjà travaillé, dont on demande à choisir les versions : 'travail' (d'office), 'original', ou
        None (annulé)."""
        from ...io import companion
        name = pathlib.Path(path).name
        box = QMessageBox(QMessageBox.Icon.Question, tr('Déjà travaillé'), tr(
            '{0} a déjà été travaillé ici : {1}, à côté de lui, garde ce travail.').format(
                name, companion.companion_path(path).name), parent=self)
        box.setInformativeText(tr('Relire l’original : le fichier tel que reçu, avec le choix de ses versions. Le '
                                  'travail gardé n’est pas touché.'))
        work = box.addButton(tr('Rouvrir le travail') if opening else tr('Importer le travail'),
                             QMessageBox.ButtonRole.AcceptRole)
        fresh = box.addButton(tr('Relire l’original'), QMessageBox.ButtonRole.ActionRole)
        box.setEscapeButton(box.addButton(tr('Annuler'), QMessageBox.ButtonRole.RejectRole))
        box.setDefaultButton(work)
        with self._versions_question(box):
            box.exec()
            got = box.clickedButton()
            return 'travail' if got is work else 'original' if got is fresh else None

    def _versions_question(self, dlg):
        """`with` : la fenêtre `dlg` posée sur un fichier ; ceux reçus entre-temps attendent qu'elle se ferme."""
        import contextlib

        @contextlib.contextmanager
        def held():
            before, self._versions_shown = getattr(self, '_versions_shown', False), True
            try:
                yield
            finally:
                self._versions_shown = before
                dlg.deleteLater()
                if getattr(self, '_waiting_received', None) and not before:
                    self._open_waiting_later(0)
        return held()

    def _ask_versions(self, path: str, probe, doc, shown: dict, opening: bool = False, always: bool = False):
        """La fenêtre des versions ; rend le choix, None si annulée. « Ne plus demander » : gardé dans le réglage ; pas
        proposé si elle vient d'être demandée (`always`)."""
        from ..import_choice_dialog import ImportChoiceDialog
        dlg = ImportChoiceDialog(self, pathlib.Path(path).name, probe, doc, shown, opening=opening, once=always)
        with self._versions_question(dlg):
            choice = dlg.choice() if dlg.exec() else None
            if choice is not None and dlg.never():
                from ...io import pdf_stroke
                self.settings.setValue('import/traits', choice.traits)
                pdf_stroke.MODE = choice.traits
            return choice

    def open_path(self, path: str, preread=None, ask: bool | str = False) -> bool:
        """Ouvre un dessin dans un nouvel onglet. Déjà ouvert : relu dans son
        onglet s'il n'y est pas modifié (options d'import du moment) ; modifié,
        une copie fraîche s'ouvre à côté — rien n'est perdu. `preread` : le
        document déjà lu (ou l'erreur de lecture) par `open_paths`. Un
        programme machine (.iso, .nc…) s'ouvre dans le visualiseur. `ask` :
        les versions d'un AI ou d'un PDF peuvent être demandées (`_read_versions`) ;
        `import_choice.ALWAYS` : elles le sont toujours (`open_versions`)."""
        from ...io import companion
        if self._program_only(path):                     # ouvert d'un double-clic, glissé, récent…
            if self.view_nc_program(str(path)) is None:
                return False
            self._add_recent(path)
            return True
        suffix = pathlib.Path(path).suffix.lower()
        from ...core import netguard
        if suffix == '.vdz' and preread is None and netguard.is_remote(path):
            # un .vdz d'un partage (15/12) : son compagnon cherché dans le fil de calcul, avec Annuler — jamais une
            # attente courte prise pour « introuvable » ; la lecture suit, dans `run` elle aussi
            from ..progress import Cancelled, run
            try:
                twin = run(self, tr('Ouverture de {0}').format(pathlib.Path(path).name), _remote_twin, path)
            except Cancelled:
                self._open_cancelled = True
                return False
            except OSError as ex:
                if netguard.is_net_error(ex):            # partage muet : les onglets suivants du même partage
                    netguard.mark_down(path)             # (session, paramètres) ne sont pas attendus un à un
                if getattr(self, '_refused', None) is not None:          # un lot, ou la fermeture
                    self._refused.append((path, netguard.why(path, ex)))
                else:
                    QMessageBox.critical(self, tr('Ouverture impossible'), netguard.why(path, ex))
                return False
        else:
            twin = companion.twin_of(path) if suffix == '.vdz' and companion.is_companion(path) else None
        if twin is not None:
            # compagnon d'un VND (ou d'un DXF, d'un PDF…) : on ouvre ce fichier, qui le relit — dans son onglet s'il
            # est déjà ouvert
            self.statusBar().showMessage(
                (tr('{0} accompagne {1} : ouverture du VND') if twin.suffix.lower() == '.vnd' else
                 tr('{0} accompagne {1} : ouverture de ce fichier')).format(pathlib.Path(path).name, twin.name), 6000)
            path, suffix = str(twin), twin.suffix.lower()
        already = self.tab_of(path)
        reload_at = already if already >= 0 and not self.docs[already].modified else None
        if already >= 0 and reload_at is None:
            self.statusBar().showMessage(tr('{0} est déjà ouvert et modifié dans un autre onglet : '
                                            'copie relue du disque dans un nouvel onglet').format(
                pathlib.Path(path).name), 8000)
        from ..progress import Cancelled, run
        try:
            if isinstance(preread, BaseException):
                raise preread
            # lecture, raccords, compagnon, cadres et tracés d'affichage dans le fil de calcul (15/12) : la fenêtre
            # reste vivante
            tol = self._chain_tol(path)

            read_stamp: list = []
            left: list = []                              # copie plus récente laissée par un enregistrement arrêté

            def work():
                if netguard.is_remote(path):             # un partage (15/12) : sa date lue AVANT la lecture, dans ce
                    st = os.stat(path)                   # fil (Ctrl+S la compare ; jamais lue après coup)
                    read_stamp.append((st.st_mtime_ns, st.st_size))
                d = read_ready(path, tol, True, preread)
                if suffix == '.vdz' and not netguard.is_remote(path):
                    left[:] = registry.left_copies(path, newer=True)
                return d, paint_entries(d)
            doc, shown = self._read_versions(tr('Ouverture de {0}').format(pathlib.Path(path).name), path, work,
                                             ask if preread is None else False, True)
            original = self._read_original
            again = self.tab_of(path)                    # la fenêtre a vécu pendant la lecture : onglets ouverts ou
            if again != already:                         # fermés entre-temps (fichier reçu…), la place est revue
                reload_at = again if again >= 0 and not self.docs[again].modified else None
            if left and self._take_left(path, left, reload_at):
                return True
            if original:                                 # relu sans son compagnon : à côté de l'onglet qui montre ce
                reload_at = None                         # travail, et sans chemin (`working`)
        except Cancelled:
            self._open_cancelled = True
            return False
        except Exception as ex:
            if netguard.is_net_error(ex):                # partage muet : tenu pour tel (session, paramètres : les
                netguard.mark_down(path)                 # onglets suivants du même partage ne sont pas attendus)
            elif suffix == '.vdz' and self._take_left(path, registry.left_copies(path), reload_at, ex):
                return True
            near = self._real_file(tr('Ouverture impossible'), path, ex)     # fiche de Mac : le vrai fichier (16/12)
            if near:
                return self.open_path(near, ask=ask)
            if near is None and not self._offer_oda(ex):              # DWG sans ODA File Converter
                why = netguard.why(path, ex) if netguard.is_net_error(ex) else ex    # partage muet : dit
                if getattr(self, '_refused', None) is not None:          # un lot (17/12) : dit une fois, à la fin
                    self._refused.append((path, why))
                else:
                    QMessageBox.critical(self, tr('Ouverture impossible'), why if why is not ex
                                         else f'{pathlib.Path(path).name}\n\n{ex}')
            return False
        self._missing_fonts(doc)
        # Ctrl+S réenregistre le VDZ, ou le VND et le dessin LaserType (sauf fichier lu en partie, GVT : « Enregistrer
        # sous ») ; un autre format, modèle TypeEdit compris : seulement le fichier de travail, celui qui a son
        # compagnon et n'a pas changé depuis (un fichier reçu, ou renvoyé, n'est jamais écrasé d'un Ctrl+S)
        partial = isinstance(doc.extra, dict) and doc.extra.get('vnd_partial')
        te = suffix in companion.TE_DRAWINGS
        working = suffix != '.vdz' and not te and isinstance(doc.extra, dict) and bool(doc.extra.get('compagnon')) \
            and registry.writer_for(path) in registry.save_formats()
        self._open_in_tab(doc, path if suffix == '.vdz' or (te and not partial) or working else None,
                          at=reload_at)
        if read_stamp and self.path:                     # la date lue avec le fichier (un partage)
            self._stamp_file(self.path, read_stamp[0])
        self._paint_ready(shown)
        self._cam_document_changed()
        st = doc.stats()
        from ...core import memory
        memory.settle(st['segments'])                    # gros dessin : plus de pauses du ramasse-miettes
        msg = tr('{0} : {1} objets, {2} contours').format(pathlib.Path(path).name, st['objets'], st['contours'])
        if doc.report:
            msg += tr(' — {0} remarque(s) : {1}').format(len(doc.report), doc.report[0])
        self.statusBar().showMessage(msg, 10000)
        self._add_recent(path)
        return True

    def _take_left(self, path: str, copies: list, at: int | None, ex: Exception | None = None) -> bool:
        """Un enregistrement de `path` a été arrêté en route (coupure, fichier tenu par un autre programme) : la copie
        laissée à côté, si elle est entière, proposée à la place du fichier abîmé (`ex`) ou plus ancien. Reprise : dans
        un onglet modifié, au nom du fichier ; elle n'est effacée qu'une fois celui-ci enregistré. Refusée : elle reste,
        et n'est plus proposée pendant cette séance. Rend vrai si elle est reprise."""
        import datetime
        refused = self.__dict__.setdefault('_left_refused', set())
        for f in copies:
            if str(f) in refused:
                continue
            try:
                doc = read_ready(str(f), self._chain_tol(path))
            except Exception:                              # noqa: BLE001 — pas entière : l'arrêt l'a coupée elle aussi
                continue
            when = datetime.datetime.fromtimestamp(f.stat().st_mtime).strftime('%d/%m/%Y %H:%M')
            name = pathlib.Path(path).name
            if ex is not None:
                text = tr('{0} est abîmé : son dernier enregistrement a été arrêté en route. Une copie entière du {1} '
                          'est restée à côté.').format(name, when)
            else:
                text = tr('Un enregistrement de {0} a été arrêté en route. Une copie entière et plus récente, du {1}, '
                          'est restée à côté.').format(name, when)
            if getattr(self, '_refused', None) is not None or getattr(self, '_silent', False):   # un lot, la fermeture
                self.statusBar().showMessage(f'{text} {f}', 20000)
                return False
            if QMessageBox.question(self, tr('Enregistrement interrompu'), text + '\n\n'
                                    + tr('Ouvrir cette copie ? Elle remplacera le fichier au prochain '
                                         'enregistrement.')) \
                    != QMessageBox.StandardButton.Yes:
                refused.add(str(f))
                return False
            doc.source_path = path
            self._missing_fonts(doc)
            self._open_in_tab(doc, path, modified=True, at=at)
            registry.copy_taken(path, f)
            self._cam_document_changed()
            self._add_recent(path)
            self.statusBar().showMessage(tr('Copie reprise : enregistrez {0} pour la garder').format(name), 15000)
            return True
        return False

    def _paint_ready(self, entries: dict) -> None:
        """Les tracés d'affichage faits dans le fil de calcul (`paint_entries`) donnés au plan de travail, après
        `set_document` (qui vide son cache) et avant le premier repeint ; chaque entrée y est revérifiée comme les
        siennes (même tracé)."""
        cache = getattr(self.canvas, '_cache', None)
        if isinstance(cache, dict) and entries:
            cache.update(entries)

    def _missing_fonts(self, doc) -> int:
        """Dessin ouvert : ses textes en police absente du poste passent en VD Géo dans une copie de leur calque,
        l'original caché et intact (réglage `ouvrir/police_absente`). Rend le nombre de textes en VD Géo. Une erreur
        n'empêche pas l'ouverture : le dessin reste tel que lu."""
        from ...core import missing_fonts as MF
        from ..options import value
        if value(self.settings, 'ouvrir/police_absente') != 'copie':
            return 0
        try:
            n, names, made, back = MF.copy_layers(doc)
        except Exception as ex:                            # noqa: BLE001
            doc.report.append(tr('Polices absentes : calque copie impossible ({0})').format(ex))
            return 0
        if back:
            doc.report.insert(0, tr('Police maintenant installée : calque(s) {0} caché(s), leur original montré').format(
                ', '.join(f'« {b} »' for b in back)))
        if n:
            doc.report.insert(0, tr('{0} texte(s) en police absente ({1}) : en {2} dans une copie de leur calque ; '
                                    'l’original, caché, reste tel quel').format(n, ', '.join(names), MF.FONT))
        return n

    #: au plus une recherche de polices nouvelles par intervalle (s), au retour dans VectorDrive
    FONT_CHECK_S = 2.0

    def fonts_rescan(self, force: bool = False) -> int:
        """Polices installées depuis la dernière lecture, VectorDrive ouvert : l'inventaire est refait ; les textes de
        tous les onglets dont une police (la leur, celle d'une lettre) vient d'arriver, calques cachés compris, sont
        redessinés — un texte TypeEdit dans ses boîtes de TypeEdit (`vnd.relayout`) —, ceux des pas d'annulation aussi
        (Ctrl+Z ne ramène pas l'ancien tracé) ; la liste des polices du ruban suit. Rend le nombre de textes redessinés
        dans les dessins, -1 si rien de nouveau."""
        import time
        from ...core import fonts
        from ...core import text as TX
        from ...io import vnd
        now = time.monotonic()
        if not force and now - getattr(self, '_fonts_checked', -1e9) < self.FONT_CHECK_S:
            return -1
        self._fonts_checked = now
        try:
            found = fonts.rescan()
        except OSError:                                    # dossier de polices illisible : à la prochaine fois
            return -1
        gen = fonts.generation()
        if gen == getattr(self, '_fonts_gen', 0):
            return -1
        keys = fonts.added_since(getattr(self, '_fonts_gen', 0))
        self._fonts_gen = gen
        attrs = ('outline', 'matrix', 'spacing', 'width_ratio', 'align', 'line_spacing')
        done: dict = {}                                    # ancien tracé → texte redessiné (les pas le partagent)

        def leaves(items):
            for it in items:
                yield it
                yield from leaves(getattr(it, 'children', None) or ())

        def redraw(layers, table) -> int:
            k = 0
            for it in leaves([x for L in layers for x in L.items]):
                if not isinstance(it, Text):
                    continue
                used = {it.font, *(f.get('font') for f in TX.char_fx(it).values() if f.get('font'))}
                if not any(fonts.keys_of(u) & keys for u in used):
                    continue
                old = it.outline
                got = done.get(id(old)) if old is not None else None
                if got is not None and got[0] is old:
                    for a, v in zip(attrs, got[1]):
                        setattr(it, a, v)
                else:
                    if not vnd.relayout(it, table):
                        it.outline = TX.outline_for(it)
                    if old is not None:
                        done[id(old)] = (old, tuple(getattr(it, a) for a in attrs))
                k += 1
            return k

        tabs = [(self.canvas.doc, self._undo, self._redo)]
        for t in getattr(self, 'docs', []):
            tabs.append((t.doc, getattr(t, 'undo', None) or [], getattr(t, 'redo', None) or []))
        n, seen_docs, seen_stacks = 0, set(), set()
        for d, *stacks in tabs:
            table = list((d.extra or {}).get('vnd_fonts') or [])
            if id(d) not in seen_docs:
                seen_docs.add(id(d))
                n += redraw(d.layers, table)
            for stack in stacks:
                if id(stack) in seen_stacks:
                    continue
                seen_stacks.add(id(stack))
                for snap in stack:                       # (calques, plaque, …) : les textes copiés, tracés partagés
                    redraw(snap[0], table)
        box = getattr(getattr(self, 'textbar', None), 'font', None)
        if box is not None and hasattr(box, 'reload'):
            box.reload()
        if n:
            self.canvas.invalidate()
        names = sorted((found or {}).values(), key=str.lower)
        if names or n:
            self.statusBar().showMessage(tr('Polices installées : {0} — {1} texte(s) redessiné(s)').format(
                ', '.join(names[:6]) + (' …' if len(names) > 6 else ''), n), 10000)
        return n

    # --- fichiers récents, récupération -------------------------------------------
    RECENT_MAX = 12

    def _recent(self) -> list[str]:
        v = self.settings.value('fichiers/recents', [])
        if isinstance(v, str):
            v = [v]
        return [p for p in (v or []) if p]

    def _add_recent(self, path: str) -> None:
        path = str(pathlib.Path(path))
        lst = [p for p in self._recent() if pathlib.Path(p) != pathlib.Path(path)]
        from ..recent import note_folder
        note_folder(self.settings, path)                 # avant la liste : les dossiers d'avant restent dans l'ordre
        self.settings.setValue('fichiers/recents', [path] + lst[:self.RECENT_MAX - 1])
        self._recent_tips()

    def toggle_shell_menu(self, on: bool, confirm: bool = True) -> bool:
        """Pose ou retire « Convertir avec VectorDrive » au clic droit de
        l'explorateur (sous HKEY_CURRENT_USER seulement), après confirmation ;
        rend l'état obtenu."""
        from ... import shellmenu as SM
        if confirm:
            q = (tr('Ajouter « {0} » au clic droit des dessins dans l\'explorateur Windows ?\n\n'
                    'Seul votre compte est concerné (aucun droit d\'administrateur) ; '
                    'un fichier de même nom n\'est jamais écrasé.').format(SM.TITLE) if on else
                 tr('Retirer « {0} » du clic droit de l\'explorateur ?').format(SM.TITLE))
            if QMessageBox.question(self, tr('Menu de l\'explorateur'), q) != QMessageBox.StandardButton.Yes:
                self._check_quietly('shell_menu', not on)
                return not on
        try:
            if on:
                SM.install()
            else:
                SM.uninstall()
        except OSError as ex:
            QMessageBox.warning(self, tr('Menu de l\'explorateur'), str(ex))
            self._check_quietly('shell_menu', not on)
            return not on
        self.settings.setValue('explorateur/menu', on)
        self._check_quietly('shell_menu', on)
        ok, why = SM.check() if on else (False, tr('Retiré.'))
        self.statusBar().showMessage(why, 8000)
        return on

    def toggle_shell_thumbs(self, on: bool, confirm: bool = True) -> bool:
        """Pose ou retire les vignettes des dessins dans l'explorateur Windows
        (thumbshell, sous HKEY_CURRENT_USER seulement), après confirmation ;
        rend l'état obtenu."""
        from ... import thumbshell as TS
        title = tr('Vignettes dans l\'explorateur')
        if confirm:
            q = (tr('Montrer les vignettes des dessins ({0}) dans l\'explorateur Windows ?\n\n'
                    'Seul votre compte est concerné (aucun droit d\'administrateur). Un format dont un autre '
                    'logiciel fournit déjà les vignettes est laissé à ce logiciel. Les vignettes sont tracées par '
                    'VectorDrive, lancé sans fenêtre à la demande de l\'explorateur.').format(
                ', '.join(e.lstrip('.').upper() for e in TS.all_exts())) if on else
                tr('Retirer les vignettes des dessins de l\'explorateur Windows ?'))
            if QMessageBox.question(self, title, q) != QMessageBox.StandardButton.Yes:
                self._check_quietly('shell_thumbs', not on)
                return not on
        from ..progress import Cancelled, run
        try:
            if on:                                       # le compilateur C# (2 à 5 s) : dans le fil de calcul ;
                dll = run(self, title, TS.build) if TS.available() else None    # Annuler n'inscrit rien (15/12)
                taken, left = TS.install(TS.all_exts(), dll=dll)     # dessins et programmes machine
            else:
                TS.uninstall()
        except Cancelled:
            self._check_quietly('shell_thumbs', not on)
            return not on
        except OSError as ex:
            QMessageBox.warning(self, title, str(ex))
            self._check_quietly('shell_thumbs', not on)
            return not on
        self.settings.setValue('explorateur/vignettes', on)
        self._check_quietly('shell_thumbs', on)
        if on:
            msg = tr('Vignettes installées pour {0}.').format(', '.join(e.lstrip('.').upper() for e in taken))
            if left:
                msg += ' ' + tr('Laissés à leur logiciel : {0}.').format(', '.join(e.lstrip('.').upper() for e in left))
            msg += '\n\n' + tr('Les fichiers déjà vus par l\'explorateur gardent leur ancienne icône jusqu\'à ce que '
                               'Windows renouvelle ses miniatures (Nettoyage de disque › Miniatures, ou redémarrage '
                               'de l\'explorateur).')
            if confirm:
                QMessageBox.information(self, title, msg)
            self.statusBar().showMessage(msg.split('\n')[0], 8000)
        else:
            self.statusBar().showMessage(tr('Vignettes retirées de l\'explorateur.'), 8000)
        return on

    def open_recent(self, n: int) -> bool:
        """Rouvre le n-ième fichier récent (TypeEdit : fichiers récents 1 à 4)."""
        files = self._recent()
        if not 1 <= n <= len(files):
            self.statusBar().showMessage(tr('Pas de fichier récent n° {0}').format(n), 4000)
            return False
        p = files[n - 1]
        from ...core import netguard                    # un partage : `open_path` attend sa réponse (Annuler) et dit
        if not netguard.is_remote(p) and not pathlib.Path(p).exists():      # s'il est muet (15/12)
            self.statusBar().showMessage(tr('Fichier introuvable : {0}').format(p), 6000)
            return False
        self.open_chosen(p)
        return True

    def _recent_tips(self) -> None:
        """Infobulles des commandes « Fichier récent n » : le fichier visé."""
        files = self._recent()
        for n in range(1, 5):
            act = self.A.get(f'recent_{n}')
            if act is not None:
                act.setStatusTip(files[n - 1] if n <= len(files) else '')
                act.setToolTip(pathlib.Path(files[n - 1]).name if n <= len(files) else tr('(aucun)'))

    def set_file_previews(self, on: bool) -> None:
        """Aperçus des fichiers (Récents, Ouvrir) pour la séance."""
        from ..recent import set_previews
        set_previews(on)
        self._check_quietly('file_previews', on)

    def _fill_recent(self) -> None:
        """Grand menu Récents : liste détaillée (dossier, format, taille,
        date), aperçu sur demande, Ouvrir dans l'explorateur, Retirer."""
        from PySide6.QtWidgets import QWidgetAction
        from ..recent import RecentPanel
        self._recent_tips()
        m = self.recent_menu
        m.clear()
        panel = RecentPanel(self._recent())
        panel.setMinimumSize(760, 360)

        def go(p: str) -> None:
            m.close()
            self.open_chosen(p)

        def keep(lst: list) -> None:
            self.settings.setValue('fichiers/recents', lst)
            self._recent_tips()

        panel.openRequested.connect(go)
        panel.listChanged.connect(keep)
        panel.b_previews.toggled.connect(lambda on: self._check_quietly('file_previews', on))
        wa = QWidgetAction(m)
        wa.setDefaultWidget(panel)
        m.addAction(wa)
        self.recent_panel = panel

    def _recovery_dir(self) -> pathlib.Path:
        from ... import portable
        base = portable.data_dir() / 'recuperation'
        base.mkdir(parents=True, exist_ok=True)
        return base

    def start_autosave(self) -> None:
        """Sauvegarde de récupération périodique (lanceur seulement)."""
        import os
        from PySide6.QtCore import QLockFile
        d = self._recovery_dir()
        self._pid = os.getpid()
        self._lock = QLockFile(str(d / f'{self._pid}.lock'))
        self._lock.tryLock(0)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._autosave)
        minutes = max(1.0, float(self.settings.value('options/autosave_min', 3)))
        self._autosave_timer.start(int(minutes * 60000))

    def _autosave(self, wait: bool = False) -> None:
        """Sauvegarde de récupération : copie de la structure ici (quelques
        ms), encodage et compression dans un fil de fond — l'interface ne se
        fige plus sur les gros dessins. `wait` : attendre la fin (essais)."""
        import datetime as dt
        import json
        import threading
        from ...io import native
        if self.session_dir is not None:                 # session silencieuse : elle sert aussi de récupération
            self._autosave_session(wait)
            return
        if not self.modified or not hasattr(self, '_pid'):
            return
        err = getattr(self, '_autosave_error', None)
        if err:
            self._autosave_error = None
            self.statusBar().showMessage(tr('Sauvegarde de récupération impossible : {0}').format(err), 6000)
        th = getattr(self, '_autosave_thread', None)
        if th is not None and th.is_alive():
            return                                       # la précédente n'est pas finie
        d = self._recovery_dir()
        snap = native.snapshot(self.canvas.doc)
        meta = {'source': self.path or self.canvas.doc.source_path,
                'heure': dt.datetime.now().isoformat(timespec='seconds')}

        from ..progress import responsive

        def run():
            try:
                with responsive():                       # le fil de l'interface reprend vite le GIL (15/12)
                    native.write_atomic(snap, d / f'{self._pid}.vdz', level=1)
                (d / f'{self._pid}.json').write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
            except Exception as ex:                      # signalé au tour suivant (pas de Qt hors du fil principal)
                self._autosave_error = str(ex)
        self._autosave_thread = threading.Thread(target=run, name='autosave', daemon=True)
        self._autosave_thread.start()
        if wait:
            self._autosave_thread.join()

    def _autosave_session(self, wait: bool = False) -> None:
        """Session gardée en route (récupération après un arrêt brutal) :
        instantané ici, écriture dans un fil de fond ; rien si rien n'a
        changé depuis la dernière fois."""
        import threading
        from .. import session
        err = getattr(self, '_autosave_error', None)
        if err:
            self._autosave_error = None
            self.statusBar().showMessage(tr('Sauvegarde de la session impossible : {0}').format(err), 6000)
        th = getattr(self, '_autosave_thread', None)
        if th is not None and th.is_alive():
            return
        if getattr(self, '_session_due', False):         # onglets pas encore revenus
            return
        if getattr(self, '_reopening', None) is not None:     # (15/12) session en cours de reprise : rien d'écrit
            return                                           # (les dessins pas encore rouverts seraient effacés)
        self._store_current()
        sig = (tuple((t.uid, t.path, t.modified, len(t.undo)) for t in self.docs), self.doc_index)
        if sig == getattr(self, '_session_sig', None) and not any(t.modified for t in self.docs):
            return
        snap = session.snapshot(self)
        folder = self.session_dir
        count = self._session_count = getattr(self, '_session_count', 0) + 1

        from ..progress import responsive

        def run():
            try:
                with responsive():                       # le fil de l'interface reprend vite le GIL (15/12)
                    session.write(snap, folder)
                self._session_done = count
            except Exception as ex:                      # signalé au tour suivant
                self._autosave_error = str(ex)
        self._session_sig = sig
        self._autosave_thread = threading.Thread(target=run, name='session', daemon=True)
        self._autosave_thread.start()
        if wait:
            self._autosave_thread.join()

    def _once_safe(self, drop, mark: str = '') -> None:
        """Un dessin vient d'être rendu à la fenêtre (onglet rouvert, récupération, mise à jour) : son abri n'est
        effacé (`drop`) qu'une fois la session écrite avec lui — un arrêt brutal entre les deux le perdait. Sans
        session : tout de suite. `mark` : l'abri, écrit dans la session tant qu'il n'est pas effacé — arrêt juste
        avant l'effacement : il n'est plus proposé (`session.Reopen._shelters`) ; « ferme: » et l'identifiant de
        l'onglet gardé, « recup: », « maj: »."""
        if self.session_dir is None:
            drop()
            return
        self.__dict__.setdefault('_safe_drops', []).append((getattr(self, '_session_count', 0) + 1, drop, mark))
        if getattr(self, '_safe_timer', None) is None:
            self._safe_timer = QTimer(self)
            self._safe_timer.timeout.connect(lambda: self._safe_tick())
        self._safe_timer.start(100)

    def _safe_tick(self) -> None:
        th = getattr(self, '_autosave_thread', None)
        if th is not None and th.is_alive() or getattr(self, '_reopening', None) is not None:
            return
        self._drop_safe(getattr(self, '_session_done', 0))
        if self._safe_drops and self.session_dir is not None:
            if getattr(self, '_autosave_error', None):   # disque plein… : dit, retenté sans presser
                self._safe_timer.setInterval(30000)
            self._session_sig = None                     # écrite même si rien d'autre n'a changé
            self._autosave_session()

    def _drop_safe(self, done: float) -> None:
        """Les abris des dessins que la sauvegarde `done` (son rang) a gardés, effacés."""
        left = []
        for n, drop, mark in getattr(self, '_safe_drops', ()):
            if n > done:
                left.append((n, drop, mark))
                continue
            try:
                drop()
            except OSError:                              # tenu : proposé une fois de trop, jamais perdu
                pass
        self._safe_drops = left
        if not left and getattr(self, '_safe_timer', None) is not None:
            self._safe_timer.stop()

    def _clear_autosave(self) -> None:
        if not hasattr(self, '_pid'):
            return
        th = getattr(self, '_autosave_thread', None)
        if th is not None:
            th.join(10)                                  # ne pas laisser un fichier réécrit après le nettoyage
        d = self._recovery_dir()
        for ext in ('vdz', 'json'):
            (d / f'{self._pid}.{ext}').unlink(missing_ok=True)
        self._lock.unlock()

    def check_recovery(self) -> None:
        """Au démarrage : dessins d'une session arrêtée anormalement."""
        import json
        from PySide6.QtCore import QLockFile
        d = self._recovery_dir()
        for f in sorted(d.glob('*.vdz')):
            if getattr(self, '_pid', None) is not None and f.stem == str(self._pid):
                continue
            lock = QLockFile(str(d / f'{f.stem}.lock'))
            if not lock.tryLock(0):
                continue                                   # session encore ouverte
            try:
                mark = f'recup:{f.name}:{f.stat().st_mtime_ns}'
            except OSError:                              # parti entre-temps
                mark = ''
            if mark and mark in getattr(self, '_shelters_done', ()):       # déjà dans la session rouverte
                for p in (f, f.with_suffix('.json')):
                    p.unlink(missing_ok=True)
                lock.unlock()
                continue
            try:
                meta = json.loads((d / f'{f.stem}.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                meta = {}
            r = QMessageBox.question(
                self, tr('Récupération'),
                tr('Une session de VectorDrive s\'est arrêtée sans enregistrer ({0}, sauvegarde de {1}).\n\n'
                   'Récupérer ce dessin ?').format(pathlib.Path(meta.get('source') or tr('sans titre')).name,
                                                    meta.get('heure', '?')))
            if r == QMessageBox.StandardButton.Yes:
                if self.open_path(str(f)):                 # dans un nouvel onglet
                    self.path = None
                    self.modified = True
                    self._title()

                    def done(f=f):
                        for p in (f, f.with_suffix('.json')):
                            p.unlink(missing_ok=True)
                    self._once_safe(done, mark)
                    lock.unlock()
                    (d / f'{f.stem}.lock').unlink(missing_ok=True)
                    continue
                else:                                      # illisible ici : gardé aussi (il était supprimé)
                    f.replace(f.with_name(f.name + '.ignore'))
            else:                                          # (`replace` : un .ignore du même numéro, laissé par une
                f.replace(f.with_name(f.name + '.ignore'))  # autre fois, arrêtait le démarrage — FileExistsError)
            (d / f'{f.stem}.json').unlink(missing_ok=True)
            lock.unlock()
            (d / f'{f.stem}.lock').unlink(missing_ok=True)

    def import_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('Importer'), self._last_dir('importer'),
                                              registry.filter_string())
        if not path:
            return
        self._remember_dir('importer', path)
        self._import_file(path, ask=True)

    def _tab_here(self):
        """L'onglet affiché : celui qu'un import vise (la fenêtre vit pendant la lecture et la question des versions, un
        autre dessin peut s'ouvrir entre-temps, 19/12)."""
        return self.docs[self.doc_index] if 0 <= self.doc_index < len(self.docs) else None

    def _tab_held(self):
        """`with self._tab_held() as tab:` l'onglet visé par un import, tenu pendant la lecture : vide, il n'est pas pris
        par un fichier qui s'ouvre entre-temps (`_open_in_tab`)."""
        import contextlib

        @contextlib.contextmanager
        def held():
            before, tab = getattr(self, '_import_home', None), self._tab_here()
            self._import_home = tab
            try:
                yield tab
            finally:
                self._import_home = before
        return held()

    def _back_to(self, tab) -> bool:
        """Revient à l'onglet `tab` (`_tab_here`) ; faux, et dit, s'il a été fermé."""
        if tab is None or tab is self._tab_here():
            return True
        i = next((k for k, t in enumerate(self.docs) if t is tab), -1)
        if i < 0:
            self.statusBar().showMessage(tr('Le dessin visé par cet import a été fermé : rien n’est importé'), 10000)
            return False
        self.switch_tab(i)
        return True

    def _import_file(self, path: str, ask: bool | str = False) -> list:
        """Le fichier `path` ajouté au dessin (Ctrl+I, glisser-déposer, coller), en un pas d'annulation, choisi et
        montré (`_show_import`). Une fiche de Mac : le vrai fichier voisin est proposé ; un fichier sans rien à importer
        est dit, le dessin reste tel quel (16/12). `ask` : l'utilisateur est là, les versions d'un AI ou d'un PDF
        peuvent lui être demandées (`_read_versions`). Rend les objets importés."""
        from ...io import model3d
        from ..progress import Cancelled
        try:
            tol = self._chain_tol(path)

            def work():                                  # tout dans le fil de calcul (15/12)
                d = read_ready(path, tol, False)
                return d, paint_entries(d)
            with self._tab_held() as home:
                other, shown = self._read_versions(tr('Import de {0}').format(pathlib.Path(path).name), path, work, ask)
        except Cancelled:
            return []
        except Exception as ex:
            near = self._real_file(tr('Import impossible'), path, ex)
            if near:
                return self._import_file(near, ask=ask)
            if near is None and not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Import impossible'), f'{pathlib.Path(path).name}\n\n{ex}')
            return []
        if not any(L.items for L in other.layers) and model3d.source_of(other) is None:
            QMessageBox.warning(self, tr('Rien à importer'), '\n\n'.join([pathlib.Path(path).name, _empty_why(other)]))
            return []
        if not self._back_to(home):
            return []
        self.statusBar().clearMessage()
        self._import_undo_step()
        snap = self._undo[-1] if self._undo else None
        added = self._import_articles(self._adopt_layers(other), other, path)   # un article (12/12)
        self._paint_ready(shown)
        self.canvas.invalidate()
        self.canvas.select(added)
        self._on_doc_changed()
        self._show_import([other], added, snap)
        return added

    def _import_files(self, paths: list) -> tuple[list, list]:
        """Plusieurs fichiers ajoutés au dessin ensemble (lâchés sur le plan de travail, collés) : lus dans le fil de
        calcul, avec Annuler ; UN pas d'annulation pour le lot ; la vue portée une fois (17/12). Rend (objets importés,
        [(fichier, pourquoi refusé)])."""
        from ...core import progress as P
        from ...io import model3d
        from ..progress import Cancelled, run
        tols = {p: self._chain_tol(p) for p in paths}

        def work():
            out = []
            for i, p in enumerate(paths):
                P.step(i, len(paths), pathlib.Path(p).name)          # Annuler : entre deux fichiers
                try:
                    d = read_ready(p, tols[p], False)
                    out.append((p, d, paint_entries(d)))
                except P.Cancelled:
                    raise
                except Exception as ex:                  # noqa: BLE001 — dit avec les autres refus
                    out.append((p, ex, None))
            return out
        try:
            with self._tab_held() as home:
                got = run(self, tr('Import de {0} fichiers').format(len(paths)), work)
        except Cancelled:
            return [], []
        refused, docs = [], []
        self._oda_shown = False                          # DWG sans convertisseur : proposé une fois
        try:
            for p, d, shown in got:
                if isinstance(d, BaseException):
                    if not self._offer_oda(d):
                        refused.append((p, d))
                elif not any(L.items for L in d.layers) and model3d.source_of(d) is None:
                    refused.append((p, _empty_why(d)))
                else:
                    docs.append((p, d, shown))
        finally:
            self._oda_shown = None
        if not docs or not self._back_to(home):
            return [], refused
        self.statusBar().clearMessage()
        self._import_undo_step()                         # un pas pour tout le lot
        snap, added = (self._undo[-1] if self._undo else None), []
        with self._undo_hold():
            for p, d, shown in docs:
                added += self._import_articles(self._adopt_layers(d), d, p)
                self._paint_ready(shown)
        self.canvas.invalidate()
        self.canvas.select(added)
        self._on_doc_changed()
        self._show_import([d for _p, d, _s in docs], added, snap)
        return added, refused

    def _undo_hold(self):
        """Les pas d'annulation posés dedans n'en sont pas (celui du lot est déjà posé)."""
        import contextlib
        held = getattr(self, '_undo_held', False)

        @contextlib.contextmanager
        def hold():
            self._undo_held = True
            try:
                yield
            finally:
                self._undo_held = held
        return hold()

    #: un dessin importé dont la diagonale fait moins de cette part de celle de la vue passe pour absent
    IMPORT_MIN_PART = 0.02

    def _show_import(self, others: list, added: list, snap=None) -> None:
        """Le dessin importé doit se voir (16/12 : « Imports impossibles ») : il garde les coordonnées de son fichier,
        souvent hors de la vue du dessin en cours — rien ne paraissait alors. La vue ne bouge que si l'import (tout le
        lot) ne la touche pas du tout ou n'y est qu'un point (diagonale sous 2 % de celle de la vue) : elle est portée
        sur tout le dessin, ou sur l'import seul s'il y serait encore un point ; Ctrl+Z la rend comme avant (17/12 ;
        `snap` : le pas d'annulation de l'import), « Vue précédente » aussi. Tout dans des calques masqués : c'est
        dit. La première remarque de la lecture est dite aussi."""
        import math
        c = self.canvas
        box = _flat_box(it.bbox() for o in others for L in o.layers if L.visible for it in L.items if it.visible)
        more = []
        if box is None:
            if added:
                hidden = [L.name for o in others for L in o.layers if L.items and not L.visible]
                more.append(tr('rien à voir : ses calques sont masqués ({0}), à montrer dans le panneau Calques')
                            .format(', '.join(f'« {n} »' for n in hidden)))
        else:
            (x0, y1), (x1, y0) = c.to_doc(_corner(0, 0)), c.to_doc(_corner(c.width(), c.height()))
            touches = box[0] <= x1 and box[2] >= x0 and box[1] <= y1 and box[3] >= y0
            diag, view = math.hypot(box[2] - box[0], box[3] - box[1]), math.hypot(c.width(), c.height())
            if not touches or diag * c.scale < self.IMPORT_MIN_PART * view:
                whole = _flat_box([c.doc.bbox(include_plate=True, visible_only=True), box])
                k = 0.9 * min(max(c.width(), 100) / max(whole[2] - whole[0], 1e-3),
                              max(c.height(), 100) / max(whole[3] - whole[1], 1e-3))
                was = (c.scale, c.ox, c.oy)
                c._view_t = 0.0                          # la vue d'avant est retenue, même toute récente
                c.fit(box if diag * k < self.IMPORT_MIN_PART * view else whole)
                # (pas, vue d'avant, vue posée) : Ctrl+Z ne rend la vue d'avant que si celle-ci n'a pas bougé depuis
                self._import_view = (snap, was, (c.scale, c.ox, c.oy)) if snap is not None else None
                more.append(tr('la vue est portée sur le dessin importé'))
        if any((o.extra.get('fao') or {}).get('operations') and not getattr(o, 'cam_note', '') for o in others):
            more.append(tr('ses outils et ses opérations d’usinage ne sont pas importés : ouvrir le '
                           'fichier pour les avoir'))
        said = [r for o in others for r in o.report]
        if said:
            more.append(tr('{0} remarque(s) : {1}').format(len(said), said[0]))
        cam = list(dict.fromkeys(n for o in others if (n := getattr(o, 'cam_note', ''))))
        if cam:                                          # en tête : la fin d'un long message est coupée
            self.cam_panel.info.setText('\n'.join(cam))
        if more or cam:
            told = self.statusBar().currentMessage() or tr('{0} objet(s) importé(s)').format(len(added))
            self.statusBar().showMessage(' ; '.join(cam + [told] + more), 15000)

    def _file_by_hand(self, path: str, x: float, y: float) -> None:
        """Un fichier lâché sur le plan de travail. Un AI ou un PDF, qui peut demander ses versions : après le dépôt —
        l'explorateur qui glisse n'attend pas la fermeture de la fenêtre (19/12)."""
        from ...io.import_choice import may_ask
        if may_ask(path):
            QTimer.singleShot(0, self, lambda: self._file_dropped(path, x, y, ask=True))
        else:
            self._file_dropped(path, x, y)

    def _files_dropped(self, paths, x: float, y: float, ask: bool = False) -> None:
        """Plusieurs fichiers lâchés ensemble sur le plan de travail, ou collés : les fiches de Mac laissées de côté ;
        mails, boîtes et symboles comme un par un ; les dessins importés ensemble (`_import_files`) ; un seul message
        pour tout ce qui n'a pas pu être pris (17/12)."""
        from ..mail_import import is_mailbox
        paths, aside = self._without_mac([str(p) for p in paths])
        mine, drawings, refused = [], [], []
        for p in paths:
            ext = pathlib.Path(p).suffix.lower()
            if ext in ('.eml', '.msg', '.pst', '.ost', '.smb') or self._from_library(p):
                mine.append(p)
            elif registry.by_extension(p) is not None:
                drawings.append(p)
            elif is_mailbox(p):
                mine.append(p)
            else:
                refused.append((p, _not_read(p)))
        for p in mine:
            self._file_dropped(p, x, y)
        if len(drawings) == 1 and not refused:
            self._import_file(drawings[0], ask=ask and len(paths) == 1)
        elif drawings:
            refused += self._import_files(drawings)[1]
        self._say_refused(refused, tr('Import impossible'))
        self._say_aside(aside)

    def _one_message(self, on: bool = True):
        """Les refus d'un lot de fichiers rassemblés (`self._refused`) et dits en un message à la fin (17/12) ;
        dans un autre lot : celui du dehors les dit."""
        import contextlib

        @contextlib.contextmanager
        def bag():
            if not on or getattr(self, '_refused', None) is not None:
                yield
                return
            self._refused = []
            try:
                yield
            finally:
                refused, self._refused = self._refused, None
                self._say_refused(refused)
        return bag()

    def _say_refused(self, refused: list, title: str = '') -> None:
        """Un message pour les fichiers d'un lot qui n'ont pas pu être pris : leur nom et pourquoi (17/12)."""
        if not refused:
            return
        if getattr(self, '_refused', None) is not None:  # dans un lot plus grand : dit avec lui
            self._refused.extend(refused)
            return
        lines = [f'{pathlib.Path(p).name} : {(str(why).strip().splitlines() or [type(why).__name__])[0]}'
                 for p, why in refused[:12]]
        if len(refused) > 12:
            lines.append(tr('… et {0} autre(s)').format(len(refused) - 12))
        QMessageBox.critical(self, title or tr('Ouverture impossible'), tr('{0} fichier(s) non pris :').format(
            len(refused)) + '\n\n' + '\n'.join(lines))

    def _without_mac(self, paths: list) -> tuple[list, int]:
        """(`paths` sans les fiches de Mac, leur nombre). Un fichier seul est gardé (`_real_file` le dit) ; rien que
        des fiches : les vrais fichiers voisins, si l'utilisateur le veut. Les 4 octets sont lus dans le fil de calcul
        (17/12), jamais ceux d'un fichier resté en ligne (`file_check.mac_files`)."""
        from ...io import file_check
        todo = [p for p in paths if file_check.suspect(p)] if len(paths) > 1 else []
        if not todo:
            return paths, 0
        from ..progress import Cancelled, run
        try:
            mac = run(self, tr('Lecture de {0} fichiers').format(len(todo)), file_check.mac_files, todo)
        except (Cancelled, OSError):
            return paths, 0
        rest = [p for p in paths if p not in mac]
        if rest or not mac:
            return rest, len(mac)
        near = list(dict.fromkeys(n for n in map(file_check.neighbour_of, mac) if n))
        text = tr('Ces {0} fichiers sont des fiches créées par un Mac, ils ne contiennent aucun dessin.').format(
            len(mac))
        if getattr(self, '_silent', False):              # la fenêtre se ferme : rien à demander
            self._refused.extend((p, text) for p in mac)
            return [], 0
        if not near:
            QMessageBox.critical(self, tr('Ouverture impossible'), text + '\n' + tr('Demander les vrais fichiers à '
                                                                                   'l’expéditeur.'))
            return [], 0
        ok = QMessageBox.question(self, tr('Fiches de Mac'), text + '\n\n' + tr('Prendre les vrais fichiers, à côté ?')
                                  + '\n' + '\n'.join(pathlib.Path(n).name for n in near[:12]))
        return (near if ok == QMessageBox.StandardButton.Yes else []), 0

    def _say_aside(self, n: int) -> None:
        """Fiches de Mac laissées de côté : ajouté au message de la barre d'état."""
        if n:
            said = self.statusBar().currentMessage()
            self.statusBar().showMessage(' ; '.join(([said] if said else []) + [
                tr('{0} fiche(s) de Mac sans dessin laissée(s) de côté').format(n)]), 15000)

    def _real_file(self, title: str, path, ex) -> str | None:
        """L'erreur `ex` vient d'une fiche de Mac dont le vrai fichier est à côté : proposé ; rend son chemin, ou ''
        si l'utilisateur n'en veut pas. Toute autre erreur : None."""
        near = getattr(ex, 'neighbour', '')
        if not near or getattr(self, '_silent', False):
            return None
        ok = QMessageBox.question(self, title, f'{pathlib.Path(path).name}\n\n{ex}\n\n'
                                  + tr('Prendre « {0} » ?').format(pathlib.Path(near).name))
        return near if ok == QMessageBox.StandardButton.Yes else ''

    @staticmethod
    def _local_files(mime) -> list:
        """Les fichiers d'un glisser ou du presse-papiers."""
        if mime is None or not mime.hasUrls():
            return []
        return [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]

    @staticmethod
    def _droppable(paths) -> list:
        """Ceux des fichiers glissés que VectorDrive prend sur sa fenêtre : dessins, mails, boîtes ; sans les lire."""
        from ..mail_import import BOXES
        return [p for p in paths if registry.by_extension(p) is not None
                or pathlib.Path(p).suffix.lower() in ('.eml', '.msg', '.pst', '.ost', *BOXES)]

    def _open_dropped(self, paths) -> None:
        """Fichiers lâchés sur la fenêtre hors du plan de travail (ruban, onglets, panneaux — avant : refusés) :
        ouverts chacun dans son onglet ; un mail ou une boîte : comme sur le plan de travail (16/12). Ce que
        VectorDrive ne lit pas (dossier, programme, texte…) et les fichiers illisibles : un seul message (17/12)."""
        from ..mail_import import is_mailbox
        with self._one_message():
            ok = self._droppable(paths)
            mails = [p for p in ok if registry.by_extension(p) is None or is_mailbox(p)]
            for p in mails:
                self._file_dropped(p, *self._view_center())
            self._say_refused([(p, _not_read(p)) for p in paths if p not in ok])
            drawings = [p for p in ok if p not in mails]
            if drawings:
                self.open_received(drawings, ask=len(paths) == 1)      # lâché avec d'autres : pas de question

    def _adopt_cam(self, other, path: str) -> None:
        """Les opérations d'usinage du fichier importé, ajoutées à celles du dessin quand son format sait le faire
        (`registry.Format.adopt`, 23/12) ; ce qu'il en dit est gardé dans `other.cam_note` (`_show_import`). Dans le pas
        d'annulation de l'import."""
        f, doc = registry.by_extension(path), self.canvas.doc
        if f is None or f.adopt is None or not (other.extra.get('fao') or {}).get('operations'):
            return
        before = dict(doc.extra)
        try:
            other.cam_note = f.adopt(doc, other)
        except Exception as ex:                          # noqa: BLE001 — un plugin en défaut : les formes seules, et dit
            doc.extra.clear()
            doc.extra.update(before)
            other.cam_note = tr('Formes seules : ses opérations d’usinage n’ont pas pu être ajoutées ({0})').format(ex)
        changed = [k for k in {**before, **doc.extra} if doc.extra.get(k) is not before.get(k)]
        top = self._undo[-1] if self._undo else ()
        if len(top) > 7:
            for k in changed:
                top[7].setdefault(k, copy.deepcopy(before.get(k)))
        if 'fao' in changed:
            self.cam_panel.refresh()
            self.cam_panel._program_changed()

    def _import_articles(self, added: list, other, path: str) -> list:
        """Le fichier importé (Ctrl+I, glisser-déposer) pris en articles, comme l'import d'un mail (12/12, « Ctrl+I =
        un seul article ») : d'office, les objets de chaque calque normal du fichier (visible, non verrouillé, pas
        « montré seulement » : plaque de reprise, programme U01) font UN groupe, dans SON calque — un seul calque
        normal (.ai, SVG, PDF d'une page…) : un article, nommé comme le fichier ; plusieurs : un par calque, nommé
        comme lui. Les calques du fichier ne sont jamais fusionnés (la gamme les retrouve par nom) ; masqués,
        verrouillés, montrés seulement : laissés tels quels. Un objet seul n'est pas regroupé
        (`mail_import.group_articles`). F10 › Fichiers (`import/articles`) « objet » : comme avant. Dans le pas
        d'annulation de l'import. Rend les objets de premier niveau, à choisir."""
        from ...cam.fixture import is_view_layer
        from ...io import model3d
        from ..doctabs import same_file
        from ..mail_import import group_articles
        from ..options import value
        self._adopt_cam(other, path)
        if value(self.settings, 'import/articles') == 'objet' or len(added) < 2:   # un ancien « calque » : « un »
            return list(added)
        doc = self.canvas.doc
        normal = [L for L in other.layers if L.items and L.visible and not L.locked and not is_view_layer(L)]
        stem = pathlib.Path(path).stem
        tops, made = [], 0
        for L in list(other.layers):
            if not any(L is n for n in normal):
                tops += L.items                          # laissé tel quel : jamais vidé ni rendu visible
                continue
            got = group_articles(doc, [(path, list(L.items))], 'un', stem if len(normal) == 1 else (L.name or stem))
            made += sum(1 for t in got if isinstance(t, Group) and not any(t is a for a in added))
            tops += got
        src = model3d.source_of(other)                   # l'avis « le dessin garde sa pièce 3D » (`_adopt_part3d`)
        kept = src is not None and not same_file(model3d.source_of(doc), src)   # vient de s'afficher : il reste
        if made and not kept:
            self.statusBar().showMessage(tr('{0} objets importés en {1} article(s) : Dégrouper pour les séparer '
                                            '(F10 › Fichiers : un objet par contour)').format(len(added), made), 8000)
        return tops

    def _import_undo_step(self) -> None:
        """Le pas d'annulation d'un import : la pièce 3D qu'il apporte s'en va avec lui."""
        from ...core import placement3d as P3
        from ...io import model3d
        self.push_undo(keys=(model3d.SOURCE_KEY, P3.KEY))

    def _adopt_layers(self, other) -> list:
        """Calques d'un dessin importé ajoutés à celui-ci, couleurs (outils) gardées ; un fichier 3D garde sa 3D. Rend les
        objets."""
        from ...core.underlay import renew_ids
        renew_ids(self.canvas.doc, other)
        items = [it for L in other.layers for it in L.items]
        remap = self.canvas.doc.adopt_tool_colors(items, other.tool_colors(items))
        for L in other.layers:
            L.tool = remap.get(int(getattr(L, 'tool', 0) or 0), getattr(L, 'tool', 0))
            self.canvas.doc.layers.append(L)
        self._adopt_part3d(other)
        return items

    def _adopt_part3d(self, other) -> None:
        """Un fichier 3D importé reste une pièce 3D, comme s'il avait été ouvert : la vue 3D, la FAO 3D et le dessin enregistré
        la retrouvent. Un dessin n'a qu'une pièce : celui qui en a déjà une la garde, et le message le dit."""
        from ...core import placement3d as P3
        from ...io import model3d
        from ..doctabs import same_file
        src = model3d.source_of(other)
        if src is None:
            return
        doc = self.canvas.doc
        mine = model3d.source_of(doc)
        if mine is not None:
            if not same_file(mine, src):
                self.statusBar().showMessage(tr('Le dessin garde sa pièce 3D ({0}) : {1} n\'est importé qu\'en vue de dessus').format(
                    pathlib.Path(mine).name, pathlib.Path(src).name), 12000)
            return
        doc.extra[model3d.SOURCE_KEY] = os.path.abspath(src)
        if P3.KEY in other.extra:
            doc.extra[P3.KEY] = copy.deepcopy(other.extra[P3.KEY])
        else:
            doc.extra.pop(P3.KEY, None)

    # --- session silencieuse ------------------------------------------------------------------
    def start_session(self, folder=None) -> bool:
        """Session silencieuse (lanceur) : fermeture sans question, tout
        rouvert au démarrage. Une seule fenêtre à la fois tient une session
        (verrou) ; rend False si une autre la tient déjà."""
        from PySide6.QtCore import QLockFile
        from .. import session
        d = pathlib.Path(folder) if folder else session.default_dir()
        d.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(d / 'session.lock'))
        lock.setStaleLockTime(0)                         # tenue tant que la fenêtre vit (verrou mort : repris)
        if not lock.tryLock(0):                          # d'un autre poste (partage, clé) arrêté net : Qt ne le reprend
            import sys                                   # jamais ; Windows refuse d'effacer celui d'une fenêtre vivante
            from ...portable import _free_stale
            if sys.platform != 'win32' or not _free_stale(lock) or not lock.tryLock(0):
                return False
        old = getattr(self, '_session_lock', None)
        if old is not None:
            old.unlock()
        self._session_lock = lock
        self.session_dir = d
        return True

    def _test_session(self) -> None:
        """Essais et autotest (`VECTORDRIVE_SESSION_TEMP` = dossier
        temporaire) : chaque fenêtre a sa session jetable — fermée sans
        question, comme la fenêtre de tous les jours."""
        import os
        import tempfile
        parent = os.environ.get('VECTORDRIVE_SESSION_TEMP')
        if parent:
            pathlib.Path(parent).mkdir(parents=True, exist_ok=True)
            self.start_session(tempfile.mkdtemp(prefix='session_', dir=parent))

    def await_session(self) -> None:
        """Lanceur : les onglets de la session vont revenir (`restore_session`). D'ici là, rien n'est écrit dans la
        session, et une fermeture attend leur retour : elle enregistrait une session vide à leur place (30/12)."""
        self._session_due = True

    def restore_session(self) -> int:
        """`_restore_session`, puis la fermeture demandée avant le retour des onglets (`await_session`)."""
        self._session_due = False
        try:
            return self._restore_session()
        finally:
            if self.__dict__.pop('_close_due', False):
                QTimer.singleShot(0, self, self.close)

    def _restore_session(self) -> int:
        """Onglets de la dernière session, rendus sans question ; rend leur nombre. Fenêtre montrée (le lanceur) : pas
        à pas, l'onglet actif d'abord, la fenêtre vivante entre deux (`session.Reopen.run_steps`, 15/12)."""
        if self.session_dir is None:
            return 0
        from .. import session
        try:
            if self.isVisible() and getattr(self, '_reopening', None) is None:
                job = session.Reopen.of(self, self.session_dir, steps=True)
                return job.run_steps() if job is not None else 0
            return session.restore(self, self.session_dir)
        except Exception as ex:                          # session abîmée : on repart d'un dessin vide
            self.statusBar().showMessage(tr('Session illisible : {0}').format(ex), 10000)
            return 0

    def _after_reopening(self, fn) -> None:
        """`fn` tout de suite, ou à la fin de la reprise de la session en cours (`session.Reopen.later`) : ce que le
        démarrage lance de lui-même (nouveautés, recherche de mise à jour) n'ouvre rien pendant qu'elle tourne."""
        job = getattr(self, '_reopening', None)
        if job is not None:
            job.later.append(fn)
            return
        fn()

    def restore_window(self) -> bool:
        """Place, taille et panneaux de la fenêtre de la dernière session."""
        if self.session_dir is None:
            return False
        from .. import session
        try:
            return self._restore_quiet(lambda: session.restore_window(self, self.session_dir))
        except Exception:
            return False
        finally:
            self._columns_restored()

    def restore_panels(self) -> bool:
        """Les panneaux de la fenêtre de la dernière session (leur place, leur taille), sans la place de la fenêtre."""
        if self.session_dir is None:
            return False
        from .. import session
        try:
            return self._restore_quiet(lambda: session.restore_window(self, self.session_dir, geometry=False))
        except Exception:
            return False
        finally:
            self._columns_restored()

    def _restore_quiet(self, fn) -> bool:
        """`fn` : la disposition de la session remise au lancement — par les colonnes (`Columns.restored`, 10/12) : la
        palette FAO cachée avec sa colonne à la dernière session ne ferme plus la FAO."""
        cols = getattr(self, 'columns', None)
        return bool(cols.restored(fn) if cols is not None else fn())

    def _columns_restored(self) -> None:
        """Les panneaux viennent d'être remis comme à la dernière session (sans signal) : les boutons de colonne et
        les commandes des panneaux disent ce qui est montré."""
        self._panels_restored = True
        self._layers_tabs_shown = False                  # onglets de calques ouverts : le panneau Calques masqué
        self._layers_follow_tabs()
        cols = getattr(self, 'columns', None)
        if cols is not None:
            self.dock_actions_follow()
            cols.sync()

    def save_session(self) -> pathlib.Path | None:
        if self.session_dir is None or getattr(self, '_session_due', False):
            return None
        from .. import session
        job = getattr(self, '_reopening', None)
        if job is not None:                              # (15/12) session en cours de reprise : finie d'abord (les
            job.finish_now()                             # dessins pas encore rouverts ne sont pas effacés)
        th = getattr(self, '_autosave_thread', None)
        if th is not None:
            th.join(10)                                  # pas deux écritures à la fois
        out = session.save(self, self.session_dir)
        self._drop_safe(float('inf'))                    # tout ce qui est ouvert vient d'être gardé
        return out
