"""Fenêtre principale : affichage, origine, bascules, couleurs, miroir, cadre englobant, palettes, aligner.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ArrangeMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QLabel, QMessageBox, QDialog

from ...core import geom
from ...core.document import Shape, Text
from ...core.geom import Affine
from ..canvas import _leaves, item_path
from ...i18n import tr


class AlignLabel(str):
    """Nom d'un pas d'annulation qui est un alignement : il porte les identifiants de la sélection d'avant (`ids`) et
    celui de la référence reprise (`ref`, ou None), et part avec le pas (pile pleine, onglet fermé, historique vidé)."""
    ids: tuple = ()
    ref = None

    @classmethod
    def of(cls, name: str, ids, kept) -> AlignLabel:
        out = cls(name)
        out.ids, out.ref = tuple(ids), kept.id if kept is not None else None
        return out


class ArrangeMixin:
    """Méthodes de la fenêtre principale : affichage, origine, bascules, couleurs, miroir, cadre englobant, palettes,
    aligner."""

    def zoom_selection(self) -> None:
        bb = self.canvas.selection_bbox()
        if bb:
            self.canvas.fit(bb)

    def _toggle_origin(self, on) -> None:
        self.canvas.show_origin = bool(on)
        self.settings.setValue('vue/origine', bool(on))
        self.canvas.overlay_update()

    def _origin_changed(self) -> None:
        for r in (self.ruler_h, self.ruler_v):
            r.update()
        if getattr(self, '_pos_raw', None):              # la barre d'état : par rapport à la nouvelle origine
            self._on_snap(*self._pos_raw)
        if hasattr(self, 'dims'):
            self._selection_info()
        ox, oy = self.canvas.origin
        self.statusBar().showMessage(tr('Origine du dessin : X {0:g} ; Y {1:g} mm').format(round(ox, 3), round(oy, 3)),
                                     6000)

    def origin_to(self, where: str) -> tuple[float, float] | None:
        """Origine posée sur : 'zero' (zéro du dessin), 'plate_bl' / 'plate_tl'
        / 'plate_center' (plaque), 'selection_bl' / 'selection_center'."""
        pt = self.origin_point(where)
        if pt is not None:
            self.canvas.set_origin(*pt)
        return pt

    def origin_point(self, where: str) -> tuple[float, float] | None:
        c = self.canvas
        pt = None
        if where == 'zero':
            pt = (0.0, 0.0)
        elif where.startswith('plate') and c.doc.plate is not None:
            pl = c.doc.plate
            pt = {'plate_bl': (pl.x, pl.y), 'plate_tl': (pl.x, pl.y + pl.height),
                  'plate_center': (pl.x + pl.width / 2, pl.y + pl.height / 2)}.get(where)
        elif where.startswith('selection'):
            bb = c.selection_bbox()
            if bb:
                pt = {'selection_bl': (bb[0], bb[1]),
                      'selection_center': ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)}.get(where)
        return pt

    def origin_dialog(self, values: tuple[float, float] | None = None) -> bool:
        """Placer l'origine : valeurs (mm, depuis le zéro du dessin) ou raccourcis."""
        from PySide6.QtWidgets import QDoubleSpinBox, QGridLayout, QPushButton
        from ..dialogs import _buttons
        c = self.canvas
        if values is None:
            dlg = QDialog(self)
            from ..fit import release
            release(dlg)                                     # fermée : détruite, pas gardée
            dlg.setWindowTitle(tr('Origine du dessin'))
            form = QFormLayout(dlg)
            form.addRow(QLabel(tr('Position de l\'origine depuis le zéro du dessin (les fichiers écrits '
                                  'gardent le zéro du dessin, sauf le VND et les programmes machine : '
                                  'l\'origine y devient le zéro, comme dans TypeEdit) :')))
            spins = []
            for lab, v in (('X', c.origin[0]), ('Y', c.origin[1])):
                sb = QDoubleSpinBox()
                sb.setRange(-1e6, 1e6)
                sb.setDecimals(3)
                sb.setSuffix(' mm')
                sb.setValue(v)
                form.addRow(lab, sb)
                spins.append(sb)
            grid = QGridLayout()
            presets = [('zero', tr('Zéro du dessin'))]
            if c.doc.plate is not None:
                presets += [('plate_bl', tr('Plaque : bas gauche')), ('plate_tl', tr('Plaque : haut gauche')),
                            ('plate_center', tr('Plaque : centre'))]
            if c.selection:
                presets += [('selection_bl', tr('Sélection : bas gauche')),
                            ('selection_center', tr('Sélection : centre'))]
            for i, (key, lab) in enumerate(presets):
                b = QPushButton(lab)

                def put(k):
                    pt = self.origin_point(k)
                    if pt is not None:
                        spins[0].setValue(pt[0])
                        spins[1].setValue(pt[1])
                b.clicked.connect(lambda _=False, k=key: put(k))
                grid.addWidget(b, i // 2, i % 2)
            form.addRow(grid)
            _buttons(dlg, form)
            if not dlg.exec():
                return False
            values = (spins[0].value(), spins[1].value())
        c.set_origin(float(values[0]), float(values[1]))
        return True

    def _toggle_grid(self, on) -> None:
        self.canvas.show_grid = on
        self.canvas.update()

    def _toggle_direction(self, on) -> None:
        self.canvas.show_direction = on
        self.canvas.update()

    def _toggle_direction_numbers(self, on) -> None:
        """Numéros des contours (rang de chaque objet) avec Sens, Ctrl+7 : montrés ou cachés, les couleurs restent ;
        gardé dans les réglages (demande du 26/11)."""
        self.canvas.show_order_numbers = bool(on)
        self.settings.setValue('vue/sens_numeros', bool(on))
        self.canvas.update()

    def _toggle_points(self, which: str, on: bool) -> None:
        """Points de départ / de contrôle affichés (gardé dans les réglages)."""
        setattr(self.canvas, 'show_starts' if which == 'starts' else 'show_nodes', bool(on))
        self.settings.setValue(f'vue/points_{which}', bool(on))
        self.canvas.update()

    def _toggle_fill(self, on) -> None:
        self.canvas.show_fill = on
        self.canvas.update()

    #: les modes du Remplissage (Ctrl+9) : valeur du réglage `vue/remplissage_mode` → libellé du menu du bouton
    FILL_MODES = (('densite', 'Remplissage : densité (les teintes s’ajoutent)'),
                  ('pair', 'Remplissage : pair-impair dans chaque groupe (teinte unie)'))

    def set_fill_mode(self, mode: str) -> None:
        """Clic droit sur Remplissage : son mode, gardé dans les réglages (F10 › Affichage) ; éteint, il s'allume.
        Ctrl+9 l'allume et l'éteint, dans ce mode."""
        mode = mode if mode in dict(self.FILL_MODES) else 'densite'
        self.settings.setValue('vue/remplissage_mode', mode)
        self.canvas.fill_mode = mode
        self.A['fill'].setChecked(True)
        self.canvas.update()

    def _toggle_tool_colors(self, on) -> None:
        self.canvas.tool_colors = bool(on)
        self.canvas.update()

    def set_selection_color(self, color: str | None = None, ask: bool = True) -> int:
        """Édition › Couleur… : une couleur propre aux objets sélectionnés (trait et remplissage), indépendante de leur
        outil ; `ask` : la demander. `color` None sans demander : la retirer (couleur de l'outil). Rend le nombre
        d'objets changés ; un pas d'annulation."""
        from ...core.document import own_color, set_own_color
        items = list(self.canvas.selection)
        if not items:
            self.statusBar().showMessage(tr('Sélectionnez d’abord les objets à colorer'), 5000)
            return 0
        if ask:
            from PySide6.QtGui import QColor
            from ..color_picker import get_color
            first = next((lf for lf in _leaves(items)), None)
            start = QColor(own_color(first) or self.canvas.doc.item_color(first)) if first is not None \
                else QColor('#000000')
            got = get_color(start, self, tr('Couleur des objets sélectionnés'))
            if got is None:
                return 0
            color = got.name()
        changed = sum(1 for lf in _leaves(items) if own_color(lf) != (str(color).lower() if color else None))
        if not changed:
            return 0
        self.push_undo()
        set_own_color(items, color)
        self._on_doc_changed()
        self.canvas.invalidate()
        msg = tr('{0} objet(s) à la couleur {1}').format(changed, color) if color else \
            tr('{0} objet(s) à la couleur de leur outil').format(changed)
        if not self.canvas.tool_colors:
            msg += tr(' — couleurs cachées : Ctrl+8 les montre')
        self.statusBar().showMessage(msg, 6000)
        return changed

    # --- CAD ----------------------------------------------------------------
    def mirror(self, horizontal: bool) -> None:
        bb = self.canvas.selection_bbox()
        if not bb:
            return
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        if self._ctrl_on('mirror_h' if horizontal else 'mirror_v'):
            cx, cy = bb[2], bb[1]                        # TypeEdit : l'axe sur le côté droit, ou à la base
        m = Affine.mirror_y(cx) if horizontal else Affine.mirror_x(cy)
        self.canvas.transform_selection(m)

    def _toggle_cyclic(self, on: bool) -> None:
        self.canvas.cyclic = self.cyclic_n.value() if on else 0
        if on and self.A['sym_draw'].isChecked():
            self.A['sym_draw'].setChecked(False)
        self.canvas.update()
        if on:
            cx, cy = self.canvas.symmetry_center()
            self.statusBar().showMessage(tr('Symétrie cyclique : {0} copies autour de ({1:.3f} ; {2:.3f})').format(
                self.canvas.cyclic, cx, cy), 6000)

    def _set_cyclic(self, n: int) -> None:
        self.cyclic_n.setValue(n)
        self.A['sym_cyclic'].setChecked(True)

    def _cyclic_count(self, n: int) -> None:
        self.settings.setValue('symetrie/copies', n)
        if self.canvas.cyclic:
            self.canvas.cyclic = n
            self.canvas.update()

    def _toggle_notes(self, on: bool) -> None:
        self.canvas.show_notes = bool(on)
        self.canvas.update()

    def add_note(self, text: str | None = None, at=None) -> int | None:
        """Note (post-it) au centre de la vue ; rend son indice."""
        from PySide6.QtWidgets import QInputDialog
        if text is None:
            text, ok = QInputDialog.getMultiLineText(self, tr('Note'), tr('Texte de la note'))
            if not ok or not text.strip():
                return None
        x, y = at if at is not None else self._view_center()
        self.push_undo(tr('Note'))
        notes = list(self.canvas.notes())
        notes.append({'x': float(x), 'y': float(y), 'text': text.strip()})
        self.canvas.doc.extra['notes'] = notes
        if not self.A['notes_visible'].isChecked():
            self.A['notes_visible'].setChecked(True)
        self.canvas.update()
        self._on_doc_changed()
        return len(notes) - 1

    def edit_note(self, i: int, text: str | None = None) -> None:
        """Modifier une note ; un texte vide la supprime."""
        from PySide6.QtWidgets import QInputDialog
        notes = list(self.canvas.notes())
        if not 0 <= i < len(notes):
            return
        if text is None:
            text, ok = QInputDialog.getMultiLineText(self, tr('Note'), tr('Texte de la note (vide : supprimer)'),
                                                     notes[i].get('text', ''))
            if not ok:
                return
        self.push_undo(tr('Note'))
        if text.strip():
            notes[i] = dict(notes[i], text=text.strip())
        else:
            del notes[i]
        if notes:
            self.canvas.doc.extra['notes'] = notes
        else:
            self.canvas.doc.extra.pop('notes', None)
        self.canvas.update()
        self._on_doc_changed()

    def _toggle_symmetric(self, on: bool) -> None:
        if on and self.A['sym_cyclic'].isChecked():
            self.A['sym_cyclic'].setChecked(False)
        self.canvas.symmetric = bool(on)
        self.canvas.update()
        if on:
            self.statusBar().showMessage(tr('Dessin symétrique : axe x = {0:.3f} mm').format(self.canvas.symmetry_axis()), 6000)

    def bbox_frame_quick(self):
        """[E] Cadre englobant : le rectangle de l'encombrement de la
        sélection (ou de tout le dessin), marge 0, sans fenêtre ; rend la
        forme ajoutée."""
        bb = self.canvas.selection_bbox() if self.canvas.selection else self.canvas.doc.bbox()
        if not bb:
            self.statusBar().showMessage(tr('Le dessin est vide.'), 4000)
            return None
        sh = Shape(path=geom.Path([geom.rect(bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1])]),
                   tool=self.canvas.current_tool_index)
        self._add_items([sh])
        return sh

    def bbox_frame(self) -> None:
        """Cadre englobant : rectangle à coins arrondis ou ellipse autour de
        la sélection (ou de tout le dessin), marge réglable."""
        from dataclasses import dataclass
        from ..dialogs import ParamsDialog
        bb = self.canvas.selection_bbox() if self.canvas.selection else self.canvas.doc.bbox()
        if not bb:
            QMessageBox.information(self, tr('Cadre englobant'), tr('Le dessin est vide.'))
            return
        s = self.settings

        @dataclass
        class Spec:
            margin: float = float(s.value('cadre/marge', 2.0))
            radius: float = float(s.value('cadre/rayon', 0.0))
            shape: str = str(s.value('cadre/forme', 'rect'))
        spec = Spec()
        if spec.shape not in ('rect', 'ellipse'):
            spec.shape = 'rect'
        dlg = ParamsDialog(self, tr('Cadre englobant'), spec,
                           {'margin': tr('Marge (mm)'), 'radius': tr('Rayon des coins (mm)'), 'shape': tr('Forme')},
                           choices={'shape': [('rect', tr('Rectangle')), ('ellipse', tr('Ellipse'))]})
        if not dlg.exec():
            return
        v = dlg.result_params()
        for k, val in (('marge', v.margin), ('rayon', v.radius), ('forme', v.shape)):
            s.setValue(f'cadre/{k}', val)
        x0, y0, x1, y1 = bb[0] - v.margin, bb[1] - v.margin, bb[2] + v.margin, bb[3] + v.margin
        if v.shape == 'ellipse':
            # ellipse passant par les coins du cadre : demi-axes × √2
            c = geom.ellipse(((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0) / 2 * 2 ** 0.5, (y1 - y0) / 2 * 2 ** 0.5)
        else:
            c = geom.rect(x0, y0, x1 - x0, y1 - y0, max(0.0, v.radius))
        self._add_items([Shape(path=geom.Path([c]), tool=self.canvas.current_tool_index)])

    @staticmethod
    def _axis_of(item):
        """Extrémités d'un trait droit (forme d'un seul segment de droite,
        ou d'une polyligne alignée), sinon None."""
        if not isinstance(item, Shape) or len(item.path.contours) != 1:
            return None
        c = item.path.contours[0]
        if c.closed or not c.segments or not all(isinstance(s, geom.Line) for s in c.segments):
            return None
        a, b = c.start, c.end
        L = geom.dist(a, b)
        if L < 1e-9:
            return None
        for s in c.segments:
            for q in (s.p0, s.p1):
                if abs((b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])) / L > 1e-6:
                    return None
        return a, b

    #: palettes de TypeEdit : action → (titre, commandes de VectorDrive qui y répondent)
    PALETTES = {
        'palette_shapes': ('Formes géométriques', (
            'tool_rect', 'tool_circle', 'tool_ellipse', 'tool_polygon', 'tool_star', 'tool_spiral', 'tool_line',
            'tool_polyline',
            'tool_polycurve', 'tool_bezier', 'tool_arc', 'tool_circle3', 'tool_tan_circle', 'tool_marker', 'tool_axis_h', 'tool_axis_v',
            'tangent_arc')),
        'palette_effects': ('Effets spéciaux', (
            'texture', 'texture_create', 'envelope', 'envelope_curves', 'bend_path', 'shadow', 'stamp', 'hatch', 'halftone', 'double_line',
            'dash_convert', 'stroke',
            'offset', 'reverse', 'clip', 'fit_frame', 'punch', 'knife', 'revolution', 'sym_cyclic',
            'wrap_drawing_cyl', 'wrap_drawing_cone')),
        'palette_align': ('Alignement', (
            'align_left', 'align_hcenter', 'align_right', 'align_top', 'align_vcenter', 'align_bottom', 'align_center',
            'distribute_h', 'distribute_v', 'space_h', 'space_v', 'same_w', 'same_h', 'same_both', 'center_plate')),
        'palette_transform': ('Transformation', (
            'mirror_h', 'mirror_v', 'mirror_axis', 'rot90', 'rot-90', 'rot_free', 'rotate_mouse', 'move_by', 'duplicate',
            'duplicate_scaled', 'sym_point', 'bbox_frame')),
        'palette_typeart': ('3D', ('galbe', 'typeart_sweep', 'typeart_dome', 'typeart_extrude', 'typeart_revolution',
                                        'typeart_plane', 'galbe_smooth', 'cam_new_relief', 'cam_new_finition')),
        'palette_trades': ('Métiers', (
            'stamp', 'braille', 'barcode', 'code_plate', 'dial', 'graduation', 'leds', 'shape_script', 'marquetry', 'halftone',
            'galbe', 'texture_create', 'nest', 'fill_plate')),
    }

    def show_palette(self, key: str):
        """Palette de TypeEdit appelée hors du ruban (son raccourci, Chercher une commande) : une petite fenêtre
        flottante de ses commandes, près de la souris, ouverte jusqu'à sa croix comme les palettes de TypeEdit — plus
        un menu à la souris, qu'on prenait pour celui du clic droit (round 1094 ; dans le ruban, ses commandes sont
        dans le groupe même) ; rend la fenêtre."""
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QGridLayout, QSizePolicy, QToolButton, QWidget
        title, keys = self.PALETTES[key]
        old = getattr(self, '_last_palette', None)
        if old is not None:                               # la palette d'avant : fermée (une seule ouverte)
            try:
                old.close()
                old.deleteLater()
            except RuntimeError:
                pass
        pal = QWidget(self, Qt.WindowType.Tool)
        pal.setObjectName('tePalette')
        pal.setWindowTitle(tr(title))
        pal.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        grid = QGridLayout(pal)
        grid.setContentsMargins(4, 4, 4, 4)
        grid.setSpacing(1)
        acts = [self.A[k] for k in keys if k in self.A]
        cols = 3 if len(acts) > 12 else 2
        for i, a in enumerate(acts):
            b = QToolButton(pal)
            b.setDefaultAction(a)
            b.setAutoRaise(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            grid.addWidget(b, i // cols, i % cols)
            pal.addAction(a)
        pal.adjustSize()
        pos = QCursor.pos() + QPoint(12, 12)
        from PySide6.QtGui import QGuiApplication
        where = QGuiApplication.screenAt(QCursor.pos()) or self.screen()   # l'écran de la souris
        scr = where.availableGeometry() if where is not None else None
        if scr is not None:
            pos.setX(max(scr.left(), min(pos.x(), scr.right() - pal.width())))
            pos.setY(max(scr.top(), min(pos.y(), scr.bottom() - pal.height() - 30)))
        pal.move(pos)
        pal.show()
        self._last_palette = pal
        return pal

    def wrap_drawing(self, kind: str = 'cylindre', spec=None) -> list:
        """Enrouler le dessin (TypeEdit, onglet CAO) : copies des objets
        sélectionnés telles qu'on les verra de dessus sur une pièce cylindrique
        ou conique couchée ; les originaux sont gardés. Rend les copies."""
        from dataclasses import dataclass
        from ...cam import wrap as WR
        shapes = [it for it in _leaves(self.canvas.selection) if isinstance(it, (Shape, Text))]
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez le dessin à enrouler.'), 4000)
            return []
        if spec is None:
            from ..dialogs import ParamsDialog

            @dataclass
            class P:
                mode: str = f'{kind}_y'
                radius: float = float(self.settings.value('enroulement/rayon', 20.0))
                origin: float = 0.0
                radius2: float = 0.0
                length: float = 0.0
            labels = {'mode': tr('Pièce'), 'radius': tr('Rayon de la pièce (mm)'),
                      'origin': tr('Génératrice du dessus, en travers de l\'axe (mm)')}
            if kind == 'cone':
                labels.update(radius2=tr('Cône : second rayon (mm)'),
                              length=tr('Cône : écart entre les rayons, le long de l\'axe (mm)'))
            modes = [(k, tr(v)) for k, v in WR.MODES.items() if k.startswith(kind)]
            dlg = ParamsDialog(self, tr('Enroulement'), P(), labels, choices={'mode': modes})
            if not dlg.exec():
                return []
            p = dlg.result_params()
            self.settings.setValue('enroulement/rayon', p.radius)
            spec = WR.Wrap(p.mode, p.radius, p.origin, p.radius2, p.length)
        new = []
        for it in shapes:
            path = it.path if isinstance(it, Shape) else it.outline
            res = WR.wrap_path(path, spec) if path else None
            if res is None:
                self.statusBar().showMessage(tr('Enroulement impossible : réglage incomplet, ou dessin au-delà du '
                                                'quart de tour.'), 6000)
                return []
            new.append(Shape(path=res, tool=it.tool, filled=getattr(it, 'filled', False), name=tr('Enroulé')))
        self._add_items(new)
        return new

    def fit_into_frame(self, margin: float | None = None, stretch: bool | None = None) -> list:
        """Ajuster dans le cadre : les objets sélectionnés, mis à l'échelle
        (proportions gardées, ou étirés) et centrés dans la boîte du cadre,
        moins une marge ; rend les objets ajustés."""
        sel = list(self.canvas.selection)
        frame, targets = self._frame_in(sel)
        if frame is None and len(sel) >= 2:              # un cadre ouvert : sa boîte suffit ici
            frame, targets = sel[-1], sel[:-1]
        if frame is None or not frame.bbox():
            self.statusBar().showMessage(tr('Sélectionnez le cadre, puis les objets à y placer.'), 5000)
            return []
        if margin is None or stretch is None:
            from dataclasses import dataclass
            from ..dialogs import ParamsDialog

            @dataclass
            class P:
                margin: float = float(self.settings.value('cadre_ajuste/marge', 1.0))
                stretch: bool = False
            dlg = ParamsDialog(self, tr('Ajuster dans le cadre'), P(), {
                'margin': tr('Marge (mm)'), 'stretch': tr('Remplir le cadre (proportions non gardées)')})
            if not dlg.exec():
                return []
            p = dlg.result_params()
            margin, stretch = p.margin, p.stretch
            self.settings.setValue('cadre_ajuste/marge', margin)
        from ...core.geom import bbox_union
        box = bbox_union(it.bbox() for it in targets)
        try:
            m = Affine.fit(box, frame.bbox(), max(0.0, margin), bool(stretch))
        except ValueError:
            self.statusBar().showMessage(tr('La marge est plus grande que le cadre.'), 5000)
            return []
        self.canvas.selection = targets
        self.canvas.transform_selection(m)
        self._on_selection()
        return list(self.canvas.selection)

    def mirror_axis(self) -> None:
        """Symétrie de la sélection par rapport au trait droit, ou aux deux
        marqueurs, sélectionnés en dernier (l'axe reste en place). Ctrl ou Maj :
        les originaux restent, comme dans TypeEdit."""
        sel = list(self.canvas.selection)
        axis, used = self._axis_for_mirror(sel)
        if axis is None:
            QMessageBox.information(self, tr('Miroir sur axe'),
                                    tr('Sélectionnez les objets puis, en dernier, le trait droit ou les deux marqueurs qui '
                                       'servent d\'axe.'))
            return
        from ...core.document import drop_source_object
        m = Affine.reflection(*axis)
        objects = sel[:-used]
        if not self._held_on('mirror_axis'):
            self.canvas.select(objects)
            self.canvas.transform_selection(m)
            return
        copies = []
        for it in objects:
            c = it.transformed(m)
            drop_source_object(c)
            copies.append(c)
        self._add_items(copies)

    def _axis_for_mirror(self, sel: list) -> tuple:
        """L'axe d'un miroir et le nombre d'objets qui le donnent : les deux derniers s'ils sont des marqueurs, sinon le dernier
        s'il est un trait droit ; (None, 0) sinon."""
        from ...core import forms
        last = [forms.spec_of(it) if isinstance(it, Shape) else None for it in sel[-2:]]
        if len(sel) >= 3 and all(getattr(s, 'kind', '') == 'marker' for s in last):
            centres = []
            for it in sel[-2:]:
                b = it.bbox()
                centres.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
            if geom.dist(*centres) > 1e-9:
                return tuple(centres), 2
        axis = self._axis_of(sel[-1]) if len(sel) >= 2 else None
        return (axis, 1) if axis is not None else (None, 0)

    def _marker_tool(self):
        """Ctrl ou Maj sur l'outil Marqueur (TypeEdit) : choisir d'abord son aspect."""
        from .. import tools as T
        if self._held_on('tool_marker'):
            self.tool_form_dialog('marker')
        return T.MarkerTool(self.canvas)

    def rotate(self, deg: float) -> None:
        bb = self.canvas.selection_bbox()
        if bb:
            self.canvas.transform_selection(Affine.rotation(deg, ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)))

    def rotate_mouse(self) -> None:
        """Rotation à la souris (demande du 18/11 soir : « Selection ensemble contours : bouton de rotation à la
        souris ») : l'outil Sélection, la sélection en mode rotation — ses coins et le bouton rond au-dessus de son cadre
        la tournent."""
        if not self.canvas.selection:
            self.statusBar().showMessage(tr('Sélectionnez d\'abord ce qu\'il faut tourner'), 4000)
            return
        if self.canvas.tool != 'select' or self.canvas.tool_obj is not None:
            sel = list(self.canvas.selection)
            self.set_tool('select')
            if not self.canvas.selection:
                self.canvas.select(sel)
        self.canvas.toggle_rot_mode(True)

    def _reference_box(self):
        """Référence d'alignement : le premier objet sélectionné quand il y en
        a plusieurs (comme TypeEdit : il ne bouge pas, les autres viennent à
        lui), sinon la plaque si elle existe, sinon l'objet seul."""
        sel = self.canvas.selection
        if len(sel) >= 2:
            return sel[0].bbox()
        d = self.canvas.doc
        if d.plate and d.plate.visible:
            p = d.plate
            return (p.x, p.y, p.x + p.width, p.y + p.height)
        return sel[0].bbox() if sel else None

    def align(self, kind: str) -> None:
        """Les objets sélectionnés contre (ou sur) le premier d'entre eux, qui ne bouge pas, ou contre la plaque s'il
        n'y en a qu'un. Ensuite, la référence n'est plus sélectionnée, les objets placés le restent (demande du 19/12) ;
        elle sert encore à l'alignement suivant (H puis V) tant que la sélection ne change pas. Défaire rend aussi la
        sélection d'avant."""
        sel = list(self.canvas.selection)
        ids, kept = [s.id for s in sel], self._kept_reference()
        keep = kept
        if keep is None and (kind.endswith('_out') or len(sel) >= 2):
            if len(sel) < 2:
                self.statusBar().showMessage(tr('Sélectionnez d\'abord l\'objet de référence, puis les autres'), 5000)
                return
            keep, sel = sel[0], sel[1:]
        ref = keep.bbox() if keep is not None else self._reference_box()
        if not ref or not sel:
            return
        moves = []
        for it in sel:
            bb = it.bbox()
            if not bb:
                continue
            dx = dy = 0.0
            if kind == 'left':
                dx = ref[0] - bb[0]
            elif kind == 'right':
                dx = ref[2] - bb[2]
            elif kind == 'hcenter':
                dx = (ref[0] + ref[2]) / 2 - (bb[0] + bb[2]) / 2
            elif kind == 'top':
                dy = ref[3] - bb[3]
            elif kind == 'bottom':
                dy = ref[1] - bb[1]
            elif kind == 'vcenter':
                dy = (ref[1] + ref[3]) / 2 - (bb[1] + bb[3]) / 2
            elif kind == 'center':                       # aligner et centrer (TypeEdit) : les deux
                dx = (ref[0] + ref[2]) / 2 - (bb[0] + bb[2]) / 2
                dy = (ref[1] + ref[3]) / 2 - (bb[1] + bb[3]) / 2
            elif kind == 'left_out':
                dx = ref[0] - bb[2]
            elif kind == 'right_out':
                dx = ref[2] - bb[0]
            elif kind == 'top_out':
                dy = ref[3] - bb[1]
            elif kind == 'bottom_out':
                dy = ref[1] - bb[3]
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                moves.append((it, dx, dy))
        if not moves and keep is None:
            return                                       # déjà en place, ou pas de référence : rien ne change
        if moves:
            self.push_undo(AlignLabel.of(self._undo_label(), ids, kept))
            if not self.canvas.transform_each([(it, Affine.translation(dx, dy)) for it, dx, dy in moves]):
                self._undo_step_back()                   # calcul annulé : rien n'a bougé, la sélection d'avant revient
                self._reselect(ids)
                self._align_ref = (kept.id, frozenset(ids)) if kept is not None else None
                return
        self._reselect([s.id for s in sel])
        if keep is None:
            return
        self._align_ref = (keep.id, frozenset(s.id for s in sel))
        self._align_text = (
            tr('{0} objet(s) aligné(s) ; la référence n’est plus sélectionnée, l’alignement suivant la reprend')
            if kept is None else
            tr('{0} objet(s) aligné(s) sur la dernière référence ; pour une autre, ou la plaque, refaites la sélection')
        ).format(len(sel))
        self._say_kept(self._align_text)

    #: la référence du dernier alignement : (son identifiant, ceux des objets alignés, restés sélectionnés) ; oubliée
    #: dès que la sélection change (`_on_selection`), que l'on clique un de ces objets (`Canvas.picked`), ou que
    #: l'onglet change (`_load_tab`) ; celle de l'utilisateur revient après un passage de l'assistant (`agent_visit`)
    _align_ref = None
    _align_text = ''                                     # ce que la barre d'état en a dit

    def _forget_align_ref(self) -> None:
        """La référence du dernier alignement ne sert plus, et la barre d'état ne l'annonce plus."""
        if self._align_ref is not None:
            self._align_ref = None
            self._unsay(self._align_text)

    def _kept_reference(self):
        """L'objet de référence du dernier alignement, si les objets alignés sont toujours la sélection et qu'il est
        toujours visible ; None sinon."""
        kept = self._align_ref
        if kept is None or kept[1] != {s.id for s in self.canvas.selection}:
            return None
        return next((x for L in self.canvas.doc.layers if L.visible for x in L.items
                     if x.id == kept[0] and x.visible and x.bbox()), None)

    def _selection_back(self, step) -> None:
        """Défaire un alignement : la sélection d'avant revient, dans son ordre (la référence en premier). Un pinceau
        chargé (Reproduire les propriétés, la mise en forme) ne peint pas ces objets : personne ne les a cliqués."""
        label = self._label_of(step)
        if not isinstance(label, AlignLabel):
            return
        brushes = self._format_brush, getattr(self, '_props_brush', None)
        self._format_brush = self._props_brush = None
        try:
            self._reselect(label.ids)
        finally:
            self._format_brush, self._props_brush = brushes
        self._align_ref = (label.ref, frozenset(label.ids)) if label.ref is not None else None
        self._unsay(self._align_text)

    def center_on_plate(self, axis: str = 'hv') -> None:
        """Centrer la sélection sur la plaque : dans les deux sens, ou
        seulement horizontalement ('h') ou verticalement ('v')."""
        d = self.canvas.doc
        bb = self.canvas.selection_bbox()
        if not d.plate or not bb:
            return
        p = d.plate
        dx = p.x + p.width / 2 - (bb[0] + bb[2]) / 2 if 'h' in axis else 0.0
        dy = p.y + p.height / 2 - (bb[1] + bb[3]) / 2 if 'v' in axis else 0.0
        self.canvas.transform_selection(Affine.translation(dx, dy))

    def center_on_origin(self) -> bool:
        """Alt+W : le centre de la sélection posé sur l'origine (celle de
        « Placer l'origine », le zéro du dessin sinon). Rend vrai si déplacée."""
        bb = self.canvas.selection_bbox()
        if not bb:
            self.statusBar().showMessage(tr('Sélectionnez les objets à centrer.'), 4000)
            return False
        ox, oy = getattr(self.canvas, 'origin', (0.0, 0.0)) or (0.0, 0.0)
        dx, dy = ox - (bb[0] + bb[2]) / 2, oy - (bb[1] + bb[3]) / 2
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            return False
        self.canvas.transform_selection(Affine.translation(dx, dy))
        return True

    def remove_duplicate_points(self) -> int:
        """Points confondus des contours sélectionnés (segments de longueur
        nulle) : supprimés. Renvoie leur nombre."""
        from ...core.cleanup import drop_null_segments
        shapes = [l for l in _leaves(self.canvas.selection) if isinstance(l, Shape)]
        if not shapes:
            QMessageBox.information(self, tr('Points doubles'), tr('Sélectionnez au moins un objet.'))
            return 0
        done = [drop_null_segments(sh.path) for sh in shapes]
        n = sum(k for _p, k in done)
        if n:                                            # (aucun : ni pas vide, ni Refaire vidé)
            self.push_undo()
            for sh, (p, _k) in zip(shapes, done):
                sh.path = p
            self.canvas.invalidate(shapes)
            self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} point(s) double(s) supprimé(s)').format(n), 5000)
        return n

    def show_perimeter(self) -> None:
        sel = self.canvas.selection
        if not sel:
            QMessageBox.information(self, tr('Périmètre'), tr('Sélectionnez au moins un objet.'))
            return
        n = sum(len(item_path(l).contours) for l in _leaves(sel) if item_path(l))
        QMessageBox.information(self, tr('Périmètre'),
                                tr('{0} contour(s)\nPérimètre total : {1:.3f} mm').format(n, self.selection_length()))

    def _map_contours(self, fn) -> None:
        sel = self.canvas.selection
        shapes = [leaf for leaf in _leaves(sel) if isinstance(leaf, Shape)]
        new = [[fn(c) for c in leaf.path.contours] for leaf in shapes]
        if all(a is b for leaf, cs in zip(shapes, new) for a, b in zip(leaf.path.contours, cs)):
            return                                       # déjà ainsi : ni pas vide, ni Refaire vidé
        self.push_undo()
        for leaf, cs in zip(shapes, new):
            leaf.path = geom.Path(cs)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()

    def close_contours(self) -> None:
        self._map_contours(lambda c: c if c.closed else c.close())

    def open_contours(self) -> None:
        self._map_contours(lambda c: c.opened() if c.closed else c)
