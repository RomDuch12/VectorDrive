"""Fenêtre principale : presse-papiers, supprimer, grouper, zoom, alignement sur la plaque.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ClipboardMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import copy
import os

from PySide6.QtWidgets import QMessageBox

from ...core.document import Document, Group, Layer, Shape
from ...core.geom import Affine
from ..canvas import _leaves
from ...i18n import tr

from ._shared import _align_box, io_colors_keep


class ClipboardMixin:
    """Méthodes de la fenêtre principale : presse-papiers, supprimer, grouper, zoom, alignement sur la plaque."""

    # --- édition ------------------------------------------------------------
    CLIP_MARK = 'application/x-vectordrive-copie'

    def copy(self) -> None:
        tool = self.typing_tool()
        if tool is not None and tool.copy_selection():   # la sélection du texte qui s'écrit, pas l'objet
            return
        from ...core.document import struct_copy
        if not self.canvas.selection:                    # rien à copier : la copie d'avant reste à coller (24/12 : elle
            return                                       # était jetée, Coller en rendait la version pour TypeEdit)
        self._clipboard = [struct_copy(s) for s in self.canvas.selection]
        self._clipboard_colors = self.canvas.doc.tool_colors(self._clipboard)   # collé ailleurs : mêmes couleurs
        # presse-papiers du système : SVG (Inkscape, Illustrator…), marqué comme venant d'ici
        from PySide6.QtCore import QMimeData
        from PySide6.QtWidgets import QApplication
        from ...io import svg
        tmp = Document(layers=[Layer(name='VectorDrive', items=list(self._clipboard))],
                       tools=self.canvas.doc.tools)
        data = self._clip_data(lambda: svg.to_string(tmp, include_plate=False).encode('utf-8'))
        md = QMimeData()
        if data is not None:                             # (annulé : la copie reste bonne dans VectorDrive)
            md.setData('image/svg+xml', data)
            md.setText(data.decode('utf-8'))
        md.setData(self.CLIP_MARK, self._clip_mark())
        self._add_te_formats(md)
        QApplication.clipboard().setMimeData(md)

    #: au-delà de ce nombre de segments, les formats des autres logiciels (SVG, TypeEdit) sont écrits dans le fil de
    #: calcul (22/12 : Ctrl+C sur 6 000 objets, 1,2 s sans réponse)
    CLIP_THREAD_SEGMENTS = 20_000

    def _clip_data(self, fn):
        """`fn()`, dans le fil de calcul si la copie est grosse ; None : annulé."""
        from ...core import memory
        n = sum(s.path.segment_count() if isinstance(s, Shape) else 50 for s in _leaves(self._clipboard))
        if n <= self.CLIP_THREAD_SEGMENTS:
            return fn()

        def work():
            with memory.bulk():                          # (les collectes prenaient le quart du temps)
                return fn()
        return self._tracked(tr('Copier'), work)

    def cut(self) -> None:
        tool = self.typing_tool()
        if tool is not None and tool.cut_selection():    # la sélection du texte qui s'écrit, pas l'objet
            self.canvas.update()
            return
        self.copy()
        self.delete()

    def _clip_mark(self) -> bytes:
        """Marque de la copie : celle de cette fenêtre, pas celle d'un autre VectorDrive."""
        return f'{os.getpid()}:{id(self._clipboard)}'.encode()

    def _own_copy(self, md) -> bool:
        return md.hasFormat(self.CLIP_MARK) and bytes(md.data(self.CLIP_MARK)) == self._clip_mark()

    def _add_te_formats(self, md) -> None:
        """La copie se colle aussi dans TypeEdit, à sa place : textes modifiables, courbes, groupes."""
        from ...io import te_clip
        doc = self.canvas.doc
        fonts = doc.extra.get('vnd_fonts') if doc.source_format in ('vnd', 'gvt') else None
        try:
            data = self._clip_data(lambda: te_clip.build(self._clipboard, fonts=fonts, origin=doc.extra.get('origine'),
                                                         doc=doc))
        except Exception as ex:                          # la copie reste bonne pour le reste
            self.statusBar().showMessage(tr('Copie sans le format de TypeEdit : {0}').format(ex), 8000)
            return
        if data is None:                                 # annulé
            return
        md.setData(te_clip.MIME, data)
        md.setData(te_clip.MIME_VERSION, te_clip.VERSION)

    def _take_te_copy(self) -> bool | None:
        """Une copie faite dans TypeEdit devient la copie à coller. Rend None s'il n'y en a pas, False si elle est
        illisible (rien ne se colle alors : surtout pas une copie plus ancienne)."""
        from PySide6.QtWidgets import QApplication
        from ...io import te_clip, vnd
        md = QApplication.clipboard().mimeData()
        if md is None or self._own_copy(md) or not md.hasFormat(te_clip.MIME):
            return None
        try:
            items, report = te_clip.read(bytes(md.data(te_clip.MIME)))
        except te_clip.ClipError as ex:
            self.statusBar().showMessage(tr('Copie de TypeEdit illisible : {0}').format(ex), 8000)
            return False
        if not items:
            self.statusBar().showMessage(tr('La copie de TypeEdit est vide.'), 5000)
            return False
        vnd._set_tool(items, self.canvas.current_tool_index)   # l'objet TypeEdit n'a pas d'outil : celui du plan courant
        o = self.canvas.doc.extra.get('origine')
        if o and (abs(float(o[0])) > 1e-9 or abs(float(o[1])) > 1e-9):
            m = Affine.translation(float(o[0]), float(o[1]))
            items = [it.transformed(m) for it in items]
        self._clipboard = items
        self._clipboard_colors = {}
        self._paste_base = None
        msg = tr('Copie de TypeEdit : {0} objet(s)').format(len(items))
        self.statusBar().showMessage(msg + (' ; ' + report[0] if report else ''), 8000)
        return True

    def _external_svg(self) -> bytes | None:
        """SVG présent dans le presse-papiers et copié par un autre logiciel."""
        from PySide6.QtWidgets import QApplication
        md = QApplication.clipboard().mimeData()
        if md is None or self._own_copy(md):
            return None
        if md.hasFormat('image/svg+xml'):
            return bytes(md.data('image/svg+xml'))
        t = md.text().lstrip() if md.hasText() else ''
        if t.startswith('<svg') or (t.startswith('<?xml') and '<svg' in t[:500]):
            return t.encode('utf-8')
        return None

    def _copied_files(self) -> list:
        """Dessins et mails copiés dans l'explorateur de Windows (Ctrl+C sur le fichier) ; avant, Ctrl+V ne faisait
        rien, sans rien dire."""
        from PySide6.QtWidgets import QApplication
        from ...io import registry
        md = QApplication.clipboard().mimeData()
        if md is None or self._own_copy(md):
            return []
        return [p for p in self._local_files(md) if registry.by_extension(p) is not None
                or p.lower().endswith(('.eml', '.msg'))]

    def paste(self) -> None:
        got = self._take_te_copy()
        if got is False:
            return
        ext = None if got else self._external_svg()
        if ext is not None:
            self.paste_svg(ext)
            return
        files = [] if got else self._copied_files()
        if files:                                        # copiés dans l'explorateur (16/12) : importés ensemble,
            self._files_dropped(files, *self._view_center(), ask=True)   # dans le fil de calcul, un pas (17/12)
            return
        if not self._clipboard:
            return
        self.push_undo()
        new = [s.clone() for s in self._clipboard]
        self.canvas.doc.adopt_tool_colors(new, getattr(self, '_clipboard_colors', None) or {})
        for s in new:
            self.canvas.doc.add(s)
        self.canvas.invalidate()
        self.canvas.select(new)
        self._on_doc_changed()
        # le clone collé se déplace aussitôt aux flèches (Ctrl+flèche comprise),
        # même si le focus était dans un panneau (dimensions, calques…)
        self.canvas.setFocus()

    def copy_base(self, base=None, cut: bool = False) -> bool:
        """Copier (`cut` : couper) avec point de base : copie de la sélection,
        puis le point de base (cliqué, ou donné) ; en coupant, la sélection est
        effacée une fois le point donné (Échap : rien n'est effacé)."""
        if not self.canvas.selection:
            self.statusBar().showMessage(tr('Sélectionnez d\'abord les objets à copier.'), 5000)
            return False
        self.copy()
        if base is not None:
            self._paste_base = tuple(base)
            if cut:
                self.delete()
            return True
        from .. import tools as T

        copied = [it.id for it in self.canvas.selection]

        def got(p):
            self._paste_base = tuple(p)
            if cut:                                      # ce qui a été copié, même si la sélection a changé avant le
                self._reselect(copied)                   # clic (Ctrl+A, liste des objets) : le reste s'effaçait sans
                self.delete()                            # être dans la copie (24/12)
            self.statusBar().showMessage((tr('Coupé avec le point de base X {0}, Y {1}') if cut else
                                          tr('Copié avec le point de base X {0}, Y {1}')).format(
                f'{p[0]:.3f}', f'{p[1]:.3f}'), 5000)
        self._pick_point(T, got, tr('Cliquez le point de base de la copie'))
        return True

    def _pick_point(self, T, callback, prompt: str) -> None:
        self.canvas.tool = 'pick_point'
        self.canvas.snap.clear_tracking()
        self.canvas.tool_obj = T.PickPointTool(self.canvas, callback, prompt)
        self.canvas.setCursor(self.canvas.tool_obj.cursor)

    def paste_at(self, point=None) -> list:
        """Coller au point : la copie posée par son point de base (celui de
        « Copier avec point de base », sinon le coin bas-gauche de la copie) au
        point cliqué (ou donné). Rend les objets collés."""
        if self._take_te_copy() is False:
            return []
        if not self._clipboard:
            self.statusBar().showMessage(tr('Rien à coller.'), 5000)
            return []
        base = getattr(self, '_paste_base', None)
        if base is None:
            bb = Group(children=[s.clone() for s in self._clipboard]).bbox()
            base = (bb[0], bb[1]) if bb else (0.0, 0.0)

        def put(p):
            self.push_undo()
            m = Affine.translation(p[0] - base[0], p[1] - base[1])
            new = [s.clone().transformed(m) for s in self._clipboard]
            self.canvas.doc.adopt_tool_colors(new, getattr(self, '_clipboard_colors', None) or {})
            for s in new:
                self.canvas.doc.add(s)
            self.canvas.invalidate()
            self.canvas.select(new)
            self._on_doc_changed()
            put.result = new
        put.result = []
        if point is not None:
            put(point)
            return put.result
        from .. import tools as T
        self._pick_point(T, put, tr('Cliquez où poser le point de base de la copie'))
        return []

    def paste_svg(self, data: bytes) -> None:
        """Colle un dessin SVG venu d'un autre logiciel, centré dans la vue."""
        from ...io import svg
        try:
            d = svg.read_data(data, 'presse-papiers')
        except Exception as ex:
            QMessageBox.critical(self, tr('Coller'), str(ex))
            return
        items = [it for L in d.layers if L.visible for it in L.items]     # sans les formes invisibles du SVG
        bb = Group(children=items).bbox() if items else None
        if not bb:
            return
        cx, cy = self._view_center()
        m = Affine.translation(cx - (bb[0] + bb[2]) / 2, cy - (bb[1] + bb[3]) / 2)
        g = Group(children=[it.transformed(m) for it in items], name=tr('Collé (SVG)'),
                  tool=self.canvas.current_tool_index)
        if io_colors_keep():                             # couleurs du SVG gardées (F10 › Fichiers)
            self.canvas.doc.adopt_tool_colors([g], d.tool_colors(items))
        self._add_items([g])
        self.statusBar().showMessage(tr('SVG collé : {0} objet(s)').format(len(items)), 5000)

    def delete(self) -> None:
        sel = {id(s) for s in self.canvas.selection}
        if not sel:
            return
        self.push_undo()
        follow = self._ops_guard(self.canvas.selection, soft=True)
        gone = []                                        # pour Rappeler l'effacement : objet, calque, voisins
        for L in self.canvas.doc.layers:
            for i, it in enumerate(L.items):
                if id(it) in sel:
                    gone.append((it, L.id, L.name, L.items[i - 1].id if i else None,
                                 L.items[i + 1].id if i + 1 < len(L.items) else None, i))
            L.items = [it for it in L.items if id(it) not in sel]
        self.canvas.doc._oops = (self._undo[-1], gone)  # seul le dernier effacement compte
        follow()                                         # une poche dont l'îlot est effacé : nommée
        self.canvas.selection = []
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()

    def oops(self) -> list:
        """Rappeler l'effacement (OOPS, d'après CADCraft) : ce que le dernier
        Effacer a retiré revient, même après d'autres modifications, chaque
        objet juste au-dessus de celui qui était dessous, ou sous celui qui
        était dessus s'il n'est plus là. Rien si cet effacement a été défait ;
        un objet déjà dans le dessin, ou dont le calque n'existe plus, reste
        dehors. Une seule annulation. Rend les objets rappelés."""
        doc = self.canvas.doc
        rec = getattr(doc, '_oops', None)
        if rec is None or not any(s is rec[0] for s in self._undo):
            self.statusBar().showMessage(tr('Rien à rappeler : aucun effacement en cours.'), 6000)
            return []
        here = {it.id for it in doc.iter_items()} | {it.id for it in doc.iter_leaves()}

        def layer(lid, name):
            return next((L for L in doc.layers if L.id == lid), None) or next(
                (L for L in doc.layers if L.name == name), None)
        todo = [g for g in rec[1] if g[0].id not in here and layer(g[1], g[2]) is not None]
        if not todo:
            self.statusBar().showMessage(tr('Rien à rappeler : les objets effacés sont déjà dans le dessin.'), 6000)
            return []
        self.push_undo()
        back = []
        for it, lid, name, below, above, i in todo:      # dans l'ordre d'origine : une suite effacée revient en ordre
            L = layer(lid, name)
            ids = [x.id for x in L.items]
            k = ids.index(below) + 1 if below in ids else ids.index(above) if above in ids else min(i, len(ids))
            L.items.insert(k, it)
            back.append(it)
        doc._oops = None
        self.canvas.select(back)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} objet(s) rappelé(s)').format(len(back)), 6000)
        return back

    def group(self) -> None:
        sel = self.canvas.selection
        if len(sel) < 2:
            return
        self.push_undo()
        ids = {id(s) for s in sel}
        g = Group(children=list(sel))
        home = self.canvas.doc.home_for(sel)
        for L in self.canvas.doc.layers:
            L.items = [it for it in L.items if id(it) not in ids]
        self.canvas.doc.add(g, home)
        self.canvas.select([g])
        self._on_doc_changed()

    def ungroup(self) -> None:
        groups = [s for s in self.canvas.selection if isinstance(s, Group)]
        if not groups:
            return
        from ...core.combine import Leaf, freed
        self.push_undo()
        before = self._ops_before(groups)
        out, made = [], {}
        for L in self.canvas.doc.layers:
            new_items = []
            for it in L.items:
                if any(it is g for g in groups):
                    kids = freed(it)                     # masqués, verrouillés s'il l'était (19/12)
                    for ch, kid in zip(it.children, kids):
                        made.setdefault(kid.id, []).append(Leaf(kid, ch, (it.id, ch.id), it))
                    new_items += kids
                    out += kids
                else:
                    new_items.append(it)
            L.items = new_items
        self._ops_follow(before, made)                   # une opération faite sur le groupe : sur son contenu
        self.canvas.select(out)
        self._on_doc_changed()

    def _back_to_canvas(self) -> None:
        """Entrée ou Échap dans un champ des dimensions : retour au plan de
        travail (les flèches et Ctrl+C / Ctrl+V y reviennent)."""
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.canvas.setFocus)

    def zoom_view(self, way: int) -> None:
        """Rapprocher (1), éloigner (-1) ou tout voir (0), dans la vue montrée : en 3D, la 3D (22/12 : c'était le
        dessin 2D, caché derrière elle)."""
        if self.view_mode() == '3d':
            v = self.panel3d.view
            v.zoom_at(self.zoom_step ** way) if way else v.fit()
        elif way:
            self.canvas.zoom_at(self.zoom_step ** way, self._center())
        else:
            self.canvas.fit()

    def zoom_previous(self) -> None:
        if not self.canvas.previous_view():
            self.statusBar().showMessage(tr('Pas de vue précédente'), 3000)

    def zoom_plate(self) -> None:
        pl = self.canvas.doc.plate
        if pl is None:
            self.canvas.fit()
            return
        self.canvas.fit((pl.x, pl.y, pl.x + pl.width, pl.y + pl.height))

    def clear_history(self) -> None:
        n = len(self._undo) + len(self._redo)
        self._undo.clear()
        self._redo.clear()
        self._history_changed()
        self.statusBar().showMessage(tr('Historique vidé ({0} état(s))').format(n), 5000)

    def align_to_plate(self, edge: str) -> None:
        """Chaque objet sélectionné contre la marge `edge` de la plaque (son bord s'il n'y a pas de marge),
        comme TypeEdit : pour déplacer un ensemble d'un bloc, le grouper d'abord."""
        pl = self.canvas.doc.plate
        sel = list(self.canvas.selection)
        if pl is None or not sel:
            self.statusBar().showMessage(tr('Il faut une plaque et une sélection'), 4000)
            return
        x0, y0, x1, y1 = pl.usable()
        moves = []
        for it in sel:
            bb = _align_box(it)
            if not bb:
                continue
            dx = {'left': x0 - bb[0], 'right': x1 - bb[2]}.get(edge, 0.0)
            dy = {'top': y1 - bb[3], 'bottom': y0 - bb[1]}.get(edge, 0.0)
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                moves.append((it, dx, dy))
        if not moves:
            return
        self.push_undo()
        for it, dx, dy in moves:
            self.canvas.selection = [it]
            if not self.canvas.transform_selection(Affine.translation(dx, dy), record=False):
                self._undo_step_back()                   # calcul annulé : les objets déjà alignés reviennent
                break
        self._reselect([it.id for it in sel])

    def _reselect(self, ids: list) -> None:
        """Resélectionne ces objets dans cet ordre : le premier reste la référence de l'alignement suivant."""
        by_id = {x.id: x for L in self.canvas.doc.layers for x in L.items}
        self.canvas.selection = [by_id[i] for i in ids if i in by_id]
        self.canvas.selectionChanged.emit()
        self.canvas.update()

    def _shapes_op(self, title: str, fn) -> None:
        """Applique fn(path) → (path, n) aux formes sélectionnées (sans
        sélection, à toutes celles de `free_items`) ; n cumulé dans la barre d'état."""
        targets = [s for s in _leaves(self.canvas.selection or self.free_items())
                   if isinstance(s, Shape)]
        if not targets:
            QMessageBox.information(self, title, tr('Aucun contour.'))
            return
        from ...core import progress as P

        def work():
            out = []
            for k, s in enumerate(targets):
                P.step(k, len(targets))
                out.append(fn(s.path))
            return out
        done = self._tracked(title, work)                # dans le fil de calcul (22/12 : 6 000 formes « en cercles », 6 s
        if done is None:                                 # sans réponse) ; annulé : rien n'a changé
            return
        new, total = {}, 0
        for s, (p, n) in zip(targets, done):
            if n:
                c = copy.copy(s)
                c.path = p
                new[id(s)] = [c]
                total += n
        if total:
            self.push_undo()
            out = self._replace_in_layers([s for s in targets if id(s) in new], new)
            self.canvas.invalidate()
            if self.canvas.selection:
                self.canvas.select(out)
            self._on_doc_changed()
        self.statusBar().showMessage(f'{title} : {total}', 6000)
