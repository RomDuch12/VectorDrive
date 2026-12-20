"""Fenêtre principale : modèles, traitements par lot, paramètres et réglages exportés, options (F10).

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `SettingsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QFormLayout, QLabel, QMessageBox, QDialog

from ...io import registry
from ...i18n import tr


class SettingsMixin:
    """Méthodes de la fenêtre principale : modèles, traitements par lot, paramètres et réglages exportés, options
    (F10)."""

    # --- modèles de dessin ---------------------------------------------------------------------
    def new_from_template(self, path: str) -> bool:
        """Nouveau dessin, copie sans nom du modèle `path`."""
        from ..progress import Cancelled, run
        try:
            doc = run(self, tr('Ouverture de {0}').format(pathlib.Path(path).name), registry.open_document, path)
        except Cancelled:
            return False
        except Exception as ex:
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Modèle de dessin'), f'{pathlib.Path(path).name}\n\n{ex}')
            return False
        doc.source_path = ''
        from ...core import surface2d
        from ...io import model3d
        doc.extra.pop(model3d.SOURCE_KEY, None)          # modèle de 0.527.2-0.527.3 : sans sa pièce 3D
        for L in doc.layers:                             # ni ses surfaces posées
            L.extra = {k: v for k, v in L.extra.items() if k != surface2d.KEY}
        from ...io.doc_templates import without_quote    # 16/12 : jamais le devis d'un autre dessin
        without_quote(doc)
        self._open_in_tab(doc, None)                     # nouvel onglet
        self._cam_document_changed()
        self.canvas.fit()
        self.statusBar().showMessage(tr('Nouveau dessin d\'après le modèle {0}').format(pathlib.Path(path).stem), 6000)
        return True

    def new_from_template_dialog(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        from ...io import doc_templates as DT
        tpls = DT.templates()
        if not tpls:
            QMessageBox.information(self, tr('Modèle de dessin'),
                                    tr('Aucun modèle : « Enregistrer comme modèle… » en crée un à partir du dessin.'))
            return
        labels = {(n if origin == 'utilisateur' else f'{n}  ({tr(origin)})'): path
                  for n, (origin, path) in sorted(tpls.items())}
        name, ok = QInputDialog.getItem(self, tr('Nouveau d\'après un modèle'), tr('Modèle'), list(labels), 0, False)
        if ok and name:
            self.new_from_template(labels[name])

    def save_as_template(self, name: str) -> pathlib.Path:
        from ...io import doc_templates as DT
        return DT.save(self.canvas.doc, name)

    def save_as_template_dialog(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, tr('Enregistrer comme modèle'), tr('Nom du modèle'))
        if ok and name.strip():
            f = self.save_as_template(name.strip())
            self.statusBar().showMessage(tr('Modèle enregistré : {0}').format(f.name), 6000)

    # --- réglages d'un poste à l'autre ---------------------------------------------------------------
    #: réglages propres au poste, jamais exportés ni importés
    LOCAL_KEYS = ('fichiers/recents', 'fichiers/onglets_fermes', 'fichiers/a_rouvrir', 'fichiers/dossier_',
                  'session/', 'fenetre/', 'mise_en_page/',
                  'devis/boite_noire')          # 08/12 : boîte noire du devis (emplacement, clé) : jamais importée

    def batch_dialog(self, exec_dialog: bool = True):
        from ..batch_dialog import BatchDialog
        dlg = BatchDialog(self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def batch_add(self, paths) -> 'QDialog':
        """Traitement par lots ouvert (ou repris) avec ces fichiers ou dossiers :
        clic droit de l'explorateur « Traitement par lots… », plusieurs
        fichiers à la suite dans la même fenêtre."""
        from ..batch_dialog import BatchDialog
        dlg = getattr(self, '_batch_dlg', None)
        try:
            alive = dlg is not None and dlg.isVisible()
        except RuntimeError:                              # fenêtre déjà détruite
            alive = False
        if not alive:
            dlg = BatchDialog(self)
            self._batch_dlg = dlg
            dlg.show()
        dlg.add_paths([str(p) for p in paths])
        dlg.raise_()
        dlg.activateWindow()
        if self.isMinimized():
            self.showNormal()
        return dlg

    # --- paramètres : réglages + outils + modèles + thèmes (.vdparam) ----------------------
    def export_params(self, path: str, cats=None) -> dict:
        from ...io import params
        return params.export(path, self.settings, cats, local_keys=self.LOCAL_KEYS, window=self)

    def import_params(self, path: str, cats=None, backup_dir=None) -> tuple[dict, object]:
        """Reprend les paramètres choisis ; ce qui est remplacé part d'abord dans
        un dossier de sauvegarde (rendu avec le compte de chaque catégorie)."""
        from ...io import params
        counts, backup = params.import_(path, self.settings, cats, local_keys=self.LOCAL_KEYS,
                                        backup_dir=backup_dir, window=self)
        if counts.get('reglages'):
            self._apply_imported_settings()
        if counts.get('outils') or counts.get('modeles_fao'):
            try:
                self.cam_panel.refresh()
            except Exception:                            # noqa: BLE001 - panneau FAO absent
                pass
        if counts.get('polices'):                        # polices ajoutées : l'inventaire refait
            try:
                from ...core import fonts
                fonts.refresh()
            except Exception:                            # noqa: BLE001
                pass
        return counts, backup

    def _params_choice(self, title: str, available: dict, intro: str, labels: dict | None = None,
                       exec_dialog: bool = True):
        """Les catégories à exporter ou à importer, cochées d'office quand elles portent quelque chose (celles des
        plugins comprises ; `labels` : celles d'un fichier, dont le plugin peut manquer ici). `exec_dialog` faux
        (essais) : la fenêtre et ses cases, sans l'ouvrir."""
        from PySide6.QtWidgets import QCheckBox
        from ...io import params
        from ..dialogs import _buttons
        dlg = QDialog(self)
        from ..fit import release
        release(dlg)                                     # fermée : détruite, pas gardée
        dlg.setWindowTitle(title)
        form = QFormLayout(dlg)
        form.addRow(QLabel(intro))
        boxes = {}
        for key, label in params.categories(labels):
            if key not in available:
                continue
            n = available[key]
            cb = QCheckBox(f'{tr(label)} ({n})' if n is not None else tr(label))
            cb.setChecked(bool(n) or n is None)
            cb.setEnabled(n != 0)
            form.addRow(cb)
            boxes[key] = cb
        _buttons(dlg, form)
        if not exec_dialog:
            return dlg, boxes
        if not dlg.exec():
            return None
        return [k for k, cb in boxes.items() if cb.isChecked()]

    def export_params_dialog(self) -> None:
        from ...io import params
        cats = self._params_choice(tr('Exporter les paramètres'),
                                   params.available(self.settings, self.LOCAL_KEYS, window=self),
                                   tr('À mettre dans le fichier :'))
        if not cats:
            return
        start = str(pathlib.Path(self._last_dir('parametres')) / ('VectorDrive_parametres' + params.EXT))
        path, _ = QFileDialog.getSaveFileName(self, tr('Exporter les paramètres'), start,
                                              tr('Paramètres VectorDrive (*.vdparam)'))
        if not path:
            return
        self._remember_dir('parametres', path)
        try:
            counts = self.export_params(path, cats)
        except OSError as ex:
            QMessageBox.warning(self, tr('Exporter les paramètres'), str(ex))
            return
        self.statusBar().showMessage(tr('Paramètres exportés : {0}').format(params.summary(counts)), 8000)
        if params.last_errors:                           # fichiers laissés, plugin en erreur : dit
            QMessageBox.warning(self, tr('Exporter les paramètres'), tr('Paramètres exportés : {0}').format(
                params.summary(counts)) + '\n\n' + tr('Non emportés : {0}').format(' ; '.join(params.last_errors[:8])))

    def import_params_dialog(self) -> dict | None:
        from ...io import params
        path, _ = QFileDialog.getOpenFileName(self, tr('Importer des paramètres'), self._last_dir('parametres'),
                                              tr('Paramètres VectorDrive (*.vdparam *.ini)'))
        if not path:
            return
        self._remember_dir('parametres', path)
        try:
            found = params.contents(path)
            labels = params.file_labels(path)
        except (OSError, ValueError) as ex:
            QMessageBox.warning(self, tr('Importer des paramètres'), str(ex))
            return
        cats = self._params_choice(tr('Importer des paramètres'), found,
                                   tr('À reprendre (les outils sont ajoutés à « Mes outils », sans doublon ; '
                                      'ce qui est remplacé est d\'abord sauvegardé) :'), labels)
        if not cats:
            return
        try:
            counts, backup = self.import_params(path, cats)
        except (OSError, ValueError) as ex:
            QMessageBox.warning(self, tr('Importer des paramètres'), str(ex))
            return
        msg = tr('Paramètres importés : {0}').format(params.summary(counts))
        if params.last_errors:
            msg += '\n\n' + tr('Non repris : {0}').format(' ; '.join(params.last_errors[:8]))
        if backup:
            msg += '\n\n' + tr('Sauvegarde de ce qui a été remplacé : {0}').format(backup)
        QMessageBox.information(self, tr('Importer des paramètres'), msg)
        return counts                                   # (F10 : des réglages repris, la fenêtre des options se ferme)

    def export_settings(self, path: str) -> int:
        from PySide6.QtCore import QSettings
        from ...io import params
        out = QSettings(str(path), QSettings.Format.IniFormat)
        out.clear()
        n = 0
        for k in self.settings.allKeys():
            if not params.local_key(k, self.LOCAL_KEYS):      # comparée comme Qt (08/12)
                out.setValue(k, self.settings.value(k))
                n += 1
        out.sync()
        return n

    def import_settings(self, path: str) -> int:
        """Reprend les réglages d'un fichier exporté et les applique."""
        from PySide6.QtCore import QSettings
        from ...io import params
        src = QSettings(str(path), QSettings.Format.IniFormat)
        n = 0
        kept = params.local_snapshot(self.settings)       # 08/12 : la boîte noire du poste rétablie à l'identique
        try:
            for k in src.allKeys():
                if not params.local_key(k, self.LOCAL_KEYS):  # comparée comme Qt (08/12)
                    self.settings.setValue(k, src.value(k))
                    n += 1
        finally:
            params.local_restore(self.settings, kept)
        self._apply_imported_settings()
        return n

    def _apply_imported_settings(self) -> None:
        """Réglages relus : options, raccourcis, ruban personnel, thème."""
        self.apply_options()
        self._apply_shortcuts()
        self._build_custom_tab()
        from ..themes import DEFAULT_KEY
        self.set_theme(str(self.settings.value('vue/theme', DEFAULT_KEY) or DEFAULT_KEY))

    def export_settings_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr('Exporter les réglages'), 'VectorDrive_reglages.ini',
                                              tr('Réglages (*.ini)'))
        if path:
            n = self.export_settings(path)
            self.statusBar().showMessage(tr('{0} réglage(s) exporté(s)').format(n), 6000)

    def import_settings_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('Importer des réglages'), '', tr('Réglages (*.ini)'))
        if path:
            n = self.import_settings(path)
            self.statusBar().showMessage(tr('{0} réglage(s) importé(s)').format(n), 6000)

    def apply_options(self) -> None:
        from ...core import fonts
        from ..options import value as option
        st = self.settings
        from ...core import netguard
        for d in str(st.value('polices/dossiers', '') or '').split(';'):
            # un partage : ajouté sans le regarder (démarrage sans attente réseau, 15/12) ; l'inventaire des polices
            # l'interroge dans un fil à part et le reprend quand il répond (`fonts._remote_stamps`)
            if d.strip() and (netguard.is_remote(d.strip()) or pathlib.Path(d.strip()).is_dir()):
                fonts.add_font_dir(d.strip())
        from ...io import colors as io_colors
        io_colors.KEEP = bool(option(st, 'import/couleurs'))    # couleurs des DXF, SVG… en outils
        from ...io import pdf_stroke as io_pdf_stroke
        if str(st.value('import/traits_demander', '') or '') != '1':   # 19/12 : « Demander » d'office ; OK dans F10
            if str(st.value('import/traits', '') or '') == 'filaire':  # écrivait l'ancien défaut sans qu'on l'ait
                st.remove('import/traits')                             # choisi : oublié, une fois
            st.setValue('import/traits_demander', '1')
        traits = str(option(st, 'import/traits') or '')    # traits des PDF et AI (17/12) ; « demander » : le filaire là
        io_pdf_stroke.MODE = traits if traits in io_pdf_stroke.MODES else 'filaire'    # où personne n'est à l'écran
        io_colors.DXF_BLACK_TRUE = bool(option(st, 'export/dxf_noir'))   # le noir d'un DXF aussi en couleur vraie
        io_colors.DXF_ARCS = option(st, 'export/dxf_courbes') == 'arcs'  # les courbes d'un DXF en arcs raccordés
        from ...io import smb as io_smb
        io_smb.KEEP_COLORS = bool(option(st, 'symboles/couleurs'))
        io_smb.LIVE_TEXTS = bool(option(st, 'symboles/textes_vivants'))   # l'export en SMB aussi
        from .. import symbols as ui_symbols
        ui_symbols.SHOW_HIDDEN = bool(option(st, 'navigateur/caches'))
        prog = getattr(self, 'program_panel', None)      # F10 : le texte du programme dans sa colonne ou non
        if prog is not None and getattr(self, 'dock_program_text', None) is not None:
            prog.place_viewer()
        dock = getattr(self, 'dock_assistant', None)     # F10 › Assistant : son panneau, s'il est fait
        panel = dock.widget() if dock is not None else None
        if hasattr(panel, 'apply_settings'):
            panel.apply_settings()
        self.canvas.nudge_mm = option(st, 'options/deplacement')
        if 'cam3d_faces2d_each' in getattr(self, 'A', {}):     # F10 › Général : « Un calque par face » suit
            self._check_quietly('cam3d_faces2d_each', bool(option(st, 'vue3d/faces2d_par_face')))
        self.canvas.step_gap_mm = option(st, 'options/ecart_pas')
        if self.canvas.fill_mode != option(st, 'vue/remplissage_mode'):     # Ctrl+9 : densité ou pair-impair
            self.canvas.fill_mode = option(st, 'vue/remplissage_mode')
            self.canvas.update()
        self.canvas.band_touch = option(st, 'dessin/rectangle_selection') != 'inclus'    # touche E pendant le geste
        self.canvas.keep_off_points = option(st, 'dessin/garder_hors_courbe')    # Suppr d'un point en courbe
        if str(st.value('options/delai_deplacement_929', '') or '') != '1':   # l'ancien défaut (600 ms) : 250 ms, une fois
            if str(st.value('options/delai_deplacement', '') or '').strip() == '600':
                st.setValue('options/delai_deplacement', 250)
            st.setValue('options/delai_deplacement_929', '1')
        self.canvas.move_delay_ms = int(option(st, 'options/delai_deplacement'))
        if self.canvas.highlight_px != int(option(st, 'options/surbrillance')):
            self.canvas.highlight_px = int(option(st, 'options/surbrillance'))
            self.canvas.update()
        self.canvas.snap.grid_step = option(st, 'options/grille')
        self.canvas.snap_px = int(option(st, 'options/tolerance'))
        self._apply_snap_marks()                         # repérage (F11) : marqueurs à la main ou automatiques
        self.canvas.dim_text = option(st, 'options/cote_texte')
        self.undo_limit = int(option(st, 'options/annulations'))
        self.zoom_step = option(st, 'vue/zoom_pas')
        self.canvas.handle_px = option(st, 'vue/poignees')
        arrows = bool(option(st, 'vue/fleches_sens'))    # F10 › Affichage : flèches de sens (pas Ctrl+7)
        if self.canvas.show_arrows != arrows:
            self.canvas.show_arrows = arrows
            self.canvas.update()
        below = bool(option(st, 'vue/images_dessous'))   # F10 › Affichage : images sous les contours
        from ...core import underlay
        underlay.use_rule(below)                         # les images exportées, le PDF et le BAT le suivent aussi
        ink = str(st.value('vue/image_couleur', '') or '') or self.canvas.IMAGE_INK
        if (self.canvas.images_under, self.canvas.image_ink) != (below, ink):
            self.canvas.images_under, self.canvas.image_ink = below, ink
            self.canvas.update()
        self.RECENT_MAX = option(st, 'fichiers/max_recents')
        self.dims.keep.setChecked(option(st, 'options/proportions'))
        dec = option(st, 'options/decimales')
        for sb in self.dims.fields.values():
            sb.setDecimals(dec)
        if getattr(self, '_snap_started', False):      # F10 › OK (pas le lancement)
            self._snap_keep()
            if getattr(self, '_snap_window', None) is not None:
                self._snap_window.sync()
        if not getattr(self, '_snap_started', False):  # au lancement seulement : F10 › OK ne le rallume pas
            self._snap_started = True
            if str(st.value('options/accrochage_986', '') or '') != '1':   # actif d'office : une fois, même laissé éteint
                st.setValue('options/accrochage', True)
                st.setValue('options/accrochage_986', '1')
            if str(st.value('vnd/textes_vivants_988', '') or '') != '1':   # textes modifiables dans TypeEdit : une fois
                st.setValue('vnd/textes_vivants', True)
                st.setValue('vnd/textes_vivants_988', '1')
            if str(st.value('symboles/textes_vivants_1000', '') or '') != '1':   # … ceux des symboles aussi
                st.setValue('symboles/textes_vivants', True)
                st.setValue('symboles/textes_vivants_1000', '1')
            if option(st, 'options/accrochage') and not self.A['snap'].isChecked():
                self.A['snap'].setChecked(True)
            self._snap_restore()                         # … puis l'état laissé à la fermeture (demande du 24/11)
        tabs = bool(option(st, 'vue/onglets_calques'))     # F10 › Affichage : ouverts ou fermés tout de suite
        if self.A['layer_tabs'].isChecked() != tabs:
            self.A['layer_tabs'].setChecked(tabs)
        from ...cam import toollib
        toollib.CHOSEN_PATH = option(st, 'fao/bibliotheque')
        from ...core import workers
        from .. import progress as _progress
        workers.set_count(option(st, 'perf/fils'))         # fils de calcul (0 : cœurs − 1)
        workers.set_processes(option(st, 'perf/processus'))  # processus des longs travaux (0 : automatique)
        _progress.LOW_PRIORITY = bool(option(st, 'perf/priorite_basse'))
        from .. import freeze_probe
        freeze_probe.apply(bool(option(st, 'perf/sonde_gels')))     # la sonde des gels (15/12)
        from ..symbols import _PREVIEWS
        _PREVIEWS.set_budget(option(st, 'perf/cache_vignettes'))     # mémoire des vignettes (Mo)
        from ...cam import simulate as _sim
        _sim.SIM_CACHE_BYTES = int(option(st, 'perf/cache_simulations')) * 1024 * 1024
        while _sim._SIM_CACHE and sum(x.H.nbytes for x in _sim._SIM_CACHE.values()) > _sim.SIM_CACHE_BYTES:
            _sim._SIM_CACHE.pop(next(iter(_sim._SIM_CACHE)))
        cp = getattr(self, 'cam_panel', None)
        if cp is not None:                               # post-processeur choisi dans les Options
            cp._fill_posts()
            cp.set_post(option(st, 'fao/post'))
            cp.refresh()
        self.apply_cam_opacity()
        self._snap_status()
        self._apply_ribbon_options()
        from ..mail_watch import sync as mail_watch_sync
        mail_watch_sync(self)                            # F10 › BAT : .eml téléchargés proposés (09/12), éteint
        if (getattr(self, '_agent_server', None) is not None
                or self.settings.value('agent/serveur', False) in (True, 'true', 1, '1')):
            self.agent_sync()                            # le serveur MCP local, s'il est demandé (rien d'importé sinon)

    def apply_cam_opacity(self) -> float:
        """Panneaux FAO détachés : opacité des Options (le plein écran
        translucide garde la sienne) ; rend l'opacité appliquée."""
        from ..options import value
        v = max(0.4, min(1.0, value(self.settings, 'fao/opacite') / 100.0))
        ovs = getattr(self, 'overlays', {}) or {}
        for d in (getattr(self, 'dock_cam', None), getattr(self, 'dock_paths', None)):
            if d is None or any(o.dock is d and o.active for o in ovs.values()):
                continue
            d.setWindowOpacity(v if d.isFloating() else 1.0)
        return v

    def options_dialog(self, exec_dialog: bool = True, page: str | None = None):
        """F10 ; `page` : onglet ouvert (bouton de l'onglet Options du ruban)."""
        from ..options import OptionsDialog, value
        dlg = OptionsDialog(self.settings, self, page=page)
        if not exec_dialog:
            return dlg
        from ..options import APPEARANCE
        before = {k: value(self.settings, k) for k in APPEARANCE}
        gpu_before = value(self.settings, 'affichage/gpu')
        if dlg.exec():
            self.apply_options()
            if value(self.settings, 'affichage/gpu') != gpu_before:
                self.apply_gpu(value(self.settings, 'affichage/gpu'))
            if {k: value(self.settings, k) for k in APPEARANCE} != before:
                self.set_theme(value(self.settings, 'vue/theme'))
            self.canvas.update()
        return dlg

    def freeze_journal_dialog(self, exec_dialog: bool = True):
        """F10 › Performances › « Journal des gels… » : les gels notés par la sonde (`ui/freeze_probe`)."""
        from .. import freeze_probe
        dlg = freeze_probe.journal_dialog(self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def apply_gpu(self, choice: str) -> bool:
        """Carte graphique de la vue 3D (gpu) posée dans le réglage Graphismes
        de Windows ; effet au prochain démarrage."""
        from ... import gpu
        try:
            gpu.apply(choice)
        except OSError as ex:
            QMessageBox.warning(self, tr('Carte graphique de la vue 3D'), str(ex))
            return False
        self.statusBar().showMessage(tr('Carte graphique de la vue 3D : choix pris en compte au prochain démarrage.'),
                                     8000)
        return True

    def _startup_view(self) -> None:
        """État d'affichage au démarrage (options F10)."""
        from ..options import value
        st = self.settings
        for key, act in (('vue/grille_visible', 'grid'), ('vue/sens', 'direction'), ('vue/remplissage', 'fill')):
            if value(st, key) and not self.A[act].isChecked():
                self.A[act].setChecked(True)
        self.A['origin_visible'].setChecked(st.value('vue/origine', True) not in (False, 'false'))
        self._typeart_sync()
        if value(st, 'options/ouvrir_dernier'):
            recent = [p for p in self._recent() if pathlib.Path(p).exists()]
            if recent:
                QTimer.singleShot(0, lambda: self.session_dir is None and self.tab_of(recent[0]) < 0
                                  and self.open_path(recent[0]))     # (déjà rouvert, onglet gardé : rien de plus)
