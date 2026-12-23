"""Fenêtre principale : 3D : panneau 3D, pièce STEP, FAO 3D, passage 2D / 3D.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `Mode3dMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox

from ..canvas import _leaves, item_path
from ..icons import icon
from ...i18n import tr


class Mode3dMixin:
    """Méthodes de la fenêtre principale : 3D : panneau 3D, pièce STEP, FAO 3D, passage 2D / 3D."""

    # --- plan de travail 2D / 3D ------------------------------------------------------
    def _ensure_panel3d(self):
        if self.panel3d is None:
            from ..view3d import Panel3D
            self._restore_light()
            self.panel3d = Panel3D(self)
            self.stage.addWidget(self.panel3d)
            self.view3d_tab.adopt(self.panel3d)          # l'onglet « Vue 3D », les deux listes en colonne (20/12)
        return self.panel3d

    def _cam3d(self, what: str, *args):
        """Commande du ruban « FAO 3D » : la vue 3D montrée, puis la commande
        de son panneau ; rend son résultat."""
        self.set_view_mode('3d')
        self.panel3d.show_part()
        return getattr(self.panel3d, what)(*args)

    def _measure3d(self, on: bool):
        """Commande « Mesurer une distance (3D) » : la vue 3D montrée, puis son mode de mesure ; décochée : le
        mode quitté. Rend le mode ou None."""
        if on:
            self.set_view_mode('3d')
        return self.panel3d.measure_distance(on) if self.panel3d is not None else None

    def _origin3d(self, on: bool) -> None:
        """Commande « Origine (3D) » : l'origine du programme montrée (la vue 3D aussi) ou masquée dans la vue 3D —
        son élément « Origine »."""
        if on:
            self.set_view_mode('3d')
        if self.panel3d is not None:
            self.panel3d.set_element('origine', on)

    def _faces2d(self, by_plane: bool | None = None) -> list:
        """Ruban CAO 3D : faces choisies → calques 2D (`ui.face2d_cmd`), la vue 3D gardée ; rend les calques. Un par
        plan commun, ou un par face (`by_plane` faux ; None : le réglage, « Un calque par face »)."""
        from ..face2d_cmd import faces_to_layers
        if by_plane is None:
            by_plane = not self._faces2d_by_face()
        self.set_view_mode('3d')
        return faces_to_layers(self, by_plane=by_plane)

    def _ops3d(self, what: str, *args):
        """Commande du groupe « Usinages » du ruban FAO 3D : la vue 3D
        montrée, puis la commande de sa liste des usinages ; rend son résultat."""
        self.set_view_mode('3d')
        return self.panel3d.ops_command(what, *args)

    def _cam3d_menu(self, m, fill: str) -> None:
        """Menu du ruban FAO 3D (zone d'un usinage, corps) rempli à son
        ouverture d'après la vue 3D montrée et à jour, jamais d'après celle
        d'un autre dessin."""
        self.set_view_mode('3d')
        self.panel3d.show_part()
        getattr(self.panel3d, fill)(m)

    def _popup_action_menu(self, key: str) -> None:
        """Action à menu lancée hors de son bouton (Chercher une commande) :
        son menu au curseur."""
        from PySide6.QtGui import QCursor
        self.A[key].menu().popup(QCursor.pos())

    def _stepgen_actions(self, a) -> None:
        """Actions du ruban « Design STEP » : générateurs de pièces STEP, dépôt STEP."""
        a('stepgen', tr('Générer une pièce STEP'), lambda: self.stepgen_dialog(), None, 'view_3d',
          tip=tr('Vis, écrous, rondelles, goupilles, roulements, clavettes, roues dentées, barres, plaques percées, '
                 'éléments de moule : une pièce STEP en vraies faces, d\'après les normes'))
        for key, label, ico, cat, tip in (
                ('visserie', tr('Visserie'), 'holes', 'Visserie',
                 tr('Vis CHC, H, FHC, BHC, STHC, écrous, rondelles, goupilles (normes ISO)')),
                ('transmission', tr('Transmission'), 'star', 'Transmission',
                 tr('Roulements rigides à billes, clavettes, roues dentées droites')),
                ('brut', tr('Brut et profilés'), 'rect', 'Brut',
                 tr('Barres, tubes, profilés, plaques percées, entretoises, bagues')),
                ('moule', tr('Éléments de moule'), 'cut_pattern', 'Moule',
                 tr('Éjecteurs, colonnes et douilles de guidage, bagues de centrage')),
                ('bridage', tr('Bridage'), 'punch', 'Bridage',
                 tr('Brides de serrage, cales étagées, mors doux, goujons, écrous pour rainure en T'))):
            a(f'stepgen_{key}', label, lambda _=False, c=cat: self.stepgen_dialog(c), None, ico, tip=tip)
        a('stepgen_edit', tr('Modifier la pièce générée…'), lambda: self.stepgen_edit(), None, 'tools',
          tip=tr('La pièce du dessin choisie, ajoutée par les générateurs, rouverte avec ses valeurs : la '
                 'modifier puis la remplacer à sa place'))
        a('stepgen_drawing', tr('Pièce du dessin…'), lambda: self.stepgen_drawing(), None, 'plate',
          tip=tr('Les formes fermées choisies dans le dessin (et les textes) en pièce STEP à vraies faces : '
                 'épaisseur, contours intérieurs en trous débouchants ou en poches ; une pièce par bord'))
        a('stepgen_turned', tr('Pièce tournée du dessin…'), lambda: self.stepgen_drawing(shape='tournee'), None,
          'rotate', tip=tr('Un demi-profil fermé choisi dans le dessin, tourné autour du trait droit choisi avec lui '
                           '(sinon de son bord gauche) : pièce STEP de révolution à vraies faces'))
        a('step_similar', tr('Faces semblables'), lambda: self.step_similar(), None, 'select_same_shape',
          tip=tr('Dans la vue 3D, toutes les faces comme celles choisies : trous de même diamètre, faces '
                 'coplanaires, fraisures ou congés identiques'))
        a('step_parallel', tr('Faces parallèles'), lambda: self.step_parallel(), None, 'direction',
          tip=tr('Un plan : tous les plans de même normale, à toute cote (les fonds tournés vers l\'outil) ; un '
                 'cylindre : tous ceux d\'axe parallèle (les trous percés dans ce sens)'))
        a('step_coaxial', tr('Faces coaxiales'), lambda: self.step_coaxial(), None, 'snap_center',
          tip=tr('Un cylindre, un cône ou une sphère : toutes les faces du même axe et les fonds plats entre elles '
                 '(un trou entier : passage, lamage, fraisure, fond ; un arbre entier)'))
        a('step_tangent', tr('Faces tangentes'), lambda: self.step_tangent(), None, 'blend',
          tip=tr('De proche en proche, les faces qui suivent celles choisies sans arête vive : un bord arrondi '
                 '(côtés et congés des coins), une chaîne de congés'))
        a('step_body_faces', tr('Faces du corps'), lambda: self.step_body_faces(), None, 'group',
          tip=tr('Toutes les faces des corps des faces choisies (une partie d\'un moule)'))
        a('step_invert', tr('Inverser dans le corps'), lambda: self.step_invert(), None, 'invert',
          tip=tr('Les faces des corps choisis qui ne sont pas choisies : le reste d\'une pièce (tout sauf les '
                 'fonds déjà usinés, sauf un trou)'))
        a('step_measure', tr('Mesurer la sélection'), lambda: self.step_measure(), None, 'measure',
          tip=tr('Les faces choisies dans la vue 3D décrites (diamètre, axe, normale, aire) ; pour deux faces, '
                 'leur distance ou leur angle'))
        a('step_bodies', tr('Corps d\'un STEP…'), lambda: self.step_bodies(), None, 'explode',
          tip=tr('Les corps d\'un fichier STEP (la pièce 3D du dessin, sinon un fichier à choisir) : extraire, '
                 'un fichier par corps (un moule en trois parties : trois STEP), déplacer ; géométrie exacte'))
        a('step_combine', tr('Réunir des STEP…'), lambda: self.step_combine(), None, 'combine',
          tip=tr('Plusieurs fichiers STEP réunis en une seule pièce, chaque corps à sa place'))
        a('step_pattern', tr('Répéter des corps…'), lambda: self.step_pattern(), None, 'duplicate',
          tip=tr('Les corps d\'un STEP (la pièce 3D du dessin, le corps choisi seul) copiés en ligne au pas '
                 'donné, ou en rond autour de la verticale, dans un nouveau STEP ; géométrie exacte'))
        a('step_screw', tr('Vis dans ce trou…'), lambda: self.step_screw(), None, 'holes',
          tip=tr('La paroi d\'un trou choisie dans la vue 3D d\'une pièce STEP : le trou reconnu (passage, lamé, '
                 'fraisé, taraudé), la vis normalisée proposée et posée, enregistrée seule ou avec la pièce'))
        a('step_part_hole', tr('Pièce dans ce trou…'), lambda: self.step_part_hole(), None, 'punch',
          tip=tr('La paroi d\'un alésage choisie dans la vue 3D d\'une pièce STEP : goupille, roulement, bague, '
                 'douille, colonne, éjecteur ou bague de centrage proposé à son diamètre et posé, enregistré seul ou '
                 'avec la pièce'))
        a('step_depot', tr('Parcourir le dépôt'), lambda: self.step_depot(), None, 'open',
          tip=tr('Le dépôt STEP dans le navigateur à vignettes : ouvrir une pièce ou la poser dans le dessin'))
        a('step_depot_folder', tr('Dossier du dépôt…'), lambda: self.step_depot_folder(), None, 'options',
          tip=tr('Choisir le dossier où les pièces STEP sont enregistrées et rangées'))

    def stepgen_dialog(self, category: str | None = None, exec_dialog: bool = True):
        """Fenêtre des générateurs STEP (ui.stepgen_dialog) ; rend la fenêtre sans l'ouvrir si
        `exec_dialog` est faux."""
        from ..stepgen_dialog import StepGenDialog
        dlg = StepGenDialog(self, category)
        if not exec_dialog:
            return dlg
        dlg.exec()
        dlg.deleteLater()
        return None

    def stepgen_drawing(self, exec_dialog: bool = True, shape: str = 'extrudee'):
        """Fenêtre « Pièce du dessin » (ui.drawing_step_dialog) : les contours fermés des objets choisis
        (formes, textes par leur contour) en pièce STEP, extrudée ou tournée (`shape`) ; rend la fenêtre sans
        l'ouvrir si `exec_dialog` est faux, None si rien de fermé n'est choisi (dit dans la barre d'état)."""
        from ...core.geom import Path
        from ..drawing_step_dialog import DrawingStepDialog
        contours = [c for leaf in _leaves(self.canvas.selection) for c in (getattr(item_path(leaf), 'contours', None)
                                                                          or []) if c]
        if not any(c.closed for c in contours):
            msg = tr('Choisir d\'abord dans le dessin des formes fermées (le bord de la pièce, ses trous)')
            self.statusBar().showMessage(msg, 8000)
            if exec_dialog and self.isVisible():
                QMessageBox.information(self, tr('Pièce du dessin'), msg)
            return None
        src = getattr(self.canvas.doc, 'source_path', '')
        name = pathlib.Path(src).stem if src else 'piece'
        dlg = DrawingStepDialog(self, Path(contours), name=name, shape=shape)
        if not exec_dialog:
            return dlg
        dlg.exec()
        dlg.deleteLater()
        return None

    def stepgen_edit(self, item=None, exec_dialog: bool = True):
        """La pièce générée `item` (sinon la seule choisie dans le dessin) rouverte dans la fenêtre des
        générateurs, « Remplacer dans le dessin » ; rend la fenêtre sans l'ouvrir si `exec_dialog` est faux,
        None si aucune pièce générée n'est choisie (dit dans la barre d'état)."""
        from ..stepgen_dialog import StepGenDialog
        if item is None:
            sel = [it for it in self.canvas.selection if isinstance(getattr(it, 'extra', None), dict)
                   and 'stepgen' in it.extra]
            item = sel[0] if len(sel) == 1 and len(self.canvas.selection) == 1 else None
        dlg = StepGenDialog(self, None) if item is not None else None
        if dlg is None or not dlg.edit_item(item):
            if dlg is not None:
                dlg.deleteLater()
            msg = tr('Choisir d\'abord dans le dessin une seule pièce ajoutée par les générateurs STEP')
            self.statusBar().showMessage(msg, 8000)
            if exec_dialog and self.isVisible():
                QMessageBox.information(self, tr('Modifier la pièce générée'), msg)
            return None
        if not exec_dialog:
            return dlg
        dlg.exec()
        dlg.deleteLater()
        return None

    def step_bodies(self, path: str | None = None, exec_dialog: bool = True, picks=None):
        """Fenêtre « Corps d'un STEP » (ui.step_edit_dialog) sur `path`, sinon sur la pièce 3D du dessin
        (le corps des faces choisies coché seul), sinon sur un fichier demandé ; rend la fenêtre sans
        l'ouvrir si `exec_dialog` est faux."""
        from ...io import model3d
        from ..step_edit_dialog import StepBodiesDialog
        name = None                                        # nom du corps choisi dans la vue 3D
        if path is None:
            src = model3d.source_of(self.canvas.doc)
            if src and pathlib.Path(src).suffix.lower() in ('.step', '.stp'):
                path = src
                p3 = getattr(self, 'panel3d', None)
                if picks is None and p3 is not None and p3.view.model is not None:
                    b = p3.selected_body()
                    names = list(getattr(p3.view.model, 'body_names', []) or [])
                    if b is not None and b < len(names):    # numéros des corps du fichier, pas des morceaux
                        picks, name = [b], names[b]
        dlg = StepBodiesDialog(self, None)
        ok = dlg.load(path, picks) if path else (dlg.load_file() if exec_dialog else False)
        if ok and name is not None and (picks[0] >= len(dlg.bodies) or dlg.bodies[picks[0]].name != name):
            dlg.check_all(True)                            # le corps de la vue 3D n'est pas celui du fichier
        if not ok and exec_dialog:
            if dlg.info.text():
                QMessageBox.warning(self, tr('Corps d\'un STEP'), dlg.info.text())
            dlg.deleteLater()
            return None
        if not exec_dialog:
            return dlg
        dlg.exec()
        dlg.deleteLater()
        return None

    def step_screw(self, path: str | None = None, face=None, exec_dialog: bool = True):
        """Fenêtre « Vis dans ce trou » (ui.screw_dialog) : la paroi `face` (numéro de face, ou plusieurs
        essayées dans l'ordre) d'un trou de la pièce STEP `path`, sinon les faces choisies dans la vue 3D de
        la pièce du dessin ; rend la fenêtre sans l'ouvrir si `exec_dialog` est faux, None si aucune face
        n'est choisie (dit dans la barre d'état)."""
        from ..screw_dialog import ScrewDialog
        if path is None or face is None:
            got = self._step_hole_faces(tr('Vis dans ce trou'), exec_dialog)
            if got is None:
                return None
            path, face = got
        dlg = ScrewDialog(self, path, face)
        if not exec_dialog:
            return dlg
        dlg.exec()
        dlg.deleteLater()
        return None

    def step_part_hole(self, path: str | None = None, face=None, exec_dialog: bool = True):
        """Fenêtre « Pièce dans ce trou » (ui.part_hole_dialog) : la paroi `face` d'un alésage de la pièce STEP
        `path`, sinon les faces choisies dans la vue 3D de la pièce du dessin ; comme `step_screw`."""
        from ..part_hole_dialog import PartHoleDialog
        if path is None or face is None:
            got = self._step_hole_faces(tr('Pièce dans ce trou'), exec_dialog)
            if got is None:
                return None
            path, face = got
        dlg = PartHoleDialog(self, path, face)
        if not exec_dialog:
            return dlg
        dlg.exec()
        dlg.deleteLater()
        return None

    def _step_hole_faces(self, title: str, exec_dialog: bool):
        """(pièce STEP du dessin, faces choisies dans sa vue 3D) ; None si aucune, dit dans la barre d'état (et
        dans une fenêtre `title` si `exec_dialog`)."""
        from ...io import model3d
        src = model3d.source_of(self.canvas.doc)
        p3 = getattr(self, 'panel3d', None)
        sel = []
        if src and pathlib.Path(src).suffix.lower() in ('.step', '.stp') and p3 is not None \
                and p3.view.model is not None and not getattr(p3, 'volumes_shown', False) \
                and p3._model_source() is not None:
            sel = sorted(p3.view.sel_faces)            # numéros des faces du fichier (mêmes pour un corps seul)
        if not sel:
            msg = tr('Choisir d\'abord la paroi d\'un trou dans la vue 3D d\'une pièce STEP')
            self.statusBar().showMessage(msg, 8000)
            if exec_dialog and self.isVisible():
                QMessageBox.information(self, title, msg)
            return None
        return src, sel

    def _view3d_faces(self, need_selection: bool = True):
        """(vue 3D, modèle) de la pièce montrée dans la vue 3D, avec des faces choisies si `need_selection` ;
        sinon None, dit dans la barre d'état."""
        p3 = getattr(self, 'panel3d', None)
        view = p3.view if p3 is not None else None
        if view is None or view.model is None:
            msg = tr('Ouvrir d\'abord une pièce 3D (STEP, STL) dans la vue 3D')
        elif need_selection and not view.sel_faces:
            msg = tr('Choisir d\'abord une ou plusieurs faces dans la vue 3D')
        else:
            return view, view.model
        self.statusBar().showMessage(msg, 8000)
        return None

    def step_similar(self) -> list:
        """Les faces semblables à celles choisies dans la vue 3D (core.facesel) choisies à leur tour ; rend
        leurs numéros."""
        from ...core import facesel
        return self._step_grow(facesel.similar, tr('{0} face(s) semblable(s) choisie(s)'))

    def step_parallel(self) -> list:
        """Les faces parallèles à celles choisies dans la vue 3D (core.facesel) choisies ; rend leurs numéros."""
        from ...core import facesel
        return self._step_grow(facesel.parallel, tr('{0} face(s) parallèle(s) choisie(s)'))

    def step_coaxial(self) -> list:
        """Les faces du même axe que celles choisies dans la vue 3D (core.facesel) choisies ; rend leurs
        numéros."""
        from ...core import facesel
        return self._step_grow(facesel.coaxial, tr('{0} face(s) coaxiale(s) choisie(s)'))

    def step_tangent(self) -> list:
        """Les faces qui suivent celles choisies dans la vue 3D sans arête vive (core.facesel) choisies à leur
        tour ; rend leurs numéros."""
        from ...core import facesel
        return self._step_grow(facesel.tangent, tr('{0} face(s) tangente(s) choisie(s)'))

    def step_invert(self) -> list:
        """Les faces des corps des faces choisies dans la vue 3D qui ne sont pas choisies, choisies à leur place ;
        rend leurs numéros."""
        from ...core import facesel
        return self._step_grow(facesel.invert, tr('{0} face(s) choisie(s) : le reste du corps'))

    def step_body_faces(self) -> list:
        """Toutes les faces des corps des faces choisies dans la vue 3D choisies ; rend leurs numéros."""
        from ...core import facesel
        return self._step_grow(facesel.body_faces, tr('{0} face(s) du corps choisie(s)'))

    def _step_grow(self, grow, message: str) -> list:
        """Les faces choisies dans la vue 3D remplacées par `grow(modèle, faces)`, dit dans la barre d'état."""
        got = self._view3d_faces()
        if got is None:
            return []
        view, model = got
        faces = grow(model, sorted(view.sel_faces))
        view.set_selection(faces)
        self.statusBar().showMessage(message.format(len(faces)), 8000)
        return faces

    def step_measure(self, exec_dialog: bool = True) -> list:
        """Les faces choisies dans la vue 3D décrites et mesurées (ui.step_select) ; rend les lignes (aussi
        montrées dans une fenêtre si `exec_dialog`)."""
        from ...core import facesel
        from ..step_select import measure_lines
        got = self._view3d_faces()
        if got is None:
            return []
        view, model = got
        lines = measure_lines(facesel.measure(model, sorted(view.sel_faces)))
        self.statusBar().showMessage(lines[-1] if lines else '', 8000)
        if exec_dialog and self.isVisible():
            box = QMessageBox(self)
            from ..fit import release
            release(box)                                     # fermée : détruite
            box.setWindowTitle(tr('Mesurer la sélection'))
            box.setText('\n'.join(lines))
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            copy = box.addButton(tr('Copier'), QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is copy:
                from PySide6.QtWidgets import QApplication
                QApplication.clipboard().setText('\n'.join(lines))
            box.deleteLater()
        return lines

    def step_combine(self, paths: list | None = None, out: str | None = None) -> str | None:
        """Les fichiers STEP `paths` (demandés si None) réunis en une pièce `out` (demandée si None), chaque
        corps à sa place ; rend le fichier écrit."""
        from ...io import step_extract as X
        from ..step_edit_dialog import STEP_FILTER
        from ..stepgen_dialog import depot
        if paths is None:
            paths, _f = QFileDialog.getOpenFileNames(self, tr('Réunir des STEP'), depot(self.settings), STEP_FILTER)
        if not paths:
            return None
        if out is None:
            first = pathlib.Path(paths[0])
            out, _f = QFileDialog.getSaveFileName(self, tr('Pièce réunie'), str(first.parent / 'reunion.step'),
                                                  STEP_FILTER)
            if not out:
                return None
        from ...core.progress import Cancelled
        from .. import progress
        from ..step_edit_dialog import ERRORS
        try:
            done = progress.run(self, tr('Réunir des STEP'), X.combine, [(p, None, None) for p in paths], out,
                                name=pathlib.Path(out).stem)
        except Cancelled:
            return None
        except ERRORS as ex:
            msg = tr('Réunion impossible : {0}').format(ex)
            self.statusBar().showMessage(msg, 8000)
            if self.isVisible():
                QMessageBox.warning(self, tr('Réunir des STEP'), msg)
            return None
        self.statusBar().showMessage(tr('{0} fichiers réunis dans {1}').format(len(paths), done), 8000)
        return done

    def step_pattern(self, path: str | None = None, exec_dialog: bool = True, picks=None):
        """Fenêtre « Répéter des corps » (ui.step_pattern_dialog) sur `path`, sinon sur la pièce 3D du dessin
        (le corps des faces choisies seul), sinon sur un fichier demandé ; rend la fenêtre sans l'ouvrir si
        `exec_dialog` est faux, sinon le fichier écrit."""
        from ...io import model3d
        from ..step_edit_dialog import STEP_FILTER
        from ..step_pattern_dialog import StepPatternDialog
        from ..stepgen_dialog import depot
        if path is None:
            src = model3d.source_of(self.canvas.doc)
            if src and pathlib.Path(src).suffix.lower() in ('.step', '.stp'):
                path = src
                p3 = getattr(self, 'panel3d', None)
                if picks is None and p3 is not None and p3.view.model is not None and p3.selected_body() is not None:
                    picks = [p3.selected_body()]
        if path is None and exec_dialog:
            path, _f = QFileDialog.getOpenFileName(self, tr('Répéter des corps'), depot(self.settings), STEP_FILTER)
        if not path:
            return None
        dlg = StepPatternDialog(self, path, picks)
        if not exec_dialog:
            return dlg
        ok, n = dlg.exec(), dlg.count.value()
        out = dlg.written if ok else None
        dlg.deleteLater()
        if out:
            self.statusBar().showMessage(tr('{0} copie(s) écrite(s) dans {1}').format(n, out), 8000)
        return out

    def step_depot(self, exec_dialog: bool = True):
        """Le dépôt STEP dans le navigateur à vignettes (créé s'il manque)."""
        from ..stepgen_dialog import depot
        folder = pathlib.Path(depot(self.settings))
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as ex:
            self.statusBar().showMessage(tr('Dépôt STEP inaccessible : {0}').format(ex), 6000)
            return None
        return self.file_browser(exec_dialog, folder=str(folder), exts=('.stp', '.step'), remember=False)

    def step_depot_folder(self, path: str | None = None) -> str | None:
        """Choisir le dossier du dépôt STEP."""
        from ..stepgen_dialog import DEPOT_KEY, depot
        if path is None:
            path = QFileDialog.getExistingDirectory(self, tr('Dossier du dépôt STEP'), depot(self.settings))
            if not path:
                return None
        self.settings.setValue(DEPOT_KEY, str(path))
        self.statusBar().showMessage(tr('Dépôt STEP : {0}').format(path), 5000)
        return str(path)

    def _cam3d_actions(self, a) -> None:
        """Actions du ruban « FAO 3D » (les menus de la vue 3D, en boutons)."""
        from PySide6.QtGui import QActionGroup
        c = self._cam3d
        a('cam3d_stock', tr('Brut…'), lambda: c('stock'), None, 'plate',
          tip=tr('Bloc, barre ronde ou plaque d\'où la pièce 3D est usinée'))
        a('cam3d_clamping', tr('Bridage…'), lambda: c('clamping'), None, 'clip',
          tip=tr('Étau, mandrin, brides, cales de la prise montrée dans la vue 3D'))
        a('cam3d_to_volumes', tr('En volumes'), lambda: c('with_part', 'to_volumes'), None, 'combine',
          tip=tr('Chaque corps de la pièce devient un volume du dessin (maillage réparé), à modifier avec les '
                 'outils 3D puis à usiner'))
        a('cam3d_pick_faces', tr('Faces'), lambda on: on and c('set_pick', 'faces'), None, 'select_filter',
          checkable=True, tip=tr('Un clic dans la vue 3D choisit une face (Ctrl ou Maj : plusieurs, un second clic '
                                 'retire)'))
        a('cam3d_pick_contours', tr('Contours fermés'), lambda on: on and c('set_pick', 'contours'), None, 'lasso',
          checkable=True, tip=tr('Un clic dans la vue 3D choisit le contour fermé le plus proche (Ctrl ou Maj : '
                                 'plusieurs)'))
        a('cam3d_pick_off', tr('Points et cotes'), lambda on: on and c('set_pick', 'off'), None, 'measure',
          checkable=True, tip=tr('Un clic dans la vue 3D montre le point visé et ses cotes'))
        self.A['cam3d_pick_off'].blockSignals(True)          # coché avant d'entrer dans le groupe : il le sait
        self.A['cam3d_pick_off'].setChecked(True)
        self.A['cam3d_pick_off'].blockSignals(False)
        group = QActionGroup(self)
        for k in ('cam3d_pick_faces', 'cam3d_pick_contours', 'cam3d_pick_off'):
            group.addAction(self.A[k])
        a('cam3d_measure', tr('Mesurer une distance (3D)'), lambda on: self._measure3d(on), None, 'measure',
          checkable=True, tip=tr('Dans la vue 3D : survoler puis cliquer deux éléments (point, ligne, courbe, face) — '
                                 'distance, ΔX, ΔY, ΔZ, angle ou parallélisme ; Échap ou clic droit pour quitter'))
        self.A['cam3d_measure'].setIconText(tr('Mesurer (3D)'))      # bouton court : l'onglet FAO 3D tient en 1920
        self.A['cam3d_measure'].setProperty('ribbon_text', tr('Mesurer (3D)'))
        a('v3d_origin', tr('Origine (3D)'), lambda on: self._origin3d(on), None, 'v3d_origin', checkable=True,
          tip=tr('Dans la vue 3D : l’origine du programme (X0 Y0 Z0) — un rond, une croix et ses axes X, Y, Z'))
        self.A['v3d_origin'].blockSignals(True)          # montrée d'office, comme l'élément « Origine » de la vue
        self.A['v3d_origin'].setChecked(True)
        self.A['v3d_origin'].blockSignals(False)
        a('cam3d_clear', tr('Effacer la sélection'), lambda: c('clear_pick'), None, 'remove_contours',
          tip=tr('Plus aucune face ni aucun contour choisis (Échap dans la vue 3D)'))
        a('cam3d_auto', tr('Automatisme…'), lambda: c('with_part', 'auto3d'), None, 'cam_compute',
          tip=tr('Ébauche, demi-finition, finition… d\'un coup, outils proposés d\'après la pièce — dans la prise '
                 'montrée, sur la sélection, sinon toute la pièce (ou le corps)'))
        a('cam3d_rough', tr('Ébauche 3D'), lambda: c('machine3d', 'ebauche3d'), None, 'cam',
          tip=tr('Paliers en Z sur les faces et contours choisis, sinon sur toute la pièce (ou le corps) de la prise '
                 'montrée'))
        a('cam3d_sweep', tr('Balayage 3D'), lambda: c('machine3d', 'surface3d'), None, 'hatch',
          tip=tr('Passes qui suivent la surface, sur les faces et contours choisis, sinon sur toute la pièce'))
        a('cam3d_levels', tr('Niveaux constants'), lambda: c('machine3d', 'niveaux3d', True), None, 'offset',
          tip=tr('Le tour des parois choisies à chaque cote (finition des parois raides)'))
        a('cam3d_pocket', tr('Poche jusqu\'au fond'), lambda: c('pocket_to_floor'), None, 'fill',
          tip=tr('Fond plat choisi : ses contours dans le dessin et une poche jusqu\'à sa profondeur'))
        a('cam3d_holes', tr('Trous → perçages'), lambda: c('holes3d'), None, 'holes',
          tip=tr('Trous cylindriques verticaux de la pièce : un cercle par trou dans le dessin et un perçage par '
                 'diamètre, à la profondeur du trou'))
        a('cam3d_contours', tr('Contours dans le dessin'), lambda: c('selection_to_drawing'), None, 'polyline',
          tip=tr('Les contours fermés de la sélection deviennent des formes du dessin, à usiner en 2D'))
        a('cam3d_zone', tr('Zone d\'un usinage'), lambda: self._popup_action_menu('cam3d_zone'), None, 'area',
          tip=tr('La sélection devient la zone d\'un usinage 3D, ou la zone d\'un usinage devient la sélection'))
        a('cam3d_rest', tr('Poser sur cette face'), lambda: c('rest_on_selection'), None, 'align_bottom',
          tip=tr('La face plane choisie en bas, sur la table : le dessus vers l\'outil, pièce alignée sur les axes'))
        a('cam3d_face_up', tr('Face vers l\'outil'), lambda: c('rest_on_selection', True), None, 'align_top',
          tip=tr('La face plane choisie tournée vers l\'outil'))
        a('cam3d_body', tr('Corps posé à part…'), lambda: c('place_selected_body'), None, 'contour_move',
          tip=tr('Le corps de l\'onglet (ou des faces choisies) posé seul pour son usinage : face vers l\'outil, '
                 'rotation, position ; ses trajectoires reviennent sur l\'ensemble'))
        a('cam3d_surface2d', tr('Surface 2D'), lambda: c('surface_to_layer'), None, 'layer_tabs',
          tip=tr('La face choisie, tournée vers l\'outil, devient un sous-onglet du dessin avec son contour en '
                 'guide : ce qu\'on y dessine s\'usine dans cette prise'))
        a('cam3d_faces2d', tr('Faces → calques 2D'), lambda: self._faces2d(), None, 'layer_tabs',
          tip=tr('Les faces choisies deviennent des calques du dessin, en un clic : un par plan (ou un par face : '
                 'clic droit), contour et trous à plat dans le repère de la face (vrais arcs et cercles), à '
                 'dessiner, graver, découper'))
        a('cam3d_faces2d_each', tr('Un calque par face'), lambda on: self._faces2d_each(on), None, 'layer_tabs',
          checkable=True, tip=tr('Faces → calques 2D : un calque pour chaque face choisie ; décoché : un par plan '
                                 'commun (des faces coplanaires ensemble)'))
        self._check_quietly('cam3d_faces2d_each', self._faces2d_by_face())
        a('cam3d_bodies', tr('Corps'), lambda: self._popup_action_menu('cam3d_bodies'), None, 'group',
          tip=tr('Corps de la pièce : les montrer ou les masquer'))
        a('cam3d_show_bodies', tr('Tout montrer'), lambda: c('with_part', 'show_all_bodies'), None, 'show_all',
          tip=tr('Tous les corps de la pièce montrés'))
        a('cam3d_body_colors', tr('Couleur par corps'), lambda on: c('set_body_colors', on), None, 'themes',
          checkable=True, tip=tr('Une couleur par corps de la pièce'))
        a('cam3d_mechanisms', tr('Mécanismes…'), lambda: c('with_part', 'mechanisms'), None, 'dial',
          tip=tr('Contacts et liaisons entre les corps (glissière, pivot, appui…), mouvement libre, animation, '
                 'collisions'))
        a('cam3d_part_color', tr('Couleur de la pièce…'), lambda: c('choose_color', 'part'), None, 'fill',
          tip=tr('Couleur de la pièce dans la vue 3D (retenue)'))
        a('cam3d_edge_color', tr('Couleur des arêtes…'), lambda: c('choose_color', 'edge'), None, 'stroke',
          tip=tr('Couleur des arêtes dans la vue 3D (retenue)'))
        a('cam3d_reset_colors', tr('Couleurs d\'origine'), lambda: c('reset_colors'), None, 'normalize',
          tip=tr('Couleurs du fichier, arêtes claires sur fond sombre'))
        a('cam3d_colors', tr('Couleurs'), lambda: self._popup_action_menu('cam3d_colors'), None, 'fill',
          tip=tr('Couleur de la pièce, des arêtes (retenues), couleurs d\'origine'))
        m = QMenu(self)
        for k in ('cam3d_part_color', 'cam3d_edge_color', 'cam3d_reset_colors'):
            m.addAction(self.A[k])
        self.A['cam3d_colors'].setMenu(m)
        o = self._ops3d
        a('cam3d_ops_list', tr('Liste des usinages'), lambda on: o('toggle', on), None, 'news', checkable=True,
          tip=tr('Dans une colonne : les usinages de la prise montrée, leur outil, leur parcours — double clic '
                 'pour modifier, Suppr pour supprimer'))
        from ..ops3d_list import SHOWN_KEY
        shown = self.settings.value(SHOWN_KEY, False) in (True, 'true', '1', 1)
        self.A['cam3d_ops_list'].blockSignals(True)          # comme retenu, sans rien refaire
        self.A['cam3d_ops_list'].setChecked(shown)
        self.A['cam3d_ops_list'].blockSignals(False)
        a('cam3d_op_edit', tr('Modifier l\'usinage…'), lambda: o('edit'), None, 'options',
          tip=tr('Le formulaire de l\'usinage choisi dans la liste : stratégie, outil, passes, surépaisseur, '
                 'pentes, zone… ; son parcours est recalculé'))
        a('cam3d_op_tool', tr('Outil de l\'usinage…'), lambda: o('edit_tool'), None, 'tools',
          tip=tr('Diamètre, longueur utile, avance, vitesse… de l\'outil de l\'usinage choisi ; les parcours des '
                 'usinages qui s\'en servent sont recalculés'))
        a('cam3d_op_recompute', tr('Recalculer l\'usinage'), lambda: o('recompute'), None, 'update',
          tip=tr('Le parcours de l\'usinage choisi calculé de nouveau'))
        a('cam3d_op_duplicate', tr('Dupliquer l\'usinage'), lambda: o('duplicate'), None, 'duplicate',
          tip=tr('Une copie de l\'usinage choisi, juste après lui (à modifier : autre outil, autre zone…)'))
        a('cam3d_op_up', tr('Monter l\'usinage'), lambda: o('move', -1), None, 'order_forward',
          tip=tr('L\'usinage choisi passe avant celui qui le précède dans la liste'))
        a('cam3d_op_down', tr('Descendre l\'usinage'), lambda: o('move', 1), None, 'order_backward',
          tip=tr('L\'usinage choisi passe après celui qui le suit dans la liste'))
        a('cam3d_path_remove', tr('Supprimer le parcours'), lambda: o('remove_path'), None, 'remove_loops',
          tip=tr('Le parcours calculé de l\'usinage choisi retiré ; l\'usinage reste (« Recalculer l\'usinage »)'))
        a('cam3d_op_remove', tr('Supprimer l\'usinage'), lambda: o('remove_op'), None, 'delete',
          tip=tr('L\'usinage choisi et son parcours supprimés (Annuler le rend)'))
        from ..view3d_tab import actions
        actions(self, a)                                 # l'onglet « Vue 3D » (20/12)
        for key, fill in (('cam3d_zone', 'fill_zone_menu'), ('cam3d_bodies', 'fill_bodies_list')):
            m = QMenu(self)
            m.aboutToShow.connect(lambda m=m, f=fill: self._cam3d_menu(m, f))
            self.A[key].setMenu(m)

    def show_toolpaths(self, where: str) -> None:
        """Parcours calculés : '2d' (sur le dessin), '3d' (trajectoires en
        3D, matière intacte), 'sim2d' (simulation, image ombrée), 'sim3d'
        (simulation en 3D, matière enlevée)."""
        if where == 'sim2d':
            self.cam_panel.simulate()
            return
        if where == '2d':
            self.set_view_mode('2d')
            self.cam_panel._repaint_paths()
            return
        p = self._ensure_panel3d()
        key = 'simulation' if where == 'sim3d' else 'parcours'
        p.source.blockSignals(True)
        p.source.setCurrentIndex(max(0, p.source.findData(key)))
        p.source.blockSignals(False)
        if not p.paths.isChecked():
            p.paths.setChecked(True)
        p.stale = True
        self.set_view_mode('3d')

    def set_toolpaths_visible(self, on: bool) -> None:
        """Calque « Trajectoires » : montré ou caché, en 2.5D et en 3D."""
        on = bool(on)
        self.canvas.toolpaths_visible = on
        self.settings.setValue('vue/calque_trajectoires', on)
        self.canvas.invalidate()
        p3 = getattr(self, 'panel3d', None)
        if p3 is not None and p3.paths.isChecked() != on:
            p3.paths.setChecked(on)
        self.layers_panel.refresh()

    def place_model3d(self, *, exec_dialog: bool = True, placement=None, undo: bool = True):
        """Placer la pièce 3D du document comme sur la machine ; rend le
        placement appliqué (ou la fenêtre, sans l'ouvrir) ; `undo` : son pas
        d'annulation (sans : celui de l'appelant, la plaque)."""
        import pathlib
        from dataclasses import dataclass
        from ...core import placement3d as P3
        from ...io import model3d
        doc = self.canvas.doc
        src = model3d.source_of(doc)
        if src is None:
            self.statusBar().showMessage(tr('Ce dessin ne vient pas d\'un fichier 3D (STEP, STL, 3D XML)'), 5000)
            return None
        cur = P3.of(doc)
        if placement is None:
            from ..dialogs import ParamsDialog

            @dataclass
            class P:
                face: str = cur.face
                rot: float = cur.rot
                mode: str = cur.mode
                dx: float = cur.dx
                dy: float = cur.dy
            labels = {'face': tr('Face tournée vers l\'outil'), 'rot': tr('Rotation autour de Z (°)'),
                      'mode': tr('Position'), 'dx': tr('Décalage X (mm, position libre)'),
                      'dy': tr('Décalage Y (mm, position libre)')}
            faces = [(k, tr(v)) for k, v in P3.FACE_LABELS.items()]
            try:                                           # faces d'appui stables (pièce posée dessus)
                from ...cam import mill3d
                for key, area, _f in P3.rest_faces(mill3d.raw_model(src)):
                    if key not in P3.FACES:
                        faces.append((key, tr('Posée sur une face plane de {0} mm²').format(f'{area:.0f}')))
            except Exception:                              # noqa: BLE001 — pièce illisible : les six faces
                pass
            if cur.face not in [k for k, _t in faces]:
                faces.append((cur.face, tr(P3.face_label(cur.face))))
            choices = {'face': faces, 'mode': [(k, tr(v)) for k, v in P3.MODES.items()]}
            dlg = ParamsDialog(self, tr('Placer la pièce 3D'), P(), labels, choices=choices)
            if not exec_dialog:
                return dlg
            if not dlg.exec():
                return None
            r = dlg.result_params()
            placement = P3.Placement(r.face, float(r.rot), r.mode, float(r.dx), float(r.dy))
        pl = placement
        if pl.mode != 'libre':                            # décalage d'après la plaque
            from ..progress import Cancelled, run
            try:
                m = run(self, tr('Placer la pièce 3D'), model3d.load, src, P3.Placement(pl.face, pl.rot))
            except Cancelled:
                return None
            plate = doc.plate
            box = (plate.x, plate.y, plate.width, plate.height) if plate is not None else None
            P3.resolve(pl, m.bounds(), box)
        if undo:
            self.push_undo(tr('Placer la pièce 3D'), keys=('placement3d',))
        if pathlib.Path(src).suffix.lower() in ('.stp', '.step'):
            from ...io import step
            new = step.read(src, pl)                       # vue de dessus de la face choisie
            if not any(L.items for L in new.layers) and P3.normal_of(pl.face) is not None:
                new = self._placed_mesh_view(src, pl) or new   # posée en biais : aucune face horizontale lue
            before = self._ops_before(it for L in doc.layers for it in L.items) if undo else []
            for L in doc.layers:
                L.items = self._without_view(L.items)
            self._ops_follow(before, {}, lost=True)
            keep = [L for L in doc.layers if L.items or not L.name.startswith('STEP')]
            doc.layers = keep + [L for L in new.layers if L.items]
            if not doc.layers:
                doc.layers = new.layers
        doc.extra[P3.KEY] = P3.to_dict(pl)
        from ...core import surface2d
        surface2d.follow(doc)                              # surfaces posées : leur contenu suit la pièce
        self.canvas.selection = []
        self.canvas.invalidate()
        self.layers_panel.refresh()
        self._on_doc_changed()
        if self.panel3d is not None:
            self.panel3d.stale = True
            self._refresh_3d_if_visible()
        return pl

    def _placed_mesh_view(self, src, pl):
        """Vue de dessus du maillage de la pièce posée (niveaux des faces
        vers le haut et silhouette) — quand la lecture du STEP posé en biais
        n'en trouve aucune horizontale ; None si elle échoue."""
        import pathlib
        from ...cam import mill3d
        from ...io import mesh3d, model3d
        try:
            m = model3d.placed(mill3d.raw_model(src), pl)
            new = mesh3d.top_view(m.triangles, pathlib.Path(src).name)
        except Exception:                                  # noqa: BLE001 — pièce illisible : dessin inchangé
            return None
        for L in new.layers:
            L.name = 'STEP ' + L.name                      # remplacée au prochain placement, comme la vue du STEP
            for it in L.items:
                it.extra['step'] = 1
        return new

    def set_view_mode(self, mode: str) -> None:
        """Plan de travail en 2D (dessin, modification) ou en 3D (la pièce
        usinée, vue seule ; recalculée quand le dessin change). Passé en 3D : l'onglet de ruban « Vue 3D » ; de retour
        en 2D : celui d'avant (`ui.view3d_tab`, 20/12)."""
        was, tab = self.view_mode(), self.view3d_tab
        chosen = tab.leaving()
        if mode == '3d' and was != '3d':
            tab.entering()
        if mode == '3d':
            self._ensure_panel3d()
            self.stage.setCurrentWidget(self.panel3d)
            if self.panel3d.stale:
                self.panel3d.refresh()
            self.panel3d.view.setFocus()
        else:
            self.stage.setCurrentIndex(0)
            self.canvas.setFocus()
        for k in ('view_2d', 'view_3d'):
            self.A[k].setChecked(k == f'view_{mode}')
        go = '2d' if mode == '3d' else '3d'              # dans les menus, l'icône montre où il mène
        self.A['view_toggle'].setProperty('vd_mode', mode)
        self.A['view_toggle'].setIcon(icon(f'view_{go}'))
        self.A['view_toggle'].setProperty('vd_icon', f'view_{go}')
        self._fao_tabs(mode)
        if mode == '3d' and was != '3d':
            tab.entered()
        elif mode != '3d' and was == '3d':
            tab.left(chosen)

    def _fao_tabs(self, mode: str | None = None) -> None:
        """La FAO suit le plan de travail : seul l'onglet du mode (FAO 2D ou FAO 3D) paraît, et s'il
        était choisi l'autre le remplace. Un onglet masqué par l'utilisateur, ou absent de la disposition
        TypeEdit 13, le reste."""
        from ..ribbon_editor import hidden
        r = getattr(self, 'ribbon', None)
        if r is None:
            return
        mode = mode or self.view_mode()
        self._cad_tabs(mode)
        want, other = (tr('FAO 3D'), tr('FAO 2D')) if mode == '3d' else (tr('FAO 2D'), tr('FAO 3D'))
        titles = [r.tabText(i) for i in range(r.count())]
        if want not in titles or other not in titles:
            return
        here, there = titles.index(want), titles.index(other)
        in_te = bool(r.widget(here).property('te_layout'))
        r.setTabVisible(here, in_te if getattr(self, 'layout_active', False)
                        else (not in_te and want not in set(hidden(self.settings))))
        if r.currentIndex() == there and r.isTabVisible(here):
            r.setCurrentIndex(here)
        r.setTabVisible(there, False)

    #: réglage : « CAD » masqué d'avant le 12/12 reporté sur CAO 3D (`_cao3d_hidden_once`)
    CAO3D_DONE = 'ruban/cao3d_repris'

    def _cao3d_hidden_once(self) -> None:
        """Avant le 12/12, la page 3D de CAD portait le même titre : « CAD » masqué (éditeur du ruban) les masquait
        toutes deux. Devenue « CAO 3D », elle reste masquée : reporté une seule fois (`CAO3D_DONE`), ensuite la case
        de CAO 3D décide seule."""
        from ..ribbon_editor import HIDDEN, set_hidden
        st = self.settings
        if str(st.value(self.CAO3D_DONE, '')).lower() in ('true', '1'):
            return
        st.setValue(self.CAO3D_DONE, True)
        titles = [t for t in str(st.value(HIDDEN, '') or '').split(';') if t]
        if tr('CAD') in titles and tr('CAO 3D') not in titles:
            set_hidden(st, titles + [tr('CAO 3D')])

    def _cad_tabs(self, mode: str | None = None) -> None:
        """L'onglet CAD suit le plan de travail : la page du dessin 2D en 2D, celle de la création 3D (CAO 3D) en 3D,
        à la même place (propriété `vd_cad` de la page) ; Design 3D et Design STEP (`vd_3d`) en 3D seulement (12/12 :
        « ruban dédié … qui se masquent en mode 2d »). L'un d'eux choisi : CAD, ou CAO 3D, le remplace. Les pages de
        l'autre disposition (VectorDrive, TypeEdit 13), ou masquées par l'utilisateur, le restent."""
        from ..ribbon_editor import hidden
        r = getattr(self, 'ribbon', None)
        if r is None:
            return
        mode = mode or self.view_mode()
        te = getattr(self, 'layout_active', False)
        self._cao3d_hidden_once()
        hid = set(hidden(self.settings))
        show, hide = [], []
        for i in range(r.count()):
            pg = r.page(i)
            side = pg.property('vd_cad') if pg is not None else None
            if side not in ('2d', '3d'):
                if pg is None or not pg.property('vd_3d'):
                    continue
                side = '3d'
            in_te = bool(r.widget(i).property('te_layout'))
            ok = in_te if te and not r.widget(i).property('ribbon_both') else (not in_te and r.tabText(i) not in hid)
            (show if ok and side == mode else hide).append(i)
        for i in show:
            r.setTabVisible(i, True)
        if r.currentIndex() in hide and show:            # CAD choisi : il le reste, dans le nouveau mode
            r.setCurrentIndex(next((i for i in show if r.page(i).property('vd_cad')), show[0]))
        for i in hide:
            r.setTabVisible(i, False)
        self.view3d_tab.follow_ribbon()

    def tab_for_mode(self, i: int) -> str | None:
        """'3d' (ou '2d') si l'onglet `i` n'est caché que par le plan de travail (CAO 3D, FAO 3D, Design 3D, Design
        STEP en 2D ; CAD et FAO 2D en 3D) ; None sinon (montré, masqué par l'utilisateur, autre disposition, …)."""
        from ..ribbon_editor import hidden
        r = getattr(self, 'ribbon', None)
        pg = r.page(i) if r is not None and 0 <= i < r.count() else None
        if pg is None or r.isTabVisible(i) or r.tabText(i) in set(hidden(self.settings)) or \
                (bool(r.widget(i).property('te_layout')) != bool(getattr(self, 'layout_active', False))
                 and not r.widget(i).property('ribbon_both')):
            return None
        side = pg.property('vd_cad') or ('3d' if pg.property('vd_3d') else None) or \
            {tr('FAO 3D'): '3d', tr('FAO 2D'): '2d'}.get(r.tabText(i))
        return str(side) if side in ('2d', '3d') and side != self.view_mode() else None

    def toggle_view_mode(self) -> None:
        """Le bouton va-et-vient : de la 2D à la 3D, et retour."""
        self.set_view_mode('2d' if self.view_mode() == '3d' else '3d')

    def animate_parts(self):
        """Le bouton Animation : la vue 3D et ses corps en mouvement. Rend la fenêtre, None si rien ne peut s'animer."""
        self.set_view_mode('3d')
        dlg = self.panel3d.animate()
        if dlg is None:
            self.statusBar().showMessage(tr('Animation : il faut une pièce 3D en plusieurs corps (assemblage STEP, volumes '
                                            'du dessin)'), 8000)
        return dlg

    def set_3d_view(self, name: str) -> None:
        """Plan de travail en 3D, vue prédéfinie (view3d.VIEWS)."""
        self.set_view_mode('3d')
        self.panel3d.view.set_view(name)

    def view_mode(self) -> str:
        shown = self.stage.currentWidget()
        return '3d' if self.panel3d is not None and shown is self.panel3d else '2d'

    def _refresh_3d_if_visible(self) -> None:
        if self.view_mode() == '3d' and self.panel3d.stale:
            self.panel3d.refresh()

    DESIGN3D_GROUPS = (
        ('Créer', ('solid_extrude', 'solid_revolve'),
         ('solid_sweep', 'solid_loft', 'solid_box', 'solid_wedge', 'solid_cylinder', 'solid_cone', 'solid_sphere',
          'solid_pyramid', 'solid_torus', 'solid_polysolid', 'solid_pipe', 'solid_frame', 'solid_coil', 'solid_thread',
          'solid_hole', 'solid_rib', 'solid_wrap_emboss')),
        ('Modifier', ('solid_presspull',),
         ('solid_history', 'solid_shell', 'solid_round', 'solid_edges', 'solid_draft', 'solid_move_faces', 'solid_delete_faces', 'solid_offset', 'solid_smooth', 'solid_slice', 'solid_separate',
          'solid_move_z', 'solid_align3d', 'solid_rotate3d', 'solid_permute', 'solid_scale3d', 'solid_mirror_z', 'solid_array_z')),
        ('Combiner', ('solid_union',), ('solid_subtract', 'solid_intersect', 'solid_cells')),
        ('Tôlerie', ('solid_sheet',), ('solid_tray', 'solid_fold')),
        ('Plasturgie', (), ('solid_boss', 'solid_lip', 'solid_snap_fit', 'solid_rest')),
        ('Inspecter', ('solid_massprop',),
         ('solid_bounding', 'solid_section', 'solid_flatshot', 'solid_interfere', 'solid_clearance',
          'solid_compare', 'solid_analysis')),
        ('Échanges', (), ('solid_import', 'solid_to_relief', 'relief_to_solid')),
    )
