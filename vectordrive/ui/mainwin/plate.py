"""Fenêtre principale : plaques codées, codes-barres, doublons, chaînage, plaque et pièce 3D qui la suit.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `PlateMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import copy

from PySide6.QtWidgets import QFormLayout, QLabel, QMessageBox, QDialog

from ...core.document import Group, Layer, Shape
from ...core.geom import Affine
from ..canvas import _leaves
from ...i18n import tr

from ._shared import PlateDialog


class PlateMixin:
    """Méthodes de la fenêtre principale : plaques codées, codes-barres, doublons, chaînage, plaque et pièce 3D qui la
    suit."""

    # --- codes-barres, nettoyage ----------------------------------------------
    def new_barcode(self) -> None:
        from ...core import codes
        from ..dialogs import BarcodeDialog
        last = self.settings.value('codes/dernier', None)
        spec = codes.BarcodeSpec.from_dict(last) if isinstance(last, dict) else codes.BarcodeSpec()
        spec.text = ''
        dlg = BarcodeDialog(self, spec)
        if not dlg.exec():
            return
        spec = dlg.result_spec()
        self.settings.setValue('codes/dernier', {k: v for k, v in spec.__dict__.items() if k != 'text'})
        g = codes.build(spec, self.canvas.current_tool_index)
        bb = g.bbox()
        cx, cy = self._view_center()
        g = g.transformed(Affine.translation(cx - (bb[0] + bb[2]) / 2, cy - (bb[1] + bb[3]) / 2))
        self.push_undo()
        self.canvas.doc.add(g)
        self.canvas.invalidate()
        self.canvas.select([g])
        self._on_doc_changed()

    def code_plate(self, data: str | None = None):
        """Plaque codée (TauDrive) : sur les cadres sélectionnés, le code dans le
        plus grand (le plus grand symbole qui tienne, centré), son texte
        lisible dans le suivant ; rend le groupe."""
        from PySide6.QtWidgets import QInputDialog
        from ...core import codeplate as CP
        code_f, text_f = CP.frames_of(list(self.canvas.selection))
        if not code_f:
            if data is None:                             # à la souris, rien de sélectionné : depuis un préréglage
                return self.code_plate_preset()
            self.statusBar().showMessage(tr('Sélectionnez le cadre du code, et celui du texte'), 5000)
            return None
        if data is None:
            data, ok = QInputDialog.getText(self, tr('Plaque codée'), tr('Donnée du code :'),
                                            text=str(self.settings.value('plaque/donnee', '')))
            if not ok:
                return None
        data = data.strip()
        if not data:
            return None
        spec = CP.PlateSpec(data=data, kind=str(self.settings.value('plaque/code', 'datamatrix')),
                            font=str(self.settings.value('plaque/police', 'Arial')), code_frame=code_f, text_frame=text_f)
        try:
            g = CP.build(spec, self.canvas.current_tool_index)
        except ValueError:
            QMessageBox.warning(self, tr('Plaque codée'), tr('Donnée impossible à coder dans ce cadre.'))
            return None
        self.settings.setValue('plaque/donnee', data)
        self.push_undo(tr('Plaque codée'))
        self.canvas.doc.add(g)
        self.canvas.invalidate()
        self.canvas.select([g])
        self._on_doc_changed()
        return g

    #: préréglages de plaque codée de l'utilisateur (JSON)
    PLATE_PRESETS_KEY = 'plaque/prereglages'

    def plate_presets(self) -> list:
        """Préréglages de plaque codée : ceux de l'utilisateur (qui remplacent
        un livré du même nom), puis les livrés."""
        import json
        from ...core import codeplate as CP
        try:
            raw = json.loads(str(self.settings.value(self.PLATE_PRESETS_KEY, '[]') or '[]'))
        except ValueError:
            raw = []
        mine = [CP.Preset.from_dict(d) for d in raw if isinstance(d, dict) and d.get('name')]
        names = {p.name for p in mine}
        return mine + [p for p in CP.FACTORY if p.name not in names]

    def save_plate_preset(self, preset) -> None:
        import dataclasses
        import json
        from ...core import codeplate as CP
        mine = [p for p in self.plate_presets() if p not in CP.FACTORY and p.name != preset.name] + [preset]
        self.settings.setValue(self.PLATE_PRESETS_KEY, json.dumps([dataclasses.asdict(p) for p in mine],
                                                                  ensure_ascii=False))

    def code_plate_preset(self, name: str | None = None, data: str | None = None, at=None, exec_dialog: bool = True):
        """Plaque codée depuis un préréglage : la plaque type entière (cadres,
        code, texte) posée au centre de la plaque (ou en `at`) ; cadres
        sélectionnés : « Enregistrer… » en fait un préréglage. Rend le groupe."""
        from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QInputDialog, QLineEdit,
                                       QPushButton)
        from ...core import codeplate as CP
        presets = self.plate_presets()
        if exec_dialog:
            dlg = QDialog(self)
            from ..fit import release
            release(dlg)                                     # fermée : détruite, pas gardée
            dlg.setWindowTitle(tr('Plaque codée depuis un préréglage'))
            form = QFormLayout(dlg)
            box = QComboBox()
            for p in presets:
                box.addItem(p.name, p.name)
            form.addRow(tr('Préréglage'), box)
            edit = QLineEdit(str(self.settings.value('plaque/donnee', '')))
            form.addRow(tr('Donnée du code'), edit)
            save = QPushButton(tr('Enregistrer les cadres sélectionnés comme préréglage…'))
            save.setEnabled(len(self.canvas.selection) >= 1)

            def do_save():
                code_f, text_f = CP.frames_of(list(self.canvas.selection))
                if not code_f:
                    return
                n, ok = QInputDialog.getText(dlg, tr('Préréglage de plaque codée'), tr('Nom'))
                if ok and n.strip():
                    p = CP.preset_from_frames(n.strip(), code_f, text_f,
                                              str(self.settings.value('plaque/code', 'datamatrix')),
                                              str(self.settings.value('plaque/police', 'Arial')))
                    self.save_plate_preset(p)
                    box.addItem(p.name, p.name)
                    box.setCurrentIndex(box.count() - 1)
            save.clicked.connect(lambda _=False: do_save())
            form.addRow(save)
            bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            bb.accepted.connect(dlg.accept)
            bb.rejected.connect(dlg.reject)
            form.addRow(bb)
            if not dlg.exec():
                return None
            name, data = box.currentData(), edit.text()
        preset = next((p for p in self.plate_presets() if p.name == name), presets[0] if presets else None)
        data = (data or '').strip()
        if preset is None or not data:
            return None
        if at is None:
            plate = self.canvas.doc.plate
            at = (plate.x + plate.width / 2, plate.y + plate.height / 2) if plate is not None else (0.0, 0.0)
        try:
            g = CP.build_from_preset(preset, data, at[0], at[1], self.canvas.current_tool_index)
        except ValueError:
            QMessageBox.warning(self, tr('Plaque codée'), tr('Donnée impossible à coder dans ce cadre.'))
            return None
        self.settings.setValue('plaque/donnee', data)
        self.push_undo(tr('Plaque codée'))
        self.canvas.doc.add(g)
        self.canvas.invalidate()
        self.canvas.select([g])
        self._on_doc_changed()
        return g

    def edit_code_plate(self, g: Group, data: str | None = None):
        """Nouvelle donnée d'une plaque codée : code et texte refaits ensemble,
        là où la plaque a été déplacée ; rend le nouveau groupe."""
        from PySide6.QtWidgets import QInputDialog
        from ...core import codeplate as CP
        if data is None:
            data, ok = QInputDialog.getText(self, tr('Plaque codée'), tr('Donnée du code :'),
                                            text=str(g.extra['codeplate'].get('data', '')))
            if not ok:
                return None
        try:
            new = CP.rebuild(g, data.strip())
        except ValueError:
            QMessageBox.warning(self, tr('Plaque codée'), tr('Donnée impossible à coder dans ce cadre.'))
            return None
        doc = self.canvas.doc
        L = doc.layer_of(g)
        if L is None:
            return None
        self.push_undo(tr('Plaque codée'))
        self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select([new])
        self._on_doc_changed()
        return new

    def edit_barcode(self, g: Group) -> None:
        """Re-édition : même coin bas gauche, même calque, même outil."""
        from ...core import codes
        from ..dialogs import BarcodeDialog
        dlg = BarcodeDialog(self, codes.BarcodeSpec.from_dict(g.extra['barcode']))
        if not dlg.exec():
            return
        from ...core.document import placed_like
        new = placed_like(codes.build(dlg.result_spec(), g.tool), g)      # et même orientation (24/12)
        self.push_undo()
        doc = self.canvas.doc
        L = doc.layer_of(g)
        if L is None:
            self._undo.pop()
            return
        self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select([new])
        self._on_doc_changed()

    def dedupe_dialog(self) -> None:
        """Supprimer les superposés (raccourci à) : tout de suite, avec les derniers réglages ; Ctrl+clic ou premier
        usage : la fenêtre."""
        from PySide6.QtWidgets import QCheckBox as _CB
        from ..dialogs import _buttons, _spin
        tol = float(self.settings.value('nettoyage/tolerance', 0.01))
        across = self.settings.value('nettoyage/entre_calques', False) in (True, 'true')
        if self._ctrl_held() or not self.settings.contains('nettoyage/entre_calques'):
            dlg = QDialog(self)
            from ..fit import release
            release(dlg)                                     # fermée : détruite, pas gardée
            dlg.setWindowTitle(tr('Supprimer les superposés'))
            form = QFormLayout(dlg)
            sel = self.canvas.selection
            form.addRow(QLabel(self.scope_text(bool(sel)) + '.'))
            w_tol = _spin(tol, 0.0001, 10)
            form.addRow(tr('Tolérance'), w_tol)
            w_across = _CB(tr('Comparer aussi entre calques (un même dessin sur deux outils est souvent voulu)'))
            w_across.setChecked(across)
            form.addRow(w_across)
            form.addRow(QLabel(tr('Raccourci : à, avec ces réglages ; Ctrl+clic pour revenir à cette fenêtre.')))
            _buttons(dlg, form)
            self.last_dedupe_dialog = (w_tol, w_across)
            if not dlg.exec():
                return
            tol, across = w_tol.value(), w_across.isChecked()
            self.settings.setValue('nettoyage/tolerance', tol)
            self.settings.setValue('nettoyage/entre_calques', across)
        self.dedupe_report(tol, across=across)

    def scope_text(self, selection: bool, whole: bool = False) -> str:
        """Sur quoi porte un nettoyage : la sélection, le seul calque montré (son onglet est choisi ; `whole` : tous
        quand même) ou tout le dessin."""
        solo = next((L for L in self.canvas.doc.layers if L.id == self.canvas.solo_layer), None)
        if selection:
            return tr('Sur la sélection')
        if solo is not None and not whole:
            return tr('Sur le calque « {0} » seulement (son onglet est choisi)').format(solo.name)
        return tr('Sur tout le dessin (calques visibles et non verrouillés)')

    def dedupe_report(self, tol: float = 0.01, *, across: bool = False, choice: str | None = None,
                      keep_doubtful: bool = False, whole: bool = False) -> int:
        """Superposés, avec le rapport (demande du 17/12) : cherche sans rien changer (calcul hors du fil de
        l'interface), puis la fenêtre `superposes_dialog` — OK (supprimer), Déplacer dans un nouveau calque, Annuler ;
        rien trouvé : un message. `choice` ('delete', 'layer', 'cancel') : sans fenêtre (essais). Un seul pas
        d'annulation. `whole` : tout le dessin visible, sans regarder ni la sélection ni l'onglet de calque
        (« Vérifier le dessin » les a cherchés partout). Rend le nombre de contours retirés."""
        from ...core import cleanup
        from ..progress import Cancelled, run
        from .. import superposes_dialog as SD
        doc = self.canvas.doc
        sel = set() if whole else {id(s) for s in self.canvas.selection}
        layers = [L for L in doc.layers if (L.visible if whole else self.canvas.layer_shown(L)) and not L.locked]
        groups = [layers] if across else [[L] for L in layers]
        plan = [(g, [it for L in g for it in L.items if (id(it) in sel if sel else it.visible and not it.locked)])
                for g in groups]                         # (un double caché faisait partir le trait visible)
        plan = [(g, items) for g, items in plan if items]
        try:
            found = run(self, tr('Contours superposés'), lambda: [cleanup.find_overlaps(items, tol)
                                                                  for _g, items in plan])
        except Cancelled:
            return 0
        if not any(found):
            self.statusBar().showMessage(tr('Aucun contour superposé.'), 6000)
            return 0
        if choice is None and getattr(self, '_agent_visit', 0):
            choice = 'delete'                                # l'assistant : sans fenêtre, comme avant (il dit combien)
        if choice is None:
            layer_of = {}
            for L in layers:
                for leaf in cleanup._leaf_shapes(L.items):
                    layer_of[id(leaf)] = L.name
            every = [o for f in found for o in f]
            self.canvas.set_overlay(SD.OVERLAY_KEY, SD.Highlight(doc, every))
            try:
                dlg = SD.SuperposesDialog(self, SD.summary(every, layer_of), selection=bool(sel), tol=tol,
                                          across=across, where=self.scope_text(bool(sel), whole))
                from ..fit import release
                release(dlg)                                     # fermée : détruite, pas gardée
                self.last_superposes_dialog = dlg
                r = dlg.exec()
                choice = {SD.DELETE: 'delete', SD.MOVE: 'layer'}.get(r, 'cancel')
                keep_doubtful = dlg.keep_doubtful()
            finally:
                self.canvas.set_overlay(SD.OVERLAY_KEY, None)
        if choice not in ('delete', 'layer'):
            return 0
        if keep_doubtful:
            found = [[o for o in f if not o.doubt] for f in found]
        if not any(found):
            self.statusBar().showMessage(tr('Rien retiré : seulement des cas à vérifier, laissés en place.'), 8000)
            return 0
        self.push_undo(tr('Contours superposés'))           # un seul pas, supprimer comme déplacer
        from ...core.combine import traced
        every = [it for (_g, items), f in zip(plan, found) if f for it in items]
        before = self._ops_before(every)
        leaves = traced(every) if before else []
        moved, total = [], 0
        for (group, items), f in zip(plan, found):
            if not f:
                continue
            res, gone = cleanup.split_out(items, f)
            total += len(f)
            moved += gone
            repl = {id(a): b for a, b in zip(items, res)}
            for L in group:
                L.items = [repl.get(id(it), it) for it in L.items if repl.get(id(it), it) is not None]
        self._ops_merge(before, leaves, tol)
        name = ''
        if choice == 'layer':
            name = SD.layer_name((L.name for L in doc.layers), tr('Contours superposés'))
            doc.layers.append(Layer(name=name, items=moved, visible=False, tool=SD.main_tool(moved)))
        self.canvas.selection = []
        self.canvas.invalidate()
        lp = getattr(self, 'layers_panel', None)
        if lp is not None:
            lp.refresh()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} contour(s) superposé(s) déplacé(s) dans le calque masqué « {1} ».')
                                     .format(total, name) if name else
                                     tr('{0} contour(s) superposé(s) supprimé(s).').format(total), 8000)
        return total

    def chain_dialog(self) -> None:
        """Raccorder, comme l'autoconnexion de TypeEdit : les derniers réglages, sans fenêtre ; Ctrl+clic ou premier
        usage : la fenêtre."""
        from PySide6.QtWidgets import QCheckBox as _QCheckBox
        from ..dialogs import _buttons, _spin
        tol = float(self.settings.value('raccord/tolerance', 0.01))
        link = float(self.settings.value('raccord/liaison', 0.0))
        apart = self.settings.value('raccord/separement', False) in (True, 'true')
        if self._ctrl_held() or not self.settings.contains('raccord/liaison'):
            dlg = QDialog(self)
            from ..fit import release
            release(dlg)                                     # fermée : détruite, pas gardée
            dlg.setWindowTitle(tr('Raccorder'))
            form = QFormLayout(dlg)
            form.addRow(QLabel(self.scope_text(bool(self.canvas.selection)) + '.'))
            w_tol = _spin(tol, 0.0001, 10)
            w_link = _spin(link, 0.0, 1000)
            w_apart = _QCheckBox(tr('Séparément : fermer chaque contour sur lui-même, sans le relier aux autres'))
            w_apart.setChecked(apart)
            w_tol.setToolTip(tr('En dessous, les deux points sont fusionnés : la forme bouge un peu'))
            w_link.setToolTip(tr('En dessous, les deux points sont reliés par un segment : la forme ne bouge pas'))
            form.addRow(tr('Distance de fusion de points (mm)'), w_tol)
            form.addRow(tr('Distance de liaison de points (mm)'), w_link)
            form.addRow(w_apart)
            _buttons(dlg, form)
            self.last_chain_dialog = (w_tol, w_link, w_apart)
            if not dlg.exec():
                return
            tol, link, apart = w_tol.value(), w_link.value(), w_apart.isChecked()
            self.settings.setValue('raccord/tolerance', tol)
            self.settings.setValue('raccord/liaison', link)
            self.settings.setValue('raccord/separement', apart)
        joins, closings = self.chain_contours(tol, link, apart)
        msg = tr('{0} raccord(s), {1} contour(s) fermé(s)').format(joins, closings)
        if not self.canvas.selection and not apart:      # sans sélection, une couleur à la fois : ce qui reste est dit
            from ...core import chain as CH
            shown = [L for L in self.canvas.doc.layers if self.canvas.layer_shown(L)]
            left, closed = CH.between_colours(shown, tol, link)
            if closed:
                msg += ' — ' + tr('{0} contour(s) de plusieurs couleurs laissé(s) ouvert(s) : les sélectionner, puis '
                                  'Raccorder, pour les fermer').format(closed)
            elif left:
                msg += ' — ' + tr('{0} jonction(s) entre couleurs différentes laissée(s) : sélectionner ces traits, '
                                  'puis Raccorder, pour les réunir').format(left)
        self.statusBar().showMessage(msg, 10000 if ' — ' in msg else 6000)

    def chain_contours(self, tol: float = 0.01, link: float = 0.0, separately: bool = False) -> tuple[int, int]:
        """Raccorde, calque par calque, les contours ouverts des formes de
        premier niveau (sélection, sinon tout le dessin visible). Une forme
        par chaîne ; les contours fermés restent dans leur forme. Voir
        `chain.chain_layers` pour `link` et `separately`."""
        from ...core import chain as CH
        sel = {id(s) for s in self.canvas.selection}
        was = [(L, list(L.items)) for L in self.canvas.doc.layers]
        before = self._ops_before(it for _L, items in was for it in items if not sel or id(it) in sel)
        shown = [L for L in self.canvas.doc.layers if self.canvas.layer_shown(L)]
        total_j, total_c, new_sel = CH.chain_layers(shown, tol, sel or None, link, separately)
        if total_j or total_c:
            from ...core.combine import traced
            done = [list(L.items) for L, _items in was]
            for L, items in was:                         # le pas d'annulation : avant, avec les listes des opérations
                L.items = items
            self.push_undo()
            for (L, _items), items in zip(was, done):
                L.items = items
            made = {}                                    # par calque : une opération suit si elle les visait tous
            for L, items in was if before else ():
                here, old = {id(x) for x in L.items}, {x.id for x in items}
                parts = traced(x for x in items if id(x) not in here)
                for k, x in enumerate(x for x in L.items if x.id not in old):
                    made[x.id] = parts[:1] if k else parts       # tous dans la première : assez pour décider, et court
            self._ops_follow(before, made, lost=True)
            self.canvas.invalidate()
            new_sel += [it for L in shown for it in L.items if id(it) in sel and isinstance(it, Shape)
                        and any(not c.closed for c in it.path.contours)]     # reliées à rien : encore choisies
            self.canvas.select(new_sel if sel else [])
            self._on_doc_changed()
        return total_j, total_c

    def remove_duplicates(self, tol: float = 0.01, *, across: bool = False) -> int:
        from ...core import cleanup
        doc = self.canvas.doc
        sel = {id(s) for s in self.canvas.selection}
        layers = [L for L in doc.layers if self.canvas.layer_shown(L) and not L.locked]
        targets = {id(L): [it for it in L.items if (id(it) in sel if sel else it.visible and not it.locked)]
                   for L in layers}
        from ...core.combine import traced
        every = [it for L in layers for it in targets[id(L)]]
        before = self._ops_before(every)
        leaves = traced(every) if before else []
        total, todo = 0, []
        groups = [layers] if across else [[L] for L in layers]
        for group in groups:
            items = [it for L in group for it in targets[id(L)]]
            if not items:
                continue
            res, n = cleanup.dedupe(items, tol)
            if not n:
                continue
            total += n
            todo.append((group, {id(a): b for a, b in zip(items, res)}))
        if total:
            self.push_undo()
            for group, repl in todo:
                for L in group:
                    L.items = [repl.get(id(it), it) for it in L.items if repl.get(id(it), it) is not None]
            self._ops_merge(before, leaves, tol)
            self.canvas.selection = []
            self.canvas.invalidate()
            self._on_selection()
            self._on_doc_changed()
        return total

    def reverse_contours(self) -> None:
        from ...core import cleanup
        sel = self.canvas.selection
        if not sel:
            return
        self.push_undo()

        def rev(it):
            import copy as _copy
            if isinstance(it, Group):
                g = _copy.copy(it)
                g.children = [rev(c) for c in it.children]
                return g
            if isinstance(it, Shape):
                s = _copy.copy(it)
                s.path = cleanup.reverse(it.path)
                return s
            return it
        ids = {id(s) for s in sel}
        new_sel = []
        for L in self.canvas.doc.layers:
            for i, it in enumerate(L.items):
                if id(it) in ids:
                    L.items[i] = rev(it)
                    new_sel.append(L.items[i])
        self.canvas.invalidate()
        self.canvas.select(new_sel)
        if not self.A['direction'].isChecked():
            self.A['direction'].setChecked(True)
        self._on_doc_changed()

    def edit_plate(self) -> None:
        dlg = PlateDialog(self.canvas.doc.plate, self, settings=self.settings, drawing_bbox=self.canvas.doc.bbox(),
                          part_note=self.adjust_part_note())
        if dlg.exec():
            plate, adjust = dlg.plate(), dlg.adjust_matrix()
            zero = plate.zero_point(dlg.zero.currentData() or '')
            if plate != self.canvas.doc.plate or adjust is not None or zero not in (None, tuple(self.canvas.origin)):
                self.apply_plate(plate, adjust, zero)    # (rien de changé : pas de pas vide, Refaire reste)

    def new_table(self, params: dict | None = None):
        """Tableau : un groupe (traits + textes vivants), coin haut-gauche au
        haut-gauche de la plaque (marges comprises), sinon en (0, 0)."""
        from ...core import table as TB
        from ...core import text as TX
        from ..fields import NumberList
        from ...core.document import Group, Text
        from ...core.geom import Affine
        p = self._ask('table', tr('Tableau'),
                      [('content', str, 'Désignation;Valeur\\nTension;230 V', tr('Contenu (une ligne par rangée, « ; » entre cellules, \\n : rangée suivante)')),
                       ('widths', NumberList, '', tr('Largeurs des colonnes (mm, ex. « 30 50 » ; vide : égales)')),
                       ('width', float, 80.0, tr('Largeur totale (colonnes égales) (mm)')),
                       ('row_height', float, 8.0, tr('Hauteur des rangées (mm)')),
                       ('text_height', float, 3.5, tr('Hauteur du texte (mm)')),
                       ('padding', float, 1.5, tr('Marge dans la cellule (mm)')),
                       ('align', str, 'left', tr('Alignement')), ('frame', bool, True, tr('Cadre')),
                       ('inner', bool, True, tr('Traits intérieurs')), ('font', str, 'Arial', tr('Police'))],
                      choices={'align': [(k, tr(v)) for k, v in TB.ALIGNS]}, params=params)
        if p is None:
            return None
        spec = TB.TableSpec(**p)
        pl = self.canvas.doc.plate
        if pl is not None:
            ux0, _uy0, _ux1, uy1 = pl.usable()
            origin = (ux0 + (0 if pl.has_margins() else 2.0), uy1 - (0 if pl.has_margins() else 2.0))
        else:
            origin = (0.0, 0.0)
        lines, cells = TB.build(spec, origin)
        if not cells and not lines.contours:
            self.statusBar().showMessage(tr('Tableau vide.'), 5000)
            return None
        tool = self.canvas.current_tool_index
        children = [Shape(path=lines, tool=tool)] if lines.contours else []
        for txt, x, y, al, length in cells:
            t = Text(text=txt, font=spec.font, size=spec.text_height, matrix=Affine.translation(x, y), align=al,
                     tool=tool)
            t.extra['max_length'] = {'length': length, 'by': 'line'}
            t.outline = TX.outline_for(t)
            children.append(t)
        g = Group(children=children, name=tr('Tableau'))
        self._add_items([g])
        return g

    def plate_text(self, params: dict | None = None) -> list:
        """Mise en page du texte (TypeEdit) : n textes « Ligne k » centrés,
        répartis sur la plaque, à remplacer par le vrai texte."""
        from ...core import platetext as PT
        from ...core.document import Text
        from ..fields import NumberList
        from ...core.geom import Affine
        pl = self.canvas.doc.plate
        if pl is None:
            self.statusBar().showMessage(tr('Définissez d\'abord la plaque.'), 5000)
            return []
        p = self._ask('plate_text', tr('Mise en page du texte'),
                      [('lines', int, 3, tr('Nombre de lignes')), ('volume', float, 55.0, tr('Volume du texte (% de la hauteur)')),
                       ('margin_factor', float, 1.0, tr('Marges du haut et du bas (× interligne)')),
                       ('offset', float, 0.0, tr('Décalage des marges (%) : le texte remonte')),
                       ('h_margin', float, 6.0, tr('Marges gauche et droite (% de la largeur)')),
                       ('weights', NumberList, '', tr('Hauteurs relatives des lignes (ex. « 2 1 1 », vide : égales)')),
                       ('font', str, 'Arial', tr('Police'))], params=params)
        if p is None:
            return []
        spec = PT.PlateTextSpec(**{k: p[k] for k in ('lines', 'volume', 'margin_factor', 'offset', 'h_margin',
                                                       'weights', 'font')})
        texts = []
        for k, (xc, yb, h, length) in enumerate(PT.layout(pl, spec), 1):
            t = Text(text=tr('Ligne {0}').format(k), font=spec.font, size=h, matrix=Affine.translation(xc, yb),
                     align='center', tool=self.canvas.current_tool_index)
            t.extra['max_length'] = {'length': length, 'by': 'line'}
            texts.append(t)
        from ...core import text as TX
        for t in texts:
            t.outline = TX.outline_for(t)
        self._add_items(texts)
        return texts

    def adjust_part_note(self) -> str | None:
        """Ce qu'« Ajuster la composition » fait au dessin posé sur la pièce
        3D — elle ne change pas de taille et, sauf centrée sur la plaque, ne
        suit pas son centre —, ou None (pas de pièce 3D)."""
        from ...core import placement3d as P3
        from ...io import model3d
        doc = self.canvas.doc
        if model3d.source_of(doc) is None:
            return None
        p = P3.of(doc)
        if p.mode in self.FOLLOWS_PLATE:
            return tr('La pièce 3D suit la plaque (position « {0} ») mais ne change pas de taille : le dessin ajusté '
                      'ne tombera plus forcément au même endroit sur elle.').format(tr(P3.MODES.get(p.mode, p.mode)))
        return tr('La pièce 3D ne suit pas l\'ajustement (position « {0} ») : le dessin se décalera d\'elle — '
                  'la replacer ensuite (Placer la pièce 3D) si le dessin doit rester dessus.').format(
            tr(P3.MODES.get(p.mode, p.mode)))

    #: positions de la pièce 3D tirées de la plaque (core.placement3d.resolve)
    FOLLOWS_PLATE = ('centre', 'coin')

    @staticmethod
    def _part_view(it) -> bool:
        """Objet de la vue de la pièce 3D (lecture du STEP) : il suit la
        pièce, pas la composition."""
        return isinstance(it, Shape) and bool(it.extra.get('step'))

    @classmethod
    def _without_view(cls, items) -> list:
        """`items` sans les objets de la vue de la pièce 3D, groupes compris
        (un groupe qui n'avait qu'elle disparaît)."""
        out = []
        for it in items:
            if isinstance(it, Group) and it.children:
                kids = cls._without_view(it.children)
                if len(kids) != len(it.children):
                    if not kids:
                        continue
                    it = copy.copy(it)
                    it.children = kids
                elif any(a is not b for a, b in zip(kids, it.children)):
                    it = copy.copy(it)
                    it.children = kids
                out.append(it)
            elif not cls._part_view(it):
                out.append(it)
        return out

    @classmethod
    def _moved(cls, it, m, view: bool):
        """`it` transformé par `m` pour ses seuls objets de la vue de la
        pièce 3D (`view`), ou pour les seuls autres — dans les groupes aussi
        (contours STEP groupés, groupe mêlé au dessin)."""
        marks = {cls._part_view(x) for x in _leaves([it])}
        if marks == {view}:
            return it.transformed(m)
        if view not in marks:
            return it
        c = copy.copy(it)                                  # groupe mêlé : chacun selon ce qu'il est
        c.children = [cls._moved(ch, m, view) for ch in it.children]
        return c

    def _part_follows_plate(self):
        """Pièce 3D centrée sur la plaque (ou dans son coin) recalée sur la
        plaque du document : son décalage, et les objets de sa vue STEP
        déplacés d'autant — les mêmes objets (une opération qui les désigne
        les garde ; face et rotation inchangées : pas de relecture). Rend
        (Δx, Δy), ou None si elle n'a pas bougé."""
        import dataclasses
        from ...core import placement3d as P3
        from ...io import model3d
        from ..progress import Cancelled, run
        doc = self.canvas.doc
        src, cur, plate = model3d.source_of(doc), P3.of(doc), doc.plate
        if src is None or plate is None:
            return None
        try:
            m = run(self, tr('Placer la pièce 3D'), model3d.load, src, P3.Placement(cur.face, cur.rot))
        except Cancelled:                                  # 4. dit : sa prise du dessin reste l'ancienne
            self.statusBar().showMessage(tr('Lecture de la pièce 3D annulée : elle est restée à sa place d\'avant '
                                            'la plaque — la replacer (Placer la pièce 3D).'), 15000)
            return None
        except Exception as e:                             # noqa: BLE001 — pièce illisible : laissée où elle était
            self.statusBar().showMessage(tr('Pièce 3D illisible, laissée où elle était : {0}').format(e), 15000)
            return None
        new = P3.resolve(dataclasses.replace(cur), m.bounds(), (plate.x, plate.y, plate.width, plate.height))
        ddx, ddy = new.dx - cur.dx, new.dy - cur.dy
        if abs(ddx) < 1e-9 and abs(ddy) < 1e-9:
            return None
        move = Affine.translation(ddx, ddy)
        for L in doc.layers:
            L.items = [self._moved(it, move, True) for it in L.items]
        doc.extra[P3.KEY] = P3.to_dict(new)
        return ddx, ddy

    def apply_plate(self, plate, adjust=None, origin=None) -> None:
        """Nouvelle plaque (annulable) ; `adjust` : transformation de la
        composition (Ajuster la composition). Une pièce 3D centrée sur la
        plaque (ou dans son coin) la suit : sa prise du dessin aussi, pas
        seulement les prises retournées. `origin` : le point zéro choisi,
        rendu par Défaire avec la plaque (26/12 : il restait, et les
        programmes étaient écrits depuis le coin d'une plaque défaite)."""
        from ...core import placement3d as P3
        from ...core import surface2d
        from ...io import model3d
        doc = self.canvas.doc
        old = doc.plate
        follows = model3d.source_of(doc) is not None and P3.of(doc).mode in self.FOLLOWS_PLATE
        self.push_undo(keys=((P3.KEY,) if follows else ()) + (('origine',) if origin is not None else ()))
        if adjust is not None:
            for L in self.canvas.doc.layers:
                if surface2d.of_layer(L) is None:          # une surface posée suit la pièce, pas la composition ;
                    L.items = [self._moved(it, adjust, False) if follows else it.transformed(adjust)   # sa vue
                               for it in L.items]          # aussi quand elle suit la plaque
            self.canvas.selection = []
            self.canvas.invalidate()
            note = self.adjust_part_note()
            if note:                                       # le dessin ajusté et la pièce 3D se sont séparés
                self.statusBar().showMessage(note, 15000)
        self.canvas.doc.plate = plate
        box = lambda p: (p.x, p.y, p.width, p.height) if p is not None else None     # noqa: E731
        moved = self._part_follows_plate() if follows and box(old) != box(plate) else None
        if moved is not None:                              # sa vue STEP déplacée, ses surfaces suivies
            surface2d.follow(doc)
            self.canvas.selection = []
            self.canvas.invalidate()
            if self.panel3d is not None:
                self.panel3d.stale = True
                self._refresh_3d_if_visible()
            if adjust is None:
                mode = tr(P3.MODES.get(P3.of(doc).mode, P3.of(doc).mode))
                if old is not None and (old.width, old.height) == (plate.width, plate.height):
                    msg = tr('La pièce 3D a suivi la plaque (position « {0} ») ; le dessin, lui, n\'a pas bougé — '
                             '« Ajuster la composition à la nouvelle taille » le fait suivre.').format(mode)
                else:
                    msg = tr('La pièce 3D a suivi la plaque (position « {0} ») : décalée de {1} mm en X et {2} mm '
                             'en Y ; le dessin, lui, n\'a pas bougé — le déplacer d\'autant s\'il doit rester sur '
                             'elle.').format(mode, f'{moved[0]:+.2f}', f'{moved[1]:+.2f}')
                self.statusBar().showMessage(msg, 15000)
        elif surface2d.follow(self.canvas.doc):            # pièce centrée sur la plaque : ses surfaces la suivent
            self.canvas.invalidate()
        if origin is not None:
            self.canvas.set_origin(*origin)
        self.canvas.update()
        self._on_doc_changed()
