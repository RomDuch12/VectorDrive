"""Fenêtre principale : formes paramétrées, F2, réglages des outils.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `FormsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from ...core import geom
from ...core.document import Shape
from ...core.geom import Affine
from ...i18n import tr


class FormsMixin:
    """Méthodes de la fenêtre principale : formes paramétrées, F2, réglages des outils."""

    # --- formes paramétrées (core.forms) ------------------------------------------------
    def _form_kind_of_tool(self) -> str | None:
        return {'rect': 'rect', 'ellipse': 'ellipse', 'polygon': 'polygon', 'star': 'star',
                'spiral': 'spiral', 'circle': 'circle'}.get(self.canvas.tool)

    def _selected_form(self):
        from ...core import forms
        sel = self.canvas.selection
        if len(sel) == 1 and isinstance(sel[0], Shape) and forms.spec_of(sel[0]) is not None:
            return sel[0]
        return None

    def f2(self):
        """F2 (TypeEdit) : repère ou geste en cours à la souris → en chiffres ; forme en cours de tracé à la souris →
        son formulaire, à sa position et à sa taille de l'instant ; tracé en cours → les coordonnées de ses
        points ; forme sélectionnée → ses paramètres ; outil de forme → la forme par ses paramètres ; sinon les dimensions.
        F2 suivant, le focus dans les dimensions : la case « Conserver les proportions » cochée ou décochée."""
        ruler = getattr(self.canvas, 'ruler_dragging', None)
        if ruler is not None:                            # (les règles ne prennent pas le focus : avant la case)
            ruler.ask_position()
            return None
        gesture = self.canvas.take_gesture()
        if gesture is not None:
            return self._f2_gesture(gesture)
        draft = self.canvas.take_draft()
        if draft is not None:                            # forme en cours de tracé (bouton tenu) : finie en chiffres
            return self.create_form(draft.kind, seed=draft)
        dims = getattr(self, 'dims', None)
        if dims is not None and dims.has_focus():
            dims.keep.toggle()
            self.statusBar().showMessage(tr('Conserver les proportions : oui') if dims.keep.isChecked() else
                                         tr('Conserver les proportions : non'), 3000)
            return None
        tool = self.canvas.tool_obj
        numbers = getattr(tool, 'f2_dialog', None)
        if isinstance(numbers, str):
            return getattr(self, numbers)(tool)
        if tool is not None and getattr(tool, 'by_angles', False):
            return self.arc_dialog(tool)
        if tool is not None and tool.points() is not None:
            return self.tool_points_dialog(tool)
        if self.canvas.rot_mode and self.canvas.selection and tool is None:
            return self._rotate_numeric(self.canvas.selection_bbox())
        if getattr(self, 'dims', None) is not None and self.dims.points():
            self.focus_dimensions()                      # Mode Point, des points choisis : leur position (09/12)
            return None
        item = self._selected_form()
        if item is not None:
            return self.edit_form(item)
        kind = self._form_kind_of_tool()
        if kind is not None:
            return self.create_form(kind)
        self.focus_dimensions()
        return None

    def tool_points_dialog(self, tool, *, exec_dialog: bool = True):
        """Les coordonnées des points du tracé en cours ; rend la fenêtre sans l'ouvrir si `exec_dialog` est faux."""
        from ..points_dialog import PointsDialog
        need = getattr(tool, 'NEED', 0)                  # arcs, cercles : un nombre de points connu
        pts = tool.points() or [self._view_center()]
        dlg = PointsDialog(self, pts + [pts[-1]] * (need - len(pts)), can_finish=not need)
        if not exec_dialog:
            return dlg
        if dlg.exec():
            self.apply_tool_points(tool, dlg.points(), dlg.finish)
        return None

    def arc_dialog(self, tool) -> None:
        """F2 sur l'arc par le centre (TypeEdit) : le centre, le rayon, les deux angles, le sens."""
        import math
        from dataclasses import asdict, dataclass

        from ..dialogs import ParamsDialog
        st = self.settings
        pts = tool.points()
        cx, cy = pts[0] if pts else self._view_center()
        radius = math.dist(pts[0], pts[1]) if len(pts) > 1 else float(st.value('arc/rayon', 10.0))
        first = math.degrees(math.atan2(pts[1][1] - cy, pts[1][0] - cx)) if len(pts) > 1 else float(st.value('arc/depart', 0.0))

        @dataclass
        class Arc:
            x: float = cx
            y: float = cy
            r: float = radius
            start: float = first
            end: float = float(st.value('arc/arrivee', 90.0))
            clockwise: bool = st.value('arc/horaire', 'false') in (True, 'true')
        dlg = ParamsDialog(self, tr('Arc'), Arc(), {'x': tr('Centre X (mm)'), 'y': tr('Centre Y (mm)'), 'r': tr('Rayon (mm)'),
                                                    'start': tr('Angle de départ (°)'), 'end': tr('Angle d\'arrivée (°)'),
                                                    'clockwise': tr('Sens horaire')})
        if not dlg.exec():
            return
        v = asdict(dlg.result_params())
        if v['r'] <= 0:
            self.statusBar().showMessage(tr('Le rayon doit être positif.'), 4000)
            return
        st.setValue('arc/rayon', v['r'])
        st.setValue('arc/depart', v['start'])
        st.setValue('arc/arrivee', v['end'])
        st.setValue('arc/horaire', bool(v['clockwise']))
        sweep = -((v['start'] - v['end']) % 360.0 or 360.0) if v['clockwise'] else (v['end'] - v['start']) % 360.0 or 360.0
        tool.cancel()
        self.canvas.commit_shape(geom.Path([geom.arc((v['x'], v['y']), v['r'], v['start'], sweep)]))

    def apply_tool_points(self, tool, points: list, finish: bool = False) -> None:
        tool.set_points(points)
        if finish:
            tool.end_points()
        self.canvas.overlay_update()

    def _f2_gesture(self, d: dict) -> None:
        """Le geste interrompu par F2 : déplacement par la position du point saisi, rotation par l'angle, échelle en %."""
        from dataclasses import dataclass

        from ..dialogs import ParamsDialog
        c = self.canvas
        if d['kind'] == 'pivot':
            bb = c.selection_bbox()
            cx, cy = c.rotation_center(bb) if bb else (0.0, 0.0)

            @dataclass
            class Center:
                x: float = cx
                y: float = cy
            dlg = ParamsDialog(self, tr('Centre de rotation'), Center(), {'x': 'X (mm)', 'y': 'Y (mm)'})
            if dlg.exec():
                s = dlg.result_params()
                c.pivot = (s.x, s.y)
            c.update()
            return
        if d['kind'] == 'move':
            gx, gy = d['grab']

            @dataclass
            class Move:
                x: float = gx + d['delta'][0]
                y: float = gy + d['delta'][1]
            dlg = ParamsDialog(self, tr('Position du point saisi'), Move(), {'x': 'X (mm)', 'y': 'Y (mm)'})
            if dlg.exec():
                s = dlg.result_params()
                m = Affine.translation(s.x - gx, s.y - gy)
                c.copy_selection(m) if self._shift_held() else c.transform_selection(m)
            return
        bb = d['bb']
        if d['kind'] == 'rotate':
            return self._rotate_numeric(bb, float(d.get('angle', 0.0) or 0.0))
        now = d.get('m')

        @dataclass
        class Size:
            sx: float = (now.a if now is not None else 1.0) * 100.0
            sy: float = (now.d if now is not None else 1.0) * 100.0
        dlg = ParamsDialog(self, tr('Échelle'), Size(), {'sx': tr('Largeur (%)'), 'sy': tr('Hauteur (%)')})
        if dlg.exec():
            s = dlg.result_params()
            ax, ay = c.pivot if c.pivot is not None else c.doc_handles(bb)[(d['handle'] + 4) % 8]
            keep, pivot = c.rot_mode, c.pivot
            c.transform_selection(Affine.translation(ax, ay) @ Affine.scaling(max(abs(s.sx), 1e-4) / 100.0, max(abs(s.sy), 1e-4) / 100.0)
                                  @ Affine.translation(-ax, -ay))
            c.rot_mode, c.pivot = keep, pivot

    def _rotate_numeric(self, bb, angle: float = 0.0) -> None:
        """Rotation précise : l'angle et le centre, qui reste à sa place pour la rotation suivante. Maj : l'original reste."""
        from dataclasses import dataclass

        from ..dialogs import ParamsDialog
        c = self.canvas
        cx, cy = c.rotation_center(bb)

        @dataclass
        class Turn:
            angle: float = 0.0
            x: float = cx
            y: float = cy
        dlg = ParamsDialog(self, tr('Rotation précise'), Turn(angle=angle),
                           {'angle': tr('Angle (°)'), 'x': tr('Centre X (mm)'), 'y': tr('Centre Y (mm)')})
        if not dlg.exec():
            return
        s = dlg.result_params()
        keep = c.rot_mode
        pivot = (s.x, s.y) if (s.x, s.y) != (cx, cy) or c.pivot is not None else None
        m = Affine.rotation(s.angle, (s.x, s.y))
        c.copy_selection(m) if self._shift_held() else c.transform_selection(m)
        c.rot_mode, c.pivot = keep, pivot

    def create_form(self, kind: str, *, exec_dialog: bool = True, spec=None, seed=None):
        """Nouvelle forme par ses paramètres (au centre de la vue ; `seed` : la forme commencée à la souris, F2
        pendant son tracé — le formulaire s'ouvre sur elle, à sa place) ; rend la
        forme posée (ou la fenêtre, sans l'ouvrir, si `exec_dialog` est faux)."""
        from .. import form_dialog as FD
        s = spec or seed or FD.defaults(self.settings, kind)
        x, y = self._view_center()
        if seed is not None and spec is None:
            pass                                         # commencée à la souris : elle garde sa place
        elif hasattr(s, 'cx'):
            s.cx, s.cy = x, y
        elif hasattr(s, 'x'):
            s.x, s.y = x, y
        else:
            s.x0, s.y0, s.x1, s.y1 = x - 20, y, x + 20, y
        if spec is None:
            dlg = FD.FormDialog(self, s)
            if seed is not None:                         # la place est donnée par la souris : la taille d'abord
                dlg.first = next((n for n in dlg.widgets if n not in FD.PLACEMENT), None)
            if not exec_dialog:
                return dlg
            shown = dlg.value()                          # telle que montrée (arrondie par les champs)
            if not dlg.exec():
                return None
            s = dlg.value()
            if seed is not None:
                s = self._form_from_draft(shown, s)
            else:
                FD.save_defaults(self.settings, s)
        sh = self.canvas.commit_form(s)
        self.set_tool('select')
        return sh

    def _form_from_draft(self, seed, got):
        """La forme validée après F2 pendant son tracé (`seed` : la forme commencée, `got` : celle du formulaire).
        Rectangle, ellipse : tant que le centre n'a pas été retapé, le coin cliqué reste en place quand la taille
        change (le formulaire compte depuis le centre). Réglages retenus de l'outil : seulement les champs changés
        dans le formulaire — ni la taille ni l'angle laissés par la souris."""
        from ...core import forms as F
        from .. import form_dialog as FD
        anchor = getattr(self.canvas, 'draft_anchor', None)
        if anchor is not None and hasattr(got, 'width') and (got.cx, got.cy) == (seed.cx, seed.cy) \
                and not getattr(got, 'angle', 0.0):
            ax, ay, sx, sy = anchor
            got.cx, got.cy = ax + sx * got.width / 2, ay + sy * got.height / 2
        was, now = F.to_dict(seed), F.to_dict(got)
        changed = {k: v for k, v in now.items() if k not in FD.PLACEMENT and was.get(k) != v}
        if changed:
            keep = F.to_dict(FD.defaults(self.settings, got.kind))
            FD.save_defaults(self.settings, F.from_dict({**keep, **changed}))
        return got

    def edit_form(self, item, *, exec_dialog: bool = True, spec=None):
        """Paramètres d'une forme posée (aperçu en direct, annulable) ; rend
        la fenêtre sans l'ouvrir si `exec_dialog` est faux."""
        from ...core import forms
        from .. import form_dialog as FD
        old = forms.spec_of(item)
        if old is None:
            self.statusBar().showMessage(tr('Forme retouchée : ce n\'est plus qu\'une courbe'), 5000)
            return None
        before = (item.path, dict(item.extra))

        def preview(s):
            item.path = s.build()
            self.canvas.invalidate([item])

        if spec is not None:
            self.push_undo()
            forms.attach(item, spec)
            self.canvas.invalidate()
            self._on_doc_changed()
            return item
        dlg = FD.FormDialog(self, old, on_change=preview)
        if not exec_dialog:
            dlg.finished.connect(lambda r: self._form_done(item, before, dlg, r))
            return dlg
        self._form_done(item, before, dlg, dlg.exec())
        return item

    def _form_done(self, item, before, dlg, result) -> None:
        from ...core import forms
        from .. import form_dialog as FD
        new_path = item.path
        item.path, item.extra = before
        if result:
            s = dlg.value()
            self.push_undo()
            forms.attach(item, s)
            FD.save_defaults(self.settings, s)
            self._on_doc_changed()
        self.canvas.invalidate()
        del new_path

    def tool_form_dialog(self, kind: str, *, exec_dialog: bool = True):
        """Clic droit sur le bouton d'un outil de forme : la forme
        sélectionnée de ce type → ses paramètres ; sinon les réglages par
        défaut de l'outil."""
        from ...core import forms
        from .. import form_dialog as FD
        item = self._selected_form()
        if item is not None and forms.spec_of(item).kind == kind:
            return self.edit_form(item, exec_dialog=exec_dialog)
        dlg = FD.FormDialog(self, FD.defaults(self.settings, kind), placement=False,
                            title=tr('Outil : {0}').format(tr(forms.TITLES[kind])))
        if not exec_dialog:
            return dlg
        if dlg.exec():
            s = dlg.value()
            FD.save_defaults(self.settings, s)
            if kind in ('polygon', 'star'):
                self.sides.setValue(int(s.sides if kind == 'polygon' else s.branches))
            if kind == 'spiral':
                self.turns.setValue(float(s.turns))
        return None

    def _in_ribbon(self, w) -> bool:
        """`w` est-il dans le ruban, menus déroulants des groupes repliés compris (des fenêtres à part pour Qt) ?"""
        r = getattr(self, 'ribbon', None)
        p = w
        while r is not None and p is not None:
            if p is r:
                return True
            p = p.parentWidget()
        return False

    def _button_menu_args(self, button):
        """Le clic droit sur `button` ouvre-t-il le menu du ruban (`_ribbon_button_menu`) ? Ses arguments nommés si
        oui, None sinon (hors du ruban et des favoris). Un bouton des favoris : les retirer, entre autres ; tout bouton
        du ruban : le menu, avec sa taille et sa place (round 1141), les réglages d'un outil en tête ; la barre
        d'accès rapide de TypeEdit 13 aussi (round 1155), sans taille ni place (pas le ruban). Le filtre de la
        fenêtre et la recherche des favoris (round 1175) s'en servent : le même menu."""
        bar = button.parentWidget()
        quick = bar is not None and bar is getattr(self, 'te_quickbar', None)
        if self._is_favorite_button(button) and not quick:
            return {}
        if quick or self._in_ribbon(button):
            return {'settings': self._tool_settings(button.defaultAction())}
        return None

    def _tool_settings(self, act):
        """Les réglages de l'outil d'une commande (formes, Cote, Polaire, Contour ; demande du 23/11 : Poinçonner,
        Emporte-pièce, cotes d'arc et à ressaut, Rectangle 3 points, Polygone par côté, Ligne double, Italique,
        Souligné, Texte, Ligne d'axe) : la fonction qui les ouvre ; None. Un bouton Mode de TypeEdit 13 : ceux de sa
        commande de VectorDrive (round 1155)."""
        from ..form_dialog import TOOL_KINDS
        k = self._origin_key(act)
        if k is not None:
            act = self.A[k]
        key = next((k for k in TOOL_KINDS if self.A.get(k) is act), None)
        if key is not None:
            return lambda _=False, kind=TOOL_KINDS[key]: self.tool_form_dialog(kind)
        for k, fn in self._settings_of().items():
            if self.A.get(k) is act:
                return lambda _=False, f=fn: f()
        return None

    def _settings_of(self) -> dict:
        """{commande : la fonction qui ouvre ses réglages} hors des formes (`form_dialog.TOOL_KINDS`)."""
        return {'tool_dim': self.dim_options, 'tool_dim_arc': self.dim_options, 'tool_dim_jogged': self.dim_options,
                'smart_dims': self.dim_options, 'quick_dims': self.dims_settings,
                'snap_polar': self.polar_step_dialog, 'tool_boundary': self.boundary_gap_dialog,
                'distribute_h': self.distribute_settings, 'distribute_v': self.distribute_settings,
                'punch': self.punch_settings, 'tool_punchout': self.punch_settings,
                'tool_rect3': lambda: self.tool_form_dialog('rect'),
                'tool_polygon_edge': lambda: self.tool_form_dialog('polygon'),
                'tool_dline': self.dline_settings,
                'text_italic': self.text_style_defaults, 'text_underline': self.text_style_defaults,
                'date_auto': lambda: self.date_settings(),
                'tool_text': lambda: self.options_dialog(page='Dessin'),
                'tool_center_line': lambda: self.options_dialog(page='Dessin'),
                'tool_eraser': self.eraser_settings, 'tool_blob': self.brush_settings,
                'tool_fillet2': lambda: self.corner_settings('fillet'),
                'tool_chamfer2': lambda: self.corner_settings('chamfer'),
                'tool_breakline': self.breakline_settings, 'tool_tan_circle': self.tan_circle_settings,
                'node_simplify': self.simplify_settings, 'sym_cyclic': self.cyclic_settings,
                'tool_smooth': self.smooth_settings, 'smooth_curve': self.smooth_settings}

    def _cad_value(self, key: str, name: str, default: float) -> float:
        """Un nombre des réglages retenus `cad/<key>` (ceux de `_ask`) ; `default` s'il manque ou est illisible."""
        v = self.settings.value(f'cad/{key}', None)
        try:
            return float(v.get(name, default)) if isinstance(v, dict) else float(default)
        except (TypeError, ValueError):
            return float(default)

    def brush_settings(self, params: dict | None = None):
        """Clic droit sur Gomme ou Pinceau à aplat : leur rayon (aussi [ et ] pendant l'outil), retenu ; rend les
        réglages ou None."""
        r = max(0.05, float(getattr(self.canvas, 'eraser_radius', 1.0) or 1.0))
        self.settings.setValue('cad/gomme', {'radius': r})                 # celui de [ et ] proposé
        p = self._ask('gomme', tr('Gomme et pinceau à aplat'), [('radius', float, r, tr('Rayon (mm)'))], params=params)
        if p is None:
            return None
        out = {'radius': max(0.05, abs(float(p['radius'])))}
        self.settings.setValue('cad/gomme', out)
        self.canvas.eraser_radius = out['radius']
        return out

    def eraser_opts_load(self) -> dict:
        """Les réglages de la gomme retenus (`cad/gomme_outil`) posés sur le plan de travail ; une valeur illisible
        reprend celle d'office."""
        from ..canvas import ERASER_OPTS
        v = self.settings.value('cad/gomme_outil', None)
        v = v if isinstance(v, dict) else {}
        out = dict(ERASER_OPTS)
        for k in ('angle', 'roundness', 'precision'):
            try:
                out[k] = float(v.get(k, out[k]))
            except (TypeError, ValueError):
                pass
        out['angle'] = max(-180.0, min(180.0, out['angle']))
        out['roundness'] = max(1.0, min(100.0, out['roundness']))
        out['precision'] = max(0.001, min(1.0, abs(out['precision'])))
        if v.get('target') in ('auto', 'selection', 'tout'):
            out['target'] = v['target']
        self.canvas.eraser_opts = out
        return out

    def eraser_settings(self, params: dict | None = None):
        """Clic droit sur la Gomme (Maj+G) : diamètre (mm, le même que [ et ] et le pinceau à aplat), forme du bout
        (rondeur, angle), précision des courbes réajustées, cible ; retenus d'une session à l'autre ; rend les
        réglages ou None. Les calques masqués ou verrouillés et les objets cachés ou verrouillés ne sont jamais
        gommés, les textes non vectorisés sont épargnés."""
        o = self.eraser_opts_load()
        d = 2 * max(0.05, float(getattr(self.canvas, 'eraser_radius', 1.0) or 1.0))
        self.settings.setValue('cad/gomme_outil', dict(o, diameter=d))      # celui de [ et ] proposé
        targets = [('auto', tr('La sélection s’il y en a une, sinon tout')),
                   ('selection', tr('La sélection seulement')),
                   ('tout', tr('Tout ce qu’elle touche'))]
        p = self._ask('gomme_outil', tr('Gomme'),
                      [('diameter', float, d, tr('Diamètre (mm)')),
                       ('roundness', float, o['roundness'], tr('Rondeur (%, 100 : ronde)')),
                       ('angle', float, o['angle'], tr('Angle (°)')),
                       ('precision', float, o['precision'], tr('Précision des courbes (mm)')),
                       ('target', str, o['target'], tr('Gommer'))],
                      choices={'target': targets}, params=params)
        if p is None:
            return None
        r = max(0.05, abs(float(p['diameter'])) / 2)                     # jamais nul, comme le pinceau à aplat
        keep = {k: p[k] for k in ('diameter', 'roundness', 'angle', 'precision')}
        keep['target'] = p['target'] if p['target'] in dict(targets) else o['target']   # illisible : la précédente
        self.settings.setValue('cad/gomme_outil', keep)
        self.settings.setValue('cad/gomme', {'radius': r})
        self.canvas.eraser_radius = r
        out = self.eraser_opts_load()
        self.canvas.overlay_update()
        return dict(out, diameter=2 * r)

    def corner_settings(self, kind: str, value: float | None = None):
        """Clic droit sur Raccord ou Chanfrein entre deux traits : le rayon des congés ou la taille des chanfreins,
        retenus comme par Congés / Chanfreins, sans rien changer au dessin ; rend la valeur ou None."""
        if value is None:
            from ..dialogs import CornerDialog
            try:
                cur = float(self.settings.value(f'coins/{kind}', 2.0))
            except (TypeError, ValueError):
                cur = 2.0
            dlg = CornerDialog(self, kind, cur)
            if not dlg.exec():
                return None
            value = dlg.value()
        value = float(value)
        if abs(value) < 1e-9:
            return None
        self.settings.setValue(f'coins/{kind}', value)
        if kind == 'fillet':
            self.canvas.fillet_radius = abs(value)
        else:
            self.canvas.chamfer_size = abs(value)
        return value

    def breakline_settings(self, params: dict | None = None):
        """Clic droit sur Ligne de coupure : hauteur du zigzag et débord du trait, retenus ; rend les réglages ou
        None."""
        p = self._ask('ligne_coupure', tr('Ligne de coupure'),
                      [('size', float, self._cad_value('ligne_coupure', 'size', 0.0),
                        tr('Hauteur du zigzag (mm, 0 = un sixième de la longueur)')),
                       ('extension', float, self._cad_value('ligne_coupure', 'extension', 0.0),
                        tr('Débord au-delà des deux clics (mm)'))], params=params)
        if p is None:
            return None
        out = {'size': max(0.0, float(p['size'])), 'extension': max(0.0, float(p['extension']))}
        self.settings.setValue('cad/ligne_coupure', out)
        self.canvas.breakline_size, self.canvas.breakline_ext = out['size'], out['extension']
        return out

    def tan_circle_settings(self, radius: float | None = None):
        """Clic droit sur Cercle tangent : le rayon proposé à l'outil, sans le prendre ; rend le rayon ou None."""
        if radius is None:
            from PySide6.QtWidgets import QInputDialog
            radius, ok = QInputDialog.getDouble(self, tr('Cercle tangent'),
                                                tr('Rayon (mm) — 0 : cercle tangent à trois objets'),
                                                float(self.settings.value('dessin/cercle_tangent', 5.0) or 0.0),
                                                0.0, 100000.0, 3)
            if not ok:
                return None
        radius = max(0.0, float(radius))
        self.settings.setValue('dessin/cercle_tangent', radius)
        self.canvas.tan_circle_radius = radius
        return radius

    def simplify_settings(self, params: dict | None = None):
        """Clic droit sur Simplifier : sa précision et l'angle vif (celui d'Approximation aussi), retenus ; rend les
        réglages ou None."""
        s = self.settings
        try:
            cur = {'precision': float(s.value('simplifier/precision', 0.05)),
                   'corner': float(s.value('approximation/angle', 35.0))}
        except (TypeError, ValueError):
            cur = {'precision': 0.05, 'corner': 35.0}
        s.setValue('cad/simplifier_reglages', cur)
        p = self._ask('simplifier_reglages', tr('Simplifier'),
                      [('precision', float, cur['precision'], tr('Précision (mm)')),
                       ('corner', float, cur['corner'], tr('Angle vif au-delà de (°)'))], params=params)
        if p is None:
            return None
        out = {'precision': max(1e-4, abs(float(p['precision']))), 'corner': min(180.0, max(0.0, float(p['corner'])))}
        s.setValue('simplifier/precision', out['precision'])
        s.setValue('approximation/angle', out['corner'])
        s.setValue('cad/simplifier', {'precision': out['precision']})     # proposée aussi par Ctrl+Simplifier
        return out

    def cyclic_settings(self, copies: int | None = None):
        """Clic droit sur Symétrie cyclique : le nombre de copies (celui du ruban), sans l'allumer ; rend le nombre
        ou None."""
        if copies is None:
            from PySide6.QtWidgets import QInputDialog
            copies, ok = QInputDialog.getInt(self, tr('Symétrie cyclique'),
                                             tr('Symétrie cyclique : nombre de copies autour du centre'),
                                             self.cyclic_n.value(), self.cyclic_n.minimum(), self.cyclic_n.maximum())
            if not ok:
                return None
        self.cyclic_n.setValue(int(copies))                                # retenu par le compteur du ruban
        return self.cyclic_n.value()

    def punch_settings(self, params: dict | None = None):
        """Clic droit sur Poinçonner ou Emporte-pièce : les réglages de l'emporte-pièce, sans prendre l'outil (celui en
        cours les suit)."""
        return self.punchout_options(params, take=False)

    def dline_settings(self, cur: dict | None = None):
        """Clic droit sur Ligne double : ses réglages (largeurs, coins, bouts), retenus pour l'outil ; rend les réglages
        ou None."""
        import json
        if cur is None:
            cur = getattr(self.canvas, 'dline', None)
            if not isinstance(cur, dict) or not cur:
                try:
                    cur = json.loads(str(self.settings.value('ligne_double/reglages', '') or ''))
                except ValueError:
                    cur = {}
            o = self.dline_dialog(cur if isinstance(cur, dict) else {})
        else:
            o = cur
        if not isinstance(o, dict) or not o:
            return None
        self.settings.setValue('ligne_double/reglages', json.dumps(o))
        self.canvas.dline = o
        return o

    def text_style_defaults(self, params: dict | None = None):
        """Clic droit sur Italique ou Souligné : ce qu'ils posent (angle de l'italique, position et épaisseur du
        souligné), sans texte sélectionné ; rend les réglages ou None."""
        from ...core import text as TX
        last = self.settings.value('cad/text_style', None)
        last = dict(last) if isinstance(last, dict) else {}
        italic = self._text_style_default('italic')
        under = self._text_style_default('underline')
        pos, thick = (under['pos'], under['thick']) if isinstance(under, dict) else (TX.UNDERLINE_POS,
                                                                                      TX.UNDERLINE_THICK)
        spec = [('italic', float, float(italic), tr('Italique : angle (°)')),
                ('pos', float, float(pos), tr('Souligné : distance sous la ligne de base (% de la hauteur)')),
                ('thick', float, float(thick), tr('Souligné : épaisseur (% de la hauteur)'))]
        if params is None:
            self.settings.setValue('cad/text_style', {**last, **{n: d for n, _t, d, _l in spec}})
        p = self._ask('text_style', tr('Italique et souligné : ce que posent les boutons'), spec, params=params)
        if p is None:
            return None
        out = {'italic': max(0.5, min(TX.ITALIC_MAX, float(p['italic']))),
               'pos': max(-300.0, min(300.0, float(p['pos']))), 'thick': max(0.5, min(100.0, float(p['thick'])))}
        self.settings.setValue('cad/text_style', {**last, **out})
        return out
