"""Fenêtre principale : motifs, tangentes, combiner, répartir, tracé d’image, figer, comparer, isoler.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ShapesMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core import geom
from ...core.document import Group, Shape, Text
from ...core.geom import Affine
from ...io import registry
from ..canvas import _leaves
from ...i18n import tr


#: natures où chaque contour s'usine seul : les autres contours de l'opération restent usinés quand l'un d'eux est
#: à rechoisir. Ailleurs (poche, détourage…) un contour en protège un autre ou dit son côté : plus rien n'est usiné
ALONE = {'gravure', 'vinyle', 'laser', 'percage', 'percage_fraise', 'taraudage', 'chanfrein', 'texte_machine'}
#: natures qui usinent des trous : nommées dans la barre d'état dès que leurs trous changent
DRILLS = {'percage', 'percage_fraise', 'taraudage', 'chanfrein'}


#: natures qui suivent le trait lui-même : le bord d'une forme soudée est fait de traits qu'elles suivaient déjà. Une
#: poche viderait l'îlot soudé à son cadre ; un détourage changerait de côté autour d'une forme soustraite
LINES = {'gravure', 'vinyle'}


class ShapesMixin:
    """Méthodes de la fenêtre principale : motifs, tangentes, combiner, répartir, tracé d’image, figer, comparer,
    isoler."""

    def revolution(self, n: int, clockwise: bool = True) -> list:
        """Courbe de révolution (TypeEdit) : chaque courbe ouverte sélectionnée
        devient une courbe fermée faite de `n` copies tournées autour du centre
        de la symétrie (celui de la plaque)."""
        from ...core.symmetric import revolution
        shapes = [s for s in self.canvas.selection if isinstance(s, Shape)
                  and len(s.path.contours) == 1 and not s.path.contours[0].closed]
        if not shapes:
            QMessageBox.information(self, tr('Courbe de révolution'), tr('Sélectionnez une courbe ouverte.'))
            return []
        center = self.canvas.symmetry_center()
        self.push_undo(tr('Courbe de révolution'))
        out = []
        for s in shapes:
            out.append(Shape(path=geom.Path([revolution(s.path.contours[0], n, center, clockwise)]), tool=s.tool))
        self._replace_in_layers(shapes, {id(s): [new] for s, new in zip(shapes, out)})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        return out

    #: stratégies de découpe : champs (nom, libellé, défaut) — mêmes entrées que les scripts de TypeEdit
    CUT_FIELDS = {
        'cercles': (('length', 'Longueur de la plaque (mm)', 600.0), ('width', 'Largeur de la plaque (mm)', 400.0),
                    ('radius', 'Rayon des cercles (mm)', 50.0)),
        'octogones': (('length', 'Longueur de la plaque (mm)', 600.0), ('width', 'Largeur de la plaque (mm)', 400.0),
                      ('parts', 'Octogones sur la longueur', 4)),
        'portions': (('radius', 'Rayon du disque (mm)', 100.0), ('parts', 'Nombre de parts', 8),
                     ('cut_outer', 'Découper le cercle extérieur', True)),
        'rectangles': (('length', 'Longueur de la plaque (mm)', 600.0), ('width', 'Largeur de la plaque (mm)', 400.0),
                       ('nx', 'Pièces en X', 3), ('ny', 'Pièces en Y', 2),
                       ('mode', 'Contour : 0 sans, 1 avant les pièces, 2 après', 2)),
        'triangles': (('length', 'Longueur de la plaque (mm)', 600.0), ('width', 'Largeur de la plaque (mm)', 400.0),
                      ('nx', 'Pièces en X', 3), ('ny', 'Pièces en Y', 2), ('rising', 'Diagonales montantes', True)),
        'rondelle': (('outer', 'Rayon extérieur (mm)', 50.0), ('inner', 'Rayon intérieur (mm)', 20.0)),
    }

    def cut_pattern(self, kind: str, values: dict, at=(0.0, 0.0)) -> list:
        """Géométrie d'une stratégie de découpe posée en `at` (coin bas gauche ;
        rondelle : centre) ; un groupe (contour de la plaque et traits)."""
        from ...core import cutpatterns as CP
        v, (x, y) = values, at
        if kind == 'cercles':
            outer, inner = CP.staggered_circles(v['length'], v['width'], v['radius'], x, y)
        elif kind == 'octogones':
            outer, inner = CP.octagons(v['length'], v['width'], v['parts'], x, y)
        elif kind == 'portions':
            outer, inner = CP.pie(v['radius'], v['parts'], x, y, v['cut_outer'])
        elif kind == 'rectangles':
            outer, inner = CP.rectangles(v['length'], v['width'], v['nx'], v['ny'], x, y)
            if int(v['mode']) == 0:
                outer = geom.Path()
        elif kind == 'triangles':
            outer, inner = CP.triangles(v['length'], v['width'], v['nx'], v['ny'], x, y, v['rising'])
        else:
            outer, inner = CP.washer(x, y, v['outer'], v['inner'])
        tool = self.canvas.current_tool_index
        parts = [Shape(path=inner, tool=tool, name=tr('Traits de découpe'))] if inner.contours else []
        frame = [Shape(path=outer, tool=tool, name=tr('Contour'))] if outer.contours else []
        # ordre d'usinage : l'intérieur d'abord (rondelle, contour « après »), sinon le contour d'abord
        first_inner = kind in ('rondelle', 'cercles', 'octogones', 'portions', 'triangles') or \
            (kind == 'rectangles' and int(v['mode']) == 2)
        children = parts + frame if first_inner else frame + parts
        if not children:
            return []
        g = Group(children=children, name=tr('Découpe : {0}').format(tr(CP.PATTERNS[kind])))
        self._add_items([g])
        return [g]

    def cut_pattern_dialog(self, kind: str) -> list:
        from dataclasses import make_dataclass

        from ...core.cutpatterns import PATTERNS
        from ..dialogs import ParamsDialog
        fields = self.CUT_FIELDS[kind]
        P = make_dataclass('P', [(n, type(d), d) for n, _l, d in fields] + [('x', float, 0.0), ('y', float, 0.0)])
        pl = self.canvas.doc.plate
        start = (pl.x, pl.y) if pl is not None and kind != 'rondelle' else self._view_center()
        p = P(**{n: type(d)(self.settings.value(f'decoupe/{kind}/{n}', d)) if not isinstance(d, bool)
                 else self.settings.value(f'decoupe/{kind}/{n}', d) in (True, 'true') for n, _l, d in fields},
              x=start[0], y=start[1])
        labels = {n: tr(lab) for n, lab, _d in fields}
        labels.update({'x': tr('Centre X (mm)') if kind == 'rondelle' else tr('Coin bas gauche X (mm)'),
                       'y': tr('Centre Y (mm)') if kind == 'rondelle' else tr('Coin bas gauche Y (mm)')})
        dlg = ParamsDialog(self, tr(PATTERNS[kind]), p, labels)
        if not dlg.exec():
            return []
        p = dlg.result_params()
        values = {n: getattr(p, n) for n, _l, _d in fields}
        for n, val in values.items():
            self.settings.setValue(f'decoupe/{kind}/{n}', val)
        from ...core.cutpatterns import MAX_PIECES, TooMany
        try:
            return self.cut_pattern(kind, values, (p.x, p.y))
        except TooMany as ex:                        # (les valeurs restent dans la fenêtre, à corriger)
            QMessageBox.warning(self, tr(PATTERNS[kind]),
                                tr('Trop de pièces : {0} traits à découper, {1} au plus. Réduisez le nombre de '
                                   'pièces ou agrandissez-les.').format(f'{ex.count:,.0f}'.replace(',', '\u202f'),
                                                                       f'{MAX_PIECES:,}'.replace(',', '\u202f')))
            return []

    def leds(self, spec) -> list:
        """LED (TypeEdit) : perçages des diodes pour chaque objet sélectionné
        (texte compris), un groupe « LED » par objet ; rend les groupes."""
        from ...core import leds as L
        from ...core import progress as P
        paths = []
        for it in self.canvas.selection:
            contours = []
            for x in _leaves([it]):
                p = x.path if isinstance(x, Shape) else (x.outline if isinstance(x, Text) else None)
                contours += list(p.contours) if p else []
            paths.append(geom.Path(contours))

        def work() -> list:
            got = []
            for k, path in enumerate(paths):
                P.step(k, len(paths))
                got.append(L.layout(path, spec))
            return got
        found = self._tracked(tr('LED'), work)
        if found is None:                                # annulé
            return []
        out = []
        for pts in found:
            if pts:
                out.append(Group(children=[Shape(path=L.circles(pts, spec.diameter), tool=self.canvas.current_tool_index,
                                                 name=tr('LED'))],
                                 name=tr('LED : {0} diode(s)').format(len(pts))))
        if not out:
            QMessageBox.information(self, tr('LED'), tr('Aucune diode : sélectionnez des contours ou des textes.'))
            return []
        self._add_items(out)
        return out

    def perforate_dialog(self, params: dict | None = None) -> list:
        """Perforation (SHEET PERFORATE, d'après SolidCraft) : trous dans la
        matière des contours fermés choisis (réunis, pair-impair), à une marge
        des bords et des traits ouverts choisis."""
        from ...core import perforate as PF
        from ...core import solids as SO
        from ...core.geom import Path
        sel = [it for it in _leaves(self.canvas.selection) if isinstance(it, Shape) and not SO.is_solid(it)
               and it.path.contours]
        closed = [c for it in sel for c in it.path.contours if c.closed and c.segments]
        lines = [c for it in sel for c in it.path.contours if not c.closed and c.segments]
        if not closed:
            self.statusBar().showMessage(tr('Sélectionnez des contours fermés (et des traits à éviter).'), 6000)
            return []
        p = self._ask('perforation', tr('Perforer'),
                      [('diameter', float, 3.0, tr('Diamètre des trous (mm)')),
                       ('pitch', float, 5.0, tr('Pas entre axes (mm)')),
                       ('margin', float, 0.0, tr('Marge aux bords et aux traits (mm ; 0 : le diamètre)')),
                       ('pattern', str, 'quinconce', tr('Disposition')),
                       ('align', str, 'centre', tr('Départ des rangées'))],
                      choices={'pattern': [(k, tr(v)) for k, v in PF.PATTERNS.items()],
                               'align': [(k, tr(v)) for k, v in PF.ALIGNS.items()]}, params=params)
        if p is None:
            return []
        try:
            got = self._tracked(tr('Perforer'), PF.perforate, Path(closed), float(p['diameter']), float(p['pitch']),
                                float(p['margin']) or None, p['pattern'] == 'carre', lines, p['align'])
            if got is None:                              # annulé
                return []
            path, n, ratio = got
        except ValueError as ex:
            self.statusBar().showMessage(tr('Perforation impossible : {0}').format(ex), 6000)
            return []
        if not n:
            self.statusBar().showMessage(tr('Aucun trou ne tient avec ce pas et cette marge.'), 6000)
            return []
        tool = next((it.tool for it in sel if any(c.closed for c in it.path.contours)), 0)
        out = [Shape(path=path, tool=tool, name=tr('Perforation'))]
        self._add_items(out)
        self.statusBar().showMessage(tr('{0} trous, {1} % ajouré').format(n, f'{100 * ratio:.1f}'), 8000)
        return out

    def leds_dialog(self) -> list:
        import dataclasses

        from ...core.leds import LedSpec
        from ..dialogs import ParamsDialog
        spec = LedSpec()
        for f in dataclasses.fields(spec):
            v = self.settings.value(f'led/{f.name}', getattr(spec, f.name))
            d = getattr(spec, f.name)
            setattr(spec, f.name, v in (True, 'true') if isinstance(d, bool) else type(d)(v))
        dlg = ParamsDialog(self, tr('LED'), spec, {
            'diameter': tr('Ø du perçage d\'une diode (mm)'), 'layout': tr('Disposition'),
            'spacing_min': tr('Écart minimum entre axes (mm)'), 'spacing_max': tr('Écart maximum entre axes (mm)'),
            'count': tr('Nombre de diodes par contour (0 : selon l\'écart)'), 'corners': tr('Une diode à chaque angle'),
            'corner_angle': tr('Angle limite (°)'), 'offset_start': tr('Décalage au début (contour ouvert, mm)'),
            'offset_end': tr('Décalage à la fin (contour ouvert, mm)'), 'grid_x': tr('Grille : pas en X (mm)'),
            'grid_y': tr('Grille : pas en Y (mm)'), 'grid_angle': tr('Grille : angle (°)'),
            'collisions': tr('Gérer les collisions (écarter les diodes qui se touchent)')},
            choices={'layout': [('contour', tr('Sur les contours')), ('interieur', tr('À l\'intérieur (grille)'))]})
        if not dlg.exec():
            return []
        spec = dlg.result_params()
        for f in dataclasses.fields(spec):
            self.settings.setValue(f'led/{f.name}', getattr(spec, f.name))
        return self.leds(spec)

    def texture_shapes(self, kind: str = 'hilbert', iterations: int = 4, border: bool = False) -> list:
        """Texture (TypeEdit) sur chaque objet sélectionné à contours fermés ;
        rend les nouvelles formes (une par objet, couleur de l'objet)."""
        from ...core.texture import texture
        jobs = []
        for it in self.canvas.selection:
            leaves = [x for x in _leaves([it]) if isinstance(x, (Shape, Text))]
            contours = [c for x in leaves for c in ((x.path if isinstance(x, Shape) else x.outline).contours
                                                     if (x.path if isinstance(x, Shape) else x.outline) else [])]
            jobs.append((it.tool, geom.Path(contours)))
        from ...core import progress as P

        def work():
            out = []
            for k, (tool, path) in enumerate(jobs):
                P.step(k, len(jobs))
                p = texture(path, kind, iterations, border)
                if p.contours:
                    out.append(Shape(path=p, tool=tool, name=tr('Texture')))
            return out
        new = self._tracked(tr('Texture'), work)
        if new is None:                                  # annulé
            return []
        if not new:
            QMessageBox.information(self, tr('Texture'), tr('Sélectionnez des contours fermés ou des textes.'))
            return []
        self._add_items(new)
        return new

    def texture_create(self, pattern: str | None = None, width: float = 3.0, symmetry: str = 'auto',
                       angle: float = 0.0, border: bool = False) -> list:
        """Création de texture (TypeEdit) : un motif (modèle, ou les traits
        ouverts sélectionnés) répété par symétrie dans chaque objet à contours
        fermés de la sélection, coupé à lui ; rend les nouvelles formes."""
        from ...core import pathops
        from ...core import patterns as PT
        if pattern is None:
            from dataclasses import dataclass
            from ..dialogs import ParamsDialog

            @dataclass
            class P:
                pattern: str = str(self.settings.value('texture2/motif', 'chevrons'))
                width: float = float(self.settings.value('texture2/case', 3.0))
                symmetry: str = 'auto'
                angle: float = 0.0
                border: bool = False
            choices = {'pattern': [('selection', tr('Traits sélectionnés'))] +
                       [(k, tr(v[0])) for k, v in PT.PRESETS.items()],
                       'symmetry': [('auto', tr('Celle du modèle'))] + [(k, tr(v)) for k, v in PT.SYMMETRIES]}
            dlg = ParamsDialog(self, tr('Création de texture'), P(), {
                'pattern': tr('Motif'), 'width': tr('Largeur de la case (mm)'), 'symmetry': tr('Symétrie'),
                'angle': tr('Angle (°)'), 'border': tr('Avec les bords (garder les contours)')}, choices=choices)
            if not dlg.exec():
                return []
            p = dlg.result_params()
            self.settings.setValue('texture2/motif', p.pattern)
            self.settings.setValue('texture2/case', p.width)
            pattern, width, symmetry, angle, border = p.pattern, p.width, p.symmetry, p.angle, p.border
        leaves = [x for x in _leaves(self.canvas.selection) if isinstance(x, (Shape, Text))]

        def contours(x):
            path = x.path if isinstance(x, Shape) else x.outline
            return path.contours if path else []
        if pattern == 'selection':
            opened = [c.flatten(0.01) for x in leaves for c in contours(x) if not c.closed and c.segments]
            opened = [pl for pl in opened if len(pl) >= 2]
            if not opened:
                QMessageBox.information(self, tr('Création de texture'),
                                        tr('Dessinez le motif en traits ouverts et sélectionnez-le avec les contours.'))
                return []
            motif, cell = PT.motif_of(opened)
            sym = 'translation' if symmetry == 'auto' else symmetry
        else:
            motif, cell, advised = PT.preset_motif(pattern, max(0.05, width))
            sym = advised if symmetry == 'auto' else symmetry
        from ...core import progress as P

        def work():
            new = []
            for k, (tool, closed) in enumerate(jobs):
                P.step(k, len(jobs))
                region = pathops._to_shapely(pathops.normalize(closed))
                p = PT.tile(region, motif, cell, sym, angle)
                if border:
                    p = geom.Path(p.contours + closed.contours)
                if p.contours:
                    new.append(Shape(path=p, tool=tool, name=tr('Texture')))
            return new
        jobs = [(x.tool, geom.Path([c for c in contours(x) if c.closed and c.segments])) for x in leaves]
        jobs = [j for j in jobs if j[1].contours]
        try:                                             # dans le fil de calcul : une case fine gelait la fenêtre
            new = self._tracked(tr('Création de texture'), work)
        except ValueError:
            QMessageBox.warning(self, tr('Création de texture'), tr('Case trop petite pour cette surface.'))
            return []
        if new is None:                                  # annulé
            return []
        if not new:
            QMessageBox.information(self, tr('Création de texture'), tr('Sélectionnez des contours fermés ou des textes.'))
            return []
        self._add_items(new)
        return new

    def texture_dialog(self) -> list:
        from dataclasses import dataclass

        from ...core.texture import CURVES
        from ..dialogs import ParamsDialog

        @dataclass
        class P:
            kind: str = 'hilbert'
            iterations: int = 4
            border: bool = False
        p = P(str(self.settings.value('texture/courbe', 'hilbert')), int(self.settings.value('texture/iterations', 4)))
        dlg = ParamsDialog(self, tr('Texture'), p, {'kind': tr('Courbe'), 'iterations': tr('Itérations (finesse)'),
                                                    'border': tr('Avec les bords (garder les contours)')},
                           choices={'kind': [(k, tr(v[0])) for k, v in CURVES.items()]})
        if not dlg.exec():
            return []
        p = dlg.result_params()
        self.settings.setValue('texture/courbe', p.kind)
        self.settings.setValue('texture/iterations', p.iterations)
        return self.texture_shapes(p.kind, p.iterations, p.border)

    def revolution_dialog(self) -> list:
        from dataclasses import dataclass

        from ..dialogs import ParamsDialog

        @dataclass
        class P:
            count: int = 6
            clockwise: bool = True
        p = P(int(self.settings.value('symetrie/copies', 6)))
        dlg = ParamsDialog(self, tr('Courbe de révolution'), p, {'count': tr('Nombre de répétitions'),
                                                                  'clockwise': tr('Dans le sens horaire')})
        if not dlg.exec():
            return []
        p = dlg.result_params()
        return self.revolution(max(1, p.count), p.clockwise)

    def tangents(self, kind: str = 'externes') -> list:
        """Tangentes (ou enveloppe) aux deux cercles de la sélection."""
        from ...core.shapes import belt, circle_tangents
        circles = self._two_circles()
        if len(circles) != 2:
            QMessageBox.information(self, tr('Tangentes'), tr('Sélectionnez exactement deux cercles.'))
            return []
        (c1, r1), (c2, r2) = circles
        if kind == 'enveloppe':
            b = belt(c1, r1, c2, r2)
            contours = [b] if b is not None else []
        else:
            contours = circle_tangents(c1, r1, c2, r2, kind)
        if not contours:
            QMessageBox.information(self, tr('Tangentes'), tr('Aucune tangente possible pour ces cercles.'))
            return []
        tool = self.canvas.selection[0].tool
        new = [Shape(path=geom.Path([c]), tool=tool) for c in contours]
        self._add_items(new)
        return new

    def _two_circles(self) -> list:
        """Les cercles de la sélection ; trois au plus : au-delà de deux, le compte ne sert plus (toute une plaque
        choisie : 2,5 s à en chercher d'autres)."""
        from ...core.shapes import fit_circle
        circles = []
        for s in _leaves(self.canvas.selection):
            if isinstance(s, Shape):
                for c in s.path.contours:
                    f = fit_circle(c, 0.02)
                    if f:
                        circles.append((f[0], f[1]))
                        if len(circles) > 2:
                            return circles
        return circles

    def tangent_arc(self, radius: float, enclosing: bool = False) -> list:
        """Arcs de rayon `radius` tangents aux deux cercles de la sélection."""
        from ...core.shapes import tangent_arcs
        circles = self._two_circles()
        if len(circles) != 2:
            QMessageBox.information(self, tr('Arc tangent'), tr('Sélectionnez exactement deux cercles.'))
            return []
        (c1, r1), (c2, r2) = circles
        contours = tangent_arcs(c1, r1, c2, r2, radius, enclosing)
        if not contours:
            QMessageBox.information(self, tr('Arc tangent'),
                                    tr('Aucun arc de ce rayon ne touche les deux cercles.'))
            return []
        tool = self.canvas.selection[0].tool
        new = [Shape(path=geom.Path([c]), tool=tool) for c in contours]
        self._add_items(new)
        return new

    def tangent_arc_dialog(self) -> list:
        from PySide6.QtWidgets import QInputDialog
        r, ok = QInputDialog.getDouble(self, tr('Arc tangent'), tr('Rayon de l\'arc (mm)'),
                                       float(self.settings.value('arc_tangent/rayon', 5.0)), 0.001, 100000.0, 3)
        if not ok:
            return []
        kinds = [tr('À l\'extérieur des deux cercles (congé)'), tr('Englobant les deux cercles')]
        kind, ok = QInputDialog.getItem(self, tr('Arc tangent'), tr('Raccord'), kinds, 0, False)
        if not ok:
            return []
        self.settings.setValue('arc_tangent/rayon', r)
        return self.tangent_arc(r, enclosing=kinds.index(kind) == 1)

    def tangents_dialog(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        kinds = [('externes', tr('Tangentes externes')), ('internes', tr('Tangentes internes (croisées)')),
                 ('toutes', tr('Toutes les tangentes')), ('enveloppe', tr('Enveloppe (courroie, oblong)'))]
        label, ok = QInputDialog.getItem(self, tr('Tangentes'), tr('Tracer'), [k[1] for k in kinds], 0, False)
        if ok:
            self.tangents(next(k for k, lab in kinds if lab == label))

    # --- les opérations FAO faites « par objets » suivent ce qui remplace leurs objets (19/12) -----------------------
    # Règle : une opération n'usine jamais plus que ce qu'elle visait.
    def _machined(self):
        """Fonction : opération (dict) → {id() : objet terminal qu'elle usine}, comme `strategies.source_items` ; le
        dessin n'est parcouru qu'une fois pour toutes les opérations."""
        from ...cam import model, strategies
        from ...core import surface2d
        doc, memo = self.canvas.doc, {}
        leaves, place = [], None                         # les objets usinables ; identifiant, ou d'un groupe → rangs

        def index() -> dict:
            every = model.Operation(items=[it.id for L in doc.layers for it in L.items])
            leaves[:] = strategies.source_items(doc, every)
            rank, out = {id(x): k for k, x in enumerate(leaves)}, {}

            def walk(it) -> list:
                mine = [k for ch in it.children for k in walk(ch)] if isinstance(it, Group) else \
                    [rank[id(it)]] if id(it) in rank else []
                out.setdefault(it.id, []).extend(mine)
                return mine
            for L in doc.layers:
                for it in L.items:
                    walk(it)
            return out

        def of(d: dict) -> dict:
            nonlocal place
            op = model.Operation.from_dict(d)
            if surface2d.layer_filter(doc, op) is not None:      # une surface posée : chacune dans sa prise
                return {id(x): x for x in strategies.source_items(doc, op)}
            key = tuple(d['items'])
            if key not in memo:
                place = index() if place is None else place
                ranks = sorted({k for i in key for k in place.get(i, ())})
                memo[key] = {id(leaves[k]): leaves[k] for k in ranks}
            return memo[key]
        return of

    def _ops_before(self, items, holes: bool = True) -> list:
        """À appeler avant de remplacer `items` : [(opération, ses objets, {objets terminaux usinés}, ses trous)] des
        opérations faites sur eux ; un objet masqué n'est pas usiné. Celles qui n'usinent pas leurs objets
        (`preflight.NO_ITEMS`) n'y sont pas. `holes` faux : sans les trous."""
        from ...cam.preflight import NO_ITEMS
        doc = self.canvas.doc
        fao = doc.extra.get('fao') if isinstance(doc.extra, dict) else None
        ops = [d for d in (fao.get('operations') or []) if isinstance(d, dict) and d.get('items')
               and d.get('kind') not in NO_ITEMS] \
            if isinstance(fao, dict) and not self._replaying else []
        if not ops:
            return []
        from ...core import purge
        items = list(items)
        ids = self._ids_of(items)
        self._hollow, todo = set(), list(items)          # groupes et formes vides : rien à usiner, rien à rechoisir
        while todo:
            it = todo.pop()
            todo += getattr(it, 'children', ())
            if purge._empty(it) or isinstance(it, Group) and not any(True for _ in _leaves([it])):
                self._hollow.add(it.id)
        machined = self._machined()
        return [(d, list(d['items']), machined(d), self._holes_of(d) if holes else [])
                for d in ops if not ids.isdisjoint(d['items'])]

    def _holes_of(self, d: dict) -> list:
        """Les trous (x, y, rayon) que l'opération usine ; rien si elle n'en fait pas."""
        if d.get('kind') not in DRILLS:
            return []
        from ...cam import model, strategies
        return sorted(tuple(round(v, 3) for v in h)
                      for h in strategies.hole_centers(self.canvas.doc, model.Operation.from_dict(d)))

    @staticmethod
    def _ids_of(items) -> set:
        """Identifiants des objets et de tout ce qu'ils contiennent."""
        out = set()

        def walk(it):
            out.add(it.id)
            for ch in getattr(it, 'children', ()):
                walk(ch)
        for it in items:
            walk(it)
        return out

    @staticmethod
    def _aimed(leaf, mine: set, cut: dict) -> bool:
        """L'opération visait cet objet (`core.combine.Leaf`) : choisi, lui ou un de ses groupes, et usiné."""
        return not mine.isdisjoint(leaf.ids) and any(id(x) in cut for x in _leaves([leaf.source]))

    def _ops_whole(self, items) -> bool:
        """Chaque opération faite sur un de ces objets les vise tous : leur fusion peut garder l'identifiant de l'un."""
        from ...core.combine import traced
        found = traced(items)
        return all(self._aimed(leaf, set(mine), cut) and not self._spread(d, found)
                   for d, mine, cut, _holes in self._ops_before(items) for leaf in found)

    @staticmethod
    def _spread(d: dict, leaves) -> bool:
        """Un surfaçage prend chaque plaque à part, mais l'encombrement d'une forme entière : des plaques fondues en une
        lui feraient surfacer aussi l'espace entre elles."""
        return d.get('kind') == 'surfacage' and len({id(leaf.source) for leaf in leaves}) > 1

    def _ops_guard(self, items, **how):
        """À appeler avant de retirer ou de fondre `items` (au fond d'un groupe ou non) ; rend la fonction à appeler
        après : `_ops_follow(lost=True)`, avec ce qui est fondu dans chaque objet rendu."""
        ids = {id(it) for it in items}
        before = self._ops_before((top for L in self.canvas.doc.layers for top in L.items
                                   if id(top) in ids or any(id(x) in ids for x in _leaves([top]))), not how.get('soft'))
        return lambda made=None: self._ops_follow(before, made or {}, lost=True, **how)

    def _ops_merge(self, before: list, leaves: list, tol: float) -> None:
        """Après le retrait de contours superposés dans `leaves` (`traced`, pris avant) : le double qui reste vaut pour
        celui qui part, comme s'ils étaient fondus."""
        if not before:
            return
        from ...core import cleanup
        now = {(x.id, id(c)) for x in self.canvas.doc.iter_leaves() if isinstance(x, Shape) for c in x.path.contours}
        cell = max(tol * 50, 1e-6)                       # comme `cleanup.dedupe` : par case du centre

        def spot(c) -> tuple:
            x0, y0, x1, y1 = c.bbox()
            return int((x0 + x1) / 2 // cell), int((y0 + y1) / 2 // cell)
        stay, gone, made, lost = {}, [], {}, set()
        for leaf in leaves:
            for c in leaf.source.path.contours if isinstance(leaf.source, Shape) else ():
                if not c.segments:
                    continue
                if (leaf.source.id, id(c)) in now:
                    stay.setdefault(spot(c), []).append((leaf, c))
                else:
                    gone.append((leaf, c))
        for leaf, c in gone:
            x, y = spot(c)
            twin = next((other for i in (x, x - 1, x + 1) for j in (y, y - 1, y + 1)
                         for other, o in stay.get((i, j), ()) if cleanup.same_contour(c, o, tol)), None)
            if twin is None:
                lost.add(leaf.source.id)
            elif twin.source is not leaf.source:
                made.setdefault(twin.source.id, [twin]).append(leaf)
        self._ops_follow(before, made, lost=lost or True)

    def _ops_follow(self, before: list, made: dict, *, lost=False, kinds=None, check: bool = False,
                    soft: bool = False, emptied=frozenset()) -> list:
        """`before` : `_ops_before` ; `made` : {identifiant d'un objet rendu : les `Leaf` qui y sont fondus}. Une
        opération suit l'objet rendu si elle visait tout ce qui y est fondu. Sinon elle garde ses anciens identifiants,
        n'usine rien de plus, et la barre d'état la nomme : ses contours sont à rechoisir. Sa liste n'est jamais vidée
        (vide : tout le dessin). Le pas d'annulation, posé juste avant, retient les objets d'avant de chaque opération
        changée, rien d'autre de la FAO. `lost` : une opération dont un objet usiné a disparu sans successeur dans
        `made` est aussi à revoir (un ensemble : et celles qui usinaient ces identifiants, dont une part est perdue) ;
        `kinds` : seules ces natures peuvent suivre ; `check` : celles qui suivent sont à vérifier ; `soft` : objets
        retirés exprès (Supprimer, gomme) : rien ne change dans les opérations, elles sont nommées ; `emptied` : objets
        dont la commande a retiré tous les contours : l'opération garde ses autres objets, s'il lui en reste. Rend les
        noms des opérations à revoir."""
        self._forget_lost()
        if not before:
            return []
        from ...cam import model, strategies
        from .undo import OPS_ITEMS
        doc = self.canvas.doc
        present = self._ids_of(it for L in doc.layers for it in L.items)
        changed, drills = [], []
        machined, names = self._machined(), {}           # (le dessin d'après)

        def ids_of(objects: dict) -> set:
            if id(objects) not in names:
                names[id(objects)] = objects, {x.id for x in objects.values()}
            return names[id(objects)][1]
        for d, items, cut, holes in before:
            mine, touched, good = set(items), {}, True
            for n, leaves in made.items():
                if n in present and any(not mine.isdisjoint(leaf.ids) or leaf.source.id != n
                                        and not mine.isdisjoint(self._ids_of([leaf.source])) for leaf in leaves):
                    touched[n] = leaves
            gone = left = False
            if lost:
                left = ids_of(machined(d))
                away = ids_of(cut) - left - self._hollow
                away = away and away - self._ids_of(leaf.source for leaves in touched.values() for leaf in leaves)
                if left or touched:
                    away = away - emptied
                gone = bool(away) or isinstance(lost, set) and not lost.isdisjoint(ids_of(cut))
            if not touched and not gone and not self._hollow:
                continue
            name = self.cam_panel.op_label(model.Operation.from_dict(d))
            if gone and soft:
                if not left or d.get('kind') not in ALONE:       # (gravure… : ses autres contours ne changent pas)
                    (self._ops_check if left else self._ops_lost).append(name)
                continue
            if not touched and not gone:                 # rien qu'un groupe vide parti : oublié, s'il en reste un autre
                new = [i for i in items if i in present or i not in self._hollow]
                if new and new != items:
                    changed.append((d, items, new))
                continue
            if gone or kinds is not None and d.get('kind') not in kinds:
                good = False
            hidden = []
            for n, leaves in touched.items():
                if self._spread(d, leaves):
                    good = False
                for leaf in leaves:
                    if mine.isdisjoint(leaf.ids):
                        good = False                     # fondu avec ce que l'opération ne visait pas
                    elif leaf.source.id != n and not self._aimed(leaf, mine, cut):
                        hidden.append(n)                 # choisi mais masqué : bon tant que l'objet rendu l'est aussi
            if good and hidden:
                probe = model.Operation.from_dict(dict(d, items=hidden))
                good = not strategies.source_items(doc, probe)
            if good:
                heirs = {}
                if check:
                    self._ops_check.append(name)
                for n, leaves in touched.items():
                    already = any(x.source.id == n and not mine.isdisjoint(present.intersection(x.ids)) for x in leaves)
                    for i in {i for leaf in leaves for i in leaf.ids}:
                        if not already or i not in present:      # (déjà dans l'opération, par lui-même ou son groupe)
                            heirs.setdefault(i, []).append(n)
                new = list(dict.fromkeys(n for i in items for n in
                                         ([i] if i in present or i not in heirs else []) + heirs.get(i, [])
                                         if i in present or i in heirs or i not in self._hollow)) or items
            else:
                self._ops_lost.append(name)
                holes = None                             # (déjà nommée)
                new = items if d.get('kind') in ALONE else [i for i in items if i not in present] or [model.new_id()]
            if new != items:
                changed.append((d, items, new))
            if holes is not None and d.get('kind') in DRILLS:
                drills.append((d, holes))
        if changed:
            top = self._undo[-1] if self._undo else ()
            for d, items, new in changed:
                if len(top) > 7 and 'fao' not in top[7]:
                    top[7].setdefault(OPS_ITEMS, {}).setdefault(d.get('id'), items)
                d['items'] = new
            self.cam_panel.refresh()
        self._ops_holes = [self.cam_panel.op_label(model.Operation.from_dict(d)) for d, holes in drills
                           if self._holes_of(d) != holes]
        if self._with_lost(''):
            self.statusBar().showMessage(self._with_lost(''), 15000)
            QTimer.singleShot(0, self, self._say_lost)   # la commande dit souvent autre chose ensuite
        return self._ops_lost

    def _say_lost(self) -> None:
        """Les opérations à revoir, remises devant ce que la commande vient de dire."""
        lost, said = self._with_lost(''), self.statusBar().currentMessage()
        if lost and not said.startswith(lost):
            self.statusBar().showMessage(self._with_lost(said), 15000)

    def _forget_lost(self) -> None:
        """Commande suivante, ou annulée : le message des contours à rechoisir ne reste pas."""
        said = self._with_lost('')
        if said and self.statusBar().currentMessage().startswith(said):
            self.statusBar().clearMessage()
        self._ops_lost, self._ops_holes, self._ops_check = [], [], []

    def _with_lost(self, text: str) -> str:
        """`text`, et les opérations que la dernière commande laisse à revoir."""
        lost, holes, check = (getattr(self, k, None) for k in ('_ops_lost', '_ops_holes', '_ops_check'))
        return ' — '.join(t for t in (tr('{0} : contours à rechoisir').format(', '.join(lost)) if lost else '',
                                      tr('{0} : contour changé, à vérifier').format(', '.join(check)) if check else '',
                                      tr('{0} : trous changés, à vérifier').format(', '.join(holes)) if holes else '',
                                      text) if t)

    def _top_selection(self) -> list:
        """Les objets choisis qui sont au premier niveau d'un calque : seuls remplacés (un objet choisi dans un groupe y
        reste)."""
        top = {id(it) for L in self.canvas.doc.layers for it in L.items}
        return [it for it in self.canvas.selection if id(it) in top]

    def _replace_in_layers(self, old: list, new_by_old: dict, made: dict | None = None) -> list:
        """Remplace des objets de premier niveau (même calque, même rang). Les opérations FAO faites sur eux suivent
        (`_ops_follow`) : `made` dit ce qui est fondu dans chaque objet rendu ; d'office, chacun vient de l'objet qu'il
        remplace, et un objet qui garde son identifiant reste le sien (ses copies n'entrent pas dans l'opération)."""
        before = self._ops_before(old)
        if made is None and before:
            from ...core.combine import Leaf
            made = {}
            for o in old:
                new = new_by_old.get(id(o)) or []
                if o.id not in self._ids_of(new):
                    made.update((n.id, [Leaf(n, o, (o.id,), o)]) for n in new)
        ids = {id(o) for o in old}
        out = []
        for L in self.canvas.doc.layers:
            items = []
            for it in L.items:
                if id(it) in ids:
                    rep = new_by_old.get(id(it), [])
                    items.extend(rep)
                    out.extend(rep)
                else:
                    items.append(it)
            L.items = items
        self._ops_follow(before, made or {}, lost=True)
        return out

    def combine_items(self) -> None:
        if self._ctrl_on('combine'):                     # TypeEdit : Ctrl + Combiner groupe
            self.group()
            return
        from ...core import combine as C
        sel = self._top_selection()
        if len(sel) < 2:
            return
        sh, made = C.combined(sel)
        if sh is None:
            return
        self.push_undo()
        out = self._replace_in_layers(         # images et textes sans tracé restent, chacun à sa place (19/12)
            sel, {id(it): ([sh] if it is sel[0] else []) + C.without_path([it]) for it in sel}, made)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def uncombine_items(self) -> None:
        if self._ctrl_on('uncombine'):                   # TypeEdit : Ctrl + Décombiner dégroupe
            self.ungroup()
            return
        from ...core import combine as C
        sel = self._top_selection()
        rep, made = {}, {}
        for it in sel:                                   # (un seul contour : la forme elle-même)
            rep[id(it)], parts = C.separate(it)
            for k, v in parts.items():
                made.setdefault(k, []).extend(v)
        if not sel or all(len(v) <= 1 for v in rep.values()):
            return
        self.push_undo()
        out = self._replace_in_layers(sel, rep, made)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def explode_step(self) -> str:
        """S : un niveau de moins à chaque appui — les groupes de la sélection
        dégroupés ; sinon chaque forme à plusieurs contours extérieurs séparée
        en pièces (extérieur et ses trous) ; sinon chaque contour seul. Rend
        l'étape faite ('groupes', 'pieces', 'contours' ou '')."""
        from ...core import combine as C
        sel = self._top_selection()
        if any(isinstance(s, Group) for s in sel):
            self.ungroup()
            others = [s for s in sel if not isinstance(s, Group)]
            if others:
                self.canvas.select(list(self.canvas.selection) + others)
            self.statusBar().showMessage(tr('Groupes dégroupés (S : niveau suivant)'), 4000)
            return 'groupes'
        shapes = [s for s in sel if isinstance(s, Shape) and sum(1 for c in s.path.contours if c.segments) > 1]
        if not shapes:
            return ''
        rep = {id(s): C.pieces(s) for s in shapes}
        # une forme d'une seule pièce (un O, un cadre et son trou) reste en place pendant que les autres se séparent :
        # elle était retirée du dessin, encore choisie mais plus dans aucun calque (19/12)
        rep = {k: v for k, v in rep.items() if len(v) > 1}
        step = 'pieces' if rep else 'contours'
        if not rep:
            rep = {id(s): C.uncombine(s) for s in shapes}
        self.push_undo()
        out = self._replace_in_layers([s for s in shapes if id(s) in rep], rep) + [s for s in sel if id(s) not in rep]
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        self.statusBar().showMessage(self._with_lost(
            tr('Formes séparées en pièces (extérieur et trous) — S : chaque contour seul')
            if step == 'pieces' else tr('Contours séparés')), 15000 if self._with_lost('') else 4000)
        return step

    def combine_nested_items(self) -> None:
        from ...core import combine as C
        sel = self._top_selection()
        if not sel:
            return
        nested = self._tracked(tr('Englobants'), C.nested, sel)
        if nested is None:                               # annulé
            return
        got, made = nested
        shapes = [sh for sh, _src in got]
        if not shapes:
            return
        if len(got) == len(sel) and all(isinstance(it, Shape) for it in sel) and all(
                C.same_shape(a, b) for a, b in zip(sel, shapes)):
            self.statusBar().showMessage(tr('Rien à changer.'), 4000)
            return
        rep = {id(it): [] for it in sel}                 # chaque forme dans le calque, au rang de l'objet d'où vient
        for sh, src in got:                              # son contour extérieur ; images et textes sans tracé restent
            rep[id(src.top)].append(sh)
        for it in sel:
            rep[id(it)] += C.without_path([it])
        self.push_undo()
        out = self._replace_in_layers(sel, rep, made)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        self.statusBar().showMessage(self._with_lost(
            tr('{0} forme(s) : contours extérieurs avec leurs trous').format(len(shapes))),
            15000 if self._with_lost('') else 5000)

    def distribute_gap(self) -> float | None:
        """L'espace imposé de Répartir H, Répartir V (mm) ; None : à espaces égaux entre le premier et le dernier (le
        réglage d'office ; clic droit sur le bouton, ou F10 › Dessin ; demande du 19/12)."""
        from ..options import value
        return value(self.settings, 'espacer/ecart') if value(self.settings, 'repartir/mode') == 'espace' else None

    def distribute_settings(self, params: dict | None = None):
        """Clic droit sur Répartir H ou V : à espaces égaux, ou un espace de x mm (celui d'Espacer H, V) ; retenu. Rend
        les réglages ou None."""
        from ..options import value
        cur = {'mode': value(self.settings, 'repartir/mode'), 'gap': value(self.settings, 'espacer/ecart')}
        self.settings.setValue('cad/repartir', cur)      # ceux de F10 et d'Espacer, proposés
        p = self._ask('repartir', tr('Répartir H, Répartir V'),
                      [('mode', str, cur['mode'], tr('Répartir')),
                       ('gap', float, cur['gap'], tr('Espace (mm), entre bords d’objets ou entre points'))],
                      choices={'mode': [('egal', tr('Entre le premier et le dernier')),
                                        ('espace', tr('À un espace de x mm, depuis le premier'))]}, params=params)
        if p is None:
            return None
        self.settings.setValue('repartir/mode', 'espace' if p['mode'] == 'espace' else 'egal')
        self.settings.setValue('espacer/ecart', float(p['gap']))
        return p

    def _say_distributed(self, gap: float | None) -> None:
        self._say_kept(
            tr('Répartis entre le premier et le dernier (clic droit sur Répartir : un espace de x mm)') if gap is None
            else tr('Espace de {0} mm depuis le premier (clic droit sur Répartir : entre le premier et le dernier)')
            .format(f'{gap:g}'))

    def _with_reference(self, sel: list) -> list:
        """Répartir, Espacer après un alignement : la référence, désélectionnée, compte encore dans l'ensemble (elle
        reste ensuite choisie avec les autres) ; pas si elle a été gelée depuis : elle serait déplacée."""
        ref = self._kept_reference()
        layer = self.canvas.doc.layer_of(ref) if ref is not None else None
        return sel if layer is None or layer.locked or ref.locked else [ref, *sel]

    def distribute_items(self, kind: str) -> None:
        from ...core import combine as C
        gap = self.distribute_gap() if kind in ('h', 'v') else None      # (Centres H, V : toujours égaux)
        if self._distribute_points(kind, gap):           # Mode Point : les points choisis
            return
        sel = self._with_reference(list(self.canvas.selection))
        if len(sel) < (3 if gap is None else 2):
            QMessageBox.information(self, tr('Répartir'), tr('Sélectionnez au moins trois objets.') if gap is None
                                    else tr('Sélectionnez au moins deux objets.'))
            return
        axis = 'x' if kind in ('h', 'hc') else 'y'
        mode = 'centers' if kind in ('hc', 'vc') else 'gaps'
        moved = C.distribute(sel, axis, mode) if gap is None else C.space_fixed(sel, axis, gap)
        if kind in ('h', 'v'):
            self._say_distributed(gap)
        self.push_undo()
        out = self._replace_in_layers(sel, {id(a): [b] for a, b in zip(sel, moved)})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def space_items(self, kind: str) -> None:
        """Espacement imposé entre les objets (le premier reste en place)."""
        from dataclasses import dataclass
        from ...core import combine as C
        from ..dialogs import ParamsDialog
        sel = self._with_reference(list(self.canvas.selection))
        points = (self._node_points() or (None, None, 0))[2]
        if len(sel) < 2 and not points:                  # (Mode Point : les points choisis, demande du 19/12)
            QMessageBox.information(self, tr('Espacer'), tr('Sélectionnez au moins deux objets.'))
            return

        @dataclass
        class Spec:
            gap: float = float(self.settings.value('espacer/ecart', 2.0))
        dlg = ParamsDialog(self, tr('Espacer'), Spec(), {'gap': tr('Écart entre les objets (mm)')})
        if not dlg.exec():
            return
        gap = dlg.result_params().gap
        self.settings.setValue('espacer/ecart', gap)
        if self._distribute_points(kind, gap):
            return
        self._apply_moved(sel, C.space_fixed(sel, 'x' if kind == 'h' else 'y', gap))

    def same_size_items(self, which: str) -> None:
        """Largeur, hauteur ou taille de l'objet sélectionné en premier, comme TypeEdit ; après un alignement, de sa
        référence, qui ne change pas et reste gardée (19/12)."""
        from ...core import combine as C
        sel = list(self.canvas.selection)
        ref = self._kept_reference()
        if ref is None and len(sel) < 2:
            QMessageBox.information(self, tr('Même taille'), tr('Sélectionnez au moins deux objets, la référence en premier.'))
            return
        from ...core import memory
        ratio = self.settings.value('meme_taille/proportions', False) in (True, 'true')
        with memory.bulk():                              # (des milliers de formes neuves d'un coup)
            if ref is None:
                self._apply_moved(sel, C.same_size(sel, which, 0, keep_ratio=ratio))
                return
            self._apply_moved(sel, C.same_size([ref, *sel], which, 0, keep_ratio=ratio)[1:])
        self._say_kept(tr('{0} objet(s) à la taille de la dernière référence, qui ne change pas').format(len(sel)))

    def _apply_moved(self, sel, moved) -> None:
        self.push_undo()
        out = self._replace_in_layers(sel, {id(a): [b] for a, b in zip(sel, moved)})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    # --- braille, photo -------------------------------------------------------------
    def _nothing_placed(self) -> None:
        """Le résultat validé est vide (Braille sans texte, trame toute blanche, esquisse vide) : on le dit."""
        QMessageBox.information(self, tr('Rien à poser'), tr('Le résultat est vide : rien n’a été posé.'))

    def _replace_keep_corner(self, old: Group, new: Group) -> None:
        """Remplace un objet par sa version recalculée, coin haut gauche gardé."""
        ob, nb = old.bbox(), new.bbox()
        if nb is None or ob is None:                         # (vide : l'objet reste tel qu'il était)
            self._nothing_placed()
            return
        from ...core.document import placed_like
        new = placed_like(new, old, top=True)                # tourné, il le reste (24/12)
        self.push_undo()
        out = self._replace_in_layers([old], {id(old): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def _place_centered(self, g: Group) -> bool:
        """Posé au centre de la vue ; faux (et dit) s'il n'y a rien à poser."""
        bb = g.bbox()
        if bb is None:
            self._nothing_placed()
            return False
        cx, cy = self._view_center()
        self._add_items([g.transformed(Affine.translation(cx - (bb[0] + bb[2]) / 2, cy - (bb[1] + bb[3]) / 2))])
        return True

    def _place_curve(self, path) -> Shape | None:
        """Le tracé sur l'outil courant, au centre de la vue."""
        s = Shape(path=path, tool=self.canvas.current_tool_index)
        if not self._place_centered(s):
            return None
        return self.canvas.selection[0]

    def equation_curve(self, params: dict | None = None, exec_dialog: bool = True):
        """Courbe tirée de formules ; `params` : kind, first, second, start, end (essais). Rend la forme, ou la fenêtre
        si `exec_dialog` est faux."""
        from ...core import equation as EQ
        from ..curves_dialog import EquationDialog
        if params is not None:
            return self._place_curve(EQ.equation_path(params['kind'], params['first'], params.get('second', ''),
                                                      params['start'], params['end']))
        dlg = EquationDialog(self, self.settings.value('cad/equation', None))
        if not exec_dialog:
            return dlg
        if not dlg.exec():
            return None
        self.settings.setValue('cad/equation', dlg.values())
        return self._place_curve(dlg.result)

    def guilloche_dialog(self, spec=None, exec_dialog: bool = True):
        """Motif de guilloché ; `spec` : GuillocheSpec (essais). Rend la forme, ou la fenêtre si `exec_dialog` est faux."""
        from ...core import equation as EQ
        from ..curves_dialog import GuillocheDialog
        if spec is not None:
            return self._place_curve(EQ.guilloche(spec))
        dlg = GuillocheDialog(self, self.settings.value('cad/guilloche', None))
        if not exec_dialog:
            return dlg
        if not dlg.exec():
            return None
        self.settings.setValue('cad/guilloche', dlg.values())
        return self._place_curve(dlg.result)

    def new_braille(self) -> None:
        from ...core import braille as BR
        from ..dialogs import BrailleDialog
        dlg = BrailleDialog(self)
        if dlg.exec():
            self._place_centered(BR.build(dlg.result_spec(), self.canvas.current_tool_index))

    def edit_braille(self, g: Group) -> None:
        from ...core import braille as BR
        from ..dialogs import BrailleDialog
        dlg = BrailleDialog(self, BR.BrailleSpec.from_dict(g.extra['braille']))
        if dlg.exec():
            self._replace_keep_corner(g, BR.build(dlg.result_spec(), g.tool))

    def _halftone_from(self, spec, tool: int):
        from ...core import halftone as HT
        from ..dialogs import load_gray
        from ..progress import run
        return run(self, tr('Photo en points'), HT.build, load_gray(spec.source), spec, tool)

    #: vectorisation en arcs : écart permis aux courbes (mm)
    ARC_TOL = 0.02

    TRACE_LABELS = {'threshold': 'Seuil (0 à 1, négatif = automatique)', 'invert': 'Encre claire sur fond sombre',
                    'speckle': 'Taches ignorées (aire en pixels)', 'tolerance': 'Écart de simplification (pixels)',
                    'corner_angle': 'Angle des coins (°)', 'smooth': 'Courbes entre les coins',
                    'centerline': 'Trait central (gravure en un passage)',
                    'min_length': 'Trait central : barbules ignorées (pixels)',
                    'arcs': 'En arcs et segments (au lieu de courbes de Bézier)',
                    'segment': 'Longueur des segments (mm, 0 = automatique)',
                    'curvature': 'Courbure continue (lissage C∞)',
                    'smoothing': 'Force du lissage (pixels)',
                    'colors': 'Couleurs cherchées (1 : noir et blanc)',
                    'keep_background': 'Couleurs : tracer aussi le fond'}

    def trace_image(self) -> None:
        """Vectorise l'image sélectionnée (contours posés dessus) ou un
        fichier image (largeur demandée, centré dans la vue)."""
        from dataclasses import make_dataclass
        from ...core import trace as TR
        from ...core.document import Image
        from ...core.geom import Path
        from ..canvas import dib_to_qimage
        from ..dialogs import ParamsDialog, qimage_gray, qimage_rgb
        sel = [it for it in self.canvas.selection if isinstance(it, Image)]
        s = self.settings
        spec = TR.TraceSpec(threshold=float(s.value('vectorisation/seuil', -1.0)),
                            speckle=float(s.value('vectorisation/taches', 4.0)),
                            tolerance=float(s.value('vectorisation/ecart', 0.8)),
                            corner_angle=float(s.value('vectorisation/coins', 60.0)),
                            smooth=s.value('vectorisation/lissage', 'true') in (True, 'true'),
                            centerline=s.value('vectorisation/central', 'false') in (True, 'true'),
                            min_length=float(s.value('vectorisation/barbules', 3.0)),
                            arcs=s.value('vectorisation/arcs', 'false') in (True, 'true'),
                            segment=float(s.value('vectorisation/segment', 0.0)),
                            curvature=s.value('vectorisation/courbure', 'false') in (True, 'true'),
                            smoothing=float(s.value('vectorisation/lissage_force', 2.0)),
                            colors=int(s.value('vectorisation/couleurs', 1)),
                            keep_background=s.value('vectorisation/fond', 'false') in (True, 'true'))
        labels = {k: tr(v) for k, v in self.TRACE_LABELS.items()}
        if sel:
            im = sel[0]
            from ...core import safe_image
            q = dib_to_qimage(im.data) if im.fmt == 'dib' else safe_image.decode(im.data)
            if q is None or q.isNull():
                QMessageBox.warning(self, tr('Vectoriser'), tr('Image illisible.'))
                return
            params = spec
        else:
            from ...io import raster
            path, _ = QFileDialog.getOpenFileName(self, tr('Vectoriser'), self._last_dir('image'),
                                                  tr('Images ({0})').format(raster.image_patterns()))
            if not path:
                return
            self._remember_dir('image', path)
            try:
                q, _orig, _note = raster.load_image(path)  # grandes images comprises (limite de Qt levée)
            except ValueError as ex:
                QMessageBox.warning(self, tr('Vectoriser'), str(ex))
                return
            P = make_dataclass('P', [(k, type(getattr(spec, k))) for k in self.TRACE_LABELS] + [('width', float)])
            params = P(*[getattr(spec, k) for k in self.TRACE_LABELS], float(s.value('vectorisation/largeur', 50.0)))
            labels['width'] = tr('Largeur du dessin (mm)')
        dlg = ParamsDialog(self, tr('Vectoriser'), params, labels)
        if not dlg.exec():
            return
        r = dlg.result_params()
        spec = TR.TraceSpec(**{k: getattr(r, k) for k in self.TRACE_LABELS})
        for key, v in (('seuil', spec.threshold), ('taches', spec.speckle), ('ecart', spec.tolerance),
                       ('coins', spec.corner_angle), ('lissage', spec.smooth),
                       ('central', spec.centerline), ('barbules', spec.min_length), ('arcs', spec.arcs),
                       ('segment', spec.segment), ('courbure', spec.curvature),
                       ('lissage_force', spec.smoothing), ('couleurs', spec.colors),
                       ('fond', spec.keep_background)):
            s.setValue(f'vectorisation/{key}', v)
        from ..progress import Cancelled, run
        multi = spec.colors > 1 and not spec.centerline
        try:
            if multi:
                rgb, real = qimage_rgb(q, max_side=2500)
                size = rgb.shape[:2]
            else:
                gray = qimage_gray(q, max_side=2500)
                size = gray.shape
            if spec.segment > 0:                          # mm → pixels de l'image analysée
                import math
                mm_w = math.hypot(sel[0].matrix.a, sel[0].matrix.b) if sel else max(0.1, r.width)
                spec.segment = spec.segment * size[1] / max(mm_w, 1e-9)
            if multi:
                layers = run(self, tr('Vectorisation'), TR.trace_colors, rgb, spec, real)
                contours = [c for _col, cs in layers for c in cs]
            else:
                contours = run(self, tr('Vectorisation'), TR.trace_centerline if spec.centerline else TR.trace, gray, spec)
        except Cancelled:
            return
        except ValueError as ex:
            QMessageBox.warning(self, tr('Vectoriser'), str(ex))
            return
        if not contours:
            QMessageBox.information(self, tr('Vectoriser'), tr('Aucun contour trouvé (essayer un autre seuil).'))
            return
        H, W = size
        if sel:
            m = sel[0].matrix @ Affine(1 / W, 0, 0, 1 / H, 0, 0)
            tool = sel[0].tool
        else:
            width = max(0.1, r.width)
            s.setValue('vectorisation/largeur', width)
            height = width * H / W
            cx, cy = self._view_center()
            m = Affine(width / W, 0, 0, -height / H, cx - width / 2, cy + height / 2)
            tool = self.canvas.current_tool_index
        def placed(cs):
            p = Path([c.transformed(m) for c in cs])
            if spec.arcs:                                 # arcs de cercle et droites, à 0,02 mm près
                from ...core.biarc import to_arcs
                p = to_arcs(p, self.ARC_TOL)
            return p
        if multi:
            self._add_traced_colors([(col, placed(cs)) for col, cs in layers])
            self.statusBar().showMessage(tr('{0} contour(s) tracé(s) en {1} couleur(s)').format(len(contours), len(layers)),
                                         6000)
            return
        shape = Shape(path=placed(contours), tool=tool, name=tr('Vectorisation'))
        self._add_items([shape])
        self.statusBar().showMessage(tr('{0} contour(s) tracé(s)').format(len(contours)), 6000)

    def _add_traced_colors(self, layers: list) -> Group:
        """Une forme remplie par couleur, sur l'outil de cette couleur (repris, ou ajouté au dessin), en un groupe."""
        doc = self.canvas.doc
        self.push_undo(tr('Vectoriser'))
        shapes = [Shape(path=p, tool=k, filled=True, name=col) for k, (col, p) in enumerate(layers)]
        doc.adopt_tool_colors(shapes, {k: col for k, (col, _p) in enumerate(layers)})
        g = Group(children=shapes, name=tr('Vectorisation'), tool=shapes[0].tool)
        doc.add(g)
        self.canvas.invalidate()
        self.canvas.select([g])
        self._on_doc_changed()
        return g

    def new_halftone(self) -> None:
        from ..dialogs import HalftoneDialog
        dlg = HalftoneDialog(self)
        if not dlg.exec():
            return
        from ..progress import Cancelled
        try:
            g = self._halftone_from(dlg.result_spec(), self.canvas.current_tool_index)
        except Cancelled:
            return
        except Exception as ex:
            QMessageBox.critical(self, tr('Photo (trame)'), str(ex))
            return
        self._place_centered(g)

    def edit_halftone(self, g: Group) -> None:
        from ...core import halftone as HT
        from ..dialogs import HalftoneDialog
        dlg = HalftoneDialog(self, HT.HalftoneSpec.from_dict(g.extra['halftone']))
        if not dlg.exec():
            return
        from ..progress import Cancelled
        try:
            new = self._halftone_from(dlg.result_spec(), g.tool)
        except Cancelled:
            return
        except Exception as ex:
            QMessageBox.critical(self, tr('Photo (trame)'), str(ex))
            return
        self._replace_keep_corner(g, new)

    # --- ordre, gel, masquage --------------------------------------------------------
    def reorder(self, kind: str) -> None:
        """Ordre dans le calque de chaque objet sélectionné (l'ordre de la
        liste est celui du dessin et de l'usinage)."""
        sel = {id(s) for s in self.canvas.selection}
        if not sel:
            return
        orders = []                                      # (déjà devant, derrière : ni pas vide, ni Refaire vidé)
        for L in self.canvas.doc.layers:
            items = L.items
            picked = [it for it in items if id(it) in sel]
            if not picked:
                continue
            rest = [it for it in items if id(it) not in sel]
            if kind == 'front':
                items = rest + picked
            elif kind == 'back':
                items = picked + rest
            else:
                items = list(items)
                rng = range(len(items) - 2, -1, -1) if kind == 'forward' else range(1, len(items))
                for i in rng:
                    j = i + 1 if kind == 'forward' else i - 1
                    if id(items[i]) in sel and id(items[j]) not in sel:
                        items[i], items[j] = items[j], items[i]
            if any(a is not b for a, b in zip(items, L.items)):
                orders.append((L, items))
        if not orders:
            self.statusBar().showMessage(tr('L’ordre est déjà celui-là : rien de changé.'), 4000)
            return
        self.push_undo()
        for L, items in orders:
            L.items = items
        self.canvas.invalidate()
        self._on_doc_changed()

    def _set_flag(self, items, attr: str, value: bool) -> None:
        for it in items:
            setattr(it, attr, value)

    def freeze_selection(self) -> None:
        """Geler / dégeler (TypeEdit) : la sélection se gèle, les objets gelés désignés au clic se dégèlent."""
        sel, thawed = list(self.canvas.selection), self.canvas.frozen_selected()
        if not sel and not thawed:
            return
        self.push_undo()
        self._set_flag(sel, 'locked', True)
        self._set_flag(thawed, 'locked', False)
        self.canvas.select(thawed)
        self.canvas.invalidate()
        self._on_doc_changed()
        if sel:
            self.statusBar().showMessage(tr('{0} objet(s) gelé(s)').format(len(sel)), 4000)
        else:
            self.statusBar().showMessage(tr('{0} objet(s) dégelé(s)').format(len(thawed)), 4000)

    def unfreeze_all(self) -> None:
        items = [it for L in self.canvas.doc.layers for it in L.items if it.locked]
        if not items:
            return
        self.push_undo()
        self._set_flag(items, 'locked', False)
        self.canvas.select(items)
        self._on_doc_changed()

    def hide_selection(self) -> None:
        sel = list(self.canvas.selection)
        if not sel:
            return
        self.push_undo()
        self._set_flag(sel, 'visible', False)
        self.canvas.select([])
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} objet(s) masqué(s)').format(len(sel)), 4000)

    def compare_dialog(self):
        """Comparer le dessin affiché à un autre onglet ou à un fichier lu du
        disque ; rend la comparaison (None si abandon)."""
        from PySide6.QtWidgets import QInputDialog
        others = [i for i in range(len(self.docs)) if i != self.doc_index]
        disk = tr('Fichier sur le disque…')
        choice = disk
        if others:
            names = [self.docs[i].name() for i in others] + [disk]
            choice, ok = QInputDialog.getItem(self, tr('Comparer'), tr('Comparer le dessin affiché à :'),
                                              names, 0, False)
            if not ok:
                return None
        if choice != disk:
            i = others[[self.docs[j].name() for j in others].index(choice)]
            return self.compare_with(self.docs[i].doc, self.docs[i].name())
        path, _f = QFileDialog.getOpenFileName(self, tr('Comparer à'), self._last_dir('ouvrir'),
                                               registry.filter_string())
        if not path:
            return None
        from ..progress import Cancelled, run
        try:
            other = run(self, tr('Lecture de {0}').format(pathlib.Path(path).name), registry.open_document, path)
            self._after_read(other, path)
        except Cancelled:
            return None
        except Exception as ex:
            if not self._offer_oda(ex):              # DWG sans ODA File Converter
                QMessageBox.critical(self, tr('Ouverture impossible'), f'{pathlib.Path(path).name}\n\n{ex}')
            return None
        return self.compare_with(other, pathlib.Path(path).name)

    def shape_panel(self):
        """Le contenu du panneau « Dessins semblables » (`ui.shape_search`), fait une seule fois, la première fois
        qu'il paraît ou qu'on le demande ; il défile en hauteur dans sa colonne."""
        from shiboken6 import isValid
        p = getattr(self, '_shape_panel', None)
        if p is None or not isValid(p):
            from ..fit import VScroll
            from ..shape_search import ShapeSearchPanel
            p = self._shape_panel = ShapeSearchPanel(self, docked=self.dock_shapes)
            self.dock_shapes.setWidget(VScroll(p))
        return p

    def shape_search_dialog(self, page: str = 'recherche', exec_dialog: bool = True):
        """Dessins semblables et dossiers indexés (demandes du 27/11 et du 28/11) : le panneau de colonne
        (`shape_panel`), à l'onglet `page` ('recherche', 'ressemblance', 'index'), montré et mis devant — la première
        fois en onglet dans la colonne de droite, ensuite à la place qu'on lui a donnée ; seulement rendu si
        `exec_dialog` est faux. Masqué jusque-là, il relit ses réglages (une autre fenêtre a pu les changer). Rend son
        contenu."""
        d = self.dock_shapes
        p = self.shape_panel()
        if d.isHidden():
            p.reload()
        p.show_page(page)
        if exec_dialog:
            cols = getattr(self, 'columns', None)
            if cols is not None and not d.isFloating() \
                    and not self.settings.value('panneaux_colonnes/place/formes', ''):
                cols.move(d, cols.side(d) or 'droite')   # la première fois : en onglet dans sa colonne, retenu
            else:
                d.setVisible(True)
                d.raise_()
        return p

    def compare_with(self, other, name: str = ''):
        """Comparaison du dessin affiché avec le document `other`, montrée en
        couleurs sur le canevas ; la première zone est montrée."""
        from ...core import compare as CM
        res = CM.compare(self.canvas.doc, other, name)
        res.doc = self.canvas.doc
        self.canvas.compare = res
        self.canvas._cmp_q = {}
        for k in ('compare_next', 'compare_prev', 'compare_close'):
            self.A[k].setEnabled(bool(res.regions) or k == 'compare_close')
        if res.regions:
            self.compare_step(1)
        else:
            self.canvas.update()
        msg = tr('Comparaison avec {0} : {1} ajouté(s) (vert), {2} enlevé(s) (rouge), {3} modifié(s) (orange), '
                 '{4} identique(s)').format(name, len(res.added), len(res.removed), len(res.changed), res.common)
        if not res.differences():
            msg = tr('Comparaison avec {0} : aucune différence ({1} objet(s))').format(name, res.common)
        self.statusBar().showMessage(msg, 15000)
        return res

    def compare_step(self, d: int):
        """Zone de différences suivante (1) ou précédente (-1) : cadrée."""
        res = self.canvas.compare
        if res is None or res.doc is not self.canvas.doc:
            return None
        box = res.step(d)
        if box is None:
            return None
        x0, y0, x1, y1 = box
        pad = max(0.25 * max(x1 - x0, y1 - y0), 2.0)
        self.canvas.fit((x0 - pad, y0 - pad, x1 + pad, y1 + pad))
        self.statusBar().showMessage(tr('Différences : zone {0} sur {1}').format(res.at + 1, len(res.regions)), 6000)
        return box

    def compare_close(self) -> bool:
        if self.canvas.compare is None:
            return False
        self.canvas.compare = None
        self.canvas._cmp_q = {}
        for k in ('compare_next', 'compare_prev', 'compare_close'):
            self.A[k].setEnabled(False)
        self.canvas.update()
        return True

    ISOLATED = 'isole'

    def isolate(self) -> int:
        """Isoler : les objets visibles hors sélection sont masqués et marqués
        (Fin d'isolement les réaffiche, sans toucher aux objets masqués avant)."""
        sel = {id(it) for it in self.canvas.selection}
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez les objets à isoler.'), 5000)
            return 0
        others = [it for L in self.canvas.doc.layers for it in L.items if it.visible and id(it) not in sel]
        if not others:
            return 0
        self.push_undo()
        for it in others:
            it.visible = False
            it.extra[self.ISOLATED] = True
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} objet(s) masqué(s) le temps de l\'isolement').format(len(others)), 5000)
        return len(others)

    def unisolate(self) -> int:
        items = [it for L in self.canvas.doc.layers for it in L.items if it.extra.get(self.ISOLATED)]
        if not items:
            return 0
        self.push_undo()
        for it in items:
            it.visible = True
            it.extra.pop(self.ISOLATED, None)
        self.canvas.invalidate()
        self._on_doc_changed()
        return len(items)

    def show_all(self) -> None:
        items = [it for L in self.canvas.doc.layers for it in L.items if not it.visible]
        if not items:
            return
        self.push_undo()
        self._set_flag(items, 'visible', True)
        self.canvas.select(items)
        self.canvas.invalidate()
        self._on_doc_changed()
