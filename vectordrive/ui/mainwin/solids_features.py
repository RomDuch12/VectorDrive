"""Fenêtre principale : volumes : coques, arêtes et faces, filetages, plasturgie, tôlerie, extrusions.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `SolidsFeaturesMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from ...core import progress
from ...core.document import Shape
from ...core.progress import Cancelled
from ..canvas import _leaves
from ...i18n import tr


class SolidsFeaturesMixin:
    """Méthodes de la fenêtre principale : volumes : coques, arêtes et faces, filetages, plasturgie, tôlerie,
    extrusions."""

    def _solid_each(self, title: str, fn, pairs: list) -> list:
        """`fn(volume)` appliqué à chaque volume choisi (barre de progression),
        résultats à leur place."""
        from ...core import solids as SO
        from ..progress import run
        out = []
        try:
            for it, s in pairs:
                out.append((it, [run(self, title, fn, s)]))
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        return self._swap_solids(out)

    def _solid_run(self, title: str, work, *args, error: str = 'Volume impossible : {0}'):
        """`work(*args)`, calcul suivi (avancement, Annuler) ; None : annulé, ou impossible (dit en bas)."""
        from ...core import solids as SO
        from ..progress import run
        try:
            return run(self, title, work, *args)
        except Cancelled:
            return None
        except (SO.SolidError, KeyError) as ex:
            self.statusBar().showMessage(tr(error).format(ex), 6000)
            return None

    def solid_shell(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_coque', tr('Coque'),
                      [('thickness', float, 2.0, tr('Épaisseur des parois (mm)')),
                       ('direction', str, 'inside', tr('Parois')),
                       ('open_top', bool, False, tr('Ouverte par le dessus')),
                       ('open_bottom', bool, False, tr('Ouverte par le dessous')),
                       ('open_xmin', bool, False, tr('Ouverte côté X−')),
                       ('open_xmax', bool, False, tr('Ouverte côté X+')),
                       ('open_ymin', bool, False, tr('Ouverte côté Y−')),
                       ('open_ymax', bool, False, tr('Ouverte côté Y+'))],
                      choices={'direction': [('inside', tr('Dedans (l\'encombrement ne change pas)')),
                                             ('outside', tr('Dehors (le volume devient le vide)')),
                                             ('both', tr('Des deux côtés (moitié de l\'épaisseur)'))]},
                      params=params) if pairs else None
        if p is None:
            return []
        sides = [k for k, key in (('-z', 'open_bottom'), ('-x', 'open_xmin'), ('+x', 'open_xmax'),
                                  ('-y', 'open_ymin'), ('+y', 'open_ymax')) if p[key]]
        return self._solid_each(tr('Coque'), lambda s: SO.shell(s, float(p['thickness']), bool(p['open_top']),
                                                                open_sides=sides, direction=p['direction']), pairs)

    def solid_round(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_arrondi', tr('Arrondir les arêtes'),
                      [('radius', float, 1.0, tr('Rayon (mm)')),
                       ('concave', bool, False, tr('Arrondir aussi les arêtes rentrantes'))],
                      params=params) if pairs else None
        if p is None:
            return []
        return self._solid_each(tr('Arrondir les arêtes'),
                                lambda s: SO.round_edges(s, float(p['radius']), bool(p['concave'])), pairs)

    def solid_edges(self, params: dict | None = None) -> list:
        """Congés et chanfreins sur les arêtes qu'on clique (core.edge_blend)."""
        from ...core import edge_blend as EB
        pairs = self._need_solids()
        if not pairs:
            return []
        if len(pairs) > 1:
            self.statusBar().showMessage(tr('Choisissez un seul volume : les arêtes se cliquent sur lui.'), 6000)
            return []
        if params is None:
            params = self._edges_dialog(pairs[0][1])
            if params is None:
                return []
        title = tr('Congés et chanfreins')
        p = self._ask('solide_aretes', title,
                      [('radius', float, 2.0, tr('Rayon ou distance (mm)')),
                       ('kind', str, 'fillet', tr('Forme')),
                       ('radius_end', float, 0.0, tr('À l’autre bout (mm)'))],
                      choices={'kind': [('fillet', tr('Congé')), ('chamfer', tr('Chanfrein'))]}, params=params)
        return self._solid_each(title, lambda s: EB.apply(s, p), pairs)

    def _edges_dialog(self, solid):
        """La fenêtre des arêtes ; une étape reprise la retrouve avec ses arêtes. None : abandon."""
        from ...core import history3d as HI
        from ..edges3d_dialog import EdgesDialog
        prefill = self._hist_prefill
        if self._replaying and prefill is None:
            raise HI.HistoryError(tr('Cette étape ne garde pas ses réglages.'))
        last = prefill if prefill is not None else self.settings.value('cad/solide_aretes', None)
        dlg = EdgesDialog(self, solid, last if isinstance(last, dict) else None)
        if not dlg.exec():
            if prefill is not None:
                raise HI.HistoryCancelled()
            return None
        out = dlg.values()
        if prefill is None:                              # les réglages retenus, pas les arêtes : elles sont à ce volume
            self.settings.setValue('cad/solide_aretes', {k: out[k] for k in ('kind', 'radius', 'radius_end')})
        return out

    def _faces_dialog(self, make, solid, key: str, keep: tuple) -> dict | None:
        """Une fenêtre où l'on clique des faces : son résultat, ou None. Une étape d'historique rouverte y
        retrouve ses réglages et ses faces ; sinon les derniers réglages, pas les faces : elles sont à ce volume."""
        from ...core import history3d as HI
        prefill = self._hist_prefill
        if self._replaying and prefill is None:
            raise HI.HistoryError(tr('Cette étape ne garde pas ses réglages.'))
        last = prefill if prefill is not None else self.settings.value(key, None)
        dlg = make(self, solid, last if isinstance(last, dict) else None)
        if not dlg.exec():
            if prefill is not None:
                raise HI.HistoryCancelled()
            return None
        out = dlg.values()
        if prefill is None:
            self.settings.setValue(key, {k: out[k] for k in keep})
        return out

    def _one_solid_for_faces(self) -> list:
        pairs = self._need_solids()
        if len(pairs) > 1:
            self.statusBar().showMessage(tr('Choisissez un seul volume : les faces se cliquent sur lui.'), 6000)
            return []
        return pairs

    def solid_delete_faces(self, params: dict | None = None) -> list:
        """Supprimer les faces qu'on clique (core.face_delete)."""
        from ...core import face_delete as FD
        pairs = self._one_solid_for_faces()
        if not pairs:
            return []
        if params is None:
            from ..draft3d_dialog import DeleteFacesDialog
            params = self._faces_dialog(DeleteFacesDialog, pairs[0][1], 'cad/solide_suppr_faces', ())
            if params is None:
                return []
        title = tr('Supprimer des faces')
        p = self._ask('solide_suppr_faces', title, [], params=params)
        return self._solid_each(title, lambda s: FD.apply(s, p), pairs)

    def solid_move_faces(self, params: dict | None = None) -> list:
        """Déplacer les faces qu'on clique (core.face_move)."""
        from ...core import face_move as FM
        pairs = self._one_solid_for_faces()
        if not pairs:
            return []
        if params is None:
            from ..draft3d_dialog import MoveFacesDialog
            params = self._faces_dialog(MoveFacesDialog, pairs[0][1], 'cad/solide_faces', ('mode', 'distance', 'dx', 'dy', 'dz'))
            if params is None:
                return []
        title = tr('Déplacer des faces')
        p = self._ask('solide_faces', title,
                      [('distance', float, 1.0, tr('Distance (mm)')),
                       ('dx', float, 0.0, 'X (mm)'), ('dy', float, 0.0, 'Y (mm)'), ('dz', float, 0.0, 'Z (mm)')],
                      params=params)
        return self._solid_each(title, lambda s: FM.apply(s, p), pairs)

    def solid_draft(self, params: dict | None = None) -> list:
        """Dépouille des faces qu'on clique (core.draft3d)."""
        from ...core import draft3d as DR
        pairs = self._one_solid_for_faces()
        if not pairs:
            return []
        if params is None:
            from ..draft3d_dialog import DraftDialog
            params = self._faces_dialog(DraftDialog, pairs[0][1], 'cad/solide_depouille', ('angle', 'pull'))
            if params is None:
                return []
        title = tr('Dépouille')
        p = self._ask('solide_depouille', title,
                      [('angle', float, 3.0, tr('Angle (°)')),
                       ('pull', str, 'z+', tr('Démoulage')),
                       ('neutral', float, 0.0, tr('Plan neutre (mm)'))],
                      params=params)
        return self._solid_each(title, lambda s: DR.apply(s, p), pairs)

    def solid_offset(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_decalage', tr('Décaler le volume'),
                      [('distance', float, 1.0, tr('Distance (mm, négatif : aminci)'))], params=params) if pairs else None
        if p is None:
            return []
        return self._solid_each(tr('Décaler le volume'), lambda s: SO.offset(s, float(p['distance'])), pairs)

    def solid_smooth(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_lisser', tr('Lisser le maillage'),
                      [('steps', int, 2, tr('Subdivisions de chaque arête')),
                       ('sharp', float, 52.5, tr('Arêtes gardées vives au-delà de (°)'))], params=params) if pairs else None
        if p is None:
            return []
        return self._solid_each(tr('Lisser le maillage'), lambda s: SO.smooth(s, int(p['steps']), float(p['sharp'])),
                                pairs)

    def solid_presspull(self, params: dict | None = None) -> list:
        """Tirer / pousser : un volume et des formes fermées choisis."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        regions = self._solid_profiles()
        if len(pairs) != 1 or not regions:
            self.statusBar().showMessage(tr('Choisissez un volume et des formes fermées posées sur lui.'), 6000)
            return []
        p = self._ask('solide_tirer', tr('Tirer / pousser'),
                      [('height', float, 2.0, tr('Hauteur (mm ; positif : tirer, négatif : pousser)')),
                       ('top', bool, True, tr('Depuis le dessus du volume (sinon depuis Z de départ)')),
                       ('z0', float, 0.0, tr('Z de départ (mm)'))], params=params)
        if p is None:
            return []
        it, s = pairs[0]
        z0 = None if p['top'] else float(p['z0'])
        try:
            from ..progress import run
            for r in regions:
                s = run(self, tr('Tirer / pousser'), SO.presspull, s, r.path, float(p['height']), z0)
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        out = self._swap_solids([(it, [s])] + [(r, []) for r in regions])
        return out

    def _solid_spots(self) -> list:
        """[(x, y, diamètre ou None)] : les marqueurs choisis, puis le centre
        et le diamètre des cercles choisis (pas les volumes) ; à défaut les
        points de _solid_centers."""
        from ...core import solids as SO
        from ...core.shapes import fit_circle
        _onto, markers, others = self._typeart_selection()
        spots = [(x, y, None) for x, y in markers]
        for it in others:
            if isinstance(it, Shape) and not SO.is_solid(it):
                for c in it.path.contours:
                    f = fit_circle(c, 0.02) if c.closed else None
                    if f:
                        spots.append((f[0][0], f[0][1], 2.0 * f[1]))
        return spots or [(x, y, None) for x, y in self._solid_centers()]

    def solid_coil(self, params: dict | None = None) -> list:
        """Ressort (COIL, d'après SolidCraft) sur les marqueurs ou les cercles
        choisis (diamètre du cercle), sinon au centre des objets choisis ou de
        la plaque."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        p = self._ask('solide_ressort', tr('Ressort'),
                      [('diameter', float, 20.0, tr('Diamètre (mm ; un cercle choisi donne le sien)')),
                       ('position', str, 'centre', tr('Diamètre pris')),
                       ('section', str, 'ronde', tr('Section')),
                       ('size', float, 2.0, tr('Taille de la section (mm : diamètre ou côté)')),
                       ('pitch', float, 5.0, tr('Pas (mm, montée par tour)')),
                       ('turns', float, 6.0, tr('Nombre de tours')),
                       ('start', float, 0.0, tr('Départ (°, depuis l\'axe X)')),
                       ('left', bool, False, tr('Enroulé à gauche')),
                       ('z0', float, 0.0, tr('Z du dessous (mm)'))],
                      choices={'position': [('centre', tr('Au milieu de la section')),
                                            ('dedans', tr('Hors tout (section dedans)')),
                                            ('dehors', tr('Intérieur (section dehors)'))],
                               'section': [('ronde', tr('Ronde')), ('carree', tr('Carrée'))]}, params=params)
        if p is None:
            return []
        pos = {'dedans': -1, 'dehors': 1}.get(p['position'], 0)
        tool = self.canvas.current_tool_index

        def coils(spots):
            out = []
            for k, (x, y, dia) in enumerate(spots):
                progress.step(k, len(spots), 'Objet {0} sur {1}')
                s = SO.coil(x, y, float(p['z0']), dia or float(p['diameter']), float(p['pitch']), float(p['turns']),
                            float(p['size']), p['section'] == 'carree', pos, float(p['start']), bool(p['left']))
                s.name = tr('Ressort')
                out.append(SO.make_shape(s, tool))
            return out
        return self._put_solids(self._solid_run(tr('Ressort'), coils, self._solid_spots()) or [])

    def solid_thread(self, params: dict | None = None) -> list:
        """Filetage ISO modélisé (d'après SolidCraft) : tige filetée sur les
        marqueurs ou les cercles choisis, ou taraudage du volume choisi à ces
        endroits. Désignation vide : d'après le diamètre du cercle (celui de
        la tige, ou du perçage pour un taraudage)."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        p = self._ask('solide_filetage', tr('Filetage'),
                      [('mode', str, 'tige', tr('Filetage')),
                       ('designation', str, 'M8', tr('Désignation (M8, M8x1 ; vide : d\'après le cercle choisi — '
                                                    'diamètre de la tige, ou du perçage pour un taraudage)')),
                       ('length', float, 20.0, tr('Longueur de la tige ou profondeur filetée (mm)')),
                       ('through', bool, False, tr('Taraudage débouchant')),
                       ('left', bool, False, tr('Filet à gauche')),
                       ('chamfer', bool, True, tr('Bouts de la tige chanfreinés')),
                       ('z0', float, 0.0, tr('Z du dessous de la tige (mm)'))],
                      choices={'mode': [('tige', tr('Tige filetée')),
                                        ('taraudage', tr('Taraudage du volume choisi'))]}, params=params)
        if p is None:
            return []
        internal = p['mode'] == 'taraudage'
        pairs = self._selected_solids() if internal else []
        if internal and len(pairs) != 1:
            self.statusBar().showMessage(tr('Choisissez un volume (et des marqueurs ou des cercles où le tarauder).'),
                                         6000)
            return []
        try:
            jobs = []
            for x, y, dia in self._solid_spots():
                des = str(p['designation']).strip()
                if not des:
                    m = SO.metric_for(dia, internal) if dia else None
                    if m is None:
                        raise SO.SolidError(tr('désignation vide : choisissez des cercles de la taille voulue ou '
                                               'donnez-la (M8…)'))
                    des = SO.format_metric(*m)
                jobs.append((x, y, des))
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        tool = self.canvas.current_tool_index
        if internal:
            it, s = pairs[0]
            s = self._solid_run(tr('Filetage'), SO.tapped_holes, s, [
                (*job, float(p['length']), bool(p['through']), bool(p['left'])) for job in jobs])
            return self._swap_solids([(it, [s])]) if s is not None else []

        def rods():
            out = []
            for k, (x, y, des) in enumerate(jobs):
                progress.step(k, len(jobs), 'Objet {0} sur {1}')
                s = SO.threaded_rod(x, y, float(p['z0']), float(p['length']), des, bool(p['left']),
                                    bool(p['chamfer']))
                s.name = tr('Tige filetée') + ' ' + des
                out.append(SO.make_shape(s, tool))
            return out
        return self._put_solids(self._solid_run(tr('Filetage'), rods) or [])

    def solid_hole(self, params: dict | None = None) -> list:
        """Perçages 3D (d'après SolidCraft) dans le volume choisi, sur les
        marqueurs ou les cercles choisis (diamètre du cercle). Annulable."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        if len(pairs) != 1:
            self.statusBar().showMessage(tr('Choisissez un volume (et des marqueurs ou des cercles où le percer).'),
                                         6000)
            return []
        p = self._ask('solide_percage', tr('Perçage 3D'),
                      [('kind', str, 'simple', tr('Perçage')),
                       ('diameter', float, 6.6, tr('Diamètre (mm ; un cercle choisi donne le sien)')),
                       ('through', bool, False, tr('Débouchant')),
                       ('depth', float, 10.0, tr('Profondeur (mm)')),
                       ('point', bool, True, tr('Pointe de foret au fond')),
                       ('tip_angle', float, 118.0, tr('Angle de la pointe (°)')),
                       ('cb_diameter', float, 0.0, tr('Lamage : diamètre (mm ; 0 : 1,8 × le trou)')),
                       ('cb_depth', float, 0.0, tr('Lamage : profondeur (mm ; 0 : le diamètre du trou)')),
                       ('cs_diameter', float, 0.0, tr('Fraisure : diamètre (mm ; 0 : 2 × le trou)')),
                       ('cs_angle', float, 90.0, tr('Fraisure : angle (°)'))],
                      choices={'kind': [(k, tr(v)) for k, v in SO.HOLES.items()]}, params=params)
        if p is None:
            return []
        it, s = pairs[0]
        s = self._solid_run(tr('Perçage 3D'), SO.holes, s, [
            (x, y, dia or float(p['diameter']), None if p['through'] else float(p['depth']), p['kind'],
             bool(p['point']), float(p['tip_angle']), float(p['cb_diameter']), float(p['cb_depth']),
             float(p['cs_diameter']), float(p['cs_angle'])) for x, y, dia in self._solid_spots()],
            error='Opération impossible : {0}')
        return self._swap_solids([(it, [s])]) if s is not None else []

    def solid_pipe(self, params: dict | None = None) -> list:
        """Tube (PIPE, d'après SolidCraft) le long de chaque trait choisi."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        lines = [it for it in _leaves(self.canvas.selection) if isinstance(it, Shape) and not SO.is_solid(it)
                 and it.path.contours]
        if not lines:
            self.statusBar().showMessage(tr('Sélectionnez des traits.'), 5000)
            return []
        p = self._ask('solide_tube', tr('Tube'),
                      [('diameter', float, 10.0, tr('Diamètre extérieur (mm)')),
                       ('wall', float, 0.0, tr('Paroi (mm ; 0 : plein)')),
                       ('on_plane', bool, True, tr('Posé sur le plan (sinon l\'axe à Z)')),
                       ('z', float, 0.0, tr('Z de l\'axe (mm)')),
                       ('delete', bool, False, tr('Remplacer les traits par les tubes'))], params=params)
        if p is None:
            return []
        from ..progress import run
        args = float(p['diameter']), float(p['wall']), None if p['on_plane'] else float(p['z'])
        jobs = [('tube', c, args, tr('Tube'), self.canvas.current_tool_index)
                for it in lines for c in it.path.contours if c.segments]
        try:                                             # (un contour de milliers de points : des dizaines de secondes)
            out = run(self, tr('Tube'), SO.swept_shapes, jobs)
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        return self._put_solids(out, lines if p['delete'] else ())

    def solid_bounding(self, params: dict | None = None) -> list:
        """Volume englobant (d'après SolidCraft) les volumes choisis."""
        from ...core import solids as SO
        vols = [s for _it, s in self._selected_solids()]
        if not vols:
            self.statusBar().showMessage(tr('Sélectionnez des volumes.'), 5000)
            return []
        p = self._ask('solide_englobant', tr('Volume englobant'),
                      [('margin', float, 1.0, tr('Marge tout autour (mm)')),
                       ('shape', str, 'pave', tr('Forme'))],
                      choices={'shape': [('pave', tr('Pavé')), ('cylindre', tr('Cylindre d\'axe vertical'))]},
                      params=params)
        if p is None:
            return []
        try:
            s = SO.bounding(vols, float(p['margin']), p['shape'])
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        s.name = tr('Volume englobant')
        return self._put_solids([s])

    def solid_rib(self, params: dict | None = None) -> list:
        """Nervure (RIB, d'après SolidCraft) : le volume choisi et des traits."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        lines = [it for it in _leaves(self.canvas.selection) if isinstance(it, Shape) and not SO.is_solid(it)
                 and it.path.contours]
        if len(pairs) != 1 or not lines:
            self.statusBar().showMessage(tr('Choisissez un volume et les traits des nervures.'), 6000)
            return []
        p = self._ask('solide_nervure', tr('Nervure'),
                      [('thickness', float, 2.0, tr('Épaisseur (mm)')),
                       ('to_top', bool, True, tr('Jusqu\'au dessus du volume')),
                       ('top', float, 10.0, tr('Sinon : Z du dessus de la nervure (mm)')),
                       ('extend', bool, True, tr('Prolonger jusqu\'aux parois (enveloppe du volume)')),
                       ('delete', bool, True, tr('Retirer les traits'))], params=params)
        if p is None:
            return []
        it, s = pairs[0]
        try:
            for ln in lines:
                for c in ln.path.contours:
                    if c.segments:
                        s = SO.rib(s, c, float(p['thickness']), None if p['to_top'] else float(p['top']),
                                   bool(p['extend']))
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        return self._swap_solids([(it, [s])] + ([(ln, []) for ln in lines] if p['delete'] else []))

    def solid_boss(self, params: dict | None = None) -> list:
        """Bossages plastiques (BOSS, d'après SolidCraft) sur le volume choisi,
        aux marqueurs ou aux cercles choisis (diamètre du cercle)."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        if len(pairs) != 1:
            self.statusBar().showMessage(tr('Choisissez un volume (et des marqueurs ou des cercles où poser les '
                                            'bossages).'), 6000)
            return []
        p = self._ask('solide_bossage', tr('Bossage'),
                      [('diameter', float, 8.0, tr('Diamètre (mm ; un cercle choisi donne le sien)')),
                       ('height', float, 10.0, tr('Hauteur (mm, depuis le dessus de la matière)')),
                       ('hole_diameter', float, 3.0, tr('Trou : diamètre (mm ; 0 : sans trou)')),
                       ('hole_depth', float, 0.0, tr('Trou : profondeur (mm ; 0 : toute la hauteur)')),
                       ('draft', float, 0.5, tr('Dépouille (°)')),
                       ('ribs', int, 0, tr('Nervures rayonnantes (nombre)')),
                       ('rib_thickness', float, 0.0, tr('Nervures : épaisseur (mm ; 0 : 0,3 × le rayon)')),
                       ('rib_length', float, 0.0, tr('Nervures : portée (mm ; 0 : le rayon)')),
                       ('rib_offset', float, 0.0, tr('Nervures : sous le haut du bossage (mm)'))], params=params)
        if p is None:
            return []
        it, s = pairs[0]
        spots = self._solid_spots()

        def bosses(s):
            for k, (x, y, dia) in enumerate(spots):
                progress.step(k, len(spots), 'Objet {0} sur {1}')
                s = SO.boss(s, x, y, dia or float(p['diameter']), float(p['height']), float(p['hole_diameter']),
                            float(p['hole_depth']), float(p['draft']), int(p['ribs']), float(p['rib_thickness']),
                            float(p['rib_length']), float(p['rib_offset']))
            return s
        s = self._solid_run(tr('Bossage'), bosses, s, error='Opération impossible : {0}')
        return self._swap_solids([(it, [s])]) if s is not None else []

    def solid_lip(self, params: dict | None = None) -> list:
        """Lèvre ou rainure (LIP, GROOVE, d'après SolidCraft) le long du bord
        des volumes coqués choisis, sur leur dessus."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        if not pairs:
            self.statusBar().showMessage(tr('Choisissez des volumes coqués ouverts (Coque, dessus ouvert).'), 6000)
            return []
        p = self._ask('solide_levre', tr('Lèvre ou rainure'),
                      [('mode', str, 'levre', tr('Mode')),
                       ('width', float, 1.0, tr('Largeur (mm)')),
                       ('height', float, 1.5, tr('Hauteur de la lèvre ou profondeur de la rainure (mm)')),
                       ('gap', float, 0.1, tr('Rainure : jeu en largeur et en profondeur (mm)')),
                       ('side', str, 'interieur', tr('Arête du bord'))],
                      choices={'mode': [('levre', tr('Lèvre')), ('rainure', tr('Rainure'))],
                               'side': [('interieur', tr('Intérieure')), ('exterieur', tr('Extérieure'))]},
                      params=params)
        if p is None:
            return []
        try:
            mapping = [(it, [SO.lip(s, float(p['width']), float(p['height']), p['mode'] == 'rainure',
                                    float(p['gap']), p['side'] == 'exterieur')]) for it, s in pairs]
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        return self._swap_solids(mapping)

    def _plastic_put(self, make, separate: bool, z: float) -> list:
        """Pièces plastiques `make(x, y, z0, join)` aux marqueurs choisis :
        posées sur le dessus de la matière du volume choisi et réunies à lui
        (sauf `separate`), sans volume posées à Z."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        _onto, markers, _others = self._typeart_selection()
        try:
            if not pairs:
                return self._put_solids([make(x, y, z, False) for x, y in markers])
            it, s = pairs[0]
            tools = []
            for x, y in markers:
                top = SO.top_at(s, x, y)
                if top is None:
                    raise SO.SolidError('pas de matière sous un marqueur')
                tools.append(make(x, y, top, not separate))
            if separate:
                return self._put_solids(tools)
            u = SO.boolean('union', [s] + tools)
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        u.name, u.color = s.name, s.color
        return self._swap_solids([(it, [u])])

    def _plastic_ready(self) -> bool:
        _onto, markers, _others = self._typeart_selection()
        if markers and len(self._selected_solids()) <= 1:
            return True
        self.statusBar().showMessage(tr('Choisissez des marqueurs, et au plus un volume où poser les pièces.'), 6000)
        return False

    def solid_snap_fit(self, params: dict | None = None) -> list:
        """Clips à crochet (SNAP FIT, d'après SolidCraft) aux marqueurs
        choisis, sur le volume choisi ou à part."""
        from ...core import solids as SO
        if not self._plastic_ready():
            return []
        p = self._ask('solide_clip', tr('Clip'),
                      [('length', float, 12.0, tr('Bras : longueur (mm)')),
                       ('thickness', float, 1.5, tr('Bras : épaisseur (mm)')),
                       ('width', float, 6.0, tr('Bras : largeur (mm)')),
                       ('catch_depth', float, 1.0, tr('Crochet : saillie (mm)')),
                       ('catch_length', float, 3.0, tr('Crochet : hauteur (mm)')),
                       ('angle', float, 0.0, tr('Crochet : direction (°)')),
                       ('base_height', float, 0.0, tr('Pied sous le dessus (mm)')),
                       ('z', float, 0.0, tr('Z sans volume choisi (mm)')),
                       ('separate', bool, False, tr('Volumes à part'))], params=params)
        if p is None:
            return []
        dims = [float(p[k]) for k in ('length', 'thickness', 'width', 'catch_depth', 'catch_length')]
        return self._plastic_put(lambda x, y, z0, join: SO.snap_fit(
            x, y, z0, *dims, angle=float(p['angle']), base_height=float(p['base_height']), join=join),
            bool(p['separate']), float(p['z']))

    def solid_rest(self, params: dict | None = None) -> list:
        """Appuis (REST, d'après SolidCraft) aux marqueurs choisis, sur le
        volume choisi ou à part."""
        from ...core import solids as SO
        if not self._plastic_ready():
            return []
        p = self._ask('solide_appui', tr('Appui'),
                      [('shape', str, 'rond', tr('Forme')),
                       ('width', float, 6.0, tr('Diamètre ou largeur (mm)')),
                       ('length', float, 10.0, tr('Rectangle : longueur (mm)')),
                       ('angle', float, 0.0, tr('Rectangle : direction de la longueur (°)')),
                       ('height', float, 1.0, tr('Hauteur (mm)')),
                       ('draft', float, 0.0, tr('Dépouille (°)')),
                       ('thickness', float, 0.0, tr('Paroi (mm ; 0 : plein)')),
                       ('z', float, 0.0, tr('Z sans volume choisi (mm)')),
                       ('separate', bool, False, tr('Volumes à part'))],
                      choices={'shape': [('rond', tr('Rond')), ('rectangle', tr('Rectangle'))]}, params=params)
        if p is None:
            return []
        ln = float(p['length']) if p['shape'] == 'rectangle' else 0.0
        return self._plastic_put(lambda x, y, z0, join: SO.rest(
            x, y, z0, float(p['width']), float(p['height']), ln, float(p['angle']), float(p['draft']),
            float(p['thickness']), join=join), bool(p['separate']), float(p['z']))

    def solid_wrap_emboss(self, params: dict | None = None) -> list:
        """Relief ou gravure enroulé sur un cylindre (EMBOSS, d'après
        SolidCraft) : le volume choisi et des formes fermées ou des textes."""
        from ...cam import strategies as S
        from ...core import solids as SO
        from ...core.geom import Path
        pairs = self._selected_solids()
        items = [it for it in _leaves(self.canvas.selection) if not SO.is_solid(it)
                 and (g := S.item_geometry(it)) is not None and any(c.closed for c in g.contours)]
        if len(pairs) != 1 or not items:
            self.statusBar().showMessage(tr('Choisissez un volume cylindrique couché et les formes ou les textes à '
                                            'y enrouler.'), 6000)
            return []
        p = self._ask('solide_relief_cylindre', tr('Relief sur cylindre'),
                      [('mode', str, 'relief', tr('Mode')),
                       ('depth', float, 0.5, tr('Hauteur du relief ou profondeur de gravure (mm)')),
                       ('axis', str, 'auto', tr('Axe du cylindre')),
                       ('radius', float, 0.0, tr('Rayon (mm ; 0 : d\'après le volume)')),
                       ('delete', bool, False, tr('Retirer les formes et les textes'))],
                      choices={'mode': [('relief', tr('En relief')), ('gravure', tr('Gravé'))],
                               'axis': [('auto', tr('D\'après le volume')), ('x', 'X'), ('y', 'Y')]},
                      params=params)
        if p is None:
            return []
        it, s = pairs[0]
        path = Path([c for g in items for c in S.item_geometry(g).contours if c.closed])
        try:
            s = SO.wrap_emboss(s, path, float(p['depth']), p['mode'] == 'gravure', p['axis'], float(p['radius']))
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        return self._swap_solids([(it, [s])] + ([(g, []) for g in items] if p['delete'] else []))

    def solid_sheet(self, params: dict | None = None) -> list:
        """Tôles pliées (CONTOUR FLANGE, d'après SolidCraft) le long des
        chaînes de traits droits choisies, et leurs développés à plat, sous
        les traits : flan et axes de pli."""
        from ...core import solids as SO
        from ...core.geom import Line, Path, Contour, rect
        if not self._solids_ready():
            return []
        lines = [it for it in self.canvas.selection if isinstance(it, Shape) and not SO.is_solid(it)
                 and it.path.contours and all(not c.closed and c.segments for c in it.path.contours)]
        if not lines:
            self.statusBar().showMessage(tr('Sélectionnez des chaînes ouvertes de traits droits.'), 6000)
            return []
        p = self._ask('solide_tole', tr('Tôle pliée'),
                      [('thickness', float, 1.5, tr('Épaisseur (mm)')),
                       ('height', float, 40.0, tr('Hauteur (mm)')),
                       ('radius', float, 1.5, tr('Rayon intérieur de pliage (mm)')),
                       ('k_factor', float, 0.44, tr('Facteur K (position de la fibre neutre)')),
                       ('side', str, 'gauche', tr('Matière du côté')),
                       ('hem_start', float, 0.0, tr('Ourlet au début : longueur (mm ; 0 : sans)')),
                       ('hem_end', float, 0.0, tr('Ourlet à la fin : longueur (mm ; 0 : sans)')),
                       ('hem_gap', float, 0.0, tr('Ourlet : jeu (mm)')),
                       ('z', float, 0.0, tr('Z (mm)')),
                       ('flat', bool, True, tr('Ajouter le développé sous les traits')),
                       ('delete', bool, False, tr('Remplacer les traits par les tôles'))],
                      choices={'side': [('gauche', tr('Gauche du sens de tracé')),
                                        ('droite', tr('Droite du sens de tracé'))]}, params=params)
        if p is None:
            return []
        t, h, r, left = float(p['thickness']), float(p['height']), float(p['radius']), p['side'] == 'gauche'
        hems, gap = (float(p['hem_start']), float(p['hem_end'])), float(p['hem_gap'])
        solids, flats, total = [], [], []
        try:
            y = min(it.path.bbox()[1] for it in lines) - 10.0 - h
            for it in lines:
                for c in it.path.contours:
                    s = SO.sheet(c, t, h, r, left, float(p['z']), hems=hems, gap=gap)
                    s.name = tr('Tôle pliée')
                    solids.append(s)
                    if p['flat']:
                        length, bends = SO.sheet_flat(c, t, r, float(p['k_factor']), left, hems, gap)
                        x0 = c.segments[0].p0[0]
                        flats.append(Shape(path=Path([rect(x0, y, length, h)]), name=tr('Développé')))
                        if bends:
                            flats.append(Shape(path=Path([Contour([Line((x0 + b[0], y), (x0 + b[0], y + h))])
                                                          for b in bends]), name=tr('Axes de pli')))
                        total.append(length)
                        y -= h + 10.0
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        tool = self.canvas.current_tool_index
        new = [SO.make_shape(s, tool) for s in solids] + flats
        for f in flats:
            f.tool = tool
        if p['delete']:
            self.canvas.selection = list(lines)
            self._replace_selection(new)
        else:
            self._add_items(new)
        if total:
            self.statusBar().showMessage(tr('Développé : {0}').format(' ; '.join(f'{v:.2f} mm' for v in total)), 8000)
        return new

    def solid_fold(self, params: dict | None = None) -> list:
        """Tôle plate pliée (SHEET FOLD, d'après SolidCraft) : le flan dans
        les contours fermés choisis (les trous restent des trous), plié le
        long des traits ouverts choisis (du premier au dernier point)."""
        from ...core import solids as SO
        from ...core.geom import Path
        if not self._solids_ready():
            return []
        shapes = [it for it in self.canvas.selection if isinstance(it, Shape) and not SO.is_solid(it)]
        closed = [c for it in shapes for c in it.path.contours if c.closed and c.segments]
        lines = []
        for it in shapes:
            for c in it.path.contours:
                if not c.closed and c.segments:
                    q = c.flatten(0.05)
                    lines.append((q[0], q[-1]))
        if not closed or not lines:
            self.statusBar().showMessage(tr('Sélectionnez le flan (contours fermés) et les traits de pli.'), 6000)
            return []
        p = self._ask('solide_pli', tr('Plier la tôle'),
                      [('thickness', float, 1.5, tr('Épaisseur (mm)')),
                       ('radius', float, 1.5, tr('Rayon intérieur de pliage (mm)')),
                       ('angle', float, 90.0, tr('Angle (°)')),
                       ('k_factor', float, 0.44, tr('Facteur K (position de la fibre neutre)')),
                       ('position', str, 'axe', tr('Trait de pli')),
                       ('direction', str, 'haut', tr('Sens')),
                       ('z', float, 0.0, tr('Z (mm)')),
                       ('delete', bool, False, tr('Remplacer le flan et les traits par la tôle'))],
                      choices={'position': [('axe', tr('Au milieu de la zone de pli')),
                                            ('debut', tr('Au début de la zone, côté fixe')),
                                            ('fin', tr('À la fin de la zone')),
                                            ('moule', tr('Sur la ligne de moule (faces extérieures prolongées)'))],
                               'direction': [('haut', tr('Vers le haut')), ('bas', tr('Vers le bas'))]},
                      params=params)
        if p is None:
            return []
        try:
            s = SO.sheet_fold(Path(closed), lines, float(p['thickness']), float(p['radius']), float(p['angle']),
                              float(p['k_factor']), p['position'], p['direction'] == 'bas', float(p['z']))
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        s.name = tr('Tôle pliée')
        new = [SO.make_shape(s, self.canvas.current_tool_index)]
        if p['delete']:
            self.canvas.selection = list(shapes)
            self._replace_selection(new)
        else:
            self._add_items(new)
        self.statusBar().showMessage(tr('{0} pli(s), {1} mm³').format(len(lines), f'{s.volume():.1f}'), 8000)
        return new

    def solid_tray(self, params: dict | None = None) -> list:
        """Bacs en tôle (SHEET BASE + EDGE FLANGE, d'après SolidCraft) dans
        les contours convexes choisis, et leurs développés à droite des
        contours : flan en croix et axes de pli."""
        from ...core import solids as SO
        from ...core.geom import Contour, Line, Path, polyline
        if not self._solids_ready():
            return []
        shapes = [it for it in self.canvas.selection if isinstance(it, Shape) and not SO.is_solid(it)
                  and any(c.closed for c in it.path.contours)]
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des contours fermés convexes de traits droits.'), 6000)
            return []
        p = self._ask('solide_bac_tole', tr('Bac en tôle'),
                      [('thickness', float, 1.5, tr('Épaisseur (mm)')),
                       ('height', float, 20.0, tr('Hauteur des bords, sous tout (mm)')),
                       ('radius', float, 1.5, tr('Rayon intérieur de pliage (mm)')),
                       ('k_factor', float, 0.44, tr('Facteur K (position de la fibre neutre)')),
                       ('z', float, 0.0, tr('Z (mm)')),
                       ('flat', bool, True, tr('Ajouter le développé à droite des contours')),
                       ('delete', bool, False, tr('Remplacer les contours par les bacs'))], params=params)
        if p is None:
            return []
        t, h, r = float(p['thickness']), float(p['height']), float(p['radius'])
        solids, flats = [], []
        try:
            x = max(it.path.bbox()[2] for it in shapes) + 20.0
            for it in shapes:
                for c in it.path.contours:
                    if not c.closed:
                        continue
                    s = SO.tray(c, t, h, r, float(p['z']))
                    s.name = tr('Bac en tôle')
                    solids.append(s)
                    if p['flat']:
                        ring, axes = SO.tray_flat(c, t, h, r, float(p['k_factor']))
                        dx = x - float(ring[:, 0].min())
                        flats.append(Shape(path=Path([polyline([(a + dx, b) for a, b in ring], closed=True)]),
                                           name=tr('Développé')))
                        flats.append(Shape(path=Path([Contour([Line((a[0] + dx, a[1]), (b[0] + dx, b[1]))])
                                                      for a, b in axes]), name=tr('Axes de pli')))
                        x += float(ring[:, 0].max() - ring[:, 0].min()) + 20.0
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        tool = self.canvas.current_tool_index
        for f in flats:
            f.tool = tool
        new = [SO.make_shape(s, tool) for s in solids] + flats
        if p['delete']:
            self.canvas.selection = list(shapes)
            self._replace_selection(new)
        else:
            self._add_items(new)
        return new

    def solid_frame(self, params: dict | None = None) -> list:
        """Profilés (FRAME MEMBER, d'après SolidCraft) : couchés le long des
        traits choisis, en poteaux sur les marqueurs choisis."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        _onto, markers, others = self._typeart_selection()
        lines = [it for it in others if isinstance(it, Shape) and not SO.is_solid(it) and it.path.contours]
        if not lines and not markers:
            self.statusBar().showMessage(tr('Sélectionnez des traits (profilés couchés) ou des marqueurs (poteaux).'),
                                         6000)
            return []
        p = self._ask('solide_profile', tr('Profilé'),
                      [('kind', str, 'tube_rect', tr('Section')),
                       ('width', float, 40.0, tr('Largeur ou diamètre (mm)')),
                       ('height', float, 40.0, tr('Hauteur (mm)')),
                       ('thickness', float, 3.0, tr('Épaisseur : paroi, ailes ou semelles (mm)')),
                       ('web', float, 0.0, tr('Âme du U ou du I (mm ; 0 : l\'épaisseur)')),
                       ('on_plane', bool, True, tr('Couché sur le plan (sinon centré à Z)')),
                       ('z', float, 0.0, tr('Z (mm)')),
                       ('length', float, 100.0, tr('Poteaux : longueur (mm)')),
                       ('angle', float, 0.0, tr('Poteaux : rotation de la section (°)')),
                       ('delete', bool, False, tr('Remplacer les traits par les profilés'))],
                      choices={'kind': [(k, tr(v)) for k, v in SO.PROFILES.items()]}, params=params)
        if p is None:
            return []
        dims = (p['kind'], float(p['width']), float(p['height']), float(p['thickness']), float(p['web']))
        out = []
        try:
            for it in lines:
                for c in it.path.contours:
                    if c.segments:
                        s = SO.member(c, *dims, z=float(p['z']), on_plane=bool(p['on_plane']))
                        s.name = tr(SO.PROFILES[p['kind']])
                        out.append(s)
            for x, y in markers:
                s = SO.post(x, y, float(p['z']), float(p['length']), *dims, angle=float(p['angle']))
                s.name = tr(SO.PROFILES[p['kind']])
                out.append(s)
        except (SO.SolidError, KeyError) as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        return self._put_solids(out, lines if p['delete'] else ())

    def _solid_profiles(self) -> list:
        """Formes choisies qui ont des contours fermés (pas les volumes)."""
        from ...core import solids as SO
        return [it for it in _leaves(self.canvas.selection) if isinstance(it, Shape) and not SO.is_solid(it)
                and any(c.closed for c in it.path.contours)]

    def solid_extrude(self, params: dict | None = None) -> list:
        """Extrusion (EXTRUDE) : chaque forme fermée choisie devient un volume,
        d'un côté, symétrique ou des deux côtés, ou à travers les volumes
        choisis ; réunie aux volumes choisis, soustraite ou en commun avec eux
        (SolidCraft : étendue et opération de l'extrusion)."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        shapes = self._solid_profiles()
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées.'), 5000)
            return []
        p = self._ask('solide_extrusion', tr('Extrusion'),
                      [('height', float, 10.0, tr('Hauteur (mm, négatif : vers le bas)')),
                       ('direction', str, 'plus', tr('Côtés')),
                       ('height2', float, 5.0, tr('Hauteur de l\'autre côté (mm, deux côtés)')),
                       ('through', bool, False, tr('À travers tous les volumes choisis (au lieu des hauteurs)')),
                       ('taper', float, 0.0, tr('Angle de dépouille (°, positif : les flancs rentrent)')),
                       ('z0', float, 0.0, tr('Z de départ (mm)')),
                       ('operation', str, 'nouveau', tr('Opération')),
                       ('delete', bool, True, tr('Remplacer les formes par les volumes'))],
                      choices={'direction': [('plus', tr('Un côté (celui du signe de la hauteur)')),
                                             ('sym', tr('Symétrique (la hauteur en tout, moitié de chaque côté)')),
                                             ('deux', tr('Deux côtés (la hauteur, puis celle de l\'autre côté)'))],
                               'operation': [('nouveau', tr('Nouveaux volumes')),
                                             ('union', tr('Réunir aux volumes choisis')),
                                             ('subtract', tr('Soustraire des volumes choisis')),
                                             ('intersect', tr('Garder le commun avec les volumes choisis'))]},
                      params=params)
        if p is None:
            return []
        targets = self._selected_solids()
        if (p['through'] or p['operation'] != 'nouveau') and not targets:
            self.statusBar().showMessage(tr('Choisissez aussi les volumes à traverser ou à modifier.'), 6000)
            return []
        z0, d, d2 = float(p['z0']), float(p['height']), float(p['height2'])
        try:
            if p['through']:
                far = SO.through_all_distance([s for _it, s in targets], z0)
                d, d2 = (-far if d < 0 else far) * (2 if p['direction'] == 'sym' else 1), far
            lo, hi = SO.extent_sides(p['direction'], d, d2)
            if p['operation'] == 'nouveau':
                made = self._made_solids(tr('Extrusion'), [
                    ('extrude_between', (sh.path, lo, hi, z0, p['taper']), sh.name or tr('Extrusion'))
                    for sh in shapes])
                return [] if made is None else self._put_solids(made, shapes if p['delete'] else ())
            from ..progress import run
            sols = [s for _it, s in targets]
            made = run(self, tr('Extrusion'), SO.apart, SO.extruded_onto, p['operation'], sols,
                       [sh.path for sh in shapes], lo, hi, z0, p['taper'], solids=sols)
            mapping = [(it, [s]) for (it, _s), s in zip(targets, made)]
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        gone = [(sh, []) for sh in shapes if p['delete'] and sh in self.canvas.selection]
        return self._swap_solids(mapping + gone)

    def solid_revolve(self, params: dict | None = None) -> list:
        """Révolution (REVOLVE) : les formes fermées choisies autour d'un axe
        (deux marqueurs, une droite choisie avec elles, sinon la verticale de
        leur point le plus à gauche)."""
        from ...core import solids as SO
        from ...core.geom import Line
        if not self._solids_ready():
            return []
        _onto, markers, others = self._typeart_selection()
        axis = tuple(markers[:2]) if len(markers) >= 2 else None
        line_item = None
        if axis is None:
            for it in others:
                cs = it.path.contours if isinstance(it, Shape) else []
                if len(cs) == 1 and not cs[0].closed and len(cs[0].segments) == 1 and \
                        isinstance(cs[0].segments[0], Line):
                    axis, line_item = (cs[0].segments[0].p0, cs[0].segments[0].p1), it
                    break
        shapes = [it for it in self._solid_profiles() if it is not line_item]
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées (et l\'axe : deux marqueurs ou une '
                                            'droite).'), 6000)
            return []
        if axis is None:
            x0 = min(sh.bbox()[0] for sh in shapes)
            axis = ((x0, 0.0), (x0, 1.0))
        p = self._ask('solide_revolution', tr('Révolution'),
                      [('angle', float, 360.0, tr('Angle (°, 360 : tour complet ; négatif : sens inverse)')),
                       ('start', float, 0.0, tr('Angle de départ (°)')),
                       ('delete', bool, True, tr('Remplacer les formes par les volumes'))], params=params)
        if p is None:
            return []
        try:
            out = self._made_solids(tr('Révolution'), [
                ('revolve', (sh.path, axis, p['angle'], p['start']), sh.name or tr('Révolution')) for sh in shapes])
            if out is None:
                return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        return self._put_solids(out, shapes if p['delete'] else ())

    def solid_boolean(self, op: str) -> list:
        """Union, soustraction (le premier choisi moins les suivants) ou
        intersection des volumes choisis ; le résultat les remplace."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        items = [it for it in self.canvas.selection if SO.is_solid(it)]
        if len(items) < 2:
            self.statusBar().showMessage(tr('Sélectionnez au moins deux volumes.'), 5000)
            return []
        try:
            from ..progress import run
            sols = [SO.of_item(it) for it in items]
            res = run(self, tr('Volumes 3D'), SO.apart, SO.boolean, op, sols, solids=sols)
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        return self._swap_solids([(items[0], [res])] + [(it, []) for it in items[1:]])   # même objet : les

                                                                                            # opérations le suivent

    def solid_massprop(self, params: dict | None = None) -> dict | None:
        """Propriétés de masse (MASSPROP) des volumes choisis, ensemble."""
        from ...core import solids as SO
        vols = [s for it in _leaves(self.canvas.selection) if (s := SO.of_item(it)) is not None]
        if not vols:
            self.statusBar().showMessage(tr('Sélectionnez des volumes.'), 5000)
            return None
        p = self._ask('solide_masse', tr('Propriétés de masse'),
                      [('density', float, 2.7, tr('Masse volumique (g/cm³ ; aluminium 2,7, laiton 8,5, acier 7,85)'))],
                      params=params)
        if p is None:
            return None
        whole = vols[0] if len(vols) == 1 else SO.boolean('union', vols)
        d = SO.massprop(whole, float(p['density']))
        b = d['bounds']
        text = tr('Volume : {0:.3f} mm³ ({1:.3f} cm³)\nAire : {2:.3f} mm²\nMasse : {3:.3f} g\n'
                  'Centre de gravité : X {4:.3f}  Y {5:.3f}  Z {6:.3f}\n'
                  'Encombrement : {7:.3f} × {8:.3f} × {9:.3f} mm').format(
            d['volume'], d['volume'] / 1000, d['area'], d.get('mass', 0.0), *d['centroid'],
            b[3] - b[0], b[4] - b[1], b[5] - b[2])
        if params is None:
            box = QMessageBox(QMessageBox.Icon.Information, tr('Propriétés de masse'), text,
                              QMessageBox.StandardButton.Ok, self)
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.open()
        d['text'] = text
        return d
