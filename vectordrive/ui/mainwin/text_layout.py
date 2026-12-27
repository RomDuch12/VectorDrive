"""Fenêtre principale : saisie de texte, texte sur courbe et sur arc, texte dans une forme, colonnes, tableaux.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `TextLayoutMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLabel, QMessageBox, QDialog

from ...core.document import Group, Shape, Text
from ...core.geom import Affine
from ...core.holes import is_hole
from ..canvas import _leaves
from ...i18n import tr

from ._shared import ReferenceGrid


class TextLayoutMixin:
    """Méthodes de la fenêtre principale : saisie de texte, texte sur courbe et sur arc, texte dans une forme,
    colonnes, tableaux."""

    def text_to_curves(self) -> None:
        from ...core import fonts
        from ...core import text as TX
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        for t in texts:
            if not t.outline and fonts.is_available(t.font):     # contour pas encore calculé (police présente :
                try:                                             # pas d'Arial de remplacement)
                    t.outline = TX.outline_for(t)
                except Exception:                        # noqa: BLE001 — police illisible
                    pass
        texts = [t for t in texts if t.outline]
        if not texts:
            self.statusBar().showMessage(tr('En courbes : aucun texte sélectionné (ou sa police manque)'), 6000)
            return
        new = [Shape(path=t.outline, tool=t.tool, name=t.text[:30]) for t in texts]
        done = {id(t): x for t, x in zip(texts, new)}
        sel = [done.get(id(s), s) for s in self.canvas.selection]
        self.push_undo()
        self._knife_apply({k: [x] for k, x in done.items()}, select=False)     # à leur place, dans leur groupe aussi
        self.canvas.invalidate()
        self.canvas.select(sel)
        self._on_doc_changed()

    # --- texte -------------------------------------------------------------
    def new_text(self, x: float, y: float) -> None:
        """Un nouveau texte à écrire en (x, y) : l'outil Texte, le curseur posé là — la frappe écrit dans le dessin,
        avec la mise en forme de l'onglet Mise en forme."""
        if self.canvas.tool != 'text':
            self.set_tool('text')
        self.canvas.tool_obj.start((x, y))
        self.canvas.setFocus()

    # --- saisie dans le dessin (outil Texte) ----------------------------------------------------------------------
    def typing_tool(self):
        """L'outil Texte, s'il a une saisie en cours."""
        from .. import tools as T
        tool = self.canvas.tool_obj
        return tool if isinstance(tool, T.TextTool) and tool.active() else None

    def finish_typing(self) -> None:
        tool = self.typing_tool()
        if tool is not None:
            tool.finish()

    def typing_focus(self, src=None) -> None:
        """Après un champ de Mise en forme validé pendant la saisie : la frappe revient au dessin — sauf quand on l'a
        validé en prenant un autre champ (clic, Tab) : celui-ci garde la main (`src` : le champ validé)."""
        if self.typing_tool() is None:
            return
        if src is not None:
            from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QPlainTextEdit,
                                           QTextEdit)
            f = QApplication.focusWidget()
            if f is not None and f is not self.canvas and f is not src and not src.isAncestorOf(f) \
                    and isinstance(f, (QLineEdit, QAbstractSpinBox, QComboBox, QTextEdit, QPlainTextEdit)):
                return
        self.canvas.setFocus()

    def typable(self, item) -> bool:
        """Un texte qui se reprend dans le dessin : droit (ni courbe, ni en arc, ni de droite à gauche), de premier
        niveau, hors cadre, pas gelé."""
        from ...core import text as TX
        return isinstance(item, Text) and TX.straight(item) and not item.extra.get('box') and not item.locked \
            and self.canvas.doc.layer_of(item) is not None

    def new_text_height(self) -> float:
        from .. import text_presets as TP
        try:
            return max(float(TP.new_text_format(self.settings)['attrs'].get('size', 5.0)), 0.05)
        except (TypeError, ValueError):
            return 5.0

    def typed_text_new(self, at, text: str) -> Text:
        """Première lettre d'un texte écrit dans le dessin : le texte, avec la mise en forme des nouveaux textes
        (préréglage choisi, champs de Mise en forme sans sélection, largeur imposée donnée avant), est ajouté — un
        pas d'annulation pour toute sa saisie — et sélectionné."""
        import copy
        from ...core import text as TX
        from .. import text_presets as TP
        fmt = TP.new_text_format(self.settings)
        a = fmt['attrs']
        t = Text(text=text, font=str(a.get('font', 'Arial')), size=float(a.get('size', 5.0)),
                 matrix=Affine.translation(float(at[0]), float(at[1])), align=str(a.get('align', 'left')),
                 spacing=float(a.get('spacing', 0.0)), line_spacing=float(a.get('line_spacing', 1.2)),
                 width_ratio=float(a.get('width_ratio', 1.0)), tool=self.canvas.current_tool_index)
        for k, val in fmt['extra'].items():
            if k in TX.FORMAT_EXTRA:
                t.extra[k] = copy.deepcopy(val)
        fit = getattr(self, 'next_text_fit', None)
        if fit:
            t.extra['fit'] = dict(fit)
            self.next_text_fit = None
        t.outline = TX.outline_for(t)
        was, redo = self.modified, list(self._redo)
        self.push_undo(tr('Texte'))
        self._typed_new = (t, getattr(self, '_undo_pushes', 0), was, redo)    # effacé avant la fin : pas retiré
        self.canvas.doc.add(t)
        self.canvas.invalidate()
        self.canvas.select([t])
        self._on_doc_changed()
        return t

    def typed_text_begin(self, t: Text) -> None:
        """Première frappe dans un texte repris : un pas d'annulation pour toute la saisie ; le paragraphe TypeEdit
        d'origine n'est plus valable."""
        from ...core.document import drop_source_object
        self.push_undo(tr('Texte'))
        drop_source_object(t)

    def typed_text_changed(self, t: Text) -> None:
        """Une frappe : le texte remis en page, à sa place (le reste du dessin à jour à la fin de la saisie)."""
        from ...core import text as TX
        t.outline = TX.outline_for(t)
        self.canvas.invalidate([t])
        self.work_activity()
        if not self.modified:
            self.modified = True
            self._title()

    def typed_text_done(self, t: Text, begun: bool) -> None:
        """Fin de la saisie : un texte qu'elle a vidé s'en va (un texte neuf écrit puis effacé : son pas d'annulation
        aussi, rien n'a changé) ; sinon calques, liens, sélection à jour."""
        new, self._typed_new = getattr(self, '_typed_new', None), None
        if not begun:
            return
        v = t.extra.get('vertical')
        src = v['text'] if isinstance(v, dict) and isinstance(v.get('text'), str) else t.text
        was = None
        if not src.strip():
            layer = self.canvas.doc.layer_of(t)
            if layer is not None:
                layer.items = [x for x in layer.items if x is not t]
            self.canvas.select([x for x in self.canvas.selection if x is not t])
            self.canvas.invalidate()
            if new is not None and new[0] is t and new[1] == getattr(self, '_undo_pushes', 0) and self._undo:
                self._undo.pop()
                self._redo[:] = new[3]
                was = new[2]
        self._on_selection()
        self._on_doc_changed()
        if was is not None and self.modified != was:    # le dessin redevient tel qu'avant le texte
            self.modified = was
            self._title()

    def type_in_text(self, t: Text, at=None, double: bool = False, sp=None) -> None:
        """Le texte `t` repris dans le dessin : l'outil Texte, le curseur au plus près du point `at` (sinon à la
        fin) — la frappe le modifie là où il est. `double` : repris par un double clic en `at` (`sp` : ce point à
        l'écran), son mot est sélectionné (le clic suivant : la ligne ; puis tout le texte)."""
        if self.canvas.tool != 'text':
            self.set_tool('text')
        self.canvas.tool_obj.edit(t, at=at)
        if double and at is not None:
            from PySide6.QtCore import QPointF
            self.canvas.tool_obj.double_clicked(
                sp if sp is not None else self.canvas.view().map(QPointF(float(at[0]), float(at[1]))))
        self.canvas.setFocus()

    def font_recognize_dialog(self, exec_dialog: bool = True, start: str | None = None):
        """« Reconnaître une police… » : les polices du poste les plus proches de lettres en courbes sélectionnées ou
        d'une image (`ui.font_recognize`) ; `start` : la source d'emblée ('selection', 'image', 'presse-papiers').
        Rend la fenêtre."""
        from ..font_recognize import FontRecognizeDialog
        dlg = FontRecognizeDialog(self, start)
        if exec_dialog:
            dlg.exec()
            dlg.deleteLater()
        return dlg

    def font_panel(self):
        """Le contenu du panneau « Reconnaître une police » (`ui.font_recognize`), fait la première fois."""
        from ..columns import inner, narrow
        from ..font_recognize import FontRecognizeDialog
        d = self.dock_fonts
        w = inner(d.widget())
        if not isinstance(w, FontRecognizeDialog):
            w = FontRecognizeDialog(self, docked=d)
            d.setWidget(narrow(w))                       # large : défile, sa colonne rétrécit (29/11)
        return w

    def show_font_panel(self, start: str | None = None):
        """« Reconnaître une police… » : son panneau, dans la colonne choisie (clic droit sur sa barre : colonne de
        gauche ou de droite), mis devant ; l'image pointe de nouveau sur la dernière capture. Rend son contenu."""
        d = self.dock_fonts
        had = d.widget() is not None
        p = self.font_panel()
        if had or start:                                 # déjà faite : de nouveau sur la dernière capture
            p.renew(start)
        cols = getattr(self, 'columns', None)
        if cols is not None and not d.isFloating() \
                and not self.settings.value('panneaux_colonnes/place/polices', ''):
            cols.move(d, cols.side(d) or 'droite')       # la première fois : en onglet dans sa colonne, retenu
        else:
            d.setVisible(True)
            d.raise_()
        p.go.setFocus()                                  # Entrée : reconnaître ; Échap : arrêter
        return p

    def apply_recognized_font(self, name: str) -> int:
        """La police `name` mise aux textes sélectionnés (un pas d'annulation) ; rend le nombre de textes changés.
        Sans texte sélectionné : elle devient celle des prochains textes, et la barre de texte la montre — comme un
        choix dans la liste des polices (`TextBar.apply`)."""
        return int(self.textbar.apply('font', name) or 0)

    def _cursor_doc(self):
        """Le point du dessin sous la souris."""
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QCursor
        return self.canvas.to_doc(QPointF(self.canvas.mapFromGlobal(QCursor.pos())))

    def insert_spring(self) -> bool:
        """Ressort (TypeEdit) au curseur du texte qui s'écrit : l'espace libre de la ligne se partage entre ses
        ressorts. Sans saisie : dit comment faire."""
        from ...core.text import SPRING
        tool = self.typing_tool()
        if tool is None:
            self.statusBar().showMessage(tr('Ressort : avec l\'outil Texte, cliquez dans le texte à l\'endroit voulu, '
                                            'puis Ressort (ou la touche Tab)'), 8000)
            return False
        tool.insert(SPRING)
        tool.wake()
        self.canvas.setFocus()
        return True

    def leave_text_mode(self) -> None:
        """Retour : le texte en cours fini, l'outil Sélection, plus de sélection — l'onglet d'avant revient."""
        self.finish_typing()
        self.A['tool_select'].trigger()
        self.canvas.select([])
        self._on_selection()

    def _add_items(self, items: list) -> None:
        self.push_undo()
        for it in items:
            self.canvas.doc.add(it)
        self.canvas.invalidate()
        self.canvas.select(items)
        self._on_doc_changed()

    def _put_on_curve(self, t: Text, curve: Shape) -> None:
        """Le texte `t` sur la courbe, qui disparaît sauf si Maj est enfoncée (TypeEdit)."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        if '\n' in t.text:
            QMessageBox.information(self, tr('Texte sur courbe'), tr('Un texte sur courbe tient sur une seule ligne.'))
            return
        self.push_undo(tr('Texte sur courbe'))
        for k in ('box', 'fit', 'arc', 'arc_warp', 'path_offset', 'path_mirror'):
            t.extra.pop(k, None)
        t.extra['on_path'] = curve.path.contours[0]
        t.outline = TX.outline_for(t)
        drop_source_object(t)
        if not self._shift_held():
            layer = self.canvas.doc.layer_of(curve)
            if layer is not None:
                follow = self._ops_guard([curve])
                layer.items = [x for x in layer.items if x is not curve]
                follow()
        self.canvas.select([t])
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()

    def text_on_path(self) -> None:
        from ...core import text as TX
        from ..dialogs import TextDialog
        shapes = [s for s in self.canvas.selection if isinstance(s, Shape) and s.path.contours]
        texts = [t for t in self.canvas.selection if isinstance(t, Text)]
        if len(shapes) != 1 or len(texts) > 1:
            QMessageBox.information(self, tr('Texte sur courbe'), tr('Sélectionnez une seule courbe, et le texte à y poser.'))
            return
        if texts:
            self._put_on_curve(texts[0], shapes[0])
            return
        contour = shapes[0].path.contours[0]
        dlg = TextDialog(self, font=self.settings.value('texte/police', 'Arial'),
                         height=float(self.settings.value('texte/hauteur', 5.0)), align='center')
        if not dlg.exec():
            return
        v = dlg.values()
        t = Text(text=v['text'], font=v['font'], size=v['height'], align=v['align'],
                 spacing=v['spacing'], tool=shapes[0].tool)
        t.extra['on_path'] = contour
        t.outline = TX.outline_for(t)
        self._add_items([t])

    def _circle_of_selection(self):
        """(centre, rayon) si la sélection est un seul cercle."""
        sel = self.canvas.selection
        return self._circle_of(sel[0]) if len(sel) == 1 else None

    @staticmethod
    def _circle_of(item):
        if not isinstance(item, Shape) or len(item.path.contours) != 1:
            return None
        c = item.path.contours[0]
        params = [s.circle_params() for s in c.segments if hasattr(s, 'circle_params')]
        if not c.closed or not params or len(params) != len(c.segments) or None in params:
            return None
        (cx, cy), r = params[0][0], params[0][1]
        if any(abs(p[1] - r) > 1e-6 or abs(p[0][0] - cx) > 1e-6 or abs(p[0][1] - cy) > 1e-6 for p in params):
            return None
        return (cx, cy), r

    def text_on_arc(self, params: dict | None = None, target: Text | None = None):
        """Texte en arc : le texte `target` ou le texte sélectionné, sinon un nouveau. Distance cordale : l'arc passe
        par le milieu du texte et garde sa longueur pour corde. Rend le texte."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        from ..dialogs import ArcTextDialog
        sel = self.canvas.selection
        if target is None and len(sel) == 1 and isinstance(sel[0], Text):
            target = sel[0]
        if target is not None and '\n' in target.text:
            QMessageBox.information(self, tr('Texte en arc'), tr('Un texte en arc tient sur une seule ligne.'))
            return None
        old = dict(target.extra.get('arc') or {}) if target is not None else {}
        circ = None if target is not None else self._circle_of_selection()
        center, radius = circ if circ else (tuple(old.get('center') or self._view_center()), float(old.get('radius', 30.0)))
        if params is None:
            method = old.get('method') or ('angles' if self._ctrl_held() else 'circle' if circ or target is None or old
                                           else 'chord')
            dlg = ArcTextDialog(self, text=target.text if target is not None else '',
                                font=target.font if target is not None else self.settings.value('texte/police', 'Arial'),
                                height=target.size if target is not None else float(self.settings.value('texte/hauteur', 5.0)),
                                spacing=target.spacing if target is not None else 0.0, radius=radius, center=center,
                                method=method, position=old.get('position', 'top'), side=old.get('side', 'outside'),
                                chord=float(old.get('chord', 1.0)), start=float(old.get('start', 135.0)),
                                end=float(old.get('end', 45.0)))
            if not dlg.exec():
                return None
            params = dlg.values()
        v = params
        if not v['text'].strip():
            return None
        method = v.get('method', 'circle')
        arc = {'center': list(v.get('center') or center), 'radius': float(v['radius']), 'position': v['position'],
               'side': v['side'], 'method': method}
        if method == 'angles':
            arc.update(start=float(v['start']), end=float(v['end']))
        elif method == 'chord':
            length = TX.advance(v['text'], v['font'], v['height'], v['spacing'])
            if length <= 0.0:
                QMessageBox.information(self, tr('Texte en arc'), tr('Police introuvable ou texte vide.'))
                return None
            f = max(float(v['chord']), 1e-3)
            ux, uy = TX.arc_direction(v['position'])
            mx, my = self._arc_middle(target, old)
            arc['radius'] = TX.radius_from_chord(length, f)
            arc['center'] = [mx + ux * (f - arc['radius']), my + uy * (f - arc['radius'])]
            arc['chord'] = f
        if target is None:
            tool = self.canvas.selection[0].tool if circ else self.canvas.current_tool_index
            t = Text(text=v['text'], font=v['font'], size=v['height'], align='center', spacing=v['spacing'], tool=tool)
            t.extra['arc'] = arc
            t.outline = TX.outline_for(t)
            self._add_items([t])
            self._arc_tight(t)
            return t
        self.push_undo(tr('Texte en arc'))
        t = target
        t.text, t.font, t.size, t.spacing, t.align = v['text'], v['font'], v['height'], v['spacing'], 'center'
        for k in ('fit', 'box', 'arc_warp', 'path_mirror'):
            t.extra.pop(k, None)
        t.extra['arc'] = arc
        t.outline = TX.outline_for(t)
        drop_source_object(t)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self._arc_tight(t)
        return t

    def _arc_tight(self, t) -> None:
        """Entre deux angles trop proches, les lettres se serrent, jusqu'à se chevaucher : on le dit."""
        if 'start' in t.extra['arc'] and t.spacing < 0.0:
            self.statusBar().showMessage(tr('Le texte est plus long que l\'arc : ses lettres se serrent.'), 8000)

    def _arc_middle(self, t, old: dict) -> tuple[float, float]:
        """Le milieu de la ligne de base : celui de la corde d'un arc déjà posé, celui du texte droit, sinon la vue."""
        from ...core import text as TX
        if t is None:
            return self._view_center()
        if old:
            ux, uy = TX.arc_direction(old.get('position', 'top'))
            d = float(old['radius']) - float(old.get('chord', 0.0))
            return old['center'][0] + ux * d, old['center'][1] + uy * d
        bb = t.bbox()
        if not bb:
            return t.matrix.apply((0.0, 0.0))
        m = t.matrix
        rotated = abs(m.b) > 1e-9 or abs(m.c) > 1e-9
        return (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2 if rotated else m.apply((0.0, 0.0))[1]

    def edit_texts(self, texts: list) -> int:
        """Formulaire commun des textes sélectionnés (double-clic sur l'un d'eux) : les champs modifiés vont à tous, comme
        depuis l'onglet Mise en forme, en un pas d'annulation. Rend le nombre de réglages changés."""
        from ...core import text as TX
        from .. import text_presets as TP
        from ..dialogs import TextsDialog
        from ..textbar import selected_texts
        rows = []
        for t in texts:
            v = TP.values(TX.text_format(t))
            fit = t.extra.get('fit') or {}
            v['fit_width'] = float(fit.get('width', 0.0) or 0.0)
            v['fit_mode'] = fit.get('mode') or 'spacing'
            rows.append(v)
        dlg = TextsDialog(self, rows)
        if not dlg.exec():
            return 0
        ch = dlg.changes()
        if not ch:
            return 0
        keep = list(self.canvas.selection)
        if {id(t) for t in selected_texts(self)} != {id(t) for t in texts}:
            self.canvas.select(texts)                    # l'onglet Mise en forme va aux textes sélectionnés
        bar = self.textbar
        n = 0
        with self.one_undo(tr('Mise en forme des textes')) as step:
            for f in ('font', 'size', 'width', 'italic', 'spacing', 'line_spacing', 'spacing_mode', 'align'):
                if f in ch:
                    n += bool(bar.apply(f, ch[f]))
            if 'fit_width' in ch or 'fit_mode' in ch:    # après l'interlettrage et la largeur, qui la retirent
                n += bool(bar.set_fit(ch.get('fit_width'), ch.get('fit_mode')))
            step['used'] = n > 0
        if [id(x) for x in self.canvas.selection] != [id(x) for x in keep]:
            self.canvas.select(keep)
        self.refresh_text_bars()
        self.statusBar().showMessage(tr('{0} textes : {1} réglage(s) changé(s)').format(len(texts), n), 5000)
        return n

    def edit_text(self, t: Text) -> None:
        from ...core import text as TX
        from ...core.document import drop_source_object
        from ..dialogs import TextDialog
        fit = t.extra.get('fit') or {}
        dlg = TextDialog(self, text=t.text, font=t.font, height=t.size, align=t.align,
                         spacing=t.spacing, line_spacing=t.line_spacing,
                         fit_width=fit.get('width', 0.0), fit_mode=fit.get('mode', 'spacing'))
        if not dlg.exec():
            return
        v = dlg.values()
        self.push_undo()
        t.text, t.font, t.size = v['text'], v['font'], v['height']
        if v['line_spacing'] != t.line_spacing:
            t.extra.pop('line_mode', None)               # la valeur donnée remplace le mode d'interligne
        t.align, t.line_spacing = v['align'], v['line_spacing']
        if v['fit']['width'] > 0:
            keep = fit if fit.get('mode') == v['fit']['mode'] == 'size' else {}     # sa hauteur de boîte, sa taille
            t.extra['fit'] = {**keep, **v['fit']}
        else:
            t.extra.pop('fit', None)
            t.spacing, t.width_ratio = v['spacing'], 1.0
        t.outline = TX.outline_for(t)
        drop_source_object(t)                 # le paragraphe TypeEdit d'origine n'est plus valable
        self.canvas.invalidate([t])
        self._on_selection()
        self._on_doc_changed()

    def replace_font_dialog(self) -> None:
        from ..dialogs import FontBox, _buttons
        texts = self._texts()
        if not texts:
            QMessageBox.information(self, tr('Changer la police'), tr('Aucun texte.'))
            return
        dlg = QDialog(self)
        from ..fit import release
        release(dlg)                                     # fermée : détruite, pas gardée
        dlg.setWindowTitle(tr('Changer la police'))
        form = QFormLayout(dlg)
        form.addRow(QLabel(tr('{0} texte(s)').format(len(texts))))
        box = FontBox()
        box.setCurrentFont(texts[0].font)
        form.addRow(tr('Police'), box)
        _buttons(dlg, form)
        if dlg.exec() and box.currentText().strip():     # (champ effacé : pas de texte sans police)
            self.replace_font(texts, box.currentText())

    def replace_font(self, texts: list, font: str) -> int:
        """Change la police des textes (mis en page à nouveau, à la même
        place) ; un texte TypeEdit devient un texte VectorDrive."""
        from ...core import text as TX
        from ...core.document import drop_source_object
        n = 0
        for t in texts:
            fx = TX.char_fx(t)
            mixed = any('font' in f for f in fx.values())
            if t.font == font and not mixed:
                continue
            if not n:                          # (rien à changer : pas de pas vide, Refaire reste)
                self.push_undo()
            if 'vnd_obj' in t.extra:
                t.spacing = 0.0                # interlettrage calé sur l'ancienne police
            t.font = font
            if mixed:                          # tout le texte change : les lettres aussi
                TX.set_char_fx(t, {i: {k: v for k, v in f.items() if k != 'font'} for i, f in fx.items()})
            t.outline = TX.outline_for(t)
            drop_source_object(t)
            n += 1
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} texte(s) changé(s) de police').format(n), 5000)
        return n

    def liquify_params(self):
        """Les réglages retenus du pinceau de Liquéfier."""
        from ...core import liquify as LQ
        last = self.settings.value('cad/liquefier', None)
        return LQ.params_from(last if isinstance(last, dict) else None)

    def liquify_options(self, params: dict | None = None):
        """Les réglages du pinceau ; ils valent aussi pour l'outil en cours et prennent la main sur lui."""
        from dataclasses import asdict
        from ...core import liquify as LQ
        kinds = [('warp', tr('Déformer')), ('twirl', tr('Tordre')), ('pucker', tr('Contracter')), ('bloat', tr('Dilater')),
                 ('scallop', tr('Festonner')), ('crystallize', tr('Cristalliser')), ('wrinkle', tr('Froisser'))]
        cur = asdict(self.liquify_params())
        spec = [('kind', str, cur['kind'], tr('Ce que fait le pinceau')),
                ('width', float, cur['width'], tr('Largeur du pinceau (mm)')),
                ('height', float, cur['height'], tr('Hauteur du pinceau (mm)')),
                ('angle', float, cur['angle'], tr('Angle du pinceau (°)')),
                ('intensity', float, cur['intensity'], tr('Force (0 à 1)')),
                ('detail', float, cur['detail'], tr('Détail ajouté (1 à 10)')),
                ('simplify_on', bool, cur['simplify_on'], tr('Retirer ensuite les points inutiles')),
                ('simplify', float, cur['simplify'], tr('Force du retrait (0 à 100)')),
                ('rate', float, cur['rate'], tr('Tordre : vitesse (°, négatif : l’autre sens)')),
                ('complexity', float, cur['complexity'], tr('Festonner, cristalliser, froisser : complexité (0 à 15)')),
                ('horizontal', float, cur['horizontal'], tr('Froisser : à l’horizontale (0 à 1)')),
                ('vertical', float, cur['vertical'], tr('Froisser : à la verticale (0 à 1)'))]
        p = self._ask('liquefier', tr('Liquéfier'), spec, choices={'kind': kinds}, params=params)
        if p is None:
            return None
        got = LQ.params_from(p)
        self.settings.setValue('cad/liquefier', asdict(got))
        if self.canvas.tool == 'liquify':
            self.canvas.tool_obj.params = got
        else:
            self.set_tool('liquify')
        return got

    def _item_double_clicked(self, item) -> None:
        if isinstance(item, Text) and any(s is item for s in self.canvas.selection):
            from ..textbar import selected_texts
            texts = [item] + [t for t in selected_texts(self) if t is not item]   # celui double-cliqué montré
            if len(texts) > 1:                           # plusieurs textes sélectionnés : le formulaire commun
                self.edit_texts(texts)
                return
        if isinstance(item, Shape) and 'script' in item.extra:
            self.edit_script_object(item)
        elif isinstance(item, Shape) and 'sketch' in item.extra:
            self.edit_sketch(item)
        elif isinstance(item, Shape) and self._has_history(item):
            self.solid_history(item)
        elif isinstance(item, Group) and 'codeplate' in item.extra:
            self.edit_code_plate(item)
        elif isinstance(item, Group) and 'barcode' in item.extra:
            self.edit_barcode(item)
        elif isinstance(item, Text) and 'box' in item.extra:
            self.edit_text_box(item)
        elif isinstance(item, Group) and 'text_flow' in item.extra:
            self.text_flow_edit(item)
        elif isinstance(item, Group) and 'braille' in item.extra:
            self.edit_braille(item)
        elif isinstance(item, Group) and 'halftone' in item.extra:
            self.edit_halftone(item)
        elif isinstance(item, Group) and 'graduation' in item.extra:
            self.edit_graduation(item)
        elif isinstance(item, Group) and 'dial' in item.extra:
            self.edit_dial(item)
        elif is_hole(item):
            self.edit_holes([item])
        elif isinstance(item, Group) and 'hatch' in item.extra:
            self.edit_hatch(item)
        elif isinstance(item, Group) and 'shadow' in item.extra:
            self.edit_shadow(item)
        elif isinstance(item, Group) and 'envelope' in item.extra:
            self.edit_envelope(item)
        elif isinstance(item, Group) and 'path_bend' in item.extra:
            self.bend_edit(item)
        elif isinstance(item, Group) and 'stamp' in item.extra:
            self.edit_stamp(item)
        elif isinstance(item, Group) and 'columns' in item.extra:
            self.edit_columns(item)
        elif isinstance(item, Group) and 'text_columns' in item.extra:
            self.text_table(target=item)
        elif isinstance(item, Group) and 'tolerance' in item.extra and self._is_gdt(item):
            self.canvas.select([item])
            self.gdt_frame(item)
        elif isinstance(item, Text) and item.extra.get('arc'):
            self.text_on_arc(target=item)
        elif isinstance(item, Text) and self.typable(item):
            sp, self.canvas.last_double = getattr(self.canvas, 'last_double', None), None
            at = self.canvas.to_doc(sp) if sp is not None else self._cursor_doc()
            self.type_in_text(item, at, double=True, sp=sp)   # repris dans le dessin, là où il est double-cliqué
        elif isinstance(item, Text):
            self.edit_text(item)
        elif isinstance(item, Group) and 'cote' in item.extra and self._is_dim(item):
            self.canvas.select([item])
            self.edit_dim(item)
        elif isinstance(item, Shape) and self._is_form(item):
            self.canvas.select([item])
            self.edit_form(item)
        elif isinstance(item, Shape):
            self.canvas.select([item])
            self.set_tool('node')

    # --- texte dans un cadre, combiner, répartir ----------------------------------
    def _rect_of_selection(self):
        sel = self.canvas.selection
        if len(sel) == 1 and isinstance(sel[0], Shape) and len(sel[0].path.contours) == 1 \
                and sel[0].path.contours[0].closed:
            return sel[0].bbox()
        return None

    def text_in_box(self, box=None, params: dict | None = None):
        """Texte dans un rectangle : `box`, la forme fermée sélectionnée, sinon glissé à la souris (F2 : en chiffres).
        Rend le texte."""
        from ...core import text as TX
        from ..dialogs import BoxTextDialog
        chosen = self._rect_of_selection()
        bb = box or chosen
        if bb is None:
            from .. import tools as T
            self.canvas.tool = 'pick_point'
            self.canvas.snap.clear_tracking()
            self.canvas.tool_obj = T.DragRectTool(self.canvas, lambda b: self.text_in_box(b), self._text_box_numeric,
                                                  tr('Glissez le rectangle du texte ; F2 : ses dimensions en chiffres'))
            self.canvas.setCursor(self.canvas.tool_obj.cursor)
            return None
        if params is None:
            dlg = BoxTextDialog(self, font=self.settings.value('texte/police', 'Arial'))
            if not dlg.exec():
                return None
            params = dlg.values()
        v = params
        if not v['text'].strip():
            return None
        tool = self.canvas.selection[0].tool if chosen and box is None else self.canvas.current_tool_index
        t = Text(text=v['text'], font=v['font'], align=v['align'], line_spacing=v['line_spacing'], tool=tool)
        t.extra['box'] = {'x0': bb[0], 'y0': bb[1], 'x1': bb[2], 'y1': bb[3], 'stretch': bool(v.get('stretch')),
                          'compress': bool(v.get('compress')), 'middle': True}
        t.outline = TX.outline_for(t)
        if not t.outline:
            QMessageBox.information(self, tr('Texte dans un rectangle'), tr('Police introuvable ou cadre vide.'))
            return None
        self._add_items([t])
        return t

    def _text_box_numeric(self):
        """F2 pendant le tracé : largeur, hauteur, un des 9 points du cadre et ses coordonnées. Rend le rectangle."""
        from ..dialogs import _buttons, _spin
        s = self.settings
        cx, cy = self._view_center()
        dlg = QDialog(self)
        from ..fit import release
        release(dlg)                                     # fermée : détruite, pas gardée
        dlg.setWindowTitle(tr('Rectangle'))
        form = QFormLayout(dlg)
        w = _spin(float(s.value('texte/cadre_l', 60.0)), 0.01, 100000)
        h = _spin(float(s.value('texte/cadre_h', 20.0)), 0.01, 100000)
        grid = ReferenceGrid(lambda _p: None)
        x, y = _spin(cx, -1000000, 1000000), _spin(cy, -1000000, 1000000)
        form.addRow(tr('Largeur'), w)
        form.addRow(tr('Hauteur'), h)
        form.addRow(tr('Référence'), grid)
        form.addRow('X', x)
        form.addRow('Y', y)
        _buttons(dlg, form)
        self.last_box_numeric = (w, h, grid, x, y)
        if not dlg.exec():
            return None
        s.setValue('texte/cadre_l', w.value())
        s.setValue('texte/cadre_h', h.value())
        fx, fy = grid.point()
        x0, y0 = x.value() - fx * w.value(), y.value() - fy * h.value()
        return (x0, y0, x0 + w.value(), y0 + h.value())

    def _flow_spec(self, v: dict):
        from ...core.textflow import FlowSpec
        return FlowSpec(size=float(v['size']), fit=bool(v['fit']), line_spacing=float(v['line_spacing']),
                        margin=float(v['margin']), align=str(v['align']), middle=bool(v['middle']))

    def _flow_report(self, got) -> None:
        msg = tr('{0} ligne(s), hauteur {1:.2f} mm').format(len(got.lines), got.size)
        if got.rest:
            msg += ' — ' + tr('{0} mot(s) sans place').format(len(got.rest.split()))
        self.statusBar().showMessage(msg, 10000)

    def _flow_refused(self, got=None) -> None:
        title = tr('Texte dans une forme')
        if got is None:
            QMessageBox.information(self, title, tr('Cette forme est trop petite pour la marge demandée.'))
        else:
            QMessageBox.information(self, title, tr('Rien ne tient dans la forme : réduisez la taille ou la marge.'))

    def text_in_shape(self, params: dict | None = None):
        """Le texte, repris d'un texte sélectionné ou saisi, coule dans la plus grande forme fermée sélectionnée, en
        contournant les autres. Rend le groupe."""
        from ...core import textflow as TF
        from ...core.hatch import closed_path
        from ..textflow_dialog import TextFlowDialog
        title = tr('Texte dans une forme')
        sel = list(self.canvas.selection)
        shapes = [it for it in sel if isinstance(it, (Shape, Group))]
        sources = [it for it in sel if isinstance(it, Text)]
        closed = [(it, closed_path([it])) for it in shapes]
        closed = [(it, path) for it, path in closed if path is not None and path.contours and path.bbox()]

        def extent(pair) -> float:
            box = pair[1].bbox()
            return (box[2] - box[0]) * (box[3] - box[1])
        target, region = max(closed, key=extent) if closed else (None, None)
        obstacles = [path for it, path in closed if it is not target]
        if region is None or not region.contours:
            QMessageBox.information(self, title, tr('Sélectionnez une forme fermée, et le texte à y mettre s’il existe déjà.'))
            return None
        text = '\n'.join(t.text for t in sources)
        font = sources[0].font if sources else self.settings.value('texte/police', 'Arial')
        size = sources[0].size if sources else 5.0
        if params is None:
            dlg = TextFlowDialog(self, text=text, font=font, spec=TF.FlowSpec(size=size),
                                 gap=float(self.settings.value('cad/flow_gap', 2.0)) if obstacles else None)
            if not dlg.exec():
                return None
            params = dlg.values()
            if 'gap' in params:
                self.settings.setValue('cad/flow_gap', params['gap'])
        text, font = params.get('text', text), params.get('font', font)
        if not text.strip():
            return None
        spec = self._flow_spec({'size': size, 'fit': False, 'line_spacing': 1.2, 'margin': 1.0, 'align': 'center',
                                'middle': True, **params})

        def work() -> tuple:
            free = TF.carve(region, obstacles, float(params.get('gap', 2.0))) if obstacles else region
            return TF.build(text, font, free, spec, tool=target.tool)
        try:
            done = self._tracked(title, work)
        except ValueError:
            self._flow_refused()
            return None
        if done is None:                                 # annulé
            return None
        g, got = done
        if g is None:
            self._flow_refused(got)
            return None
        g.name = title
        doc = self.canvas.doc
        self.push_undo()
        layer = doc.layer_of(target) or doc.active_layer
        layer.items.append(g)
        from ...core.combine import traced
        follow, fused = self._ops_guard(sources), traced(sources)
        for t in sources:
            owner = doc.layer_of(t)
            if owner is not None:
                owner.items.remove(t)
        follow({g.id: fused} if fused else None)
        self.canvas.invalidate()
        self.canvas.select([g])
        self._on_doc_changed()
        self._flow_report(got)
        return g

    def text_flow_edit(self, g: Group, params: dict | None = None):
        """Double-clic : reprend le texte et les réglages ; la forme reste celle du groupe."""
        from ...core import textflow as TF
        from ..textflow_dialog import TextFlowDialog
        d = g.extra['text_flow']
        if params is None:
            dlg = TextFlowDialog(self, text=d.get('text', ''), font=d.get('font', 'Arial'), spec=TF.FlowSpec.from_dict(d))
            if not dlg.exec():
                return None
            params = dlg.values()
        text, font = params.get('text', d.get('text', '')), params.get('font', d.get('font', 'Arial'))
        if not text.strip():
            return None
        spec = self._flow_spec({**TF.FlowSpec.from_dict(d).to_dict(), **params})
        try:
            new, got = TF.rebuild(g, text, font, spec)
        except ValueError:
            self._flow_refused()
            return None
        if new is None:
            self._flow_refused(got)
            return None
        new.name = g.name
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        self._flow_report(got)
        return new

    def _columns_dialog(self, n: int, gap: float):
        from dataclasses import dataclass
        from ..dialogs import ParamsDialog

        @dataclass
        class Spec:                                      # (un champ ne lit pas un paramètre du même nom)
            columns: int = n
            gutter: float = gap
        dlg = ParamsDialog(self, tr('En colonnes'), Spec(), {'columns': tr('Nombre de colonnes'),
                                                             'gutter': tr('Écart entre colonnes (mm)')})
        if not dlg.exec():
            return None
        v = dlg.result_params()
        return max(1, v.columns), max(0.0, v.gutter)

    def _columns_group(self, t: Text, n: int, gutter: float) -> Group:
        from ...core import text as TX
        g = Group(children=TX.columns(t, n, gutter), tool=t.tool, name=tr('Colonnes'))
        g.extra['columns'] = {'n': n, 'gutter': gutter}
        return g

    def text_columns(self) -> None:
        sel = self.canvas.selection
        if len(sel) != 1 or not isinstance(sel[0], Text) or '\n' not in sel[0].text:
            QMessageBox.information(self, tr('En colonnes'), tr('Sélectionnez un texte de plusieurs lignes.'))
            return
        r = self._columns_dialog(int(self.settings.value('colonnes/nombre', 2)),
                                 float(self.settings.value('colonnes/ecart', 5.0)))
        if r is None:
            return
        self.settings.setValue('colonnes/nombre', r[0])
        self.settings.setValue('colonnes/ecart', r[1])
        self._replace_selection([self._columns_group(sel[0], *r)], one=sel)

    def edit_columns(self, g: Group) -> None:
        texts = [c for c in g.children if isinstance(c, Text)]
        if not texts:
            return
        r = self._columns_dialog(int(g.extra['columns'].get('n', 2)), float(g.extra['columns'].get('gutter', 5.0)))
        if r is None:
            return
        import copy as _copy
        t = _copy.copy(texts[0])
        t.text = '\n'.join(c.text for c in texts)
        new = self._columns_group(t, *r)
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def text_table(self, spec=None, target: Group | None = None):
        """Texte en colonnes : un nouveau, à partir du texte sélectionné s'il y en a un (ses lignes dans la première colonne),
        ou le groupe `target` à refaire. Rend le groupe."""
        from ...core import textcolumns as TC
        from ..text_columns_dialog import TextColumnsDialog
        doc = self.canvas.doc
        sel = self.canvas.selection
        source = sel[0] if target is None and len(sel) == 1 and isinstance(sel[0], Text) else None
        moved = (0.0, 0.0)
        if target is not None:
            old = TC.TextColumns.from_dict(target.extra['text_columns'])
            a, b = TC.build(old).bbox(), target.bbox()
            if a and b:                                  # le groupe a pu être déplacé depuis
                moved = (b[0] - a[0], b[1] - a[1])
                old.x += moved[0]
                old.y += moved[1]
        else:
            old = TC.TextColumns(border_tool=self.canvas.current_tool_index)
            cx, cy = self._view_center()
            old.x, old.y = cx, cy
            if source is not None:
                old.font, old.height = source.font, source.size
                old.x, old.y = source.matrix.apply((0.0, 0.0))
                TC.seed_from_lines(old, source.text.split('\n'))
        if spec is None:
            tools = [(i, f'{i + 1} — {t.name}') for i, t in enumerate(doc.tools)]
            dlg = TextColumnsDialog(self, old, tools, ReferenceGrid)
            self.last_text_table = dlg
            if not dlg.exec():
                return None
            spec = dlg.spec()
        g = TC.build(spec, tool=target.tool if target is not None else self.canvas.current_tool_index, name=tr('Texte en colonnes'))
        if not g.children:
            QMessageBox.information(self, tr('Texte en colonnes'), tr('Il n’y a ni texte ni bordure à poser.'))
            return None
        replaced = target if target is not None else source
        if replaced is None:
            self._add_items([g])
            return g
        self.push_undo(tr('Texte en colonnes'))
        out = self._replace_in_layers([replaced], {id(replaced): [g]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        return g

    def edit_text_box(self, t: Text) -> None:
        from ...core import text as TX
        from ...core.document import drop_source_object
        from ..dialogs import BoxTextDialog
        b = t.extra['box']
        dlg = BoxTextDialog(self, text=t.text, font=t.font, align=t.align, line_spacing=t.line_spacing,
                            stretch=b.get('stretch', False), width=b['x1'] - b['x0'], height=b['y1'] - b['y0'],
                            compress=b.get('compress', False))
        if not dlg.exec():
            return
        v = dlg.values()
        self.push_undo()
        t.text, t.font, t.align, t.line_spacing = v['text'], v['font'], v['align'], v['line_spacing']
        cx, cy = (b['x0'] + b['x1']) / 2, (b['y0'] + b['y1']) / 2
        t.extra['box'] = {'x0': cx - v['width'] / 2, 'y0': cy - v['height'] / 2,
                          'x1': cx + v['width'] / 2, 'y1': cy + v['height'] / 2, 'stretch': v['stretch'],
                          'compress': v['compress'], 'middle': b.get('middle', False)}
        t.outline = TX.outline_for(t)
        drop_source_object(t)
        self.canvas.invalidate([t])
        self._on_selection()
        self._on_doc_changed()
