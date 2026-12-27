"""Fenêtre principale : volumes : primitives, transformations, coupes, analyses.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `SolidsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.document import Shape
from ...core.progress import Cancelled
from ..canvas import _leaves
from ...i18n import tr


class SolidsMixin:
    """Méthodes de la fenêtre principale : volumes : primitives, transformations, coupes, analyses."""

    # --- volumes 3D ----------------------------------------------------------------------
    def _solid_centers(self) -> list:
        """Où poser une primitive : les marqueurs choisis, sinon le centre de
        chaque objet choisi, sinon le centre de la plaque, sinon l'origine."""
        if self._hist_centers is not None:                 # un recalcul : là où elle a été posée
            return [tuple(c) for c in self._hist_centers]
        _onto, markers, others = self._typeart_selection()
        if markers:
            return markers
        cs = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for it in others if (b := it.bbox())]
        if cs:
            return cs
        pl = self.canvas.doc.plate
        return [(pl.x + pl.width / 2, pl.y + pl.height / 2)] if pl is not None else [(0.0, 0.0)]

    def _solids_ready(self) -> bool:
        from ...core import solids as SO
        if not SO.available():
            QMessageBox.warning(self, tr('Volumes 3D'), tr('Le module manifold3d manque : volumes 3D indisponibles.'))
            return False
        return True

    def _put_solids(self, solids: list, replace: list = ()) -> list:
        """Volumes ajoutés au dessin (calque actif, outil du calque), à la
        place des objets `replace` s'il y en a ; annulable. Rend les formes. (Un volume déjà mis en forme par
        `SO.make_shape`, dans un calcul suivi, est posé tel quel.)"""
        from ...core import solids as SO
        tool = self.canvas.current_tool_index
        new = [s if isinstance(s, Shape) else SO.make_shape(s, tool) for s in solids]
        if not new:
            return []
        if replace:
            self.canvas.selection = list(replace)
            self._replace_selection(new)
        else:
            self._add_items(new)
        if self.view_mode() == '3d' and self.panel3d is not None:
            self.panel3d.stale = True
            self._refresh3d.start()
        return new

    def _made_solids(self, title: str, jobs: list) -> list | None:
        """Les formes de `SO.made_shapes`, calcul suivi (avancement, Annuler) ; None : annulé."""
        from ...core import solids as SO
        from ..progress import run
        tool = self.canvas.current_tool_index
        try:
            return run(self, title, SO.made_shapes, [(*job, tool) for job in jobs])
        except Cancelled:
            return None

    def solid_primitive(self, kind: str, params: dict | None = None) -> list:
        """Pavé, coin, cylindre, cône, sphère, pyramide ou tore, posé sur les
        marqueurs choisis (ou au centre des objets choisis, de la plaque)."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        spec = {'box': [('dx', float, 20.0, tr('Longueur X (mm)')), ('dy', float, 20.0, tr('Largeur Y (mm)')),
                        ('dz', float, 10.0, tr('Hauteur Z (mm, négatif : vers le bas)')),
                        ('z0', float, 0.0, tr('Z de la base (mm)'))],
                'cylinder': [('r', float, 10.0, tr('Rayon (mm)')), ('h', float, 10.0, tr('Hauteur (mm)')),
                             ('z0', float, 0.0, tr('Z de la base (mm)'))],
                'cone': [('r', float, 10.0, tr('Rayon de la base (mm)')),
                         ('r_top', float, 0.0, tr('Rayon du dessus (mm, 0 : pointe)')),
                         ('h', float, 10.0, tr('Hauteur (mm)')), ('z0', float, 0.0, tr('Z de la base (mm)'))],
                'sphere': [('r', float, 10.0, tr('Rayon (mm)')),
                           ('z', float, 10.0, tr('Z du centre (mm ; égal au rayon : posée sur le plan)'))],
                'pyramid': [('sides', int, 4, tr('Nombre de côtés')),
                            ('r', float, 10.0, tr('Rayon de la base (mm, cercle passant par les sommets)')),
                            ('r_top', float, 0.0, tr('Rayon du dessus (mm, 0 : pointe)')),
                            ('h', float, 10.0, tr('Hauteur (mm)')), ('z0', float, 0.0, tr('Z de la base (mm)'))],
                'torus': [('R', float, 20.0, tr('Rayon de l\'anneau (mm, jusqu\'au centre du tube)')),
                          ('r', float, 5.0, tr('Rayon du tube (mm)')),
                          ('z', float, 5.0, tr('Z du centre (mm ; égal au rayon du tube : posé sur le plan)'))]}
        spec['wedge'] = spec['box']
        title = {'box': tr('Pavé'), 'wedge': tr('Coin'), 'cylinder': tr('Cylindre'), 'cone': tr('Cône'),
                 'sphere': tr('Sphère'), 'pyramid': tr('Pyramide'), 'torus': tr('Tore')}[kind]
        p = self._ask(f'solide_{kind}', title, spec[kind], params=params)
        if p is None:
            return []
        jobs = []
        for cx, cy in self._solid_centers():
            if kind in ('box', 'wedge'):
                args = cx - p['dx'] / 2, cy - p['dy'] / 2, p['z0'], p['dx'], p['dy'], p['dz']
            elif kind == 'cylinder':
                args = cx, cy, p['z0'], p['r'], p['h']
            elif kind == 'cone':
                args = cx, cy, p['z0'], p['r'], p['h'], p['r_top']
            elif kind == 'sphere':
                args = cx, cy, p['z'], p['r']
            elif kind == 'pyramid':
                args = cx, cy, p['z0'], int(p['sides']), p['r'], p['h'], p['r_top']
            else:
                args = cx, cy, p['z'], p['R'], p['r']
            jobs.append((kind, args, title))
        try:
            out = self._made_solids(title, jobs) or []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        return self._put_solids(out)

    def solid_to_relief(self, params: dict | None = None):
        """Volumes choisis → relief (le dessus de la matière à chaque pas),
        posé à côté d'eux ; rend l'image du relief."""
        from ...core import galbe as GB
        from ...core import solids as SO
        vols = [s for it in _leaves(self.canvas.selection) if (s := SO.of_item(it)) is not None]
        if not vols:
            self.statusBar().showMessage(tr('Sélectionnez des volumes.'), 5000)
            return None
        p = self._ask('solide_relief', tr('Volume en relief'),
                      [('resolution', float, 0.1, tr('Pas de la carte (mm)')),
                       ('margin', float, 1.0, tr('Fond autour (mm)'))], params=params)
        if p is None:
            return None
        from ..progress import run
        try:
            H, x0, y1, res = run(self, tr('Volume en relief'), SO.heights, vols, float(p['resolution']),
                                 float(p['margin']))
        except Cancelled:
            return None
        spec = GB.GalbeSpec(resolution=res, margin=float(p['margin']))
        img = GB.encode(H, x0, y1, res, spec, self.canvas.current_tool_index, tr('Volume en relief'))
        return self._typeart_put(img, None, tr('Volume en relief'))

    def relief_to_solid(self, params: dict | None = None) -> list:
        """Reliefs choisis → volumes (dessus aux hauteurs du relief, socle
        dessous) ; les reliefs restent."""
        from ...core import progress
        from ...core import galbe as GB
        from ...core import solids as SO
        from ...core.document import Image
        if not self._solids_ready():
            return []
        imgs = [it for it in _leaves(self.canvas.selection) if isinstance(it, Image) and 'galbe' in it.extra]
        if not imgs:
            self.statusBar().showMessage(tr('Sélectionnez des reliefs.'), 5000)
            return []
        p = self._ask('relief_volume', tr('Relief en volume'),
                      [('floor', float, 2.0, tr('Socle sous le point le plus bas (mm)')),
                       ('max_cells', int, 250_000, tr('Points du relief au plus (allège le volume)'))], params=params)
        if p is None:
            return []
        from ..progress import run
        tool = self.canvas.current_tool_index

        def shape(img, name):
            got = GB.decode(img)
            if got is None:
                return None
            H, x0, y1, res = got
            s = SO.from_heightmap(H, x0, y1, res, float(p['floor']), int(p['max_cells']), name)
            progress.check()
            return SO.make_shape(s, tool)
        out = []
        for img in imgs:
            try:
                out.append(run(self, tr('Relief en volume'), shape, img, img.name or tr('Relief')))
            except Cancelled:
                return []
            except SO.SolidError as ex:
                self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
        return self._put_solids([s for s in out if s is not None])

    def solid_import(self, path: str | None = None) -> list:
        """Un STL ajouté au dessin comme volume (maillage fermé exigé)."""
        from ...core import solids as SO
        from ...io import mesh3d
        if not self._solids_ready():
            return []
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr('Importer un volume'), self._last_dir('modele3d'),
                                                  tr('STL (*.stl)'))
            if not path:
                return []
            self._remember_dir('modele3d', path)
        try:
            s = SO.from_triangles(mesh3d.read_stl(path), pathlib.Path(path).stem)
        except (OSError, ValueError) as ex:
            QMessageBox.warning(self, tr('Importer un volume'), tr('{0} : maillage illisible ou non fermé ({1})')
                                .format(pathlib.Path(path).name, ex))
            return []
        return self._put_solids([s])

    def _selected_solids(self) -> list:
        """[(forme, volume)] des volumes choisis (au premier niveau)."""
        from ...core import solids as SO
        return [(it, s) for it in self.canvas.selection if (s := SO.of_item(it)) is not None]

    def _carried(self, solids: list) -> list:
        """`SO.carried` de chaque volume, calcul suivi s'il y a de quoi attendre ; lève `Cancelled`."""
        from ...core import solids as SO
        if sum(len(s.tris) for s in solids) < 20_000:
            return SO.carried_all(solids)
        from ..progress import run
        return run(self, tr('Volumes 3D'), SO.carried_all, solids)

    def _swap_solids(self, mapping: list, extra_items: list = ()) -> list:
        """Chaque forme de `mapping` [(forme, [volumes])] remplacée, à sa
        place, par ses volumes (aucun : supprimée) ; `extra_items` ajoutés au
        calque actif. Annulable ; rend les nouvelles formes."""
        from ...core import solids as SO
        flat = [s for _it, sols in mapping for s in sols]
        try:                                             # avant de toucher au dessin : annulé, rien n'a changé
            made = iter(self._carried(flat))
        except Cancelled:
            return []
        self.push_undo()
        repl = {}
        for it, sols in mapping:
            news = [SO.with_solid(it, sols[0], next(made))] if sols else []
            for s in sols[1:]:
                sh = SO.make_shape(s, it.tool, next(made))
                sh.name = it.name
                news.append(sh)
            repl[id(it)] = news
        new_all = self._replace_in_layers([it for it, _sols in mapping], repl)
        for it in extra_items:
            self.canvas.doc.add(it)
        new_all += list(extra_items)
        self.canvas.invalidate()
        self.canvas.select(new_all)
        self._on_doc_changed()
        if self.view_mode() == '3d' and self.panel3d is not None:
            self.panel3d.stale = True
            self._refresh3d.start()
        return new_all

    def _need_solids(self) -> list:
        pairs = self._selected_solids()
        if not pairs:
            self.statusBar().showMessage(tr('Sélectionnez des volumes.'), 5000)
        return pairs

    def solid_move_z(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_z', tr('Déplacer en Z'), [('dz', float, 5.0, tr('Déplacement en Z (mm)'))],
                      params=params) if pairs else None
        if p is None:
            return []
        m = SO.translation(0, 0, float(p['dz']))
        return self._swap_solids([(it, [s.transformed(m)]) for it, s in pairs])

    def solid_align3d(self, params: dict | None = None) -> list:
        """Aligner (SolidCraft : solid.align, ici sur les encombrements) : les
        volumes choisis sur le premier choisi, qui ne bouge pas."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        if len(pairs) < 2:
            self.statusBar().showMessage(tr('Sélectionnez d\'abord le volume de référence, puis les autres.'), 5000)
            return []
        side = [('none', tr('Ne pas bouger')), ('min', tr('Côtés mini alignés')), ('centre', tr('Centres alignés')),
                ('max', tr('Côtés maxi alignés')), ('after', tr('Contre le côté maxi')),
                ('before', tr('Contre le côté mini'))]
        p = self._ask('solide_aligner', tr('Aligner'),
                      [('x', str, 'centre', tr('En X')), ('y', str, 'centre', tr('En Y')), ('z', str, 'after', tr('En Z')),
                       ('gap', float, 0.0, tr('Jeu contre la référence (mm)'))],
                      choices={'x': side, 'y': side,
                               'z': [('none', tr('Ne pas bouger')), ('min', tr('Dessous alignés')),
                                     ('centre', tr('Centres alignés')), ('max', tr('Dessus alignés')),
                                     ('after', tr('Posés sur la référence')), ('before', tr('Sous la référence'))]},
                      params=params)
        if p is None:
            return []
        ref = pairs[0][1].bounds()
        out = []
        for it, s in pairs[1:]:
            d = SO.align_offset(s.bounds(), ref, (p['x'], p['y'], p['z']), float(p['gap']))
            out.append((it, [s.transformed(SO.translation(*d))]))
        return self._swap_solids(out)

    def solid_rotate3d(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_rotation', tr('Rotation 3D'),
                      [('axis', str, 'x', tr('Axe')), ('angle', float, 90.0, tr('Angle (°, sens direct)')),
                       ('together', bool, False, tr('Autour du centre de l\'ensemble (sinon de chacun)'))],
                      choices={'axis': [('x', 'X'), ('y', 'Y'), ('z', 'Z')]}, params=params) if pairs else None
        if p is None:
            return []

        def center(bs):
            return ((min(b[0] for b in bs) + max(b[3] for b in bs)) / 2, (min(b[1] for b in bs) + max(b[4] for b in bs)) / 2,
                    (min(b[2] for b in bs) + max(b[5] for b in bs)) / 2)
        common = center([s.bounds() for _it, s in pairs])
        out = []
        for it, s in pairs:
            m = SO.rotation(p['axis'], float(p['angle']), common if p['together'] else center([s.bounds()]))
            out.append((it, [s.transformed(m)]))
        return self._swap_solids(out)

    def solid_permute(self, keep: bool | None = None) -> list:
        """Les volumes choisis, X Y Z devenant Z X Y. Avec Maj (`keep`), l'original reste et le résultat se pose à côté."""
        from PySide6.QtWidgets import QApplication
        from ...core import solids as SO
        pairs = self._need_solids()
        if not pairs:
            return []
        if keep is None:
            keep = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        out = []
        for it, s in pairs:
            b = s.bounds()
            shift = (b[3] - b[0] + b[5] - b[2]) / 2 + 5.0 if keep else 0.0     # l'ancienne largeur et la nouvelle (Z)
            new = s.transformed(SO.permutation(b, shift))
            out.append((it, [s, new] if keep else [new]))
        return self._swap_solids(out)

    def solid_scale3d(self, params: dict | None = None) -> list:
        """Échelle 3D (SCALE, d'après SolidCraft) des volumes choisis : un
        facteur, ou un par axe, autour du centre de leur dessous, de leur
        centre ou de l'origine, chacun ou l'ensemble."""
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_echelle', tr('Échelle 3D'),
                      [('factor', float, 1.0, tr('Facteur (tous les axes)')),
                       ('per_axis', bool, False, tr('Un facteur par axe')),
                       ('fx', float, 1.0, tr('Facteur en X')),
                       ('fy', float, 1.0, tr('Facteur en Y')),
                       ('fz', float, 1.0, tr('Facteur en Z')),
                       ('origin', str, 'dessous', tr('Point fixe')),
                       ('together', bool, False, tr('Pour l\'ensemble (sinon pour chacun)'))],
                      choices={'origin': [('dessous', tr('Centre du dessous')), ('centre', tr('Centre')),
                                          ('origine', tr('Origine du dessin'))]}, params=params) if pairs else None
        if p is None:
            return []
        f = ((float(p['fx']), float(p['fy']), float(p['fz'])) if p['per_axis'] else (float(p['factor']),) * 3)

        def fixed(bs):
            if p['origin'] == 'origine':
                return (0.0, 0.0, 0.0)
            x0, y0, z0 = (min(b[k] for b in bs) for k in range(3))
            x1, y1, z1 = (max(b[k] for b in bs) for k in range(3, 6))
            return ((x0 + x1) / 2, (y0 + y1) / 2, z0 if p['origin'] == 'dessous' else (z0 + z1) / 2)
        common = fixed([s.bounds() for _it, s in pairs])
        try:
            out = [(it, [s.transformed(SO.scaling(*f, common if p['together'] else fixed([s.bounds()])))])
                   for it, s in pairs]
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        return self._swap_solids(out)

    def solid_mirror_z(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_symetrie', tr('Symétrie en Z'),
                      [('z', float, 0.0, tr('Z du plan de symétrie (mm)')),
                       ('copy', bool, False, tr('Garder l\'original (copie retournée)'))], params=params) if pairs else None
        if p is None:
            return []
        m = SO.mirror_z(float(p['z']))
        return self._swap_solids([(it, ([s] if p['copy'] else []) + [s.transformed(m)]) for it, s in pairs])

    def solid_slice(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_coupe', tr('Couper'),
                      [('plane', str, 'z', tr('Plan de coupe')), ('value', float, 5.0, tr('Position du plan (mm)')),
                       ('keep', str, 'deux', tr('Garder'))],
                      choices={'plane': [('z', tr('Horizontal (Z =)')), ('x', tr('Vertical (X =)')),
                                         ('y', tr('Vertical (Y =)')),
                                         ('trait', tr('Vertical, par le trait choisi avec les volumes'))],
                               'keep': [('deux', tr('Les deux côtés')), ('plus', tr('Au-dessus / du côté + (à droite du trait)')),
                                        ('moins', tr('Au-dessous / du côté − (à gauche du trait)'))]},
                      params=params) if pairs else None
        if p is None:
            return []
        if p['plane'] == 'trait':                       # SolidCraft : plan d'une ligne d'esquisse
            ends = self._chosen_trait()
            if ends is None:
                QMessageBox.information(self, tr('Couper'), tr('Choisissez aussi un trait du dessin (le premier '
                                                               'segment d\'une forme 2D) : le plan vertical passe '
                                                               'par lui.'))
                return []
            n, value = SO.line_plane(*ends)
        else:
            n, value = {'x': (1, 0, 0), 'y': (0, 1, 0), 'z': (0, 0, 1)}[p['plane']], float(p['value'])
        out = []
        for it, s in pairs:
            a, b = SO.split(s, n, value)
            keep = [x for x, side in ((a, 'plus'), (b, 'moins')) if x is not None and p['keep'] in (side, 'deux')]
            out.append((it, keep))
        return self._swap_solids(out)

    def _chosen_trait(self):
        """Extrémités du premier segment de la première forme 2D choisie (pas
        un volume), ou None."""
        import math
        from ...core import solids as SO
        for it in self.canvas.selection:
            if isinstance(it, Shape) and SO.of_item(it) is None:
                for c in it.path.contours:
                    for seg in c.segments:
                        if math.dist(seg.start, seg.end) > 1e-9:
                            return seg.start, seg.end
        return None

    def solid_section(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_section', tr('Section'), [('z', float, 1.0, tr('Hauteur de la section (Z, mm)'))],
                      params=params) if pairs else None
        if p is None:
            return []
        shapes = []
        for it, s in pairs:
            path = SO.section(s, float(p['z']))
            if path.contours:
                shapes.append(Shape(path=path, tool=it.tool, name=tr('Section Z {0}').format(f'{p["z"]:g}')))
        if not shapes:
            self.statusBar().showMessage(tr('Le plan ne traverse aucun volume choisi.'), 5000)
            return []
        self._add_items(shapes)
        return shapes

    def solid_flatshot(self, params: dict | None = None) -> list:
        from ...core import solids as SO
        from ...core.geom import Affine
        pairs = self._need_solids()
        p = self._ask('solide_vue', tr('Vue à plat'), [('view', str, 'face', tr('Vue')),
                                                       ('gap', float, 10.0, tr('Écart à droite des volumes (mm)'))],
                      choices={'view': [('dessus', tr('Dessus')), ('face', tr('Face')), ('cote', tr('Côté'))]},
                      params=params) if pairs else None
        if p is None:
            return []
        x1 = max(s.bounds()[3] for _it, s in pairs)
        y0 = min(s.bounds()[1] for _it, s in pairs)
        paths = [SO.flatshot(s, p['view']) for _it, s in pairs]
        bbs = [q.bbox() for q in paths if q.contours]
        if not bbs:
            return []
        dx = x1 + float(p['gap']) - min(b[0] for b in bbs)
        dy = y0 - min(b[1] for b in bbs)
        m = Affine.translation(dx, dy)
        label = {'dessus': tr('Dessus'), 'face': tr('Face'), 'cote': tr('Côté')}[p['view']]
        shapes = [Shape(path=q.transformed(m), tool=it.tool, name=label) for (it, _s), q in zip(pairs, paths)
                  if q.contours]
        self._add_items(shapes)
        return shapes

    def solid_interfere(self, params: dict | None = None) -> list:
        """Interférence : volume commun de chaque paire de volumes choisis ;
        `add` : ces volumes communs ajoutés au dessin."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        if len(pairs) < 2:
            self.statusBar().showMessage(tr('Sélectionnez au moins deux volumes.'), 5000)
            return []
        found = SO.interference([s for _it, s in pairs])
        if not found:
            self.statusBar().showMessage(tr('Aucune interférence entre les volumes choisis.'), 6000)
            return []
        lines = [f'{pairs[i][0].name or i + 1} × {pairs[j][0].name or j + 1} : {c.volume():.3f} mm³' for i, j, c in found]
        p = self._ask('solide_interference', tr('Interférence'),
                      [('add', bool, True, tr('Ajouter les volumes communs au dessin'))], params=params)
        if p is None:
            return []
        self.statusBar().showMessage(tr('{0} interférence(s) : {1}').format(len(found), ' ; '.join(lines)), 12000)
        return self._put_solids([c for _i, _j, c in found]) if p['add'] else []

    def solid_clearance(self, params: dict | None = None) -> dict | None:
        """Jeu entre volumes (SolidCraft : inspect.clearance) : chevauchements,
        contacts, paires plus proches que le jeu, plus proche voisin de
        chaque volume ; un compte rendu (non modal)."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        if len(pairs) < 2:
            self.statusBar().showMessage(tr('Sélectionnez au moins deux volumes.'), 5000)
            return None
        p = self._ask('solide_jeu', tr('Jeu entre volumes'),
                      [('gap', float, 1.0, tr('Jeu minimal (mm) : signaler les volumes plus proches')),
                       ('min_volume', float, 0.01, tr('Chevauchement compté au-delà de (mm³ ; en deçà : contact)'))],
                      params=params)
        if p is None:
            return None
        r = SO.clearance([s for _it, s in pairs], float(p['gap']), float(p['min_volume']))
        name = [it.name or tr('Volume {0}').format(k + 1) for k, (it, _s) in enumerate(pairs)]
        lines = []
        if r['overlaps']:
            lines.append(tr('Chevauchements :'))
            lines += [f'  {name[i]} × {name[j]} : {v:.3f} mm³' for i, j, v in r['overlaps']]
        if r['contacts']:
            lines.append(tr('Contacts :'))
            lines += [f'  {name[i]} × {name[j]}' for i, j in r['contacts']]
        if r['near']:
            lines.append(tr('Plus proches que {0} mm :').format(f'{float(p["gap"]):g}'))
            lines += [tr('  {0} × {1} : {2:.3f} mm, vers X {3:.2f}  Y {4:.2f}  Z {5:.2f}').format(
                name[i], name[j], d, *((a + b) / 2 for a, b in zip(pa, pb))) for i, j, d, pa, pb in r['near']]
        if not lines:
            lines.append(tr('Aucun chevauchement, aucun contact, aucune paire plus proche que {0} mm.').format(
                f'{float(p["gap"]):g}'))
        lines.append(tr('Plus proche voisin :'))
        lines += [f'  {name[k]} → {name[nb[0]]} : {nb[1]:.3f} mm' for k, nb in enumerate(r['nearest']) if nb]
        r['text'] = '\n'.join(lines)
        if params is None:
            box = QMessageBox(QMessageBox.Icon.Information, tr('Jeu entre volumes'), r['text'],
                              QMessageBox.StandardButton.Ok, self)
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.open()
        return r

    def solid_compare(self, params: dict | None = None) -> dict | None:
        """Comparer deux volumes (SolidCraft : inspect.compare) : le premier
        choisi est A, le second B ; compte rendu non modal ; `add` : les
        régions ajoutées au dessin (rouge : matière de A seulement, vert : de
        B seulement)."""
        from ...core import solids as SO
        pairs = self._selected_solids()
        if len(pairs) != 2:
            self.statusBar().showMessage(tr('Sélectionnez deux volumes : la version A puis la version B.'), 5000)
            return None
        p = self._ask('solide_comparer', tr('Comparer deux volumes'),
                      [('tolerance', float, 0.01, tr('Tolérance (mm) : les surfaces plus proches s\'accordent')),
                       ('spacing', float, 0.5, tr('Espacement des points mesurés (mm)')),
                       ('add', bool, False, tr('Ajouter les régions différentes au dessin (rouge : A seul, vert : '
                                               'B seul)'))], params=params)
        if p is None:
            return None
        tol = max(1e-6, float(p['tolerance']))
        (ia, a), (ib, b) = pairs
        from PySide6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            r = SO.compare(a, b, tol, max(0.01, float(p['spacing'])))
        finally:
            QApplication.restoreOverrideCursor()
        na, nb = ia.name or 'A', ib.name or 'B'
        lines = [tr('A : {0} — {1:.3f} mm³, {2:.3f} mm²').format(na, r['a']['volume'], r['a']['area']),
                 tr('B : {0} — {1:.3f} mm³, {2:.3f} mm²').format(nb, r['b']['volume'], r['b']['area']),
                 tr('Différence de volume B − A : {0:+.3f} mm³').format(r['difference']),
                 tr('Écart de A à B : plus grand {0:.4f} mm (X {1:.2f}  Y {2:.2f}  Z {3:.2f}), moyen {4:.4f} mm').format(
                     r['a_to_b']['max'], *r['a_to_b']['at'], r['a_to_b']['mean']),
                 tr('Écart de B à A : plus grand {0:.4f} mm (X {1:.2f}  Y {2:.2f}  Z {3:.2f}), moyen {4:.4f} mm').format(
                     r['b_to_a']['max'], *r['b_to_a']['at'], r['b_to_a']['mean'])]
        if r['identical']:
            lines.append(tr('Identiques à {0:g} mm près (plus grand écart {1:.4f} mm).').format(tol, r['max']))
        else:
            ra = [g for g in r['regions'] if g['side'] == 'a']
            rb = [g for g in r['regions'] if g['side'] == 'b']
            lines.append(tr('{0} région(s) différente(s) de plus de {1:g} mm : {2} de matière de A seulement '
                            '({3:.3f} mm³), {4} de B seulement ({5:.3f} mm³)').format(
                len(r['regions']), tol, len(ra), sum(g['volume'] for g in ra), len(rb), sum(g['volume'] for g in rb)))
            lines += [tr('  {0} seul : {1:.3f} mm³, écart {2:.3f} mm, vers X {3:.2f}  Y {4:.2f}  Z {5:.2f}').format(
                'A' if g['side'] == 'a' else 'B', g['volume'], g['max_deviation'], *g['center'])
                for g in r['regions'][:20]]
        r['text'] = '\n'.join(lines)
        if params is None:
            box = QMessageBox(QMessageBox.Icon.Information, tr('Comparer deux volumes'), r['text'],
                              QMessageBox.StandardButton.Ok, self)
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.open()
        if p['add'] and r['regions']:
            pieces = []
            for g in r['regions']:
                g['solid'].name = tr('{0} seul').format(na if g['side'] == 'a' else nb)
                pieces.append(g['solid'])
            r['items'] = self._put_solids(pieces)
        return r

    def solid_array_z(self, params: dict | None = None) -> list:
        """Réseau en Z : `count` exemplaires de chaque volume choisi (lui
        compris), décalés de `step` en hauteur et tournés de `angle` autour
        de l'axe vertical de son centre, de l'un à l'autre."""
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_reseau_z', tr('Réseau en Z'),
                      [('count', int, 3, tr('Nombre d\'exemplaires (l\'original compris)')),
                       ('step', float, 10.0, tr('Pas en hauteur (mm)')),
                       ('angle', float, 0.0, tr('Rotation de l\'un à l\'autre (°)'))], params=params) if pairs else None
        if p is None or int(p['count']) < 2:
            return []
        out = []
        for it, s in pairs:
            b = s.bounds()
            c = ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, 0.0)
            copies = [s]
            for k in range(1, int(p['count'])):
                m = SO.translation(0, 0, k * float(p['step'])) @ SO.rotation('z', k * float(p['angle']), c)
                copies.append(s.transformed(m))
            out.append((it, copies))
        return self._swap_solids(out)

    def solid_separate(self) -> list:
        from ...core import solids as SO
        pairs = self._need_solids()
        out = [(it, SO.components(s)) for it, s in pairs]
        if all(len(c) <= 1 for _it, c in out):
            if pairs:
                self.statusBar().showMessage(tr('Chaque volume choisi est d\'un seul tenant.'), 5000)
            return []
        return self._swap_solids(out)

    def solid_analysis(self, params: dict | None = None) -> list:
        """Analyse de surface de la pièce 3D (volumes du dessin ou fichier
        STEP), d'après SolidCraft : dépouille des faces vers une direction de
        démoulage, ou faces atteintes le long d'une direction ; la vue 3D en
        couleurs, les parts de la surface dans la barre d'état. Rend ces
        parts (0..1)."""
        p = self._ask('solide_analyse', tr('Analyse de surface'),
                      [('mode', str, 'depouille', tr('Analyse')),
                       ('direction', str, 'z+', tr('Direction')),
                       ('angle', float, 1.0, tr('Dépouille minimale (°)'))],
                      choices={'mode': [('depouille', tr('Dépouille : vert au moins l\'angle, jaune moins, rouge à '
                                                         'l\'opposé')),
                                        ('acces', tr('Accessibilité : vert atteinte, rouge cachée')),
                                        ('aucune', tr('Aucune : couleurs de la pièce'))],
                               'direction': [(k, k[0].upper() + ('+' if k[1] == '+' else '−'))
                                             for k in ('z+', 'z-', 'x+', 'x-', 'y+', 'y-')]}, params=params)
        if p is None:
            return []
        self.set_view_mode('3d')
        panel = self.panel3d
        panel.show_part()
        kind = None if p['mode'] == 'aucune' else p['mode']
        if kind and panel.view.model is None:
            self.statusBar().showMessage(tr('Aucune pièce 3D à analyser (volumes du dessin ou fichier STEP).'), 6000)
            return []
        shares = panel.set_analysis(kind, p['direction'], float(p['angle']))
        pc = [f'{100 * v:.1f}' for v in shares]
        if kind == 'depouille':
            panel._say(tr('Dépouille d\'au moins {0}° : {1} % ; moins : {2} % ; à l\'opposé : {3} %').format(
                f'{abs(float(p["angle"])):g}', *pc))
        elif kind == 'acces':
            panel._say(tr('Atteinte : {0} % ; cachée : {1} %').format(*pc))
        else:
            panel._say(tr('Analyse de surface retirée'))
        return shares

    def solid_cells(self, params: dict | None = None) -> list:
        """Cellules (BOUNDARY FILL, d'après SolidCraft) des volumes choisis :
        morceaux, vides enfermés ou les deux, ajoutés (volumes gardés) ou à
        la place des volumes."""
        from ...core import solids as SO
        pairs = self._need_solids()
        p = self._ask('solide_cellules', tr('Cellules'),
                      [('mode', str, 'cavites', tr('Cellules')),
                       ('keep', bool, True, tr('Garder les volumes choisis'))],
                      choices={'mode': [('cavites', tr('Vides enfermés')), ('morceaux', tr('Morceaux')),
                                        ('tous', tr('Morceaux et vides'))]}, params=params) if pairs else None
        if p is None:
            return []
        try:
            cells = SO.boundary_cells([s for _it, s in pairs], p['mode'] != 'cavites', p['mode'] != 'morceaux')
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Opération impossible : {0}').format(ex), 6000)
            return []
        for c in cells:
            c.name = tr(c.name)
        if p['keep']:
            new = self._put_solids(cells)
        else:
            new = self._swap_solids([(pairs[0][0], cells)] + [(it, []) for it, _s in pairs[1:]])
        self.statusBar().showMessage(tr('{0} cellule(s), {1} mm³ en tout').format(
            len(cells), f'{sum(c.volume() for c in cells):.1f}'), 8000)
        return new

    def solid_sweep(self, params: dict | None = None) -> list:
        """Balayage (SWEEP) : le premier objet choisi est le chemin, les
        formes fermées suivantes les profils."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        sel = [it for it in self.canvas.selection if isinstance(it, Shape) and not SO.is_solid(it)
               and it.path.contours]
        if len(sel) < 2:
            self.statusBar().showMessage(tr('Choisissez le chemin, puis un ou plusieurs profils fermés.'), 6000)
            return []
        path_item, profiles = sel[0], [it for it in sel[1:] if any(c.closed for c in it.path.contours)]
        if not profiles:
            self.statusBar().showMessage(tr('Choisissez le chemin, puis un ou plusieurs profils fermés.'), 6000)
            return []
        p = self._ask('solide_balayage', tr('Balayage 3D'),
                      [('z', float, 0.0, tr('Hauteur du chemin (Z, mm)')),
                       ('twist', float, 0.0, tr('Torsion le long du chemin (°)')),
                       ('scale_end', float, 1.0, tr('Échelle du profil à l\'arrivée (1 : la même)')),
                       ('delete', bool, True, tr('Remplacer les profils par les volumes'))], params=params)
        if p is None:
            return []
        from ..progress import run
        jobs = [('balayage', path_item.path.contours[0],
                 (prof.path, float(p['z']), float(p['twist']), float(p['scale_end'])),
                 prof.name or tr('Balayage'), self.canvas.current_tool_index) for prof in profiles]
        try:                                             # (un contour de milliers de points : des dizaines de secondes)
            out = run(self, tr('Balayage 3D'), SO.swept_shapes, jobs)
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        return self._put_solids(out, profiles if p['delete'] else ())

    def solid_loft(self, params: dict | None = None) -> list:
        """Lissage entre sections (LOFT) : les contours fermés choisis, dans
        l'ordre du choix, posés de bas en haut à `step` mm l'un de l'autre
        (ou aux hauteurs `heights` : « 0 ; 12 ; 30 »)."""
        from ...core import solids as SO
        from ..fields import NumberList
        if not self._solids_ready():
            return []
        secs = [it for it in self.canvas.selection if isinstance(it, Shape) and not SO.is_solid(it)
                and any(c.closed for c in it.path.contours)]
        if len(secs) < 2:
            self.statusBar().showMessage(tr('Choisissez au moins deux contours fermés, de bas en haut.'), 6000)
            return []
        p = self._ask('solide_lissage', tr('Lissage 3D'),
                      [('step', float, 10.0, tr('Écart en hauteur entre deux sections (mm)')),
                       ('heights', NumberList, '', tr('Ou hauteurs des sections (mm, séparées par ;)')),
                       ('smooth', bool, True, tr('Passage arrondi (sinon réglé)')),
                       ('delete', bool, True, tr('Remplacer les sections par le volume'))], params=params)
        if p is None:
            return []
        zs = [i * float(p['step']) for i in range(len(secs))]
        txt = str(p.get('heights') or '').strip()
        if txt:
            from ...core.calc import numbers
            got, bad = numbers(txt)
            if len(got) != len(secs) or bad:
                self.statusBar().showMessage(tr('Il faut une hauteur par section ({0}).').format(len(secs)), 6000)
                return []
            zs = got
        from ..progress import run
        tool = self.canvas.current_tool_index

        def work():
            s = SO.loft([next(c for c in it.path.contours if c.closed) for it in secs], zs, bool(p['smooth']))
            s.name = tr('Lissage')
            return SO.make_shape(s, tool)
        try:                                             # (des centaines de sections : des secondes)
            made = run(self, tr('Lissage 3D'), work)
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        return self._put_solids([made], secs if p['delete'] else ())

    def solid_polysolid(self, params: dict | None = None) -> list:
        """Mur (POLYSOLID) le long de chaque trait choisi."""
        from ...core import solids as SO
        if not self._solids_ready():
            return []
        lines = [it for it in _leaves(self.canvas.selection) if isinstance(it, Shape) and not SO.is_solid(it)
                 and it.path.contours]
        if not lines:
            self.statusBar().showMessage(tr('Sélectionnez des traits.'), 5000)
            return []
        p = self._ask('solide_mur', tr('Mur'),
                      [('width', float, 5.0, tr('Largeur (mm)')), ('height', float, 20.0, tr('Hauteur (mm)')),
                       ('justify', str, 'centre', tr('Position par rapport au trait')),
                       ('z', float, 0.0, tr('Z de la base (mm)')),
                       ('delete', bool, False, tr('Remplacer les traits par les murs'))],
                      choices={'justify': [('gauche', tr('À gauche')), ('centre', tr('Au milieu')),
                                           ('droite', tr('À droite'))]}, params=params)
        if p is None:
            return []
        from ...core import progress as P
        from ..progress import run
        cs = [c for it in lines for c in it.path.contours]
        tool = self.canvas.current_tool_index

        def work() -> list:
            out = []
            for k, c in enumerate(cs):
                P.step(k, len(cs), 'Objet {0} sur {1}')
                s = SO.polysolid(c, float(p['width']), float(p['height']), p['justify'], float(p['z']))
                s.name = tr('Mur')
                out.append(SO.make_shape(s, tool))
            return out
        try:
            out = run(self, tr('Mur'), work)
        except Cancelled:
            return []
        except SO.SolidError as ex:
            self.statusBar().showMessage(tr('Volume impossible : {0}').format(ex), 6000)
            return []
        return self._put_solids(out, lines if p['delete'] else ())
