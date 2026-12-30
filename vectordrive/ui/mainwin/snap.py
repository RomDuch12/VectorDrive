"""Fenêtre principale : pas des flèches, guides, accrochage.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `SnapMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog

from ...core.geom import Affine
from ...core.snap import MARK_MAX, TRACK_MAX
from ...i18n import tr


class SnapMixin:
    """Méthodes de la fenêtre principale : pas des flèches, guides, accrochage."""

    # --- accrochage, options ------------------------------------------------
    #: accrochage d'office : nœuds et intersections (et guides, posés exprès) ; sans la grille, qui sinon
    #: aimanterait chaque clic
    SNAP_DEFAULT = ('node', 'intersection', 'guide')

    SNAP_PRESETS = ((tr('Nœuds et intersections'), set(SNAP_DEFAULT)),
                    (tr('Tous'), {'node', 'intersection', 'middle', 'center', 'quadrant', 'guide', 'grid'}), (tr('Nœuds'), {'node'}),
                    (tr('Intersections'), {'intersection'}), (tr('Milieux'), {'middle'}),
                    (tr('Centres'), {'center'}), (tr('Centres de gravité'), {'centroid'}), (tr('Guides'), {'guide'}),
                    (tr('Sur le contour'), {'nearest'}),
                    (tr('Grille'), {'grid'}))

    def ask_arrow_step(self, horizontal: bool = True, value: float | None = None,
                       start: float | None = None) -> float | None:
        """Ctrl+flèche : « pas de déplacement ? ». Proposé : le pas en cours,
        sinon `start` (mode point : étendue des points choisis), sinon la
        largeur (ou hauteur) de la sélection plus l'écart des options.
        Entrée : les flèches avancent de cette valeur (0 : retour au pas des
        options). `value` : réponse donnée d'avance (essais)."""
        c = self.canvas
        if value is None:
            if getattr(self, 'step_answer', None) is not None:    # essais : réponse posée d'avance
                value = self.step_answer
        if value is None:
            from PySide6.QtWidgets import QInputDialog
            start = c.arrow_step or start or c.extent_step(horizontal) or c.nudge_mm
            value, ok = QInputDialog.getDouble(self, tr('Pas de déplacement'), tr('Pas des flèches (mm) :'),
                                               float(start), 0.0, 100000.0, 3)
            if not ok:
                return None
        c.arrow_step = value if value > 0 else None
        c.arrowStepChanged.emit(float(value) if value > 0 else 0.0)
        c.setFocus()
        return c.arrow_step

    def arrow_step_move(self, dx: int, dy: int, value: float | None = None) -> bool:
        """Ctrl+flèche : demande le pas, puis déplace aussitôt la sélection
        d'un pas dans le sens de la flèche (TypeEdit). 0 : retour au pas des
        options, sans déplacer."""
        step = self.ask_arrow_step(dx != 0, value)
        if not step or not self.canvas.selection:
            return False
        self.canvas.transform_selection(Affine.translation(dx * step, dy * step))
        return True

    def _arrow_step_changed(self, step: float) -> None:
        if step > 0:
            msg = tr('Pas des flèches : {0} mm (Ctrl+flèche pour le changer)').format(f'{step:g}')
        else:
            msg = tr('Pas des flèches : {0} mm').format(f'{self.canvas.nudge_mm:g}')
        self.statusBar().showMessage(msg, 8000)

    def _toggle_rulers(self, on: bool) -> None:
        for w in (self.ruler_h, self.ruler_v, self.ruler_corner):
            w.setVisible(on)
        self.settings.setValue('vue/regles', on)

    def edit_guide(self, i: int) -> None:
        from PySide6.QtWidgets import QInputDialog
        axis, v = self.canvas.guides[i]
        label = tr('Position Y du guide (mm)') if axis == 'h' else tr('Position X du guide (mm)')
        val, ok = QInputDialog.getDouble(self, tr('Guide'), label, v, -1e6, 1e6, 4)
        if ok:
            self.push_undo()
            self.canvas.guides[i][1] = val
            self._on_doc_changed()
            self.canvas.update()

    def object_to_guides(self) -> int:
        """Les côtés droits des objets sélectionnés en repères, les objets restent ; rend le nombre de repères créés."""
        from ...core import guides as GD
        c = self.canvas
        if not c.selection:
            self.statusBar().showMessage(tr('Sélectionnez des objets.'), 4000)
            return 0
        guides, obliques = GD.split(GD.lines_of(c.selection))
        guides, obliques = GD.new_only(guides, obliques, c.guides, c.oblique_guides)
        n = len(guides) + len(obliques)
        if n == 0:
            self.statusBar().showMessage(tr('Ces repères existent déjà.'), 5000)
            return 0
        if n > GD.MAX_GUIDES:
            self.statusBar().showMessage(tr('Trop de côtés droits ({0}) : sélectionnez moins d’objets.').format(n), 8000)
            return 0
        self.push_undo(keys=(c.OBLIQUES,))
        c.guides.extend(guides)
        if obliques:
            c.doc.extra.setdefault(c.OBLIQUES, []).extend(obliques)
        self._on_doc_changed()
        c.update()
        self.statusBar().showMessage(tr('{0} repère(s) créé(s).').format(n), 6000)
        return n

    def guides_dialog(self, values: tuple | None = None) -> bool:
        """Repères… : `values` (repères, lignes de construction) donnés d'avance (essais)."""
        c = self.canvas
        if values is None:
            from ..guides_dialog import GuidesDialog
            p = c.doc.plate
            box = (p.x, p.y, p.x + p.width, p.y + p.height) if p is not None else c.doc.bbox()     # (sans plaque : 30/12)
            dlg = GuidesDialog(self, c.guides, c.oblique_guides, box or (0.0, 0.0, 100.0, 100.0))
            if not dlg.exec():
                return False
            values = dlg.values()
        guides, obliques = values
        if list(guides) == list(c.guides) and list(obliques) == list(c.oblique_guides):
            return False
        self.push_undo(keys=(c.OBLIQUES,))
        c.guides[:] = [list(g) for g in guides]
        if obliques:
            c.doc.extra[c.OBLIQUES] = [list(o) for o in obliques]
        else:
            c.doc.extra.pop(c.OBLIQUES, None)
        self._on_doc_changed()
        c.update()
        return True

    def clear_guides(self) -> None:
        if self.canvas.guides or self.canvas.oblique_guides:
            self.push_undo(keys=(self.canvas.OBLIQUES,))
            self.canvas.guides.clear()
            self.canvas.doc.extra.pop(self.canvas.OBLIQUES, None)
            self._on_doc_changed()
            self.canvas.update()

    def edit_oblique_guide(self, i: int, params: dict | None = None) -> bool:
        """Ligne de construction (double-clic) : point de passage, angle, ou
        suppression ; à 0° ou 90°, elle devient un guide ordinaire."""
        from dataclasses import asdict, field, make_dataclass
        c = self.canvas
        g = c.oblique_guides
        if not 0 <= i < len(g):
            return False
        x, y, a = g[i]
        if params is None:
            from ..dialogs import ParamsDialog
            P = make_dataclass('P', [('x', float, field(default=x)), ('y', float, field(default=y)),
                                     ('angle', float, field(default=a)), ('delete', bool, field(default=False))])
            dlg = ParamsDialog(self, tr('Ligne de construction'), P(), {
                'x': tr('Passe par X (mm)'), 'y': tr('Passe par Y (mm)'), 'angle': tr('Angle (°)'),
                'delete': tr('Supprimer la ligne')})
            if not dlg.exec():
                return False
            params = asdict(dlg.result_params())
        if params.get('delete'):
            c.remove_oblique(i)
            return True
        x2, y2 = float(params.get('x', x)), float(params.get('y', y))
        a2 = float(params.get('angle', a)) % 180.0
        if [x2, y2, a2] == [x, y, a]:
            return False
        self.push_undo(keys=(c.OBLIQUES,))
        lst = c.doc.extra[c.OBLIQUES]
        del lst[i]
        if min(a2, 180.0 - a2) < 1e-6:
            c.guides.append(['h', y2])
        elif abs(a2 - 90.0) < 1e-6:
            c.guides.append(['v', x2])
        else:
            lst.insert(i, [x2, y2, round(a2, 9)])
        if not lst:
            c.doc.extra.pop(c.OBLIQUES)
        self._on_doc_changed()
        c.update()
        return True

    def _snap_status(self) -> None:
        if not hasattr(self, 'lbl_snap'):          # pendant la construction des actions
            return
        sn = self.canvas.snap
        self.lbl_snap.setToolTip(self.snap_marks_help() if sn.enabled and sn.tracking else '')
        if not sn.enabled:
            self.lbl_snap.setText(tr('Accrochage : non'))
            return
        from ...core.snap import LABELS
        names = [tr(LABELS[k]) for k in ('node', 'intersection', 'middle', 'center', 'centroid', 'quadrant',
                                         'perpendicular', 'tangent', 'extension', 'parallel', 'guide', 'nearest',
                                         'grid') if k in sn.modes]
        if sn.tracking and sn.auto_marks:
            names.append(tr('Repérage automatique'))
        elif sn.tracking and sn.tracked:
            names.append(tr('Repérage ({0} marqueur(s), {1} : effacer)').format(
                len(sn.tracked), self._keys_of('snap_marks_clear')))
        elif sn.tracking:
            names.append(tr('Repérage ({0} : marqueur)').format(self._keys_of('snap_mark')))
        if sn.polar:
            names.append(tr('polaire {0}°').format(f'{sn.polar_step:g}'))
        self.lbl_snap.setText(tr('Accrochage : ') + (', '.join(names) or tr('aucun mode')))

    def snap_window(self, show: bool = True):
        """Les accrochages (F3) : leur panneau montré dans sa colonne, devant ; masqué s'il y est déjà. Rend son
        contenu (`ui.snap_window.SnapWindow`) ; `show` faux : sans rien montrer ni masquer."""
        w, dock = self._snap_window, self.dock_snap
        cols = getattr(self, 'columns', None)
        if not show or cols is None:
            return w
        self._docks_before_cam = None                    # la disposition retenue avant la FAO ne vaut plus
        # devant ? (se lit à l'écran : fenêtre pas encore montrée, un panneau non masqué compte pour devant)
        front = dock.isFloating() or not self.isVisible() or cols.in_front(dock)
        if not dock.isHidden() and front:
            cols.close(dock)
        else:
            w.sync()
            if dock.isFloating():
                dock.show()
            else:
                cols.show_in(dock, cols.side(dock) or 'droite', True)
            dock.raise_()
        return w

    def _snap_keep(self) -> None:
        """L'état des accrochages (actifs ou non, points accrochés, repérage, polaire) retenu pour le prochain
        lancement, au moment où il change — jamais pendant le lancement (rien n'a changé), ni si F10 › Dessin
        « Reprendre les accrochages de la dernière fois » est décoché (demande du 24/11)."""
        if not getattr(self, '_snap_kept', False) or getattr(self, '_agent_visit', 0):
            return                                       # (ni une bascule faite par l'assistant : il ne règle rien)
        from ..options import value as option
        st, sn = self.settings, self.canvas.snap
        if not option(st, 'accrochage/retenir'):
            return
        st.setValue('accrochage/actif', bool(sn.enabled))
        st.setValue('accrochage/modes', ' '.join(sorted(sn.modes)) or 'aucun')
        st.setValue('accrochage/reperage', bool(sn.tracking))
        st.setValue('accrochage/polaire', bool(sn.polar))

    def _snap_restore(self) -> None:
        """Au lancement : les accrochages comme on les a laissés à la fermeture (commandes cochées, panneau F3 et
        plan de travail d'accord), si F10 › Dessin le veut ; ce qui n'a jamais été retenu garde son état d'office.
        Rien n'est écrit ici : `_snap_keep` ne retient qu'ensuite."""
        from ..options import value as option
        from ..snap_window import MODES
        st = self.settings
        if option(st, 'accrochage/retenir'):
            kept = st.value('accrochage/modes')
            if kept is not None:                         # 'aucun' : tout décoché
                names = kept if isinstance(kept, (list, tuple)) else str(kept).split()
                for k in MODES:
                    self.A[f'snap_{k}'].setChecked(k in names)
            for key, name in (('accrochage/reperage', 'snap_tracking'), ('accrochage/polaire', 'snap_polar'),
                              ('accrochage/actif', 'snap')):     # l'accrochage en dernier : un repérage l'allume
                v = st.value(key)
                if v is not None:
                    self.A[name].setChecked(v in (True, 'true', 1, '1'))
        self._snap_kept = True

    def _toggle_snap(self, on: bool) -> None:
        self.canvas.snap.enabled = on
        self._snap_keep()
        if not on:
            self.canvas._snap_hit = None
        self._snap_status()
        self.canvas.update()

    def _center_line_tool(self):
        """Outil Ligne d'axe, avec ses réglages (F10 › Dessin)."""
        from .. import tools as T
        from ..options import value
        self.canvas.measured.emit(tr('Ligne d\'axe : cliquez le premier trait droit'))
        return T.CenterLineTool(self.canvas, value(self.settings, 'axe/debord'), value(self.settings, 'axe/tirets'),
                                value(self.settings, 'axe/echelle'))

    def _tan_circle_tool(self):
        """Outil cercle tangent, après son rayon (None : abandon)."""
        from PySide6.QtWidgets import QInputDialog
        from .. import tools as T
        r, ok = QInputDialog.getDouble(self, tr('Cercle tangent'),
                                       tr('Rayon (mm) — 0 : cercle tangent à trois objets'),
                                       float(self.settings.value('dessin/cercle_tangent', 5.0) or 0.0),
                                       0.0, 100000.0, 3)
        if not ok:
            return None
        self.settings.setValue('dessin/cercle_tangent', r)
        self.canvas.tan_circle_radius = r
        self.canvas.measured.emit(tr('Cercle tangent : cliquez le premier objet, près du point de contact'))
        return T.TanCircleTool(self.canvas)

    def _dline_tool(self):
        """Outil ligne double : avec les derniers réglages ; la première fois ou Ctrl+clic, après sa fenêtre (None : abandon)."""
        import json

        from .. import tools as T
        o = getattr(self.canvas, 'dline', None)
        if not o:
            try:
                o = json.loads(str(self.settings.value('ligne_double/reglages', '') or ''))
            except ValueError:
                o = None
        if not isinstance(o, dict) or not o or self._ctrl_held():
            o = self.dline_dialog(o if isinstance(o, dict) else {})
            if o is None:
                return None
            self.settings.setValue('ligne_double/reglages', json.dumps(o))
        self.canvas.dline = o
        return T.DoubleLineTool(self.canvas)

    def dline_dialog(self, cur: dict):
        """Réglages de la ligne double : {'left', 'right', 'corners', 'ends'} ou None."""
        from ..dline_dialog import DoubleLineDialog
        d = DoubleLineDialog(self, cur)
        return d.values() if d.exec() == QDialog.DialogCode.Accepted else None

    def set_intuitive_snap(self, on: bool) -> None:
        """Accrochage intuitif de la cotation (gardé dans les réglages)."""
        self.canvas.intuitive_snap = bool(on)
        self.settings.setValue('accrochage/intuitif', bool(on))

    def _point_mode(self, kind: str) -> bool:
        if not self.canvas.start_point_mode(kind):
            self.statusBar().showMessage(tr('Choisissez d\'abord un outil (trait, cote, déplacement…).'), 5000)
            return False
        self.statusBar().showMessage(tr('Milieu : premier point') if kind == 'm2p' else tr('Depuis : point de base'),
                                     5000)
        return True

    def _ask_offset(self):
        """Décalage (X, Y) depuis le point de base ; None : abandon."""
        from PySide6.QtWidgets import QInputDialog
        from ...core.calc import numbers
        label, text = tr('Décalage X ; Y (mm)'), '0 ; 0'
        while True:
            text, ok = QInputDialog.getText(self, tr('Depuis un point'), label, text=text)
            if not ok:
                return None
            parts, bad = numbers(text)
            if len(parts) == 2 and not bad:
                return parts[0], parts[1]
            label = tr('Décalage X ; Y (mm)') + '\n' + tr('Deux nombres, ici « {0} » : par exemple « 12,5 ; -3 »'
                                                          ).format(text.strip())   # redemandé, ce qui est tapé gardé

    def _snap_polar(self, on: bool) -> None:
        """Repérage polaire (Maj+F12) ; l'activer allume aussi l'accrochage."""
        sn = self.canvas.snap
        sn.polar = bool(on)
        self._snap_keep()
        try:
            sn.polar_step = float(self.settings.value('accrochage/pas_polaire', 15.0))
        except (TypeError, ValueError):
            sn.polar_step = 15.0
        if on and not self.A['snap'].isChecked():
            self.A['snap'].setChecked(True)
        self._snap_status()
        self.canvas.overlay_update()

    def boundary_gap_dialog(self, value: float | None = None) -> float | None:
        """Écart toléré du contour de zone (mm)."""
        if value is None:
            from PySide6.QtWidgets import QInputDialog
            v, ok = QInputDialog.getDouble(self, tr('Contour de zone'),
                                           tr('Écart toléré entre les traits (mm, 0 : zones fermées seulement)'),
                                           float(self.canvas.boundary_gap), 0.0, 1000.0, 3)
            if not ok:
                return None
            value = v
        self.settings.setValue('dessin/ecart_contour', float(value))
        self.canvas.boundary_gap = float(value)
        return float(value)

    def polar_step_dialog(self, value: float | None = None) -> float | None:
        """Pas du repérage polaire (degrés)."""
        if value is None:
            from PySide6.QtWidgets import QInputDialog
            v, ok = QInputDialog.getDouble(self, tr('Repérage polaire'), tr('Pas des angles (°)'),
                                           self.canvas.snap.polar_step, 1.0, 90.0, 1)
            if not ok:
                return None
            value = v
        self.settings.setValue('accrochage/pas_polaire', float(value))
        self.canvas.snap.polar_step = float(value)
        return float(value)

    # --- marqueurs du repérage (F11) : à la main d'office (demande du 19/12) -----------------------------------------
    def _keys_of(self, name: str) -> str:
        """La touche d'une commande telle qu'on la lit (elle se règle dans F10 › Raccourcis) ; sans touche, son nom."""
        from PySide6.QtGui import QKeySequence
        s = self.A[name].shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        return s.replace('Shift+', tr('Maj+')) if s else f'« {self.A[name].text()} »'

    def snap_marks_help(self) -> str:
        """Le mode d'emploi du repérage, avec les touches du moment."""
        if self.canvas.snap.auto_marks:
            return tr('Repérage : les points accrochés survolés sont marqués tout seuls (les {0} derniers), le curseur '
                      's’aligne dessus ; {1} : tout effacer').format(TRACK_MAX, self._keys_of('snap_marks_clear'))
        return tr('Repérage : {0} pose un marqueur sur le point accroché sous le curseur, ou le retire ; le curseur '
                  's’aligne sur les marqueurs posés ; {1}, ou Échap avec la flèche : tout effacer').format(
                      self._keys_of('snap_mark'), self._keys_of('snap_marks_clear'))

    def _say_snap(self, text: str) -> None:
        self.statusBar().clearMessage()                  # (deux fois la même réponse : dite deux fois)
        self.statusBar().showMessage(text, 8000)
        self._last_cmd = ('', 0.0)                       # posé pendant un geste : le pas d'annulation garde son nom

    def snap_mark(self) -> str:
        """Marqueur de repérage posé ou retiré sur le point accroché sous le pointeur (`Canvas.toggle_snap_mark`)."""
        what, p = self.canvas.toggle_snap_mark()
        key, n = self._keys_of('snap_mark'), len(self.canvas.snap.tracked)
        if what == 'pose':
            ox, oy = self.canvas.origin
            text = tr('Marqueur posé en X {0}, Y {1} ({2} sur {3}) : le curseur s’aligne dessus ; {4} de nouveau : le '
                      'retirer').format(f'{p[0] - ox:.3f}', f'{p[1] - oy:.3f}', n, MARK_MAX, key)
        elif what == 'retire':
            text = tr('Marqueur retiré ; il en reste {0}').format(n)
        elif what == 'plein':
            text = tr('{0} marqueurs au plus : {1} sur l’un d’eux le retire, {2} les efface tous').format(
                MARK_MAX, key, self._keys_of('snap_marks_clear'))
        elif what == 'eteint':
            text = tr('Repérage éteint : {0} l’allume, puis {1} pose un marqueur').format(
                self._keys_of('snap_tracking'), key)
        elif what == 'accrochage':
            text = tr('Accrochage éteint : {0} l’allume, puis {1} pose un marqueur').format(self._keys_of('snap'), key)
        elif what == 'auto':
            text = tr('Les marqueurs se posent tout seuls au survol ; pour les choisir : « Marqueurs : à la main » '
                      '(F3, ou clic droit sur Repérage)')
        else:
            text = tr('Pas de point accroché sous le curseur : approchez-le d’un nœud, d’une intersection, d’un '
                      'centre… (points choisis par F3), puis {0}').format(key)
        self._snap_status()
        self._say_snap(text)
        return what

    def snap_marks_clear(self) -> int:
        """Tous les marqueurs du repérage effacés, aussi pendant un tracé ; leur nombre."""
        n = self.canvas.forget_marks()
        self._say_snap(tr('{0} marqueur(s) effacé(s)').format(n) if n else tr('Aucun marqueur à effacer'))
        return n

    def set_snap_marks(self, how: str) -> None:
        """Marqueurs du repérage posés à la main ('main') ou tout seuls au survol ('auto') : retenu (F10 › Dessin)."""
        self.settings.setValue('accrochage/marqueurs', how)
        self._apply_snap_marks()
        self._say_snap(self.snap_marks_help())

    def _apply_snap_marks(self) -> None:
        """Le réglage `accrochage/marqueurs` au plan de travail, à la barre d'état et au panneau F3."""
        from ..options import value as option
        sn, auto = self.canvas.snap, option(self.settings, 'accrochage/marqueurs') == 'auto'
        if sn.auto_marks != auto:
            sn.auto_marks = auto
            self.canvas.forget_marks(everywhere=True)    # ceux de l'autre façon ne restent pas
            self.canvas.overlay_update()
        self._snap_status()
        if getattr(self, '_snap_window', None) is not None:
            self._snap_window.sync()

    def _snap_marks_menu(self, m) -> None:
        """Clic droit sur Accrochage, Repérage ou Marqueur : à la main ou automatiques, et tout effacer."""
        from PySide6.QtGui import QActionGroup
        g = QActionGroup(m)
        for how, text in (('main', tr('Marqueurs : à la main')), ('auto', tr('Marqueurs : automatiques, au survol'))):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(self.canvas.snap.auto_marks == (how == 'auto'))
            g.addAction(a)
            a.triggered.connect(lambda _=False, h=how: self.set_snap_marks(h))
        m.addAction(self.A['snap_marks_clear'])
        m.addSeparator()

    def _snap_tracking(self, on: bool) -> None:
        """Repérage d'accrochage (F11) ; l'activer allume aussi l'accrochage."""
        sn = self.canvas.snap
        sn.tracking = bool(on)
        self._snap_keep()
        sn.clear_tracking()
        self.canvas.forget_marks(everywhere=True)
        if on and not self.A['snap'].isChecked():
            self.A['snap'].setChecked(True)
        self._snap_status()
        if on and getattr(self, '_snap_kept', False) and not getattr(self, '_agent_visit', 0):
            self._say_snap(self.snap_marks_help())       # allumé par l'utilisateur (pas au lancement) : le geste
        self.canvas.overlay_update()

    def _snap_mode(self, kind: str, on: bool) -> None:
        (self.canvas.snap.modes.add if on else self.canvas.snap.modes.discard)(kind)
        self._snap_keep()
        self._snap_status()

    def _cycle_snap(self, d: int) -> None:
        modes = self.canvas.snap.modes
        names = [m for _, m in self.SNAP_PRESETS]
        i = next((j for j, m in enumerate(names) if m == modes), -1)
        name, new = self.SNAP_PRESETS[(i + d) % len(self.SNAP_PRESETS)]
        for k in ('node', 'intersection', 'middle', 'center', 'centroid', 'quadrant', 'perpendicular', 'tangent',
                  'extension', 'parallel', 'guide', 'nearest', 'grid'):
            self.A[f'snap_{k}'].setChecked(k in new)
        if not self.A['snap'].isChecked():
            self.A['snap'].setChecked(True)
        self.statusBar().showMessage(tr('Accrochage : {0}').format(name), 2000)
