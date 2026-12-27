"""Fenêtre principale : déplacer, dupliquer, sélectionner, outils de dessin, transformer.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `EditingMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFormLayout, QMessageBox, QDialog

from ...core import geom
from ...core.document import Group, Shape
from ...core.geom import Affine
from ..canvas import _leaves, item_path
from ...i18n import tr

from ._shared import ReferenceGrid


class EditingMixin:
    """Méthodes de la fenêtre principale : déplacer, dupliquer, sélectionner, outils de dessin, transformer."""

    DRAG_TOOLS = ('rect', 'ellipse', 'line', 'circle')

    def point_by_coordinates(self, values: dict | None = None) -> bool:
        """Point(s) de l'outil de dessin par coordonnées : deux points pour un
        rectangle, une ellipse ou un trait ; sinon le point suivant
        (absolu, ou relatif au précédent)."""
        from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox
        from ..dialogs import _buttons
        c = self.canvas
        tool = c.tool
        if tool == 'select' or (c.tool_obj is None and tool not in self.DRAG_TOOLS):
            QMessageBox.information(self, tr('Point par coordonnées'),
                                    tr('Choisissez d\'abord un outil de dessin (rectangle, polyligne, arc…).'))
            return False
        drag = c.tool_obj is None and tool in self.DRAG_TOOLS
        last = getattr(self, '_last_xy', (0.0, 0.0))
        if values is None:
            dlg = QDialog(self)
            from ..fit import release
            release(dlg)                                     # fermée : détruite, pas gardée
            dlg.setWindowTitle(tr('Point par coordonnées'))
            form = QFormLayout(dlg)
            spins = {}
            keys = ('x1', 'y1', 'x2', 'y2') if drag else ('x', 'y')
            labels = {'x1': tr('Premier point X'), 'y1': tr('Premier point Y'), 'x2': tr('Second point X'),
                      'y2': tr('Second point Y'), 'x': 'X', 'y': 'Y'}
            for k in keys:
                sb = QDoubleSpinBox()
                sb.setRange(-1e6, 1e6)
                sb.setDecimals(3)
                sb.setSuffix(' mm')
                o = c.origin
                sb.setValue(last[0] - o[0] if k.startswith('x') else last[1] - o[1])
                form.addRow(labels[k], sb)
                spins[k] = sb
            rel = QCheckBox(tr('Relatif au point précédent ({0:.3f} ; {1:.3f})').format(*last))
            form.addRow(rel)
            _buttons(dlg, form)
            if not dlg.exec():
                return False
            values = {k: sb.value() for k, sb in spins.items()}
            values['relatif'] = rel.isChecked()
        ox, oy = last if values.get('relatif') else c.origin      # absolu : depuis l'origine du dessin
        if drag:
            a = (ox + values['x1'], oy + values['y1'])
            b = (ox + values['x2'], oy + values['y2'])
            c.draw_between(a, b)
            self._last_xy = b
        else:
            p = (ox + values['x'], oy + values['y'])
            c.click_at(*p)
            self._last_xy = p
        return True

    def move_by(self, dx: float, dy: float, copy_: bool = False) -> list:
        """Déplace la sélection (ou en pose une copie) de (dx, dy)."""
        sel = list(self.canvas.selection)
        if not sel:
            return []
        m = Affine.translation(dx, dy)
        if not copy_:
            self.canvas.transform_selection(m)
            return sel
        new = [it.clone().transformed(m) for it in sel]          # copies : nouveaux objets
        self._add_items(new)
        return new

    def move_by_dialog(self) -> None:
        from dataclasses import make_dataclass
        from ..dialogs import ParamsDialog
        if not self.canvas.selection:
            QMessageBox.information(self, tr('Déplacer'), tr('Sélectionnez les objets à déplacer.'))
            return
        st = self.settings
        Spec = make_dataclass('Deplacer', [('dx', float, float(st.value('deplacer/dx', 10.0))),
                                           ('dy', float, float(st.value('deplacer/dy', 0.0))),
                                           ('copy', bool, False)])
        dlg = ParamsDialog(self, tr('Déplacer'), Spec(), {'dx': tr('Vers la droite (mm)'), 'dy': tr('Vers le haut (mm)'),
                                                           'copy': tr('Poser une copie (l\'original reste)')})
        if not dlg.exec():
            return
        v = dlg.result_params()
        st.setValue('deplacer/dx', v.dx)
        st.setValue('deplacer/dy', v.dy)
        self.move_by(v.dx, v.dy, v.copy)

    def _toggle_engrave_preview(self, on: bool) -> None:
        self.canvas.engrave_preview = on
        if on and not any(getattr(t, 'width', 0) > 0 for t in self.canvas.doc.tools):
            self.statusBar().showMessage(tr('Aucune largeur d\'outil : la renseigner dans la table des outils'), 6000)
        self.canvas.invalidate()

    def select_similar(self, how: str) -> list:
        """Sélectionne les objets semblables à la sélection : même outil, ou
        même nature et même taille (à 0,01 mm près), dans les calques
        visibles et non verrouillés."""
        sel = list(self.canvas.selection)
        if not sel:
            return []
        tol = 0.01

        def size(it):
            bb = it.bbox()
            return (round((bb[2] - bb[0]) / tol), round((bb[3] - bb[1]) / tol)) if bb else None

        if how == 'tool':
            keys = {it.tool for it in sel}
            match = lambda it: it.tool in keys
        else:
            keys = {(type(it).__name__, size(it)) for it in sel}
            match = lambda it: (type(it).__name__, size(it)) in keys
        out = [it for L in self.canvas.doc.layers if self.canvas.layer_shown(L) and not L.locked
               for it in L.items if it.visible and match(it)]
        self.canvas.select(out)
        self.statusBar().showMessage(tr('{0} objet(s) sélectionné(s)').format(len(out)), 4000)
        return out

    # --- FAO -----------------------------------------------------------------
    def _toggle_cam_panel(self, on: bool) -> None:
        if self.isVisible() and not getattr(self, '_closing', False):
            # retenu d'abord : la disposition d'avant rendue (`Columns._quiet`) remet « Panneau FAO » d'après ce
            # réglage — écrit après, la commande restait cochée, la FAO fermée (un clic de plus pour la rouvrir, 27/11)
            self.settings.setValue('vue/panneau_fao', bool(on))
        if on and not self.dock_paths.isVisible() and getattr(self, '_docks_before_cam', None) is None:
            self._docks_before_cam = self.saveState()    # rendue à la fermeture du panneau FAO
        if not on and getattr(self, '_docks_before_cam', None) is not None:
            state, self._docks_before_cam = self._docks_before_cam, None
            if self.dock_paths.isVisible() and not self.dock_paths.isFloating():
                cols = getattr(self, 'columns', None)    # la disposition d'avant revient (Dimensions compris),
                if cols is not None:                     # telle qu'elle était : pas d'onglet refait (round 1143)
                    hidden = [d for d in cols.docks() if d.isHidden()]
                    cols._quiet(lambda: self.restoreState(state))
                    cols.regroup(hidden)                 # sauf un panneau fermé entre-temps qu'elle remontre seul,
                                                         # hors des onglets : son onglet (demande du 25/11)
                    cols._program_check_soon()           # la fenêtre Programme seule dans sa colonne (relecture 1277)
                else:
                    self.restoreState(state)
        self.dock_cam.setVisible(on)
        self.dock_paths.setVisible(on)
        if on:
            self.dock_cam.raise_()
            self.dock_paths.raise_()
            self.cam_full_height()                       # toute la hauteur de la fenêtre pour les opérations
            cols = getattr(self, 'columns', None)
            if cols is not None:                         # une fois par poste : la palette et les opérations
                cols.fao_opened()                        # laissées à part rendues à leurs onglets (27/11)
            self.cam_panel.refresh()
            self.cam_palette.refresh()

    def duplicate_dialog(self) -> None:
        from ..dialogs import DuplicateDialog
        sel = self.canvas.selection
        bb = self.canvas.selection_bbox()
        if not sel or not bb:
            QMessageBox.information(self, tr('Dupliquer'), tr('Sélectionnez au moins un objet.'))
            return
        pl = self.canvas.doc.plate
        pc = (pl.x + pl.width / 2, pl.y + pl.height / 2) if pl else None
        dlg = DuplicateDialog(self, center=((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2),
                              plate_center=pc, settings=self.settings)
        if dlg.exec():
            self.duplicate(dlg.values())

    def duplicate_scaled_dialog(self, exec_dialog: bool = True, count: int | None = None, rotate: bool = True,
                                equidistant: bool = False) -> list:
        """Duplication homothétique sur une courbe (TypeEdit) : sélection =
        objet de départ, objet de fin, puis la courbe ; rend les copies."""
        from dataclasses import dataclass

        from ...core import duplicate as D
        sel = list(self.canvas.selection)
        curve = sel[-1] if sel else None
        if len(sel) != 3 or not isinstance(curve, Shape) or not curve.path.contours:
            QMessageBox.information(self, tr('Duplication homothétique'),
                                    tr('Sélectionnez l\'objet de départ, l\'objet de fin, puis la courbe.'))
            return []

        @dataclass
        class P:
            count: int = 5
            rotate: bool = True
            equidistant: bool = False
        p = P(int(self.settings.value('dup_homot/n', 5)) if count is None else count, rotate, equidistant)
        if exec_dialog:
            from ..dialogs import ParamsDialog
            p.rotate = self.settings.value('dup_homot/rotation', 'true') in (True, 'true')
            p.equidistant = self.settings.value('dup_homot/equidistant', 'false') in (True, 'true')
            dlg = ParamsDialog(self, tr('Duplication homothétique'), p, {
                'count': tr('Nombre de copies'), 'rotate': tr('Orienter selon la courbe'),
                'equidistant': tr('Copies équidistantes (écart constant entre les copies)')})
            if not dlg.exec():
                return []
            p = dlg.result_params()
            self.settings.setValue('dup_homot/n', p.count)
            self.settings.setValue('dup_homot/rotation', p.rotate)
            self.settings.setValue('dup_homot/equidistant', p.equidistant)
        doc = self.canvas.doc
        new = D.scaled_along(sel[0], sel[1], curve.path.contours[0], max(1, int(p.count)), rotate=p.rotate,
                             equidistant=p.equidistant)
        if not new:
            return []
        home = doc.layer_of(sel[0])
        self.push_undo()
        for c in new:
            doc.add(c, home)
        self.canvas.invalidate()
        self.canvas.select(new)
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} copie(s) créée(s)').format(len(new)), 3000)
        return new

    def _array_tool(self, mode: str, cols: int, rows: int = 1, rotate: bool = True):
        from .. import tools as T
        self.canvas.tool = 'pick_point'
        self.canvas.snap.clear_tracking()
        self.canvas.tool_obj = T.ArrayDragTool(self.canvas, mode, cols, rows, rotate)
        self.canvas.setCursor(self.canvas.tool_obj.cursor)
        return self.canvas.tool_obj

    def _has_selection_to_copy(self, title: str) -> bool:
        if self.canvas.selection:
            return True
        QMessageBox.information(self, title, tr('Sélectionnez d\'abord les objets à dupliquer'))
        return False

    def dup_linear(self, params: dict | None = None):
        """Duplication linéaire (TypeEdit) : colonnes et rangées, original compris, puis le geste. Rend l'outil."""
        if not self._has_selection_to_copy(tr('Duplication linéaire')):
            return None
        p = self._ask('dup_lineaire', tr('Duplication linéaire'),
                      [('cols', int, 3, tr('Colonnes')), ('rows', int, 1, tr('Rangées'))], params=params)
        if p is None:
            return None
        return self._array_tool('linear', int(p['cols']), int(p['rows']))

    def dup_circular(self, params: dict | None = None):
        """Duplication circulaire (TypeEdit) : le nombre d'exemplaires, original compris, puis le geste. Rend l'outil."""
        if not self._has_selection_to_copy(tr('Duplication circulaire')):
            return None
        p = self._ask('dup_circulaire', tr('Duplication circulaire'),
                      [('count', int, 6, tr('Exemplaires (original compris)')), ('rotate', bool, True, tr('Rotation'))],
                      params=params)
        if p is None:
            return None
        return self._array_tool('circular', max(2, int(p['count'])), 1, bool(p['rotate']))

    def array_dialog(self, tool, params: dict | None = None) -> list:
        """F2 pendant une duplication linéaire ou circulaire : les réglages en chiffres ; rend les copies."""
        a, b = tool.down, tool.hover
        if tool.mode == 'circular':
            cx, cy = b if b is not None else tool.center
            if params is None:
                self.settings.setValue('cad/dup_circulaire_f2', {'count': tool.cols, 'rotate': tool.rotate, 'angle': 360.0,
                                                                 'x': cx, 'y': cy})
            p = self._ask('dup_circulaire_f2', tr('Duplication circulaire'),
                          [('count', int, tool.cols, tr('Exemplaires (original compris)')),
                           ('angle', float, 360.0, tr('Angle total (°)')),
                           ('x', float, cx, tr('Centre X (mm)')), ('y', float, cy, tr('Centre Y (mm)')),
                           ('rotate', bool, tool.rotate, tr('Rotation'))], params=params)
            if p is None:
                return []
            v = {'mode': 'circular', 'ci_n': int(p['count']), 'center': (float(p['x']), float(p['y'])),
                 'ci_angle': float(p['angle']), 'rotate': bool(p['rotate'])}
        else:
            sx, sy = tool.steps(a, b) if a is not None and b is not None else (10.0, 10.0)
            if params is None:
                self.settings.setValue('cad/dup_lineaire_f2', {'cols': tool.cols, 'rows': tool.rows, 'dx': sx, 'dy': sy,
                                                               'ox': 0.0, 'oy': 0.0})
            p = self._ask('dup_lineaire_f2', tr('Duplication linéaire'),
                          [('cols', int, tool.cols, tr('Colonnes')), ('rows', int, tool.rows, tr('Rangées')),
                           ('dx', float, sx, tr('Delta X, entre deux colonnes (mm)')),
                           ('dy', float, sy, tr('Delta Y, entre deux rangées (mm)')),
                           ('ox', float, 0.0, tr('Offset X de chaque rangée (mm)')),
                           ('oy', float, 0.0, tr('Offset Y de chaque colonne (mm)'))], params=params)
            if p is None:
                return []
            v = {'mode': 'grid', 'gr_cols': max(1, int(p['cols'])), 'gr_rows': max(1, int(p['rows'])),
                 'gr_dx': float(p['dx']), 'gr_dy': float(p['dy']), 'gr_ox': float(p['ox']), 'gr_oy': float(p['oy'])}
        tool.cancel()
        new = self.duplicate(v)
        self.canvas.toolFinished.emit()
        return new

    def free_copy_dialog(self, tool, params: dict | None = None) -> None:
        """F2 en Duplication libre : où va le point saisi, ou le centre de la sélection, en chiffres."""
        grip = tool.grip()
        if grip is None:
            return
        at = tool.hover if tool.hover is not None else grip
        if params is None:
            self.settings.setValue('cad/dup_libre_f2', {'x': at[0], 'y': at[1]})
        p = self._ask('dup_libre_f2', tr('Duplication libre'),
                      [('x', float, at[0], tr('Position X (mm)')), ('y', float, at[1], tr('Position Y (mm)'))], params=params)
        tool.cancel()
        if p is not None:
            tool.place((float(p['x']), float(p['y'])), grip)

    def interpolate_dialog(self, params: dict | None = None) -> list:
        """Interpoler entre deux objets (Inkscape) : les formes de passage, placées entre les deux ; rend les objets créés."""
        from ...core.morph import interpolate
        sel = list(self.canvas.selection)
        if len(sel) != 2 or not all(isinstance(x, Shape) for x in sel) \
                or len(sel[0].path.contours) != len(sel[1].path.contours):
            QMessageBox.information(self, tr('Interpoler entre deux objets'),
                                    tr('Sélectionnez deux formes de même nombre de contours.'))
            return []
        p = self._ask('interpoler', tr('Interpoler entre deux objets'), [('steps', int, 5, tr('Formes de passage'))], params=params)
        if p is None:
            return []
        n = max(1, int(p['steps']))
        a, b = sel
        new = []
        for k in range(n):
            c = a.clone()
            c.path = interpolate(a.path, b.path, (k + 1) / (n + 1))
            new.append(c)
        self.push_undo()
        layer = self.canvas.doc.layer_of(a) or self.canvas.doc.active_layer
        at = next((i for i, it in enumerate(layer.items) if it is a), len(layer.items) - 1) + 1
        layer.items[at:at] = new
        self.canvas.invalidate()
        self.canvas.select(new)
        self._on_doc_changed()
        return new

    def duplicate(self, v: dict) -> list:
        """Duplique la sélection ; chaque copie va dans le calque de son original."""
        from ...core import duplicate as D
        sel = list(self.canvas.selection)
        doc = self.canvas.doc
        if v['mode'] == 'along':
            curve = sel[-1] if sel else None
            if len(sel) < 2 or not isinstance(curve, Shape) or not curve.path.contours:
                QMessageBox.information(self, tr('Dupliquer'),
                                        tr('Sélectionnez les objets puis, en dernier, la courbe.'))
                return []
            objs = sel[:-1]
            kind = v.get('al_kind', 'along')
            if kind == 'morph' and not (len(objs) == 2 and all(isinstance(x, Shape) for x in objs)
                                        and len(objs[0].path.contours) == len(objs[1].path.contours)):
                QMessageBox.information(self, tr('Dupliquer'), tr('Par déformation : sélectionnez deux formes de même nombre de '
                                                                  'contours, puis la courbe.'))
                return []
            origin = None
            if kind == 'follow':
                from ...core import forms
                marks = [x for x in objs if isinstance(x, Shape) and getattr(forms.spec_of(x), 'kind', '') == 'marker']
                rest = [x for x in objs if not any(x is k for k in marks)]
                if marks and rest:
                    bb = marks[0].bbox()
                    origin, objs = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2), rest
            try:
                new_all = []
                for contour in curve.path.contours:             # plusieurs courbes combinées : sur chacune
                    if kind == 'morph':
                        new_all += D.morph_along(objs[0], objs[1], contour, v['al_n'], rotate=v['al_rot'])
                    elif kind == 'follow':
                        new_all += D.following(objs, contour, v['al_n'], rotate=v['al_rot'], spacing=v.get('al_sp', 0.0),
                                               origin=origin)
                    else:
                        new_all += D.along(objs, contour, v['al_n'], rotate=v['al_rot'], spacing=v.get('al_sp', 0.0))
            except ValueError:
                QMessageBox.information(self, tr('Dupliquer'), tr('Écart trop petit pour la longueur de la courbe '
                                                                  '(plus de {0} copies).').format(D.ALONG_MAX))
                return []
            if not new_all:
                return []
            home = doc.layer_of(objs[0])
            self.push_undo()
            for c in new_all:
                doc.add(c, home)
            self.canvas.invalidate()
            self.canvas.select(new_all)
            self._on_doc_changed()
            self.statusBar().showMessage(tr('{0} copie(s) créée(s)').format(len(new_all)), 3000)
            return new_all
        homes = doc.layers_of(sel)
        new_all = []
        self.push_undo()
        for it, home in zip(sel, homes):
            if v['mode'] == 'linear':
                new = D.linear([it], v['lin_n'], v['lin_dx'], v['lin_dy'])
            elif v['mode'] == 'grid':
                new = D.grid([it], v['gr_cols'], v['gr_rows'], v['gr_dx'], v['gr_dy'], v.get('gr_ox', 0.0), v.get('gr_oy', 0.0))
            else:
                new = D.circular([it], v['ci_n'], v['center'], v['ci_angle'], rotate=v['rotate'])
            for c in new:
                doc.add(c, home)
            new_all.extend(new)
        if not new_all:
            self._undo.pop()
            return []
        self.canvas.invalidate()
        self.canvas.select(sel + new_all)
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} copie(s) créée(s)').format(len(new_all)), 3000)
        return new_all

    def selection_area(self) -> tuple[int, float]:
        """(nombre de contours fermés, surface en mm²) de la sélection ; les
        trous sont déduits à l'intérieur de chaque objet (pair-impair)."""
        from ...core import pathops, progress
        n, total = 0, 0.0
        for leaf in _leaves(self.canvas.selection):
            progress.check()
            p = item_path(leaf)
            if not p:
                continue
            closed = geom.Path([c for c in p.contours if c.closed])
            if closed.contours:
                n += len(closed.contours)
                total += abs(pathops.area(closed))
        return n, total

    def show_area(self) -> None:
        got = self._tracked(tr('Surface'), self.selection_area)
        if got is None:                                  # annulé
            return
        n, total = got
        if not n:
            QMessageBox.information(self, tr('Surface'), tr('Sélectionnez au moins un contour fermé.'))
            return
        QMessageBox.information(self, tr('Surface'), tr('{0} contour(s) fermé(s)\nSurface : {1:.3f} mm²').format(n, total))

    def selection_filter(self, show: bool | None = None):
        """Ouvre ou ferme la fenêtre du filtre de sélection (F9) ; rend la fenêtre."""
        dlg = getattr(self, '_selfilter', None)
        if dlg is None:
            from ..selfilter_dialog import SelectionFilterDialog
            dlg = self._selfilter = SelectionFilterDialog(self)
            dlg.closed.connect(lambda: self._check_quietly('select_filter', False))
        want = (not dlg.isVisible()) if show is None else show
        if want:
            dlg.show()
            dlg.raise_()
        else:
            dlg.hide()
        self._check_quietly('select_filter', want)
        return dlg

    def selection_modes(self, show: bool | None = None):
        """Ouvre ou ferme la fenêtre des modes de sélection ; rend la fenêtre."""
        dlg = getattr(self, '_selmodes', None)
        if dlg is None:
            from ..selmodes_dialog import SelectionModesDialog
            dlg = self._selmodes = SelectionModesDialog(self)
        want = (not dlg.isVisible()) if show is None else show
        if want:
            dlg.show()
            dlg.raise_()
        else:
            dlg.hide()
        self._check_quietly('selection_modes', want)
        return dlg

    def group_reverse(self) -> int:
        """Inverse l'ordre des objets dans les groupes sélectionnés, sous-groupes compris, et des contours dans les objets
        combinés ; rend le nombre de groupes et d'objets inversés."""
        groups = [it for it in self.canvas.selection if isinstance(it, Group)]
        combined = [it for it in self.canvas.selection if isinstance(it, Shape) and len(it.path.contours) > 1]
        if not groups and not combined:
            self.statusBar().showMessage(tr('Sélectionnez un ou plusieurs groupes ou objets combinés.'), 4000)
            return 0
        self.push_undo(tr('Inverser l’ordre dans les groupes'))
        count = 0

        def walk(g: Group) -> None:
            nonlocal count
            g.children.reverse()
            count += 1
            for ch in g.children:
                if isinstance(ch, Group):
                    walk(ch)
        for g in groups:
            walk(g)
        for s in combined:
            s.path = geom.Path(list(reversed(s.path.contours)))
            count += 1
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} groupe(s) inversé(s).').format(count), 5000)
        return count

    def view_light(self, params: dict | None = None):
        """Direction de la lumière de la vue 3D, gardée d'une session à l'autre ; rend les valeurs retenues."""
        from .. import view3d as V3
        params = self._ask('view_light', tr('Éclairage'), [
            ('azimuth', float, V3.LIGHT['azimuth'], tr('Direction, depuis l’axe de la vue (°)')),
            ('elevation', float, V3.LIGHT['elevation'], tr('Hauteur au-dessus du plan (°, jusqu’à 85)'))], params=params)
        if params is None:
            return None
        V3.LIGHT.update(azimuth=float(params['azimuth']) % 360.0, elevation=min(85.0, max(0.0, float(params['elevation']))))
        self.settings.setValue('vue3d/lumiere', [V3.LIGHT['azimuth'], V3.LIGHT['elevation']])
        for view in self.findChildren(V3.View3D):
            view.update()
        return dict(V3.LIGHT)

    def _restore_light(self) -> None:
        from .. import view3d as V3
        got = self.settings.value('vue3d/lumiere', None)
        try:
            V3.LIGHT.update(azimuth=float(got[0]) % 360.0, elevation=min(85.0, max(0.0, float(got[1]))))
        except (TypeError, ValueError, IndexError):      # jamais réglé, ou valeur abîmée : la lumière d'origine
            V3.LIGHT.update(V3.LIGHT_DEFAULT)

    def sort_selection(self, mode: str, *, from_right: bool = False, from_bottom: bool = False) -> int:
        """Classe les objets sélectionnés (ordre du dessin, donc de l'usinage) ; rend le nombre d'objets déplacés. Sans
        sélection, le classement attend le rectangle suivant, dont le premier point donne le coin de départ."""
        from ...core import selsort as SS
        sel = list(self.canvas.selection)
        if not sel and mode != 'inverse':
            self.canvas.sort_armed = mode
            self.statusBar().showMessage(tr('Tracez le rectangle de sélection : son premier point est le départ du classement'),
                                         6000)
            return 0
        if len(sel) < 2:
            self.statusBar().showMessage(tr('Sélectionnez au moins deux objets à classer.'), 4000)
            return 0
        ordered = SS.sort(sel, mode, from_right=from_right, from_bottom=from_bottom)
        self.push_undo(tr('Classement de la sélection'))
        moved = SS.apply_order(self.canvas.doc, ordered)
        self.canvas.selection = ordered
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} objet(s) classé(s) : {1}').format(len(ordered), tr(SS.SORTS[mode])), 4000)
        return moved

    def _check_quietly(self, key: str, on: bool) -> None:
        """Coche une action cochable sans relancer sa commande."""
        a = self.A[key]
        a.blockSignals(True)
        a.setChecked(on)
        a.blockSignals(False)

    def _node_entered(self, on: bool) -> None:
        """Le Mode Point vient d'être pris : le « triggered » qui suit (même
        appui) ne doit pas l'enlever. Marque effacée au tour suivant (une
        entrée par programme n'est pas suivie d'un « triggered »)."""
        if on:
            self._node_just_entered = True
            QTimer.singleShot(0, lambda: setattr(self, '_node_just_entered', False))

    def _point_tab(self) -> int:
        """L'onglet du ruban du Mode Point : l'onglet contextuel de TypeEdit 13, sinon l'onglet montré qui porte le
        bouton Mode Point dans un groupe « Mode Point » ; -1 sans lui."""
        r = getattr(self, 'ribbon', None)
        if r is None or 'tool_node' not in self.A:
            return -1
        for i in range(r.count()):
            if str(r.widget(i).property('te_context') or '') == '1000':
                return i
        node = self.A['tool_node']
        for i in range(r.count()):
            if not r.isTabVisible(i) or r.widget(i).property('te_context'):
                continue
            page = r.page(i)
            for g in page.groups() if page is not None else ():
                if g.title.text() == tr('Mode Point') and any(getattr(b, 'defaultAction', lambda: None)() is node
                                                               for b, _big in list(g._entries) + list(g._origin)):
                    return i                             # (_origin : son bouton rangé ailleurs dans l'onglet)
        return -1

    def _on_tab(self, i: int, action) -> bool:
        r = self.ribbon
        page = r.page(i) if 0 <= i < r.count() else None
        return page is not None and any(getattr(b, 'defaultAction', lambda: None)() is action
                                        for g in page.groups() for b, _big in g._entries)

    def _point_ribbon(self, prev: str, key: str) -> None:
        """Mode Point (demande du 19/11) : en y entrant, son onglet du ruban paraît ; en sortant, l'onglet d'avant
        revient — seulement s'il est toujours sur celui du Mode Point (un autre onglet choisi entre-temps reste) ; un
        onglet contextuel de TypeEdit 13 se referme. Déjà sur son onglet en y entrant : rien à rendre. Un outil de
        l'onglet du Mode Point (Point de départ, Déplacer un contour) le garde. Ruban plié : rien ne change. Réglage
        « Mode Point : montrer son onglet du ruban »."""
        from shiboken6 import isValid
        from ..options import value
        r = getattr(self, 'ribbon', None)
        if r is None or prev == key:
            return
        if getattr(r, 'collapsed', False):
            self._point_back = None
            return
        if key == 'node':
            self._point_back = None
            if not value(self.settings, 'vue/ruban_mode_point'):
                return
            i = self._point_tab()
            if i < 0:
                return
            cur = r.currentIndex()
            ctx = r.widget(i).property('te_context')
            if cur == i:                                 # bouton Mode Point de TypeEdit : son onglet vient de s'ouvrir
                before = getattr(self, '_te_ctx_from', -1) if ctx else -1
                if before == i or not 0 <= before < r.count():
                    return                               # déjà sur son onglet : rien à rendre
            else:
                before = cur
            title = getattr(self, 'text_tab_title', None)
            if title is not None and r.tabText(before) == title:         # Mise en forme, qui va se cacher
                back = getattr(self, '_text_tab_back', -1)
                if 0 <= back < r.count() and back != i:
                    before = back
            self._point_back = (r.widget(before), bool(ctx))
            if ctx:
                for k in range(r.count()):               # les autres onglets contextuels se ferment, comme TypeEdit
                    if r.widget(k).property('te_context') and k != i:
                        r.setTabVisible(k, False)
                r.setTabVisible(i, True)
            r.setCurrentIndex(i)
            return
        back = getattr(self, '_point_back', None)
        if back is None:
            return
        i = self._point_tab()
        if key != 'select' and i >= 0 and self.A.get(f'tool_{key}') is not None                 and self._on_tab(i, self.A[f'tool_{key}']):
            return                                       # un outil de l'onglet du Mode Point : il reste
        self._point_back = None
        if i < 0 or r.currentIndex() != i:
            return
        page, ctx = back
        k = r.indexOf(page) if page is not None and isValid(page) else -1
        if k < 0 or not r.isTabVisible(k):
            k = self._te_main_index() if ctx else -1
        if k >= 0:
            r.setCurrentIndex(k)
        if ctx and r.currentIndex() != i:
            r.setTabVisible(i, False)

    def _toggle_node_mode(self, _checked: bool = False) -> None:
        if getattr(self, '_node_just_entered', False):
            self._node_just_entered = False
            return
        if self.canvas.tool == 'node':
            self.set_tool('select')

    def set_tool(self, key: str) -> None:
        # cocher le bouton de l'outil rappelle set_tool : une seule création de l'outil (l'emporte-pièce et le couteau
        # prennent la sélection en la vidant)
        if getattr(self, '_setting_tool', None) == key:
            return
        if key == 'trim' and self._trim_picked_pieces():   # Maj+T en Mode Point : le morceau ouvert sélectionné
            return
        before, self._setting_tool = getattr(self, '_setting_tool', None), key
        try:
            self._set_tool(key)
        finally:
            self._setting_tool = before

    def _trim_picked_pieces(self) -> bool:
        """Tronquer (Maj+T, jeu TypeEdit) en Mode Point, des points d'un morceau ouvert sélectionnés — un contour fermé
        coupé en deux points (demande du 03/12) : les morceaux ouverts sélectionnés dont les deux bouts sont posés sur
        le reste du dessin (`trim.ends_on`), sans croisement intérieur (`trim.cut_params`), sont retirés tout de suite,
        les autres contours restent, le Mode Point aussi.
        Un pas d'annulation. False (rien de tel : contour fermé, bout libre, tous les contours choisis, onglet tenu par
        l'assistant) : l'outil Tronquer, comme avant."""
        from ...core import trim as TR
        tool = self.canvas.tool_obj
        if type(tool).__name__ != 'NodeTool' or not (tool.sel or tool.hsel) or self.tab_locked():
            return False
        sh = tool.shape()
        if sh is None or sh.locked or not sh.path:
            return False
        cs = list(sh.path.contours)
        picked = {ci for ci, _k in tool.sel} | {ci for ci, _si, _w in tool.hsel}
        picked = {ci for ci in picked if 0 <= ci < len(cs)}
        kept = [c for ci, c in enumerate(cs) if ci not in picked and c.segments]
        if not picked or not kept:
            return False
        rest = self.canvas.other_segments(sh, sh.bbox()) + [x for c in kept for x in c.segments]
        if not all(TR.ends_on(cs[ci], rest) and not TR.cut_params(cs[ci], rest) for ci in picked):
            return False                                 # (croisé à l'intérieur : Tronquer n'en ôterait qu'un bout)
        self.push_undo()
        sh.path = geom.Path([c for ci, c in enumerate(cs) if ci not in picked])
        tool.sel.clear()
        tool.hsel.clear()
        tool.first_node = None
        tool.mark = None
        act = self.A.get(f'tool_{self.canvas.tool}')
        if act is not None and not act.isChecked():     # la touche a coché Tronquer : la coche revient au Mode Point —
            before, self._setting_tool = getattr(self, '_setting_tool', None), self.canvas.tool   # sans le recréer
            last = getattr(self, '_last_cmd', None)      # (le groupe décoche Tronquer ; le pas reste « Tronquer »)
            try:
                act.setChecked(True)
            finally:
                self._setting_tool = before
                if last is not None:
                    self._last_cmd = last
        self.canvas.invalidate([sh])
        self._on_doc_changed()
        self.canvas.selectionChanged.emit()
        self.statusBar().showMessage(tr('{0} morceau(x) ouvert(s) retiré(s)').format(len(picked)), 5000)
        return True

    def _set_tool(self, key: str) -> None:
        from .. import tools as T
        if self.canvas.tool_obj is not None:
            self.canvas.tool_obj.cancel()
        prev = self.canvas.tool
        self.canvas.tool = key
        self.canvas.snap.clear_tracking()               # nouveau mode : points repérés oubliés, pas les marqueurs
        #                                                 posés à la main (22/12 : gardés jusqu'à Échap avec la flèche)
        self.A[f'tool_{key}'].setChecked(True)
        self._point_ribbon(prev, key)
        makers = {'polygon': lambda: T.RadialTool(self.canvas, 'polygon'),
                  'star': lambda: T.RadialTool(self.canvas, 'star'),
                  'spiral': lambda: T.RadialTool(self.canvas, 'spiral'),
                  'polyline': lambda: T.PolylineTool(self.canvas),
                  'bezier': lambda: T.BezierTool(self.canvas), 'arc': lambda: T.ArcTool(self.canvas),
                  'circle3': lambda: T.Circle3Tool(self.canvas), 'zoom': lambda: T.ZoomTool(self.canvas),
                  'arc_center': lambda: T.ArcCenterTool(self.canvas), 'circle2': lambda: T.Circle2Tool(self.canvas),
                  'polygon_edge': lambda: T.PolygonEdgeTool(self.canvas),
                  'ellipse_axis': lambda: T.EllipseAxisTool(self.canvas),
                  'rect3': lambda: T.RectThreeTool(self.canvas),
                  'tan_circle': self._tan_circle_tool,
                  'xline': lambda: T.XLineTool(self.canvas),
                  'center_line': self._center_line_tool,
                  'text': lambda: T.TextTool(self.canvas, self), 'node': lambda: T.NodeTool(self.canvas),
                  'dim': lambda: T.DimensionTool(self.canvas),
                  'dim_arc': lambda: T.DimensionTool(self.canvas, 'arc'),
                  'dim_jogged': lambda: T.DimensionTool(self.canvas, 'rayon_ressaut'),
                  'measure': lambda: T.MeasureTool(self.canvas),
                  'measure_rect': lambda: T.MeasureTool(self.canvas, rect=True),
                  'measure_radius': lambda: T.MeasureRadiusTool(self.canvas),
                  'measure_angle': lambda: T.MeasureAngleTool(self.canvas),
                  'trim': lambda: T.TrimTool(self.canvas, 'trim'),
                  'marker': self._marker_tool,
                  'extend': lambda: T.TrimTool(self.canvas, 'extend'),
                  'axis_v': lambda: T.AxisAlignTool(self.canvas, 'v'),
                  'axis_h': lambda: T.AxisAlignTool(self.canvas, 'h'),
                  'contour_move': lambda: T.ContourMoveTool(self.canvas),
                  'contour_erase': lambda: T.ContourEraseTool(self.canvas),
                  'cut_portion': lambda: T.PortionTool(self.canvas, 'delete'),
                  'portion_segment': lambda: T.PortionTool(self.canvas, 'segment'),
                  'portion_arc': lambda: T.PortionTool(self.canvas, 'arc'),
                  'portion_curve': lambda: T.PortionTool(self.canvas, 'curve'),
                  'portion_angle': lambda: T.PortionTool(self.canvas, 'angle'),
                  'lasso': lambda: T.LassoTool(self.canvas),
                  'sculpt': lambda: T.SculptTool(self.canvas),
                  'align_points': lambda: T.AlignPointsTool(self.canvas),
                  'stretch': lambda: T.StretchTool(self.canvas),
                  'boundary': lambda: (setattr(self.canvas, 'boundary_gap',
                                               float(self.settings.value('dessin/ecart_contour', 0.0) or 0.0)),
                                       T.BoundaryTool(self.canvas))[1],
                  'shape_builder': lambda: T.ShapeBuilderTool(self.canvas),
                  'scale_ref': lambda: T.ScaleRefTool(self.canvas),
                  'fillet2': lambda: T.Fillet2Tool(self.canvas),
                  'chamfer2': lambda: T.Fillet2Tool(self.canvas, chamfer=True),
                  'corners': lambda: T.CornerTool(self.canvas),
                  'liquify': lambda: T.LiquifyTool(self.canvas, self.liquify_params()),
                  'letters': lambda: T.LetterTool(self.canvas, self.text_letters_dialog),
                  'width': lambda: T.WidthTool(self.canvas),
                  'rotate_ref': lambda: T.RotateRefTool(self.canvas),
                  'relief_probe': lambda: T.ReliefProbeTool(self.canvas),
                  'shaper': lambda: T.ShaperTool(self.canvas),
                  'eraser': lambda: T.EraserTool(self.canvas),
                  'punchout': self._punchout_tool,
                  'smooth': lambda: T.SmoothTool(self.canvas, self.smooth_spec(), self._smooth_keep,
                                                 self.smooth_items),
                  'blob': lambda: T.BlobBrushTool(self.canvas),
                  'color_brush': lambda: T.ColorBrushTool(self.canvas, self.color_panel.brush,
                                                          self.color_panel.brush_color),
                  'spline': lambda: T.SplineTool(self.canvas),
                  'sym_ox': lambda: T.SymCurveTool(self.canvas, 'ox'),
                  'sym_oy': lambda: T.SymCurveTool(self.canvas, 'oy'),
                  'sym_both': lambda: T.SymCurveTool(self.canvas, 'both'),
                  'sym_origin': lambda: T.SymCurveTool(self.canvas, 'origin'),
                  'polycurve': lambda: T.PolyCurveTool(self.canvas),
                  'dline': self._dline_tool,
                  'breakline': lambda: T.BreakLineTool(self.canvas),
                  'tabs': lambda: T.TabTool(self.canvas),
                  'leads': lambda: T.LeadTool(self.canvas, self.contour_lead),
                  'knife_line': self._knife_tool,
                  'start_point': lambda: T.StartPointTool(self.canvas, self.set_contour_start),
                  'extend_arc': lambda: T.ExtendArcTool(self.canvas),
                  'dup_free': lambda: T.FreeDuplicateTool(self.canvas, self._ctrl_held())}
        self.canvas.tool_obj = makers[key]() if key in makers else None
        if key in ('dline', 'tan_circle') and self.canvas.tool_obj is None:   # réglages abandonnés
            self.set_tool('select')
            return
        if self.canvas.tool_obj is not None:
            cur = self.canvas.tool_obj.cursor
        else:
            cur = Qt.CursorShape.ArrowCursor if key == 'select' else Qt.CursorShape.CrossCursor
        self.canvas.setCursor(cur)
        self.canvas.update()
        if 'node' in (key, prev) and getattr(self, 'dims', None) is not None:
            self.dims.refresh()                          # F2 : les points choisis en Mode Point, la forme en sortant
        if 'text' in (key, prev):                        # le formulaire du texte : l'onglet Mise en forme
            self._text_context(raise_tab=key == 'text')
        palette = getattr(self, 'color_panel', None)
        if palette is not None and 'color_brush' in (key, prev):
            palette.sync()                               # le panneau Couleur dit ce que fait son pinceau

    def transform_again(self, copy: bool = False) -> bool:
        """Refait la dernière transformation sur la sélection ; `copy` : sur une copie, qui devient la sélection."""
        m = self.canvas.last_transform
        sel = list(self.canvas.selection)
        if m is None:
            self.statusBar().showMessage(tr('Aucune transformation à répéter.'), 5000)
            return False
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez les objets à transformer.'), 5000)
            return False
        if not copy:
            return self.canvas.transform_selection(m)
        self.push_undo(tr('Répéter et copier'))
        clones = []
        for L in self.canvas.doc.layers:
            for i in range(len(L.items) - 1, -1, -1):
                if any(L.items[i] is s for s in sel):
                    c = L.items[i].clone()
                    L.items.insert(i + 1, c)
                    clones.insert(0, c)
        self.canvas.invalidate()
        self.canvas.select(clones)
        if not self.canvas.transform_selection(m, record=False):
            self._undo_step_back()                       # calcul annulé : ni copies, ni pas d'annulation
            self._reselect([it.id for it in sel])        # (le dessin d'avant : ses objets, retrouvés par leur id)
            self._on_doc_changed()
            return False
        self._on_doc_changed()
        return True

    def transform_each(self, params: dict | None = None) -> int:
        """Chaque objet sélectionné bouge autour de lui-même. Rend le nombre d'objets transformés."""
        from ...core.geom import each_matrix
        sel = list(self.canvas.selection)
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez les objets à transformer.'), 5000)
            return 0
        names = [(f'{fx},{fy}', tr(label)) for (fx, fy), label in ReferenceGrid.POINTS]
        p = self._ask('transform_each', tr('Transformer chaque objet'),
                      [('dx', float, 0.0, tr('Déplacement X (mm)')),
                       ('dy', float, 0.0, tr('Déplacement Y (mm)')),
                       ('sx', float, 100.0, tr('Largeur (%)')),
                       ('sy', float, 100.0, tr('Hauteur (%)')),
                       ('angle', float, 0.0, tr('Rotation (°, sens trigonométrique)')),
                       ('anchor', str, '0.5,0.5', tr('Point de référence de chaque objet'))],
                      choices={'anchor': names}, params=params)
        if p is None:
            return 0
        fx, fy = (float(v) for v in str(p['anchor']).split(','))
        sx, sy = float(p['sx']) / 100, float(p['sy']) / 100
        if abs(sx) < 1e-9 or abs(sy) < 1e-9:
            self.statusBar().showMessage(tr('Une échelle nulle écraserait les objets : rien n\'est fait.'), 5000)
            return 0
        ids = {id(s) for s in sel}
        self.push_undo(tr('Transformer chaque objet'))
        done = []
        for L in self.canvas.doc.layers:
            for i, it in enumerate(L.items):
                if id(it) not in ids:
                    continue
                bb = it.bbox()
                if bb:
                    it = L.items[i] = it.transformed(each_matrix(bb, float(p['dx']), float(p['dy']), sx, sy,
                                                                 float(p['angle']), fx, fy))
                done.append(it)
        self.canvas.invalidate()
        self.canvas.select(done)
        self._on_doc_changed()
        return len(done)

    def rotate_dialog(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        bb = self.canvas.selection_bbox()
        if not bb:
            return
        a, ok = QInputDialog.getDouble(self, tr('Rotation'), tr('Angle (°, sens trigonométrique)'),
                                       float(self.settings.value('rotation/angle', 15.0)), -360, 360, 3)
        if ok and abs(a) > 1e-12:
            self.settings.setValue('rotation/angle', a)
            self.canvas.transform_selection(Affine.rotation(a, ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)))
