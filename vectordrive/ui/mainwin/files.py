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
    (None : pas de raccord)."""
    if tol is None:
        return
    from ...core import chain as CH
    j, c, _ = CH.chain_layers(doc.layers, tol)
    if j:
        doc.report.append(tr('{0} raccord(s), {1} contour(s) fermé(s)').format(j, c))


def read_ready(path: str, tol: float | None, with_companion: bool = True, preread=None):
    """Le document de `path` prêt à montrer (fil de calcul, 15/12) : lu (sauf `preread`, déjà lu par `open_paths`),
    raccordé (`after_read`), son compagnon repris hors .vdz (ses remarques en tête si `with_companion`, comme à
    l'ouverture ; tues sinon, comme à l'import), ses cadres calculés (`registry.warm`). Avant, tout cela
    sauf la lecture se faisait dans le fil de l'interface : 1 à 2 s figées pour 20 000 objets."""
    from ...io import companion
    doc = preread if preread is not None else registry.open_document(path)
    after_read(doc, path, tol)
    if pathlib.Path(path).suffix.lower() != '.vdz':
        notes = companion.apply(doc, path)
        if with_companion:
            doc.report[:0] = notes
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
        from ..options import value
        from ..recent import DIALOG_KEY, open_file_dialog, previews_on, recent_folders
        if value(self.settings, 'ouvrir/navigateur'):
            self.file_browser()
            return
        if not previews_on():
            paths, _ = QFileDialog.getOpenFileNames(self, tr('Ouvrir'), self._last_dir('ouvrir'),
                                                    registry.filter_string())
        else:
            dlg = open_file_dialog(self, tr('Ouvrir'), self._last_dir('ouvrir'), registry.filter_string())
            dlg.setHistory(recent_folders(self.settings))
            saved = self.settings.value(DIALOG_KEY)
            if saved:
                dlg.restoreGeometry(saved)
            paths = dlg.selectedFiles() if dlg.exec() else []
            self.settings.setValue(DIALOG_KEY, dlg.saveGeometry())
            self._check_quietly('file_previews', previews_on())     # coupés dans la boîte ?
        if paths:
            self._remember_dir('ouvrir', paths[0])
        self.open_paths(paths)

    def open_paths(self, paths) -> int:
        """Plusieurs dessins, chacun dans son onglet ; lus d'abord ensemble —
        sur plusieurs processus quand la lecture s'annonce longue (gros DXF) —
        puis ouverts comme `open_path`. Rend le nombre ouverts."""
        paths = [str(p) for p in paths]
        pre: dict = {}
        if len(paths) > 1:
            from ...core import workers
            from ..progress import Cancelled, run
            todo = [p for p in paths if self.tab_of(p) < 0 and pathlib.Path(p).suffix.lower() != '.vdz'
                    and not self._program_only(p)]
            if len(todo) > 1:
                try:
                    docs = run(self, tr('Ouverture de {0} fichiers').format(len(todo)), workers.adaptive_map,
                               registry.read_for_open, [(p,) for p in todo], text='Fichier {0} sur {1}')
                except Cancelled:
                    return 0
                except Exception:                        # noqa: BLE001 — processus en défaut : un par un
                    docs = []
                pre = dict(zip(todo, docs))
        self._oda_shown = False                          # DWG sans convertisseur : proposé une fois
        try:
            return sum(bool(self.open_path(p, preread=pre.get(p))) for p in paths)
        finally:
            self._oda_shown = None

    def open_received(self, paths) -> int:
        """Fichiers passés par un autre programme (double clic, « Ouvrir avec », lancement suivant ; pièce jointe
        ouverte depuis MailCraft, Outlook…, demande du 13/12). Un fichier d'un dossier temporaire ou de messagerie
        (`io.received`) est d'abord copié dans les données de VectorDrive — la messagerie peut l'effacer, il est
        souvent en lecture seule — et c'est la copie qui s'ouvre : la pièce 3D d'un STEP reste lisible, le .vdz
        enregistré ne vise jamais le dossier temporaire ; son onglet n'a pas de fichier (Ctrl+S demande où
        l'enregistrer ; « Enregistrer sous » propose son nom, son format si .vdz/.vnd). Les autres : `open_paths`. Pendant la
        restauration des onglets du lancement (`hold_received`) : copiés tout de suite, ouverts après. Rend le nombre
        ouverts."""
        from ...io import received
        paths = [os.path.abspath(str(p)) for p in paths if p]
        items = [(p, received.secure(p) if received.is_transient(p) else False) for p in paths]
        held = getattr(self, '_held_received', None)
        if held is not None:                             # onglets en cours de restauration : à la suite
            held.extend(items)
            return 0
        return self._open_received(items)

    def hold_received(self, on: bool) -> int:
        """Lancement (13/12) : les fichiers passés par d'autres lancements pendant la restauration des onglets
        (session, mise à jour, onglets gardés) attendent sa fin (`on` vrai) ; `on` faux : ouverts, dans l'ordre
        reçu. Rend le nombre ouverts."""
        if on:
            self._held_received = []
            return 0
        held, self._held_received = getattr(self, '_held_received', None) or [], None
        return self._open_received(held) if held else 0

    def _open_received(self, items) -> int:
        """`items` : [(fichier, copie)] ; copie False : fichier ordinaire, None : copie impossible."""
        from ..doctabs import same_file
        if all(c is False for _p, c in items):
            return self.open_paths([p for p, _c in items])
        n = 0
        for p, copy in items:
            if copy is False:
                n += bool(self.open_path(p))
                continue
            target = str(copy) if copy is not None else p
            if not self.open_path(target):
                continue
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
        paths, insert = dlg.paths, dlg.insert
        seen = getattr(getattr(dlg, 'panel', None), '_folder', None)
        dlg.deleteLater()
        if remember and seen is not None:                # même sans rien ouvrir : on y revient
            self.settings.setValue('dossier/ouvrir', str(seen))
        if not ok or not paths:
            return None
        if remember:
            self._remember_dir('ouvrir', paths[0])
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
            self.open_paths(drawings)                    # plusieurs : lus ensemble
        return None

    def _offer_oda(self, ex) -> bool:
        """DWG sans ODA File Converter sur le poste : le message, avec sa page de téléchargement et le choix du
        programme (retenu dans F10 > Fichiers). Rend vrai s'il s'agissait de cela."""
        from ...io import dwg
        if not isinstance(ex, dwg.ConverterMissing):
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

    def open_path(self, path: str, preread=None) -> bool:
        """Ouvre un dessin dans un nouvel onglet. Déjà ouvert : relu dans son
        onglet s'il n'y est pas modifié (options d'import du moment) ; modifié,
        une copie fraîche s'ouvre à côté — rien n'est perdu. `preread` : le
        document déjà lu (ou l'erreur de lecture) par `open_paths`. Un
        programme machine (.iso, .nc…) s'ouvre dans le visualiseur."""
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
                return False
            except OSError as ex:
                if netguard.is_net_error(ex):            # partage muet : les onglets suivants du même partage
                    netguard.mark_down(path)             # (session, paramètres) ne sont pas attendus un à un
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

            def work():
                if netguard.is_remote(path):             # un partage (15/12) : sa date lue AVANT la lecture, dans ce
                    st = os.stat(path)                   # fil (Ctrl+S la compare ; jamais lue après coup)
                    read_stamp.append((st.st_mtime_ns, st.st_size))
                d = read_ready(path, tol, True, preread)
                return d, paint_entries(d)
            doc, shown = run(self, tr('Ouverture de {0}').format(pathlib.Path(path).name), work)
            again = self.tab_of(path)                    # la fenêtre a vécu pendant la lecture : onglets ouverts ou
            if again != already:                         # fermés entre-temps (fichier reçu…), la place est revue
                reload_at = again if again >= 0 and not self.docs[again].modified else None
        except Cancelled:
            return False
        except Exception as ex:
            if netguard.is_net_error(ex):                # partage muet : tenu pour tel (session, paramètres : les
                netguard.mark_down(path)                 # onglets suivants du même partage ne sont pas attendus)
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Ouverture impossible'), netguard.why(path, ex)    # partage muet :
                                     if netguard.is_net_error(ex) else f'{pathlib.Path(path).name}\n\n{ex}')  # dit
            return False
        self._missing_fonts(doc)
        # Ctrl+S réenregistre le VDZ, ou le VND et le dessin LaserType (sauf fichier lu en partie, GVT : « Enregistrer
        # sous ») ; un autre format, modèle TypeEdit compris : seulement le fichier de travail, celui qui a son
        # compagnon (un fichier reçu n'est jamais écrasé d'un Ctrl+S)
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
        self.open_path(p)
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
            self.open_path(p)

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
        if getattr(self, '_reopening', None) is not None:     # (15/12) session en cours de reprise : rien d'écrit
            return                                           # (les dessins pas encore rouverts seraient effacés)
        self._store_current()
        sig = (tuple((t.uid, t.path, t.modified, len(t.undo)) for t in self.docs), self.doc_index)
        if sig == getattr(self, '_session_sig', None) and not any(t.modified for t in self.docs):
            return
        snap = session.snapshot(self)
        folder = self.session_dir

        from ..progress import responsive

        def run():
            try:
                with responsive():                       # le fil de l'interface reprend vite le GIL (15/12)
                    session.write(snap, folder)
            except Exception as ex:                      # signalé au tour suivant
                self._autosave_error = str(ex)
        self._session_sig = sig
        self._autosave_thread = threading.Thread(target=run, name='session', daemon=True)
        self._autosave_thread.start()
        if wait:
            self._autosave_thread.join()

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
                    f.unlink(missing_ok=True)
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
        from ..progress import Cancelled, run
        try:
            tol = self._chain_tol(path)

            def work():                                  # tout dans le fil de calcul (15/12)
                d = read_ready(path, tol, False)
                return d, paint_entries(d)
            other, shown = run(self, tr('Import de {0}').format(pathlib.Path(path).name), work)
        except Cancelled:
            return
        except Exception as ex:
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Import impossible'), str(ex))
            return
        self._import_undo_step()
        added = self._import_articles(self._adopt_layers(other), other, path)   # un article (12/12)
        self._paint_ready(shown)
        self.canvas.invalidate()
        self.canvas.select(added)
        self._on_doc_changed()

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
        if not lock.tryLock(0):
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

    def restore_session(self) -> int:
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
        if self.session_dir is None:
            return None
        from .. import session
        job = getattr(self, '_reopening', None)
        if job is not None:                              # (15/12) session en cours de reprise : finie d'abord (les
            job.finish_now()                             # dessins pas encore rouverts ne sont pas effacés)
        th = getattr(self, '_autosave_thread', None)
        if th is not None:
            th.join(10)                                  # pas deux écritures à la fois
        return session.save(self, self.session_dir)
