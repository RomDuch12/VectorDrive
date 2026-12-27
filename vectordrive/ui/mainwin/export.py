"""Fenêtre principale : enregistrer, exporter, BAT, mails, imprimer, brut, logos.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ExportMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import os
import pathlib

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox, QDialog

from ...core.document import Group
from ...io import registry
from ...i18n import tr

from ._shared import _LogoSignals


def _disk_changed(path, stamp) -> bool | None:
    """Le fichier diffère-t-il de `stamp` (date en ns, taille) ? Effacé depuis : False ; illisible, partage
    injoignable : None — « je ne sais pas », jamais « pas modifié » (15/12)."""
    from ...core import netguard
    try:
        st = os.stat(path)
    except OSError as ex:
        return False if isinstance(ex, FileNotFoundError) and not netguard.is_net_error(ex) else None
    return (st.st_mtime_ns, st.st_size) != stamp


class ExportMixin:
    """Méthodes de la fenêtre principale : enregistrer, exporter, BAT, mails, imprimer, brut, logos."""

    def save(self) -> None:
        if not self.path:
            self.save_as()
            return
        self._late_stamps()
        from ..progress import Cancelled
        try:
            changed = self.changed_on_disk(self.path)    # un partage : attendu, avec Annuler (15/12)
        except Cancelled:
            return
        by_tab = changed is False and self._saved_by_other_tab(self.path)
        if changed is not False or by_tab:
            box = QMessageBox(QMessageBox.Icon.Warning, tr('Fichier modifié par un autre programme'), tr(
                'Le fichier {0} a été modifié sur le disque depuis votre dernière lecture ou sauvegarde '
                '(par un autre poste ou un autre logiciel). L\'écraser ferait perdre ces modifications.')
                .format(pathlib.Path(self.path).name), parent=self)
            if by_tab:
                box.setWindowTitle(tr('Fichier enregistré depuis un autre onglet'))
                box.setText(tr('Le fichier {0} a été enregistré depuis un autre onglet après avoir été lu ou '
                               'enregistré dans celui-ci. L’écraser ferait perdre ce que '
                               'l’autre onglet y a mis.').format(
                                   pathlib.Path(self.path).name))
            if changed is None:                          # pas de réponse : « je ne sais pas », jamais « non »
                box.setWindowTitle(tr('Fichier impossible à vérifier'))
                box.setText(tr('Impossible de savoir si le fichier {0} a été modifié sur le disque depuis votre '
                               'dernière lecture ou sauvegarde (partage réseau injoignable, ou fichier illisible). '
                               'L’écraser pourrait faire perdre les modifications d’un autre poste.')
                            .format(pathlib.Path(self.path).name))
            over = box.addButton(tr('Écraser'), QMessageBox.ButtonRole.DestructiveRole)
            other = box.addButton(tr('Enregistrer sous…'), QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(other)
            box.exec()
            if box.clickedButton() is other:
                self.save_as()
                return
            if box.clickedButton() is not over:
                return
        self._write(self.path)

    SAVE_FILTERS = ('VectorDrive (*.vdz)',
                    'TypeEdit VND — données VectorDrive dans un .vdz à côté si besoin (*.vnd)')

    def _vnd_options(self, doc) -> None:
        """Réglages d'écriture des VND portés par le document."""
        from ..options import value
        if isinstance(doc.extra, dict):
            doc.extra['vnd_textes_vivants'] = bool(value(self.settings, 'vnd/textes_vivants'))
            doc.extra['vnd_premier_plan'] = bool(value(self.settings, 'vnd/premier_plan_montre'))

    def save_default_ext(self) -> str:
        """L'extension proposée d'office à l'enregistrement d'un dessin sans fichier (round 1160, demande
        « Enregistrement fichier vnd par défaut (vdz seul réglable) ») : '.vnd', ou '.vdz' selon F10 › Fichiers."""
        from ..options import value
        return '.vdz' if value(self.settings, 'fichiers/format_enregistrement') == 'vdz' else '.vnd'

    def save_filters(self) -> list:
        """Filtres d'« Enregistrer sous » : [(libellé, extensions)] — VDZ, VND, puis tous les formats qu'on sait
        écrire (cœur et plugins ; pas les programmes machine, qui s'exportent)."""
        out = [(tr(self.SAVE_FILTERS[0]), ('.vdz',)), (tr(self.SAVE_FILTERS[1]), ('.vnd',))]
        for f in registry.save_formats():
            if f.key not in ('vdz', 'vnd'):
                out.append((f'{tr(f.written_label())} ({" ".join("*" + e for e in f.extensions)})',
                            tuple(f.extensions)))
        return out

    def save_as(self) -> None:
        """Le dessin dans le format demandé : tout ce que ce format garde, et un compagnon .vdz à côté quand il ne garde
        pas tout (`_write`). Sans extension connue : celle du filtre choisi. Proposé : le format du fichier, sinon
        celui de F10 › Fichiers (VND d'office, ou VDZ : `save_default_ext`)."""
        pairs = self.save_filters()
        filters = [name for name, _exts in pairs]
        start = self._last_dir('enregistrer')
        tab = self.docs[self.doc_index] if 0 <= self.doc_index < len(self.docs) else None
        given = self._file_stem(tab.title) if tab is not None else ''
        got = getattr(tab, 'received', None) if tab is not None and not self.path else None    # (13/12) reçu
        if given:                                        # le nom donné à l'onglet : proposé comme nom de fichier
            start = str(pathlib.Path(start) / given)
        elif self.path:
            start = str(pathlib.Path(start) / pathlib.Path(self.path).name)
        elif got:                                        # pièce reçue (`open_received`) : son nom ; son format
            rp = pathlib.Path(got)                       # seulement .vdz, .vnd (sinon celui d'office, comme Ctrl+O)
            if rp.suffix.lower() not in ('.vdz', '.vnd'):
                rp, got = rp.with_suffix(self.save_default_ext()), None
            start = str(pathlib.Path(start) / rp.name)
        low = (self.path or got or '').lower()
        ext = self.save_default_ext()
        default = next((name for name, exts in pairs if ext in exts), filters[0])
        current = next((name for name, exts in pairs if low.endswith(exts)), default)
        path, chosen = QFileDialog.getSaveFileName(self, tr('Enregistrer sous'), start, ';;'.join(filters), current)
        if path:
            if not path.lower().endswith(tuple(e for _name, exts in pairs for e in exts)):
                path += dict(pairs).get(chosen, (ext,))[0]
            self._remember_dir('enregistrer', path)
            if self._may_replace_work(path) and self._write(path):
                self.path = path
                if tab is not None:
                    tab.title = ''                       # l'onglet prend le nom du fichier
                self._title()

    def _write(self, path: str) -> bool:
        """Enregistre en VDZ, ou dans un autre format — VND, DXF, SVG, PDF… — avec un compagnon .vdz si des données
        VectorDrive ne tiennent pas dans ce format (`io.companion`). Rend True si c'est fait."""
        import shutil
        from ...io import companion
        doc = self.canvas.doc
        is_vnd = companion.te_native(path)               # VND, dessin LaserType, modèle : la même archive
        bak = False
        if is_vnd:
            partial = doc.extra.get('vnd_partial') if isinstance(doc.extra, dict) else None
            src = doc.source_path
            from ..doctabs import same_file              # un partage : comparé sans question au serveur (15/12)
            if partial and src and same_file(src, path):
                QMessageBox.critical(self, tr('Enregistrement impossible'), tr(
                    "Ce VND n'a été lu qu'en partie ({0}) : l'écrire à sa place détruirait les objets non lus. "
                    "Choisissez un autre nom.").format(partial))
                return False
            # première écriture par-dessus un VND existant : copie de sécurité .vnd.bak
            from ..options import value
            backed = self.__dict__.setdefault('_vnd_backups', set())
            from ...core import netguard
            key = netguard.path_key(path) if netguard.is_remote(path) else str(pathlib.Path(path).resolve()).lower()
            bak = key not in backed and value(self.settings, 'vnd/copie_bak')   # faite dans le fil de calcul (15/12)
            backed.add(key)
        from ...io import native
        newer = doc.extra.get(native.NEWER) if isinstance(doc.extra, dict) else None
        if newer:                                        # lu en partie : jamais réécrit à sa place
            from ..doctabs import same_file
            if any(p and same_file(p, path) for p in (doc.source_path, self.path)):
                QMessageBox.critical(self, tr('Enregistrement impossible'), tr(
                    'Ce dessin vient d’une version plus récente de VectorDrive : l’écrire à sa place effacerait ce que '
                    'cette version-ci ne connaît pas. Choisissez un autre nom.'))
                return False
            del doc.extra[native.NEWER]                  # le fichier neuf, lui, est de cette version
        n_report = len(doc.report)
        self._vnd_options(doc)
        from ..options import value
        mode = value(self.settings, 'vnd/compagnon')

        stamps: dict = {}

        def write():
            # dans le fil de calcul : un gros dessin s'écrit sans figer la fenêtre (saisies bloquées) ; la copie .bak
            # et la date du fichier écrit aussi (un partage : jamais interrogé du fil de l'interface, 15/12)
            if bak and os.path.exists(path):
                try:
                    shutil.copy2(path, path + '.bak')
                except OSError:
                    pass
            registry.save_document(doc, path)
            try:
                return companion.sync(doc, path, mode=mode) if not path.lower().endswith('.vdz') else (None, [])
            finally:                                     # (le fichier, lui, est écrit, même si son .vdz ne l'est pas)
                try:
                    st = os.stat(path)
                    stamps[path] = (st.st_mtime_ns, st.st_size)
                except OSError:
                    pass
        from ..progress import Cancelled, run
        self._writing_doc = True                         # l'assistant attend pour noter une dépense (doc.extra)
        try:
            comp, why = run(self, tr('Enregistrement de {0}').format(pathlib.Path(path).name), write)
        except Cancelled:                                # l'écriture se termine quand même, en arrière-plan
            tab = self.docs[self.doc_index] if 0 <= self.doc_index < len(self.docs) else None
            self.__dict__.setdefault('_late_writes', []).append((path, stamps, tab))
            self.statusBar().showMessage(tr('Enregistrement poursuivi en arrière-plan : le dessin reste marqué '
                                            'modifié'), 8000)
            return False
        except Exception as ex:
            if path in stamps:                           # le dessin est écrit, pas son .vdz : dit, et Ctrl+S ne
                self._stamp_file(path, stamps[path])     # croira pas à un autre poste
                QMessageBox.critical(self, tr('Enregistrement incomplet'), tr(
                    '{0} est écrit, mais pas le fichier .vdz à côté, qui garde le reste du travail (outils, textes, '
                    'usinages…). Ne fermez pas le dessin : enregistrez-le de nouveau, ou ailleurs.').format(
                        pathlib.Path(path).name) + f'\n\n{ex}')
            elif not self._offer_oda(ex):                # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Enregistrement impossible'), str(ex))
            return False
        finally:
            self._writing_doc = False
            if newer and path not in stamps:              # pas écrit : toujours celui de l'autre version
                doc.extra[native.NEWER] = newer
        self.modified = False
        self._title()
        msg = tr('Enregistré : {0}').format(path)
        if comp is not None:
            msg += tr(' (+ {0} : {1})').format(comp.name, ', '.join(why))
        elif not path.lower().endswith('.vdz'):
            msg += ''.join(' — ' + w for w in why)       # un compagnon périmé, resté à côté
            from ...cam.fixture import is_plate_layer, is_program_layer
            if any(is_plate_layer(L) for L in doc.layers):   # compagnon désactivé (Options) : gardée nulle part
                msg += ' — ' + tr('plaque de reprise non enregistrée : seul un VDZ, ou le compagnon, la garde')
            if any(is_program_layer(L) for L in doc.layers):     # (de même le programme U01 posé)
                msg += ' — ' + tr('calque du programme U01 non enregistré : seul un VDZ, ou le compagnon, le garde')
            if any(not it.visible for L in doc.layers for it in L.items):
                msg += ' — ' + tr('objets masqués non enregistrés : seul un VDZ, ou le compagnon, les garde')
        for r in doc.report[n_report:][-2:]:
            msg += ' — ' + r
        if path.lower().endswith('.vdz'):                # (13/12) le .vdz garde le chemin de sa pièce 3D : dit
            from ...io import model3d, received           # quand elle est dans un dossier temporaire
            src3d = model3d.source_of(doc)
            if src3d and received.is_transient(src3d):
                msg += ' — ' + tr('la pièce 3D {0} est dans un dossier temporaire : la ranger près du dessin').format(
                    src3d)
        self.statusBar().showMessage(msg, 10000)
        self._add_recent(path)
        self._stamp_file(path, stamps.get(path))
        if 0 <= self.doc_index < len(self.docs):         # enregistré : sa copie gardée (rouverte au lancement) est
            from .. import closed_store                   # périmée, elle ne reviendra pas
            closed_store.forget(self.docs[self.doc_index].uid)
        return True

    def _may_replace_work(self, path: str) -> bool:
        """« Enregistrer sous » à la place d'un AI, d'un PDF, d'un DXF… déjà travaillé : le fichier et le .vdz qui
        garde ce travail seraient remplacés, et la boîte de Windows ne parle que du premier ; demandé, Annuler
        d'office (20/12). Pas pour le dessin de ce travail lui-même. Vrai : on écrit."""
        from ...io import companion
        from ..doctabs import same_file
        from ..progress import Cancelled, run
        if companion.te_native(path):                    # VND : sa copie .bak, et un compagnon qui le suit
            return True
        try:
            state = run(self, tr('Vérification de {0}').format(pathlib.Path(path).name), companion.worked, path)
        except Cancelled:
            return False
        if state is None or (state and same_file(path, self.path)):
            return True
        box = QMessageBox(QMessageBox.Icon.Warning, tr('Travail déjà gardé'), tr(
            '{0} garde un travail fait sur {1}. Enregistrer à cette place remplacerait ce travail et le fichier '
            '{1}.').format(companion.companion_path(path).name, pathlib.Path(path).name), parent=self)
        over = box.addButton(tr('Remplacer'), QMessageBox.ButtonRole.DestructiveRole)
        no = box.addButton(tr('Annuler'), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        box.exec()
        return box.clickedButton() is over

    # --- fichier modifié par un tiers ----------------------------------------------------------
    def _stamp_file(self, path: str | None, stamp: tuple | None = None, tab=None) -> None:
        """Retient l'empreinte du fichier (`_note_stamp`), pour la fenêtre et pour l'onglet qui vient de le lire ou de
        l'écrire (`tab`, d'office l'onglet affiché)."""
        if not path:
            return
        self._note_stamp(path, stamp)
        docs = getattr(self, 'docs', None) or []
        if tab is None and 0 <= getattr(self, 'doc_index', -1) < len(docs):
            tab = docs[self.doc_index]
        if tab is not None:
            key = os.path.normcase(os.path.abspath(path))
            got = self._file_stamps.get(key)
            if got is None:
                tab.seen.pop(key, None)
            else:
                tab.seen[key] = tuple(got)

    def _late_stamps(self) -> None:
        """Les enregistrements annulés qui se sont finis en arrière-plan : leur fichier est le nôtre (24/12). Le Ctrl+S
        d'après disait « modifié par un autre programme » ; un autre poste passé depuis est toujours vu (son empreinte
        diffère de celle-ci)."""
        late = self.__dict__.get('_late_writes') or []
        for job in list(late):
            path, stamps, tab = job
            if path not in stamps:                       # pas fini : le fichier d'avant est encore là
                continue
            late.remove(job)
            now = getattr(self, '_file_stamps', {}).get(os.path.normcase(os.path.abspath(path)))
            if now is None or stamps[path][0] >= now[0]:
                self._stamp_file(path, stamps[path], tab)

    def _tab_stamp(self, tab):
        """L'empreinte du fichier de l'onglet `tab` tel que lui l'a lu ou écrit ; à défaut, celle de la fenêtre."""
        self._late_stamps()
        key = os.path.normcase(os.path.abspath(tab.path))
        return tab.seen.get(key) or getattr(self, '_file_stamps', {}).get(key)

    def _saved_by_other_tab(self, path: str) -> bool:
        """Le fichier de l'onglet affiché a-t-il été écrit depuis par un autre onglet (24/12) ? Un même dessin ouvert
        deux fois (« copie relue du disque dans un nouvel onglet »), ou « Enregistrer sous » par-dessus un fichier
        ouvert à côté : la date retenue pour la fenêtre était celle du dernier écrit, et l'autre l'écrasait sans rien
        dire."""
        if not 0 <= self.doc_index < len(self.docs):
            return False
        key = os.path.normcase(os.path.abspath(path))
        mine, last = self.docs[self.doc_index].seen.get(key), getattr(self, '_file_stamps', {}).get(key)
        return mine is not None and last is not None and tuple(mine) != tuple(last)

    def _note_stamp(self, path: str, stamp: tuple | None = None) -> None:
        """Retient la date et la taille du fichier tel qu'on l'a lu ou écrit (`stamp` : déjà lues). Un fichier d'un
        partage (15/12) : jamais lues ici — `stamp` vient du fil de lecture (`open_path`) ou d'écriture (`_write`) ;
        sans elle, l'ancienne est oubliée : Ctrl+S dira « impossible à vérifier » plutôt qu'écrire sans vérifier."""
        stamps = self.__dict__.setdefault('_file_stamps', {})
        key = os.path.normcase(os.path.abspath(path))
        if stamp is not None:
            stamps[key] = tuple(stamp)
            return
        from ...core import netguard
        if netguard.is_remote(path):
            stamps.pop(key, None)
            return
        try:
            st = os.stat(path)
            stamps[key] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass

    def changed_on_disk(self, path: str | None) -> bool | None:
        """Le fichier a été modifié par un autre programme depuis qu'on l'a lu
        ou écrit (cas courant à l'atelier : deux postes sur le même dessin). None : on ne sait pas (partage
        injoignable, fichier illisible) — jamais pris pour « pas modifié » (15/12). Un fichier d'un partage : la
        question attend sa réponse dans `progress.run`, avec Annuler (`Cancelled`), sans délai court."""
        if not path:
            return False
        stamp = getattr(self, '_file_stamps', {}).get(os.path.normcase(os.path.abspath(path)))
        from ...core import netguard
        if stamp is None:                                # un fichier d'un partage sans date retenue : on ne sait pas
            return None if netguard.is_remote(path) else False
        from PySide6.QtWidgets import QWidget
        if netguard.is_remote(path) and isinstance(self, QWidget):
            from ..progress import run
            return run(self, tr('Vérification de {0}').format(pathlib.Path(path).name), _disk_changed, path, stamp)
        return _disk_changed(path, stamp)

    def export_dialog(self) -> None:
        """Maj+E / Exporter : la sélection ou tout le dessin, avec les
        modèles d'export (format et réglages enregistrés)."""
        from .. import export_dialog as ED
        ED.run(self)

    def vnd_partial_guard(self, path: str) -> bool:
        """Export d'un dessin dont le VND n'a été lu qu'en partie : refus
        d'écrire à sa place, avertissement ailleurs. Rend False pour arrêter."""
        from ...io import companion
        partial = self.canvas.doc.extra.get('vnd_partial') if isinstance(self.canvas.doc.extra, dict) else None
        if not companion.te_native(path) or not partial:
            return True
        src = self.canvas.doc.source_path
        if src and pathlib.Path(src).resolve() == pathlib.Path(path).resolve():
            QMessageBox.critical(self, tr('Export impossible'), tr(
                "Ce VND n'a été lu qu'en partie ({0}) : l'écrire à sa place détruirait les objets non lus. "
                "Choisissez un autre nom.").format(partial))
            return False
        return QMessageBox.question(self, tr('Exporter'), tr(
            "Ce VND n'a été lu qu'en partie ({0}) : les objets non lus ne seront pas dans le fichier "
            "exporté. Continuer ?").format(partial)) == QMessageBox.StandardButton.Yes

    def export_whole_dialog(self) -> None:
        """Ancien export : tout le dessin, choix du format dans la boîte de fichier."""
        path, _ = QFileDialog.getSaveFileName(self, tr('Exporter'), self._last_dir('exporter'),
                                              registry.filter_string(write=True))
        if not path:
            return
        self._remember_dir('exporter', path)
        suffix = pathlib.Path(path).suffix.lower()
        fmt = registry.by_extension(path)
        if fmt is not None and fmt.machine and not self._confirm_machine_export():
            return
        if not self.vnd_partial_guard(path):
            return
        said: list = []
        try:
            if fmt is not None and fmt.export is not None:  # format d'un plugin (programme machine…) : ses réglages
                fmt.export(self, path)
            elif suffix in ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif'):
                if not self._export_raster(path):
                    return
            else:
                self._vnd_options(self.canvas.doc)
                from ..progress import run
                n_report = len(self.canvas.doc.report)
                run(self, tr('Exporter : {0}').format(pathlib.Path(path).name), registry.save_document,
                    self.canvas.doc, path)
                said = self.canvas.doc.report[n_report:][-2:]    # de cette écriture ; montrées avec « Exporté »
        except Exception as ex:
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Export impossible'), str(ex))
            return
        from ...core.underlay import file_note
        note = file_note(self.canvas.doc, path)          # image retouchée à l'écran, écrite telle quelle (19/12)
        self.statusBar().showMessage(tr('Exporté : {0}').format(path) + ''.join(f' — {n}' for n in (*said, note) if n),
                                     12000 if note or said else 5000)

    def check_drawing(self) -> None:
        from ..checkdlg import CheckDialog
        if getattr(self, '_check_dlg', None) is None:
            self._check_dlg = CheckDialog(self)
        else:
            self._check_dlg.refresh()
        self._check_dlg.show()
        self._check_dlg.raise_()

    def _confirm_machine_export(self) -> bool:
        """Avant un programme machine : erreurs et objets hors plaque signalés,
        l'utilisateur choisit d'exporter quand même ou de vérifier."""
        from ...core import check as CK
        issues = [i for i in CK.check(self.canvas.doc, duplicates=False)
                  if i.severity == 'erreur' or i.code == 'hors_plaque']
        if not issues:
            return True
        box = QMessageBox(self)
        from ..fit import release
        release(box)                                     # fermée : détruite
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr('Programme machine'))
        box.setText(tr('Le dessin présente des problèmes :') + '\n\n'
                    + '\n'.join('• ' + i.text(tr) for i in issues))
        go = box.addButton(tr('Exporter quand même'), QMessageBox.ButtonRole.AcceptRole)
        see = box.addButton(tr('Vérifier'), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is see:
            self.check_drawing()
        return box.clickedButton() is go

    RASTER_LABELS = {'dpi': 'Résolution (points par pouce)', 'transparent': 'Fond transparent (PNG)',
                     'include_plate': 'Avec la plaque', 'margin': 'Marge autour du dessin (mm)',
                     'line_mm': 'Épaisseur des traits (mm, 0 = 1 pixel)', 'filled': 'Contours fermés remplis',
                     'parity': 'Coloration pair-impair, comme à l’écran',
                     'tool_widths': 'Traits à la largeur de l\'outil', 'tool_colors': 'Couleurs des outils',
                     'orientation': 'Sens des contours (vert, bleu, noir)'}

    def _export_raster(self, path: str) -> bool:
        from ...io import raster
        from ..dialogs import ParamsDialog
        s = self.settings
        spec = raster.RasterSpec(dpi=float(s.value('image/dpi', 300.0)),
                                 transparent=s.value('image/transparent', 'false') in (True, 'true'),
                                 include_plate=s.value('image/plaque', 'true') in (True, 'true'),
                                 margin=float(s.value('image/marge', 2.0)),
                                 line_mm=float(s.value('image/trait', 0.1)),
                                 filled=bool(self.canvas.show_fill) and self.canvas.fill_mode != 'pair',
                                 parity=bool(self.canvas.show_fill) and self.canvas.fill_mode == 'pair',
                                 # (le remplissage, les couleurs et le sens : comme à l'écran, Ctrl+7, 8, 9)
                                 tool_colors=bool(self.canvas.tool_colors),
                                 orientation=bool(self.canvas.show_direction))
        dlg = ParamsDialog(self, tr('Exporter une image'), spec, {k: tr(v) for k, v in self.RASTER_LABELS.items()})
        if not dlg.exec():
            return False
        spec = dlg.result_params()
        for k, v in (('dpi', spec.dpi), ('transparent', spec.transparent), ('plaque', spec.include_plate),
                     ('marge', spec.margin), ('trait', spec.line_mm), ('rempli', spec.filled)):
            s.setValue(f'image/{k}', v)
        raster.write(self.canvas.doc, path, spec)
        return True

    def export_proof(self, *, wait: bool = False) -> None:
        """BAT : épreuve PDF avec cartouche, à faire valider par le client. Sa fenêtre s'ouvre dans l'onglet du
        dessin, les autres restent libres (`mainwin.bat`) ; `wait` : attendue, comme avant le 19/12."""
        self.open_bat(self._proof_ready, wait=wait)

    def _proof_ready(self, info) -> None:
        """Le BAT validé, dans son onglet : imprimé, ou écrit en PDF."""
        from ...io import proof, quote_page
        if getattr(self, '_bat_print', False):           # « Imprimer… » dans la fenêtre du BAT
            self._bat_printed(info)
            return
        ref = quote_page.file_word(info.reference) or pathlib.Path(self.path or "dessin").stem
        default = f'BAT {ref} n{quote_page.file_word(info.bat_number)}.pdf'
        # nom libre proposé d'office : écraser un BAT déjà envoyé reste un choix
        start = proof.free_name(pathlib.Path(self._last_dir('bat')) / default)
        path, _ = QFileDialog.getSaveFileName(self, tr('BAT PDF'), str(start), tr('PDF (*.pdf)'))
        if path and self.write_proof(path, info):
            self.bat_validated()

    def _bat_printed(self, info, printer=None) -> None:
        """Le BAT validé, dans son onglet : imprimé."""
        if self.print_dialog(printer=printer, what='bat', info=info):
            self.bat_validated()

    def bat_from_mail(self, path=None, *, params: dict | None = None, exec_dialog: bool = True):
        """BAT depuis un mail… (08/12) : un .eml relu avant de créer le brouillon (`ui/mail_bat_dialog.py`)."""
        from ..mail_bat_dialog import bat_from_mail
        return bat_from_mail(self, path, params=params, exec_dialog=exec_dialog)

    def mailcraft_import(self, *, params: dict | None = None, exec_dialog: bool = True):
        """Demande depuis MailCraft… (12/12) : `ui/mailcraft_dialog.py`."""
        from ..mailcraft_dialog import import_from_mailcraft
        return import_from_mailcraft(self, params=params, exec_dialog=exec_dialog)

    def mail_reply(self, *, params: dict | None = None, exec_dialog: bool = True, target: str = ''):
        """Répondre par mail… (12/12) : .eml ou brouillon MailCraft, `ui/mailcraft_dialog.py` ; `target`
        'fenetre' : « Ouvrir dans MailCraft… » (13/12), le message ouvert dans la fenêtre de MailCraft."""
        from ..mailcraft_dialog import reply_by_mail
        return reply_by_mail(self, params=params, exec_dialog=exec_dialog, target=target)

    def _mail_dropped(self, got) -> None:
        """Un message glissé depuis Outlook ou Thunderbird sans fichier (09/12) : `ui/mail_drop.py`."""
        from ..mail_bat_dialog import bat_from_drop
        bat_from_drop(self, got)

    def mail_journal(self, *, exec_dialog: bool = True):
        """Journal des demandes traitées… (12/12) : le fichier partagé, consultable (`ui/mail_import.py`)."""
        from ..mail_import import show_journal
        return show_journal(self, self.settings, exec_dialog=exec_dialog)

    def write_proof(self, path, info, *, ask=None, show: bool = True) -> str | None:
        """Écrit le BAT ; un fichier pris (ouvert dans le lecteur PDF) ou
        qu'on ne veut pas écraser : proposé sous un autre nom (« (2) »).
        `ask(question, nouveau_nom)` → True pour accepter (essais). Le PDF est ensuite ouvert, ou son dossier, ou
        rien (F10 › BAT, demande du 15/12) ; `show` faux : rien (pièce jointe d'un mail)."""
        from ...io import proof, quote_page
        from ..progress import Cancelled, run
        self._remember_dir('bat', path)
        p = pathlib.Path(path)
        for _ in range(3):
            try:                                         # dans le fil de calcul : un gros dessin ne fige plus
                with quote_page.prepared(self):          # 16/12 : ce qu'une page 2 de plugin lit dans la fenêtre
                    got = run(self, tr('BAT : {0}').format(p.name), proof.write, self.canvas.doc, p, info,
                              items=list(self.canvas.selection))
                if getattr(info, 'quote_page', False) and isinstance(got, dict) and got.get('erreur'):
                    self.statusBar().showMessage(tr('BAT écrit sans la page du devis : {0}').format(got['erreur']),
                                                 15000)             # 08/12 : boîte noire du devis inutilisable
                    self.bat_refused()                   # 20/12 : ni ses tarifs gardés
                elif getattr(info, 'quote_page', False) and isinstance(got, dict) and not got.get('devis'):
                    self.statusBar().showMessage(tr('BAT écrit sans la page du devis (aucun devis disponible) : '
                                                    '{0}').format(p), 10000)
                elif isinstance(got, dict) and got.get('rappels'):   # 16/12 : la page 2 d'un plugin demande un regard
                    self.statusBar().showMessage(tr('BAT écrit, à vérifier : {0}').format(' '.join(got['rappels'])),
                                                 15000)
                else:
                    self.statusBar().showMessage(tr('BAT écrit : {0}').format(p), 6000)
                if show:                                 # le PDF ouvert, ou son dossier, ou rien (15/12)
                    from .. import reveal as RV
                    if RV.after_pdf(p, self.settings, getattr(info, 'after_pdf', '') or
                                    ('dossier' if getattr(info, 'open_folder', False) else '')) == 'echec':
                        self.statusBar().showMessage(tr('PDF écrit, mais pas ouvert : {0}').format(p), 10000)
                return str(p)
            except PermissionError:
                alt = proof.free_name(p.parent / (p.stem + ' (2)' + p.suffix)) if p.exists() else proof.free_name(p)
                q = tr('« {0} » ne peut pas être remplacé (ouvert dans un autre programme ?).\n\n'
                       'Enregistrer le BAT sous « {1} » ?').format(p.name, alt.name)
                ok = ask(q, alt) if ask is not None else QMessageBox.question(
                    self, tr('BAT'), q) == QMessageBox.StandardButton.Yes
                if not ok:
                    return None
                p = alt
            except Cancelled:
                return None
            except Exception as ex:                    # noqa: BLE001
                QMessageBox.critical(self, tr('BAT'), str(ex))
                return None
        return None

    def print_file(self, path: str, **kw) -> bool:
        """Imprimer un dessin sans l'ouvrir (Ouvrir › clic droit › Imprimer…) : lu dans le fil de calcul,
        imprimé à l'échelle selon F10 › Impression (aperçu d'abord)."""
        from ...io import registry
        from ..progress import Cancelled, run
        try:
            doc = run(self, tr('Lecture de {0}').format(pathlib.Path(path).name), registry.open_document, path)
        except Cancelled:
            return False
        except Exception as ex:
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Imprimer'), f'{pathlib.Path(path).name}\n\n{ex}')
            return False
        return self.print_dialog(what='dessin', doc=doc, **kw)

    #: marge d'une sélection ajustée à la feuille (mm) : confortable, toute imprimante la tient
    PRINT_FIT_MARGIN = 15.0

    def print_selection(self, mode: str | None = None, *, exec_dialog: bool = True, printer=None) -> bool:
        """Fichier › Imprimer la sélection… : les objets sélectionnés seuls, sans la plaque, centrés — à l'échelle 1:1
        (`mode` '1') ou ajustés à une feuille A4 avec des marges de 15 mm ('ajuster'). Sans `mode` : demandé, le
        dernier choix proposé. Rend vrai si imprimé."""
        from PySide6.QtWidgets import QInputDialog
        if not self.canvas.selection:
            self.statusBar().showMessage(tr('Sélectionnez d’abord ce qu’il faut imprimer'), 5000)
            return False
        if mode not in ('1', 'ajuster'):
            modes = [tr('À l’échelle 1:1 (taille réelle)'), tr('Ajustée à la feuille A4, marges de 15 mm')]
            last = 1 if str(self.settings.value('impression/selection_mode', '1') or '1') == 'ajuster' else 0
            got, ok = QInputDialog.getItem(self, tr('Imprimer la sélection'), tr('Taille sur la feuille'), modes, last,
                                           False)
            if not ok:
                return False
            mode = 'ajuster' if got == modes[1] else '1'
        self.settings.setValue('impression/selection_mode', mode)
        # la feuille tournée selon la sélection, dans les deux cas : à l'échelle 1, une sélection en largeur tient
        # sur une feuille couchée — en hauteur elle était réduite pour rien
        override = {'selection': True, 'plaque': False, 'echelle': mode, 'position': 'centre', 'orientation': 'auto',
                    'couleurs': self._print_colors()}
        if mode == 'ajuster':
            override.update(format='A4', marge=self.PRINT_FIT_MARGIN)
        return self.print_dialog(exec_dialog=exec_dialog, printer=printer, what='dessin', override=override)

    def print_choose(self, params: dict | None = None, *, exec_dialog: bool = True, printer=None) -> bool:
        """Ctrl+P, Imprimer : la fenêtre (`print_dialog.PrintDialog` : quoi, vers, feuille, échelle, marge ; les
        choix retenus), puis l'aperçu et l'imprimante, ou le fichier PDF. `params` : les réponses données d'avance
        (essais ; `fichier` : le PDF). Rend vrai si imprimé ou écrit."""
        import json
        from ..print_dialog import REAL, PrintDialog, items_for, override_for
        try:
            last = json.loads(str(self.settings.value('impression/fenetre', '') or '{}'))
        except ValueError:
            last = {}
        if not last or not isinstance(last, dict):
            last = self._print_seed()
        elif 'couleurs' not in last:                     # retenue d'avant la case (24/11) : celle de F10
            last['couleurs'] = self._print_colors()
        if params is None:
            dlg = PrintDialog(self, self.canvas.doc, self.canvas.selection, last if isinstance(last, dict) else {})
            ok = dlg.exec()
            params = dlg.values()
            dlg.deleteLater()
            if not ok:
                return False
        self.settings.setValue('impression/fenetre', json.dumps({k: v for k, v in params.items() if k != 'fichier'}))
        if params.get('quoi') == 'bat':
            return self.print_dialog(exec_dialog=exec_dialog, printer=printer, what='bat')
        items = items_for(self.canvas.doc, self.canvas.selection, params)
        if items == []:
            self.statusBar().showMessage(tr('Rien à imprimer : la sélection ou les calques choisis sont vides.'), 5000)
            return False
        override = override_for(params)
        if params.get('sortie') != 'pdf':
            return self.print_dialog(exec_dialog=exec_dialog, printer=printer, what='dessin', override=override,
                                     items=items)
        path = params.get('fichier')
        if not path:
            base = pathlib.Path(self.path).stem if getattr(self, 'path', None) else tr('dessin')
            path, _f = QFileDialog.getSaveFileName(self, tr('Imprimer en PDF'), f'{base}.pdf', 'PDF (*.pdf)')
            if not path:
                return False
        from PySide6.QtCore import QMarginsF, QSizeF
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtPrintSupport import QPrinter
        from ...io.proof import free_name
        from .. import printing
        out = pathlib.Path(path)
        taken = ''
        if out.exists():
            try:
                with open(out, 'r+b'):
                    pass
            except OSError:                              # ouvert dans le lecteur PDF : écrit à côté, sous un autre nom
                taken, out = out.name, free_name(out)    # « nom (2).pdf », « nom (3).pdf »…
        path = str(out)
        before = out.stat().st_mtime_ns if out.exists() else None
        printer = printer or QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(path))
        if params.get('format') == REAL:                 # la feuille à la taille du dessin, marges comprises
            bb, _plate = printing.extent(self.canvas.doc, override, items)
            if not bb:
                self.statusBar().showMessage(tr('Rien à imprimer : le dessin est vide.'), 5000)
                return False
            m = 2 * override['marge']
            printer.setPageOrientation(QPageLayout.Orientation.Portrait)
            printer.setPageSize(QPageSize(QSizeF(max(1.0, bb[2] - bb[0] + m), max(1.0, bb[3] - bb[1] + m)),
                                          QPageSize.Unit.Millimeter, tr('Taille réelle'),
                                          QPageSize.SizeMatchPolicy.ExactMatch))   # pas arrondie à un format voisin
            printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
        if not self.print_dialog(exec_dialog=False, printer=printer, what='dessin', override=override, items=items):
            return False
        if not out.exists() or out.stat().st_size == 0 or out.stat().st_mtime_ns == before:
            self.statusBar().showMessage(tr('PDF non écrit : {0} (dossier protégé, fichier ouvert ?)').format(path), 10000)
            return False
        msg = tr('PDF écrit : {0}').format(path)
        if taken:
            msg += ' — ' + tr('« {0} » est ouvert dans un autre programme').format(taken)
        self.statusBar().showMessage(msg, 10000)
        return True

    def _print_colors(self) -> bool:
        """En couleurs ? Le dernier choix de la fenêtre Imprimer, sinon F10 › Impression (demande du 24/11)."""
        import json
        from ..options import value
        try:
            last = json.loads(str(self.settings.value('impression/fenetre', '') or '{}'))
        except ValueError:
            last = {}
        if isinstance(last, dict) and 'couleurs' in last:
            return bool(last['couleurs'])
        return bool(value(self.settings, 'impression/couleurs'))

    def _print_seed(self) -> dict:
        """La fenêtre Imprimer, la première fois : ce que vous aviez réglé dans F10 › Impression (feuille, orientation,
        marge, plaque, échelle ; « Imprimer (Ctrl+P), la première fois »), le reste d'office."""
        from .. import printing
        from ..options import value
        o = printing.print_options(self.settings)
        seed = {k: o[k] for k in ('format', 'orientation', 'marge', 'plaque', 'couleurs')
                if self.settings.contains(f'impression/{k}')}
        if self.settings.contains('impression/echelle'):
            e = str(o.get('echelle') or '1')
            if e in ('ajuster', '1'):
                seed['echelle'] = e
            else:
                try:
                    seed['echelle'], seed['zoom'] = 'zoom', 100.0 * float(e.replace(',', '.'))
                except ValueError:
                    pass
        first = value(self.settings, 'impression/quoi')
        if first in ('dessin', 'bat'):
            seed['quoi'] = 'tout' if first == 'dessin' else 'bat'
        return seed

    def print_dialog(self, *, exec_dialog: bool = True, printer=None, what: str | None = None, info=None,
                     doc=None, override: dict | None = None, items: list | None = None) -> bool:
        """Impression : page BAT ou dessin à l'échelle, selon F10 › Impression (format, orientation,
        échelle — 1:1 A4 portrait d'office —, position, marge ; imprimante retenue). `exec_dialog`
        faux : sans la boîte d'impression (essais : `printer` écrit un PDF). `override` : réglages
        imposés pour cette fois (Imprimer la sélection) ; `items` : les objets imprimés (fenêtre Imprimer : des
        calques). Rend vrai si imprimé."""
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        from PySide6.QtWidgets import QInputDialog
        from .. import printing
        from ..options import value
        what = what or value(self.settings, 'impression/quoi')
        if what not in ('dessin', 'bat'):
            modes = [tr('Dessin à l\'échelle (F10 › Impression)'), tr('Page BAT (bon à tirer)')]
            mode, ok = QInputDialog.getItem(self, tr('Imprimer'), tr('Que faut-il imprimer ?'), modes, 0, False)
            if not ok:
                return False
            what = 'bat' if mode == modes[1] else 'dessin'
        if what == 'bat' and info is None and exec_dialog:     # sa fenêtre n'arrête rien (19/12) : suite après
            self.open_bat(lambda got: self._bat_printed(got, printer))
            return False
        if what == 'bat' and info is None:
            info = self._proof_info()
            if info is None:
                return False
        elif what != 'bat':
            info = None
        opts = printing.print_options(self.settings)
        opts.update(override or {})
        if printer is None:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            name = str(self.settings.value('impression/imprimante', '') or '')
            if name:
                printer.setPrinterName(name)
        if info is None:
            printing.setup_printer(printer, opts)
        sel = list(self.canvas.selection)

        target = doc if doc is not None else self.canvas.doc     # un fichier imprimé sans l'ouvrir
        if doc is not None:
            sel = []
        if info is None and not any(True for _ in target.iter_items(visible_only=True)):
            self.statusBar().showMessage(tr('Rien à imprimer : le dessin est vide.'), 5000)
            return False

        quote, why = None, []
        if info is not None and getattr(info, 'quote_page', False):    # 28/11 : la page du devis, calculée une fois
            from ...io import proof, quote_page
            from ..progress import Cancelled, run
            try:
                with quote_page.prepared(self):          # 16/12
                    quote = run(self, tr('Devis'), proof.quote_page_of, self.canvas.doc, info, sel, why)
            except Cancelled:
                return False
            if why:
                self.bat_refused()

        def say() -> None:                               # 16/12 : sans la page du devis, ou à vérifier : dit aussi ici
            notes = list(getattr(quote, 'rappels', None) or [])
            if why:
                self.statusBar().showMessage(tr('BAT imprimé sans la page du devis : {0}').format(' '.join(why)), 15000)
            elif notes:
                self.statusBar().showMessage(tr('BAT imprimé, à vérifier : {0}').format(' '.join(notes)), 15000)

        def paint(pr) -> None:
            if info is None:
                chosen = items if items is not None else (sel if opts['selection'] else None)
                printing.print_drawing(target, pr, opts, items=chosen or None)
            else:
                printing.print_proof(self.canvas.doc, info, pr, items=sel, quote=quote, refused=bool(why))
        if exec_dialog and value(self.settings, 'impression/apercu'):
            # aperçu avant d'imprimer : format, orientation, échelle vus ; son bouton imprime
            from PySide6.QtPrintSupport import QPrintPreviewDialog
            dlg = QPrintPreviewDialog(printer, self)
            dlg.setWindowTitle(tr('Aperçu avant impression'))
            dlg.paintRequested.connect(paint)
            dlg.resize(1000, 800)
            ok = dlg.exec() == QDialog.DialogCode.Accepted
            dlg.deleteLater()
            if not ok:
                return False
            if printer.printerName():
                self.settings.setValue('impression/imprimante', printer.printerName())
            self._after_print(info is None)
            say()
            return True
        if exec_dialog:
            dlg = QPrintDialog(printer, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return False
            if printer.printerName():
                self.settings.setValue('impression/imprimante', printer.printerName())
        try:
            paint(printer)
        except Exception as ex:
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Imprimer'), str(ex))
            return False
        self._after_print(info is None)
        say()
        return True

    def _after_print(self, drawing: bool) -> None:
        """Le message de fin d'impression. Un dessin demandé à une échelle et plus grand que la feuille est réduit
        d'office pour tenir : le message le dit, pour qu'on ne le prenne pas pour une épreuve à l'échelle."""
        from .. import printing
        k = printing.reduced() if drawing else None
        if k is None:
            self.statusBar().showMessage(tr('Envoyé à l\'imprimante.'), 4000)
            return
        self.statusBar().showMessage(
            tr('Envoyé à l\'imprimante, réduit à {0} % pour tenir sur la feuille : ce n\'est pas l\'échelle demandée '
               '(F10 › Impression : sur plusieurs feuilles pour la garder).').format(f'{100 * k:.0f}'), 15000)

    def set_brut(self, params: dict | None = None):
        """Brut de l'ensemble sélectionné (plusieurs objets : groupés en un ensemble). Rend l'ensemble, None si rien
        n'a changé. `params` : réponses données d'avance (essais)."""
        from ...core import brut as BR
        from ...core.geom import bbox_union
        sel = list(self.canvas.selection)
        bb = bbox_union(it.bbox() for it in sel)
        if not bb:
            self.statusBar().showMessage(tr('Sélectionnez l\'objet ou le groupe dont le brut est à définir.'), 5000)
            return None
        cur = BR.of(sel[0]) if len(sel) == 1 else None
        if cur is not None:
            w, h = BR.size(cur)
            dx, dy = BR.center_offset(sel[0], cur)
            start = dict(width=w, height=h, dx=dx, dy=dy, thickness=float(cur.get('thickness', 0.0)),
                         cotes=cur.get('cotes', 'les_deux'), name=cur.get('name', ''), remove=False)
        else:
            start = dict(width=bb[2] - bb[0] + 10.0, height=bb[3] - bb[1] + 10.0, dx=0.0, dy=0.0, thickness=0.0,
                         cotes='les_deux', name='', remove=False)
        if params is None:                               # d'après l'ensemble, pas d'après le dernier brut
            self.settings.setValue('cad/bat_brut', start)
        p = self._ask('bat_brut', tr('Brut de l\'ensemble'),
                      [('width', float, start['width'], tr('Largeur (mm)')),
                       ('height', float, start['height'], tr('Hauteur (mm)')),
                       ('dx', float, start['dx'], tr('Décalage X du centre (mm)')),
                       ('dy', float, start['dy'], tr('Décalage Y du centre (mm)')),
                       ('thickness', float, start['thickness'], tr('Épaisseur (mm, 0 : non écrite)')),
                       ('name', str, start['name'], tr('Nom (écrit à côté du brut)')),
                       ('cotes', str, start['cotes'], tr('Cotes sur le BAT')),
                       ('remove', bool, False, tr('Retirer le brut'))],
                      choices={'cotes': [(k, tr(v)) for k, v in BR.COTES.items()]}, params=params)
        if p is None:
            return None
        if p['remove']:
            if cur is None:
                return None
            self.push_undo(tr('Retirer le brut'))
            BR.remove(sel[0])
            self.canvas.invalidate()
            self._on_doc_changed()
            return sel[0]
        w, h = float(p['width']), float(p['height'])
        if not (w > 0 and h > 0):
            self.statusBar().showMessage(tr('Un brut a une largeur et une hauteur.'), 5000)
            return None
        self.push_undo(tr('Brut de l\'ensemble'))
        if len(sel) > 1:
            ids = {id(s) for s in sel}
            target = Group(children=sel, name=tr('Ensemble'))
            home = self.canvas.doc.home_for(sel)
            for L in self.canvas.doc.layers:
                L.items = [it for it in L.items if id(it) not in ids]
            self.canvas.doc.add(target, home)
            self.canvas.select([target])
        else:
            target = sel[0]
        BR.make(target, w, h, dx=float(p['dx']), dy=float(p['dy']), thickness=float(p['thickness']),
                cotes=str(p['cotes']), name=str(p['name']))
        if w < bb[2] - bb[0] - 1e-6 or h < bb[3] - bb[1] - 1e-6:
            self.statusBar().showMessage(tr('Attention : le brut est plus petit que l\'ensemble.'), 8000)
        self.canvas.invalidate()
        self._on_doc_changed()
        return target

    def _proof_info(self):
        """Cartouche et mise en page du BAT, réglés avec aperçu (mémorisés
        d'une fois sur l'autre) : la fenêtre est attendue. `open_bat` n'attend pas (19/12)."""
        from ..fit import release
        dlg = self._bat_window()
        if getattr(dlg, 'vd_keep', False):               # celle-ci est détruite une fois lue, comme avant
            dlg.vd_keep = False
            release(dlg)
        self._bat_print = False
        return self._bat_taken(dlg) if dlg.exec() else None

    def _bat_window(self):
        """La fenêtre du BAT du dessin et de la sélection affichés, pas encore montrée."""
        import dataclasses
        from ...io import proof
        from ..batdialog import BatDialog
        info = proof.ProofInfo()
        if str(self.settings.value('bat/version', '')) < '2':
            # v0.97 : BAT à 1:1 coté par défaut (avec agrandissement ou réduction)
            self.settings.setValue('bat/scale_mode', 'vues')
            self.settings.setValue('bat/fit_selection', False)
            self.settings.setValue('bat/version', '2')
        from ..options import BY_KEY, default_of
        from ..reveal import keep_folder_choice
        keep_folder_choice(self.settings)
        for k in proof.DOC_FIELDS + ('notes',):          # round 1160 : plus d'un client à l'autre par les réglages
            self.settings.remove(f'bat/{k}')
        kept = proof.doc_fields(self.canvas.doc)         # … mais ceux du BAT déjà édité de ce dessin
        for f in dataclasses.fields(info):
            if f.name in ('date', 'back', 'iso'):       # le dos : du dessin ou du carnet, jamais des réglages
                continue
            v = kept.get(f.name) if f.name in proof.DOC_FIELDS else self.settings.value(f'bat/{f.name}')
            if v is None and f'bat/{f.name}' in BY_KEY:      # jamais réglé : le défaut de F10 › BAT (A4 portrait…)
                v = default_of(BY_KEY[f'bat/{f.name}'])
            if v is None:
                continue
            cur = getattr(info, f.name)
            if isinstance(cur, bool):
                setattr(info, f.name, v in (True, 'true'))
            elif isinstance(cur, float):
                try:
                    setattr(info, f.name, float(v))
                except (TypeError, ValueError):
                    pass
            elif isinstance(cur, int):
                try:
                    setattr(info, f.name, int(v))
                except (TypeError, ValueError):
                    pass
            else:
                setattr(info, f.name, str(v))
        if self.canvas.doc.plate and not info.material:
            info.material = self.canvas.doc.plate.material
        if self.settings.value('bat/fill') is None:      # coloriage : comme à l'écran (Remplissage, Ctrl+9) tant
            info.fill = bool(self.canvas.show_fill)      # qu'aucun BAT n'est validé ; ensuite, le dernier choix
        info.back = proof.doc_back(self.canvas.doc)      # le dos de la gravure du dernier BAT de ce dessin
        info.iso = proof.doc_back(self.canvas.doc, proof.ISO_KEY)       # … et sa vue isométrique (20/12)
        return BatDialog(self, self.canvas.doc, info, items=list(self.canvas.selection))

    def _bat_taken(self, dlg):
        """La fenêtre `dlg` validée : réglages retenus, champs du BAT dans le dessin ; rend le `ProofInfo`."""
        import dataclasses
        from ...io import proof, quote_page
        self._bat_print = bool(getattr(dlg, 'print_requested', False))
        info = dlg.result_info()
        errors = dlg.remember_logos()                    # … et copiés dans « Logos BAT » de la bibliothèque interne
        if errors:                                       # copie impossible : dite, le BAT se fait quand même
            self.statusBar().showMessage(tr('Logo non copié dans la bibliothèque : {0}').format(' ; '.join(errors)),
                                         8000)
        if dlg.logos_copied:                             # un logo copié : la Bibliothèque le montre, après le BAT
            QTimer.singleShot(0, self, self._logos_kept)
        if getattr(dlg, 'logos_pending', None):          # logos d'un partage : copiés hors du fil de l'interface
            self._keep_logos_later(dlg.logos_pending)    # (round 1164)
        for f in dataclasses.fields(info):
            if f.name not in ('date', 'notes', 'back', 'iso', 'open_folder') + proof.DOC_FIELDS:
                self.settings.setValue(f'bat/{f.name}', getattr(info, f.name))
        followed = quote_page.follow_bat(self.canvas.doc, info)      # avant : il compare au cartouche d'avant
        if proof.keep_doc_fields(self.canvas.doc, info) or followed:     # client, référence… : dans le dessin
            self.modified = True                         # (enregistrés avec lui, le compagnon d'un VND compris)
            self._title()
        return info

    def _logos_kept(self) -> None:
        """« Logos BAT » créé ou complété : le panneau Bibliothèque le montre — le dossier affiché relu s'il est
        dans la bibliothèque interne, sinon l'arbre seul refait (la ligne du dossier affiché retrouvée)."""
        from ..symbols import is_below, library_root
        panel = self.symbols
        shown = getattr(panel, '_folder', None)
        if shown is not None and is_below(shown, library_root()):
            panel.refresh()
        else:
            panel._fill_tree()
            if shown is not None:
                panel.select_in_tree(shown)

    def _keep_logos_later(self, paths: list):
        """Les logos d'un BAT pris sur un partage, copiés dans « Logos BAT » par un fil de calcul (round 1164) : un
        partage lent ou hors d'atteinte ne gèle plus la fenêtre. À la fin, dans le fil de l'interface
        (`_logos_copied_later`) : copies retenues, erreurs dans la barre d'état, Bibliothèque actualisée. Un logo
        dont la copie est en cours n'est pas recopié en même temps. Rend le fil (None : rien à copier)."""
        import os
        import threading
        from ..batdialog import copy_logos
        from ..symbols import logo_library
        busy = getattr(self, '_logos_busy', None)        # (chemins normalisés : « Logo.PNG » est « logo.png »)
        if busy is None:
            busy = self._logos_busy = set()
        fresh: dict = {}
        for p in paths:
            fresh.setdefault(os.path.normcase(p), p)
        paths = [p for n, p in fresh.items() if n not in busy]
        if not paths:
            return None
        busy.update(os.path.normcase(p) for p in paths)
        sig = getattr(self, '_logo_sig', None)
        if sig is None:
            sig = self._logo_sig = _LogoSignals(self)
            sig.done.connect(self._logos_copied_later)
        folder = logo_library()

        def work():
            try:
                got = copy_logos(paths, folder)
            except Exception as ex:                      # noqa: BLE001 — jamais levée dans le fil : dite ensuite
                got = ({}, [str(ex)], [])
            try:
                sig.done.emit((paths, got))
            except RuntimeError:                         # fenêtre fermée entre-temps : plus rien à dire
                pass
        th = threading.Thread(target=work, daemon=True, name='vd-logos-bat')
        try:
            th.start()
        except RuntimeError as ex:                       # plus de fil possible : rien en cours, et c'est dit
            busy.difference_update(os.path.normcase(p) for p in paths)
            self.statusBar().showMessage(tr('Logo non copié dans la bibliothèque : {0}').format(
                ' ; '.join(f'{os.path.basename(p)} ({ex})' for p in paths)), 8000)
            return None
        self._logos_thread = th
        return th

    def _logos_copied_later(self, result) -> None:
        """Fin de la copie des logos d'un partage (fil de l'interface, round 1164) : copies retenues, erreurs dites,
        Bibliothèque actualisée si une copie a été faite."""
        import os
        from ..batdialog import store_logo_copies
        paths, (copies, errors, made) = result
        getattr(self, '_logos_busy', set()).difference_update(os.path.normcase(p) for p in paths)
        if copies:
            store_logo_copies(self.settings, copies)
        if errors:
            self.statusBar().showMessage(tr('Logo non copié dans la bibliothèque : {0}').format(' ; '.join(errors)),
                                         8000)
        if made:
            self._logos_kept()
