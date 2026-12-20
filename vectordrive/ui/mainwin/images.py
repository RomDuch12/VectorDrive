"""Fenêtre principale : images du dessin (demande du 19/12) — leur affichage sous les contours, la comparaison en
filaire, le verrou et le calage par deux points. La fenêtre et l'outil : `ui/image_window.py` ; la logique :
`core/underlay.py`.
"""
from __future__ import annotations

import time

from ...core import underlay as U
from ...i18n import tr


class ImagesMixin:
    """Méthodes de `MainWindow` : images du dessin, sous les contours."""

    #: réglages d'une même image faits à la suite (curseur glissé) : un seul pas d'annulation, dans ce délai (s)
    IMAGE_STEP_S = 1.5

    def image_window(self, show: bool = True):
        """Ouvre « Images du dessin » (non bloquante) ; rend la fenêtre."""
        from ..image_window import ImageWindow
        win = getattr(self, '_image_window', None)
        if win is None:
            win = self._image_window = ImageWindow(self)
        if show:
            win.show()
            win.raise_()
        win.sync(follow=True)
        return win

    def _image_changed_here(self) -> None:
        """La fenêtre des images suit une commande faite ailleurs."""
        win = getattr(self, '_image_window', None)
        if win is not None:
            win.sync()

    def image_step_end(self) -> None:
        """Curseur relâché : le réglage suivant sera un autre pas d'annulation."""
        self._image_mark = None

    def set_image_view(self, image, **values) -> bool:
        """Change l'affichage de l'image `image` (l'objet : deux images peuvent porter le même identifiant) —
        `core.underlay.DEFAULTS` — jamais ses pixels ; annulable. Vrai si changé."""
        _top, im = U.find(self.canvas.doc, image)
        if im is None:
            return False
        before = U.view_of(im)
        probe = {k: v for k, v in values.items() if before.get(k) != v}
        if not probe:
            return False
        now = time.monotonic()
        key = (id(im), id(self.canvas.doc), tuple(sorted(probe)))
        mark = getattr(self, '_image_mark', None)
        same = mark is not None and mark[0] == key and now - mark[1] < self.IMAGE_STEP_S \
            and mark[2] == (getattr(self, '_undo_pushes', 0), len(self._undo))
        if not same:
            self.push_undo(tr('Affichage de l’image'))
        changed = U.set_view(im, **probe)
        self._image_mark = (key, now, (getattr(self, '_undo_pushes', 0), len(self._undo)))
        if not same:
            self._on_doc_changed()
        self.canvas.update()
        return changed

    def lock_image(self, image, on: bool) -> bool:
        """Verrouille (ou libère) une image de premier niveau : gelée, un clic ne la prend plus ; annulable."""
        top, im = U.find(self.canvas.doc, image)
        if im is None or top is not im or im.locked == bool(on):
            return False
        self.push_undo(tr('Verrou de l’image'))
        im.locked = bool(on)
        if on:
            self.canvas.select([s for s in self.canvas.selection if s is not im])
        self.canvas.invalidate()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Image verrouillée : un clic ne la prend plus') if on
                                     else tr('Image déverrouillée'), 5000)
        return True

    def _image_to_fit(self, image=None):
        """L'image à caler : celle demandée, sinon celle de la sélection, sinon la seule du dessin."""
        found = U.images(self.canvas.doc)
        if image is not None:
            return U.find(self.canvas.doc, image)[1]
        chosen = {id(x) for x in self.canvas.selection}
        picked = [im for top, im in found if id(top) in chosen]
        return picked[0] if picked else (found[0][1] if len(found) == 1 else None)

    def _image_held(self, im) -> bool:
        """Une image verrouillée (elle, son groupe ou son calque) ne change pas de place : dit, et vrai."""
        lock = U.lock_of(self.canvas.doc, im)
        if lock is None:
            return False
        self.statusBar().showMessage(
            tr('Image verrouillée : déverrouillez-la d’abord (« Images du dessin »)') if lock == 'image'
            else tr('Image sur le calque verrouillé « {0} » : déverrouillez-le d’abord').format(lock.name), 8000)
        return True

    def _for_this_drawing(self, fn, im):
        """La fin d'un outil lancé sur l'image `im` : `fn(image, …)`, la même image même si elle a été reposée
        entre-temps (annuler). Dans un autre onglet (une copie du dessin a les mêmes identifiants) : rien n'est touché,
        et c'est dit."""
        doc, at = self.canvas.doc, U.rank(self.canvas.doc, im)

        def end(*args):
            if self.canvas.doc is not doc:
                self.statusBar().showMessage(tr('Un autre dessin est affiché : l’image n’a pas été touchée'), 6000)
                return False
            now = U.find(doc, im, at)[1]
            return False if now is None else fn(now, *args)
        return end

    def image_fit(self, image=None):
        """Caler une image sur le dessin : deux repères cliqués sur elle, et leur place ; rend l'outil (None : pas
        d'image, on ne sait pas laquelle, ou elle est verrouillée)."""
        im = self._image_to_fit(image)
        if im is None:
            self.statusBar().showMessage(tr('Sélectionnez une image.'), 5000)
            return None
        if self._image_held(im):
            return None
        from ..image_window import ImageFitTool
        self.set_tool('select')
        c = self.canvas
        c.tool = 'pick_point'
        c.snap.clear_tracking()
        c.tool_obj = ImageFitTool(c, im, self._for_this_drawing(self.apply_image_fit, im))
        c.setCursor(c.tool_obj.cursor)
        c.setFocus()
        return c.tool_obj

    def apply_image_fit(self, image, m, k: float = 1.0, turn: float = 0.0) -> bool:
        """Pose l'image par la transformation `m` ; annulable. Verrouillée : refusé."""
        doc = self.canvas.doc
        _top, im = U.find(doc, image)
        if im is None or self._image_held(im):
            return False
        self.push_undo(tr('Caler l’image'))
        new = im.transformed(m)
        U.replace(doc, im, new)
        self.canvas.selection = [new if s is im else s for s in self.canvas.selection]
        self.canvas.invalidate()
        self._on_doc_changed()
        self._image_changed_here()
        self.statusBar().showMessage(tr('Image calée : échelle × {0:.4f}, rotation {1:.2f}°').format(k, turn), 10000)
        return True

    # --- rogner, écarts ----------------------------------------------------------------
    def image_crop(self, image=None, box=None) -> bool:
        """Rogner une image au rectangle `box` (mm), glissé à la souris s'il n'est pas donné ; annulable.
        Verrouillée : refusé. Ouverte dans l'éditeur d'images : son fichier, plus grand, n'est plus suivi."""
        im = self._image_to_fit(image)
        if im is None:
            self.statusBar().showMessage(tr('Sélectionnez une image.'), 5000)
            return False
        if 'galbe' in im.extra or 'vnd_obj' in im.extra:
            self.statusBar().showMessage(tr('Un relief ne se rogne pas ici : ses pixels sont des hauteurs'), 6000)
            return False
        if self._image_held(im):
            return False
        if box is None:
            from .. import tools as T
            self.set_tool('select')
            c = self.canvas
            c.tool = 'pick_point'
            c.snap.clear_tracking()
            c.tool_obj = T.DragRectTool(c, self._for_this_drawing(self.image_crop, im), None,
                                        tr('Glissez le rectangle à garder sur l’image'))
            c.setCursor(c.tool_obj.cursor)
            c.setFocus()
            return False
        from ...core import safe_image
        from .. import raster_ops
        from ..progress import Cancelled, run

        def work():                                      # décoder, rogner, écrire : des secondes pour une grande photo
            new = raster_ops.crop(im, box)
            return new, safe_image.decode(new.data) if new is not None and new is not im else None
        try:
            new, picture = run(self, tr('Rogner l’image'), work)
        except Cancelled:
            self.statusBar().showMessage(tr('Annulé.'), 4000)
            return False
        if new is None or new is im:
            self.statusBar().showMessage(tr('Rien à rogner : le rectangle couvre toute l’image') if new is im
                                         else tr('Rien à rogner : le rectangle ne touche pas l’image'), 6000)
            return False
        self.push_undo(tr('Rogner l’image'))
        U.replace(self.canvas.doc, im, new)
        self.canvas._images[id(new.data)] = (new.data, picture)          # déjà décodée : le repeint n'attend pas
        self.canvas.selection = [new if s is im else s for s in self.canvas.selection]
        self.canvas.invalidate()
        self._on_doc_changed()
        self._image_changed_here()
        self.statusBar().showMessage(
            tr('Image rognée. Son fichier ouvert dans l’éditeur n’est plus suivi : relancez « Éditer l’image »')
            if self._forget_edited(im.id) else tr('Image rognée'), 10000)
        return True

    def _forget_edited(self, image_id) -> bool:
        """L'image n'est plus celle que montre l'éditeur externe : un enregistrement là-bas ne la remplace plus."""
        files = getattr(self, '_image_files', {})
        gone = [path for path, k in files.items() if k == image_id]
        for path in gone:
            del files[path]
            self._image_watch.removePath(path)
        return bool(gone)

    def _gap_here(self):
        """La carte des écarts du dessin affiché, ou None (chaque onglet a la sienne)."""
        self._gaps = [g for g in getattr(self, '_gaps', ()) if g.doc() is not None]
        return next((g for g in self._gaps if g.doc() is self.canvas.doc), None)

    def image_gap_tab(self) -> None:
        """L'aperçu, le bouton et la fenêtre montrent les écarts du dessin affiché (onglet changé, carte ouverte)."""
        here = self._gap_here()
        self.canvas.set_overlay('ecarts_image', here)
        if 'image_gap' in getattr(self, 'A', {}):
            self._check_quietly('image_gap', here is not None)
        win = getattr(self, '_image_window', None)
        if win is not None:
            win.show_gap(here)

    def toggle_image_gap(self, on: bool, image=None) -> bool:
        """Montre (ou retire) les écarts entre une image et les contours fermés, remplis pair-impair."""
        from ..image_window import GapOverlay
        old = self._gap_here()
        if old is not None:
            old.stop()
            self._gaps.remove(old)
        overlay = None
        if on:
            im = self._image_to_fit(image)
            if im is None:
                self.statusBar().showMessage(tr('Sélectionnez une image.'), 5000)
            else:
                overlay = GapOverlay(self, im)
                if overlay.refresh():
                    self._gaps.append(overlay)
                else:
                    self.statusBar().showMessage(tr('Annulé.') if overlay.small[0] is None else tr('Image illisible.'),
                                                 5000)
                    overlay.stop()
                    overlay = None
        if overlay is not None:
            self.statusBar().showMessage(
                tr('Rouge : encre sans contour ({0:.1f} %). Bleu : contour sans encre ({1:.1f} %).')
                .format(*(100.0 * v for v in overlay.shares)), 10000)
        self.image_gap_tab()
        return overlay is not None

    # --- comparer ----------------------------------------------------------------------
    def _toggle_image_compare(self, on) -> None:
        self.canvas.image_compare = bool(on)
        self.canvas.update()
        if on and not U.images(self.canvas.doc):
            self.statusBar().showMessage(tr('Aucune image dans ce dessin : « Importer » (Ctrl+I) en pose une'), 6000)

    def set_image_ink(self, color: str) -> None:
        """La couleur des contours comparés à une image ; gardée dans les réglages."""
        from PySide6.QtGui import QColor
        if not QColor(color).isValid():
            return
        self.canvas.image_ink = color
        self.settings.setValue('vue/image_couleur', color)
        self.canvas.update()
