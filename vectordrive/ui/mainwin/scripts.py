"""Fenêtre principale : scripts, esquisses, polices dessinées, repères de coupe, image, souris.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ScriptsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.document import Group, Shape, Text
from ..canvas import _leaves
from ...i18n import tr


class ScriptsMixin:
    """Méthodes de la fenêtre principale : scripts, esquisses, polices dessinées, repères de coupe, image, souris."""

    def _te_script_folder(self):
        """Le dossier ShapeScript de TypeEdit s'il est installé."""
        import os
        import pathlib
        if os.environ.get('VECTORDRIVE_NO_TYPEEDIT') == '1':
            return None
        from ..themes import ribbon_script_files
        for f in ribbon_script_files():
            for parent in pathlib.Path(f).parents:
                if (parent / 'ShapeScript').is_dir():
                    return parent / 'ShapeScript'
        return None

    def script_slot_text(self, n: int) -> str:
        """Le libellé d'un bouton de script : son numéro, et le nom du script qu'il lance."""
        import pathlib
        path = str(self.settings.value(f'scripts/bouton_{n}', '') or '')
        return f'{tr("Script {0}").format(n)} : {pathlib.Path(path).stem}' if path else tr('Script {0}').format(n)

    def set_script_slot(self, n: int, path) -> None:
        self.settings.setValue(f'scripts/bouton_{n}', str(path))
        self.A[f'script_{n}'].setText(self.script_slot_text(n))

    def script_slot(self, n: int):
        """Lance le script du bouton `n` ; s'il n'en a pas ou que le fichier a disparu, la fenêtre des scripts s'ouvre."""
        import pathlib
        path = str(self.settings.value(f'scripts/bouton_{n}', '') or '')
        if not path or not pathlib.Path(path).is_file():
            return self.shape_script()
        return self.run_script_file(path)

    def run_script_file(self, name, params=()):
        """Lance un script d'après son nom (bouton, ligne de commande) et dit ce qui ne va pas."""
        from ...core import shapescript as SS
        from ..script_dialog import why
        title = tr('Script')
        path = SS.find_script(name, self._te_script_folder())
        if path is None:
            QMessageBox.warning(self, title, tr('Script introuvable : {0}').format(name))
            return None
        try:
            return self.run_shape_script(SS.read_text(path), path, params)
        except SS.ScriptError as ex:
            QMessageBox.warning(self, title, f'{path.name}\n{why(ex)}')
            return None

    def sketch_edit(self):
        """Esquisse contrainte : la reprendre, partir des traits et arcs sélectionnés, ou d'une page blanche."""
        from ...core import sketch as SK
        from ...core.geom import Path
        from ..sketch_editor import MAX_ENTITIES, SketchEditor
        title = tr('Esquisse contrainte')
        sel = [it for it in self.canvas.selection if isinstance(it, Shape) and it.path.contours]
        if len(sel) == 1 and 'sketch' in sel[0].extra:
            return self.edit_sketch(sel[0])
        sk, ignored = SK.from_path(Path([c for it in sel for c in it.path.contours]))
        if len(sk.lines) + len(sk.circles) > MAX_ENTITIES:
            QMessageBox.information(self, title, tr('Trop de morceaux pour une esquisse : {0} au plus.').format(MAX_ENTITIES))
            return None
        if sel and not sk.lines and not sk.circles:
            QMessageBox.information(self, title, tr('Rien à reprendre : une esquisse garde les traits et les arcs, pas les courbes.'))
            return None
        dlg = SketchEditor(self, sk, ignored)
        self.sketch_box = dlg
        if not dlg.exec():
            return None
        return self.sketch_done(dlg.sketch, sel)

    def sketch_done(self, sk, replaced=()):
        """L'objet d'une esquisse validée, à la place de ce dont elle est partie ; None si elle est vide."""
        path = sk.to_path()
        if path.bbox() is None:                              # (vide, ou seulement de construction : rien ne change)
            self._nothing_placed()
            return None
        shape = Shape(path=path, name=tr('Esquisse'), tool=replaced[0].tool if replaced else self.canvas.current_tool_index)
        shape.extra['sketch'] = sk.to_dict()
        shape.extra['sketch_box'] = list(path.bbox())
        if replaced:
            L = self.canvas.doc.layer_of(replaced[0])
            self.push_undo(tr('Esquisse contrainte'))
            from ...core.combine import traced
            follow, fused = self._ops_guard(replaced), traced(replaced)
            for old in replaced:
                layer = self.canvas.doc.layer_of(old)
                if layer is not None:
                    layer.items[:] = [it for it in layer.items if it is not old]
            L.items.append(shape)
            follow({shape.id: fused})
            self.canvas.invalidate()
            self.canvas.select([shape])
            self._on_doc_changed()
        else:
            self._add_items([shape])
        return shape

    def edit_sketch(self, item):
        """Reprendre l'esquisse d'un objet ; il garde sa place si on l'a déplacé depuis. Tourné ou mis à l'échelle depuis,
        il repart de l'esquisse telle qu'elle a été validée, et on le dit."""
        from ...core import sketch as SK
        from ..sketch_editor import SketchEditor
        was = item.extra.get('sketch_box') or item.bbox()
        now = item.bbox()
        same = abs((now[2] - now[0]) - (was[2] - was[0])) < 1e-3 and abs((now[3] - now[1]) - (was[3] - was[1])) < 1e-3
        dlg = SketchEditor(self, SK.Sketch.from_dict(item.extra['sketch']))
        if not same:
            dlg.message = tr('Objet tourné ou mis à l’échelle depuis : on repart de l’esquisse validée.')
            dlg.refresh(keep_message=True)
        self.sketch_box = dlg
        if not dlg.exec():
            return None
        if dlg.sketch.to_path().bbox() is None:               # (vidée : l'objet reste tel qu'il était)
            self._nothing_placed()
            return None
        new = self._sketch_shape(item, dlg.sketch)
        self._replace_item(item, new, tr('Esquisse contrainte'))
        return new

    def _sketch_shape(self, item, sketch):
        """La forme d'une esquisse reprise, à la place où `item` a été déplacé depuis."""
        from ...core import sketch as SK
        from ...core.geom import Affine
        was = item.extra.get('sketch_box') or item.bbox()
        now = item.bbox()
        path = sketch.to_path()
        box = path.bbox()
        new = Shape(path=path, name=item.name, tool=item.tool)
        new.extra['sketch'] = sketch.to_dict()
        new.extra['sketch_box'] = list(box)
        dx = (now[0] + now[2] - was[0] - was[2]) / 2
        dy = (now[1] + now[3] - was[1] - was[3]) / 2
        if dx or dy:
            new.path = new.path.transformed(Affine.translation(dx, dy))
            new.extra['sketch_box'] = list(new.path.bbox())
            sk = SK.Sketch.from_dict(new.extra['sketch'])
            for v in sk.points.values():
                v[0] += dx
                v[1] += dy
            for c in sk.constraints:
                if c.kind == 'fix':
                    c.value = (float(c.value[0]) + dx, float(c.value[1]) + dy)
            new.extra['sketch'] = sk.to_dict()
        return new

    def shape_script(self):
        """La fenêtre des scripts de forme."""
        from ..script_dialog import ScriptDialog
        dlg = ScriptDialog(self, self._te_script_folder())
        dlg.exec()
        return dlg

    def _script_shape(self, got, text: str, path, name: str):
        from ...core.document import Shape
        from ...core.geom import Path
        shape = Shape(path=Path(got.contours), name=name or tr('Script'), tool=self.canvas.current_tool_index)
        if got.reedit is not None:
            shape.extra['script'] = {'name': name, 'text': text, 'params': got.reedit,
                                     'path': str(path) if path is not None else '',
                                     'box': list(Path(got.contours).bbox())}
        return shape

    def run_shape_script(self, text: str, path=None, params=()):
        """Lance le script et ajoute ce qu'il dessine à la page ; None s'il ne dessine rien ou si on annule.
        Une erreur remonte en `ScriptError`. Les valeurs que le script garde ne sont écrites que s'il a abouti."""
        from ...core import shapescript as SS
        from ..script_dialog import make_host
        host = make_host(self, path, params)
        got = SS.run(text, host)
        if path is not None:
            SS.save_values(path, host.profile)
        if not got.contours:
            return None
        shape = self._script_shape(got, text, path, path.stem if path is not None else '')
        self._add_items([shape])
        return shape

    def edit_script_object(self, item):
        """Relance le script d'un objet qui en vient, avec ses paramètres ; le résultat le remplace là où il a été déplacé."""
        import pathlib
        from ...core import shapescript as SS
        from ...core.geom import Affine
        from ..script_dialog import make_host, why
        title = tr('Script')
        data = item.extra['script']
        path = pathlib.Path(data['path']) if data.get('path') else None
        host = make_host(self, path, reedit=dict(data.get('params') or {}))
        try:
            got = SS.run(data.get('text', ''), host)
        except SS.ScriptError as ex:
            QMessageBox.warning(self, title, why(ex))
            return None
        if not got.contours or got.reedit is None:
            return None                                  # annulé dans sa boîte : l'objet reste tel quel
        if path is not None:
            SS.save_values(path, host.profile)
        new = self._script_shape(got, data.get('text', ''), path, data.get('name', ''))
        new.tool, new.name = item.tool, item.name
        was = data.get('box') or item.bbox()
        now = item.bbox()
        dx = (now[0] + now[2] - was[0] - was[2]) / 2
        dy = (now[1] + now[3] - was[1] - was[3]) / 2
        if dx or dy:
            new.path = new.path.transformed(Affine.translation(dx, dy))
        self._replace_item(item, new, title)
        return new

    def add_svg_font(self, path: str | None = None) -> str | None:
        """Copie une police SVG dans le dossier des polices de l'utilisateur ; rend son nom."""
        import shutil
        from ...core import fonts, svgfonts
        title = tr('Ajouter une police SVG…')
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, title, self._last_dir('police'), tr('Polices SVG (*.svg)'))
            if not path:
                return None
        name = svgfonts.font_name(path)
        font = None
        if name:
            try:
                font = svgfonts.SvgFont(path)
            except Exception:                            # XML abîmé, pas de caractère : même réponse
                font = None
        if font is None:
            QMessageBox.information(self, title, tr('Ce fichier SVG ne contient pas de police.'))
            return None
        target = fonts.user_font_dir() / pathlib.Path(path).name
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.resolve() != pathlib.Path(path).resolve():
                shutil.copyfile(path, target)
        except OSError as ex:
            QMessageBox.critical(self, title, str(ex))
            return None
        fonts.refresh()
        svgfonts.load.cache_clear()
        self._remember_dir('police', path)
        self.statusBar().showMessage(tr('Police « {0} » ajoutée : {1} caractères.').format(name, len(font.index)), 8000)
        return name

    def font_editor(self):
        """L'éditeur de polices : il reste ouvert pendant qu'on dessine le caractère."""
        from ..font_editor import FontEditor
        box = getattr(self, '_font_editor_box', None)
        if box is None:
            box = self._font_editor_box = FontEditor(self)
        box.show()
        box.raise_()
        box.activateWindow()
        return box

    def font_redrawn(self, name: str) -> int:
        """Une police a changé sur le disque : les textes du dessin qui s'en servent suivent. Rend leur nombre."""
        from ...core import text as TX
        n = 0
        for it in self.canvas.doc.iter_leaves():
            if isinstance(it, Text) and name in {it.font, *(f.get('font') for f in TX.char_fx(it).values())}:
                it.outline = TX.outline_for(it)
                n += 1
        if n:
            self.canvas.invalidate()
        return n

    def crop_marks(self, spec=None):
        """Traits de coupe / hirondelles autour de la sélection (sinon de la
        plaque) : un groupe posé ; rend le groupe."""
        from dataclasses import asdict
        from ...core import cropmarks as CM
        from ...core.geom import Path
        sel = list(self.canvas.selection)
        if sel:
            bbs = [b for it in sel if (b := it.bbox())]
            bb = (min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs))
        elif self.canvas.doc.plate is not None:
            pl = self.canvas.doc.plate
            bb = (0.0, 0.0, pl.width, pl.height)
        else:
            self.statusBar().showMessage(tr('Sélectionnez les objets à encadrer.'), 5000)
            return None
        if spec is None:
            from ..dialogs import ParamsDialog
            last = self.settings.value('dessin/traits_coupe', None)
            spec = CM.CropMarksSpec(**{k: v for k, v in last.items() if k in CM.CropMarksSpec.__dataclass_fields__}) \
                if isinstance(last, dict) else CM.CropMarksSpec()
            dlg = ParamsDialog(self, tr('Traits de coupe'), spec,
                               {'kind': tr('Repères'), 'length': tr('Longueur des traits (mm)'),
                                'gap': tr('Écart avec le cadre (mm)'), 'target': tr('Diamètre des cibles (mm)'),
                                'margin': tr('Cadre agrandi de (mm, fond perdu)')},
                               choices={'kind': [(k, tr(v)) for k, v in CM.KINDS]})
            if not dlg.exec():
                return None
            spec = dlg.result_params()
            self.settings.setValue('dessin/traits_coupe', asdict(spec))
        path = CM.marks(bb, spec)
        if not path.contours:
            return None
        g = Group(children=[Shape(path=Path([c]), tool=self.canvas.current_tool_index) for c in path.contours],
                  name=tr('Traits de coupe'), tool=self.canvas.current_tool_index)
        self._add_items([g])
        return g

    def image_edit(self, launch: bool = True) -> str | None:
        """Éditeur de bitmap (TypeEdit) : l'image choisie écrite en PNG dans un
        dossier temporaire et ouverte dans l'éditeur d'images du poste ; le
        fichier est surveillé, chaque enregistrement remplace les pixels de
        l'image (même place, même taille). Rend le chemin du fichier."""
        import os
        import tempfile
        from PySide6.QtCore import QBuffer, QFileSystemWatcher, QIODevice, QUrl
        from PySide6.QtGui import QDesktopServices
        from ...core.document import Image
        img = next((it for it in _leaves(self.canvas.selection) if isinstance(it, Image)), None)
        if img is None:
            self.statusBar().showMessage(tr('Sélectionnez une image.'), 5000)
            return None
        if img.fmt == 'dib':
            from ..canvas import dib_to_qimage
            q = dib_to_qimage(img.data)
        else:
            from ...core import safe_image
            q = safe_image.decode(img.data, safe_image.MAX_SOURCE)       # jamais réduite : elle revient
        if q is None or q.isNull():
            self.statusBar().showMessage(tr('Image illisible.'), 5000)
            return None
        folder = tempfile.mkdtemp(prefix='vectordrive_image_')
        path = os.path.join(folder, (img.name or 'image').replace('/', '_').replace('\\', '_') + '.png')
        q.save(path, 'PNG')
        if not hasattr(self, '_image_watch'):
            self._image_watch = QFileSystemWatcher(self)
            self._image_watch.fileChanged.connect(self._image_changed)
            self._image_files = {}
        self._image_files[path] = img.id
        self._image_watch.addPath(path)
        if launch:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.statusBar().showMessage(tr('Image ouverte dans l\'éditeur : enregistrez-la pour la reprendre ({0})')
                                     .format(path), 10000)
        return path

    def _image_changed(self, path: str) -> None:
        """Image enregistrée dans l'éditeur : ses pixels remplacent ceux de
        l'image du dessin (annulable)."""
        import os
        from ...core.document import Image
        item_id = getattr(self, '_image_files', {}).get(path)
        if item_id is None or not os.path.exists(path):
            return
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except OSError:
            return
        if not data:
            return
        if path not in self._image_watch.files():
            self._image_watch.addPath(path)               # certains éditeurs remplacent le fichier
        for L in self.canvas.doc.layers:
            for i, it in enumerate(L.items):
                if isinstance(it, Image) and it.id == item_id:
                    if it.data == data:
                        return
                    self.push_undo()
                    import copy as _copy
                    new = _copy.copy(it)
                    new.data, new.fmt = data, 'png'
                    from ...core.document import drop_source_object
                    drop_source_object(new)               # retouchée : plus le relief du VND d'origine (round 1100)
                    L.items[i] = new
                    self.canvas.selection = [new if s is it else s for s in self.canvas.selection]
                    self.canvas.invalidate()
                    self._on_doc_changed()
                    self.statusBar().showMessage(tr('Image reprise de l\'éditeur'), 4000)
                    return

    # --- SculptArt ---------------------------------------------------------------------------------
    MOUSE_WHEEL = (('zoom', 'Zoom avant / arrière'), ('defilement', 'Défilement (Ctrl : zoom, Maj : horizontal)'))

    MOUSE_RIGHT = (('aucun', 'Rien (glisser : déplacer la vue)'), ('zoom', 'Zoom avant'),
                   ('annuler', 'Défaire la dernière action'), ('poser', 'Poser l\'outil courant (comme Espace)'),
                   ('geler', 'Geler la sélection'))

    def apply_mouse_settings(self) -> None:
        st = self.settings
        w = str(st.value('souris/molette', 'zoom') or 'zoom')
        r = str(st.value('souris/bouton_droit', 'aucun') or 'aucun')
        self.canvas.wheel_mode = w if w in dict(self.MOUSE_WHEEL) else 'zoom'
        self.canvas.right_click = r if r in dict(self.MOUSE_RIGHT) else 'aucun'
        self.canvas.wheel_invert = st.value('souris/molette_inverse', False) in (True, 'true')

    def mouse_settings(self, params: dict | None = None) -> dict | None:
        """Utilisation de la souris (TypeEdit F5) : molette, clic droit (glisser
        avec le bouton droit ou la molette déplace toujours la vue ; double-clic
        sur la molette : tout voir)."""
        p = self._ask('souris', tr('Utilisation de la souris'),
                      [('wheel', str, self.canvas.wheel_mode, tr('Molette')),
                       ('invert', bool, self.canvas.wheel_invert,
                        tr('Inverser le zoom de la molette (vers soi : rapprocher)')),
                       ('right', str, self.canvas.right_click, tr('Clic droit (sans glisser)'))],
                      choices={'wheel': [(k, tr(v)) for k, v in self.MOUSE_WHEEL],
                               'right': [(k, tr(v)) for k, v in self.MOUSE_RIGHT]}, params=params)
        if p is None:
            return None
        self.settings.setValue('souris/molette', p['wheel'])
        self.settings.setValue('souris/molette_inverse', bool(p.get('invert', False)))
        self.settings.setValue('souris/bouton_droit', p['right'])
        self.apply_mouse_settings()
        return p

    def _on_right_click(self, what: str) -> None:
        if what == 'annuler':
            self.undo()
        elif what == 'geler' and (self.canvas.selection or self.canvas.frozen_selected()):
            self.freeze_selection()
        elif what == 'poser':
            from PySide6.QtCore import QEvent
            from PySide6.QtGui import QKeyEvent
            from PySide6.QtWidgets import QApplication
            key = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(self.canvas, key)

    def _ask_angle(self) -> float | None:
        """Angle voulu (rotation par référence), degrés depuis l'horizontale."""
        from PySide6.QtWidgets import QInputDialog
        v, ok = QInputDialog.getDouble(self, tr('Rotation par référence'), tr('Angle voulu (°, 0 : horizontal)'),
                                       0.0, -360.0, 360.0, 3)
        return v if ok else None

    def _ask_length(self, ref: float) -> float | None:
        """Nouvelle longueur (échelle par référence) ; None : abandon."""
        from PySide6.QtWidgets import QInputDialog
        v, ok = QInputDialog.getDouble(self, tr('Échelle par référence'),
                                       tr('Longueur de référence : {0} mm — nouvelle longueur (mm)').format(f'{ref:.4g}'),
                                       ref, 1e-6, 1e6, 4)
        return v if ok else None

    def leader_text(self) -> str | None:
        """Texte d'un repère (outil Cote, type Repère) ; None : abandon."""
        from PySide6.QtWidgets import QInputDialog
        last = str(self.settings.value('cotes/repere', '') or '')
        text, ok = QInputDialog.getText(self, tr('Repère'), tr('Texte du repère'), text=last)
        if not ok or not text.strip():
            return None
        self.settings.setValue('cotes/repere', text)
        return text
