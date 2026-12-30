"""Fenêtre principale : TypeArt et reliefs, galbe, sculpture.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ReliefMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import functools

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.document import Shape, Text
from ...core.progress import Cancelled
from .. import words
from ..canvas import _leaves
from ...i18n import tr


def _stops(command):
    """Une commande dont un calcul suivi peut être annulé : elle rend alors None, le dessin n'a pas changé."""
    @functools.wraps(command)
    def run_it(self, *args, **kw):
        try:
            return command(self, *args, **kw)
        except Cancelled:
            return None
    return run_it


class ReliefMixin:
    """Méthodes de la fenêtre principale : TypeArt et reliefs, galbe, sculpture."""

    @_stops
    def galbe_dialog(self, spec=None):
        """Galbe (TypeArt) : relief bombé des formes fermées sélectionnées
        (trous compris), posé en image de hauteurs (blanc au plus haut) à
        usiner en Relief avec la profondeur du galbe ; rend l'image."""
        from dataclasses import asdict
        from ...cam import strategies as S
        from ...core import galbe as GB
        from ...core.document import Image
        from ..dialogs import ParamsDialog
        sel = list(_leaves(self.canvas.selection))
        onto = next((it for it in sel if isinstance(it, Image) and 'galbe' in it.extra), None)
        items = [it for it in sel if not isinstance(it, Image)]
        # galbe asymétrique (TypeEdit : Ctrl + Galbe) : une courbe ouverte choisie avec
        # les formes fermées sert de profil (abscisse : distance au bord, ordonnée : hauteur)
        profile_pts = None
        for it in list(items):
            g = S.item_geometry(it)
            if g is not None and g.contours and not any(c.closed for c in g.contours):
                profile_pts = [q for c in g.contours for q in c.flatten(0.01)]
                items.remove(it)
                break
        if not items:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées.'), 4000)
            return None
        if spec is None:
            last = self.settings.value('galbe/dernier', None)
            spec = GB.GalbeSpec.from_dict(last) if isinstance(last, dict) else GB.GalbeSpec()
            labels = {
                'z_max': words.label(tr('Z maximal (mm)')), 'z_min': words.label(tr('Z minimal (mm)')), 'distance': words.label(tr('Distance maximale (mm)')),
                'start_angle': tr('Angle de départ (°, 90 : vertical)'),
                'end_angle': tr('Angle d\'arrivée (°, 0 : sommet plat)'),
                'resolution': tr('Pas de la carte (mm)'), 'margin': tr('Fond autour (mm)'),
                'compression': tr('Compression')}
            if profile_pts:                              # profil dessiné : il donne la montée
                for k in ('distance', 'start_angle', 'end_angle', 'z_max'):
                    labels.pop(k)
            if onto is not None:                         # un galbe existant est choisi : il se combine
                labels.update(mode=tr('Combinaison avec le galbe existant'),
                              limit=tr('Seulement sur le galbe existant'))
            spec.profile_pts = None
            dlg = ParamsDialog(self, tr('Galbe'), spec, labels,
                               choices={'mode': [(k, tr(v)) for k, v in GB.MODES],
                                        'compression': [(k, tr(v)) for k, v in GB.COMPRESSIONS]})
            if not dlg.exec():
                return None
            spec = dlg.result_params()
            self.settings.setValue('galbe/dernier', {k: v for k, v in asdict(spec).items() if k != 'profile_pts'})
        if profile_pts:
            spec.profile_pts = profile_pts
        reg = self._region_followed(items, tr('Galbe'))
        from ..progress import run
        try:
            img = run(self, tr('Galbe'), GB.build_image, reg, spec, self.canvas.current_tool_index, onto)
        except Cancelled:
            return None
        if img is None:
            self.statusBar().showMessage(tr('Galbe : aucun contour fermé dans la sélection.'), 5000)
            return None
        if onto is not None:
            self._replace_item(onto, img, tr('Galbe'))
        else:
            self._add_items([img])
        self.statusBar().showMessage(tr('Galbe posé : à usiner en Relief, profondeur {0} mm').format(
            f'{img.extra["galbe"]["relief_depth"]:g}'), 8000)
        return img

    # --- TypeArt : dôme, extrudé, révolution, facette ---------------------------------------------
    def typeart_mode(self) -> tuple[str, bool]:
        """Mode de combinaison des reliefs (TypeArt) et « limiter »."""
        from ...core.galbe import MODES
        m = str(self.settings.value('typeart/mode', 'ajouter') or 'ajouter')
        return (m if m in dict(MODES) else 'ajouter'), self.settings.value('typeart/limiter', False) in (True, 'true')

    @_stops
    def relief_merge(self):
        """Combiner des reliefs (TypeEdit) : le premier choisi reçoit les
        autres selon le mode de combinaison ; ils sont remplacés par le résultat."""
        from ...core import relief_ops as R
        from ...core.document import Image
        sel = [it for it in _leaves(self.canvas.selection) if isinstance(it, Image) and 'galbe' in it.extra]
        if len(sel) < 2:
            self.statusBar().showMessage(tr('Sélectionnez au moins deux reliefs (le courant d\'abord).'), 6000)
            return None
        mode, limit = self.typeart_mode()
        from ..progress import run
        img = run(self, tr('Combiner'), R.merge_reliefs, sel, mode, limit)
        if img is None:
            self.statusBar().showMessage(tr('Relief illisible (tourné ou étiré ?).'), 6000)
            return None
        from ...core.combine import traced
        self.push_undo()
        ids = {id(s) for s in sel}
        low = next((it for L in self.canvas.doc.layers for it in L.items if id(it) in ids), sel[0])
        self._replace_in_layers(sel, {id(low): [img]}, {img.id: traced(sel)})
        self.canvas.invalidate()
        self.canvas.select([img])
        self._on_doc_changed()
        return img

    def relief_wrap(self, params: dict | None = None):
        """Enroule le second relief choisi sur le premier ; le résultat remplace le premier."""
        from ...core import galbe as GB, relief_wrap as RW
        from ...core.document import Image
        title = tr('Enrouler sur un relief')
        onto, markers, _others = self._typeart_selection()
        sel = [it for it in _leaves(self.canvas.selection) if isinstance(it, Image) and 'galbe' in it.extra]
        if len(sel) != 2 or onto is None:
            self.statusBar().showMessage(tr('Sélectionnez deux reliefs : le support, puis celui à enrouler.'), 6000)
            return None
        base, motif = sel
        got = GB.decode(base)
        if got is None or GB.decode(motif) is None:
            self.statusBar().showMessage(tr('Ces reliefs ne se relisent pas : ils doivent être posés droits.'), 6000)
            return None
        v = self._ask('relief_wrap', title,
                      [('kind', str, 'parallele', tr('Enroulement')), ('anchor', str, 'centre', tr('Point de départ')),
                       ('mode', str, 'ajouter', tr('Résultat')), ('copies_x', bool, False, tr('Répéter en X, dans le galbe du support')),
                       ('copies_y', bool, False, tr('Répéter en Y, dans le galbe du support')),
                       ('keep', bool, False, tr('Garder le relief d’origine')),
                       ('resolution', float, round(got[3], 4), tr('Pas du résultat (mm)'))],
                      choices={'kind': [(k, tr(t)) for k, t in RW.KINDS], 'anchor': [(k, tr(t)) for k, t in RW.ANCHORS],
                               'mode': [(k, tr(t)) for k, t in RW.MODES]}, params=params)
        if v is None:
            return None
        keep = bool(v.get('keep'))
        spec = RW.WrapSpec(**{k: v[k] for k in ('kind', 'anchor', 'mode', 'copies_x', 'copies_y', 'resolution')})
        from ..progress import run
        try:
            img = run(self, title, RW.wrap, base, motif, spec, markers)
        except Cancelled:
            return None
        except ValueError:
            self.statusBar().showMessage(tr('Sélectionnez aussi deux marqueurs : celui du support, puis celui du relief à enrouler.'), 6000)
            return None
        if img is None:
            return None
        from ...core.combine import traced
        self.push_undo(title)
        old = [base] if keep else [base, motif]
        self._replace_in_layers(old, {id(base): [img]}, {img.id: traced(old)})
        self.canvas.invalidate()
        self.canvas.select([img])
        self._on_doc_changed()
        return img

    @_stops
    def relief_place(self, mode: str | None = None):
        """Poser (TypeArt) : le second relief choisi posé sur le premier ;
        les deux remplacés par le résultat."""
        from ...core import relief_ops as R
        from ...core.document import Image
        sel = [it for it in _leaves(self.canvas.selection) if isinstance(it, Image) and 'galbe' in it.extra]
        if len(sel) != 2:
            self.statusBar().showMessage(tr('Sélectionnez deux reliefs : le dessous, puis celui à poser.'), 6000)
            return None
        if mode is None:
            from PySide6.QtWidgets import QInputDialog
            labels = [tr(v) for _k, v in R.PLACE_MODES]
            last = str(self.settings.value('relief/poser', 'base_zmax'))
            cur = next((i for i, (k, _v) in enumerate(R.PLACE_MODES) if k == last), 1)
            text, ok = QInputDialog.getItem(self, tr('Poser'), tr('Poser le relief'), labels, cur, False)
            if not ok:
                return None
            mode = R.PLACE_MODES[labels.index(text)][0]
            self.settings.setValue('relief/poser', mode)
        from ..progress import run
        img = run(self, tr('Poser'), R.place, sel[0], sel[1], mode)
        if img is None:
            self.statusBar().showMessage(tr('Relief illisible ou vide.'), 6000)
            return None
        from ...core.combine import traced
        self.push_undo()
        self._replace_in_layers(sel, {id(sel[0]): [img]}, {img.id: traced(sel)})
        self.canvas.invalidate()
        self.canvas.select([img])
        self._on_doc_changed()
        return img

    def set_typeart_mode(self, mode: str) -> None:
        self.settings.setValue('typeart/mode', mode)
        self._check_quietly(f'typeart_mode_{mode}', True)

    def set_typeart_limit(self, on: bool) -> None:
        self.settings.setValue('typeart/limiter', bool(on))
        self._check_quietly('typeart_mode_limit', bool(on))

    def _typeart_sync(self) -> None:
        mode, lim = self.typeart_mode()
        self._check_quietly(f'typeart_mode_{mode}', True)
        self._check_quietly('typeart_mode_limit', lim)

    def _typeart_selection(self):
        """(relief existant choisi ou None, marqueurs (x, y) dans l'ordre de
        sélection, autres objets)."""
        from ...core import forms as F
        from ...core.document import Image
        sel = list(_leaves(self.canvas.selection))
        onto = next((it for it in sel if isinstance(it, Image) and 'galbe' in it.extra), None)
        markers, others = [], []
        for it in sel:
            if isinstance(it, Image):
                continue
            sp = F.spec_of(it) if isinstance(it, Shape) else None
            if sp is not None and getattr(sp, 'kind', '') == 'marker':
                markers.append((sp.cx, sp.cy))
            else:
                others.append(it)
        return onto, markers, others

    def _typeart_params(self, key: str, title: str, spec, labels: dict, choices=None, onto=None, keep=()):
        """Fenêtre des paramètres (derniers gardés) ; mode de combinaison
        repris de la barre TypeArt."""
        from dataclasses import asdict, fields
        from ..dialogs import ParamsDialog
        last = self.settings.value(f'typeart/{key}', None)
        if isinstance(last, dict):
            names = {f.name for f in fields(spec)} - set(keep)       # `keep` : valeurs imposées par la commande
            spec = type(spec)(**dict(asdict(spec), **{k: v for k, v in last.items() if k in names}))
        spec.mode, spec.limit = self.typeart_mode()
        labels = dict(labels, resolution=tr('Pas de la carte (mm)'), margin=tr('Fond autour (mm)'))
        if onto is not None:
            from ...core.galbe import MODES
            labels.update(mode=tr('Combinaison avec le relief existant'), limit=tr('Seulement sur le relief existant'))
            choices = dict(choices or {}, mode=[(k, tr(v)) for k, v in MODES])
        dlg = ParamsDialog(self, title, spec, labels, choices=choices)
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        self.settings.setValue(f'typeart/{key}', asdict(spec))
        return spec

    def _typeart_build(self, label: str, fn, *args):
        """Le relief `fn(*args)`, calcul suivi (avancement, Annuler) ; None : annulé, ou rien à poser."""
        from ..progress import run
        try:
            return run(self, label, fn, *args)
        except Cancelled:
            return None

    def _typeart_put(self, img, onto, label: str):
        if img is None:
            return None
        if onto is not None:
            self._replace_item(onto, img, label)
        else:
            self._add_items([img])
        self.statusBar().showMessage(tr('{0} posé : à usiner en Relief, profondeur {1} mm').format(
            label, f'{img.extra["galbe"]["relief_depth"]:g}'), 8000)
        return img

    def typeart_dome(self, spec=None):
        """Dôme (TypeArt ▸ galbe sur marqueur) : sur chaque marqueur choisi
        (sans marqueur : au centre de chaque objet choisi)."""
        from ...core import typeart as TA
        onto, markers, others = self._typeart_selection()
        centers = markers or [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for it in others if (b := it.bbox())]
        if not centers:
            self.statusBar().showMessage(tr('Sélectionnez un ou plusieurs marqueurs.'), 5000)
            return None
        if spec is None:
            spec = self._typeart_params('dome', tr('Dôme'), TA.DomeSpec(),
                                        {'shape': tr('Forme de la courbe'), 'diameter': tr('Diamètre (mm)'),
                                         'height': tr('Hauteur (mm)')},
                                        choices={'shape': [(k, tr(v)) for k, v in TA.DOME_SHAPES]}, onto=onto)
            if spec is None:
                return None
        img = self._typeart_build(tr('Dôme'), TA.dome, centers, spec, self.canvas.current_tool_index, onto)
        return self._typeart_put(img, onto, tr('Dôme'))

    def relief_primitive(self, spec=None, kind: str | None = None):
        """Primitive en relief (TypeEdit : surfaces Sphère, Cône, Tore…) :
        sur chaque marqueur choisi, sinon au centre de chaque objet choisi,
        sinon au centre du relief choisi, sinon au centre de la plaque.
        `kind` : solide imposé (commandes Sphère, Cône… du ruban)."""
        from ...core import primitives3d as P3
        onto, markers, others = self._typeart_selection()
        centers = markers or [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for it in others if (b := it.bbox())]
        if not centers and onto is not None:
            b = onto.bbox()
            centers = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)]
        if not centers and self.canvas.doc.plate is not None:
            pl = self.canvas.doc.plate
            centers = [(pl.width / 2, pl.height / 2)]
        if spec is None:
            spec = self._typeart_params('primitive', tr('Primitive 3D'),
                                        P3.PrimitiveSpec(kind=kind) if kind else P3.PrimitiveSpec(),
                                        {'kind': tr('Solide'), 'size_x': tr('Largeur X (mm ; sphère : diamètre)'),
                                         'size_y': tr('Largeur Y (mm)'),
                                         'height': tr('Hauteur (mm, 0 : solide rond)'),
                                         'radius2': tr('Cône : rayon du dessus ; tore : rayon du tube (mm)'),
                                         'axis': tr('Cylindre couché : axe')},
                                        choices={'kind': [(k, tr(v)) for k, v in P3.KINDS],
                                                 'axis': [('x', 'X'), ('y', 'Y')]}, onto=onto,
                                        keep=('kind',) if kind else ())
            if spec is None:
                return None
        label = tr(dict(P3.KINDS).get(spec.kind, 'Primitive 3D'))
        img = self._typeart_build(label, P3.primitive_relief, spec, centers, self.canvas.current_tool_index, onto)
        return self._typeart_put(img, onto, label)

    def relief_revolution(self, spec=None):
        """Dôme par profil : le premier trait ouvert choisi est le profil,
        tourné autour d'un axe vertical au marqueur choisi ou à son point le
        plus à gauche."""
        from ...cam import strategies as S
        from ...core import primitives3d as P3
        onto, markers, others = self._typeart_selection()
        pts = None
        for it in others:
            g = S.item_geometry(it)
            for line, closed in (S.polylines([g], 0.01) if g else []):
                if not closed and len(line) >= 2:
                    pts = [tuple(q[:2]) for q in line]
                    break
            if pts:
                break
        if pts is None:
            self.statusBar().showMessage(tr('Sélectionnez un profil (trait ouvert).'), 5000)
            return None
        center = markers[0] if markers else (min(q[0] for q in pts), min(q[1] for q in pts))
        if spec is None:
            spec = self._typeart_params('revolution', tr('Dôme par profil'), P3.RevolutionSpec(),
                                        {'start_angle': tr('Angle de départ (°)'),
                                         'end_angle': tr('Angle d\'arrivée (°, 360 : révolution complète)'),
                                         'height': tr('Hauteur ramenée à (mm, 0 : celle du profil)')}, onto=onto)
            if spec is None:
                return None
        img = self._typeart_build(tr('Dôme par profil'), P3.revolution_relief, pts, spec, center,
                                  self.canvas.current_tool_index, onto)
        return self._typeart_put(img, onto, tr('Dôme par profil'))

    @_stops
    def relief_bilinear(self, spec=None):
        """Surface bilinéaire (TypeEdit) : sur les formes fermées choisies
        (leur encombrement, leur intérieur), sinon le relief choisi, sinon
        la plaque."""
        from ...core import primitives3d as P3
        onto, _markers, others = self._typeart_selection()
        reg = self._region_followed(others, tr('Relief'))
        if reg is not None:
            bounds = reg.bounds
        elif onto is not None:
            bounds = onto.bbox()
        elif self.canvas.doc.plate is not None:
            pl = self.canvas.doc.plate
            bounds = (0.0, 0.0, pl.width, pl.height)
        else:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées ou un relief.'), 5000)
            return None
        if spec is None:
            spec = self._typeart_params('bilinear', tr('Surface bilinéaire'), P3.BilinearSpec(),
                                        {'z_bl': tr('Z coin bas-gauche (mm)'), 'z_br': tr('Z coin bas-droit (mm)'),
                                         'z_tl': tr('Z coin haut-gauche (mm)'), 'z_tr': tr('Z coin haut-droit (mm)')},
                                        onto=onto)
            if spec is None:
                return None
        img = self._typeart_build(tr('Surface bilinéaire'), P3.bilinear_relief, spec, bounds,
                                  self.canvas.current_tool_index, onto, reg)
        return self._typeart_put(img, onto, tr('Surface bilinéaire'))

    def _typeart_region(self, items):
        from ...cam import strategies as S
        reg = S.region([g for it in items if (g := S.item_geometry(it))], 0.01)
        return reg if reg is not None and not reg.is_empty else None

    def _region_followed(self, items, title: str):
        """`_typeart_region`, calcul suivi quand il y a beaucoup de formes ou de segments ; lève `Cancelled`."""
        from ...cam import strategies as S
        cs = [c for it in items if (g := S.item_geometry(it)) for c in g.contours]
        if len(cs) < 100 and sum(len(c.segments) for c in cs) < 5_000:
            return self._typeart_region(items)
        from ..progress import run
        return run(self, title, self._typeart_region, items)

    @_stops
    def relief_prism(self, spec=None):
        """Mode prismatique : le dernier objet ouvert choisi est le profil, les autres les objets à mettre en relief."""
        from ...cam import strategies as S
        from ...core import typeart as TA
        title = tr('Mode prismatique')
        from ...core.text import outline_for
        onto, _markers, others = self._typeart_selection()
        for it in others:
            if isinstance(it, Text) and it.outline is None:   # un texte pas encore affiché
                it.outline = outline_for(it)
        profile = None
        for it in reversed(others):
            p = S.item_geometry(it)
            if p is not None and len(p.contours) == 1 and not p.contours[0].closed:
                profile = it
                break
        reg = self._region_followed([it for it in others if it is not profile], title)
        if profile is None or reg is None:
            self.statusBar().showMessage(tr('Sélectionnez le texte ou l’objet, puis le profil (une courbe ouverte).'), 6000)
            return None
        points = S.item_geometry(profile).contours[0].flatten(0.01)
        if spec is None:
            spec = self._typeart_params('prism', title, TA.PrismSpec(), {}, onto=onto)
            if spec is None:
                return None
        try:
            img = self._typeart_build(title, TA.prism, reg, points, spec, self.canvas.current_tool_index, onto)
        except ValueError:
            self.statusBar().showMessage(tr('Ce profil n’a pas de largeur.'), 6000)
            return None
        return self._typeart_put(img, onto, title)

    @_stops
    def typeart_extrude(self, spec=None):
        """TypeArt extrudé : l'intérieur des formes fermées décalé en Z."""
        from ...core import typeart as TA
        onto, _markers, others = self._typeart_selection()
        reg = self._region_followed(others, tr('Relief'))
        if reg is None:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées.'), 5000)
            return None
        if spec is None:
            spec = self._typeart_params('extrude', tr('Relief extrudé'), TA.ExtrudeSpec(),
                                        {'z': tr('Décalage en Z (mm)')}, onto=onto)
            if spec is None:
                return None
        img = self._typeart_build(tr('Relief extrudé'), TA.extrude, reg, spec, self.canvas.current_tool_index, onto)
        return self._typeart_put(img, onto, tr('Relief extrudé'))

    def typeart_revolution(self, spec=None):
        """TypeArt de révolution : la courbe choisie tournée autour de l'axe
        (deux marqueurs, ou une droite seule choisie avec elle)."""
        from ...cam import strategies as S
        from ...core import typeart as TA
        from ...core.geom import Line
        onto, markers, others = self._typeart_selection()
        axis = tuple(markers[:2]) if len(markers) >= 2 else None
        curves = []
        for it in others:
            p = S.item_geometry(it)
            for c in (p.contours if p is not None else []):
                if axis is None and len(c.segments) == 1 and isinstance(c.segments[0], Line) and not c.closed:
                    axis = (c.segments[0].p0, c.segments[0].p1)
                else:
                    curves.append(c)
        if axis is None or not curves:
            self.statusBar().showMessage(tr('Sélectionnez la courbe et l\'axe (deux marqueurs ou une droite).'),
                                         6000)
            return None
        if spec is None:
            spec = self._typeart_params('revolution', tr('Relief de révolution'), TA.RevolutionSpec(), {},
                                        onto=onto)
            if spec is None:
                return None
        pts = [q for c in curves for q in c.flatten(0.01)]
        try:
            img = self._typeart_build(tr('Relief de révolution'), TA.revolution, pts, axis[0], axis[1], spec,
                                      self.canvas.current_tool_index, onto)
        except ValueError as ex:
            self.statusBar().showMessage(str(ex), 6000)
            return None
        return self._typeart_put(img, onto, tr('Relief de révolution'))

    @_stops
    def typeart_plane(self, spec=None):
        """Facette : plan incliné par trois marqueurs, dans les formes fermées."""
        from ...core import typeart as TA
        onto, markers, others = self._typeart_selection()
        reg = self._region_followed(others, tr('Relief'))
        if reg is None or len(markers) < 3:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées et trois marqueurs.'), 6000)
            return None
        if spec is None:
            spec = self._typeart_params('plane', tr('Facette'), TA.PlaneSpec(),
                                        {'z1': tr('Z du 1er marqueur (mm)'), 'z2': tr('Z du 2e marqueur (mm)'),
                                         'z3': tr('Z du 3e marqueur (mm)')}, onto=onto)
            if spec is None:
                return None
        try:
            img = self._typeart_build(tr('Facette'), TA.plane, reg, markers[:3], spec,
                                      self.canvas.current_tool_index, onto)
        except ValueError as ex:
            self.statusBar().showMessage(str(ex), 6000)
            return None
        return self._typeart_put(img, onto, tr('Facette'))

    def typeart_sweep(self, spec=None, kind: str | None = None):
        """Balayage (TypeArt) : le chemin choisi d'abord, le profil ensuite."""
        from ...cam import strategies as S
        from ...core import sweep as SW
        onto, _markers, others = self._typeart_selection()
        curves = [c for it in others if (p := S.item_geometry(it)) is not None for c in p.contours]
        if len(curves) < 2:
            self.statusBar().showMessage(tr('Sélectionnez le chemin, puis le profil.'), 6000)
            return None
        path, prof = curves[0], curves[1]
        if spec is None:
            base = SW.SweepSpec(kind=kind or 'simple')
            spec = self._typeart_params('balayage', tr('Balayage'), base,
                                        {'kind': tr('Type de balayage'), 'corners': tr('Coins'),
                                         'side': tr('Côté (balayage simple)'),
                                         'scale_z': tr('Hauteur du profil × (compression)'),
                                         'proportional': tr('Entre deux chemins : hauteur proportionnelle à l\'écart')},
                                        choices={'kind': [(k, tr(v)) for k, v in SW.KINDS],
                                                 'corners': [(k, tr(v)) for k, v in SW.CORNERS],
                                                 'side': [(k, tr(v)) for k, v in SW.SIDES]}, onto=onto,
                                        keep=('kind',) if kind else ())
            if spec is None:
                return None
        elif kind:
            spec.kind = kind
        if spec.kind == 'simple' and not path.closed:
            self.statusBar().showMessage(tr('Le balayage simple demande un chemin fermé (sinon : tube).'), 6000)
            return None
        if spec.kind == 'deux_chemins' and len(curves) < 3:
            self.statusBar().showMessage(tr('Sélectionnez le premier chemin, le second, puis le profil '
                                            '(et un profil d\'arrivée pour un morphing).'), 6000)
            return None
        from ..progress import run
        try:
            if spec.kind == 'deux_chemins':
                rail_b, prof = curves[1], curves[2]
                prof2 = curves[3].flatten(0.01) if len(curves) > 3 else None
                img = run(self, tr('Balayage'), SW.sweep_two, path.flatten(0.01), rail_b.flatten(0.01),
                          path.closed and rail_b.closed, prof.flatten(0.01), spec, self.canvas.current_tool_index,
                          onto, prof2)
            else:
                img = run(self, tr('Balayage'), SW.sweep, path.flatten(0.01), path.closed, prof.flatten(0.01), spec,
                          self.canvas.current_tool_index, onto)
        except Cancelled:
            return None
        except ValueError as ex:
            self.statusBar().showMessage(str(ex), 6000)
            return None
        return self._typeart_put(img, onto, tr('Balayage'))

    @_stops
    def relief_op(self, key: str, params=None):
        """Retouche du relief choisi (TypeArt) ; dans les formes fermées
        sélectionnées avec lui, sinon partout. `params` : réglages donnés
        d'avance (essais). Rend la nouvelle image (la matrice pour
        Matrice/Poinçon)."""
        from ..progress import run
        from dataclasses import asdict, field, make_dataclass
        from ...core import galbe as GB, relief_ops as R
        onto, _markers, others = self._typeart_selection()
        if onto is None:
            self.statusBar().showMessage(tr('Sélectionnez un relief (et, au besoin, la zone à retoucher).'), 6000)
            return None
        got = GB.decode(onto)
        if got is None:
            self.statusBar().showMessage(tr('Relief illisible (tourné ou étiré ?).'), 6000)
            return None
        H = got[0]
        fields_ = {
            'relief_z_align': [('ref', str, 'bas', tr('Point de référence')), ('target', float, 0.0,
                                tr('Déplacer vers Z (mm)')), ('value', float, 0.0, tr('Cote de référence (mm)'))],
            'relief_dynamic': [('z_max', float, round(float(H.max()), 3), words.label(tr('Z maximal (mm)'))),
                               ('gamma', float, 1.0, tr('Courbure (1 : linéaire)'))],
            'relief_volume': [('z_min', float, 0.0, words.label(tr('Z minimal (mm)'))),
                              ('z_max', float, round(float(H.max()), 3), words.label(tr('Z maximal (mm)')))],
            'relief_slice': [('z_low', float, 0.0, tr('Cote basse (mm)')),
                             ('z_high', float, round(float(H.max()), 3), tr('Cote haute (mm)')),
                             ('rebase', bool, True, tr('Poser la tranche sur le fond'))],
            'relief_raise': [('radius', float, 1.0, tr('Taille des détails (mm)')),
                             ('amount', float, 1.0, tr('Force'))],
            'relief_basrelief': [('depth', float, 1.0, tr('Profondeur (mm)')),
                                 ('detail_radius', float, 2.0, tr('Taille des détails (mm)')),
                                 ('detail_share', float, 0.3, tr('Part des détails (0 à 1)'))],
            'relief_punch': [('kind', str, 'les_deux', tr('Créer')), ('offset', float, 0.0, tr('Jeu (mm)'))],
            'relief_facets': [('distance', float, 1.0, tr('Largeur de la pente (mm)'))],
            'relief_border': [('width', float, 2.0, tr('Largeur de la bordure (mm)')),
                              ('mode', str, 'continuite', tr('Bordure')), ('z', float, 0.0, tr('Z de la bordure (mm)'))],
            'relief_tool': [('tool', str, '', tr('Outil')), ('dilation_only', bool, True,
                                                             tr('Dilatation uniquement (profil de l\'outil)'))],
        }.get(key, [])
        choices = {'ref': [(k, tr(v)) for k, v in R.REFERENCES], 'kind': [(k, tr(v)) for k, v in R.PUNCH_KINDS],
                   'mode': [(k, tr(v)) for k, v in R.BORDER_MODES]}
        if key == 'relief_border' and self._typeart_region(others) is None:
            self.statusBar().showMessage(tr('Sélectionnez le relief et le contour fermé à border.'), 6000)
            return None
        tools = []
        if key == 'relief_tool':
            from ...cam import toollib, toolprefs
            from ...cam.model import CamTool
            tools = toolprefs.ordered(toollib.library(), 'relief', toolprefs.load(self.settings)) or [CamTool(name='V 30°', kind='conique', diameter=6.0, angle=30.0, tip=0.2),
                                          CamTool(name='Boule 1', kind='boule', diameter=1.0)]
            choices['tool'] = [(t.name, t.name) for t in tools]
            fields_[0] = ('tool', str, tools[0].name, tr('Outil'))
        if params is None and fields_:
            from ..dialogs import ParamsDialog
            P = make_dataclass('P', [(n, t, field(default=d)) for n, t, d, _l in fields_])
            last = self.settings.value(f'relief/{key}', None)
            p = P(**{k: v for k, v in last.items() if k in P.__dataclass_fields__}) if isinstance(last, dict) else P()
            dlg = ParamsDialog(self, tr(self.A[key].text()), p, {n: lab for n, _t, _d, lab in fields_},
                               choices={k: v for k, v in choices.items() if k in P.__dataclass_fields__})
            if not dlg.exec():
                return None
            params = asdict(dlg.result_params())
            self.settings.setValue(f'relief/{key}', params)
        params = dict(params or {})
        label = {'relief_facets': tr('Facettes au bord'), 'relief_border': tr('Bordure'),
                 'relief_tool': tr('Adapter à un outil'), 'relief_punch': tr('Matrice/Poinçon')}.get(key)
        img = run(self, label or tr(self.A[key].text()), self._relief_op_image, key, params, onto, got,
                  self._region_followed(others, label or tr(self.A[key].text())), tools)
        if key == 'relief_punch':
            return self._relief_punch(onto, img, params.get('kind', 'les_deux'))
        if img is None or not self._replace_item(onto, img, tr(self.A[key].text()) if key == 'relief_tool' else
                                                 label or tr(self.A[key].text())):
            return None
        return img

    @staticmethod
    def _relief_op_image(key: str, params: dict, onto, got, reg, tools):
        """La retouche `key` du relief `onto` (décodé : `got`), dans la région `reg` ou partout ; la matrice pour
        Matrice/Poinçon. Calcul seul : rien de la fenêtre ni du dessin n'y change."""
        import numpy as np
        from ...core import galbe as GB, relief_ops as R
        H, x0, y1, res = got
        if key == 'relief_z_align':
            new = R.z_align(H, params.get('ref', 'bas'), float(params.get('target', 0)), float(params.get('value', 0)))
        elif key == 'relief_dynamic':
            new = R.dynamic(H, float(params['z_max']), float(params.get('gamma', 1.0)))
        elif key == 'relief_volume':
            new = R.to_volume(H, float(params['z_min']), float(params['z_max']))
        elif key == 'relief_invert':
            new = R.invert(H)
        elif key == 'relief_slice':
            new = R.slice_(H, float(params['z_low']), float(params['z_high']), bool(params.get('rebase', True)))
        elif key == 'relief_raise':
            new = R.raise_detail(H, res, float(params.get('radius', 1)), float(params.get('amount', 1)))
        elif key == 'relief_basrelief':
            new = R.bas_relief(H, res, float(params['depth']), float(params.get('detail_radius', 2)),
                               float(params.get('detail_share', 0.3)))
        elif key == 'relief_fill':
            new = R.fill_holes(H)
        elif key == 'relief_seamless':
            new = R.make_seamless(H)
        elif key == 'relief_tool':
            tool = next((t for t in tools if t.name == params.get('tool')), tools[0])
            new = R.adapt_to_tool(H, res, tool, bool(params.get('dilation_only', True)))
        elif key == 'relief_punch':
            return R.punch_die(H, res, float(params.get('offset', 0)))[1]
        elif key == 'relief_facets':
            return R.apply_to_image(onto, R.edge_facets(H, res, max(0.0, float(params.get('distance', 1.0)))))
        elif key == 'relief_border':
            w = max(0.0, float(params.get('width', 2.0)))
            ny, nx = H.shape
            from ...core.pathops import offset_region
            wide = GB._inside(offset_region(reg, w), x0, y1, nx, ny, res)
            new = R.border(H, GB._inside(reg, x0, y1, nx, ny, res), wide,
                           params.get('mode', 'continuite'), float(params.get('z', 0.0)))
            return R.apply_to_image(onto, new)
        else:
            return None
        if reg is not None:                              # seulement dans la zone choisie
            new = np.where(GB._inside(reg, x0, y1, H.shape[1], H.shape[0], res), new, H)
        return R.apply_to_image(onto, new)

    @_stops
    def relief_level(self):
        """Aligner un plan à zéro (TypeArt) : le relief choisi redressé par
        les trois marqueurs choisis avec lui."""
        from ...core import galbe as GB, relief_ops as R
        onto, markers, _others = self._typeart_selection()
        got = GB.decode(onto) if onto is not None else None
        if got is None or len(markers) < 3:
            self.statusBar().showMessage(tr('Sélectionnez le relief et trois marqueurs posés dessus.'), 6000)
            return None
        H, x0, y1, res = got
        try:
            from ..progress import run
            img = run(self, tr('Aligner un plan à zéro'), lambda: R.apply_to_image(
                onto, R.level_plane(H, x0, y1, res, markers)))
        except ValueError as ex:
            self.statusBar().showMessage(str(ex), 6000)
            return None
        if img is None or not self._replace_item(onto, img, tr('Aligner un plan à zéro')):
            return None
        return img

    @_stops
    def relief_slices(self, params: dict | None = None):
        """Tranches (TypeArt) : une forme par cote, contours de ce qui
        dépasse ; rend les formes créées."""
        from ...core import galbe as GB, relief_ops as R
        from ...core.geom import Path
        onto, _markers, _others = self._typeart_selection()
        got = GB.decode(onto) if onto is not None else None
        if got is None:
            self.statusBar().showMessage(tr('Sélectionnez un relief.'), 5000)
            return None
        H, x0, y1, res = got
        if params is None:
            from dataclasses import asdict, field, make_dataclass
            from ..dialogs import ParamsDialog
            P = make_dataclass('P', [('top_down', bool, field(default=True)), ('first', float, field(default=0.01)),
                                     ('step', float, field(default=0.5)), ('count', int, field(default=5))])
            last = self.settings.value('relief/slices', None)
            p = P(**{k: v for k, v in last.items() if k in P.__dataclass_fields__}) if isinstance(last, dict) else P()
            dlg = ParamsDialog(self, tr('Tranches'), p,
                               {'top_down': tr('De haut en bas (sinon de bas en haut)'),
                                'first': tr('Épaisseur de la première tranche (mm)'),
                                'step': tr('Épaisseur des suivantes (mm)'), 'count': tr('Nombre de tranches')})
            if not dlg.exec():
                return None
            params = asdict(dlg.result_params())
            self.settings.setValue('relief/slices', params)
        from ..progress import run
        levels = run(self, tr('Tranches'), R.slices, H, x0, y1, res, float(params.get('first', 0.01)),
                     float(params.get('step', 0.5)), int(params.get('count', 5)), bool(params.get('top_down', True)))
        shapes = [Shape(path=Path(cs), tool=onto.tool, name=tr('Tranche Z {0}').format(f'{z:.3f}'))
                  for z, cs in levels if cs]
        if not shapes:
            self.statusBar().showMessage(tr('Aucune tranche dans le relief.'), 5000)
            return None
        self._add_items(shapes)
        return shapes

    def _relief_zone(self):
        """(relief choisi, hauteurs, x0, y1, pas, masque de la zone) ou None."""
        from ...core import galbe as GB
        onto, _markers, others = self._typeart_selection()
        reg = self._region_followed(others, tr('Relief'))
        if onto is None or reg is None:
            self.statusBar().showMessage(tr('Sélectionnez le relief et les formes fermées de la zone.'), 6000)
            return None
        got = GB.decode(onto)
        if got is None:
            self.statusBar().showMessage(tr('Relief illisible (tourné ou étiré ?).'), 6000)
            return None
        H, x0, y1, res = got
        from ..progress import run
        return onto, H, x0, y1, res, run(self, tr('Relief'), GB._inside, reg, x0, y1, H.shape[1], H.shape[0], res)

    @staticmethod
    def _ctrl_held() -> bool:
        from PySide6.QtWidgets import QApplication
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)

    @_stops
    def relief_keep(self, invert: bool | None = None):
        """Effacer une partie (TypeArt) : le relief gardé dans la zone
        seulement (`invert` / Ctrl : effacé dans la zone)."""
        from ...core import relief_ops as R
        got = self._relief_zone()
        if got is None:
            return None
        onto, H, _x0, _y1, _res, inside = got
        if invert is None:
            invert = self._ctrl_held()
        from ..progress import run
        img = run(self, tr('Effacer une partie'), lambda: R.apply_to_image(onto, R.keep_zone(H, inside, invert)))
        if img is None or not self._replace_item(onto, img, tr('Effacer une partie')):
            return None
        return img

    @_stops
    def relief_extract(self, cut: bool | None = None):
        """Extraire une partie (TypeArt) : un nouveau relief, recadré sur la
        zone ; ôtée de l'original si `cut` (sans Ctrl)."""
        from ...core import galbe as GB, relief_ops as R
        got = self._relief_zone()
        if got is None:
            return None
        onto, H, x0, y1, res, inside = got
        part = R.crop_zone(H, inside)
        if part is None:
            self.statusBar().showMessage(tr('La zone ne touche pas le relief.'), 5000)
            return None
        if cut is None:
            cut = not self._ctrl_held()
        P, r0, c0 = part
        spec = GB.GalbeSpec.from_dict(onto.extra.get('galbe') or {})
        from ..progress import run
        new, rest = run(self, tr('Extraire une partie'), lambda: (
            GB.encode(P, x0 + c0 * res, y1 - r0 * res, res, spec, onto.tool, (onto.name or 'Relief') + ' (extrait)'),
            R.apply_to_image(onto, R.keep_zone(H, inside, invert=True)) if cut else None))
        if cut:
            if rest is None or not self._replace_item(onto, rest, tr('Extraire une partie')):
                return None
        self._add_items([new])
        return new

    def measure_volume(self, show: bool = True) -> dict | None:
        """Mesure de volume (TypeEdit) : reliefs choisis — volume au-dessus de
        Z = 0 et creux en dessous ; sinon matière enlevée par les parcours
        cochés (simulation). Rend {'relief'|'enleve': mm³, …}."""
        import numpy as np
        from ...core import galbe as GB
        from ...core.document import Image
        reliefs = [it for it in _leaves(self.canvas.selection) if isinstance(it, Image) and 'galbe' in it.extra]
        out = None
        if reliefs:
            up = down = 0.0
            for it in reliefs:
                got = GB.decode(it)
                if got is None:
                    continue
                H, _x0, _y1, res = got
                up += float(np.clip(H, 0, None).sum()) * res * res
                down += float(np.clip(-H, 0, None).sum()) * res * res
            out = {'relief': up, 'creux': down}
            msg = tr('Reliefs : {0} mm³ ({1} cm³) au-dessus de Z = 0').format(f'{up:.1f}', f'{up / 1000:.3f}')
            if down > 1e-9:
                msg += tr(', creux : {0} mm³').format(f'{down:.1f}')
        else:
            panel = getattr(self, 'cam_panel', None)
            tps = panel.current_paths(dates=False) if panel is not None else []
            if not tps:
                self.statusBar().showMessage(tr('Sélectionnez un relief, ou calculez des parcours.'), 6000)
                return None
            from ...cam import simulate as SIM
            from ..progress import run
            try:
                sim = run(self, tr('Mesure de volume'), SIM.simulate, tps, panel.setup(),
                          stock=SIM.stock_of(self.canvas.doc, panel.setup(), tps))
            except Cancelled:
                return None
            out = {'enleve': float(sim.removed), 'profondeur': float(-sim.deepest)}
            msg = tr('Matière enlevée : {0} mm³ ({1} cm³), jusqu\'à {2} mm de profondeur').format(
                f'{sim.removed:.1f}', f'{sim.removed / 1000:.3f}', f'{-sim.deepest:.3f}')
        self.statusBar().showMessage(msg, 10000)
        if show:
            QMessageBox.information(self, tr('Mesure de volume'), msg)
        return out

    def relief_model3d(self, path: str | None = None, spec=None):
        """Relief d'un modèle 3D (TypeArt : surface en objet TypeArt) : le
        fichier choisi, vu du côté choisi ; combiné avec le relief choisi."""
        from ...core import mesh_relief as MR
        from ...io import model3d as M3
        onto, _markers, _others = self._typeart_selection()
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr('Relief d\'un modèle 3D'), self._last_dir('modele3d'),
                                                  tr('Modèles 3D (*.stl *.stp *.step *.igs *.iges *.3dxml)'))
            if not path:
                return None
        if spec is None:
            spec = self._typeart_params('modele3d', tr('Relief d\'un modèle 3D'), MR.MeshReliefSpec(),
                                        {'view': tr('Vu de'), 'size': tr('Plus grande dimension (mm, 0 : réelle)'),
                                         'z_max': tr('Hauteur du relief (mm, 0 : réelle)')},
                                        choices={'view': [(k, tr(v)) for k, v in MR.VIEWS]}, onto=onto)
            if spec is None:
                return None
        from ..progress import run
        try:
            mod = run(self, tr('Relief d\'un modèle 3D'), M3.load, path)
            at = (onto.bbox()[0], onto.bbox()[1]) if onto is not None else (0.0, 0.0)
            img = run(self, tr('Relief d\'un modèle 3D'), MR.mesh_relief, mod.triangles, spec,
                      self.canvas.current_tool_index, onto, at)
        except Cancelled:
            return None
        except Exception as ex:                                # noqa: BLE001 — fichier tiers
            self.statusBar().showMessage(tr('Modèle illisible : {0}').format(ex), 8000)
            return None
        return self._typeart_put(img, onto, tr('Relief d\'un modèle 3D'))

    @_stops
    def relief_texture(self, kind: str, spec=None):
        """Textures de relief : 'photo' (l'image choisie en relief), 'fractal',
        'weave' — sur le relief choisi (dans la zone des formes fermées
        choisies avec lui, sinon partout), ou un nouveau relief sur la zone."""
        import numpy as np
        from ...core import galbe as GB, texture3d as T3, typeart as TA
        from ...core.document import Image
        onto, _markers, others = self._typeart_selection()
        sel = list(_leaves(self.canvas.selection))
        photo = next((it for it in sel if isinstance(it, Image) and 'galbe' not in it.extra), None)
        zone = self._region_followed([it for it in others if not isinstance(it, Image)], tr('Texture'))
        if kind == 'photo' and photo is None:
            self.statusBar().showMessage(tr('Sélectionnez une image.'), 5000)
            return None
        if kind != 'photo' and onto is None and zone is None:
            self.statusBar().showMessage(tr('Sélectionnez un relief ou des formes fermées.'), 5000)
            return None
        if spec is None:
            if kind == 'photo':
                spec = self._typeart_params('photo', tr('Relief d\'une image'), T3.PhotoSpec(),
                                            {'z_black': tr('Z du noir (mm)'), 'z_white': tr('Z du blanc (mm)'),
                                             'gamma': tr('Courbe des gris (1 : linéaire)'),
                                             'smooth': tr('Passes de lissage')}, onto=onto)
            elif kind == 'fractal':
                spec = self._typeart_params('fractal', tr('Texturing algorithmique'), T3.FractalSpec(),
                                            {'kind': tr('Type'), 'height': tr('Hauteur (mm)'),
                                             'frequency': tr('Motifs par mm'), 'octaves': tr('Niveaux de détail'),
                                             'gain': tr('Gain d\'un niveau au suivant'),
                                             'seed': tr('Tirage (autre nombre : autre résultat)')},
                                            choices={'kind': [(k, tr(v)) for k, v in T3.FRACTALS]}, onto=onto)
            else:
                spec = self._typeart_params('weave', tr('Tissage'), T3.WeaveSpec(),
                                            {'pitch': tr('Écart entre fils (mm)'), 'width': tr('Largeur d\'un fil (mm)'),
                                             'height': tr('Hauteur (mm)'), 'angle': tr('Angle (°)')}, onto=onto)
            if spec is None:
                return None
        if kind == 'photo':
            from ...cam.advanced import _gray
            bx0, by0, bx1, by1 = photo.bbox()
            gx = max(2, int(round((bx1 - bx0) / max(0.01, spec.resolution))))
            gy = max(2, int(round((by1 - by0) / max(0.01, spec.resolution))))
            G = _gray(photo, gx, gy)
            if G is None:
                self.statusBar().showMessage(tr('Image illisible.'), 5000)
                return None
            for _ in range(max(0, int(spec.smooth))):
                P = np.pad(G, 1, mode='edge')
                G = sum(P[1 + dy:P.shape[0] - 1 + dy, 1 + dx:P.shape[1] - 1 + dx]
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0
            Hs = T3.photo_heights(G, spec)
            bounds = (bx0, by0, bx1, by1)

            def field(X, Y):
                i = np.clip(((X - bx0) / (bx1 - bx0) * gx).astype(int), 0, gx - 1)
                j = np.clip(((by1 - Y) / (by1 - by0) * gy).astype(int), 0, gy - 1)
                inside = (X >= bx0) & (X <= bx1) & (Y >= by0) & (Y <= by1)
                return Hs[j, i], inside
        else:
            bounds = zone.bounds if zone is not None else onto.bbox()
            center = ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)

            def field(X, Y):
                res = abs(X[0, 1] - X[0, 0]) if X.shape[1] > 1 else 1.0
                if zone is not None:
                    inside = GB._inside(zone, X[0, 0] - res / 2, Y[0, 0] + res / 2, X.shape[1], X.shape[0], res)
                else:
                    ob = onto.bbox()
                    inside = (X >= ob[0]) & (X <= ob[2]) & (Y >= ob[1]) & (Y <= ob[3])
                h = T3.fractal(X, Y, spec, center) if kind == 'fractal' else T3.weave(X, Y, spec)
                return h, inside
        label = {'photo': tr('Relief d\'une image'), 'fractal': tr('Texturing algorithmique'), 'weave': tr('Tissage')}[kind]
        from ..progress import run
        try:
            img = run(self, label, TA._apply, bounds, spec, field, self.canvas.current_tool_index, onto, label)
        except Cancelled:
            return None
        return self._typeart_put(img, onto, label)

    @_stops
    def relief_tile(self, gap: float | None = None):
        """Remplissage par texture : le plus petit relief choisi est le motif,
        répété dans les formes fermées choisies, combiné au plus grand relief
        choisi (sinon nouveau relief)."""
        import numpy as np
        from ...core import galbe as GB, texture3d as T3, typeart as TA
        from ...core.document import Image
        reliefs = [it for it in _leaves(self.canvas.selection) if isinstance(it, Image) and 'galbe' in it.extra]
        others = [it for it in _leaves(self.canvas.selection) if not isinstance(it, Image)]
        zone = self._region_followed(others, tr('Texture'))
        if not reliefs or zone is None:
            self.statusBar().showMessage(tr('Sélectionnez le motif (un relief) et la zone (forme fermée).'), 6000)
            return None
        def size(it):
            b = it.bbox()
            return (b[2] - b[0]) * (b[3] - b[1])
        reliefs.sort(key=size)
        motif, onto = reliefs[0], (reliefs[-1] if len(reliefs) > 1 else None)
        got = GB.decode(motif)
        if got is None:
            return None
        T, tx0, ty1, tres = got
        T = T - float(T.min())
        if gap is None:
            gap = float(self.settings.value('relief/texture_ecart', 0.0) or 0.0)
        mode, limit = self.typeart_mode()
        spec = TA.ExtrudeSpec(resolution=tres, margin=0.0, mode=mode, limit=limit)

        def field(X, Y):
            res = abs(X[0, 1] - X[0, 0]) if X.shape[1] > 1 else 1.0
            inside = GB._inside(zone, X[0, 0] - res / 2, Y[0, 0] + res / 2, X.shape[1], X.shape[0], res)
            return T3.tile(X, Y, T, tx0, ty1, tres, gap), inside
        img = self._typeart_build(tr('Texture'), TA._apply, zone.bounds, spec, field, self.canvas.current_tool_index,
                                  onto, tr('Texture'))
        return self._typeart_put(img, onto, tr('Remplissage par texture'))

    @_stops
    def relief_copy(self, kind: str, params: dict | None = None):
        """Multicopie (linéaire, circulaire) ou perlage du relief d'une zone,
        dans le relief choisi ; combinaison : le mode TypeArt en cours."""
        from dataclasses import asdict, field, make_dataclass
        from ...cam import strategies as S
        from ...core import galbe as GB, relief_ops as R
        onto, markers, others = self._typeart_selection()
        closed = [it for it in others if (p := S.item_geometry(it)) is not None and any(c.closed for c in p.contours)]
        is_closed = {id(it) for it in closed}
        curves = [c for it in others if id(it) not in is_closed and (p := S.item_geometry(it)) is not None
                  for c in p.contours]
        if kind == 'curve' and not curves and len(closed) > 1:          # courbe fermée : la 2e forme fermée
            curves = [c for c in S.item_geometry(closed[1]).contours]
            closed = closed[:1]
        reg = self._region_followed(closed, tr('Multicopie'))
        if onto is None or reg is None or (kind == 'curve' and not curves):
            self.statusBar().showMessage(
                tr('Sélectionnez le relief, la zone à recopier (forme fermée) et, pour le perlage, la courbe.'), 7000)
            return None
        H, x0, y1, res = GB.decode(onto)
        zb = reg.bounds
        zc = ((zb[0] + zb[2]) / 2, (zb[1] + zb[3]) / 2)
        spec = {'linear': [('nx', int, 3, tr('Colonnes')), ('ny', int, 1, tr('Lignes')),
                           ('dx', float, round(zb[2] - zb[0] + 2, 3), tr('Pas en X (mm)')),
                           ('dy', float, round(zb[3] - zb[1] + 2, 3), tr('Pas en Y (mm)'))],
                'circular': [('count', int, 6, tr('Nombre d\'exemplaires')), ('total', float, 360.0,
                                                                                tr('Angle total (°)'))],
                'curve': [('count', int, 10, tr('Nombre d\'exemplaires')),
                          ('rotate', bool, True, tr('Tourner selon la courbe'))]}[kind]
        if params is None:
            from ..dialogs import ParamsDialog
            P = make_dataclass('P', [(n, t, field(default=d)) for n, t, d, _l in spec])
            last = self.settings.value(f'relief/copie_{kind}', None)
            p = P(**{k: v for k, v in last.items() if k in P.__dataclass_fields__}) if isinstance(last, dict) else P()
            dlg = ParamsDialog(self, tr('Multicopie'), p, {n: lab for n, _t, _d, lab in spec})
            if not dlg.exec():
                return None
            params = asdict(dlg.result_params())
            self.settings.setValue(f'relief/copie_{kind}', params)
        if kind == 'linear':
            places, center = R.placements_linear(int(params['nx']), int(params['ny']), float(params['dx']),
                                                 float(params['dy'])), zc
        elif kind == 'circular':
            center = markers[0] if markers else zc
            places = R.placements_circular(int(params['count']), float(params.get('total', 360.0)))
        else:
            pts = [q for c in curves for q in c.flatten(0.02)]
            places, center = R.placements_on_curve(pts, zc, int(params['count']), bool(params.get('rotate', True))), zc
        mode = self.typeart_mode()[0]
        from ..progress import run
        img = run(self, tr('Multicopie'), lambda: R.apply_to_image(onto, R.multicopy(
            H, x0, y1, res, GB._inside(reg, x0, y1, H.shape[1], H.shape[0], res), center, places, mode)))
        if img is None or not self._replace_item(onto, img, tr('Multicopie')):
            return None
        return img

    def _relief_punch(self, onto, die, kind: str):
        """Matrice/Poinçon : le poinçon reste (relief), la matrice est posée à
        côté (à droite) ; « matrice » seule remplace le relief."""
        from ...core import galbe as GB
        x0, _y0, x1, y1 = onto.bbox()
        res = (x1 - x0) / die.shape[1]                   # comme `GB.decode`
        spec = GB.GalbeSpec.from_dict(onto.extra.get('galbe') or {})
        if kind == 'matrice':
            img = GB.encode(die, x0, y1, res, spec, onto.tool, tr('Matrice'))
            self._replace_item(onto, img, tr('Matrice/Poinçon'))
            return img
        w = die.shape[1] * res
        img = GB.encode(die, x0 + w + 5.0, y1, res, spec, onto.tool, tr('Matrice'))
        self._add_items([img])
        return img

    # --- dessin technique : diviser, mesurer, allonger, repères de centre, masse -------------------
    def _ask(self, key: str, title: str, spec: list, choices: dict | None = None, params: dict | None = None):
        """Réglages (nom, type, défaut, libellé) demandés une fois, gardés dans
        cad/<clé> ; `params` : réponses données d'avance (essais)."""
        from dataclasses import asdict, field, make_dataclass
        from ...core import history3d as HI
        if params is not None:
            out = dict({n: d for n, _t, d, _l in spec}, **params)
            self._last_ask = {'title': title, 'values': out, 'shown': HI.describe(out, spec, choices)}
            return out
        prefill = self._hist_prefill
        if self._replaying and prefill is None:            # un recalcul n'ouvre pas de fenêtre de lui-même
            raise HI.HistoryError(tr('Cette étape ne garde pas ses réglages.'))
        from ..dialogs import ParamsDialog
        P = make_dataclass('P', [(n, t, field(default=d)) for n, t, d, _l in spec])
        last = self.settings.value(f'cad/{key}', None) if prefill is None else prefill
        p = P(**{k: v for k, v in last.items() if k in P.__dataclass_fields__}) if isinstance(last, dict) else P()
        dlg = ParamsDialog(self, title, p, {n: lab for n, _t, _d, lab in spec}, choices=choices)
        if not dlg.exec():
            if prefill is not None:
                raise HI.HistoryCancelled()
            return None
        out = asdict(dlg.result_params())
        if prefill is None:                                # reprendre une étape ne change pas les réglages retenus
            self.settings.setValue(f'cad/{key}', out)
        self._last_ask = {'title': title, 'values': out, 'shown': HI.describe(out, spec, choices)}
        return out

    def sculpt_params(self) -> dict:
        from ...core.sculpt import BRUSHES, MIRRORS
        st = self.settings
        brush = str(st.value('sculpt/pinceau', 'ajouter') or 'ajouter')
        mirror = str(st.value('sculpt/miroir', 'aucun') or 'aucun')
        try:
            radius = float(st.value('sculpt/rayon', 2.0))
            strength = float(st.value('sculpt/force', 0.1))
            axes = int(st.value('sculpt/axes', 4))
        except (TypeError, ValueError):
            radius, strength, axes = 2.0, 0.1, 4
        from ...core.sculpt import MASKS
        mask = str(st.value('sculpt/masque', 'dedans') or 'dedans')
        return {'brush': brush if brush in dict(BRUSHES) else 'ajouter', 'radius': radius, 'strength': strength,
                'mirror': mirror if mirror in dict(MIRRORS) else 'aucun', 'mirror_axes': max(2, min(10, axes)),
                'mask': mask if mask in dict(MASKS) else 'dedans'}

    def sculpt_dialog(self, params: dict | None = None) -> dict | None:
        """Pinceau de SculptArt : type, rayon, force (gardés)."""
        from ...core.sculpt import BRUSHES, MASKS, MIRRORS
        cur = self.sculpt_params()
        p = self._ask('sculpt', tr('Pinceau'), [('brush', str, cur['brush'], tr('Pinceau')),
                                                ('radius', float, cur['radius'], tr('Rayon (mm)')),
                                                ('strength', float, cur['strength'], tr('Force (mm par touche)')),
                                                ('mirror', str, cur['mirror'], tr('Miroir (autour du centre du relief)')),
                                                ('mirror_axes', int, cur['mirror_axes'], tr('Multi-axe : nombre d\'axes (2 à 10)')),
                                                ('mask', str, cur['mask'], tr('Masque (formes fermées choisies avec le relief)'))],
                      choices={'brush': [(k, tr(v)) for k, v in BRUSHES],
                               'mirror': [(k, tr(v)) for k, v in MIRRORS],
                               'mask': [(k, tr(v)) for k, v in MASKS]}, params=params)
        if p is None:
            return None
        self.settings.setValue('sculpt/miroir', p.get('mirror', 'aucun'))
        self.settings.setValue('sculpt/axes', int(p.get('mirror_axes', 4)))
        self.settings.setValue('sculpt/masque', p.get('mask', 'dedans'))
        self.settings.setValue('sculpt/pinceau', p['brush'])
        self.settings.setValue('sculpt/rayon', float(p['radius']))
        self.settings.setValue('sculpt/force', float(p['strength']))
        self.canvas.sculpt_params = self.sculpt_params()
        if self.canvas.tool != 'sculpt':
            self.set_tool('sculpt')
        return self.canvas.sculpt_params

    def _relief_swap(self, old, new) -> bool:
        """Relief retouché au pinceau mis à la place de l'ancien (l'annulation
        a été posée au début du coup de pinceau)."""
        L = self.canvas.doc.layer_of(old)
        if L is None:
            return False
        L.items[next(i for i, it in enumerate(L.items) if it is old)] = new
        self.canvas.invalidate()
        self.canvas.selection = [new if it is old else it for it in self.canvas.selection]
        self.modified = True
        self.canvas.update()
        return True

    def _replace_item(self, old, new, label: str) -> bool:
        """`new` à la place de `old` dans son calque (un pas d'annulation)."""
        L = self.canvas.doc.layer_of(old)
        if L is None:
            return False
        self.push_undo(label)
        self._replace_in_layers([old], {id(old): [new]})
        self.canvas.invalidate()
        self.canvas.select([new])
        self._on_doc_changed()
        return True

    @_stops
    def galbe_smooth(self, passes: int | None = None):
        """Lissage d'un galbe (TypeArt) : moyenne répétée, sur tout le galbe ou
        dans les formes fermées sélectionnées avec lui ; rend la nouvelle image."""
        from dataclasses import dataclass
        from ...core import galbe as GB
        from ...core.document import Image
        sel = list(_leaves(self.canvas.selection))
        img = next((it for it in sel if isinstance(it, Image) and 'galbe' in it.extra), None)
        if img is None:
            self.statusBar().showMessage(tr('Sélectionnez un galbe (et, au besoin, la zone à lisser).'), 5000)
            return None
        if passes is None:
            from ..dialogs import ParamsDialog

            @dataclass
            class Spec:
                passes: int = int(self.settings.value('galbe/passes', 3))
            dlg = ParamsDialog(self, tr('Lissage'), Spec(), {'passes': tr('Nombre de passes')})
            if not dlg.exec():
                return None
            passes = max(1, int(dlg.result_params().passes))
            self.settings.setValue('galbe/passes', passes)
        zone = [it for it in sel if not isinstance(it, Image)]
        reg = self._region_followed(zone, tr('Lissage')) if zone else None
        from ..progress import run
        new = run(self, tr('Lissage'), GB.smooth, img, passes, reg)
        if new is None or not self._replace_item(img, new, tr('Lissage')):
            return None
        return new
