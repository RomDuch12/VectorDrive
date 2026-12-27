"""Fenêtre principale : cotes.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `DimsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtWidgets import QDockWidget, QMessageBox

from ...core import geom
from ...core.document import Group
from ..canvas import _leaves
from ...i18n import tr


class DimsMixin:
    """Méthodes de la fenêtre principale : cotes."""

    def dim_options(self, *, exec_dialog: bool = True):
        """Options de cotation : de la cote sélectionnée, sinon des
        prochaines cotes (TypeEdit : Ctrl+clic sur l'outil Cote)."""
        from ...core import dims
        sel = self.canvas.selection
        if len(sel) == 1 and dims.dim_of(sel[0]) is not None:
            return self.edit_dim(sel[0], exec_dialog=exec_dialog)
        return self.dims_settings(exec_dialog=exec_dialog)

    def dims_settings(self, *, exec_dialog: bool = True):
        """Réglages des prochaines cotes (clic droit sur Cote, Coter ou Cotation rapide ; demande du 02/12) :
        flèches, textes, décalages, unités et cotation rapide, gardés dans le profil ; appliqués aussi aux cotes
        sélectionnées si on le coche. `exec_dialog` faux : la fenêtre rendue sans l'attendre (essais)."""
        from ...core import dims
        from .. import dim_dialog as DD
        picked = [g for g in self.canvas.selection if dims.dim_of(g) is not None]
        dlg = DD.DimDialog(self, DD.default_style(self.settings, self.canvas.dim_text),
                           quick=DD.quick_settings(self.settings), apply_count=len(picked),
                           frame=DD.frame_settings(self.settings))
        if not exec_dialog:
            dlg.finished.connect(lambda r, d=dlg: self._dims_settings_done(d, picked) if r else None)
            return dlg
        if dlg.exec():
            self._dims_settings_done(dlg, picked)
        return None

    def _dims_settings_done(self, dlg, picked: list) -> int:
        """Réglages acceptés : ceux changés gardés ; aux cotes `picked` si la case est cochée (annulable). Rend
        leur nombre."""
        from ...core import dims
        from .. import dim_dialog as DD
        st = dlg.style()
        changed = dlg.changed()
        DD.save_changes(self.settings, changed)          # (la hauteur de texte des options n'est pas figée)
        DD.save_quick(self.settings, dlg.quick_changed())    # changés seulement
        DD.save_frame(self.settings, dlg.frame_changed())    # changés seulement (le modèle choisi reste sinon)
        if not picked or dlg.apply_sel is None or not dlg.apply_sel.isChecked():
            return 0
        todo = []
        for g in picked:
            d = dims.dim_of(g)
            if d is not None:
                d.style = DD.restyled(d.style, st, d.kind, changed)
                if dims.drawable(d):                     # une cote que ces réglages rendraient nulle : laissée
                    todo.append((g, d))
        if not todo:                                     # rien de changé : pas d'annulation vide
            return 0
        self.push_undo()
        n = sum(bool(dims.rebuild(g, d)) for g, d in todo)
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} cote(s) mise(s) à jour.').format(n), 5000)
        return n

    def edit_dim(self, g, *, exec_dialog: bool = True, dim=None):
        """Cote posée : ses options (aperçu en direct, annulable)."""
        import copy
        from ...core import dims
        from .. import dim_dialog as DD
        old = dims.dim_of(g)
        if old is None:
            return None
        if dim is not None:
            if not dims.drawable(dim):
                return None
            self.push_undo()
            dims.rebuild(g, dim)
            self.canvas.invalidate()
            self._on_doc_changed()
            return g
        before = (list(g.children), dict(g.extra))

        def preview(d):
            dims.rebuild(g, d)
            self.canvas.invalidate()

        dlg = DD.DimDialog(self, old.style, dim=old, on_change=preview)

        def done(result):
            g.children, g.extra = before
            if result:
                d = dlg.value()
                if not dims.drawable(d):                 # un type qui rend la cote nulle : rien changé, dit
                    self.canvas.invalidate()
                    QMessageBox.information(self, tr('Cote'), tr('Ces réglages rendent la cote nulle : elle reste '
                                                                 'telle quelle.'))
                    return
                self.push_undo()
                dims.rebuild(g, d)
                own = d.kind == 'radiale' and 'text_pos' not in dlg.changed()     # position choisie : passe
                keep = ('prefix', 'suffix', 'diameter') + (('text_pos',) if own else ())
                DD.save_style(self.settings, copy.deepcopy(d.style), keep=keep)   # (texte d'un repère, Ø, côté)
                self._on_doc_changed()
            self.canvas.invalidate()
        if not exec_dialog:
            dlg.finished.connect(done)
            return dlg
        done(dlg.exec())
        return g

    def focus_dimensions(self) -> None:
        dock = self.dims.parentWidget()
        while dock is not None and not isinstance(dock, QDockWidget):   # (dans sa zone qui défile, 29/11)
            dock = dock.parentWidget()
        cols = getattr(self, 'columns', None)
        revealed = isinstance(dock, QDockWidget) and dock.isHidden()
        if cols is not None and isinstance(dock, QDockWidget) and dock.isHidden() and not dock.isFloating():
            # aucun panneau latéral ne montre les dimensions (demande du 15/11, 19 h 35) : la colonne qui les
            # contient revient, avec ses panneaux ; puis le panneau lui-même s'il avait été fermé
            side = cols.side(dock) or 'droite'
            self._docks_before_cam = None                # la disposition retenue avant la FAO ne vaut plus
            if not cols.shown(side):
                cols.set_shown(side, True)
            if dock.isHidden():
                cols.show_in(dock, side, True)
        elif isinstance(dock, QDockWidget) and dock.isHidden():
            dock.show()                                  # détaché et fermé : sa fenêtre revient
        if hasattr(dock, 'raise_'):                      # en onglet derrière le panneau FAO : montré
            dock.raise_()
        group = cols.group_of(dock) if cols is not None and isinstance(dock, QDockWidget) else None
        if group is not None:                            # dans un onglet groupe (03/12) : le groupe devant — F2 le
            cols.group_follow(group, front=True)         # laissait derrière l'onglet d'un voisin (09/12)
        from PySide6.QtWidgets import QScrollArea
        area = self.dims.parentWidget()                  # sa zone qui défile (`narrow`, 29/11) : le champ y est montré
        while area is not None and not isinstance(area, QScrollArea) and area is not dock:
            area = area.parentWidget()

        def field():
            f = self.dims.fields['x' if self.dims.points() else 'w']     # Mode Point : sa position
            f.setFocus()
            f.selectAll()
            if isinstance(area, QScrollArea):
                area.ensureWidgetVisible(f)
        field()
        if revealed:                                     # le panneau vient de reparaître : le curseur y revient, le
            from PySide6.QtCore import QTimer             # champ montré, une fois qu'il est mis en page
            QTimer.singleShot(0, field)

    def _selected_dims(self, kinds) -> list:
        from ...core import dims
        return [(g, d) for g in self.canvas.selection if (d := dims.dim_of(g)) is not None and d.kind in kinds]

    def dim_inspect(self, params: dict | None = None) -> int:
        """Cote d'inspection (comme DIMINSPECT) sur les cotes sélectionnées :
        forme du cadre (aucune : retirée), libellé, taux. Annulable ; rend le
        nombre de cotes changées."""
        from ...core import dims
        sel = self._selected_dims(dims.INSPECTED)
        if not sel:
            QMessageBox.information(self, tr('Cote d\'inspection'),
                                    tr('Sélectionnez des cotes linéaires, angulaires ou radiales.'))
            return 0
        p = self._ask('inspection', tr('Cote d\'inspection'),
                      [('inspect', str, 'ronde', tr('Cadre')),
                       ('inspect_label', str, '', tr('Libellé (à gauche de la valeur)')),
                       ('inspect_rate', str, '100%', tr('Taux d\'inspection (à droite, ex. 100%)'))],
                      choices={'inspect': [(k, tr(v)) for k, v in dims.INSPECT.items()]}, params=params)
        if p is None:
            return 0
        self.push_undo()
        for g, d in sel:
            d.style.inspect = p['inspect'] if p['inspect'] in dims.INSPECT else ''
            d.style.inspect_label = str(p['inspect_label']) if d.style.inspect else ''
            d.style.inspect_rate = str(p['inspect_rate']) if d.style.inspect else ''
            dims.rebuild(g, d)
        self.canvas.invalidate()
        self._on_doc_changed()
        return len(sel)

    def dim_jog_line(self, params: dict | None = None) -> int:
        """Ressaut de cote (comme DIMJOGLINE) sur les cotes linéaires
        sélectionnées, à une position en % de la longueur (0 : retiré).
        Annulable ; rend le nombre de cotes changées."""
        from ...core import dims
        sel = self._selected_dims(dims.LINEAR)
        if not sel:
            QMessageBox.information(self, tr('Ressaut de cote'), tr('Sélectionnez des cotes linéaires.'))
            return 0
        p = self._ask('ressaut_cote', tr('Ressaut de cote'),
                      [('position', float, 25.0, tr('Position sur la ligne (% de la longueur, 0 : retirer)'))],
                      params=params)
        if p is None:
            return 0
        k = float(p['position']) / 100.0
        self.push_undo()
        for g, d in sel:
            (x1, y1), (x2, y2) = d.points[0], d.points[1]
            d.points = [d.points[0], d.points[1]] + ([(x1 + (x2 - x1) * k, y1 + (y2 - y1) * k)] if 0 < k < 1 else [])
            dims.rebuild(g, d)
        self.canvas.invalidate()
        self._on_doc_changed()
        return len(sel)

    def dim_space(self, params: dict | None = None) -> int:
        """Espacer les cotes (comme DIMSPACE) : cotes linéaires parallèles de
        la sélection à intervalle régulier à partir de la plus proche de
        l'objet coté (0 : alignées sur elle). Annulable ; rend le nombre de
        cotes déplacées."""
        from ...core import dims
        sel = self._selected_dims(dims.LINEAR)
        if len(sel) < 2:
            QMessageBox.information(self, tr('Espacer les cotes'),
                                    tr('Sélectionnez au moins deux cotes linéaires parallèles.'))
            return 0
        h = max(d.style.text_height for _g, d in sel)
        p = self._ask('espacer_cotes', tr('Espacer les cotes'),
                      [('spacing', float, round(2.0 * h, 3), tr('Intervalle entre les lignes de cote (mm, 0 : alignées)'))],
                      params=params)
        if p is None:
            return 0
        before = [d.offset for _g, d in sel]
        n = dims.space([d for _g, d in sel], max(0.0, float(p['spacing'])))
        if not n:
            self.statusBar().showMessage(tr('Aucune cote parallèle à espacer.'), 5000)
            return 0
        self.push_undo()
        for (g, d), o in zip(sel, before):
            if d.offset != o:
                dims.rebuild(g, d)
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} cote(s) espacée(s).').format(n), 5000)
        return n

    @staticmethod
    def _is_gdt(item) -> bool:
        from ...core import gdt
        return gdt.spec_of(item) is not None

    def gdt_frame(self, g: Group | None = None, params: dict | None = None):
        """Cadre de tolérancement (core.gdt) : caractéristique, tolérance
        (diamètre, valeur, condition de matière), trois références et
        identificateur ; posé au centre de la vue, ou le cadre `g` recalculé
        (un cadre de plusieurs lignes, lu d'un DXF, se modifie par sa chaîne).
        Annulable ; rend le groupe."""
        from ...core import gdt
        old = gdt.spec_of(g) if g is not None else None
        if g is not None and old is None:
            return None
        st = self.canvas.dim_style_fn() if getattr(self.canvas, 'dim_style_fn', None) else None
        h0 = float(old['height']) if old else float(getattr(st, 'text_height', 3.5) or 3.5)
        title = tr('Cadre de tolérancement')
        if old is not None and gdt.compose_fields(gdt.fields_of(old['text'])) != old['text']:
            if params is None:
                self.settings.setValue('cad/gdt_chaine', {'text': old['text'], 'height': h0})
            p = self._ask('gdt_chaine', title, [('text', str, old['text'], tr('Chaîne du cadre (codes DXF)')),
                                               ('height', float, h0, tr('Hauteur du texte (mm)'))], params=params)
            if p is None:
                return None
            text = str(p['text'])
        else:
            spec = [('symbol', str, 'flatness', tr('Caractéristique')),
                    ('diameter', bool, False, tr('Zone cylindrique (Ø)')),
                    ('value', str, '0.05', tr('Tolérance')),
                    ('material', str, '', tr('Condition de matière')),
                    ('datum1', str, '', tr('Référence primaire (ex. A ou A(M))')),
                    ('datum2', str, '', tr('Référence secondaire')),
                    ('datum3', str, '', tr('Référence tertiaire')),
                    ('datum_id', str, '', tr('Identificateur de référence (ligne sous le cadre)')),
                    ('height', float, h0, tr('Hauteur du texte (mm)'))]
            choices = {'symbol': [(k, tr(gdt.LABELS[k])) for k in gdt.CHARACTERISTICS],
                       'material': [('', tr('Aucune')), ('M', tr('Maximum de matière (M)')),
                                    ('L', tr('Minimum de matière (L)')), ('S', tr('Indépendante (S)'))]}
            if old is not None and params is None:
                self.settings.setValue('cad/gdt', {**gdt.fields_of(old['text']), 'height': h0})
            p = self._ask('gdt', title, spec, choices=choices, params=params)
            if p is None:
                return None
            text = gdt.compose_fields(p)
        h = float(p['height'])
        if not text or not h > 0:
            return None
        if old is not None:
            self.push_undo()
            gdt.rebuild(g, {**old, 'text': text, 'height': h,
                            'gap': old['gap'] * h / old['height'] if old.get('gap') is not None else None})
            self.canvas.invalidate()
            self._on_doc_changed()
            return g
        font = getattr(st, 'font', '') or 'Arial'
        new = gdt.group({'text': text, 'insert': [0.0, 0.0], 'rotation': 0.0, 'height': h, 'gap': None,
                         'font': font})
        bb = new.bbox()
        cx, cy = self._view_center()
        new = new.transformed(geom.Affine.translation(cx - (bb[0] + bb[2]) / 2, cy - (bb[1] + bb[3]) / 2))
        self._add_items([new])
        self.canvas.select([new])
        return new

    def purge(self) -> dict:
        """Purger (core.purge), annulable ; rend les nombres retirés."""
        from ...core import purge as PG
        counts = PG.count(self.canvas.doc)               # (un dessin entier recopié pour compter : 2 s à 3 000 objets)
        if not any(counts.values()):
            self.statusBar().showMessage(tr('Rien à purger.'), 5000)
            return counts
        self.push_undo()
        before = self._ops_before(it for L in self.canvas.doc.layers for it in L.items)
        PG.purge(self.canvas.doc)
        self._ops_follow(before, {}, lost=True)          # les objets vides : oubliés des opérations
        self.canvas.selection = []
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Purgé : {0} objet(s), {1} groupe(s), {2} calque(s)').format(
            counts['objets'], counts['groupes'], counts['calques']), 6000)
        return counts

    FRAME_DIMS_TEMPLATES = 'cotes_auto/modeles'

    def frame_dims_templates(self) -> dict:
        """Modèles de réglages des cotes automatiques : nom → réglages."""
        v = self.settings.value(self.FRAME_DIMS_TEMPLATES, {})
        return dict(v) if isinstance(v, dict) else {}

    def smart_dims(self, params: dict | None = None, *, exec_dialog: bool = True):
        """Maj+C : cote choisie → ses réglages ; objets choisis → cotes
        automatiques ; rien → outil Cote (deux points, Tab : type suivant)."""
        from ...core import dims as D
        sel = list(self.canvas.selection)
        g = next((it for it in sel if D.dim_of(it) is not None), None)
        if g is not None:
            return self.edit_dim(g, exec_dialog=exec_dialog)
        if sel:
            return self.frame_dims(params)
        self.set_tool('dim')
        self.statusBar().showMessage(tr('Cote : cliquez les deux points, puis la position de la ligne — Tab : '
                                        'autre type de cote'), 8000)
        return None

    def frame_dims(self, params: dict | None = None) -> list:
        """Cotes automatiques des objets choisis (largeur, hauteur, et
        diamètres des cercles), réglages gardés ; un modèle choisi impose ses
        réglages, « Enregistrer comme modèle » en crée un."""
        from dataclasses import asdict
        from ...core import dims as D
        from ...core.holes import circle_of
        from .. import dim_dialog as DD
        items = [it for it in self.canvas.selection if D.dim_of(it) is None]
        if not items:
            self.statusBar().showMessage(tr('Sélectionnez le cadre (ou les objets) à coter.'), 5000)
            return []
        templates = self.frame_dims_templates()
        base = D.FrameDims()
        spec = [('template', str, '', tr('Modèle')),
                ('width', bool, base.width, tr('Largeur')), ('height', bool, base.height, tr('Hauteur')),
                ('h_side', str, base.h_side, tr('Largeur placée')), ('v_side', str, base.v_side, tr('Hauteur placée')),
                ('gap', float, base.gap, tr('Écart au cadre (mm)')),
                ('each', bool, base.each, tr('Chaque objet coté à part (sinon l\'ensemble)')),
                ('circles', bool, base.circles, tr('Diamètre des cercles')),
                ('save_as', str, '', tr('Enregistrer ces réglages comme modèle (nom)'))]
        choices = {'template': [('', tr('(les réglages ci-dessous)'))] + [(k, k) for k in sorted(templates)],
                   'h_side': [('dessous', tr('Dessous')), ('dessus', tr('Dessus'))],
                   'v_side': [('gauche', tr('À gauche')), ('droite', tr('À droite'))]}
        p = self._ask('cotes_auto', tr('Cotes automatiques'), spec, choices=choices, params=params)
        if p is None:
            return []
        if p.get('template') and p['template'] in templates:
            p = dict(p, **templates[p['template']])
        fd = D.FrameDims(**{k: p[k] for k in asdict(base) if k in p})
        name = str(p.get('save_as') or '').strip()
        if name:
            templates[name] = asdict(fd)
            self.settings.setValue(self.FRAME_DIMS_TEMPLATES, templates)
            if params is None:
                last = self.settings.value('cad/cotes_auto', {})
                if isinstance(last, dict):                    # le nom ne reste pas pour la fois suivante
                    self.settings.setValue('cad/cotes_auto', dict(last, save_as='', template=name))
        style = DD.default_style(self.settings, self.canvas.dim_text)
        boxes = [it.bbox() for it in items] if fd.each else [self.canvas.selection_bbox()]
        dims = [d for b in boxes if b for d in D.frame_dims(b, fd, style)]
        if fd.circles:
            st = D.DimStyle(**{**asdict(style), 'diameter': True})
            for it in _leaves(items):
                c = circle_of(it)
                if c is not None:
                    cx, cy, r = c[0], c[1], c[2]
                    dims.append(D.Dim('radiale', [(cx, cy), (cx + r * 0.7071, cy + r * 0.7071)], 4.0, st))
        if not dims:
            self.statusBar().showMessage(tr('Rien à coter.'), 5000)
            return []
        groups = self._tracked(tr('Cotes automatiques'), D.groups, dims, self.canvas.current_tool_index)     # (22/12 :
        if groups is None:                               # 1 500 cercles, 21 s sans réponse) ; annulé
            return []
        if not groups:
            self.statusBar().showMessage(tr('Rien à coter.'), 5000)
            return []
        self._add_items(groups)
        return groups

    def quick_dims(self, params: dict | None = None) -> list:
        """Cotation rapide (core.dims.quick) des objets choisis ; groupes de
        cotes ajoutés (annulable)."""
        from ...core import dims as D
        from ...core.holes import circle_of
        from .. import dim_dialog as DD
        items = list(_leaves(self.canvas.selection))
        if not items:
            self.statusBar().showMessage(tr('Sélectionnez les objets à coter.'), 5000)
            return []
        p = self._ask('quick_dims', tr('Cotation rapide'),
                      [('mode', str, 'chaine', tr('Cotes')), ('gap', float, 8.0, tr('Écart à l\'objet (mm)')),
                       ('step', float, 0.0, tr('Pas entre cotes empilées (mm, 0 : 2,2 × la hauteur du texte)'))],
                      choices={'mode': [('chaine', tr('En chaîne')), ('base', tr('Depuis une ligne de base'))]},
                      params=params)
        if p is None:
            return []
        pts = []
        for it in items:
            c = circle_of(it)
            if c is not None:
                pts.append((c[0], c[1]))
                continue
            b = it.bbox()
            if b:
                pts += [(b[0], b[1]), (b[2], b[3])]
        bb = self.canvas.selection_bbox()
        if not pts or not bb:
            return []
        style = DD.default_style(self.settings, self.canvas.dim_text)
        dims = D.quick(pts, bb, style, p['mode'], float(p['gap']), float(p.get('step') or 0.0))
        if not dims:
            self.statusBar().showMessage(tr('Rien à coter.'), 5000)
            return []
        groups = self._tracked(tr('Cotation rapide'), D.groups, dims, self.canvas.current_tool_index)     # (22/12 :
        if groups is None:                               # 1 500 cercles, 21 s sans réponse) ; annulé
            return []
        if not groups:
            self.statusBar().showMessage(tr('Rien à coter.'), 5000)
            return []
        self._add_items(groups)
        return groups
