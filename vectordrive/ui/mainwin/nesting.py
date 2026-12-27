"""Fenêtre principale : copies multiples, remplissage de la plaque, marqueterie, imbrication, chutes.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `NestingMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.document import Group, Layer, Shape, Text
from ...core.geom import Affine
from ...i18n import tr


class NestingMixin:
    """Méthodes de la fenêtre principale : copies multiples, remplissage de la plaque, marqueterie, imbrication,
    chutes."""

    def _multicopy_spec(self):
        """Les derniers réglages de la multicopie."""
        from ...core import multicopy as MC
        s = self.settings

        def yes(key, default='false'):
            return s.value(f'multicopie/{key}', default) in (True, 'true')
        spec = MC.MultiSpec(margin=float(s.value('multicopie/marge', 3.0)), gap_x=float(s.value('multicopie/ecart_x', 2.0)),
                            gap_y=float(s.value('multicopie/ecart_y', 2.0)), total=int(s.value('multicopie/total', 0)),
                            planes=int(s.value('multicopie/plans', 0)), start=str(s.value('multicopie/depart', 'haut_gauche')),
                            place=str(s.value('multicopie/position', 'centre')), from_selection=yes('selection'),
                            optimised=yes('optimise'), turn_back=yes('retour'), quarter_turn=yes('rotation'),
                            ignore_first=yes('ignorer'), keep_original=yes('conserver'), limit_to_rows=yes('limiter', 'true'),
                            cuts=str(s.value('multicopie/decoupe', 'aucune')), cut_tool=int(s.value('multicopie/couleur', 0)),
                            tick=float(s.value('multicopie/trait', 3.0)))
        spec.start = spec.start if spec.start in MC.STARTS else MC.STARTS[0]
        spec.place = spec.place if spec.place in MC.PLACES else 'centre'
        spec.cuts = spec.cuts if spec.cuts in MC.CUTS else 'aucune'
        return spec

    def _remember_multicopy(self, spec) -> None:
        for k, v in (('marge', spec.margin), ('ecart_x', spec.gap_x), ('ecart_y', spec.gap_y), ('total', spec.total),
                     ('plans', spec.planes), ('depart', spec.start), ('position', spec.place),
                     ('selection', spec.from_selection), ('optimise', spec.optimised), ('retour', spec.turn_back),
                     ('rotation', spec.quarter_turn), ('ignorer', spec.ignore_first), ('conserver', spec.keep_original),
                     ('limiter', spec.limit_to_rows), ('decoupe', spec.cuts), ('couleur', spec.cut_tool), ('trait', spec.tick)):
            self.settings.setValue(f'multicopie/{k}', v)

    def fill_plate(self, spec=None):
        """Multicopie de la sélection (sans sélection : du plan actif), sur la plaque. `spec` : réglages donnés d'avance
        (essais). Rend le résultat ; None si rien n'est fait."""
        from ...core import multicopy as MC
        from ...core import variables as V
        from ...core.geom import bbox_union
        doc = self.canvas.doc
        title = tr('Multicopie')
        items = list(self.canvas.selection) or [it for it in doc.active_layer.items if it.visible and not it.locked]
        pl = doc.plate
        if not items or pl is None:
            QMessageBox.information(self, title, tr('Il faut une plaque et au moins un objet sélectionné.'))
            return None
        box = (pl.x, pl.y, pl.x + pl.width, pl.y + pl.height)
        table = V.table_of(doc)
        rows = len(table.rows) if table.rows and V.uses_variables(items, clock=False) else 0
        if spec is None:
            from ..multicopy_dialog import MulticopyDialog
            tools = [(i, f'{i + 1} — {t.name}') for i, t in enumerate(doc.tools)]
            dlg = MulticopyDialog(self, bbox_union(it.bbox() for it in items), box, self._multicopy_spec(), tools, rows)
            if not dlg.exec():
                return None
            spec = dlg.result_spec()
            self._remember_multicopy(spec)
        dress = None
        if rows:
            blank = {name: '' for name in table.names}

            def dress(copies, n):
                values = table.row(n) if n < rows else blank
                for c in copies:
                    V.fill_values(c, values)
                return n < rows
        res = MC.build(items, box, spec, MC.wanted(spec, rows), dress)
        if not res.planes:
            QMessageBox.information(self, title, tr('Aucun exemplaire ne tient sur la plaque.'))
            return res
        home = doc.layer_of(items[0]) or doc.active_layer
        homes = [doc.layer_of(it) or home for it in (items[1:] if spec.ignore_first else items)]     # de chaque objet
        if not homes:                                    # le premier seul, qui n'est pas copié (26/12 : erreur, muette)
            QMessageBox.information(self, title, tr('Rien à copier : le premier objet ne donne que la taille de la '
                                                    'cellule. Sélectionnez aussi les objets à copier.'))
            return None
        self.push_undo(title)
        if not spec.keep_original:
            old = items[1:] if spec.ignore_first else items
            gone, follow = {id(it) for it in old}, self._ops_guard(old)
            for L in doc.layers:
                L.items = [it for it in L.items if id(it) not in gone]
            follow()
        used = {L.name for L in doc.layers}
        tool = min(max(spec.cut_tool, 0), max(len(doc.tools) - 1, 0))
        made = []
        many = len({id(L) for L in homes}) > 1
        for k, (copies, lines) in enumerate(zip(res.planes, res.cuts)):
            layer, own = home, {id(L): L for L in homes}  # {calque d'origine : celui de ce plan}
            if k or spec.keep_original:
                name = self._nest_layer_name(used)
                own = {}
                for L in doc.layers[:]:                  # un calque par plan, et par calque de la sélection
                    if any(L is h for h in homes):
                        own[id(L)] = Layer(name=f'{name} — {L.name}' if many else name, tool=L.tool)
                        doc.layers.append(own[id(L)])
                layer = own.get(id(home)) or next(iter(own.values()))
            for n, it in enumerate(copies):              # chaque copie dans le calque de son objet (24/12)
                own[id(homes[n % len(homes)])].items.append(it)
            if lines is not None and lines.contours:
                layer.items.append(Shape(path=lines, tool=tool, name=tr('Lignes de découpe')))
            made += copies
        self.canvas.invalidate()
        self.canvas.select(made)
        self._on_doc_changed()
        lay = res.layout
        msg = tr('{0} exemplaire(s) : {1} × {2}{3}').format(res.count, lay.cols, lay.rows, tr(' (tournés)') if lay.turned else '')
        if lay.plates > 1:
            msg += ' — ' + tr('{0} plans').format(lay.plates)
        if lay.asked > len(lay.cells):
            msg += ' — ' + tr('limité à {0} : {1} demandés').format(len(lay.cells), lay.asked)
        self.statusBar().showMessage(msg, 15000 if lay.asked > len(lay.cells) else 6000)
        return res

    def marquetry_dialog(self, exec_dialog: bool = True, spec=None):
        """Marqueterie (TypeEdit) : formes femelles et mâles de la sélection,
        chacune sur un plan neuf ; prédéfini : leurs opérations d'usinage."""
        from ...core import marquetry as MQ
        sel = list(self.canvas.selection)
        if not sel:
            QMessageBox.information(self, tr('Marqueterie'), tr('Sélectionnez des courbes fermées ou des textes.'))
            return None
        s = self.settings
        if spec is None:
            spec = MQ.MarquetrySpec()
            for f in ('corner_radius', 'female_offset', 'male_offset'):
                setattr(spec, f, float(s.value(f'marqueterie/{f}', getattr(spec, f))))
            for f in ('female_mirror', 'male_mirror', 'nest'):
                setattr(spec, f, s.value(f'marqueterie/{f}', getattr(spec, f)) in (True, 'true'))
            spec.preset = str(s.value('marqueterie/preset', spec.preset))
        n = len(self.canvas.doc.tools)
        spec.female_tool, spec.male_tool = min(spec.female_tool, n - 1), min(spec.male_tool, n - 1)
        if exec_dialog:
            from ..dialogs import ParamsDialog
            tools = [(i, f'{i + 1} — {t.name}') for i, t in enumerate(self.canvas.doc.tools)]
            dlg = ParamsDialog(self, tr('Marqueterie'), spec, {
                'corner_radius': tr('Angles arrondis : rayon (mm, 0 = vifs)'),
                'female_offset': tr('Forme femelle : décalage (mm, > 0 plus grande)'),
                'female_mirror': tr('Forme femelle : miroir autour de l\'axe X'),
                'female_tool': tr('Forme femelle : couleur'),
                'male_offset': tr('Forme mâle : décalage (mm, < 0 plus petite)'),
                'male_mirror': tr('Forme mâle : miroir autour de l\'axe X'),
                'male_tool': tr('Forme mâle : couleur'),
                'nest': tr('Imbriquer les formes mâles sur la plaque'),
                'preset': tr('Prédéfini d\'usinage')},
                choices={'preset': [(k, tr(v[0])) for k, v in MQ.PRESETS.items()], 'female_tool': tools,
                         'male_tool': tools})
            if not dlg.exec():
                return None
            spec = dlg.result_params()
            for f in ('corner_radius', 'female_offset', 'male_offset', 'female_mirror', 'male_mirror', 'nest',
                      'preset'):
                s.setValue(f'marqueterie/{f}', getattr(spec, f))
        return self.apply_marquetry(sel, spec)

    def apply_marquetry(self, sel: list, spec):
        """Ajoute les plans de la marqueterie (et ses opérations) ; rend
        (femelles, mâles, opérations), None s'il n'y a aucun contour fermé."""
        from ...cam import inlay, model
        from ...core import marquetry as MQ
        doc = self.canvas.doc
        title = tr('Marqueterie')
        got = self._tracked(title, MQ.forms, sel, spec)
        if got is None:                                  # annulé
            return None
        female, male = got
        if not female:
            QMessageBox.information(self, tr('Marqueterie'), tr('Aucun contour fermé dans la sélection.'))
            return None
        if spec.nest and male and doc.plate is not None:
            from ...core import nesting as N
            res = self._tracked(title, N.nest, male, doc.plate, N.NestSpec(
                margin=float(self.settings.value('imbrication/marge', 3.0)),
                gap=float(self.settings.value('imbrication/ecart', 2.0))))
            if res is None:
                return None
            male = res.items() + list(res.unplaced)
        setup = model.setup_of(doc)
        ops = inlay.operations(spec, female, male, setup, doc.plate.thickness if doc.plate else 0.0)
        self.push_undo(tr('Marqueterie'), with_cam=bool(ops))
        doc.layers.append(Layer(name=MQ.FEMALE_LAYER, items=female))
        doc.layers.append(Layer(name=MQ.MALE_LAYER, items=male))
        if ops:
            setup.operations += ops
            model.store(doc, setup)
            if hasattr(self, 'cam_panel'):
                self.cam_panel.refresh()
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Marqueterie : {0} formes femelles, {1} mâles, {2} opérations').format(
            len(female), len(male), len(ops)), 5000)
        return female, male, ops

    def nesting_dialog(self) -> None:
        from ...core import nesting as N
        from ..dialogs import ParamsDialog
        from ..fields import number_list
        sel = list(self.canvas.selection)
        pl = self.canvas.doc.plate
        if not sel or pl is None:
            QMessageBox.information(self, tr('Imbriquer'),
                                    tr('Il faut une plaque et au moins un objet sélectionné.'))
            return
        s = self.settings
        spec = N.NestSpec(margin=float(s.value('imbrication/marge', 3.0)),
                          gap=float(s.value('imbrication/ecart', 2.0)),
                          allow_rotate=s.value('imbrication/rotation', 'true') in (True, 'true'),
                          copies=int(s.value('imbrication/copies', 1)),
                          shape=s.value('imbrication/forme', 'false') in (True, 'true'),
                          angle_step=float(s.value('imbrication/pas_angle', 90.0)),
                          angles=str(s.value('imbrication/angles', '') or ''),
                          in_holes=s.value('imbrication/trous', 'false') in (True, 'true'),
                          allow_mirror=s.value('imbrication/miroir', 'false') in (True, 'true'),
                          precision=float(s.value('imbrication/precision', 0.5)), **self._nest_trials())
        dlg = ParamsDialog(self, tr('Imbriquer'), spec, {
            'margin': tr('Marge au bord de la plaque (mm)'), 'gap': tr('Écart entre objets (mm)'),
            'allow_rotate': tr('Quart de tour permis'),
            'copies': tr('Exemplaires de chaque objet (0 : remplir la plaque)'),
            'shape': tr('Selon la vraie forme des objets (sinon : leurs rectangles)'),
            'angle_step': tr('Forme : pas de rotation (°, 90 : quarts de tour)'),
            'angles': tr('Forme : angles permis (°, ex. 0;90;180 ; vide : d’après le pas)'),
            'in_holes': tr('Forme : ranger aussi dans les trous des autres'),
            'allow_mirror': tr('Forme : retournement permis (miroir)'),
            'precision': tr('Forme : précision (mm ; plus fin : plus serré, plus long)'),
            'tries': tr('Optimiseur : nombre d’essais (1 : un seul rangement)'),
            'both_ways': tr('Optimiseur : essayer les deux directions'),
            'max_seconds': tr('Optimiseur : durée maximale (s)'),
            'min_gain': tr('Optimiseur : s’arrêter à ce gain de remplissage (%, 0 : faire tous les essais)')})
        number_list(dlg.fields['angles'])
        if not dlg.exec():
            return
        spec = dlg.result_params()
        self._remember_nest_trials(spec)
        for k, v in (('marge', spec.margin), ('ecart', spec.gap), ('rotation', spec.allow_rotate),
                     ('copies', spec.copies), ('forme', spec.shape), ('pas_angle', spec.angle_step),
                     ('angles', spec.angles), ('trous', spec.in_holes), ('miroir', spec.allow_mirror),
                     ('precision', spec.precision)):
            s.setValue(f'imbrication/{k}', v)
        self.apply_nesting(sel, spec)

    def _nest_spec(self):
        from ...core import nesting as N
        s = self.settings
        spec = N.NestSpec(margin=float(s.value('imbrication/marge', 3.0)),
                          gap=float(s.value('imbrication/ecart', 2.0)),
                          allow_rotate=s.value('imbrication/rotation', 'true') in (True, 'true'),
                          copies=int(s.value('imbrication/copies', 1)),
                          shape=s.value('imbrication/forme', 'false') in (True, 'true'),
                          angle_step=float(s.value('imbrication/pas_angle', 90.0)),
                          angles=str(s.value('imbrication/angles', '') or ''),
                          in_holes=s.value('imbrication/trous', 'false') in (True, 'true'),
                          allow_mirror=s.value('imbrication/miroir', 'false') in (True, 'true'),
                          precision=float(s.value('imbrication/precision', 0.5)),
                          corner=str(s.value('imbrication/coin', N.CORNERS[0])),
                          vertical=s.value('imbrication/vertical', 'false') in (True, 'true'), **self._nest_trials())
        if spec.corner not in N.CORNERS:
            spec.corner = N.CORNERS[0]
        return spec

    def _nest_trials(self) -> dict:
        """Les réglages de l'optimiseur d'imbrication."""
        s = self.settings
        return {'tries': int(s.value('imbrication/essais', 1)),
                'both_ways': s.value('imbrication/deux_sens', 'false') in (True, 'true'),
                'max_seconds': float(s.value('imbrication/duree', 30.0)),
                'min_gain': float(s.value('imbrication/gain', 0.0))}

    def _remember_nest_trials(self, spec) -> None:
        for k, v in (('essais', spec.tries), ('deux_sens', spec.both_ways), ('duree', spec.max_seconds),
                     ('gain', spec.min_gain)):
            self.settings.setValue(f'imbrication/{k}', v)

    def copy_nest(self, params: dict | None = None):
        """Copie imbriquée : `params` comme `CopyNestDialog.result_params`. Rend le résultat de l'imbrication."""
        sel = list(self.canvas.selection)
        title = tr('Copie imbriquée')
        if not sel or self.canvas.doc.plate is None:
            QMessageBox.information(self, title, tr('Il faut une plaque et au moins un objet sélectionné.'))
            return None
        s = self.settings
        if params is None:
            from ..copy_nest_dialog import CopyNestDialog
            dlg = CopyNestDialog(self, sel, self._nest_spec(), per_plane=s.value('imbrication/plans', 'true') in (True, 'true'),
                                 count=int(s.value('imbrication/exemplaires', 2)))
            if not dlg.exec():
                return None
            params = dlg.result_params()
        spec = params['spec']
        for k, v in (('marge', spec.margin), ('ecart', spec.gap), ('rotation', spec.allow_rotate), ('forme', spec.shape),
                     ('pas_angle', spec.angle_step), ('angles', spec.angles), ('trous', spec.in_holes),
                     ('miroir', spec.allow_mirror), ('precision', spec.precision), ('coin', spec.corner), ('vertical', spec.vertical), ('plans', params.get('per_plane', True))):
            s.setValue(f'imbrication/{k}', v)
        self._remember_nest_trials(spec)
        if params.get('same'):
            s.setValue('imbrication/exemplaires', int(params.get('count', 1)))
        return self.apply_nesting(sel, spec, per_plane=bool(params.get('per_plane', True)), names=params.get('names'))

    def copy_into_shape(self, params: dict | None = None):
        """Des copies des objets (qui restent où ils sont) dans la dernière forme sélectionnée. Rend le résultat."""
        from ...core import nesting as N
        from ...core import pathops
        from ...core.hatch import closed_path
        from ..progress import Cancelled, run
        title = tr('Copier dans une forme')
        sel = list(self.canvas.selection)
        target = sel[-1] if sel else None
        region = closed_path([target]) if isinstance(target, (Shape, Text, Group)) else None
        if len(sel) < 2 or region is None or not region.contours or pathops.area(pathops.normalize(region)) <= 0:
            QMessageBox.information(self, title, tr('Sélectionnez les objets puis, en dernier, la forme fermée à remplir.'))
            return None
        objs = sel[:-1]
        params = self._ask('copy_into', title, [
            ('count', int, 0, tr('Exemplaires de chaque objet (0 : autant qu’il en tient)')),
            ('margin', float, 1.0, tr('Marge au bord de la forme (mm)')),
            ('gap', float, 1.0, tr('Écart entre objets (mm)')),
            ('allow_rotate', bool, True, tr('Rotation permise')),
            ('angle_step', float, 90.0, tr('Pas de rotation (°, 90 : quarts de tour)')),
            ('in_holes', bool, False, tr('Ranger aussi dans les trous des autres')),
            ('allow_mirror', bool, False, tr('Retournement permis (miroir)')),
            ('precision', float, 0.5, tr('Précision (mm ; plus fin : plus serré, plus long)'))], params=params)
        if params is None:
            return None
        count = int(params['count'])
        spec = N.NestSpec(margin=max(0.0, float(params['margin'])), gap=max(0.0, float(params['gap'])),
                          allow_rotate=bool(params['allow_rotate']), angle_step=float(params['angle_step']),
                          in_holes=bool(params['in_holes']), allow_mirror=bool(params['allow_mirror']),
                          precision=float(params['precision']), shape=True, region=region,
                          copies=0 if count <= 0 else 1, counts=None if count <= 0 else [count] * len(objs))
        try:
            res = run(self, title, N.nest, objs, self.canvas.doc.plate, spec)
        except Cancelled:
            return None
        if not res.placed:
            QMessageBox.information(self, title, tr('Aucun objet ne tient dans cette forme.'))
            return res
        self.push_undo()
        new = [it.clone().transformed(m) for it, m in res.placed]
        layer = self.canvas.doc.layer_of(target) or self.canvas.doc.active_layer
        layer.items.extend(new)
        self.canvas.invalidate()
        self.canvas.select(new)
        self._on_doc_changed()
        msg = tr('{0} exemplaire(s) dans la forme — occupation {1} %').format(len(new), round(res.usage * 100))
        missing = count * len(objs) - len(new) if count > 0 else 0
        if missing > 0:
            msg += ' — ' + tr('{0} n’ont pas trouvé place').format(missing)
        elif count <= 0 and res.unplaced:
            msg += ' — ' + tr('{0} objet(s) trop grand(s) pour cette forme').format(len(res.unplaced))
        self.statusBar().showMessage(msg, 10000)
        return res

    def nest_into_contour(self, params: dict | None = None):
        """Range les objets (ils se déplacent) dans le premier sélectionné : contour fermé, groupe ou combinaison.
        Ce qui n'y tient pas reste où il est. Rend le résultat."""
        from ...core import nesting as N
        from ...core.nest_report import remember
        from ..progress import Cancelled, run
        title = tr('Imbriquer dans un contour')
        sel = list(self.canvas.selection)
        zones = N.contours_of(sel[0]) if len(sel) >= 2 and isinstance(sel[0], (Shape, Text, Group)) else []
        if not zones:
            QMessageBox.information(self, title, tr('Sélectionnez d’abord le contour fermé englobant, puis les objets à y ranger.'))
            return None
        objs = sel[1:]
        params = self._ask('nest_into', title, [
            ('margin', float, 1.0, tr('Marge au bord du contour (mm)')),
            ('gap', float, 1.0, tr('Écart entre objets (mm)')),
            ('allow_rotate', bool, True, tr('Rotation permise')),
            ('angle_step', float, 90.0, tr('Pas de rotation (°, 90 : quarts de tour)')),
            ('in_holes', bool, False, tr('Ranger aussi dans les trous des autres')),
            ('allow_mirror', bool, False, tr('Retournement permis (miroir)')),
            ('precision', float, 0.5, tr('Précision (mm ; plus fin : plus serré, plus long)'))], params=params)
        if params is None:
            return None
        spec = N.NestSpec(margin=max(0.0, float(params['margin'])), gap=max(0.0, float(params['gap'])), shape=True,
                          allow_rotate=bool(params['allow_rotate']), angle_step=float(params['angle_step']),
                          in_holes=bool(params['in_holes']), allow_mirror=bool(params['allow_mirror']),
                          precision=float(params['precision']))
        try:
            res = run(self, title, N.nest_into, objs, zones, spec)
        except Cancelled:
            return None
        if not res.placed:
            QMessageBox.information(self, title, tr('Aucun objet ne tient dans ce contour.'))
            return res
        self.push_undo(title, keys=('imbrication',))
        doc = self.canvas.doc
        placed = self._replace_in_layers([it for it, _m in res.placed], {id(it): [it.transformed(m)] for it, m in res.placed})
        remember(doc, spec, res)
        self.canvas.invalidate()
        self.canvas.select(placed)
        self._on_doc_changed()
        msg = tr('{0} objet(s) rangé(s) dans {1} contour(s) — occupation {2} %').format(
            len(placed), res.plates, round(res.usage * 100))
        if res.unplaced:
            msg += ' — ' + tr('{0} sans place, resté(s) où ils étaient').format(len(res.unplaced))
        self.statusBar().showMessage(msg, 10000)
        return res

    def plate_remnant(self, params: dict | None = None):
        """Le restant de la plaque, compte tenu de la sélection (sinon du plan actif), sur un plan à lui. Rend la forme."""
        from ...core import remnant as RE
        title = tr('Restant de plaque')
        doc = self.canvas.doc
        items = list(self.canvas.selection) or list(doc.active_layer.items)
        if doc.plate is None:
            QMessageBox.information(self, title, tr('Il faut une plaque.'))
            return None
        params = self._ask('plate_remnant', title, [
            ('mode', str, 'standard', tr('Forme du restant')),
            ('gap', float, 2.0, tr('Écart gardé autour des objets (mm)')),
            ('min_area', float, 100.0, tr('Surface minimale (mm²)')),
            ('min_side', float, 20.0, tr('Largeur minimale (mm) : ce qui est plus étroit ne compte pas')),
            ('to_library', bool, False, tr('Garder aussi dans la bibliothèque'))],
            choices={'mode': [('simple', tr('Simple : le plus grand rectangle libre')),
                              ('standard', tr('Standard : autour des rectangles des objets')),
                              ('optimise', tr('Optimisé : autour de la vraie forme des objets'))]}, params=params)
        if params is None:
            return None
        spec = RE.RemnantSpec(mode=str(params['mode']), gap=float(params['gap']), min_area=float(params['min_area']),
                              min_side=float(params['min_side']))
        try:
            got = RE.remnant(doc.plate, items, spec)
        except RE.NoRemnant:
            QMessageBox.information(self, title, tr('Aucun restant ne répond à ces critères : baissez la surface ou '
                                                    'la largeur minimales, ou l’écart.'))
            return None
        self.push_undo(title)
        used = {L.name for L in doc.layers}
        name, n = title, 1
        while name in used:
            n += 1
            name = f'{title} {n}'
        tool = (doc.active_layer.tool + 1) % max(1, len(doc.tools))
        shape = Shape(path=got.path, tool=tool)
        layer = Layer(name=name, tool=tool, items=[shape])
        doc.layers.append(layer)
        self.canvas.invalidate()
        self.canvas.select([shape])
        self._on_doc_changed()
        msg = tr('Restant de plaque : {0} mm², {1} % de la plaque').format(round(got.area), round(got.share * 100))
        if got.others:
            msg += ' — ' + tr('{0} autre(s) partie(s) laissée(s) de côté').format(got.others)
        if params.get('to_library'):
            path = self._remnant_to_library(shape)
            msg += ' — ' + (tr('gardé dans la bibliothèque : {0}').format(path.name) if path is not None
                            else tr('impossible de l’écrire dans la bibliothèque'))
        self.statusBar().showMessage(msg, 10000)
        return shape

    def scrap_lines(self, params: dict | None = None):
        """Lignes de découpe de la matière restante, sur le plan des objets. Rend la forme des lignes."""
        from ...core import remnant as RE
        title = tr('Découper la matière restante')
        doc = self.canvas.doc
        items = list(self.canvas.selection) or list(doc.active_layer.items)
        if doc.plate is None:
            QMessageBox.information(self, title, tr('Il faut une plaque.'))
            return None
        tools = [(i, f'{i + 1} — {t.name}') for i, t in enumerate(doc.tools)]
        params = self._ask('scrap_lines', title, [
            ('step_x', float, 10.0, tr('Espacement en X (mm, 0 : pas de lignes verticales)')),
            ('step_y', float, 10.0, tr('Espacement en Y (mm, 0 : pas de lignes horizontales)')),
            ('gap', float, 1.0, tr('Écart gardé autour des objets (mm)')),
            ('tool', int, 0, tr('Couleur'))], choices={'tool': tools}, params=params)
        if params is None:
            return None
        path = RE.scrap_lines(doc.plate, items, float(params['step_x']), float(params['step_y']), max(0.0, float(params['gap'])))
        if not path.contours:
            QMessageBox.information(self, title, tr('Aucune ligne : donnez un espacement, ou il ne reste rien à découper.'))
            return None
        self.push_undo(title)
        tool = min(max(int(params['tool']), 0), max(len(doc.tools) - 1, 0))
        shape = Shape(path=path, tool=tool, name=tr('Lignes de découpe'))
        layer = (doc.layer_of(items[0]) if items else None) or doc.active_layer
        layer.items.append(shape)
        self.canvas.invalidate()
        self.canvas.select([shape])
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} ligne(s) de découpe').format(len(path.contours)), 6000)
        return shape

    def _remnant_to_library(self, shape):
        """Symbole PlateNNNN.smb du dossier des restants, comme TypeEdit. Rend le chemin ; None si l'écriture échoue."""
        from ...io import smb
        from ..symbols import library_root
        folder = library_root() / 'Restants de plaque'
        try:
            folder.mkdir(parents=True, exist_ok=True)
            n = 1
            while (folder / f'Plate{n:04d}.smb').exists():
                n += 1
            path = folder / f'Plate{n:04d}.smb'
            smb.write([shape], path, tools=self.canvas.doc.tool_colors([shape]))
        except OSError:
            return None
        return path

    def nest_report(self, path: str | None = None, params: dict | None = None, open_it: bool = True) -> str | None:
        """Le rapport d'imbrication en PDF. Rend son chemin."""
        from ..nest_report import plane_rows, write_pdf
        title = tr('Rapport d’imbrication')
        doc = self.canvas.doc
        if not any(L.visible and L.items for L in doc.layers):
            QMessageBox.information(self, title, tr('Aucun plan rempli.'))
            return None
        params = self._ask('nest_report', title, [
            ('comment', str, '', tr('Commentaires')),
            ('with_image', bool, False, tr('Ajouter une image'))], params=params)
        if params is None:
            return None
        image = params.get('image', '')
        if params.get('with_image') and not image:
            from ...io import raster
            image, _ = QFileDialog.getOpenFileName(self, title, self._last_dir('image'),
                                                   tr('Images ({0})').format(raster.image_patterns()))
        if image:
            from ...io import heif
            why = heif.problem(image)
            if why:                                      # HEIC sans décodeur : dit quoi installer, rapport sans image
                QMessageBox.warning(self, title, why)
                image = ''
        if path is None:
            src = doc.source_path
            start = (os.path.splitext(src)[0] + ' - imbrication.pdf') if src else self._last_dir('rapport')
            path, _ = QFileDialog.getSaveFileName(self, title, start, tr('PDF (*.pdf)'))
            if not path:
                return None
            if not path.lower().endswith('.pdf'):
                path += '.pdf'
            self._remember_dir('rapport', path)
        kept = doc.extra.get('imbrication') or {}
        name = os.path.basename(doc.source_path) if doc.source_path else tr('Dessin sans nom')
        gap = float(kept.get('gap', 0.0))
        rows = self._tracked(title, plane_rows, doc, gap)          # (3 000 objets : 10 s sans réponse)
        if rows is None:                                 # annulé : aucun fichier
            return None
        try:
            write_pdf(path, doc, name, gap, str(params.get('comment', '')), image, rows)
        except OSError as ex:
            QMessageBox.warning(self, title, tr('Impossible d’écrire le rapport : {0}').format(ex))
            return None
        self.statusBar().showMessage(tr('Rapport d’imbrication : {0}').format(path), 8000)
        if open_it:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return path

    def _nest_layer_name(self, used: set) -> str:
        """Le prochain nom de plan libre."""
        n = len(self.canvas.doc.layers) + 1
        while True:
            name = tr('Plan {0}').format(n)
            if name not in used:
                used.add(name)
                return name
            n += 1

    def apply_nesting(self, sel: list, spec, per_plane: bool = False, names: dict | None = None) -> object:
        from ...core import nesting as N
        from ..progress import Cancelled, run
        try:
            res = run(self, tr('Imbriquer'), N.nest, sel, self.canvas.doc.plate, spec)
        except Cancelled:
            return None
        if not res.placed:
            QMessageBox.information(self, tr('Imbriquer'), tr('Aucun objet ne tient sur la plaque.'))
            return res
        self.push_undo(keys=('imbrication',))            # (ce que dit le rapport revient aussi : 26/12)
        for it in sel:
            if names and id(it) in names:
                it.name = names[id(it)]
        seen: set[int] = set()
        new_by_old: dict[int, list] = {}
        planes: dict[int, list] = {}
        pitch = self.canvas.doc.plate.width + N.PLATE_GAP
        for (it, m), k in zip(res.placed, res.sheets):
            first = id(it) not in seen
            seen.add(id(it))
            if per_plane and k:                          # sur le plan de cette plaque, à la place de la plaque
                planes.setdefault(k, []).append((it if first else it.clone()).transformed(Affine.translation(-k * pitch, 0.0) @ m))
            else:
                new_by_old.setdefault(id(it), []).append((it if first else it.clone()).transformed(m))
        out = self._replace_in_layers([it for it in sel if id(it) in seen], new_by_old)
        doc = self.canvas.doc
        used = {L.name for L in doc.layers}
        for k in sorted(planes):
            doc.layers.append(Layer(name=self._nest_layer_name(used), items=planes[k]))
            out = out + planes[k]
        from ...core.nest_report import remember
        remember(doc, spec, res)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        msg = tr('{0} objet(s) rangé(s) sur {1} plaque(s)').format(len(res.placed), res.plates)
        if res.usage:
            msg += ' — ' + tr('occupation {0} %').format(round(res.usage * 100))
        if res.mirrored:
            msg += ' — ' + tr('{0} retourné(s)').format(res.mirrored)
        if res.unplaced:
            msg += ' — ' + tr('{0} trop grand(s) pour la plaque').format(len(res.unplaced))
        if res.best:
            way = tr('verticale') if res.best['vertical'] else tr('horizontale')
            msg += ' — ' + tr('{0} essai(s), meilleure direction : {1}').format(res.best['tries'], way)
        self.statusBar().showMessage(msg, 8000)
        return res
