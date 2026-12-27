"""Fenêtre principale : opérations sur les contours : construire, booléens, décaler, intersections, traits, nœuds,
découpe.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ContoursMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QMessageBox, QDialog

from ...core import geom
from ...core.document import Group, Shape, Text
from ..canvas import _leaves, item_path
from ...i18n import tr


class ContoursMixin:
    """Méthodes de la fenêtre principale : opérations sur les contours : construire, booléens, décaler, intersections,
    traits, nœuds, découpe."""

    # --- opérations (round 3) ----------------------------------------------
    def _selected_shapes(self, *, convert_text: bool = True) -> list:
        """Formes de la sélection (groupes dépliés, textes en contours)."""
        return [leaf if isinstance(leaf, Shape) else Shape(path=leaf.outline, tool=leaf.tool)
                for leaf in self._selected_leaves(convert_text=convert_text)]

    def _selected_leaves(self, *, convert_text: bool = True) -> list:
        """Les objets du dessin d'où viennent les formes de `_selected_shapes`, dans le même ordre."""
        return [leaf for leaf in _leaves(self.canvas.selection)
                if isinstance(leaf, Shape) or isinstance(leaf, Text) and convert_text and leaf.outline]

    def _replace_selection(self, new_items: list, *, keep: bool = False, used=None, into=None, one=None, kinds=None,
                           check: bool = False) -> None:
        """Remplace les objets sélectionnés par `new_items` (au calque et à la
        place du premier), annulable. Seuls partent les objets que la commande a
        pris : `used`, leurs id(), d'office ceux qui ont un tracé ; une image, un
        texte sans tracé restent (19/12). Les opérations FAO faites sur eux
        suivent si rien n'est fondu (`one` : pour chaque objet rendu, dans le
        même ordre, celui d'où il vient) ou si `into` est l'objet où tous sont
        fondus (`_ops_follow` ; `kinds` : ces natures seulement ; `check` : à
        vérifier) ; sinon elles sont nommées, à rechoisir."""
        sel = list(self.canvas.selection)
        if not sel:
            return
        self.push_undo()
        from ...core.combine import traced
        before = [] if keep else self._ops_before(sel)
        fresh, made = self._ids_of(new_items), {}
        born: dict = {}                                  # objet pris → les objets qui viennent de lui seul
        for new, it in zip(new_items, one or ()):
            born.setdefault(id(it), []).append(new)
        if one is not None and used is None:
            used = set(born)
        from ...core.purge import empty_shape
        emptied = {it.id for it in one or () if born.get(id(it)) and all(empty_shape(new) for new in born[id(it)])}
        new_items = [it for it in new_items if not empty_shape(it)]       # plus rien à graver : retirée, pas invisible

        def taken(leaf) -> bool:
            it = leaf.source
            return bool(it.path if isinstance(it, Shape) else it.outline if isinstance(it, Text) else None) \
                if used is None else id(it) in used
        if into is not None:                             # (un objet choisi dans un groupe y reste, mais il est fondu)
            made[into.id] = [leaf for leaf in traced(sel) if taken(leaf)]
        ids = {id(s) for s in sel}
        target, index = self.canvas.doc.home_for(sel), None
        for L in self.canvas.doc.layers:
            items = []
            for it in L.items:
                leaves = traced([it]) if id(it) in ids else []
                left = [leaf for leaf in leaves if not taken(leaf)]
                if len(left) == len(leaves) and it.id not in fresh:      # pas choisi, ou rien n'y a été pris
                    items.append(it)
                    continue
                if index is None:
                    target, index = L, len(items)
                if keep:
                    items.append(it)
                    continue
                for leaf in leaves:
                    made.update((new.id, [leaf]) for new in born.get(id(leaf.source), ()))
                for leaf in left:                        # le reste d'un groupe, à sa place
                    if leaf.item.id not in fresh:
                        items.append(leaf.item)
                        made.setdefault(leaf.item.id, []).append(leaf)
            L.items = items
        if index is None or index > len(target.items):
            index = len(target.items)
        target.items[index:index] = new_items
        self._ops_follow(before, made, lost=True, kinds=kinds, check=check, emptied=emptied)
        self.canvas.invalidate()
        self.canvas.select(new_items)
        self._on_doc_changed()

    def shape_build(self, stroke, delete: bool = False) -> int:
        """Concepteur de formes sur les formes choisies (core.pathfinder.build) ;
        les pièces remplacent la sélection. Rend le nombre de pièces touchées."""
        from ...core import pathfinder as PF
        sel = list(_leaves(self.canvas.selection))
        order = {id(it): i for i, it in enumerate(self.canvas.doc.iter_leaves())}
        sel.sort(key=lambda it: order.get(id(it), 0))
        items = [(it.path, it.tool) for it in sel if isinstance(it, Shape) and it.path.contours]
        items += [(it.outline, it.tool) for it in sel if isinstance(it, Text) and it.outline]
        if not items:
            return 0
        res, n = PF.build(items, stroke, delete)
        if not n:
            return 0
        fit = self.points_tolerance()                    # points minimaux (F10 › Dessin)
        if fit > 0:
            from ...core import curvefit
            from ..progress import Cancelled, run
            try:
                res = run(self, tr('Concepteur de formes'), curvefit.minimal_pairs, res, fit)
            except Cancelled:                            # annulé : les pièces telles que calculées
                pass
        self._replace_selection([Shape(path=p, tool=t) for p, t in res])
        return n

    def pathfinder(self, op: str) -> list:
        """Pathfinder sur les formes choisies, empilées dans l'ordre du dessin
        (du bas vers le haut) ; les nouvelles formes remplacent la sélection."""
        from ...core import pathfinder as PF
        sel = list(_leaves(self.canvas.selection))
        order = {id(it): i for i, it in enumerate(self.canvas.doc.iter_leaves())}
        sel.sort(key=lambda it: order.get(id(it), 0))
        items = []
        for it in sel:
            if isinstance(it, Shape) and it.path.contours:
                items.append((it.path, it.tool))
            elif isinstance(it, Text) and it.outline:
                items.append((it.outline, it.tool))
        if len(items) < 2:
            QMessageBox.information(self, tr('Pathfinder'), tr('Sélectionnez au moins deux formes.'))
            return []
        from ..progress import Cancelled, run
        try:
            from ...core import curvefit
            fit = self.points_tolerance()                # points minimaux (F10 › Dessin)
            res = run(self, tr('Pathfinder'), lambda: curvefit.minimal_pairs(PF.apply(op, items), fit))
        except Cancelled:
            return []
        new = [Shape(path=p, tool=t) for p, t in res]
        self._replace_selection(new)
        self.statusBar().showMessage(tr('{0} forme(s)').format(len(new)), 4000)
        return new

    def boolean(self, op: str) -> None:
        from ...core import curvefit, pathops
        keep = self._held_on(f'bool_{op}')               # TypeEdit : Ctrl ou Maj garde les contours originaux
        shapes = self._selected_shapes()
        if len(shapes) < 2:
            QMessageBox.information(self, tr('Booléens'), tr('Sélectionnez au moins deux objets.'))
            return
        from ...core import progress as P
        from ..progress import Cancelled, run

        def work():
            paths = [s.path for s in shapes]
            if op == 'union':
                return pathops.union_all(paths)
            if op == 'xor':                              # en arbre, pas pliée (1 500 objets : des minutes)
                return pathops.xor_all(paths)
            if op == 'difference':                       # a − b − c … = a − (b ∪ c …) : une seule soustraction
                return pathops.boolean(paths[0], pathops.union_all(paths[1:]), 'difference')
            out = paths[0]
            for i, p in enumerate(paths[1:]):
                P.step(i, len(paths) - 1, 'Objet {0} sur {1}')
                out = pathops.boolean(out, p, op)
                if not out.contours:                     # intersection déjà vide : elle le reste
                    break
            return out
        try:
            fit = self.points_tolerance()                # points minimaux (F10 › Dessin)
            res = run(self, tr('Booléens'), lambda: curvefit.minimal_path_split(work(), fit))
        except Cancelled:
            return
        except Exception as ex:
            QMessageBox.critical(self, tr('Booléens'), str(ex))
            return
        from .shapes import LINES
        new = [Shape(path=res, tool=shapes[0].tool)] if res else []
        self._replace_selection(new, keep=keep, into=new[0] if new else None, kinds=LINES)

    def _spell_words(self) -> set:
        """Le dictionnaire personnel : les mots ajoutés depuis la fenêtre d'orthographe."""
        import json
        try:
            words = json.loads(str(self.settings.value('orthographe/dictionnaire', '') or '[]'))
        except ValueError:
            return set()
        return {str(w).casefold() for w in words} if isinstance(words, list) else set()

    def _spell_add_word(self, word: str) -> None:
        import json
        self.settings.setValue('orthographe/dictionnaire', json.dumps(sorted(self._spell_words() | {word.casefold()}),
                                                                      ensure_ascii=False))

    def compress_global(self, percent: float | None = None) -> int:
        """Compression globale (TypeEdit) : le pourcentage de la longueur de la plus longue ligne ; rend le nombre de textes."""
        from PySide6.QtWidgets import QInputDialog

        from ..textbar import selected_texts
        if not selected_texts(self):
            self.statusBar().showMessage(tr('Sélectionnez un texte.'), 4000)
            return 0
        if percent is None:
            last = float(self.settings.value('texte/compression_globale', 90.0))
            percent, ok = QInputDialog.getDouble(self, tr('Compression globale'), tr('Pourcentage de la longueur de la ligne'),
                                                 last, 1.0, 100.0, 1)
            if not ok:
                return 0
            self.settings.setValue('texte/compression_globale', percent)
        return self.textbar.set_global_compression(percent)

    def points_tolerance(self) -> float:
        """Points minimaux (F10 › Dessin, demande du 27/11) : l'écart toléré (mm) pour rendre les tracés produits avec
        le moins de nœuds possible (`core.curvefit`) ; 0 : interrupteur coupé, les tracés tels que les calculs les
        rendent."""
        from ..options import value
        if not value(self.settings, 'dessin/points_minimaux'):
            return 0.0
        return max(1e-4, float(value(self.settings, 'dessin/points_tolerance')))

    def offset_dialog(self) -> None:
        from ..dialogs import OffsetDialog
        shapes = self._selected_shapes()
        if not shapes:
            return
        s = self.settings
        dlg = OffsetDialog(self, float(s.value('decalage/distance', 1.0)), str(s.value('decalage/jonction', 'round')),
                           s.value('decalage/garder', 'true') in (True, 'true') or self._held_on('offset'),
                           s.value('decalage/dernier', 'false') in (True, 'true'),
                           union=s.value('decalage/reunir', 'true') in (True, 'true'), settings=s)
        if not dlg.exec():
            return
        v = dlg.values()
        if v.get('steps'):
            self.offset_chain(v)
        else:
            self.offset_selection(v)

    def offset_chain(self, v: dict) -> bool:
        """Décalages enchaînés (demande du 16/12) : `steps` [(fois, distance)…], chacun à partir du résultat du
        précédent ; `between` : garder aussi les contours intermédiaires. Chaque contour va au calque de la forme d'où il
        vient, avec son outil, sa couleur et son remplissage ; seules des formes de même calque, outil et couleur sont
        réunies. Une étape qui ne laisse rien d'une forme : rien n'est modifié, l'étape est dite. Un pas d'annulation."""
        from ...core import offsetchain as OC
        from ...core.document import OWN_COLOR, own_color
        from ..progress import Cancelled, run
        steps = OC.clean(v.get('steps'))
        layer = {id(it): k for k, L in enumerate(self.canvas.doc.layers) for it in L.items}
        src, entries = [], []                            # (modèle, objet choisi), (clé de réunion, tracé, rang du modèle)
        for top in list(self.canvas.selection):
            for leaf in _leaves([top]):
                path = leaf.path if isinstance(leaf, Shape) else leaf.outline if isinstance(leaf, Text) else None
                if path:
                    src.append((leaf, top))
                    entries.append(((int(leaf.tool), own_color(leaf), bool(getattr(leaf, 'filled', False)),
                                     layer.get(id(top))), path, len(src) - 1))
        if not steps or not entries:
            return False
        s = self.settings
        s.setValue('decalage/garder', bool(v['keep']))
        if not v.get('saved'):                           # un bouton a sa jonction : celle de la fenêtre ne change pas
            s.setValue('decalage/jonction', v['join'])
            s.setValue('decalage/reunir', bool(v.get('union', True)))
        fit = self.points_tolerance()                    # points minimaux (F10 › Dessin) ; 0 : coupé

        def work():                                      # allégé à chaque passage, comme Décaler
            res = OC.chain(entries, steps, v['join'], bool(v.get('union', True)), bool(v.get('between')), fit)
            return res, [e[1] for e in res['out']]
        try:
            res, paths = run(self, tr('Décaler'), work)
        except Cancelled:
            return False
        except OC.Vanished as ex:
            n, d = steps[ex.step - 1]
            QMessageBox.warning(self, tr('Décaler'), tr('Étape {0} ({1}), passage {2} sur {3} : il ne reste rien de {4} '
                                                        'forme(s). Rien n’a été modifié.')
                                .format(ex.step, OC.step_label(n, d), ex.turn, ex.times, ex.count))
            return False
        by: dict = {}                                    # objet choisi → ses nouveaux contours
        new = []
        for e, path in zip(res['out'], paths):
            leaf, top = src[e[2]]
            it = Shape(path=path, tool=leaf.tool, filled=bool(getattr(leaf, 'filled', False)))
            if own_color(leaf):
                it.extra = {OWN_COLOR: own_color(leaf)}
            by.setdefault(id(top), []).append(it)
            new.append(it)
        self.push_undo()
        from ...core.combine import traced
        chosen, taken = {id(top) for _leaf, top in src}, {id(leaf) for leaf, _top in src}
        before = [] if v['keep'] else self._ops_before(top for _leaf, top in src)
        home = self.canvas.doc.home_for([top for _leaf, top in src])
        alone = sum(n for n, _d in steps) == 1 and not res['joined']    # rien de fondu : chacun suit (19/12)
        origin = {id(src[e[2]][0]): it.id for e, it in zip(res['out'], new)} if alone else {}
        made: dict = {}
        for L in self.canvas.doc.layers:
            if any(id(it) in chosen for it in L.items):
                items = []
                for it in L.items:
                    items += by.pop(id(it), [])
                    if id(it) not in chosen or v['keep']:
                        items.append(it)
                        continue
                    for leaf in traced([it]):
                        if id(leaf.source) not in taken:     # une image du groupe, un texte sans tracé : ils restent
                            items.append(leaf.item)
                            made[leaf.item.id] = [leaf]
                        elif id(leaf.source) in origin:
                            made[origin[id(leaf.source)]] = [leaf]
                L.items = items
        for left in by.values():                         # un objet choisi dans un groupe : au calque actif
            home.items.extend(left)
        self._ops_follow(before, made, lost=True)
        self.canvas.invalidate()
        self.canvas.select(new)
        self._on_doc_changed()
        msg = [tr('Décalages enchaînés : {0}').format(OC.label(steps, tr('puis')))]
        msg += [tr('étape {0} : {1} morceau(x) disparu(s)').format(k, n) for k, n in res['lost'].items()]
        if res['joined']:
            msg.append(tr('{0} contours qui se croisaient, réunis en {1}').format(res['joined'], res['into']))
        self.statusBar().showMessage(' ; '.join(msg), 10000)
        return True

    def offset_selection(self, v: dict) -> None:
        """Décaler la sélection. Une forme sans résultat (décalage trop grand) reste telle quelle : elle ne disparaît pas.
        `union` (d'office) : les décalages qui se croisent sont réunis, à chaque distance et pour un même outil
        (`pathops.crossing_groups` ; l'un dans l'autre, ils restent séparés)."""
        shapes = self._selected_shapes()
        s = self.settings
        s.setValue('decalage/distance', v['distance'])
        s.setValue('decalage/jonction', v['join'])
        s.setValue('decalage/garder', bool(v['keep']))
        s.setValue('decalage/dernier', bool(v.get('last_only')))
        union = bool(v.get('union', True))
        s.setValue('decalage/reunir', union)
        from ...core import parallel
        from ..progress import Cancelled, run
        fit = self.points_tolerance()                    # points minimaux (F10 › Dessin) ; 0 : coupé

        def work():
            # un tracé à la fois ; un long travail (milliers d'objets) passe sur plusieurs processus
            from ...core import workers
            dists = [v['distance'] * k for k in range(1, v['count'] + 1)]
            if v.get('last_only'):
                dists = dists[-1:]
            res = workers.adaptive_map(parallel.offset_job, [(s.path, dists, v['join']) for s in shapes])
            # rang du décalage (les distances croissent : un retrait vide laisse vides les suivants), outil, tracé
            out = [(k, s.tool, p, i) for i, (s, (paths, _e, _a)) in enumerate(zip(shapes, res))
                   for k, p in enumerate(paths)]
            joined = into = 0
            if union:
                # par distance et par outil, morceau par morceau (même règle que les décalages enchaînés)
                from ...core import offsetchain
                kept, joined, into = offsetchain.unite([((k, tool), p, i) for k, tool, p, i in out])
                out = [(k, tool, p, i) for (k, tool), p, i in kept]
            from ...core import curvefit                  # le moins de nœuds possible : droites, arcs exacts, Bézier
            fitted = curvefit.minimal_paths([p for _k, _t, p, _i in out], fit)
            alone = [i for *_x, i in out] if len(dists) == 1 and not joined else None      # rien de fondu
            return ([Shape(path=q, tool=tool) for (_k, tool, _p, _i), q in zip(out, fitted)], alone,
                    sum(r[1] for r in res), sum(r[2] for r in res),
                    [s for s, r in zip(shapes, res) if not r[0]], (joined, into))
        try:
            new, alone, exact, approx, failed, (joined, into) = run(self, tr('Décaler'), work)
        except Cancelled:
            return
        if not new:
            QMessageBox.warning(self, tr('Décaler'), tr('Aucun contour n\'a pu être créé : le décalage est trop grand pour '
                                                        'cette forme, ou elle est trop fine.'))
            return
        none = {id(x) for x in failed}
        leaves = self._selected_leaves()
        used = {id(leaf) for leaf, x in zip(leaves, shapes) if id(x) not in none}
        from ...core import cleanup
        doubled = sum(cleanup.dedupe([x], 0.01)[1] for x in shapes)     # avant : `shapes` peut quitter le dessin
        self._replace_selection(new, keep=v['keep'], used=used, one=alone and [leaves[i] for i in alone])
        if failed:
            self.statusBar().showMessage(tr('{0} forme(s) sans décalage possible, laissées telles quelles')
                                         .format(len(failed)), 8000)
        elif doubled:
            self.statusBar().showMessage(tr('Décalage : {0} contour(s) tracé(s) deux fois, comptés en pair-impair (pas de '
                                            'matière entre eux) ; « Superposés » (à) supprime les doublons')
                                         .format(doubled), 10000)
        elif joined:
            self.statusBar().showMessage(tr('Décalage : {0} contours qui se croisaient, réunis en {1}').format(joined, into),
                                         8000)
        elif approx:
            self.statusBar().showMessage(tr('Décalage : {0} exact(s), {1} approché(s) à 0,01 mm (formes dégénérées)')
                                         .format(exact, approx), 8000)

    def mark_open_contours(self, items: list | None = None) -> int:
        """Ctrl sur Détection des intersections (TypeEdit) : un repère à chaque bout de chaque contour ouvert ; rend leur nombre."""
        items = list(self.canvas.selection) or [it for L in self.canvas.doc.layers if self.canvas.layer_shown(L)
                                                 for it in L.items if it.visible] if items is None else items
        found = [c for leaf in _leaves(items) if (p := item_path(leaf)) for c in p.contours if not c.closed and c.segments]
        self.canvas.cross_marks = [(x, y, 'self') for c in found for x, y in (c.start, c.end)]
        self.canvas.update()
        self.statusBar().showMessage(tr('{0} contour(s) ouvert(s)').format(len(found)) if found else tr('Aucun contour ouvert'), 6000)
        return len(found)

    def intersections(self, exec_dialog: bool = True, method: str | None = None):
        """Points d'intersection de la sélection (sinon du dessin visible),
        repérés sur le plan de travail ; la fenêtre propose la méthode pour
        les supprimer, appliquée aux objets concernés. Rend la fenêtre
        (sans l'ouvrir si `exec_dialog` est faux) ou None. Ctrl : les contours ouverts."""
        if self._ctrl_held():
            self.mark_open_contours()
            return None
        from ...core import intersect as I
        from ..intersections_dialog import IntersectionsDialog
        from ..progress import Cancelled, run
        items = list(self.canvas.selection) or [it for L in self.canvas.doc.layers if self.canvas.layer_shown(L)
                                                 for it in L.items if it.visible]
        if not items:
            self.statusBar().showMessage(tr('Rien à examiner'), 4000)
            return None
        try:
            rep = run(self, tr('Points d\'intersection'), I.find, items)
        except Cancelled:
            return None
        self.canvas.cross_marks = [(c.x, c.y, c.kind) for c in rep.crossings]
        self.canvas.update()
        said = tr('Aucun point d\'intersection') if not rep.count() else ''
        if rep.skipped:                                  # (avant : pris pour des contours sans boucle)
            said += (' — ' if said else '') + tr('{0} contour(s) de plus de {1} segments : leurs boucles n’ont pas été '
                                                 'cherchées').format(rep.skipped, I.MAX_SEGMENTS)
        if said:
            self.statusBar().showMessage(said, 15000 if rep.skipped else 5000)
        if not rep.count():
            return None
        dlg = IntersectionsDialog(self, rep, self.canvas, self.settings)
        if method is not None:
            dlg.set_method(method)
        if not exec_dialog:
            return dlg
        if dlg.exec():
            self.apply_intersections(rep, dlg.method(), dlg.limit.value())
        dlg.deleteLater()
        return None

    def apply_intersections(self, rep, method: str, limit: float) -> int:
        """Méthode `method` (core.intersect.METHODS) sur les formes des
        objets où il y a des intersections ; rend le nombre de points restants."""
        from ...core import intersect as I
        kinds = {'loops': ('self',), 'union': ('objets',), 'outer': ('objets', 'contours'),
                 'dedupe': ('doublon',)}.get(method, ('self', 'contours', 'objets'))
        targets = []
        spared, shut = False, {id(it) for L in self.canvas.doc.layers for it in L.items if L.locked or it.locked}
        for c in rep.crossings:                            # les objets que la méthode concerne, sauf verrouillés
            if c.kind in kinds and {id(c.a), id(c.b)} & shut:
                spared = True
            elif c.kind in kinds:
                for it in (c.a, c.b):
                    if isinstance(it, (Shape, Group, Text)) and all(it is not t for t in targets):
                        targets.append(it)
        if not targets:
            if spared:
                self.statusBar().showMessage(tr('Aucun objet à reprendre : ceux de ces points sont verrouillés.'), 6000)
            return rep.count()
        self.canvas.select(targets)
        shapes = self._selected_shapes()
        if not shapes:
            return rep.count()
        new = I.apply(method, shapes, limit=limit)
        fit = self.points_tolerance() if method in ('normalize', 'nonzero', 'union', 'outer') else 0.0
        if fit > 0 and new:                              # points minimaux (F10 › Dessin)
            from ...core import curvefit
            from ..progress import Cancelled, run
            try:
                for x, q in zip(new, run(self, tr('Points d\'intersection'), curvefit.minimal_paths,
                                         [x.path for x in new], fit)):
                    x.path = q
            except Cancelled:                            # annulé : les tracés tels que calculés
                pass
        self._replace_selection(new, one=None if method in ('union', 'outer', 'dedupe') else self._selected_leaves())
        left = sum(1 for c in I.find(new).crossings if c.kind in kinds)
        self.canvas.cross_marks = []
        self.canvas.update()
        self.statusBar().showMessage(tr('{0} : {1} point(s) d\'intersection restant(s)').format(
            tr(I.METHODS[method]), left), 6000)
        return left

    def remove_intersections(self) -> None:
        """Croisements des contours fermés retirés ; un contour ouvert reste ouvert, tel quel."""
        from ...core import intersect as I
        shapes = self._selected_shapes()
        if shapes:
            self._replace_selection([Shape(path=I.normalized(s.path), tool=s.tool) for s in shapes],
                                    one=self._selected_leaves())

    def _with_result(self, new: list) -> set:
        """`new` : une forme par objet pris (`_selected_leaves`) ; les id() de ceux dont il reste un tracé : les autres
        restent dans le dessin."""
        return {id(leaf) for leaf, s in zip(self._selected_leaves(), new) if s.path.contours}

    def _each_path(self, title: str, fn, shapes: list) -> list | None:
        """Une forme par forme de `shapes`, son tracé passé par `fn`, dans le fil de calcul ; None : annulé."""
        from ...core import progress as P

        def work():
            out = []
            for k, s in enumerate(shapes):
                P.step(k, len(shapes))
                out.append(Shape(path=fn(s.path), tool=s.tool))
            return out
        return self._tracked(title, work)

    def var_stroke(self, params: dict | None = None) -> list:
        """Traits choisis remplacés par des bandes de largeur variable."""
        from ...core import varstroke as VS
        shapes = self._selected_shapes()
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des traits.'), 5000)
            return []
        p = self._ask('var_stroke', tr('Largeur variable'),
                      [('profile', str, 'effile', tr('Profil')), ('w_start', float, 0.0, tr('Largeur au départ (mm)')),
                       ('w_end', float, 2.0, tr('Largeur à l\'arrivée (profils tout faits : la plus grande) (mm)')),
                       ('waves', int, 4, tr('Ondulé : nombre d\'ondes'))],
                      choices={'profile': [('lineaire', tr('De la largeur de départ à celle d\'arrivée')),
                                           ('effile', tr('Effilé aux deux bouts')), ('ondule', tr('Ondulé')),
                                           ('pointe_debut', tr('Pointe au départ')), ('pointe_fin', tr('Pointe à l’arrivée')),
                                           ('pincement', tr('Pincé au milieu')), ('goutte', tr('Goutte')),
                                           ('vague', tr('Vague'))]}, params=params)
        if p is None:
            return []
        spec = VS.VarStrokeSpec(profile=p['profile'], w_start=float(p['w_start']), w_end=float(p['w_end']),
                                waves=int(p['waves']))
        new = self._each_path(tr('Largeur variable'), lambda q: VS.var_stroke(q, spec), shapes)
        if new is None:
            return []
        used = self._with_result(new)
        new = [s for s in new if s.path.contours]
        if new:
            self._replace_selection(new, used=used)
        return new

    def nib_stroke(self, params: dict | None = None) -> list:
        """Traits choisis remplacés par ce que trace une plume plate ou elliptique."""
        from ...core import varstroke as VS
        shapes = self._selected_shapes()
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des traits.'), 5000)
            return []
        p = self._ask('nib_stroke', tr('Plume calligraphique'),
                      [('width', float, 3.0, tr('Largeur de la plume (mm)')),
                       ('angle', float, 30.0, tr('Angle de la plume (°)')),
                       ('ratio', float, 0.1, tr('Épaisseur de la plume (part de sa largeur, 0 : plate, 1 : ronde)'))], params=params)
        if p is None:
            return []
        new = self._each_path(tr('Plume calligraphique'), lambda q: VS.nib_stroke(
            q, float(p['width']), float(p['angle']), float(p['ratio'])), shapes)
        if new is None:
            return []
        used = self._with_result(new)
        new = [s for s in new if s.path.contours]
        if new:
            self._replace_selection(new, used=used)
        return new

    def stroke_dialog(self, params: dict | None = None) -> list:
        """Contour du trait (TypeEdit : Couteaux) : du filaire, un contour fermé. Le rayon est la moitié de l'épaisseur.
        Coins et bouts arrondis : exact (arcs concentriques, Bézier à 0,1 µm), contrôlé contre le calcul natif. Rend les
        objets créés."""
        from ...core import strokehull as EN
        shapes = self._selected_shapes()
        if not shapes:
            return []
        p = self._ask('couteaux', tr('Contour du trait'),
                      [('radius', float, 0.5, tr('Rayon (la moitié de l\'épaisseur, mm)')),
                       ('corner', str, 'arrondi', tr('Coins')),
                       ('end', str, 'arrondi', tr('Début et fin')),
                       ('keep', bool, False, tr('Conserver les courbes d\'origine')),
                       ('envelope', str, 'aucune', tr('Créer une enveloppe')),
                       ('margin', float, 1.0, tr('Marge de l\'enveloppe (mm)'))],
                      choices={'corner': [('aigu', tr('Aigus')), ('chanfrein', tr('Chanfreinés')), ('arrondi', tr('Arrondis'))],
                               'end': [('plat', tr('Plats')), ('arrondi', tr('Arrondis'))],
                               'envelope': [('aucune', tr('Aucune')), ('rectangle', tr('Rectangulaire')),
                                            ('cercle', tr('Circulaire')), ('convexe', tr('Convexe')),
                                            ('concave', tr('Concave'))]},
                      params=params)
        if p is None:
            return []
        if abs(float(p['radius'])) < 1e-9:
            self.statusBar().showMessage(tr('Rayon nul : rien à faire.'), 5000)
            return []
        new = self._each_path(tr('Contour du trait'), lambda q: EN.stroke(q, float(p['radius']), p['corner'], p['end']),
                              shapes)
        if new is None:
            return []
        used = self._with_result(new)
        new = [s for s in new if s.path.contours]
        if not new:
            self.statusBar().showMessage(tr('Le contour du trait est vide.'), 5000)
            return []
        hull = []
        if p['envelope'] != 'aucune':
            ink = geom.Path([c for s in new for c in s.path.contours])
            hull = [Shape(path=EN.envelope(ink, p['envelope'], float(p['margin'])), tool=new[0].tool)]
        if p['keep']:
            self.push_undo()
            layer = self.canvas.doc.active_layer
            for s in new + hull:
                layer.items.append(s)
            self.canvas.invalidate()
            self.canvas.select(new + hull)
            self._on_doc_changed()
        else:
            self._replace_selection(new + hull, used=used)
        return new + hull

    def corner_dialog(self, kind: str) -> None:
        from ...core import geom as G
        from ..dialogs import CornerDialog
        tool = self.canvas.tool_obj
        dlg = CornerDialog(self, kind, float(self.settings.value(f'coins/{kind}', 2.0)))
        if not dlg.exec():
            return
        size = dlg.value()
        self.settings.setValue(f'coins/{kind}', size)
        if abs(size) < 1e-9:
            return
        if kind == 'fillet':
            self.canvas.fillet_radius = abs(size)            # aussi le rayon du raccord entre deux traits
        elif kind == 'chamfer':
            self.canvas.chamfer_size = size
        if type(tool).__name__ == 'NodeTool' and tool.shape() is not None and tool.sel:
            sh = tool.shape()
            cs = list(sh.path.contours)
            for ci in {c for c, _ in tool.sel}:
                only = set()
                c = cs[ci]
                for _, k in (x for x in tool.sel if x[0] == ci):
                    only.add(k if c.closed else k - 1)
                cs[ci] = G.corner_contour(c, size, kind, only)
            if G.Path(cs) == sh.path:
                return                                   # aucun coin à traiter : pas de pas d'annulation vide
            self.push_undo()
            sh.path = G.Path(cs)
            tool.sel.clear()
            self.canvas.invalidate([sh])
            self._on_doc_changed()
            return
        shapes = self._selected_shapes(convert_text=False)
        if shapes:
            self._replace_selection([Shape(path=G.Path([G.corner_contour(c, size, kind) for c in s.path.contours]),
                                           tool=s.tool) for s in shapes], one=shapes)

    def select_all(self) -> None:
        """Tout sélectionner ; en Mode Point, tous les points de la forme active."""
        tool = self.canvas.tool_obj
        if type(tool).__name__ == 'NodeTool' and tool.shape() is not None:
            n = tool.select_all_nodes()
            self.statusBar().showMessage(tr('{0} point(s) sélectionné(s)').format(n), 3000)
            return
        self.canvas.select_all()

    def node_delete(self) -> None:
        tool = self.canvas.tool_obj
        if type(tool).__name__ == 'NodeTool':
            tool.delete_selected()

    def node_add(self) -> bool:
        """« Ajouter un point » de TypeEdit : là où l'on a cliqué sur le contour, en Mode Point."""
        tool = self.canvas.tool_obj
        if type(tool).__name__ == 'NodeTool' and tool.add_marked():
            self._on_doc_changed()
            return True
        self.statusBar().showMessage(tr('Mode Point : cliquez d\'abord sur le contour, là où ajouter le point'), 6000)
        return False

    def simplify_curves(self, params: dict | None = None) -> bool:
        """« Simplifier la courbe » de TypeEdit : moins de points à la précision notée ; Ctrl ou Maj la demande. En Mode Point,
        l'objet en cours ; sinon les objets sélectionnés. Rend vrai si la commande a été exécutée."""
        from ...core import fitcurve
        from ...core.geom import Path as P
        s = self.settings
        tool = self.canvas.tool_obj
        one = tool.shape() if type(tool).__name__ == 'NodeTool' else None
        if one is None and not self._selected_shapes():
            QMessageBox.information(self, tr('Simplifier'), tr('Sélectionnez au moins un objet.'))
            return False
        precision = float(s.value('simplifier/precision', 0.05))
        if params is not None or self._ctrl_held() or self._shift_held():
            p = self._ask('simplifier', tr('Simplifier'), [('precision', float, precision, tr('Précision (mm)'))], params=params)
            if p is None:
                return False
            precision = max(1e-4, float(p['precision']))
            s.setValue('simplifier/precision', precision)
        corner = float(s.value('approximation/angle', 35.0))
        if one is None:
            self._fit_selection(tr('Simplifier'), lambda path: fitcurve.approximate(path, precision, corner, True))
            return True
        before = one.path.segment_count()
        new = P(list(fitcurve.approximate(one.path, precision, corner, True).contours))
        if new == one.path:                              # rien à simplifier : pas de pas d'annulation vide
            msg = tr('{0} : {1} segment(s) → {2}').format(tr('Simplifier'), before, before)
            self.statusBar().showMessage(msg, 6000)
            return True
        self.push_undo()
        one.path = new
        tool.sel.clear()
        tool.hsel.clear()
        tool.mark = None
        self.canvas.invalidate([one])
        self.canvas.update()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} : {1} segment(s) → {2}').format(tr('Simplifier'), before, one.path.segment_count()), 6000)
        return True

    def refine_curves(self) -> None:
        """« Affiner la courbe » de TypeEdit : en Mode Point, l'objet en
        cours ; sinon les objets sélectionnés."""
        from ...core import nodes as N
        from ...core.geom import Path as P
        tool = self.canvas.tool_obj
        if type(tool).__name__ == 'NodeTool' and tool.shape() is not None:
            sh = tool.shape()
            self.push_undo()
            sh.path = P([N.refine(c) for c in sh.path.contours])
            tool.sel.clear()
            self.canvas.invalidate([sh])
            self.canvas.update()
            self._on_doc_changed()
            return
        self._fit_selection(tr('Affiner'), lambda p: P([N.refine(c) for c in p.contours]))

    def node_portion(self, kind: str) -> None:
        """« Transformer en segment » / « en angle » de TypeEdit : deux
        points d'un même contour sélectionnés en Mode Point ; la portion la
        plus courte entre eux (Maj : l'autre)."""
        from PySide6.QtWidgets import QApplication
        from ...core import nodes as N
        from ...core.geom import Path as P
        tool = self.canvas.tool_obj
        if (type(tool).__name__ != 'NodeTool' or tool.shape() is None or len(tool.sel) != 2
                or len({ci for ci, _k in tool.sel}) != 1):
            QMessageBox.information(self, tr('Mode Point'), tr('En Mode Point, sélectionnez deux points d\'un même contour.'))
            return
        (ci, a), (_ci, b) = sorted(tool.sel)
        other = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        sh = tool.shape()
        cs = list(sh.path.contours)
        c = {'segment': N.to_segment, 'arc': N.to_arc}.get(kind, N.to_angle)(cs[ci], a, b, other)
        if c == cs[ci]:
            return
        self.push_undo()
        cs[ci] = c
        sh.path = P(cs)
        tool.sel.clear()
        self.canvas.invalidate([sh])
        self.canvas.update()
        self._on_doc_changed()

    def node_project(self, kind: str) -> None:
        """Projections de TypeEdit : les points sélectionnés en Mode Point
        iront sur le repère (guide ou contour) cliqué ensuite."""
        tool = self.canvas.tool_obj
        if type(tool).__name__ != 'NodeTool' or tool.shape() is None or not tool.sel:
            QMessageBox.information(self, tr('Mode Point'), tr('En Mode Point, sélectionnez des points.'))
            return
        tool.pending = kind
        self.statusBar().showMessage(tr('Cliquez sur le repère : un guide ou un contour'), 10000)

    def node_break(self) -> None:
        from ...core import nodes as N
        from ...core.geom import Path as P
        tool = self.canvas.tool_obj
        if type(tool).__name__ != 'NodeTool' or tool.shape() is None or not tool.sel:
            QMessageBox.information(self, tr('Couper'), tr('En Mode Point, sélectionnez un ou plusieurs points.'))
            return
        sh = tool.shape()
        cs = list(sh.path.contours)
        for ci in sorted({ci for ci, _k in tool.sel}, reverse=True):      # du dernier au premier : les indices restent bons
            cs[ci:ci + 1] = N.break_many(cs[ci], [k for i, k in tool.sel if i == ci])
        if P(cs) == sh.path:
            return                                       # le bout d'un contour ouvert : rien à couper, pas de pas vide
        self.push_undo()
        sh.path = P(cs)
        tool.sel.clear()
        self.canvas.invalidate([sh])
        self._on_doc_changed()

    def node_start(self) -> None:
        """Point de départ (touche O, TypeEdit) : en Mode Point, le point sélectionné devient le départ de son
        contour, et celui de l'usinage (TE, page 693) — contour ouvert : une de ses extrémités (demande du 18/11 soir) ;
        hors du Mode Point, l'outil Point de départ à la souris."""
        from ...core import nodes as N
        tool = self.canvas.tool_obj
        if type(tool).__name__ != 'NodeTool':
            self.set_tool('start_point')
            return
        if tool.shape() is None or len(tool.sel) != 1:
            QMessageBox.information(self, tr('Point de départ'), tr('En Mode Point, sélectionnez un seul point.'))
            return
        sh = tool.shape()
        (ci, k), = tool.sel
        if not self.set_contour_start(sh, ci, k):
            QMessageBox.information(self, tr('Point de départ'),
                                    tr('Le contour est ouvert : son départ est l\'une de ses extrémités — '
                                       'sélectionnez-en une.'))
            return
        c = sh.path.contours[ci]
        tool.sel.clear()
        tool.sel.add((ci, N.node_count(c) - 1 if c.closed else 0))
        tool.hsel.clear()                                # (les segments ont tourné : d'autres poignées)

    def set_contour_start(self, sh, ci: int, k: int) -> bool:
        """Le nœud `k` du contour `ci` de la forme devient son départ, et celui de l'usinage : contour fermé — même
        forme, même sens ; ouvert — `k` doit être une extrémité, le sens est retourné s'il le faut. Le point est retenu
        sur la forme (un seul par contour). Un pas d'annulation ; False : `k` n'est pas un départ possible."""
        import math
        from ...core import nodes as N
        cs = list(sh.path.contours)
        c = cs[ci]
        if not c.segments:
            return False
        if c.closed:
            new = N.set_start(c, k)
        else:
            n = N.node_count(c)
            if k not in (0, n - 1):
                return False
            new = c.reversed() if k == n - 1 else c
        was = sh.extra
        cs[ci] = new
        if new.closed:
            pts = [s.start for s in new.segments]
            kept = [p for p in (sh.extra or {}).get('start_xy', []) if not any(math.dist(p[:2], q[:2]) < 1e-6 for q in pts)]
            sh.extra = dict(sh.extra or {}, start_xy=kept + [list(new.segments[0].start[:2])])
        else:                                            # un trait : ses deux bouts (le sens est celui du dessin)
            a, b = new.segments[0].start[:2], new.segments[-1].end[:2]
            kept = [p for p in (sh.extra or {}).get('open_start', [])
                    if not {(round(p[0], 6), round(p[1], 6)), (round(p[2], 6), round(p[3], 6))}
                    == {(round(a[0], 6), round(a[1], 6)), (round(b[0], 6), round(b[1], 6))}]
            sh.extra = dict(sh.extra or {}, open_start=kept + [[a[0], a[1], b[0], b[1]]])
        extra, sh.extra = sh.extra, was
        if new == c and extra == (was or {}):
            return True                                  # déjà le départ, déjà retenu : pas de pas d'annulation vide
        self.push_undo()
        sh.path, sh.extra = geom.Path(cs), extra
        self.canvas.invalidate([sh])
        self._on_doc_changed()
        return True

    def node_edit(self, kind: str) -> None:
        """Mode Point : droite / courbe, lisse / symétrique, alignements, sur
        les points sélectionnés."""
        from ...core import nodes as N
        from ...core.geom import Path as P
        tool = self.canvas.tool_obj
        hsel = getattr(tool, 'hsel', set())
        if type(tool).__name__ == 'NodeTool' and tool.shape() is not None and kind == 'node_line' and hsel:
            # points hors courbe sélectionnés : leur segment devient droite
            sh = tool.shape()
            cs = list(sh.path.contours)
            for ci in {ci for ci, _s, _w in hsel}:
                cs[ci] = N.to_lines(cs[ci], sorted({s for c2, s, _w in hsel if c2 == ci} |
                                                   set(N.segments_between(cs[ci], {k for c2, k in tool.sel
                                                                                   if c2 == ci}))))
            tool.hsel.clear()
            if P(cs) != sh.path:
                self.push_undo()
                sh.path = P(cs)
                self.canvas.invalidate([sh])
                self.canvas.update()
                self._on_doc_changed()
            return
        align = kind in ('node_align_h', 'node_align_v')          # en ou hors courbe (demande du 16/12)
        if align and type(tool).__name__ != 'NodeTool' and self.canvas.selection:
            # Alt+H, Alt+V hors du Mode Point : des objets répartis (demande du 19/12 ; avant, un refus)
            return self.distribute_items('h' if kind == 'node_align_h' else 'v')
        if type(tool).__name__ != 'NodeTool' or tool.shape() is None or not (tool.sel or align and hsel):
            QMessageBox.information(self, tr('Mode Point'), tr('En Mode Point, sélectionnez des points.'))
            return
        sh = tool.shape()
        cs = list(sh.path.contours)
        by_contour: dict[int, set[int]] = {}
        for ci, k in tool.sel:
            by_contour.setdefault(ci, set()).add(k)
        if align and hsel:
            cs, stuck = N.align_points(cs, set(tool.sel), set(hsel), 'h' if kind == 'node_align_h' else 'v',
                                       tool.first_node)
            if stuck:
                self.statusBar().showMessage(tr('{0} point(s) hors courbe laissé(s) en place : aligné(s), ils se '
                                                'confondraient avec un point en courbe').format(stuck), 8000)
        elif kind in ('node_align_h', 'node_align_v', 'node_average'):
            if len(tool.sel) < 2:
                QMessageBox.information(self, tr('Mode Point'), tr('Sélectionnez au moins deux points.'))
                return
            cs = N.align_nodes(cs, set(tool.sel), {'node_align_h': 'h', 'node_align_v': 'v'}.get(kind, 'both'), tool.first_node)
        else:
            for ci, ks in by_contour.items():
                c = cs[ci]
                if kind == 'node_line':
                    c = N.to_lines(c, N.segments_between(c, ks))
                elif kind == 'node_curve':
                    c = N.to_curves(c, N.segments_between(c, ks))
                else:
                    for k in sorted(ks):
                        c = N.smooth_node(c, k, symmetric=kind == 'node_symmetric')
                cs[ci] = c
        if P(cs) == sh.path:
            return
        self.push_undo()
        sh.path = P(cs)
        self.canvas.invalidate([sh])
        self.canvas.update()
        self._on_doc_changed()

    def _node_points(self) -> tuple | None:
        """Mode Point : (outil, forme active, nombre de points choisis) ; None hors du Mode Point ou sans forme."""
        tool = self.canvas.tool_obj
        if type(tool).__name__ != 'NodeTool' or tool.shape() is None:
            return None
        return tool, tool.shape(), len(tool.selected_points())

    def _put_contours(self, sh, cs: list, stuck: int = 0) -> bool:
        """Les contours d'une forme remplacés en un pas d'annulation (rien de changé : pas de pas) ; `stuck` :
        poignées laissées en place, dites dans la barre d'état. Rend vrai si la forme a changé."""
        if stuck:
            self.statusBar().showMessage(tr('{0} point(s) hors courbe laissé(s) en place : aligné(s), ils se '
                                            'confondraient avec un point en courbe').format(stuck), 8000)
        if geom.Path(cs) == sh.path:
            return False
        self.push_undo()
        sh.path = geom.Path(cs)
        self.canvas.invalidate([sh])
        self.canvas.update()
        self._on_doc_changed()
        return True

    def node_align_line(self) -> bool:
        """Alt+J, « Aligner sur 2 points » (demande du 19/12) : les deux premiers points choisis donnent la direction et
        ne bougent pas ; les suivants, en ou hors courbe, viennent sur leur droite à angle droit. Rend vrai si la forme
        a changé."""
        from ...core import nodes as N
        say = lambda text: self._say_kept(text, 9.0)
        got = self._node_points()
        if got is None or got[2] < 3:
            say(tr('Aligner sur 2 points : en Mode Point, choisissez au moins trois points. Les deux premiers donnent '
                   'la direction, les suivants (Maj+clic) viennent sur leur droite.'))
            return False
        tool, sh, n = got
        pair = tool.leading_pair()
        if pair is None:
            say(tr('Aligner sur 2 points : cliquez d’abord les deux points qui donnent la direction, puis ajoutez les '
                   'autres (Maj+clic, Maj+rectangle).'))
            return False
        done = N.project_on_line(list(sh.path.contours), set(tool.sel), set(tool.hsel), *pair)
        if done is None:
            say(tr('Aligner sur 2 points : les deux premiers points sont confondus, ils ne donnent pas de direction.'))
            return False
        cs, stuck = done
        say(tr('{0} point(s) sur la droite des deux premiers').format(n - 2 - stuck))
        return self._put_contours(sh, cs, stuck)

    def _distribute_points(self, kind: str, gap: float | None) -> bool:
        """Répartir H ou V en Mode Point : les points choisis, à pas égaux entre le premier et le dernier, ou à `gap` mm
        l'un de l'autre. Rend faux s'il n'y a pas de points choisis : la commande s'applique alors aux objets."""
        from ...core import nodes as N
        got = self._node_points()
        if got is None or not got[2]:
            return False
        tool, sh, n = got
        if n < (3 if gap is None else 2):
            self.statusBar().showMessage(tr('Répartir : sélectionnez au moins trois points.') if gap is None
                                         else tr('Répartir : sélectionnez au moins deux points.'), 8000)
            return True
        cs, stuck = N.distribute_points(list(sh.path.contours), set(tool.sel), set(tool.hsel),
                                        'h' if kind in ('h', 'hc') else 'v', gap)
        self._say_distributed(gap)
        self._put_contours(sh, cs, stuck)
        return True

    def node_attr(self, kind: str) -> int:
        """Mode Point : points sélectionnés en courbe ('on' : les points hors
        courbe) ou hors courbe ('off' : les points en courbe). Rend le
        nombre de points changés."""
        from ...core import nodes as N
        from ...core.geom import Path as P
        tool = self.canvas.tool_obj
        if type(tool).__name__ != 'NodeTool' or tool.shape() is None:
            QMessageBox.information(self, tr('Mode Point'), tr('En Mode Point, sélectionnez des points.'))
            return 0
        sh = tool.shape()
        cs = list(sh.path.contours)
        n = 0
        if kind == 'on':
            for ci in {ci for ci, _s, _w in tool.hsel}:
                # de la fin vers le début : couper un segment décale les suivants
                for si, w in sorted({(s, w) for c2, s, w in tool.hsel if c2 == ci}, reverse=True):
                    c = N.handle_to_on(cs[ci], si, w)
                    n += c != cs[ci]
                    cs[ci] = c
        else:
            for ci in {ci for ci, _k in tool.sel}:
                for k in sorted({k for c2, k in tool.sel if c2 == ci}, reverse=True):
                    c = N.node_to_off(cs[ci], k)
                    n += c != cs[ci]
                    cs[ci] = c
        if not n:
            self.statusBar().showMessage(tr('Sélectionnez des points hors courbe (petits ronds).') if kind == 'on'
                                         else tr('Sélectionnez des points en courbe (pas les bouts d\'un contour '
                                                 'ouvert).'), 6000)
            return 0
        self.push_undo()
        sh.path = P(cs)
        tool.sel.clear()
        tool.hsel.clear()
        self.canvas.invalidate([sh])
        self.canvas.update()
        self._on_doc_changed()
        return n

    def point_attrs(self, hit, x: float, y: float, on_curve: bool, w: float | None = None) -> bool:
        """Attributs d'un point du Mode Point (TypeEdit) : position X, Y (depuis
        l'origine du dessin), en courbe / hors courbe, poids W d'un contrôle
        de conique (arc : W < 1)."""
        from ...core import nodes as N
        from ...core.geom import Conic, Path as P
        tool = self.canvas.tool_obj
        sh = tool.shape() if type(tool).__name__ == 'NodeTool' else None
        if sh is None:
            return False
        ox, oy = self.canvas.origin
        pt = (x + ox, y + oy)
        cs = list(sh.path.contours)
        ci = hit[1]
        c = cs[ci]
        if hit[0] == 'node':
            k = hit[2]
            c = N.move_node(c, k, pt)
            if not on_curve:
                c = N.node_to_off(c, k)
        else:
            si, which = hit[2], hit[3]
            c = N.move_handle(c, si, which, pt)
            s = c.segments[si]
            if w is not None and isinstance(s, Conic) and w > 0 and abs(w - s.w) > 1e-12:
                segs = list(c.segments)
                segs[si] = Conic(s.p0, s.p1, s.p2, float(w))
                c = type(c)(segs, c.closed)
            if on_curve:
                c = N.handle_to_on(c, si, which)
        if c == cs[ci]:
            return False
        self.push_undo()
        cs[ci] = c
        sh.path = P(cs)
        tool.sel.clear()
        tool.hsel.clear()
        self.canvas.invalidate([sh])
        self.canvas.update()
        self._on_doc_changed()
        return True

    def point_dialog(self, hit) -> bool:
        """Double-clic sur un point en Mode Point : « Attributs du point »."""
        from PySide6.QtWidgets import QDoubleSpinBox, QRadioButton
        from ...core import nodes as N
        from ...core.geom import Conic
        from ..dialogs import _buttons
        tool = self.canvas.tool_obj
        sh = tool.shape() if type(tool).__name__ == 'NodeTool' else None
        if sh is None:
            return False
        c = sh.path.contours[hit[1]]
        if hit[0] == 'node':
            pt, seg = N.node_point(c, hit[2]), None
        else:
            pt, seg = N.handle_point(c, hit[2], hit[3]), c.segments[hit[2]]
        ox, oy = self.canvas.origin
        dlg = QDialog(self)
        from ..fit import release
        release(dlg)                                     # fermée : détruite, pas gardée
        dlg.setWindowTitle(tr('Attributs du point'))
        form = QFormLayout(dlg)
        spins = []
        for lab, v in (('X', pt[0] - ox), ('Y', pt[1] - oy)):
            sb = QDoubleSpinBox()
            sb.setRange(-1e6, 1e6)
            sb.setDecimals(3)
            sb.setSuffix(' mm')
            sb.setValue(v)
            form.addRow(lab, sb)
            spins.append(sb)
        wsb = None
        if isinstance(seg, Conic):
            wsb = QDoubleSpinBox()
            wsb.setRange(0.01, 100)
            wsb.setDecimals(4)
            wsb.setValue(seg.w)
            wsb.setToolTip(tr('Poids du point de contrôle : 1 = courbe ordinaire, moins de 1 = arc'))
            form.addRow(tr('Poids W'), wsb)
        on = QRadioButton(tr('En courbe'))
        off = QRadioButton(tr('Hors courbe'))
        (on if hit[0] == 'node' else off).setChecked(True)
        form.addRow(on)
        form.addRow(off)
        _buttons(dlg, form)
        if not dlg.exec():
            return False
        return self.point_attrs(hit, spins[0].value(), spins[1].value(), on.isChecked(),
                                wsb.value() if wsb is not None else None)

    def join_contours(self) -> None:
        from ...core import nodes as N
        from ...core.geom import Path as P
        shapes = self._selected_shapes(convert_text=False)
        opens = [(s, c) for s in shapes for c in s.path.contours if not c.closed]
        if len(opens) != 2:
            QMessageBox.information(self, tr('Joindre'), tr('Sélectionnez exactement deux contours ouverts.'))
            return
        j = N.join(opens[0][1], opens[1][1])
        if j is None:
            return
        rest = [c for s in shapes for c in s.path.contours if c is not opens[0][1] and c is not opens[1][1]]
        new = Shape(path=P(rest + [j]), tool=shapes[0].tool)
        self._replace_selection([new], into=new, used={id(s) for s in shapes})

    # --- rogner ---------------------------------------------------------------------------
    @staticmethod
    def _closed_path(item):
        """Le tracé d'un objet fait seulement de contours fermés (forme, forme combinée, groupe), sinon None."""
        leaves = list(_leaves([item]))
        if not leaves or not all(isinstance(s, Shape) and s.path.contours and all(c.closed for c in s.path.contours)
                                 for s in leaves):
            return None
        return geom.Path([c for s in leaves for c in s.path.contours])

    def _frame_in(self, sel: list) -> tuple:
        """(cadre, objets) : le cadre est sélectionné en premier (TypeEdit) ; si le premier n'est pas fermé, c'est le dernier."""
        if len(sel) >= 2:
            if self._closed_path(sel[0]) is not None:
                return sel[0], sel[1:]
            if self._closed_path(sel[-1]) is not None:
                return sel[-1], sel[:-1]
        return None, sel

    def _cut_options(self, keep_inside: bool) -> tuple | None:
        """Ctrl sur Rogner ou Poinçonner (TypeEdit) : (type, garder le cadre) ; sans Ctrl, le type standard, cadre gardé."""
        if not self._ctrl_held():
            return 'standard', True
        from dataclasses import dataclass

        from ..dialogs import ParamsDialog
        key = 'rogner' if keep_inside else 'poinconner'
        st = self.settings

        @dataclass
        class P:
            mode: str = str(st.value(f'{key}/type', 'standard'))
            keep: bool = st.value(f'{key}/garder', 'true') in (True, 'true')
        if keep_inside:
            title = tr('Type de rognage')
            modes = [('standard', tr('Recadrage standard')), ('strict', tr('Supprimer les éléments touchant le cadre')),
                     ('touching', tr('Conserver les éléments touchant le cadre'))]
        else:
            title = tr('Type de perforage')
            modes = [('standard', tr('Perforage standard')), ('strict', tr('Supprimer les éléments touchant le cadre')),
                     ('touching', tr('Conserver les éléments touchant le cadre'))]
        dlg = ParamsDialog(self, title, P(), {'mode': tr('Type'), 'keep': tr('Conserver le cadre')}, choices={'mode': modes})
        if not dlg.exec():
            return None
        p = dlg.result_params()
        st.setValue(f'{key}/type', p.mode)
        st.setValue(f'{key}/garder', bool(p.keep))
        return p.mode, bool(p.keep)

    def clip_items(self) -> None:
        """Rogner : le cadre est l'objet fermé sélectionné en premier, ou en dernier (sa forme exacte, pas sa boîte), sinon
        la plaque. Traits coupés sans ajouter de bord, surfaces (remplies, textes) intersectées. Ctrl : le type de rognage."""
        from ...core import clip as CL
        doc = self.canvas.doc
        sel = list(self.canvas.selection)
        frame, targets = self._frame_in(sel)
        if frame is not None:
            options = self._cut_options(True)
            if options is None:
                return None
            return self._region_cut(targets, frame, keep_inside=True, mode=options[0], keep_frame=options[1])
        if doc.plate is not None:
            pl = doc.plate
            box = (pl.x, pl.y, pl.x + pl.width, pl.y + pl.height)
            targets = sel or [it for L in doc.layers if self.canvas.layer_shown(L) and not L.locked
                              for it in L.items if it.visible and not it.locked]
        else:
            QMessageBox.information(self, tr('Rogner'), tr('Il faut une plaque, ou un cadre fermé sélectionné en dernier.'))
            return
        changed = removed = 0

        def cut(it):
            nonlocal changed, removed
            b = it.bbox()
            if b and box[0] <= b[0] and box[1] <= b[1] and b[2] <= box[2] and b[3] <= box[3]:
                return it                                    # entièrement dedans
            if b and (b[2] < box[0] or b[0] > box[2] or b[3] < box[1] or b[1] > box[3]):
                removed += 1
                return None                                  # entièrement dehors
            if isinstance(it, Group):
                ch = [x for x in (cut(c) for c in it.children) if x is not None]
                if not ch:
                    return None
                g = copy.copy(it)
                g.children = ch
                return g
            if isinstance(it, Shape):
                p = CL.clip_regions(it.path, box) if it.filled else CL.clip_strokes(it.path, box)
                changed += 1
                if not p.contours:
                    return None
                s = copy.copy(it)
                s.path = p
                return s
            if isinstance(it, Text) and it.outline:
                changed += 1
                p = CL.clip_regions(it.outline, box)
                return Shape(path=p, filled=True, tool=it.tool) if p.contours else None
            return it                                        # images : laissées telles quelles
        rep = {}
        for it in targets:
            r = cut(it)
            rep[id(it)] = [r] if r is not None else []
        if not changed and not removed:
            self.statusBar().showMessage(tr('Rien ne dépasse.'), 4000)
            return
        self.push_undo()
        out = self._replace_in_layers(targets, rep)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        msg = tr('{0} objet(s) rogné(s), {1} retiré(s)').format(changed, removed)
        if len(sel) >= 2:                                # plusieurs objets, aucun fermé : ce n'est peut-être pas ce qu'on voulait
            msg = tr('Pas de cadre fermé dans la sélection : rogné à la plaque.') + ' ' + msg
        self.statusBar().showMessage(msg, 8000)

    def _double_line_params(self):
        from dataclasses import dataclass
        from ..dialogs import ParamsDialog
        s = self.settings

        @dataclass
        class Spec:
            width: float = float(s.value('trait_double/largeur', 1.0))
            ends: str = str(s.value('trait_double/bouts', 'open'))
        spec = Spec()
        if spec.ends not in ('open', 'butt', 'round'):
            spec.ends = 'open'
        dlg = ParamsDialog(self, tr('Trait double'), spec, {'width': tr('Écartement (mm)'), 'ends': tr('Bouts')},
                           choices={'ends': [('open', tr('Ouverts (deux traits)')), ('butt', tr('Fermés (droits)')),
                                             ('round', tr('Fermés (ronds)'))]})
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        spec.width = max(1e-3, abs(spec.width))
        s.setValue('trait_double/largeur', spec.width)
        s.setValue('trait_double/bouts', spec.ends)
        return spec

    def double_line_dialog(self) -> None:
        from ...core import parallel
        if not self._selected_shapes():
            QMessageBox.information(self, tr('Trait double'), tr('Sélectionnez au moins un objet.'))
            return
        spec = self._double_line_params()
        if spec is not None:
            self._fit_selection(tr('Trait double'), lambda p: parallel.double_line(p, spec.width, spec.ends))

    def dash_dialog(self) -> list | None:
        """Pointillés : les traits sélectionnés en tirets d'un type de trait."""
        from ..dash_dialog import DashDialog
        if not self._selected_shapes():
            QMessageBox.information(self, tr('Pointillés'), tr('Sélectionnez au moins un objet.'))
            return None
        dlg = DashDialog(self, self.settings)
        if not dlg.exec():
            return None
        return self.dash_selection(**dlg.values())

    def dash_selection(self, pattern, scale: float = 1.0, fit: bool = True, dot: float = 0.0,
                       keep: bool = False) -> list:
        """Formes sélectionnées en tirets (`core.linetypes`), à leur place ;
        `keep` : les traits d'origine restent. Annulable."""
        from ...core import linetypes as LT
        shapes = self._selected_shapes()
        dashed = self._each_path(tr('Pointillés'), lambda q: LT.dash_path(q, pattern, scale, fit, dot), shapes)
        if dashed is None:                               # annulé
            return []
        out, used = [], set()
        for leaf, s, done in zip(self._selected_leaves(), shapes, dashed):
            path = done.path
            if not path.contours:
                continue
            used.add(id(leaf))
            c = s.clone()
            c.path = path
            c.filled = False                                 # des traits ouverts : plus de remplissage
            out.append(c)
        if not out:
            return []
        self._replace_selection(out, keep=keep, used=used)
        self.statusBar().showMessage(tr('Pointillés : {0} tiret(s) ou point(s)').format(
            sum(len(c.path.contours) for c in out)), 8000)
        return out

    def explode_items(self) -> None:
        """Décomposer : un trait par segment."""
        from ...core import combine as C
        shapes = self._selected_shapes()
        if not shapes:
            QMessageBox.information(self, tr('Décomposer'), tr('Sélectionnez au moins un objet.'))
            return
        from ...core import memory, progress
        from ...core.document import new_id

        def split(entry=None) -> tuple:
            """Les traits de chaque forme et, avec `entry`, leurs chemins d'affichage (et leurs cadres) d'avance."""
            rep, ready = {}, []
            with memory.bulk():                          # (des dizaines de milliers de traits neufs)
                for s in shapes:
                    progress.check()
                    parts = []
                    for p in C.explode(s.path):
                        c = copy.copy(s)
                        c.id = new_id()                  # un trait, un objet (l'opération FAO de la forme les suit)
                        c.extra = dict(s.extra)
                        c.path = p
                        c.filled = False
                        parts.append(c)
                        if entry is not None:
                            p.bbox()
                            ready.append(entry(p))
                    rep[id(s)] = parts
            return rep, ready
        ready = []
        if sum(s.path.segment_count() for s in shapes) > 5000:       # un gros dessin : dans un fil, avec Annuler
            from ..canvas import display_entry
            from ..progress import Cancelled, run
            try:
                rep, ready = run(self, tr('Décomposer'), split, display_entry)
            except Cancelled:
                return
        else:
            rep = split()[0]
        if all(len(rep[id(s)]) == 1 and C.same_shape(s, rep[id(s)][0]) for s in shapes):      # déjà un trait chacun
            self.statusBar().showMessage(tr('Rien à changer.'), 4000)
            return
        self.push_undo()
        out = self._replace_in_layers(shapes, rep)
        self.canvas.keep_entries(ready)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} trait(s)').format(len(out)), 5000)

    def remove_contours_dialog(self) -> None:
        from dataclasses import dataclass
        from ...core import combine as C
        from ..dialogs import ParamsDialog
        if not self._selected_shapes():
            QMessageBox.information(self, tr('Supprimer des contours'), tr('Sélectionnez au moins un objet.'))
            return
        s = self.settings

        @dataclass
        class Spec:
            mode: str = str(s.value('contours/mode', 'holes'))
            min_size: float = float(s.value('contours/taille', 1.0))
        spec = Spec()
        if spec.mode not in ('holes', 'outer', 'small'):
            spec.mode = 'holes'
        dlg = ParamsDialog(self, tr('Supprimer des contours'), spec,
                           {'mode': tr('Retirer'), 'min_size': tr('Taille minimale gardée (mm)')},
                           choices={'mode': [('holes', tr('Les trous')), ('outer', tr('Les contours extérieurs')),
                                             ('small', tr('Les contours plus petits que la taille'))]})
        if not dlg.exec():
            return
        v = dlg.result_params()
        s.setValue('contours/mode', v.mode)
        s.setValue('contours/taille', v.min_size)
        self._fit_selection(tr('Supprimer des contours'), lambda p: C.remove_contours(p, v.mode, max(0.0, v.min_size)))

    def blend_dialog(self) -> None:
        """Raccordement de deux traits ouverts sélectionnés."""
        from dataclasses import dataclass
        from ...core import blend
        from ..dialogs import ParamsDialog
        sel = [s for s in self.canvas.selection if isinstance(s, Shape)]
        if len(sel) != 2 or len(self.canvas.selection) != 2 \
                or any(len(s.path.contours) != 1 or s.path.contours[0].closed for s in sel):
            QMessageBox.information(self, tr('Raccordement'), tr('Sélectionnez deux traits ouverts (un contour chacun).'))
            return

        @dataclass
        class Spec:
            radius: float = float(self.settings.value('raccordement/rayon', 2.0))
        dlg = ParamsDialog(self, tr('Raccordement'), Spec(), {'radius': tr('Rayon (mm, 0 = coin vif)')})
        if not dlg.exec():
            return
        r = max(0.0, dlg.result_params().radius)
        self.settings.setValue('raccordement/rayon', r)
        res = blend.blend_paths(sel[0].path, sel[1].path, r)
        if res is None:
            QMessageBox.information(self, tr('Raccordement'), tr('Ces deux traits ne peuvent pas être raccordés avec ce rayon.'))
            return
        new = copy.copy(sel[0])
        new.path = res
        out = self._joined(sel, new)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def _joined(self, sel: list, new) -> list:
        """`new`, copie du premier trait de `sel` où les autres sont fondus, à sa place. Une opération qui ne les visait
        pas tous ne doit pas usiner le reste : `new` reçoit alors un autre identifiant (19/12)."""
        from ...core.combine import traced
        from ...core.document import new_id
        if not self._ops_whole(sel):
            new.id = new_id()
        self.push_undo()
        return self._replace_in_layers(sel, {id(sel[0]): [new]}, {new.id: traced(sel)})

    def blend_curve_dialog(self, params: dict | None = None) -> list:
        """Raccord en courbe (core.blend.bridge) : un ou deux traits ouverts
        sélectionnés (un contour chacun) ; joints en un seul tracé (fermé
        pour un trait seul) ou courbe à part. Annulable ; rend les objets."""
        from ...core import blend
        sel = [s for s in self.canvas.selection if isinstance(s, Shape)]
        if not 1 <= len(sel) <= 2 or len(self.canvas.selection) != len(sel) \
                or any(len(s.path.contours) != 1 or s.path.contours[0].closed for s in sel):
            QMessageBox.information(self, tr('Raccord en courbe'),
                                    tr('Sélectionnez un ou deux traits ouverts (un contour chacun).'))
            return []
        p = self._ask('raccord_courbe', tr('Raccord en courbe'),
                      [('smooth', bool, False, tr('Lisse (courbure nulle aux bouts) plutôt que tangent')),
                       ('join', bool, True, tr('Joindre en un seul tracé'))], params=params)
        if p is None:
            return []
        got = blend.bridge(sel[0].path.contours[0], sel[1].path.contours[0] if len(sel) == 2 else None,
                           bool(p['smooth']))
        if got is None:
            QMessageBox.information(self, tr('Raccord en courbe'),
                                    tr('Pas de raccord : les bouts se touchent déjà (Joindre) ou le trait est droit.'))
            return []
        curve, joined = got
        if not p['join']:
            new = Shape(path=geom.Path([curve]), tool=sel[0].tool)
            self._add_items([new])
            return [new]
        new = copy.copy(sel[0])
        new.path = geom.Path([joined])
        out = self._joined(sel, new)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        return out
