"""Fenêtre principale : barre d’état, sélection, mise en forme des textes, propriétés, liens, temps de travail.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `StatusMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib
import weakref

from PySide6.QtWidgets import QMessageBox

from ... import __version__
from ...core import scene_native
from ...core.document import Group, Shape, Text
from ..canvas import _leaves, item_path
from ...i18n import tr


class StatusMixin:
    """Méthodes de la fenêtre principale : barre d’état, sélection, mise en forme des textes, propriétés, liens, temps
    de travail."""

    # --- état ---------------------------------------------------------------
    def _center(self):
        from PySide6.QtCore import QPointF
        return QPointF(self.canvas.width() / 2, self.canvas.height() / 2)

    def _title(self) -> None:
        tab = self.docs[self.doc_index] if 0 <= self.doc_index < len(self.docs) else None
        name = pathlib.Path(self.path).name if self.path else tr('Sans titre')
        if tab is not None and tab.title:                # le nom donné à l'onglet (« Renommer… »)
            name = tab.title
        self.setWindowTitle(f'{name}{" *" if self.modified else ""} — VectorDrive {__version__}')
        self._sync_tabs()

    def _on_cursor(self, x, y) -> None:
        self._on_snap(x, y, '')

    def _on_snap(self, x, y, kind) -> None:
        """Le point accroché (demande du 15/11) : ses coordonnées dans la barre d'état, par rapport à l'origine du
        dessin, et sa nature (Nœud, Milieu…) ; sans point accroché, le pointeur."""
        from ...core.snap import LABELS
        self._pos_raw = (x, y, kind)                     # pour une origine déplacée
        ox, oy = self.canvas.origin
        text = f'X: {x - ox:9.3f}  Y: {y - oy:9.3f} mm'
        if kind:
            text += '  ⌖ ' + tr(LABELS.get(kind, kind))
        self.lbl_pos.setText(text)

    def _selection_paths(self, name: str) -> tuple:
        """(tracés de la sélection, segments dont la mesure `name` n'est pas encore gardée, toutes ces mesures ou None)."""
        got = scene_native.facts(self.canvas.selection, name)
        if got is None:
            paths = [p for p in (item_path(leaf) for leaf in _leaves(self.canvas.selection)) if p]
            got = paths, sum(p.segment_count() for p in paths if name not in p.__dict__.get('_memo', {})), None
        return got

    def selection_length(self, limit: int | None = None) -> float | None:
        """Périmètre de la sélection (mm). Avec `limit` : None si la
        sélection compte plus de segments dont la longueur n'est pas déjà
        connue (le calcul attend alors la commande Périmètre)."""
        paths, todo, known = self._selection_paths('length')
        if known is not None:                            # toutes gardées avec leur tracé
            return sum(known)
        if limit is not None:
            if todo > limit:
                return None
            if todo > self.LENGTHS_THREAD_SEGMENTS and self._lengths_later(paths):
                return None
        return sum(p.length() for p in paths)

    def selection_lengths(self, limit: int | None = None):
        """(périmètre des contours fermés, longueur des contours ouverts) de la sélection, en mm. Avec `limit` :
        None si la sélection compte plus de segments dont les longueurs ne sont pas déjà connues."""
        paths, todo, known = self._selection_paths('lengths')
        if limit is not None:
            if todo > limit:
                return None
            if todo > self.LENGTHS_THREAD_SEGMENTS and self._lengths_later(paths):
                return None
        closed = opened = 0.0
        for c, o in (p.lengths() for p in paths) if known is None else known:
            closed, opened = closed + c, opened + o
        return closed, opened

    #: segments dont la longueur reste à calculer au-delà desquels la barre d'état et Cotes la calculent dans un fil
    #: de travail : elle paraît un instant après la sélection (Ctrl+A de 20 000 objets : 0,3 à 1 s de moins de gel)
    LENGTHS_THREAD_SEGMENTS = 30_000
    _lengths_job = None

    def _lengths_later(self, paths: list) -> bool:
        """Longueurs (`Path.length`, `Path.lengths`, gardées avec chaque tracé) calculées dans un fil de travail, puis
        la barre d'état et Cotes remises à jour (`_selection_info`) : les mêmes valeurs, un instant plus tard. Un seul
        calcul à la fois ; demandé pendant un calcul, il est refait après. Rend vrai (la valeur viendra plus tard)."""
        import threading
        from PySide6.QtCore import QTimer
        from .. import progress
        if self._lengths_job is not None:
            return True                                  # `_selection_info` refait à la fin du calcul en cours
        if getattr(self, '_lengths_failed', False):     # le dernier calcul a échoué : celui-ci ici, comme avant
            self._lengths_failed = False                 # (l'erreur se voit), le suivant de nouveau dans un fil
            return False
        job = self._lengths_job = {'done': False}

        def work():
            try:
                for p in paths:                          # des tracés jamais modifiés en place : rien n'est partagé
                    p.lengths()                          # qu'on écrive (leur mémo, comme dans le fil de l'interface)
                    p.length()
            except Exception:                            # noqa: BLE001 (refait dans le fil de l'interface)
                self._lengths_failed = True
            finally:
                job['done'] = True

        timer = job['timer'] = QTimer(self)
        timer.setInterval(40)

        def release():                                   # une fois : à la fin, ou la fenêtre détruite avant
            if job.get('fast') and not job.get('released'):
                job['released'] = True
                progress._fast_switch(False)

        def poll():
            if 'thread' not in job:                      # parti au premier tic : la sélection est d'abord dessinée
                progress._fast_switch(True)              # (sinon le dessin, en Python, partage le verrou de
                job['fast'] = True                       # l'interpréteur et dure deux fois plus) ; le fil de
                job['thread'] = threading.Thread(target=work, name='vd-longueurs', daemon=True)    # l'interface
                job['thread'].start()                    # reprend vite la main (`progress._fast_switch`)
                return
            if not job['done']:
                return
            timer.stop()
            timer.deleteLater()
            release()
            self._lengths_job = None
            try:
                self._selection_info()                   # les longueurs, gardées : lues tout de suite
            except RuntimeError:                         # fenêtre fermée entre-temps
                pass
        timer.timeout.connect(lambda: poll())
        timer.destroyed.connect(lambda _o=None: release())
        timer.start()
        return True

    def copy_text_format(self) -> int:
        """Reproduire la mise en forme (TypeEdit) : plusieurs textes
        sélectionnés — celle du premier va aux autres ; un seul — elle est
        prise, et va aux textes cliqués ensuite. Rend le nombre de textes
        changés (0 si la mise en forme est seulement prise)."""
        from ...core import text as TX
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not texts:
            self.statusBar().showMessage(tr('Sélectionnez le texte dont la mise en forme est à reproduire.'), 5000)
            return 0
        if len(texts) == 1:
            self._format_brush = (texts[0], TX.text_format(texts[0]))
            self._props_brush = None
            self.statusBar().showMessage(tr('Mise en forme prise : cliquez les textes à mettre en forme.'), 8000)
            return 0
        return self._paint_format(texts[1:], TX.text_format(texts[0]))

    #: champs des informations du document (doc.extra['info'])
    DOC_INFO = (('title', 'Titre'), ('author', 'Auteur'), ('client', 'Client'), ('reference', 'Référence'))

    def doc_stats(self) -> dict:
        """Chiffres du document : calques, objets, textes, images, temps passé (s)."""
        from ...core.document import Image
        doc = self.canvas.doc
        leaves = list(doc.iter_leaves())
        return {'calques': len(doc.layers), 'objets': sum(len(L.items) for L in doc.layers),
                'textes': sum(1 for it in leaves if isinstance(it, Text)),
                'images': sum(1 for it in leaves if isinstance(it, Image)),
                'temps': float(doc.extra.get('work_time', 0.0) or 0.0)}

    def set_doc_info(self, info: dict) -> bool:
        """Informations du document remplacées (annulable) ; False si rien ne change."""
        keys = [k for k, _l in self.DOC_INFO] + ['comments']
        new = {k: str(info.get(k, '') or '') for k in keys if str(info.get(k, '') or '').strip()}
        doc = self.canvas.doc
        if new == (doc.extra.get('info') or {}):
            return False
        self.push_undo(tr('Informations'), keys=('info',))
        if new:
            doc.extra['info'] = new
        else:
            doc.extra.pop('info', None)
        self._on_doc_changed()
        return True

    def doc_info_dialog(self) -> bool:
        """Fenêtre des informations du document."""
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                                       QPlainTextEdit)
        info = dict(self.canvas.doc.extra.get('info') or {})
        d = QDialog(self)
        from ..fit import release
        release(d)                                     # fermée : détruite, pas gardée
        d.setWindowTitle(tr('Informations'))
        f = QFormLayout(d)
        edits = {}
        for k, label in self.DOC_INFO:
            e = QLineEdit(info.get(k, ''), d)
            f.addRow(tr(label), e)
            edits[k] = e
        com = QPlainTextEdit(info.get('comments', ''), d)
        com.setMinimumHeight(90)
        f.addRow(tr('Commentaires'), com)
        st = self.doc_stats()
        m = int(st['temps'] // 60)
        f.addRow(tr('Fichier'), QLabel(self.path or tr('pas encore enregistré'), d))
        f.addRow(tr('Contenu'), QLabel(tr('{0} calque(s), {1} objet(s), {2} texte(s), {3} image(s)').format(
            st['calques'], st['objets'], st['textes'], st['images']), d))
        f.addRow(tr('Temps passé'), QLabel(tr('{0} h {1:02d}').format(m // 60, m % 60), d))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=d)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() != QDialog.DialogCode.Accepted:
            return False
        return self.set_doc_info(dict({k: e.text() for k, e in edits.items()}, comments=com.toPlainText()))

    def text_styles(self) -> dict:
        """Styles de texte enregistrés : {nom: mise en forme}."""
        import json
        try:
            got = json.loads(str(self.settings.value('texte/styles', '{}') or '{}'))
        except ValueError:
            got = {}
        return got if isinstance(got, dict) else {}

    def text_style(self, action: str, name: str) -> int:
        """'save' : la mise en forme du premier texte choisi sous `name` ;
        'apply' : le style aux textes choisis (rend leur nombre) ; 'delete'."""
        import json
        from ...core import text as TX
        styles = self.text_styles()
        name = name.strip()
        texts = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text)]
        if not name:
            return 0
        if action == 'save':
            if not texts:
                self.statusBar().showMessage(tr('Sélectionnez le texte dont la mise en forme est à enregistrer.'),
                                             5000)
                return 0
            styles[name] = TX.text_format(texts[0])
        elif action == 'delete':
            if styles.pop(name, None) is None:
                return 0
        elif action == 'apply':
            fmt = styles.get(name)
            if fmt is None or not texts:
                return 0
            self.settings.setValue('texte/style_courant', name)
            return self._paint_format(texts, fmt)
        self.settings.setValue('texte/styles', json.dumps(styles, ensure_ascii=False))
        return 1

    def text_presets_dialog(self, exec_dialog: bool = True):
        """Gestionnaire des préréglages de texte (les styles de texte d'avant y sont)."""
        from ..text_presets import PresetsDialog
        dlg = PresetsDialog(self)
        if exec_dialog:
            dlg.exec()
            self.refresh_text_bars()
        return dlg

    def _textbars(self) -> list:
        """Les onglets Mise en forme : celui de VectorDrive, celui de la disposition TypeEdit 13 s'il y est."""
        return [b for b in (getattr(self, 'textbar', None), getattr(self, 'textbar_te', None)) if b is not None]

    def refresh_text_bars(self) -> None:
        for bar in self._textbars():
            bar.refresh()

    def use_text_preset(self, name: str) -> int:
        """Le préréglage `name` posé sur les textes sélectionnés (rend leur nombre) et pris pour les nouveaux textes."""
        from .. import text_presets as TP
        from ..textbar import selected_texts
        fmt = TP.load(self.settings).get(name)
        if fmt is None:
            return 0
        TP.set_new_text_format(self.settings, fmt, name)
        self.settings.setValue('texte/style_courant', name)
        texts = selected_texts(self)
        n = self._paint_format(texts, fmt) if texts else 0
        if not texts:
            self.statusBar().showMessage(tr('Nouveaux textes : préréglage « {0} »').format(name), 5000)
        self.refresh_text_bars()
        return n

    def save_text_preset(self, name: str | None = None) -> str:
        """La mise en forme du premier texte sélectionné (sans sélection : celle des nouveaux textes) enregistrée
        comme préréglage `name` (demandé s'il n'est pas donné ; un préréglage du même nom est remplacé, après
        confirmation) ; rend le nom, '' si rien n'est enregistré."""
        from PySide6.QtWidgets import QInputDialog
        from ...core import text as TX
        from .. import text_presets as TP
        from ..textbar import selected_texts
        texts = selected_texts(self)
        fmt = TX.text_format(texts[0]) if texts else TP.new_text_format(self.settings)
        presets = TP.load(self.settings)
        if name is None:
            name, ok = QInputDialog.getText(self, tr('Enregistrer le préréglage'), tr('Nom du préréglage'),
                                            text=str(self.settings.value(TP.CURRENT, '') or '') or TP.values(fmt)['font'])
            if not ok:
                return ''
            name = name.strip()
            if name in presets and QMessageBox.question(
                    self, tr('Enregistrer le préréglage'),
                    tr('Le préréglage « {0} » existe : le remplacer ?').format(name)) != QMessageBox.StandardButton.Yes:
                return ''
        name = name.strip()
        if not name:
            return ''
        presets[name] = TP.norm(fmt)
        TP.save(self.settings, presets)
        if not texts:
            TP.set_new_text_format(self.settings, fmt, name)
        self.statusBar().showMessage(tr('Préréglage « {0} » enregistré').format(name), 5000)
        self.refresh_text_bars()
        return name

    def text_styles_dialog(self) -> None:
        """Les styles de texte : le gestionnaire des préréglages."""
        self.text_presets_dialog()

    def _paint_format(self, targets: list, fmt: dict) -> int:
        from ...core import text as TX
        from ...core.document import drop_source_object
        self._format_brush = None
        todo = [t for t in targets if TX.formatted(t, fmt) != TX.text_format(t)]     # rien à changer : pas d'étape
        if not todo:
            return 0
        self.push_undo(tr('Reproduire la mise en forme'))
        n = 0
        for t in todo:
            if TX.apply_format(t, fmt):
                drop_source_object(t)
                n += 1
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Mise en forme reproduite sur {0} texte(s)').format(n), 5000)
        return n

    #: propriétés reproduites : (option de F10 › Dessin, nom)
    MATCH_PROPS = (('proprietes/outil', 'outil'), ('proprietes/plein', 'plein'), ('proprietes/calque', 'calque'),
                   ('proprietes/texte', 'texte'))

    def _layer_of(self, it):
        """Calque qui porte l'objet (dans un groupe compris), ou None."""
        def holds(items):
            return any(x is it or (isinstance(x, Group) and holds(x.children)) for x in items)
        return next((L for L in self.canvas.doc.layers if holds(L.items)), None)

    def toggle_fill(self, fill: bool | None = None) -> int:
        """Remplir ou vider la sélection, groupes compris : `fill` à None, tout ce qui est rempli se vide, sinon tout
        se remplit. Seules les formes à contours fermés se remplissent ; un volume 3D et un texte ne changent pas.
        Rend le nombre de formes changées."""
        sel = list(self.canvas.selection)
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez les objets à remplir ou à vider.'), 5000)
            return 0
        shapes = [x for x in _leaves(sel) if isinstance(x, Shape) and 'solide' not in x.extra]
        closed = [x for x in shapes if any(c.closed for c in x.path.contours)]
        if fill is None:
            fill = not (closed and all(x.filled for x in closed))
        work = [x for x in (closed if fill else shapes) if bool(x.filled) != fill]
        if not work:
            self.statusBar().showMessage(tr('Aucun contour fermé à remplir dans la sélection.') if fill and not closed
                                         else tr('Ces objets sont déjà comme cela.'), 5000)
            return 0
        self.push_undo(tr('Remplir') if fill else tr('Vider'))
        for x in work:
            x.filled = fill
        self.canvas.invalidate()
        self._on_doc_changed()
        msg = (tr('{0} forme(s) remplie(s)') if fill else tr('{0} forme(s) vidée(s)')).format(len(work))
        if not fill and self.canvas.show_fill:           # sinon, tout paraîtrait encore rempli
            msg += tr(' ; l\'affichage Remplissage (Ctrl+9) reste actif et montre tout rempli')
        self.statusBar().showMessage(msg, 8000)
        return len(work)

    def _props_of(self, it) -> dict:
        from ...core import text as TX
        first = next(_leaves([it]), it)
        return {'outil': first.tool, 'plein': bool(first.filled) if isinstance(first, Shape) else None,
                'calque': self._layer_of(it), 'texte': TX.text_format(first) if isinstance(first, Text) else None}

    def match_properties(self) -> int:
        """Reproduire les propriétés (comme MATCHPROP en DAO, d'après
        CADCraft) : plusieurs objets sélectionnés — celles du premier vont
        aux autres ; un seul — elles sont prises, et vont aux objets cliqués
        ensuite. Outil, remplissage, calque, mise en forme des textes, selon
        F10 › Dessin. Rend le nombre d'objets changés."""
        sel = list(self.canvas.selection)
        self._format_brush = None
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez l\'objet dont les propriétés sont à reproduire.'), 5000)
            return 0
        if len(sel) == 1:
            self._props_brush = (sel[0], self._props_of(sel[0]))
            self.statusBar().showMessage(tr('Propriétés prises : cliquez les objets qui les recevront.'), 8000)
            return 0
        return self._paint_props(sel[1:], self._props_of(sel[0]))

    def _paint_props(self, targets: list, props: dict) -> int:
        from ...core import text as TX
        from ...core.document import drop_source_object
        from ..options import value
        self._props_brush = None
        on = {name: bool(value(self.settings, key)) for key, name in self.MATCH_PROPS}
        layer = props['calque'] if on['calque'] else None
        if layer is not None:
            # Défaire, Refaire ou un autre onglet depuis : le calque pris n'est plus celui de ce dessin, un objet qui y
            # irait disparaîtrait ; le même ici (lui, son identifiant, son nom), sinon les objets gardent le leur
            layers, was = self.canvas.doc.layers, layer
            layer = next((x for same in (lambda x: x is was, lambda x: x.id == was.id, lambda x: x.name == was.name)
                          for x in layers if same(x)), None)

        home, top = {}, set()                            # objet → son calque ; ceux du premier niveau : le dessin
        if layer is not None:                            # parcouru une fois, pas une fois par objet (22/12)
            def walk(items, L):
                for x in items:
                    home.setdefault(id(x), L)
                    if isinstance(x, Group):
                        walk(x.children, L)
            for L in self.canvas.doc.layers:
                top.update(id(x) for x in L.items)
                walk(L.items, L)

        def todo(t):
            leaves = list(_leaves([t]))
            return ((on['outil'] and any(x.tool != props['outil'] for x in leaves))
                    or (on['plein'] and props['plein'] is not None
                        and any(isinstance(x, Shape) and bool(x.filled) != props['plein'] for x in leaves))
                    or (on['texte'] and props['texte'] is not None
                        and any(isinstance(x, Text) and TX.text_format(x) != props['texte'] for x in leaves))
                    or (layer is not None and home.get(id(t)) is not layer and id(t) in top))
        work = [t for t in targets if todo(t)]
        if not work:
            self.statusBar().showMessage(tr('Ces objets ont déjà ces propriétés.'), 5000)
            return 0
        self.push_undo(tr('Reproduire les propriétés'))
        moved = []                                       # objets du premier niveau qui changent de calque
        for t in work:
            if on['outil']:
                t.tool = props['outil']
            for x in _leaves([t]):
                if on['outil']:
                    x.tool = props['outil']
                if on['plein'] and props['plein'] is not None and isinstance(x, Shape):
                    x.filled = props['plein']
                if on['texte'] and props['texte'] is not None and isinstance(x, Text) and TX.apply_format(x, props['texte']):
                    drop_source_object(x)
            if layer is not None and home.get(id(t)) is not layer and id(t) in top:
                moved.append(t)
        if moved:
            gone = {id(t) for t in moved}
            for L in {id(home[k]): home[k] for k in gone}.values():
                L.items = [x for x in L.items if id(x) not in gone]
            layer.items.extend(moved)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Propriétés reproduites sur {0} objet(s)').format(len(work)), 5000)
        return len(work)

    def _toggled_command(self, act, slot, on) -> None:
        """Une commande à cocher : celles qui changent le dessin refusées dans l'onglet tenu par l'assistant (la coche
        revient) — les bascules d'affichage, de panneau ou d'outil, souvent cochées par le programme, passent ; sinon
        lancée avec l'état (`on`) si elle le prend, comme Qt le ferait."""
        if self.tab_locked() and str(act.property('vd_key') or '') in self.AGENT_TOGGLE_REFUSED:
            was = act.blockSignals(True)
            act.setChecked(not on)
            act.blockSignals(was)
            self._tab_refused()
            return
        import inspect
        try:
            ps = inspect.signature(slot).parameters.values()
            takes = any(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL) for p in ps)
        except (TypeError, ValueError):
            takes = True
        return slot(on) if takes else slot()

    def _on_selection(self) -> None:
        if getattr(self, '_agent_away', 0):              # l'assistant de passage dans son onglet : la sélection de
            return                                       # l'utilisateur revient telle quelle, son ruban ne bouge pas
        self.canvas._hover_cursor_after_change()         # Suppr sur une poignée : la double flèche ne reste pas
        kept = self._align_ref                           # la sélection change : la référence d'alignement est oubliée
        if kept is not None and kept[1] != {s.id for s in self.canvas.selection}:
            self._forget_align_ref()
        palette = getattr(self, 'color_panel', None)
        if palette is not None:                          # le panneau Couleur, s'il est montré : les couleurs choisies
            palette.sync()
        pb = getattr(self, '_props_brush', None)
        if pb is not None:                               # pinceau chargé : les objets cliqués prennent les propriétés
            targets = [t for t in self.canvas.selection if t is not pb[0]]
            if targets:
                self._paint_props(targets, pb[1])
                return
        brush = getattr(self, '_format_brush', None)
        if brush is not None:                            # pinceau chargé : les textes cliqués prennent le style
            targets = [t for t in _leaves(self.canvas.selection) if isinstance(t, Text) and t is not brush[0]]
            if targets:
                self._paint_format(targets, brush[1])
                return
        self._selection_info()
        self._text_context()

    def _text_context(self, raise_tab: bool = False) -> None:
        """L'onglet Mise en forme paraît quand des textes sont sélectionnés, et avec l'outil Texte (le formulaire du
        texte qui s'écrit) ; `raise_tab` (l'outil Texte choisi) : il passe devant, l'onglet d'avant revient quand il
        s'en va. Disposition TypeEdit 13 : son onglet Mise en forme (Rapido)."""
        from ..textbar import selected_texts
        r = getattr(self, 'ribbon', None)
        title = getattr(self, 'text_tab_title', None)
        idx = next((i for i in range(r.count()) if r.tabText(i) == title), -1) if r is not None else -1
        if idx < 0:
            return
        te = getattr(self, 'layout_active', False)
        typing = self.canvas.tool == 'text' and not te
        show = bool(selected_texts(self)) or typing
        if r.isTabVisible(idx) != show:
            was = r.currentIndex() == idx                # caché, Qt passe de lui-même à un onglet voisin
            r.setTabVisible(idx, show)
            if not show and (was or r.currentIndex() == idx):
                vis = [i for i in range(r.count()) if r.isTabVisible(i)]
                back = getattr(self, '_text_tab_back', -1)
                if vis:
                    r.setCurrentIndex(back if back in vis else vis[0])
            if not show:                                 # caché : l'onglet retenu ne vaut plus
                self._text_tab_back = -1
        if raise_tab and typing and r.currentIndex() != idx:
            self._text_tab_back = r.currentIndex()
            r.setCurrentIndex(idx)
        if raise_tab and te:
            for i in range(r.count()):
                k = r.widget(i).property('te_context')
                if k and str(k) in self.TE_TEXT_CONTEXTS and not r.isTabVisible(i):
                    self.show_te_context(k)
                    break
        self.refresh_text_bars()                         # sans sélection : les valeurs des nouveaux textes

    def set_text_align(self, kind: str) -> int:
        return self.textbar.apply('align', kind)

    #: inactivité au-delà de laquelle le compteur s'arrête (s)
    WORK_IDLE = 300.0

    def work_tick(self, now: float | None = None) -> float:
        """Ajoute au document le temps écoulé depuis le dernier passage, s'il
        y a eu une action depuis moins de WORK_IDLE ; rend le total (s)."""
        import time
        now = time.monotonic() if now is None else now
        doc = self.canvas.doc
        total = float(doc.extra.get('work_time', 0.0) or 0.0)
        if now - self._work_last <= self.WORK_IDLE:
            total += max(0.0, min(now, self._work_last + self.WORK_IDLE) - self._work_tick_at)
            doc.extra['work_time'] = total
        self._work_tick_at = now
        if self.A['work_time'].isChecked():
            m = int(total // 60)
            self.lbl_work.setText(tr('Temps : {0} h {1:02d}').format(m // 60, m % 60))
        return total

    def work_activity(self) -> None:
        import time
        now = time.monotonic()
        if now - self._work_last > self.WORK_IDLE:      # reprise après une pause : la pause ne compte pas
            self._work_tick_at = now
        self._work_last = now

    def set_colour_blind(self, on: bool) -> None:
        """Couleurs pour daltoniens (parcours FAO, repères) ; gardé dans les réglages."""
        from .. import cam_panel
        cam_panel.COLOUR_BLIND['on'] = bool(on)
        self.settings.setValue('vue/daltonien', bool(on))
        if self.A['colour_blind'].isChecked() != bool(on):
            self.A['colour_blind'].blockSignals(True)
            self.A['colour_blind'].setChecked(bool(on))
            self.A['colour_blind'].blockSignals(False)
        panel = getattr(self, 'cam_panel', None)
        if panel is not None and getattr(panel, 'toolpaths', None):
            panel.display(panel.toolpaths)               # pastilles et tracés recoloriés
        self.canvas.update()

    def _toggle_work_time(self, on: bool) -> None:
        self.settings.setValue('vue/compteur', on)
        self.lbl_work.setVisible(bool(on))
        if on:
            self.work_tick()

    _links_doc = None

    _links_cache: dict = {}

    def _links_state(self) -> dict:
        """L'état connu des originaux, propre au dessin affiché."""
        if self._links_doc is None or self.canvas.doc is not self._links_doc():
            self._links_doc = weakref.ref(self.canvas.doc)       # sans le retenir : son onglet fermé, il s'en va
            self._links_cache = {}
        return self._links_cache

    def _sync_links(self) -> None:
        from ...core import linked as LK
        done = LK.sync(self.canvas.doc, self._links_state())
        if done:
            news = {id(old): new for old, new in done}
            if any(id(s) in news for s in self.canvas.selection):
                self.canvas.selection = [news.get(id(s), s) for s in self.canvas.selection]
            self.canvas.invalidate()

    def link_copy(self, dx: float | None = None, dy: float | None = None) -> list:
        """Une copie liée de chaque objet sélectionné, dans le même calque. Rend les copies."""
        from ...core import linked as LK
        doc = self.canvas.doc
        sel = list(self.canvas.selection)
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez un ou plusieurs objets.'), 4000)
            return []
        self.push_undo(tr('Copie liée'))
        homes = doc.layers_of(sel)
        out = []
        for it, home in zip(sel, homes):
            c = LK.make(it, LK.OFFSET if dx is None else dx, -LK.OFFSET if dy is None else dy)
            doc.add(c, home)
            out.append(c)
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        return out

    def link_cut(self) -> int:
        """Les copies liées sélectionnées redeviennent indépendantes ; rend leur nombre."""
        from ...core import linked as LK
        kept = [it for it in self.canvas.selection if LK.is_copy(it)]
        if not kept:
            self.statusBar().showMessage(tr('Sélectionnez une copie liée.'), 4000)
            return 0
        self.push_undo(tr('Délier la copie'))
        for it in kept:
            LK.unlink(it)
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} copie(s) déliée(s).').format(len(kept)), 5000)
        return len(kept)

    def link_select_master(self):
        """Sélectionne l'original de la copie liée sélectionnée."""
        from ...core import linked as LK
        ids = {it.extra[LK.KEY]['master'] for it in self.canvas.selection if LK.is_copy(it)}
        found = [it for L in self.canvas.doc.layers for it in L.items if it.id in ids]
        if not found:
            self.statusBar().showMessage(tr('Sélectionnez une copie liée.'), 4000)
            return None
        self.canvas.select(found)
        return found

    def _on_doc_changed(self) -> None:
        if self._replaying:
            return
        self._sync_links()
        self._bat_doc_changed()
        self.work_activity()
        if getattr(self.canvas, 'cross_marks', None):
            self.canvas.cross_marks = []                  # repères d'intersections périmés
        palette = getattr(self, 'color_panel', None)
        if palette is not None:                          # une couleur du nuancier en attente : son outil au 1er tracé
            palette.doc_changed()
        if self.panel3d is not None:
            self.panel3d.stale = True
            if self.view_mode() == '3d':
                self._refresh3d.start()
        self.modified = True
        self._title()
        guard = getattr(self, 'fao_guard', None)
        if guard is not None:                            # une forme d'un parcours déplacée ou modifiée ?
            guard.changed()
        cam = getattr(self, 'cam_panel', None)
        if cam is not None and not getattr(cam, '_loading', False):   # ensembles liés : la place suit le dessin
            cam._sync_sets()
            from .. import skipped_pockets
            skipped_pockets.drawing_changed(cam)         # poches en surbrillance : éteintes si leurs formes bougent
        self.program_changed()                           # le programme montré « en direct » suit le dessin
        self.layers_panel.refresh()
        self._layer_status()
        self.say_unseen()
        dock = getattr(self, 'dock_assistant', None)     # les marqueurs de l'assistant (17/12) : un objet supprimé
        box = getattr(dock.widget() if dock is not None else None, 'markers', None)   # ou rendu : orphelin ou non
        if box is not None:
            box.doc_changed()
        if type(self.canvas.tool_obj).__name__ == 'NodeTool':
            self.canvas.tool_obj.shape()                 # les points choisis valent-ils encore pour ce tracé ?
            if self.dims.isVisible():
                self.dims.refresh()                      # F2 suit les points déplacés ou supprimés en Mode Point

    def _layer_status(self) -> None:
        doc = self.canvas.doc
        L = doc.active_layer
        name = next((t.name for t in doc.tools if t.index == L.tool), tr('Outil {0}').format(L.tool))
        self.lbl_layer.setText(tr('Calque : {0}  ·  {1}').format(L.name, name))
        palette = getattr(self, 'color_panel', None)
        if palette is not None:                          # le panneau Couleur, s'il est montré, suit le dessin
            palette.sync()
