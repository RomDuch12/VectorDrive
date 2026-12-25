"""Fenêtre principale : couteau, flèches, graduations, nettoyage, arcs, lissage, emporte-pièce.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `CleanupMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import copy

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from ...core import geom
from ...core.document import Group, Shape, Text, new_id
from ...core.geom import Affine
from ..canvas import _leaves
from ...i18n import tr


class CleanupMixin:
    """Méthodes de la fenêtre principale : couteau, flèches, graduations, nettoyage, arcs, lissage, emporte-pièce."""

    def knife(self) -> int:
        """Couteau : formes fermées de la sélection coupées par le dernier
        objet sélectionné (qui reste) ; rend le nombre de morceaux."""
        sel = list(self.canvas.selection)
        if len(sel) < 2:
            self._say_tool(tr('Couteau'), tr('Sélectionnez les formes à couper puis, en dernier, le trait qui les coupe.'))
            return 0
        blade = sel[-1]
        bpath = blade.path if isinstance(blade, Shape) else None
        if bpath is None or not bpath.contours:
            self._say_tool(tr('Couteau'), tr('Le dernier objet sélectionné doit être un trait ou une forme.'))
            return 0
        targets = [s for s in sel[:-1] if isinstance(s, Shape) and any(c.closed for c in s.path.contours)]
        return self._knife_cut(targets, bpath)

    def _knife_targets(self, a, b, closing: bool) -> list:
        """Les formes choisies, sinon toutes celles visibles, dont la boîte touche le trait a-b."""
        lo = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        pool = list(_leaves(self.canvas.selection)) if self.canvas.selection else \
            [leaf for L in self.canvas.doc.layers if self.canvas.layer_shown(L) and not L.locked for it in L.items
             if it.visible and not it.locked for leaf in _leaves([it])]
        targets = []
        for s in pool:
            bb = s.bbox() if isinstance(s, Shape) else None
            if bb and (not closing or any(c.closed for c in s.path.contours)) and \
                    not (bb[2] < lo[0] or bb[0] > lo[2] or bb[1] > lo[3] or bb[3] < lo[1]):
                targets.append(s)
        return targets

    def knife_marks(self, a, b, closing: bool = False) -> list:
        """Les points où le trait couperait, pour les montrer pendant le geste (rien au-delà de 200 contours)."""
        from ...core import geom as G, knife as KN
        if G.dist(a, b) < 1e-9:
            return []
        targets = self._knife_targets(a, b, closing)
        if sum(len(s.path.contours) for s in targets) > 200:
            return []
        bpath = G.Path([G.polyline([a, b])])
        return [q for s in targets for q in KN.points_along(s.path, bpath)]

    def knife_line(self, a, b, closing: bool = False) -> int:
        """Couper un contour (TypeEdit) : les formes choisies, sinon toutes celles que le trait a-b touche, ouvertes à
        chaque intersection ; `closing` : les formes fermées sont refermées le long du trait. Rend le nombre de morceaux."""
        from ...core import geom as G, knife as KN
        if G.dist(a, b) < 1e-9:
            return 0
        bpath = G.Path([G.polyline([a, b])])
        targets = self._knife_targets(a, b, closing)
        if closing:
            return self._knife_cut(targets, bpath)
        cuts = [(s, *KN.open_along(s.path, bpath)) for s in targets]
        cuts = [x for x in cuts if x[1] is not None]
        if not cuts:
            self.statusBar().showMessage(tr('Le trait ne coupe aucun contour'), 5000)
            return 0
        self.push_undo()
        for s, path, _n in cuts:
            s.path = path
        self.canvas.invalidate()
        self._on_doc_changed()
        n = sum(x[2] for x in cuts)
        self.statusBar().showMessage(tr('{0} morceau(x)').format(n), 5000)
        return n

    def _knife_parts(self, targets: list, bpath) -> tuple:
        """({id(forme) : morceaux}, nombre de morceaux) des formes que le trait coupe en plusieurs morceaux."""
        from ...core import knife as KN
        new, n = {}, 0
        for s in targets:
            parts = KN.cut(s.path, bpath)
            if len(parts) > 1:
                pieces = []
                for p in parts:
                    c = copy.copy(s)
                    c.path = p
                    c.id = new_id()
                    pieces.append(c)
                new[id(s)] = pieces
                n += len(pieces)
        return new, n

    def _knife_cut(self, targets: list, bpath) -> int:
        new, n = self._knife_parts(targets, bpath)
        if not new:
            self.statusBar().showMessage(tr('Le trait ne traverse aucune forme de part en part'), 5000)
            return 0
        self.push_undo()
        self._knife_apply(new)
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} morceau(x)').format(n), 5000)
        return n

    def _knife_apply(self, new: dict, select: bool = True) -> None:
        """Les formes coupées remplacées par leurs morceaux, à leur place (dans leur groupe aussi) ; leurs opérations
        suivent."""
        from ...core.combine import traced
        cut = [leaf for L in self.canvas.doc.layers for leaf in traced(L.items) if id(leaf.source) in new]
        before = self._ops_before([leaf.source for leaf in cut])
        def swap(items: list) -> tuple:                 # aussi dans les groupes : un morceau y reste
            kept, touched = [], False
            for it in items:
                if id(it) in new:
                    kept.extend(new[id(it)])
                    touched = True
                    continue
                if isinstance(it, Group):
                    it.children, inner = swap(it.children)
                    touched = touched or inner
                kept.append(it)
            return kept, touched
        made = {id(x) for pieces in new.values() for x in pieces}
        shown = []
        for L in self.canvas.doc.layers:
            L.items = swap(L.items)[0]
            shown += [it for it in L.items
                      if id(it) in made or (isinstance(it, Group) and any(id(x) in made for x in _leaves([it])))]
        self._ops_follow(before, {x.id: [leaf] for leaf in cut for x in new[id(leaf.source)]}, lost=True)
        if select:
            self.canvas.select(shown)

    def remove_aligned_points(self) -> None:
        from ...core.shapes import merge_collinear
        self._shapes_op(tr('Points alignés retirés'), lambda p: merge_collinear(p, 0.001))

    def convert_curves(self, params: dict | None = None) -> None:
        """Convertir des courbes (TypeEdit) : le cercle, l'ellipse ou le rectangle le plus proche, seulement sur la sélection."""
        from ...core import fitshape as FS
        if not self.canvas.selection:
            self.statusBar().showMessage(tr('Sélectionnez les courbes à convertir.'), 5000)
            return
        p = self._ask('convertir_courbes', tr('Convertir des courbes'), [('kind', str, 'cercle', tr('Convertir'))],
                      choices={'kind': [('cercle', tr('En cercle')), ('ellipse', tr('En ellipse')),
                                        ('rectangle', tr('En rectangle'))]}, params=params)
        if p is not None:
            self._shapes_op(tr('Courbes converties'), lambda path: FS.convert(path, p['kind']))

    def convert_to_circles(self) -> None:
        from ...core.shapes import to_circles
        self._shapes_op(tr('Contours devenus des cercles'), lambda p: to_circles(p, 0.02))

    ARROW_LABELS = {'length': 'Longueur (mm)', 'shaft_width': 'Épaisseur du corps (mm)',
                    'head_length': 'Longueur de la pointe (mm)', 'head_width': 'Largeur de la pointe (mm)',
                    'double': 'Pointe aux deux bouts', 'angle': 'Orientation (°, 0 = vers la droite)'}

    def new_arrow(self) -> None:
        """Flèche (standard, orthogonale, filaire ; simple ou double), éditable ensuite : son type, puis à la souris ;
        Ctrl+clic : tout de suite en chiffres."""
        from PySide6.QtWidgets import QInputDialog

        from .. import form_dialog as FD
        from .. import tools as T
        if self._ctrl_held():
            self.create_form('arrow')
            return
        spec = FD.defaults(self.settings, 'arrow')
        keys = ['standard', 'orthogonale', 'filaire']
        labels = [tr('Standard'), tr('Orthogonale'), tr('Filaire')]
        at = keys.index(spec.style) if spec.style in keys else 0
        label, ok = QInputDialog.getItem(self, tr('Type de flèche'), tr('Type de flèche'), labels, at, False)
        if not ok:
            return
        spec.style = keys[labels.index(label)]
        FD.save_defaults(self.settings, spec)
        self.canvas.tool = 'pick_point'
        self.canvas.snap.clear_tracking()
        self.canvas.tool_obj = T.ArrowTool(self.canvas, spec, lambda: self.create_form('arrow'))
        self.canvas.setCursor(self.canvas.tool_obj.cursor)

    @staticmethod
    def _is_dim(item) -> bool:
        from ...core import dims
        return dims.dim_of(item) is not None

    @staticmethod
    def _is_form(item) -> bool:
        from ...core import forms
        return forms.spec_of(item) is not None

    GRADUATION_LABELS = {
        'divisions': 'Nombre de pas', 'step': 'Pas (mm)', 'major_every': 'Grand trait tous les',
        'medium_every': 'Trait moyen tous les', 'major_len': 'Longueur grand trait (mm)',
        'medium_len': 'Longueur trait moyen (mm)', 'minor_len': 'Longueur petit trait (mm)',
        'tick_width': 'Épaisseur (0 = trait)', 'baseline': 'Trait de base', 'numbers': 'Numéroter',
        'value_from': 'Premier nombre', 'value_step': 'Écart entre deux nombres', 'decimals': 'Décimales',
        'text_height': 'Hauteur des nombres (mm)', 'text_gap': 'Écart traits / nombres (mm)', 'font': 'Police',
        'vernier': 'Vernier : divisions (0 = sans)', 'vernier_gap': 'Écart règle / vernier (mm)',
        'label_angle': 'Chiffres inclinés de (°, 90 : perpendiculaires aux traits)',
        'labels_below': 'Chiffres sous la règle'}

    def _graduation_dialog(self, spec):
        from ..dialogs import ParamsDialog
        dlg = ParamsDialog(self, tr('Règle graduée'), spec, {k: tr(v) for k, v in self.GRADUATION_LABELS.items()})
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        spec.step = max(0.001, spec.step)
        spec.divisions = max(1, int(spec.divisions))
        return spec

    def new_graduation(self) -> None:
        from ...core import graduation as GR
        spec = self._graduation_dialog(GR.GraduationSpec())
        if spec is None:
            return
        cx, cy = self._view_center()
        origin = (cx - spec.divisions * spec.step / 2, cy)
        self._add_items([GR.build(spec, origin, self.canvas.current_tool_index)])

    def edit_graduation(self, g: Group) -> None:
        from ...core import graduation as GR
        d = dict(g.extra['graduation'])
        origin = tuple(d.pop('origin', (0.0, 0.0)))
        angle = float(d.pop('angle', 0.0) or 0.0)
        spec = self._graduation_dialog(GR.GraduationSpec.from_dict(d))
        if spec is None:
            return
        new = GR.build(spec, origin, g.tool)
        if angle:                                        # la règle avait été tournée
            new = new.transformed(Affine.rotation(angle, origin))
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def overkill(self) -> float:
        """Nettoyer les superpositions (core.overkill) : les formes droites
        choisies, par outil, remplacées par leurs traits fusionnés ; rend la
        longueur retirée (mm)."""
        from ...core import overkill as OK
        shapes = [s for s in self.canvas.selection if isinstance(s, Shape) and OK.straight_only(s.path)]
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des formes faites de traits droits.'), 5000)
            return 0.0
        by_tool: dict = {}
        for s in shapes:
            by_tool.setdefault(s.tool, []).append(s)
        new, removed = [], 0.0
        for tool, group in by_tool.items():
            path, r = OK.overkill([s.path for s in group])
            removed += r
            if path.contours:
                new.append(Shape(path=path, tool=tool))
        if removed <= 1e-6:
            self.statusBar().showMessage(tr('Aucune superposition.'), 5000)
            return 0.0
        keep = [it for it in self.canvas.selection if it not in shapes]
        self.canvas.selection = shapes
        self._replace_selection(new)
        if keep:
            self.canvas.select(new + keep)
        self.statusBar().showMessage(tr('{0} mm de traits superposés retirés').format(f'{removed:.2f}'), 6000)
        return removed

    def remove_loops_dialog(self, params: dict | None = None) -> None:
        from dataclasses import dataclass
        from ...core import parallel
        from ...core.geom import Path as _P
        from ..dialogs import ParamsDialog
        if not self._selected_shapes():
            QMessageBox.information(self, tr('Gomme à boucles'), tr('Sélectionnez au moins un objet.'))
            return

        @dataclass
        class Spec:
            max_len: float = float(self.settings.value('boucles/longueur', 0.0))
            by: str = str(self.settings.value('boucles/critere', 'longueur') or 'longueur')
            separate: bool = self.settings.value('boucles/separer', 'false') in (True, 'true')
        # TypeEdit : les derniers réglages, sans fenêtre ; Ctrl ou premier usage : la fenêtre
        if params is None and (self._ctrl_on('remove_loops') or not self.settings.contains('boucles/longueur')):
            dlg = ParamsDialog(self, tr('Gomme à boucles'), Spec(),
                               {'max_len': tr('Taille maximale d\'une boucle (mm, 0 = toutes)'),
                                'by': tr('Taille mesurée'),
                                'separate': tr('Séparer les boucles du contour (sinon les supprimer)')},
                               choices={'by': [('longueur', tr('Longueur de la boucle')),
                                               ('encombrement', tr('Encombrement (diagonale de la boîte)'))]})
            if not dlg.exec():
                return
            spec = dlg.result_params()
        else:
            spec = Spec(**(params or {}))
        L = max(0.0, spec.max_len)
        self.settings.setValue('boucles/longueur', L)
        self.settings.setValue('boucles/critere', spec.by)
        self.settings.setValue('boucles/separer', bool(spec.separate))
        lim = L if L > 0 else float('inf')

        def work(p):
            out = []
            for c in p.contours:
                loops = [] if spec.separate else None
                out.append(parallel.remove_loops(c, lim, spec.by, loops))
                out += loops or []
            return _P(out)
        self._fit_selection(tr('Gomme à boucles'), work)

    def punch_items(self) -> None:
        """Poinçonner : la forme fermée sélectionnée en premier (ou, si le premier n'est pas fermé, en dernier) troue les
        autres objets sélectionnés ; elle reste en place. Ctrl : le type de perforage."""
        frame, targets = self._frame_in(list(self.canvas.selection))
        if frame is None:
            self._say_tool(tr('Poinçonner'), tr('Sélectionnez la forme fermée qui troue, puis les objets à trouer.'))
            return
        options = self._cut_options(False)
        if options is not None:
            self._region_cut(targets, frame, keep_inside=False, mode=options[0], keep_frame=options[1])

    def _region_cut(self, targets, frame, *, keep_inside: bool, mode: str = 'standard', keep_frame: bool = True) -> None:
        """Coupe des objets par une forme fermée quelconque : traits coupés exactement à son bord, surfaces (remplies, textes)
        par booléen. `mode` : 'standard' ; 'strict' retire ce qui touche le cadre ; 'touching' le garde entier."""
        from ...core import punch as PU
        region = self._closed_path(frame)
        changed = removed = 0

        def side(contour) -> str:
            r = PU.cut(geom.Path([contour]), region, False, keep_inside)
            return 'kept' if r is None else 'other' if not r.contours else 'touch'

        def whole(it):
            """Sans couper : un trait se juge contour par contour, une surface ou un texte d'un seul bloc."""
            nonlocal changed, removed
            allowed = ('kept',) if mode == 'strict' else ('kept', 'touch')
            if isinstance(it, Shape) and not it.filled:
                kept = [c for c in it.path.contours if side(c) in allowed]
                if len(kept) == len(it.path.contours):
                    return it
                if not kept:
                    removed += 1
                    return None
                changed += 1
                s = copy.copy(it)
                s.path = geom.Path(kept)
                return s
            path = it.path if isinstance(it, Shape) else it.outline if isinstance(it, Text) else None
            if not path:
                return it
            sides = {side(c) for c in path.contours}
            if sides == {'other'} or (mode == 'strict' and sides != {'kept'}):
                removed += 1
                return None
            return it

        def cut(it):
            nonlocal changed, removed
            if isinstance(it, Group):
                ch = [x for x in (cut(c) for c in it.children) if x is not None]
                if not ch:
                    return None
                g = copy.copy(it)
                g.children = ch
                return g
            if mode != 'standard':
                return whole(it)
            if isinstance(it, Shape):
                p = PU.cut(it.path, region, it.filled, keep_inside)
                if p is None:
                    return it
                if not p.contours:
                    removed += 1
                    return None
                changed += 1
                s = copy.copy(it)
                s.path = p
                return s
            if isinstance(it, Text) and it.outline:
                p = PU.cut(it.outline, region, True, keep_inside)
                if p is None:
                    return it
                if not p.contours:
                    removed += 1
                    return None
                changed += 1
                return Shape(path=p, filled=True, tool=it.tool)
            return it                                        # images : laissées telles quelles
        from ...core import progress as P
        from ..progress import Cancelled, run

        def work():
            out = {}
            for i, it in enumerate(targets):
                P.step(i, len(targets), 'Objet {0} sur {1}')
                r = cut(it)
                out[id(it)] = [r] if r is not None else []
            return out
        try:
            rep = run(self, tr('Rogner') if keep_inside else tr('Poinçonner'), work)
        except Cancelled:
            return
        if not changed and not removed and keep_frame:
            self.statusBar().showMessage(tr('Rien ne dépasse.') if keep_inside else tr('Rien à poinçonner.'), 4000)
            return
        self.push_undo()
        rep[id(frame)] = [frame] if keep_frame else []
        out = self._replace_in_layers(list(targets) + [frame], rep)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        msg = tr('{0} objet(s) rogné(s), {1} retiré(s)') if keep_inside else tr('{0} objet(s) poinçonné(s), {1} retiré(s)')
        self.statusBar().showMessage(msg.format(changed, removed), 6000)

    # --- arcs et segments -------------------------------------------------------------
    def arcs_dialog(self) -> None:
        from dataclasses import dataclass
        from ...core import biarc
        from ..dialogs import ParamsDialog
        if not self.canvas.selection:
            QMessageBox.information(self, tr('Arcs et segments'), tr('Sélectionnez au moins un objet.'))
            return

        @dataclass
        class ArcSpec:
            tolerance: float = float(self.settings.value('arcs/tolerance', 0.01))
        dlg = ParamsDialog(self, tr('Arcs et segments'), ArcSpec(), {'tolerance': tr('Écart maximal (mm)')})
        if not dlg.exec():
            return
        tol = max(1e-4, dlg.result_params().tolerance)
        self.settings.setValue('arcs/tolerance', tol)
        from ...core import progress as P
        from ..progress import Cancelled, run
        shapes = self._selected_shapes()

        def work():
            out = []
            for i, s in enumerate(shapes):
                P.step(i, len(shapes), 'Objet {0} sur {1}')
                c = copy.copy(s)
                c.path = biarc.to_arcs(s.path, tol)
                out.append(c)
            return out
        try:
            before = sum(biarc.stats(s.path)['autres'] for s in shapes)
            new = run(self, tr('Arcs et segments'), work)
        except Cancelled:
            return
        if self._nothing_changed(new):
            return
        st = {'droites': 0, 'arcs': 0, 'autres': 0}
        for s in new:
            for k, v in biarc.stats(s.path).items():
                st[k] += v
        self._replace_selection(new, one=self._selected_leaves())
        self.statusBar().showMessage(tr('{0} courbe(s) remplacée(s) : {1} arc(s), {2} droite(s)').format(
            before, st['arcs'], st['droites']), 8000)

    APPROX_LABELS = {'tolerance': 'Écart maximal (mm)', 'corner': 'Angle vif au-delà de (°)',
                     'curves': 'Ré-ajuster aussi les courbes existantes'}

    SEGMENT_LABELS = {'tolerance': 'Écart maximal (mm)', 'max_len': 'Longueur maximale d\'un segment (mm, 0 = libre)',
                      'lines_too': 'Découper aussi les droites'}

    def _fit_params(self, kind: str):
        """Réglages d'approximation ('approx') ou de segmentation ('segment')."""
        from dataclasses import dataclass
        from ..dialogs import ParamsDialog
        s = self.settings
        if kind == 'approx':
            @dataclass
            class Spec:
                tolerance: float = float(s.value('approximation/ecart', 0.01))
                corner: float = float(s.value('approximation/angle', 35.0))
                curves: bool = s.value('approximation/courbes', 'true') in (True, 'true')
            labels, title = self.APPROX_LABELS, tr('Approximation')
        else:
            @dataclass
            class Spec:
                tolerance: float = float(s.value('segmentation/ecart', 0.01))
                max_len: float = float(s.value('segmentation/longueur', 0.0))
                lines_too: bool = s.value('segmentation/droites', 'false') in (True, 'true')
            labels, title = self.SEGMENT_LABELS, tr('Segmentation')
        dlg = ParamsDialog(self, title, Spec(), {k: tr(v) for k, v in labels.items()})
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        spec.tolerance = max(1e-4, spec.tolerance)
        if kind == 'approx':
            for k, v in (('ecart', spec.tolerance), ('angle', spec.corner), ('courbes', spec.curves)):
                s.setValue(f'approximation/{k}', v)
        else:
            spec.max_len = max(0.0, spec.max_len)
            for k, v in (('ecart', spec.tolerance), ('longueur', spec.max_len), ('droites', spec.lines_too)):
                s.setValue(f'segmentation/{k}', v)
        return spec

    def _nothing_changed(self, new: list) -> bool:
        """Les formes choisies, refaites en `new`, sont restées les mêmes (un texte, lui, devient une forme) : dit, et
        aucun pas de Défaire."""
        from ...core.combine import same_shape
        old = self._selected_leaves()
        if not old or len(old) != len(new) or not all(same_shape(a, b) for a, b in zip(old, new)):
            return False
        self.statusBar().showMessage(tr('Rien à changer.'), 4000)
        return True

    def _fit_selection(self, title: str, fn, together: bool = False) -> None:
        """Chaque forme choisie remplacée par `fn(tracé)` (`together` : `fn` prend tous les tracés d'un
        coup) ; ses opérations suivent, à vérifier si des contours
        s'ajoutent, disparaissent, s'ouvrent ou se ferment (trait double, trous retirés)."""
        shapes = self._selected_shapes()
        if not shapes:
            QMessageBox.information(self, title, tr('Sélectionnez au moins un objet.'))
            return
        from ...core import progress as P
        from ..progress import Cancelled, run

        def work():
            out = []
            made = fn([s.path for s in shapes]) if together else None
            for i, s in enumerate(shapes):
                P.step(i, len(shapes), 'Objet {0} sur {1}')
                c = copy.copy(s)
                c.path = fn(s.path) if made is None else made[i]
                out.append(c)
            return out
        before = sum(s.path.segment_count() for s in shapes)
        try:
            new = run(self, title, work)
        except Cancelled:
            return
        if self._nothing_changed(new):
            return
        check = any([c.closed for c in a.path.contours] != [c.closed for c in b.path.contours]
                    for a, b in zip(shapes, new))
        self._replace_selection(new, one=self._selected_leaves(), check=check)
        self.statusBar().showMessage(tr('{0} : {1} segment(s) → {2}').format(
            title, before, sum(s.path.segment_count() for s in new)), 8000)

    def approximate_dialog(self) -> None:
        from ...core import fitcurve
        if not self._selected_shapes():
            QMessageBox.information(self, tr('Approximation'), tr('Sélectionnez au moins un objet.'))
            return
        spec = self._fit_params('approx')
        if spec is not None:
            self._fit_selection(tr('Approximation'),
                                lambda p: fitcurve.approximate(p, spec.tolerance, spec.corner, spec.curves))

    def smooth_curve_dialog(self, params: dict | None = None):
        """Courbe lisse (demande du 18/11 : « approximation courbe Cinfini d'un contour (parametrable user) ») : les
        contours choisis remplacés par une courbe lisse qui les approche (filtrée C∞, tracée en B-spline cubique : à
        courbure continue). Rend l'écart maxi au contour d'origine (mm),
        None si rien n'est fait. `params` : réponses données d'avance (essais)."""
        shapes = self._selected_shapes()
        if not shapes:
            QMessageBox.information(self, tr('Courbe lisse'), tr('Sélectionnez au moins un objet.'))
            return None
        p = self._ask('courbe_lisse', tr('Courbe lisse'), self._smooth_fields(), params=params)
        if p is None:
            return None
        return self._smooth_selection(self._smooth_clean(p))

    SMOOTH_DEFAULT = {'length': 2.0, 'sharpness': 1.0, 'tolerance': 0.01}

    def _smooth_fields(self) -> list:
        d = self.SMOOTH_DEFAULT
        return [('length', float, d['length'], tr('Longueur de lissage (mm de tracé) : les détails au tracé plus court s’effacent')),
                ('sharpness', float, d['sharpness'], tr('Netteté (1 : doux ; jusqu’à 4 : forme mieux gardée, légères ondulations près des coins)')),
                ('tolerance', float, d['tolerance'], tr('Écart de tracé des courbes (mm)'))]

    @staticmethod
    def _smooth_clean(p: dict) -> dict:
        """Les réglages du lissage dans leurs bornes."""
        return {'length': max(0.0, float(p['length'])), 'sharpness': min(4.0, max(1.0, float(p['sharpness']))),
                'tolerance': max(1e-4, float(p['tolerance']))}

    def smooth_spec(self) -> dict:
        """Les réglages retenus du lissage C∞ (outil et Courbe lisse…, les mêmes)."""
        return self._smooth_clean({k: self._cad_value('courbe_lisse', k, d) for k, d in self.SMOOTH_DEFAULT.items()})

    def _smooth_keep(self, spec: dict) -> None:
        """Les réglages changés dans l'outil ([ ] et Tab) : retenus."""
        self.settings.setValue('cad/courbe_lisse', self._smooth_clean(spec))

    def smooth_settings(self, params: dict | None = None):
        """Clic droit sur Lissage C∞ ou Courbe lisse… (demande du 24/11 : « Outil lissage c-infini paramétrable ») :
        longueur de lissage, netteté, écart de tracé, retenus sans rien lisser ; l'outil pris les suit. Rend les
        réglages ou None."""
        self.settings.setValue('cad/courbe_lisse', self.smooth_spec())     # ceux de [ ] et Tab proposés
        p = self._ask('courbe_lisse', tr('Lissage C∞'), self._smooth_fields(), params=params)
        if p is None:
            return None
        out = self._smooth_clean(p)
        self.settings.setValue('cad/courbe_lisse', out)
        tool = getattr(self.canvas, 'tool_obj', None)
        if hasattr(tool, 'set_spec') and type(tool).__name__ == 'SmoothTool':
            tool.set_spec(out)
        return out

    def smooth_items(self, items: list, spec: dict) -> int:
        """L'outil Lissage C∞ : `items` remplacés par leur courbe lisse (un pas d'annulation) ; rend le nombre de
        formes lissées."""
        if not items:
            return 0
        was = list(self.canvas.selection)
        inside = all(any(x is y for y in was) for x in items)
        self.canvas.select(list(items))
        worst, n = None, 0
        try:
            worst = self._smooth_selection(self._smooth_clean(spec))
            n = 0 if worst is None else len(self._selected_shapes())
        finally:
            def live(x):
                return any(x is y for L in self.canvas.doc.layers for y in L.items)
            if not inside or worst is None:              # une forme hors de la sélection (ou rien de fait) : la
                self.canvas.select([x for x in was if live(x)])                  # sélection d'avant reste
            else:                                        # les formes lissées, et le reste de la sélection d'avant
                new = list(self.canvas.selection)        # (groupes, textes, images)
                self.canvas.select(new + [x for x in was if live(x) and not any(x is y for y in new)])
        return n

    #: données d'une forme qui ne valent plus pour son tracé lissé (forme paramétrée, cotes, objet TypeEdit d'origine,
    #: coins réglables, pontets, départs et entrées posés à la main)
    SMOOTH_DROP = ('forme', 'corners', 'cote', 'vnd_obj', 'vnd_shift', 'vnd_moved', 'tabs_xy', 'start_xy', 'lead_xy',
                   'open_start')

    def _smooth_selection(self, p: dict):
        """Les formes choisies remplacées par leur courbe lisse ; rend l'écart maxi (mm), None si rien n'est fait."""
        from ...core import curvefit
        shapes = self._selected_shapes()
        if not shapes:
            return None
        length, sharp, tol = p['length'], p['sharpness'], p['tolerance']
        fit = tol if self.points_tolerance() > 0 else 0.0  # points minimaux (F10 › Dessin) : à l'écart de tracé
        before = [s.path for s in shapes]
        report: dict = {}
        self._fit_selection(tr('Courbe lisse'), lambda paths: curvefit.smooth_paths(
            paths, length, sharp, tol, fit, report), together=True)
        after = [s.path for s in self._selected_shapes()]
        if len(after) != len(before) or all(a is b for a, b in zip(after, before)):
            return None                                  # abandonné
        for s in self._selected_shapes():                # (un dict neuf : celui d'avant reste à l'annulation)
            if isinstance(s.extra, dict) and any(k in s.extra for k in self.SMOOTH_DROP):
                s.extra = {k: v for k, v in s.extra.items() if k not in self.SMOOTH_DROP}
        worst = float(report.get('deviation', 0.0))
        self.statusBar().showMessage(tr('Courbe lisse : écart maxi {0} mm au contour d’origine, {1} segment(s)').format(
            f'{worst:.3f}'.replace('.', ','), sum(a.segment_count() for a in after)), 10000)
        return worst

    PUNCHOUT_DEFAULT = {'kind': 'segment', 'length': 5.0, 'width': 10.0, 'height': 5.0, 'diameter': 5.0, 'angle': 0.0,
                        'open_closed': False}

    def punchout_spec(self) -> dict:
        """Les réglages retenus de l'emporte-pièce (forme et tailles)."""
        from ...core import punchtool as PT
        out = dict(self.PUNCHOUT_DEFAULT)
        last = self.settings.value('cad/emporte_piece', None)
        if isinstance(last, dict):
            for k, v in last.items():
                if k == 'kind' and v in PT.KINDS:
                    out[k] = v
                elif k == 'open_closed':                 # (un .ini rend 'true' / 'false')
                    out[k] = v if isinstance(v, bool) else str(v).strip().lower() in ('1', 'true', 'yes', 'oui')
                elif k in out and k != 'kind':
                    try:
                        out[k] = float(v)
                    except (TypeError, ValueError):
                        pass
        for k in ('length', 'width', 'height', 'diameter'):
            out[k] = max(0.01, out[k])
        return out

    def _punchout_keep(self, spec: dict) -> None:
        """Les réglages changés au clavier dans l'outil (Tab, [ et ]) : retenus (la forme pointeur à part)."""
        plain = {k: v for k, v in spec.items() if k in self.PUNCHOUT_DEFAULT}
        self.settings.setValue('cad/emporte_piece', dict(self.punchout_spec(), **plain))
        if spec.get('stamp') is not None:
            self._remember_stamp(spec['stamp'])

    #: la dernière forme prise pour emporte-pièce (réglage : son tracé en JSON)
    STAMP_KEY = 'cad/emporte_piece_forme'

    def _remember_stamp(self, stamp) -> None:
        import json
        from ...io import native
        self.settings.setValue(self.STAMP_KEY, json.dumps(native._path_out(stamp)))

    def last_stamp(self):
        """La dernière forme prise pour emporte-pièce (« mémoire du dernier »), None : aucune."""
        import json
        from ...io import native
        raw = self.settings.value(self.STAMP_KEY, '')
        try:
            return native._path_in(json.loads(raw)) if raw else None
        except (TypeError, ValueError, KeyError, IndexError):
            return None

    def _stamp_pick(self, closed_only: bool):
        """(forme pointeur, objet source, autres objets sélectionnés) d'après la sélection : la première forme
        sélectionnée ; None si elle n'en donne pas."""
        from ...core import punchtool as PT
        sel = list(self.canvas.selection)
        if not sel:
            return None
        first = sel[0]
        path = self._closed_path(first) if closed_only else \
            geom.Path([c for s in _leaves([first]) if isinstance(s, Shape) for c in s.path.contours])
        stamp = PT.stamp_of(path, closed_only)
        return (stamp, first, sel[1:]) if stamp is not None else None

    def _punchout_tool(self):
        """L'emporte-pièce : pris avec une sélection dont la première forme est fermée, elle devient le pointeur
        (retenue pour la prochaine fois) et coupe les autres objets sélectionnés, sinon tout le dessin ; sans, les
        réglages retenus (la dernière forme si c'est la forme qui était choisie)."""
        from .. import tools as T
        spec = self.punchout_spec()
        skip, among = (), None
        got = None if getattr(self, '_punchout_plain', False) else self._stamp_pick(True)
        if got is not None:
            stamp, first, others = got
            spec.update(kind='forme', stamp=stamp)
            skip, among = (first,), list(others)     # [] : tout le dessin
            self._remember_stamp(stamp)
            self.settings.setValue('cad/emporte_piece', dict(self.punchout_spec(), kind='forme'))
            self.canvas.select([])
        elif spec['kind'] == 'forme':
            spec['stamp'] = self.last_stamp()
        return T.PunchTool(self.canvas, spec, self._punchout_keep, skip=skip, among=among)

    def punch_command(self) -> None:
        """Poinçonner (demande du 18/11 soir) : la forme fermée sélectionnée en premier devient le pointeur de
        l'emporte-pièce — chaque clic retire ce qu'elle couvre ; clic droit : quitter. Maj : l'ancien Poinçonner, d'un
        coup sur la sélection."""
        if self._shift_held():
            self.punch_items()
            return
        if self._stamp_pick(True) is None:
            self._say_tool(tr('Poinçonner'), tr('Sélectionnez d\'abord la forme fermée qui troue : elle devient le '
                                                'pointeur (puis, au besoin, les objets à trouer).'))
            return
        self.set_tool('punchout')

    def _say_tool(self, title: str, text: str) -> None:
        """Poinçonner, Couteau : ce qui manque, dans la barre d'état (demande du 19/11 : plus de fenêtre
        d'information), gardé 10 s."""
        self._say_kept(f'{title} : {text}', 10.0)

    def _say_kept(self, text: str, seconds: float = 7.0) -> None:
        """Un message de la barre d'état gardé `seconds` s : l'info-bulle d'état du bouton du ruban, quittée par la
        souris, l'effacerait."""
        import time
        bar = self.statusBar()
        self._tool_said = (text, time.monotonic() + seconds)
        if not getattr(self, '_tool_said_hooked', False):
            self._tool_said_hooked = True
            bar.messageChanged.connect(self._keep_tool_said)
        bar.showMessage(text, int(seconds * 1000))

    def _unsay(self, text: str) -> None:
        """Ce message gardé (`_say_kept`) n'est plus vrai : effacé s'il est montré, et pas remis."""
        said = getattr(self, '_tool_said', None)
        if text and said is not None and said[0] == text:
            self._tool_said = None
            if self.statusBar().currentMessage() == text:
                self.statusBar().clearMessage()

    def _keep_tool_said(self, message: str) -> None:
        import time
        said = getattr(self, '_tool_said', None)
        if message or said is None:
            return
        left = said[1] - time.monotonic()
        if left > 0.2:                                   # effacé avant l'heure : remis
            QTimer.singleShot(0, lambda t=said[0], ms=int(left * 1000): self.statusBar().showMessage(t, ms))
        else:
            self._tool_said = None

    def _knife_tool(self):
        from .. import tools as T
        got, self._knife_blade = getattr(self, '_knife_blade', None), None
        if got is None:
            return T.KnifeLineTool(self.canvas)
        stamp, first, others = got
        return T.KnifeStampTool(self.canvas, stamp,
                                lambda blade, f=first, o=list(others): self.knife_stamp_at(blade, (f,), o))

    def knife_command(self) -> None:
        """Couteau (demande du 18/11 soir) : la forme sélectionnée en premier (trait ou forme) devient le pointeur ;
        chaque clic coupe le long de son tracé ce qu'il traverse ; clic droit : quitter. Maj : l'ancien Couteau, d'un
        coup (le dernier objet sélectionné coupe les autres)."""
        if self._shift_held():
            self.knife()
            return
        got = self._stamp_pick(False)
        if got is None:
            self._say_tool(tr('Couteau'), tr('Sélectionnez d\'abord le trait ou la forme qui coupe : il devient le '
                                             'pointeur (puis, au besoin, les formes à couper).'))
            return
        self._knife_blade = got
        self.canvas.select([])
        self.set_tool('knife_line')

    def knife_stamp_at(self, blade, skip=(), among=None) -> int:
        """Le couteau posé (`blade`, déjà en place) : les formes fermées qu'il traverse de part en part en morceaux
        fermés, les traits ouverts coupés à chaque croisement ; parmi `among` (vide ou None : tout le dessin visible et
        libre), sauf `skip`. Un pas d'annulation ; rend le nombre de morceaux. Une liste `among` suit les coupes (les
        morceaux y remplacent la forme coupée : le clic suivant les trouve)."""
        from ...core import knife as KN
        if blade is None or not blade.contours:
            return 0
        bb = blade.bbox()
        pool = [s for s in self.canvas._punch_targets(list(among or []), skip)
                if (b := s.bbox()) and not (b[2] < bb[0] or b[0] > bb[2] or b[1] > bb[3] or b[3] < bb[1])]
        closed = [s for s in pool if any(c.closed for c in s.path.contours)]
        shut = {id(s) for s in closed}
        opened = [(s, *KN.open_along(s.path, blade)) for s in pool if id(s) not in shut]
        opened = [x for x in opened if x[1] is not None]
        new, n = self._knife_parts(closed, blade)
        if not new and not opened:
            return 0
        self.push_undo()
        for s, path, k in opened:
            s.path = path
            n += k
        if new:
            if isinstance(among, list) and among:
                cut = {s.id for s in closed if id(s) in new}
                among[:] = [x for x in among if getattr(x, 'id', None) not in cut] + \
                    [p for pieces in new.values() for p in pieces]
            self._knife_apply(new, select=False)
        self.canvas.invalidate()
        self._on_doc_changed()
        return n

    def punchout_options(self, params: dict | None = None, take: bool = True):
        """Les réglages de l'emporte-pièce ; ils valent aussi pour l'outil en cours, et le prennent en main (`take`
        faux : clic droit sur Poinçonner ou Emporte-pièce, l'outil n'est pas pris)."""
        cur = self.punchout_spec()
        kinds = [('segment', tr('Segment : une longueur du contour')), ('rectangle', tr('Rectangle')),
                 ('cercle', tr('Cercle'))]
        if self.last_stamp() is not None:
            kinds.append(('forme', tr('Forme : la dernière prise pour pointeur')))
        elif cur['kind'] == 'forme':
            cur['kind'] = 'cercle'
        spec = [('kind', str, cur['kind'], tr('Forme de l’emporte-pièce')),
                ('length', float, cur['length'], tr('Segment : longueur retirée (mm)')),
                ('width', float, cur['width'], tr('Rectangle : largeur (mm)')),
                ('height', float, cur['height'], tr('Rectangle : hauteur (mm)')),
                ('angle', float, cur['angle'], tr('Rectangle : angle (°)')),
                ('diameter', float, cur['diameter'], tr('Cercle : diamètre (mm)')),
                ('open_closed', bool, bool(cur['open_closed']),
                 tr('Sur un contour fermé : l’ouvrir (sinon il reste fermé, la forme soustraite)'))]
        self.settings.setValue('cad/emporte_piece', cur)         # la fenêtre part des réglages en cours
        p = self._ask('emporte_piece', tr('Emporte-pièce'), spec, choices={'kind': kinds}, params=params)
        if p is None:
            return None
        self.settings.setValue('cad/emporte_piece', p)
        got = self.punchout_spec()
        if got['kind'] == 'forme':
            got['stamp'] = self.last_stamp()
        if self.canvas.tool == 'punchout':
            self.canvas.tool_obj.set_spec(got)
        elif take:
            self._punchout_plain = True                  # la forme choisie ici, pas la sélection
            try:
                self.set_tool('punchout')
            finally:
                self._punchout_plain = False
        return got

    def segment_dialog(self) -> None:
        from ...core import fitcurve
        if not self._selected_shapes():
            QMessageBox.information(self, tr('Segmentation'), tr('Sélectionnez au moins un objet.'))
            return
        spec = self._fit_params('segment')
        if spec is not None:
            self._fit_selection(tr('Segmentation'),
                                lambda p: fitcurve.segment(p, spec.tolerance, spec.max_len, spec.lines_too))
