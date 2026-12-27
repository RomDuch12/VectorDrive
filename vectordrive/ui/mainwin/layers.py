"""Fenêtre principale : plans de travail, règles, liste et onglets des calques.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `LayersMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget

from ...i18n import tr


class LayersMixin:
    """Méthodes de la fenêtre principale : plans de travail, règles, liste et onglets des calques."""

    # --- espaces de travail (dessin + logiciels encastrés) ------------------------
    def add_workspace(self, title: str, widget: QWidget, *, closable: bool = True) -> int:
        """Onglet d'espace de travail à côté du dessin (un logiciel externe
        encastré, un outil de plugin…). Le premier ajout fait apparaître la
        barre d'onglets ; le dessin reste le premier onglet. Rend l'indice."""
        from PySide6.QtWidgets import QTabWidget
        tabs = getattr(self, 'workspaces', None)
        if tabs is None:
            from PySide6.QtWidgets import QDockWidget
            docks = [d for d in self.findChildren(QDockWidget) if d.isVisible() and not d.isFloating()]
            widths = [d.width() for d in docks]
            drawing = self.takeCentralWidget()
            tabs = self.workspaces = QTabWidget()
            tabs.setDocumentMode(True)
            tabs.setTabsClosable(True)
            tabs.addTab(drawing, tr('Dessin'))
            tabs.tabBar().setTabButton(0, tabs.tabBar().ButtonPosition.RightSide, None)
            tabs.tabCloseRequested.connect(self.close_workspace)
            tabs.currentChanged.connect(lambda _i: self._bats_follow())      # le BAT reste avec le dessin (19/12)
            self.setCentralWidget(tabs)
            if docks:                                    # les panneaux gardent leur largeur
                self.resizeDocks(docks, widths, Qt.Orientation.Horizontal)
                QTimer.singleShot(0, lambda: self.resizeDocks(docks, widths, Qt.Orientation.Horizontal))
        i = tabs.addTab(widget, title)
        if not closable:
            tabs.tabBar().setTabButton(i, tabs.tabBar().ButtonPosition.RightSide, None)
        tabs.setCurrentIndex(i)
        return i

    def close_workspace(self, index: int) -> None:
        tabs = getattr(self, 'workspaces', None)
        if tabs is None or index <= 0:
            return
        w = tabs.widget(index)
        if hasattr(w, 'stop'):
            w.stop()
        tabs.removeTab(index)
        w.deleteLater()
        tabs.setCurrentIndex(0)

    def workspace(self, title: str):
        """Onglet d'espace de travail déjà ouvert, d'après son titre."""
        tabs = getattr(self, 'workspaces', None)
        if tabs is None:
            return None
        return next((tabs.widget(i) for i in range(1, tabs.count()) if tabs.tabText(i) == title), None)

    def _with_rulers(self, canvas) -> QWidget:
        from PySide6.QtWidgets import QGridLayout
        from ..rulers import SIZE, Ruler
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        from ..rulers import RulerCorner
        self.ruler_corner = RulerCorner(canvas)          # glisser : origine du dessin
        self.ruler_h = Ruler(canvas, 'h')
        self.ruler_v = Ruler(canvas, 'v')
        grid.addWidget(self.ruler_corner, 0, 0)
        grid.addWidget(self.ruler_h, 0, 1)
        grid.addWidget(self.ruler_v, 1, 0)
        grid.addWidget(canvas, 1, 1)
        for r in (self.ruler_h, self.ruler_v):
            canvas.viewChanged.connect(r.update)
            canvas.cursorMoved.connect(lambda _x, _y, r=r: r.update())
        canvas.guideDoubleClicked.connect(self.edit_guide)
        canvas.obliqueDoubleClicked.connect(lambda i: self.edit_oblique_guide(i))
        # onglets des calques (mode onglets) au-dessus des règles
        from PySide6.QtWidgets import QTabBar, QVBoxLayout
        outer = QWidget()
        col = QVBoxLayout(outer)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QToolButton
        self.layer_tabs = QTabBar()
        self.layer_tabs.setDocumentMode(True)
        self.layer_tabs.setExpanding(False)
        self.layer_tabs.setUsesScrollButtons(True)
        self.layer_tabs.currentChanged.connect(self._layer_tab_changed)
        # barre des onglets : onglets, « Voir tous », liste des calques
        self.layer_bar = QWidget()
        row = QHBoxLayout(self.layer_bar)
        row.setContentsMargins(0, 0, 4, 0)
        row.setSpacing(6)
        row.addWidget(self.layer_tabs, 1)
        self.layer_all = QCheckBox(tr('Voir tous'))
        self.layer_all.setToolTip(tr('Montrer aussi les autres calques (ceux cochés dans la liste) ; décoché : '
                                     'seul le calque de l\'onglet, qui est le calque actif'))
        self.layer_all.setChecked(self.settings.value('vue/calques_tous', False) in (True, 'true'))
        self.layer_all.toggled.connect(self._layer_show_all)
        row.addWidget(self.layer_all)
        self.layer_list_btn = QToolButton()
        self.layer_list_btn.setText(tr('Calques'))
        self.layer_list_btn.setToolTip(tr('Liste des calques : cocher ceux à voir, un clic sur un nom le rend actif'))
        self.layer_list_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.layer_list_btn.setMenu(self._layer_list_menu())
        row.addWidget(self.layer_list_btn)
        self.layer_tabs_close = QToolButton()
        self.layer_tabs_close.setText('×')
        self.layer_tabs_close.setAutoRaise(True)
        self.layer_tabs_close.setToolTip(tr('Fermer les onglets de calques : tous les calques cochés sont montrés '
                                            '(Vue › Affichage › Calques en onglets les rouvre)'))
        self.layer_tabs_close.clicked.connect(lambda: self.A['layer_tabs'].setChecked(False))
        row.addWidget(self.layer_tabs_close)
        self.layer_bar.setVisible(False)
        col.addWidget(self.layer_bar)
        col.addWidget(holder, 1)
        return outer

    def _layer_list_menu(self):
        """Menu de la liste des calques : case « Tous » (cocher, décocher),
        puis un calque par ligne (case : visible ; clic sur le nom : actif)."""
        from PySide6.QtWidgets import QCheckBox, QListWidget, QMenu, QVBoxLayout, QWidgetAction
        m = QMenu(self)
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        self.layer_check_all = QCheckBox(tr('Tous (cocher / décocher)'))
        self.layer_check_all.setTristate(True)
        self.layer_check_all.clicked.connect(lambda _=False: self._layer_list_all())
        lay.addWidget(self.layer_check_all)
        self.layer_list = QListWidget()
        self.layer_list.setMinimumWidth(220)
        self.layer_list.itemChanged.connect(self._layer_list_changed)
        self.layer_list.itemClicked.connect(self._layer_list_clicked)
        lay.addWidget(self.layer_list)
        wa = QWidgetAction(m)
        wa.setDefaultWidget(box)
        m.addAction(wa)
        m.aboutToShow.connect(self._fill_layer_list)
        return m

    def _fill_layer_list(self) -> None:
        from PySide6.QtWidgets import QListWidgetItem
        from ..layers import swatch
        doc = self.canvas.doc
        lst = self.layer_list
        lst.blockSignals(True)
        lst.clear()
        for L in doc.layers:
            it = QListWidgetItem(swatch(doc.tool_color(L.tool)), L.name)
            it.setData(Qt.ItemDataRole.UserRole, L.id)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if L.visible else Qt.CheckState.Unchecked)
            if L.id == doc.active_layer.id:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            lst.addItem(it)
        lst.setFixedHeight(min(360, 8 + 22 * max(1, len(doc.layers))))
        lst.blockSignals(False)
        self._sync_check_all()

    def _sync_check_all(self) -> None:
        doc = self.canvas.doc
        n = sum(1 for L in doc.layers if L.visible)
        st = Qt.CheckState.Checked if n == len(doc.layers) else (
            Qt.CheckState.Unchecked if n == 0 else Qt.CheckState.PartiallyChecked)
        self.layer_check_all.blockSignals(True)
        self.layer_check_all.setCheckState(st)
        self.layer_check_all.blockSignals(False)

    def set_all_layers_visible(self, on: bool) -> None:
        """Cocher ou décocher tous les calques (le calque actif reste visible)."""
        doc = self.canvas.doc
        for L in doc.layers:
            L.visible = bool(on) or L.id == doc.active_layer.id
        self._layers_visibility_changed()

    def _layer_list_all(self) -> None:
        doc = self.canvas.doc
        self.set_all_layers_visible(not all(L.visible for L in doc.layers))

    def _layer_list_changed(self, it) -> None:
        doc = self.canvas.doc
        L = next((x for x in doc.layers if x.id == it.data(Qt.ItemDataRole.UserRole)), None)
        if L is None:
            return
        L.visible = it.checkState() == Qt.CheckState.Checked or L.id == doc.active_layer.id
        from PySide6.QtCore import QTimer                  # liste refaite : pas pendant le signal de sa ligne
        QTimer.singleShot(0, self._layers_visibility_changed)

    def _layer_list_clicked(self, it) -> None:
        lid = it.data(Qt.ItemDataRole.UserRole)
        i = next((k for k in range(self.layer_tabs.count()) if self.layer_tabs.tabData(k) == lid), -1)
        if i >= 0:
            self.layer_tabs.setCurrentIndex(i)

    def free_items(self) -> list:
        """Les objets que prend une commande lancée sans sélection : ceux des calques montrés et non verrouillés, ni
        masqués ni verrouillés eux-mêmes (26/12 : casse, police, « en cercles »… changeaient aussi les autres, sans que
        rien ne se voie à l'écran)."""
        return [it for L in self.canvas.doc.layers if self.canvas.layer_shown(L) and not L.locked
                for it in L.items if it.visible and not it.locked]

    def say_unseen(self) -> None:
        """La commande qui vient de finir a posé des objets sur le calque actif alors qu'il est masqué ou verrouillé
        (dessiner, coller, une forme de la bibliothèque…) : la barre d'état le dit, une fois par pas de Défaire.
        Masqués, ils ne se voient pas et ne sont pas usinés : l'utilisateur recommençait, ou il manquait une gravure."""
        doc = self.canvas.doc
        L = doc.active_layer
        if self.canvas.layer_shown(L) and not L.locked:
            return
        mark = getattr(self, '_step_mark', None)
        if not self._undo or mark != (self._undo_pushes, id(self._undo[-1])):
            return                                       # Défaire, un autre dessin : pas le pas d'une commande
        was = next((x for x in self._undo[-1][0] if x.id == L.id), None)
        if was is None:                                  # calque que la commande a fait ainsi
            return
        old = {it.id for it in was.items}
        n = min(len(L.items) - len(was.items), sum(it.id not in old for it in L.items))
        if n <= 0 or getattr(self, '_unseen_said', None) == (mark, L.id, n):
            return
        self._unseen_said = (mark, L.id, n)
        text = (tr('{0} objet(s) posé(s) sur le calque actif « {1} », qui est masqué : ni montré(s), ni usiné(s) tant '
                   'que ce calque reste masqué') if not self.canvas.layer_shown(L) else
                tr('{0} objet(s) posé(s) sur le calque actif « {1} », qui est verrouillé : à déverrouiller pour les '
                   'reprendre')).format(n, L.name)
        waiting = getattr(self, '_unseen', None)
        self._unseen = (text, self.statusBar().currentMessage() if waiting is None else waiting[1])
        if waiting is None:
            QTimer.singleShot(0, self, self._tell_unseen)          # après le message de la commande, qui reste

    def _tell_unseen(self) -> None:
        (text, before), self._unseen = self._unseen, None
        now = self.statusBar().currentMessage()
        self.statusBar().showMessage(now + ' — ' + text if now and now != before else text, 12000)

    def drop_hidden_selection(self) -> None:
        """Un calque vient d'être masqué : ses objets quittent la sélection (24/12). Choisis sans qu'on les voie, ils
        étaient effacés par Suppr, déplacés aux flèches, envoyés dans un autre calque. (« Inverser la visibilité »,
        verrouiller et les onglets de calques le faisaient déjà.)"""
        from ..canvas import _leaves
        sel = self.canvas.selection
        if not sel:
            return
        off = [it for L in self.canvas.doc.layers if not L.visible for it in L.items]
        gone = {id(x) for x in off} | {id(x) for x in _leaves(off)}
        keep = [it for it in sel if id(it) not in gone]
        if len(keep) != len(sel):
            self.canvas.select(keep)

    def _layers_visibility_changed(self) -> None:
        self.drop_hidden_selection()
        if hasattr(self, 'layer_list') and self.layer_list.isVisible():
            self._fill_layer_list()
        elif hasattr(self, 'layer_check_all'):
            self._sync_check_all()
        self.canvas.invalidate()
        self.layers_panel.refresh()
        if getattr(self, 'panel3d', None) is not None:
            self.panel3d.layers_changed()                  # liste Éléments de la vue 3D, relief tiré du dessin

    def _layer_show_all(self, on: bool) -> None:
        self.settings.setValue('vue/calques_tous', bool(on))
        self._refresh_layer_tabs()

    # --- calques en onglets --------------------------------------------------
    def _toggle_layer_tabs(self, on: bool) -> None:
        self.layer_bar.setVisible(on)
        self.settings.setValue('vue/onglets_calques', on)
        if on:
            self._refresh_layer_tabs()
        else:
            self.canvas.set_solo(None)
        self._layers_follow_tabs()

    #: réglage : le panneau Calques a été masqué par les onglets de calques (rendu quand ils se ferment)
    LAYERS_HIDDEN_KEY = 'vue/calques_masques_par_onglets'

    def _layers_follow_tabs(self) -> None:
        """Calques en onglets (demande du 19/11) : le panneau Calques de la colonne est masqué, les onglets et leur
        liste « Calques » le remplacent ; les onglets fermés, il revient s'ils l'avaient masqué (aussi d'une session à
        l'autre). Montré à la main, onglets ouverts, il reste montré jusqu'à la prochaine ouverture des onglets."""
        from PySide6.QtWidgets import QDockWidget
        dock = self.findChild(QDockWidget, 'layers')
        if dock is None or 'layer_tabs' not in getattr(self, 'A', {}):
            return
        hidden = self.settings.value(self.LAYERS_HIDDEN_KEY, False) in (True, 'true')
        if self.A['layer_tabs'].isChecked():
            if not dock.isHidden() and not getattr(self, '_layers_tabs_shown', False):
                dock.setVisible(False)
                self.settings.setValue(self.LAYERS_HIDDEN_KEY, True)
            self._layers_tabs_shown = True
        else:
            self._layers_tabs_shown = False
            if hidden:
                self.settings.remove(self.LAYERS_HIDDEN_KEY)
                cols = getattr(self, 'columns', None)
                side = cols.side(dock) if cols is not None else None
                if dock.isHidden() and (side is None or cols.shown(side)):     # pas dans une colonne masquée
                    dock.setVisible(True)
                    dock.raise_()

    def _refresh_layer_tabs(self) -> None:
        """Un onglet par calque (couleur de son outil) : l'onglet regardé est
        le calque actif, et le seul visible — sauf « Voir tous », qui montre
        aussi les calques cochés dans la liste."""
        if 'layer_tabs' not in getattr(self, 'A', {}) or not self.A['layer_tabs'].isChecked():
            return
        from ..layers import swatch
        doc = self.canvas.doc
        if not doc.active_layer.visible:
            doc.active_layer.visible = True
        solo = None if self.layer_all.isChecked() else doc.active_layer.id
        bar = self.layer_tabs
        bar.blockSignals(True)
        sig = [(L.id, L.name, doc.tool_color(L.tool), L.visible) for L in doc.layers]
        if sig != getattr(self, '_layer_tabs_sig', None):    # onglets refaits seulement si les calques changent
            self._layer_tabs_sig = sig
            while bar.count():
                bar.removeTab(0)
            for L in doc.layers:
                i = bar.addTab(swatch(doc.tool_color(L.tool)), L.name)
                bar.setTabData(i, L.id)
                if not L.visible:
                    bar.setTabToolTip(i, tr('Calque masqué : le choisir le rend visible (et actif)'))
        bar.setCurrentIndex(next((i for i in range(bar.count()) if bar.tabData(i) == doc.active_layer.id), 0))
        bar.setMinimumHeight(bar.sizeHint().height())     # dans sa rangée, la barre n'aurait aucune hauteur
        bar.blockSignals(False)
        self.canvas.set_solo(solo)
        if hasattr(self, 'layer_check_all'):
            self._sync_check_all()

    def _layer_tab_changed(self, i: int) -> None:
        if i < 0:
            return
        lid = self.layer_tabs.tabData(i)
        doc = self.canvas.doc
        L = next((x for x in doc.layers if x.id == lid), None)
        if L is None:
            return
        if not L.visible:
            L.visible = True
        doc.active = L.id                              # les nouveaux objets vont dans ce calque
        self.canvas.set_solo(None if self.layer_all.isChecked() else lid)
        self.layers_panel.refresh()

    def _cycle_layer_tab(self, d: int) -> None:
        """Ctrl+Tab : l'onglet de calque suivant ; onglets fermés, le calque suivant devient actif, sans rouvrir la
        barre des onglets (on la ferme par son ×, ou Vue › Affichage)."""
        if not self.A['layer_tabs'].isChecked():
            doc = self.canvas.doc
            n = len(doc.layers)
            i = next((k for k, L in enumerate(doc.layers) if L is doc.active_layer), 0)
            # le suivant parmi les calques montrés et non verrouillés : on ne dessine pas dans un calque invisible
            nxt = next((doc.layers[(i + d * k) % n] for k in range(1, n)
                        if doc.layers[(i + d * k) % n].visible and not doc.layers[(i + d * k) % n].locked), None)
            if nxt is not None:
                doc.active = nxt.id
                self.layers_panel.refresh()
                self.statusBar().showMessage(tr('Calque actif : {0}').format(nxt.name), 4000)
            return
        n = self.layer_tabs.count()
        if n:
            self.layer_tabs.setCurrentIndex((self.layer_tabs.currentIndex() + d) % n)
            self._layer_tab_changed(self.layer_tabs.currentIndex())       # un seul calque : actif quand même
