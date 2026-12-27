"""Fenêtre principale : textes : variables, arcs, styles, espacement, casse, orthographe, rechercher et remplacer.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `TextMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from ...core.document import Layer, Shape, Text
from ...core.geom import Affine
from ..canvas import _leaves
from ...i18n import tr


class TextMixin:
    """Méthodes de la fenêtre principale : textes : variables, arcs, styles, espacement, casse, orthographe, rechercher
    et remplacer."""

    def _texts(self) -> list:
        """Les textes choisis, sinon tous ceux qui se voient et ne sont pas verrouillés (`free_items`)."""
        return [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)] or \
            [t for t in _leaves(self.free_items()) if isinstance(t, Text)]

    def variables_dialog(self, exec_dialog: bool = True):
        """Variables (TypeEdit : Saisie de variables) ; validé : tableau gardé
        dans le document et état choisi affiché."""
        from ...core import variables as V
        from ..variables_dialog import VariablesDialog
        dlg = VariablesDialog(self, V.table_of(self.canvas.doc))
        self.last_variables_dialog = dlg
        if not exec_dialog:
            return dlg
        if dlg.exec():
            self.apply_variables(dlg.table(), dlg.renames)
        return dlg

    def apply_variables(self, table, renames=()) -> list:
        """Garde le tableau et affiche son état courant ; `renames` : les variables renommées, que les textes suivent.
        Rend les textes changés."""
        from ...core import variables as V
        from ...core.document import drop_source_object
        doc = self.canvas.doc
        self.push_undo(tr('Variables'), keys=('variables',))
        V.store(doc, table)
        V.rename_in_texts(doc, renames)
        changed = V.apply_row(doc, table.current)
        for t in changed:
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('État {0} affiché : {1} texte(s) variable(s) mis à jour').format(
            table.current + 1, len(changed)), 4000)
        return changed

    def produce_states(self, exec_dialog: bool = True, first: int = 1, last: int | None = None) -> list:
        """Production des états (une ligne du tableau = un exemplaire de la
        sélection, ou de tout le dessin), sur un plan neuf ; originaux masqués.
        `first`, `last` : numéros de ligne (à partir de 1)."""
        from ...core import variables as V
        doc = self.canvas.doc
        table = V.table_of(doc)
        items = list(self.canvas.selection) or [it for L in doc.layers if L.visible for it in L.items if it.visible]
        if not table.rows or not items:
            QMessageBox.information(self, tr('Produire les états'),
                                    tr('Il faut des lignes dans le tableau des variables et des objets à reproduire.'))
            return []
        if exec_dialog:
            from dataclasses import dataclass

            from ..dialogs import ParamsDialog

            @dataclass
            class P:
                first: int = 1
                last: int = 1
                gap: float = 2.0
                margin: float = 3.0
            p = P(1, len(table.rows), float(self.settings.value('etats/ecart', 2.0)),
                  float(self.settings.value('etats/marge', 3.0)))
            dlg = ParamsDialog(self, tr('Produire les états'), p, {
                'first': tr('De la ligne'), 'last': tr('À la ligne'), 'gap': tr('Écart entre exemplaires (mm)'),
                'margin': tr('Marge au bord de la plaque (mm)')})
            if not dlg.exec():
                return []
            p = dlg.result_params()
            first, last = p.first, p.last
            self.settings.setValue('etats/ecart', p.gap)
            self.settings.setValue('etats/marge', p.margin)
            gap, margin = p.gap, p.margin
        else:
            gap, margin = 2.0, 3.0
        pl = doc.plate
        box = (pl.x, pl.y, pl.x + pl.width, pl.y + pl.height) if pl is not None else None
        groups, lay = V.produce(items, table, box, first=max(0, first - 1),
                                last=None if last is None else last - 1, gap=gap, margin=margin)
        if not groups:
            return []
        self.push_undo(tr('Produire les états'))
        for it in items:
            it.visible = False
        doc.layers.append(Layer(name=tr('États {0} à {1}').format(first, first + len(groups) - 1), items=groups))
        self.canvas.invalidate()
        self.canvas.select(groups)
        self._on_doc_changed()
        msg = tr('{0} état(s) produit(s)').format(len(groups))
        if lay.get('plates', 1) > 1:
            msg += ' — ' + tr('{0} plaques (les suivantes à droite)').format(lay['plates'])
        self.statusBar().showMessage(msg, 6000)
        return groups

    def insert_variable(self, name: str | None = None) -> list:
        """Ajoute |Nom| au texte sélectionné (à son modèle), ou crée un texte
        variable au centre de la vue ; une variable nouvelle entre au tableau."""
        from ...core import text as TX
        from ...core import variables as V
        from ...core.document import drop_source_object
        doc = self.canvas.doc
        table = V.table_of(doc)
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            choices = table.names + ['Date dd/MM/yyyy', 'Heure HH:mm'] or ['VAR1']
            name, ok = QInputDialog.getItem(self, tr('Texte variable'),
                                            tr('Variable (ou Date / Heure suivies d\'un format)'),
                                            choices if table.names else [f'VAR{len(table.names) + 1}'] + choices,
                                            0, True)
            if not ok or not name.strip():
                return []
        name = name.strip().strip('|')
        token = f'|{name}|'
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        self.push_undo(tr('Texte variable'), keys=('variables',))
        head = name.partition(' ')[0].lower()
        if head not in ('date', 'heure') and name not in table.names:
            table.add_variable(name, [''] * len(table.rows))
            V.store(doc, table)
        if texts:
            for t in texts:
                tpl = t.extra.get('template', t.text)
                t.extra['template'] = tpl + ('' if not tpl or tpl.endswith((' ', '\n')) else ' ') + token
                drop_source_object(t)
            new = texts
        else:
            x, y = self._view_center()
            t = Text(text=token, font=str(self.settings.value('texte/police', 'Arial')),
                     size=float(self.settings.value('texte/hauteur', 5.0)), matrix=Affine.translation(x, y),
                     tool=self.canvas.current_tool_index)
            t.extra['template'] = token
            t.outline = TX.outline_for(t)
            doc.add(t)
            new = [t]
        V.apply_row(doc)
        for t in new:
            if not t.outline:
                t.outline = TX.outline_for(t)
        self.canvas.invalidate()
        self.canvas.select(new)
        self._on_doc_changed()
        return new

    def add_date(self):
        """Date auto : la date du jour posée au centre de la vue, en texte variable (`ui.datestamp`), avec les réglages
        retenus ; rend le texte."""
        from .. import datestamp as DS
        from .. import text_presets as TP
        x, y = self._view_center()
        font = str(TP.new_text_format(self.settings)['attrs'].get('font') or 'Arial')
        try:
            t = DS.build(DS.load(self.settings), font, (x, y), self.canvas.current_tool_index)
        except Exception as ex:                          # noqa: BLE001 — police illisible (partage muet…)
            self.statusBar().showMessage(tr('Date non posée, police illisible : {0}').format(ex), 8000)
            return None
        b = t.bbox()
        step = 1.5 * (b[3] - b[1])
        put = {(round(o.matrix.e, 3), round(o.matrix.f, 3)) for o in self.canvas.doc.iter_leaves() if isinstance(o, Text)}
        n = 0
        while (round(t.matrix.e, 3), round(t.matrix.f - n * step, 3)) in put:     # une date déjà posée là : dessous
            n += 1
        if n:
            t = t.transformed(Affine.translation(0.0, -n * step))
        self.push_undo(tr('Date auto'))
        self.canvas.doc.add(t)
        self.canvas.invalidate()
        self.canvas.select([t])
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Date posée : « {0} », remise à jour à chaque calcul des parcours').format(
            t.text), 6000)
        return t

    def date_settings(self, params: dict | None = None, exec_dialog: bool = True):
        """Clic droit sur Date auto : format, police, ajustement et valeurs, retenus. `params` : les réglages donnés, sans
        fenêtre ; `exec_dialog` faux : la fenêtre rendue sans l'attendre (essais)."""
        from .. import datestamp as DS
        from .. import text_presets as TP
        if params is not None:
            DS.save(self.settings, {**DS.load(self.settings), **params})
            return DS.load(self.settings)
        dlg = DS.DateDialog(self, DS.load(self.settings),
                            str(TP.new_text_format(self.settings)['attrs'].get('font') or 'Arial'))
        if not exec_dialog:
            return dlg
        ok = dlg.exec()
        values, place = dlg.values(), dlg.place
        dlg.deleteLater()
        if not ok:
            return None
        DS.save(self.settings, values)
        if place:
            self.add_date()
        return DS.load(self.settings)

    def text_arcs(self, texts: list, center, rows: list) -> list:
        """Textes sur arcs multiples : chaque texte de `texts` posé selon sa
        ligne de `rows` [(rayon, angle, horaire, déformation)] autour de
        `center` ; rend les textes changés."""
        from ...core.document import drop_source_object
        if not texts:
            return []
        self.push_undo(tr('Textes sur arcs multiples'))
        self._place_on_arcs(texts, center, rows)
        for t in texts:
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def _place_on_arcs(self, texts: list, center, rows: list) -> None:
        from ...core import text as TX
        for t, (radius, angle, cw, mode) in zip(texts, rows):
            if not t.extra.get('arc_warp'):              # posé là pour la première fois : à l'endroit
                t.extra.pop('path_mirror', None)
            t.extra.pop('arc', None)
            t.extra.pop('on_path', None)
            t.extra['arc_warp'] = {'center': list(center), 'radius': float(radius), 'angle': float(angle),
                                   'clockwise': bool(cw), 'mode': mode}
            t.outline = TX.outline_for(t)

    def text_arcs_dialog(self, exec_dialog: bool = True):
        """Fenêtre des textes sur arcs multiples (une ligne par texte sélectionné)."""
        from ..dialogs import TextArcsDialog
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            QMessageBox.information(self, tr('Textes sur arcs multiples'), tr('Sélectionnez des textes.'))
            return None
        shapes = [x for x in self.canvas.selection if isinstance(x, Shape)]
        circ = self._circle_of(shapes[0]) if len(shapes) == 1 else None
        placed = next((t.extra['arc_warp'] for t in texts if t.extra.get('arc_warp')), None)
        if circ:
            center = circ[0]
        elif placed:
            center = tuple(placed['center'])
        else:
            bb = self.canvas.selection_bbox()
            center = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2) if bb else self._view_center()
        kept = [(t, dict(t.extra), t.outline) for t in texts]

        def preview(c, rows):
            self._place_on_arcs(texts, c, rows)
            self.canvas.invalidate()

        dlg = TextArcsDialog(self, texts, center, preview)
        self.last_text_arcs_dialog = dlg
        if exec_dialog:
            accepted = dlg.exec()
            for t, extra, outline in kept:              # l'aperçu ne compte pas : l'annulation repart de l'état d'avant
                t.extra.clear()
                t.extra.update(extra)
                t.outline = outline
            self.canvas.invalidate()
            if accepted:
                self.text_arcs(texts, dlg.center(), dlg.rows())
        return dlg

    def char_map_dialog(self):
        """Liste des caractères, non modale ; la police du texte sélectionné."""
        from ..charmap_dialog import CharMapDialog
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        font = texts[0].font if texts else str(self.settings.value('texte/police', 'Arial'))
        dlg = getattr(self, '_charmap', None)
        if dlg is None:
            dlg = self._charmap = CharMapDialog(self, font)
        else:
            dlg.font_box.setCurrentFont(font)
        dlg.show()
        dlg.raise_()
        return dlg

    def text_letters_dialog(self, exec_dialog: bool = True, letter: int | None = None):
        """Lettres du texte sélectionné, une par une. Tout ce qui est réglé s'annule en une fois."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        from ..letters_dialog import LettersDialog
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if len(texts) != 1:
            self.statusBar().showMessage(tr('Sélectionnez un texte.'), 4000)
            return None
        t = texts[0]
        pushed = []

        def apply(fx):
            if not pushed:
                self.push_undo(tr('Lettres'))
                pushed.append(True)
            TX.set_char_fx(t, fx)
            t.outline = TX.outline_for(t)
            drop_source_object(t)
            self.canvas.invalidate()
            self._on_doc_changed()
        dlg = LettersDialog(self, t, apply)
        if letter is not None:
            dlg.select(letter, letter + 1)
        if not exec_dialog:
            return dlg
        dlg.exec()
        return dlg

    def _text_style_default(self, style: str):
        """Ce que posent les boutons Italique et Souligné : les derniers réglages de « Italique et souligné… », sinon ceux d'usine."""
        from ...core import text as TX
        last = self.settings.value('cad/text_style', None)
        last = last if isinstance(last, dict) else {}
        try:
            if style == 'italic':
                return float(last.get('italic') or TX.ITALIC_DEFAULT)
            if style == 'underline' and 'pos' in last and 'thick' in last:
                return {'pos': float(last['pos']), 'thick': float(last['thick'])}
        except (TypeError, ValueError):
            pass
        return TX.ITALIC_DEFAULT if style == 'italic' else True

    def text_style_options(self, params: dict | None = None) -> list:
        """Angle de l'italique, position et épaisseur du souligné des textes sélectionnés. Angle 0 : droit."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez des textes.'), 3000)
            return []
        t0 = texts[0]
        pos, thick = TX.underline_style(t0)
        spec = [('italic', float, float(t0.extra.get('italic') or 0.0), tr('Italique : angle (°, 0 : droit)')),
                ('underline', bool, bool(t0.extra.get('underline')), tr('Souligné')),
                ('pos', float, pos, tr('Souligné : distance sous la ligne de base (% de la hauteur)')),
                ('thick', float, thick, tr('Souligné : épaisseur (% de la hauteur)'))]
        if params is None:
            self.settings.setValue('cad/text_style', {n: d for n, _t, d, _l in spec})    # le dialogue montre ce texte-là
        p = self._ask('text_style', tr('Italique et souligné'), spec, params=params)
        if p is None:
            return []
        angle = max(-TX.ITALIC_MAX, min(TX.ITALIC_MAX, float(p['italic'])))
        style = {'pos': max(-300.0, min(300.0, float(p['pos']))), 'thick': max(0.5, min(100.0, float(p['thick'])))}
        self.push_undo(tr('Italique et souligné'))
        for t in texts:
            if angle:
                t.extra['italic'] = angle
            else:
                t.extra.pop('italic', None)
            if p['underline']:
                t.extra['underline'] = True if (style['pos'], style['thick']) == (TX.UNDERLINE_POS, TX.UNDERLINE_THICK) else style
            else:
                t.extra.pop('underline', None)
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def toggle_text_style(self, style: str) -> list:
        """Italique (12°) ou souligné des textes sélectionnés, en bascule : mis
        si l'un d'eux ne l'a pas, sinon retiré à tous."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez des textes.'), 3000)
            return []
        on = not all(t.extra.get(style) for t in texts)
        self.push_undo({'italic': tr('Italique'), 'small_caps': tr('Petites majuscules')}.get(style, tr('Souligné')))
        for t in texts:
            if on:
                t.extra[style] = self._text_style_default(style)
            else:
                t.extra.pop(style, None)
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def set_text_baseline(self, side: str, offset: float = 0.0) -> list:
        """Textes sélectionnés sur ('on') ou sous ('under') leur ligne de base,
        écartés de `offset` % de leur hauteur (TypeEdit)."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez des textes.'), 3000)
            return []
        self.push_undo(tr('Ligne de base'))
        for t in texts:
            if side == 'on' and not offset:
                t.extra.pop('baseline', None)
            else:
                t.extra['baseline'] = {'side': side, 'offset': float(offset)}
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def set_spacing_mode(self, mode: str) -> list:
        """Espacement des textes sélectionnés : un des `TX.SPACING_MODES`."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez des textes.'), 3000)
            return []
        self.push_undo(tr('Espacement du texte'))
        for t in texts:
            if mode == 'typo':
                t.extra.pop('spacing_mode', None)
            else:
                t.extra['spacing_mode'] = mode
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def toggle_text_rtl(self) -> list:
        """De droite à gauche, ou retour, pour les textes sélectionnés : mis si l'un d'eux ne l'a pas, sinon retiré à tous."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez des textes.'), 3000)
            return []
        on = not all(t.extra.get('rtl') for t in texts)
        self.push_undo(tr('De droite à gauche'))
        for t in texts:
            if on:
                t.extra['rtl'] = True
            else:
                t.extra.pop('rtl', None)
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def next_spacing_mode(self) -> list:
        """Le mode de crénage suivant celui du premier texte sélectionné, pour tous les textes sélectionnés."""
        from ...core import text as TX
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez des textes.'), 3000)
            return []
        now = texts[0].extra.get('spacing_mode', 'typo')
        i = TX.SPACING_MODES.index(now) if now in TX.SPACING_MODES else -1
        mode = TX.SPACING_MODES[(i + 1) % len(TX.SPACING_MODES)]
        done = self.set_spacing_mode(mode)
        self.statusBar().showMessage(self.A[f'spacing_{mode}'].text(), 4000)
        return done

    def set_line_mode(self, mode: str, params: dict | None = None) -> list:
        """Mode d'interligne des textes sélectionnés, comme TypeEdit ; un texte dans un cadre ou sur une courbe n'est pas concerné."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)
                 and 'box' not in t.extra and t.extra.get('on_path') is None and not t.extra.get('arc')]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez des textes.'), 3000)
            return []
        t0 = texts[0]
        lm = t0.extra.get('line_mode') or {}
        title, label, low, high = {
            'fixed': (tr('Interligne fixe'), tr('D’une ligne de base à l’autre (mm)'), 0.0, 100000.0),
            'prop': (tr('Interligne proportionnel'), tr('Pourcentage de la hauteur du texte, ajouté à elle'), -100.0, 1000.0),
            'typo': (tr('Interligne typographique'), tr('Pourcentage de la hauteur complète de la police'), 0.0, 1000.0)}[mode]
        ff = TX.fonts.find_font(t0.font)
        start = {'fixed': TX.em_for_height(ff, t0.size) * t0.line_spacing if ff else t0.size, 'prop': 75.0, 'typo': 100.0}[mode]
        if lm.get('mode') == mode:
            start = float(lm.get('value', start))
        spec = [('value', float, start, label)]
        if params is None:
            self.settings.setValue(f'cad/line_{mode}', {'value': start})     # le dialogue montre ce texte-là
        p = self._ask(f'line_{mode}', title, spec, params=params)
        if p is None:
            return []
        value = max(low, min(high, float(p['value'])))
        self.push_undo(title)
        for t in texts:
            t.extra['line_mode'] = {'mode': mode, 'value': value}
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def insert_characters(self, s: str) -> list:
        """Ajoute `s` à la fin des textes sélectionnés (à leur modèle s'ils sont
        variables) ; sans texte sélectionné, le copie dans le presse-papiers."""
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.clipboard().setText(s)
            self.statusBar().showMessage(tr('« {0} » copié : collez-le dans un texte').format(s), 4000)
            return []
        models = [(t, t.extra['template']) for t in texts if 'template' in t.extra]
        for t, model in models:
            t.extra['template'] = model + s
        if not self._retext([(t, t.text + s) for t in texts]):
            for t, model in models:
                t.extra['template'] = model
            return []
        return texts

    def move_text_on_path(self, texts: list, value: float, from_start: bool = True) -> list:
        """Place les textes sur leur courbe : à `value` mm du départ de la
        courbe (calés à gauche), ou décalés de `value` mm depuis leur position."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in texts if t.extra.get('on_path') is not None or t.extra.get('arc')]
        if not texts:
            return []
        self.push_undo(tr('Déplacer sur la courbe'))
        for t in texts:
            if from_start:
                t.align = 'left'
                t.extra['path_offset'] = float(value)
            else:
                t.extra['path_offset'] = float(t.extra.get('path_offset', 0.0) or 0.0) + float(value)
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return texts

    def _texts_on_curve(self) -> list:
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)
                 and (t.extra.get('on_path') is not None or t.extra.get('arc'))]
        if not texts:
            QMessageBox.information(self, tr('Déplacer sur la courbe'), tr('Sélectionnez un texte sur courbe.'))
        return texts

    def move_text_on_path_tool(self) -> None:
        """Déplacer à la souris (TypeEdit) le ou les textes sélectionnés ; F2 : en chiffres."""
        from .. import tools as T
        texts = self._texts_on_curve()
        if not texts:
            return
        self.canvas.tool = 'pick_point'
        self.canvas.snap.clear_tracking()
        self.canvas.tool_obj = T.MoveOnCurveTool(self.canvas, texts, lambda d: self.move_text_on_path(texts, d, False),
                                                 self.move_text_on_path_dialog)
        self.canvas.setCursor(self.canvas.tool_obj.cursor)

    def move_text_on_path_dialog(self) -> list:
        from dataclasses import dataclass

        from ..dialogs import ParamsDialog
        texts = self._texts_on_curve()
        if not texts:
            return []

        @dataclass
        class Spec:
            mode: str = 'start'
            value: float = 0.0
        dlg = ParamsDialog(self, tr('Positionner un texte sur une courbe'), Spec(),
                           {'mode': tr('Position'), 'value': tr('Distance le long de la courbe (mm)')},
                           choices={'mode': [('start', tr('Depuis le départ de la courbe')),
                                             ('last', tr('Depuis la position actuelle'))]})
        if not dlg.exec():
            return []
        spec = dlg.result_params()
        return self.move_text_on_path(texts, spec.value, spec.mode == 'start')

    #: au-delà, les textes sont remis en page dans un fil, avec Annuler
    RETEXT_THREAD = 200

    def _retext(self, changes: list, marks: list = ()) -> bool:
        """Applique [(texte, nouvelle chaîne)] : remis en page à la même place. Faux si c'est annulé (rien n'a changé).
        `marks` : [(texte, sa casse initiale)], notées avec, donc rendues par Défaire (26/12 : elles restaient)."""
        from ...core import memory, progress
        from ...core import text as TX
        from ...core.document import drop_source_object, struct_copy
        if not changes:
            return True

        def lay(t, s) -> None:
            t.text = s
            t.outline = TX.outline_for(t)
            drop_source_object(t)

        def lay_copies() -> tuple:                       # hors du dessin : lui n'est touché qu'à la fin
            out, ready = [], []
            with memory.bulk():
                for k, (t, s) in enumerate(changes):
                    progress.step(k, len(changes))
                    out.append(struct_copy(t))
                    lay(out[-1], s)
                    if out[-1].outline:
                        ready.append(display_entry(out[-1].outline))
            return out, ready
        done, ready = None, []
        if len(changes) > self.RETEXT_THREAD:
            from ..canvas import display_entry
            from ..progress import Cancelled, run
            try:
                done, ready = run(self, tr('Mise en page des textes'), lay_copies)
            except Cancelled:
                return False
        self.push_undo()
        if done is None:
            for t, s in changes:
                lay(t, s)
        else:
            for (t, _s), c in zip(changes, done):
                t.__dict__.update(c.__dict__)            # (le même objet, avec son nouveau texte)
            self.canvas.keep_entries(ready)
        for t, src in marks:
            t.extra['case_source'] = src
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return True

    def toggle_vertical_text(self) -> int:
        """Texte vertical (lettres les unes sous les autres, centrées) ou
        retour au texte d'origine."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            QMessageBox.information(self, tr('Texte vertical'), tr('Sélectionnez des textes.'))
            return 0
        self.push_undo()
        for t in texts:
            v = t.extra.get('vertical')
            if v:
                t.text, t.align = v['text'], v['align']
                t.extra.pop('vertical')
            else:
                t.extra['vertical'] = {'text': t.text, 'align': t.align}
                t.text = '\n'.join(ch for ch in t.text.replace('\n', ' '))
                t.align = 'center'
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        return len(texts)

    def change_text_case(self, mode: str) -> int:
        from ...core.textops import change_case
        m = {'upper': 'majuscules', 'lower': 'minuscules', 'words': 'mots'}[mode]
        changes = [(t, change_case(t.text, m)) for t in self._texts()]
        changes = [(t, s) for t, s in changes if s != t.text]
        marks = []
        for t, _s in changes:                            # pour la casse initiale ; retouché depuis, le texte repart de là
            src = t.extra.get('case_source')
            if not (isinstance(src, str) and src.lower() == t.text.lower()):
                marks.append((t, t.text))
        if not self._retext(changes, marks):             # annulé : rien n'a changé
            return 0
        self.statusBar().showMessage(tr('{0} texte(s) modifié(s)').format(len(changes)), 5000)
        return len(changes)

    def restore_text_case(self) -> int:
        """La casse d'avant les changements de casse, petites majuscules comprises. Un texte retouché depuis garde ses lettres."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        todo = []
        for t in self._texts():
            src = t.extra.get('case_source')
            back = isinstance(src, str) and src != t.text and src.lower() == t.text.lower()
            if back or t.extra.get('small_caps'):
                todo.append((t, src if back else t.text))
        if todo:
            self.push_undo(tr('Casse initiale'))
            for t, s in todo:
                t.text = s
                t.extra.pop('case_source', None)
                t.extra.pop('small_caps', None)
                t.outline = TX.outline_for(t)
                drop_source_object(t)
            self.canvas.invalidate()
            self._on_selection()
            self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} texte(s) modifié(s)').format(len(todo)), 5000)
        return len(todo)

    def merge_texts(self):
        """Textes choisis (du premier niveau) réunis en un texte de plusieurs
        lignes (`core.textmerge`), au rang du premier d'entre eux ; annulable."""
        from ...core import text as TX
        from ...core import textmerge as TM
        sel = [t for t in self.canvas.selection if TM.mergeable(t)]
        out = TM.merge(sel)
        if out is None:
            QMessageBox.information(self, tr('Réunir les textes'), tr(
                'Sélectionnez au moins deux textes (ni sur courbe, ni en arc, ni dans un cadre).'))
            return None
        out.outline = TX.outline_for(out)
        self.push_undo()
        from ...core.combine import traced
        before, made = self._ops_before(sel), {out.id: traced(sel)}
        ids = {id(t) for t in sel}
        target, index = None, None
        for L in self.canvas.doc.layers:
            for i, it in enumerate(L.items):
                if id(it) in ids and target is None:
                    target, index = L, i
            L.items = [it for it in L.items if id(it) not in ids]
        target = target or self.canvas.doc.active_layer
        target.items.insert(min(index or 0, len(target.items)), out)
        self._ops_follow(before, made, lost=True)        # comme Combiner : si l'opération les visait tous (19/12)
        self.canvas.invalidate()
        self.canvas.select([out])
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} textes réunis : {1} ligne(s)').format(
            len(sel), out.text.count('\n') + 1), 6000)
        return out

    def text_typographic(self) -> int:
        """Ponctuation typographique des textes choisis (sinon de tous) ;
        rend le nombre de textes changés."""
        from ...core.textops import typographic
        changes = [(t, typographic(t.text)) for t in self._texts()]
        changes = [(t, s) for t, s in changes if s != t.text]
        if not self._retext(changes):
            return 0
        self.statusBar().showMessage(tr('{0} texte(s) modifié(s)').format(len(changes)), 5000)
        return len(changes)

    def find_replace(self, find: str, repl: str, *, case: bool = False, whole: bool = False) -> int:
        """Remplace dans les textes de la sélection (sinon de tout le dessin) ;
        rend le nombre de remplacements."""
        from ...core.textops import find_replace
        changes, total = [], 0
        for t in self._texts():
            s, n = find_replace(t.text, find, repl, case=case, whole=whole)
            if n:
                changes.append((t, s))
                total += n
        if not self._retext(changes):
            return 0
        self.statusBar().showMessage(tr('{0} remplacement(s) dans {1} texte(s)').format(total, len(changes)), 6000)
        return total

    def spell_language(self) -> str:
        """Langue du correcteur : le réglage F10, sinon celle du poste."""
        from PySide6.QtCore import QLocale
        return str(self.settings.value('texte/langue_orthographe', '') or '').strip() or QLocale.system().bcp47Name()

    def spell_check(self, exec_dialog: bool = True):
        """Orthographe des textes de la sélection, sinon de tout le dessin. Rend la fenêtre, None s'il n'y a rien à revoir."""
        from ...core import spell as SP
        from ..spell_dialog import SpellDialog, SpellSession
        texts = self._texts()
        if not texts:
            self.statusBar().showMessage(tr('Aucun texte à relire.'), 6000)
            return None
        lang = self.spell_language()
        checker = SP.open_checker(lang) or (None if lang == 'fr-FR' else SP.open_checker('fr-FR'))
        if checker is None:
            QMessageBox.information(self, tr('Orthographe'),
                                    tr('Pas de correcteur pour « {0} » sur ce poste : ajouter la langue dans les paramètres '
                                       'de Windows, ou la choisir dans F10 › Texte.').format(lang))
            return None

        def show(t):
            self.canvas.select([t])
        session = SpellSession(texts, checker, lambda t, s: self._retext([(t, s)]), self._spell_words(),
                               self._spell_add_word)
        if session.finished():
            checker.close()
            self.statusBar().showMessage(tr('Aucune faute dans {0} texte(s).').format(len(texts)), 6000)
            return None
        dlg = SpellDialog(self, session, show)
        self.last_spell_dialog = dlg
        if not exec_dialog:
            return dlg
        dlg.exec()
        checker.close()
        self.statusBar().showMessage(tr('{0} correction(s).').format(session.replacements), 6000)
        return dlg

    def texts_in(self, scope: str) -> list:
        """Les textes de 'selection', 'layer' (le plan actif) ou 'all' (tous les plans, masqués compris), sauf les
        verrouillés."""
        doc = self.canvas.doc
        pool = self.canvas.selection if scope == 'selection' else [
            it for L in ([doc.active_layer] if scope == 'layer' else doc.layers) if not L.locked
            for it in L.items if not it.locked]
        return [t for t in _leaves(pool) if isinstance(t, Text)]

    def find_replace_dialog(self, exec_dialog: bool = True):
        """La fenêtre Rechercher / remplacer. Rend ce qui a été changé (voir `replace_in_texts`) ; None : rien."""
        from ..find_replace_dialog import FindReplaceDialog
        title = tr('Rechercher / remplacer')
        if not self.texts_in('selection') and not self.texts_in('all'):
            QMessageBox.information(self, title, tr('Aucun texte.'))
            return None
        dlg = FindReplaceDialog(self, self.texts_in, bool(self.texts_in('selection')),
                                self.settings.value('texte/rechercher', '') or '')
        self.last_find_dialog = dlg
        if not exec_dialog or not dlg.exec():
            return None
        v = dlg.values()
        if v['text'] and v['find']:
            self.settings.setValue('texte/rechercher', v['find'])
        got = self.replace_in_texts(v)
        if not any(got.values()):
            if v['text'] and v['find'] and not (v['size'] or v['font'] or v['comp']):
                QMessageBox.information(self, title, tr('« {0} » introuvable.').format(v['find']))
            else:
                QMessageBox.information(self, title, tr('Rien à changer.'))
        return got

    def replace_in_texts(self, p: dict) -> dict:
        """Ce que demande `p` (voir `FindReplaceDialog.values`), annulable d'un coup. Rend les nombres de changements :
        'text' (remplacements), 'size', 'font', 'comp' (textes)."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        from ...core.textops import find_replace
        got = {'text': 0, 'size': 0, 'font': 0, 'comp': 0}
        plan = []
        for t in self.texts_in(p.get('scope', 'all')):
            new = {}
            if p.get('text') and p.get('find'):
                s, n = find_replace(t.text, p['find'], p.get('repl', ''), case=bool(p.get('case')), whole=bool(p.get('whole')))
                if n:
                    new['text'] = s
                    got['text'] += n
            if p.get('size') and float(p.get('new_size', 0.0)) > 0.0:
                size = float(p['new_size'])
                wanted = p.get('all_sizes') or (p.get('old_size') is not None and abs(t.size - float(p['old_size'])) < 5e-4)
                if wanted and abs(t.size - size) >= 5e-4:
                    new['size'] = size
                    got['size'] += 1
            if p.get('font') and p.get('new_font'):
                fx = TX.char_fx(t)
                inner = any(f.get('font') == p.get('old_font') or (p.get('all_fonts') and 'font' in f) for f in fx.values())
                if (t.font != p['new_font'] and (p.get('all_fonts') or t.font == p.get('old_font'))) or inner:
                    new['font'] = p['new_font']
                    got['font'] += 1
            if p.get('comp') and float(p.get('ratio', 0.0)) > 0.0:
                ratio = float(p['ratio']) / 100.0
                if abs(t.width_ratio - ratio) >= 5e-4 or 'fit' in t.extra:
                    new['comp'] = ratio
                    got['comp'] += 1
            if new:
                plan.append((t, new))
        if not plan:
            return got
        self.push_undo(tr('Rechercher / remplacer'))
        for t, new in plan:
            if 'text' in new:
                t.text = new['text']
            if 'size' in new:
                t.size = new['size']
            if 'font' in new:
                fx = TX.char_fx(t)
                if p.get('all_fonts') or t.font == p.get('old_font'):
                    if 'vnd_obj' in t.extra:
                        t.spacing = 0.0                  # interlettrage calé sur l'ancienne police
                    if not p.get('all_fonts') or t.font != new['font']:
                        t.font = new['font']
                keep = {}
                for i, f in fx.items():
                    f = dict(f)
                    if 'font' in f and (p.get('all_fonts') or f['font'] == p.get('old_font')):
                        del f['font']
                        if not p.get('all_fonts') and t.font != new['font']:
                            f['font'] = new['font']
                    keep[i] = f
                TX.set_char_fx(t, keep)
            if 'comp' in new:
                t.extra.pop('fit', None)                 # une largeur imposée reprendrait la main
                t.width_ratio = new['comp']
            t.outline = TX.outline_for(t)
            drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} remplacement(s), {1} taille(s), {2} police(s), {3} compression(s)').format(
            got['text'], got['size'], got['font'], got['comp']), 6000)
        return got
