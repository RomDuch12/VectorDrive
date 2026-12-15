"""Fenêtre principale : bibliothèque de symboles.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `LibraryMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.document import Text
from ...core.geom import Affine
from ..canvas import _leaves
from ...i18n import tr


class LibraryMixin:
    """Méthodes de la fenêtre principale : bibliothèque de symboles."""

    def _toggle_symbols(self, on: bool) -> None:
        """B (TypeEdit) : la bibliothèque — panneau montré, sur la bibliothèque
        de l'atelier dépliée (ou sur le dossier où l'on en était)."""
        self.dock_symbols.setVisible(on)
        if on:
            self.dock_symbols.raise_()
            if self.symbols.tree.currentItem() is None or not self.symbols.list.count():
                self.symbols.open_library()
            self.symbols.list.setFocus()

    def toggle_library_window(self) -> bool:
        """B (TypeEdit) : la bibliothèque dans sa fenêtre, agrandie à tout
        l'écran (F11 : plein écran) ; ouverte et devant : refermée. Rend vrai
        si elle est ouverte."""
        w = getattr(self, '_library_window', None)
        if w is not None and w.isVisible() and w.isActiveWindow():
            w.close()
            return False
        w = self.library_window(show=False)
        if not w.isVisible() and not (w.windowState() & Qt.WindowState.WindowFullScreen):
            w.setWindowState(w.windowState() | Qt.WindowState.WindowMaximized)
        w.show()
        w.raise_()
        w.activateWindow()
        w.panel.list.setFocus()
        return True

    def _library_shown(self, global_pos=None) -> bool:
        """Le point écran `global_pos` est-il sur une Bibliothèque montrée (panneau ou grande fenêtre, pas réduite) ?
        Alors un déplacement de la sélection qui y arrive devient un glisser-déposer vers elle ; ailleurs (règle,
        hors de la fenêtre…) il continue comme avant."""
        from PySide6.QtWidgets import QApplication
        under = QApplication.widgetAt(global_pos) if global_pos is not None else None
        if under is None:
            return False
        panels = [self.symbols]
        w = getattr(self, '_library_window', None)
        if w is not None:
            panels.append(w.panel)
        return any(p.isVisible() and not p.window().isMinimized() and (under is p or p.isAncestorOf(under))
                   for p in panels)

    def library_window(self, show: bool = True):
        """La bibliothèque en grande fenêtre (une seule, gardée) ; elle s'ouvre
        sur le dossier du panneau."""
        from ..symbols import LibraryWindow
        w = getattr(self, '_library_window', None)
        if w is None:
            w = self._library_window = LibraryWindow(self.settings, self)
            w.panel.insertRequested.connect(lambda p: self._library_activated(p, w))
            w.panel.printRequested.connect(lambda p: self.print_file(p))
            w.panel.saveRequested.connect(self.save_as_symbol)
            w.panel.addSelectionRequested.connect(lambda f: self.add_selection_to_library(f, fallback=False))
        folder = getattr(self.symbols, '_folder', None)
        if folder is not None:
            w.panel.show_folder(folder)
        elif w.panel.list.count() == 0:
            w.panel.open_library()
        if show:
            w.show()
            w.raise_()
            w.activateWindow()
        return w

    def _view_center(self) -> tuple[float, float]:
        return self.canvas.to_doc(self._center())

    def insert_symbol(self, path: str, at: tuple[float, float] | None = None) -> None:
        """Pose un symbole (.smb) ou un dessin de la bibliothèque (DXF,
        VDZ…) : centré sur `at`, ou au centre de la vue."""
        g = self._read_symbol(path)
        if g is not None:
            self._put_symbol(g, path, at or self._view_center())

    def _read_symbol(self, path: str):
        """Le fichier de la bibliothèque en un objet (None : illisible ou annulé)."""
        from ..progress import Cancelled, run
        from ..symbols import file_as_group
        try:                                             # un gros DXF : lu dans le fil de calcul, fenêtre vivante
            return run(self, tr('Lecture de {0}').format(pathlib.Path(path).name), file_as_group, path)
        except Cancelled:
            return None
        except Exception as ex:
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Symbole illisible'), f'{pathlib.Path(path).name}\n\n{ex}')
            return None

    def place_symbol_by_click(self, path: str) -> bool:
        """Poser un dessin de la bibliothèque d'un clic : son contour suit le pointeur,
        le clic le pose (centré), Échap : rien. Rend vrai si l'outil attend le clic."""
        g = self._read_symbol(path)
        if g is None:
            return False
        from .. import tools as T
        self.canvas.tool = 'place_symbol'
        self.canvas.snap.clear_tracking()
        def put(p, angle=0.0):
            bb = g.bbox()
            c = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2) if bb else (0.0, 0.0)
            turn = Affine.translation(*c) @ Affine.rotation(angle) @ Affine.translation(-c[0], -c[1])
            turned = g.transformed(turn) if angle else g
            self._put_symbol(turned, path, (p[0] - c[0], p[1] - c[1]) if c != (0.0, 0.0) else p)
        self.canvas.tool_obj = T.PlaceGroupTool(
            self.canvas, g, put,
            tr('Cliquez où poser « {0} » — R : tourner de 90°, Échap : annuler').format(pathlib.Path(path).stem))
        self.canvas.setCursor(self.canvas.tool_obj.cursor)
        self.activateWindow()
        self.raise_()
        self.canvas.setFocus()
        return True

    def _panel_activated(self, path: str) -> None:
        """Double-clic dans le panneau Bibliothèque : le dessin se pose d'un clic (réglage
        symboles/poser_au_clic), sinon au centre de la vue."""
        if self.settings.value('symboles/poser_au_clic', 'true') in (True, 'true'):
            self.place_symbol_by_click(path)
        else:
            self.insert_symbol(path)

    def _library_activated(self, path: str, w) -> None:
        """Double-clic dans la grande fenêtre de la bibliothèque : fermée, puis le dessin
        se pose d'un clic (réglage de la fenêtre) ; sinon posé au centre de la vue."""
        if w.click_place.isChecked():
            w.close()
            self.place_symbol_by_click(path)
        else:
            self.insert_symbol(path)
            w.placed()

    def _put_symbol(self, g, path: str, at) -> None:
        x, y = at
        g = g.transformed(Affine.translation(x, y))
        self.push_undo()
        colors = g.extra.pop('tool_colors', None)
        if colors:                                       # ses couleurs gardées dans ce dessin
            self.canvas.doc.adopt_tool_colors([g], colors)
        self.canvas.doc.add(g)
        self.canvas.invalidate()
        self.canvas.select([g])
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Symbole posé : {0}').format(pathlib.Path(path).stem), 4000)
        from ..symbols import remember_recent
        remember_recent(self.settings, path)             # « Récents » de la bibliothèque
        for panel in (self.symbols, getattr(getattr(self, '_library_window', None), 'panel', None)):
            if panel is not None and getattr(panel, '_recents_shown', False):
                panel.show_recents()

    def _from_library(self, path: str) -> bool:
        """Le fichier vient-il de la bibliothèque (dans un de ses dossiers) ?"""
        from ..symbols import LIBRARY_EXT
        p = pathlib.Path(path)
        if p.suffix.lower() not in LIBRARY_EXT:
            return False
        for r in getattr(getattr(self, 'symbols', None), 'roots', []) or []:
            try:
                p.resolve().relative_to(pathlib.Path(r).resolve())
                return True
            except (ValueError, OSError):
                continue
        return False

    def _file_dropped(self, path: str, x: float, y: float) -> None:
        if pathlib.Path(path).suffix.lower() in ('.eml', '.msg'):     # un mail glissé : BAT depuis un mail (08/12)
            self.bat_from_mail(path)
            return
        if pathlib.Path(path).suffix.lower() in ('.pst', '.ost'):     # boîte d'Outlook classique (14/12) : non lue
            self.statusBar().showMessage(tr('Boîte d’Outlook (.pst, .ost) : non lue ; glisser les messages eux-mêmes '
                                            'depuis Outlook, ou les enregistrer en .msg ou .eml'), 20000)
            return
        from ..mail_import import is_mailbox
        if is_mailbox(path):                             # une boîte : la liste de ses messages (14/12), après le
            QTimer.singleShot(0, self, lambda p=path: self.mailcraft_import(params={'boite': p}))   # dépôt : la
            return                                       # fenêtre qui glisse n'attend pas sa fermeture
        if path.lower().endswith('.smb') or self._from_library(path):
            self.insert_symbol(path, (x, y))             # de la bibliothèque : posé là où on le lâche
            return
        from ..progress import Cancelled, run
        from .files import paint_entries, read_ready
        tol = self._chain_tol(path)

        def work():                                      # tout dans le fil de calcul, comme Importer (15/12)
            d = read_ready(path, tol, False)
            return d, paint_entries(d)
        try:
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

    # --- symboles ----------------------------------------------------------------
    def save_as_symbol(self) -> None:
        items = list(self.canvas.selection) or list(self.canvas.doc.iter_items(visible_only=True))
        if not items:
            QMessageBox.information(self, tr('Créer un symbole'), tr('Rien à enregistrer.'))
            return
        folder = self.symbols.current_folder()
        exts = self.symbol_formats()
        start = str(folder / f'symbole{exts[0]}') if folder else self._last_dir('symbole')
        kinds = {'.smb': tr('Symbole TypeEdit (*.smb)'), '.dxf': tr('Dessin DXF (*.dxf)'),
                 '.vdz': tr('Dessin VectorDrive (*.vdz)')}
        path, _ = QFileDialog.getSaveFileName(self, tr('Créer un symbole'), start, kinds[exts[0]])
        if not path:
            return
        if not path.lower().endswith(exts[0]):
            path += exts[0]
        try:
            written = self._write_symbol(items, path)
        except Exception as ex:
            QMessageBox.critical(self, tr('Créer un symbole'), str(ex))
            return
        self._remember_dir('symbole', path)
        self.symbols.show_folder(pathlib.Path(path).parent)
        self.statusBar().showMessage(tr('Symbole enregistré : {0}').format(', '.join(str(f) for f in written))
                                     + self._symbol_note(items, written), 8000)

    def symbol_formats(self) -> list:
        """Extensions des symboles créés (réglage `symboles/format`) : SMB, DXF, les deux, ou VDZ."""
        from ..options import value
        return {'smb': ['.smb'], 'dxf': ['.dxf'], 'smb+dxf': ['.smb', '.dxf'], 'vdz': ['.vdz']}.get(
            str(value(self.settings, 'symboles/format')), ['.smb'])

    def _write_symbol(self, items, path) -> list:
        """Le symbole écrit à `path`, son extension remplacée par celle de chaque format du réglage ; rend les
        fichiers écrits. SMB : textes TypeEdit modifiables selon le réglage, couleurs gardées ; DXF, VDZ : l'export
        de la sélection."""
        from ...io import smb
        out = []
        for ext in self.symbol_formats():
            f = pathlib.Path(path).with_suffix(ext)
            if ext == '.smb':
                smb.write(items, str(f), live_texts=self.symbol_live_texts(),
                          tools=self.canvas.doc.tool_colors(items))
            else:
                from ..export_dialog import export_items
                export_items(self, items, str(f), {'plaque': False}, selection=True)
            out.append(f)
        return out

    def _symbol_note(self, items, written) -> str:
        """La note sur les textes d'un symbole SMB écrit sans textes TypeEdit modifiables."""
        if any(f.suffix == '.smb' for f in written) and not self.symbol_live_texts() \
                and any(isinstance(lf, Text) for lf in _leaves(items)):
            return tr(' (textes enregistrés en courbes)')
        return ''

    def symbol_live_texts(self) -> bool:
        """Les symboles créés gardent-ils leurs textes en textes TypeEdit modifiables (réglage) ?"""
        from ..options import value
        return bool(value(self.settings, 'symboles/textes_vivants'))

    @staticmethod
    def _symbol_name(items) -> str:
        """Nom proposé pour un symbole : la première ligne de son premier texte, sinon « symbole »."""
        for lf in _leaves(items):
            if isinstance(lf, Text):
                line = str(getattr(lf, 'text', '') or '').strip().splitlines()
                if line and line[0].strip():
                    return line[0].strip()[:40]
        return tr('symbole')

    def add_selection_to_library(self, folder=None, name: str | None = None, *, fallback: bool = True):
        """Bibliothèque › Ajouter la sélection : la sélection du dessin enregistrée en symbole dans `folder` (le dossier
        affiché) ; seul le nom est demandé, un nom pris devient « nom (2) »… Sans dossier (favoris, récents) : la
        fenêtre Enregistrer sous. Le fichier ajouté est choisi dans la liste. Rend son chemin (None : rien).
        `fallback` : sans `folder`, le dossier visé par le panneau ancré (faux : un panneau qui n'en vise aucun)."""
        import re
        from PySide6.QtWidgets import QInputDialog
        items = list(self.canvas.selection)
        if not items:
            self.statusBar().showMessage(tr('Sélectionnez d’abord ce qu’il faut ajouter à la bibliothèque'), 6000)
            return None
        folder = pathlib.Path(folder) if folder else (self.symbols.target_folder() if fallback else None)
        if folder is None or not folder.is_dir():
            self.save_as_symbol()
            return None
        if name is None:
            name, ok = QInputDialog.getText(self, tr('Ajouter à la bibliothèque'),
                                            tr('Nom du symbole, dans « {0} » :').format(folder.name or str(folder)),
                                            text=self._symbol_name(items))
            if not ok:
                return None
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(name or '')).strip().rstrip('. ')
        if not stem:
            self.statusBar().showMessage(tr('Nom de symbole vide : rien d’ajouté'), 6000)
            return None
        exts = self.symbol_formats()
        path, k = folder / f'{stem}{exts[0]}', 2
        while any(path.with_suffix(e).exists() for e in exts):      # un nom libre dans chaque format écrit
            path, k = folder / f'{stem} ({k}){exts[0]}', k + 1
        try:
            written = self._write_symbol(items, path)
        except Exception as ex:
            QMessageBox.critical(self, tr('Ajouter à la bibliothèque'), str(ex))
            return None
        panels = [self.symbols] + [w.panel for w in [getattr(self, '_library_window', None)] if w is not None]
        for p in panels:
            if p is self.symbols or getattr(p, '_folder', None) == folder:
                p.show_folder(folder)
                p.select_file(path)
        msg = tr('Ajouté à la bibliothèque : {0}').format(', '.join(f.name for f in written))
        self.statusBar().showMessage(msg + self._symbol_note(items, written), 8000)
        return path
