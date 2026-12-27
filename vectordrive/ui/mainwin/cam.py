"""Fenêtre principale : FAO : fenêtre Programme, machines, panneaux des plugins, programmes CN, reprise, feuille de
réglage.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `CamMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QFileDialog

from ...core.document import Group, Layer, Shape
from ..canvas import _leaves
from ...i18n import tr


class CamMixin:
    """Méthodes de la fenêtre principale : FAO : fenêtre Programme, machines, panneaux des plugins, programmes CN,
    reprise, feuille de réglage."""

    def show_program(self, refresh: bool = True, origin=None, side: str | None = None) -> None:
        """Le programme machine dans sa fenêtre (`ui.program_window`) : montrée, devant, à jour. Cachée, elle paraît
        sans déplacer aucun autre panneau (demande du 07/12) : dans sa dernière colonne, sauf si c'est celle du panneau
        d'où on la demande (`origin` : un widget de ce panneau, le bouton « Programme » du panneau FAO), sinon en face de
        ce panneau, en onglet (`Columns.program_column`, `place_program`) ; `side` : dans cette colonne (l'œil d'une
        colonne). Déjà montrée : devant, sans déplacement. Détachée par l'utilisateur, la première fois sans place à
        elle (pas remise par la session, ou hors de l'écran) : posée sur la moitié droite du dessin. `refresh` faux :
        pas réécrit d'office (la fenêtre montrée suit « en direct », avec ses garde-fous)."""
        d = self.dock_program
        first, self._program_shown = not getattr(self, '_program_shown', False), True
        cols = getattr(self, 'columns', None)
        if cols is not None and (d.isFloating() or d.isHidden()):
            cols.place_program(origin=origin, side=side)   # sa colonne, en onglet ; rien d'autre ne bouge (07/12)
        d.setVisible(True)
        scr = self.screen().availableGeometry() if self.screen() is not None else None
        kept = getattr(self, '_panels_restored', False) and scr is not None and scr.contains(d.frameGeometry())
        if first and d.isFloating() and not kept:
            st = self.stage
            tl = st.mapToGlobal(st.rect().topLeft())
            w = max(420, min(760, st.width() // 2))
            d.setGeometry(tl.x() + st.width() - w, tl.y(), w, max(360, st.height()))
        d.raise_()
        self.program_panel.place_viewer()                # des parties montrées : le texte dans sa colonne
        self.program_panel.text_follow()
        if refresh:
            self.program_panel.refresh()

    def program_centered(self) -> bool:
        """Le programme machine est-il au centre, à la place du dessin ? Jamais depuis le 06/12 (▣ retiré) : gardé
        pour les plugins qui le demandent encore."""
        return False

    def program_center(self, on: bool | None = None) -> bool:
        """Le programme machine au centre, à la place du dessin (▣, demande du 15/11, 20 h 55) : retiré — demande du
        06/12 (« une ancienne instruction à oublier que j'avais donné qui était de l'afficher à la place du canva ») :
        le dessin reste au centre, les panneaux dans leurs colonnes. Demandé encore (le bouton SimPL d'un plugin ; `on`
        vrai ou None) : la fenêtre Programme montrée dans sa colonne, comme par « Programme machine »
        (`show_program`) ; `on` faux : rien. Rend toujours faux (jamais au centre)."""
        if on is None or on:
            self.show_program()
        return False

    def show_program_part(self, key: str) -> bool:
        """La partie `key` de l'onglet Programme (apportée par un plugin, `add_panel(host='programme')`) : montrée et
        dépliée, la fenêtre Programme montrée et devant — demandée, elle se montre même si sa machine n'est pas celle
        du dessin (elle se recache quand la machine change). Rend faux si aucune partie n'a cette clé."""
        prog = getattr(self, 'program_panel', None)
        if prog is None or key not in getattr(prog, 'hosted', {}):
            return False
        prog.show_section(key, True)
        prog.fold_section(key, False)
        self.show_program(refresh=False)              # (pas tout le programme réécrit à chaque clic)
        return True

    def _program_text_shown(self) -> None:
        """La colonne du texte montrée d'ailleurs (disposition remise, onglet FAO) sans le texte : elle le prend si des
        parties sont montrées, sinon elle se recache — jamais une colonne vide."""
        d, p = getattr(self, 'dock_program_text', None), getattr(self, 'program_panel', None)
        if d is None or p is None or d.isHidden() or d.widget() is p.viewer:
            return
        if p.place_viewer() != 'colonne':
            d.hide()

    def _program_window_shown(self) -> None:
        """La fenêtre Programme montrée ou fermée : la colonne du texte suit — seulement quand elle a vraiment changé
        (Qt dit aussi « montrée » pour un onglet remis devant, une fenêtre restaurée : la colonne cachée le reste)."""
        p, dp = getattr(self, 'program_panel', None), getattr(self, 'dock_program', None)
        if p is None or dp is None or dp.isHidden() == getattr(self, '_program_was_hidden', None):
            return
        self._program_was_hidden = dp.isHidden()
        if not getattr(self, '_program_moving', False):
            p.text_follow()

    def program_changed(self) -> None:
        """Le panneau FAO ou le dessin a changé : la fenêtre du programme suit, si elle est montrée et « en direct »."""
        p = getattr(self, 'program_panel', None)
        if p is not None:
            p.notify()
        v3 = getattr(getattr(self, 'panel3d', None), 'view', None)
        if v3 is not None and getattr(v3, 'show_origin', False):
            v3.update()                                  # zéro du programme changé : le repère de l'origine suit

    def cam_full_height(self) -> None:
        """Panneau des opérations FAO sur toute la hauteur de la fenêtre : le
        panneau Dimensions, s'il est au-dessus de lui, passe en onglet à côté."""
        d = getattr(self, 'dock_paths', None)
        cols = getattr(self, 'columns', None)
        g = cols.group_of(d) if cols is not None and d is not None else None
        if g is not None:                                # dans un onglet groupe (03/12) : le groupe montré et devant
            if not d.isHidden():
                cols.group_follow(g, front=True)
            return
        if d is None or d.isFloating() or not d.isVisible():
            return
        self.dock_full_height(d)

    def dock_full_height(self, d) -> None:
        """Un panneau ancré mis devant, sur toute la hauteur de sa colonne : le panneau Dimensions, s'il est
        au-dessus de lui, passe en onglet à côté (un grand panneau sous Dimensions dépasserait l'écran). Le panneau
        prend d'abord son onglet dans le groupe de sa colonne, s'il était seul (demande du 25/11) ; Dimensions rangé à
        part par l'utilisateur (sorti des onglets, au-dessus ou au-dessous d'un autre) est laissé, Dimensions déjà en
        onglets aussi : le panneau rangé au-dessous d'un autre ne l'emmène pas hors de son groupe (demande du 27/11).
        Le panneau lui-même dans une pile (« Au-dessus de / Au-dessous de », revenu près de son repère) : Dimensions
        laissé aussi — sinon un second groupe d'onglets au-dessus du premier (28/11)."""
        if d is None or d.isFloating() or d.isHidden():
            return
        from PySide6.QtWidgets import QDockWidget
        dims = self.findChild(QDockWidget, 'dims')
        cols = getattr(self, 'columns', None)
        g = cols.group_of(d) if cols is not None else None
        if g is not None:                                # dans un onglet groupe (03/12) : le groupe montré et devant,
            cols.group_follow(g, front=True)             # rien n'en sort (relecture du round 1277)
            return
        if cols is not None:
            cols._join_group(d)                          # pas un bloc à part avec Dimensions : son onglet
            if dims is not None and cols.group_of(dims) is not None:
                dims = None                              # Dimensions dans un onglet groupe : il y reste
        if dims is not None and dims is not d and not dims.isHidden() and not dims.isFloating() \
                and self.dockWidgetArea(dims) != Qt.DockWidgetArea.NoDockWidgetArea \
                and self.dockWidgetArea(dims) == self.dockWidgetArea(d) and dims not in self.tabifiedDockWidgets(d) \
                and not self.tabifiedDockWidgets(dims) \
                and not (cols is not None and 'dims' in (cols.split_names() | cols.chosen())) \
                and not (cols is not None and d.objectName() in cols.split_names() and cols._alone_block(d)):
            self.tabifyDockWidget(d, dims)               # (ni Dimensions rangé à part, ni le panneau dans une pile)
        d.raise_()

    def dock_as_window(self, dock, key: str = ''):
        """Un panneau ancrable (celui d'un plugin, par exemple) qui peut aller dans sa propre fenêtre — réduire,
        agrandir, fermer, plein écran — et en revenir : rend son `DockAsWindow` (`ui.panel_window`), le même à
        chaque appel. `key` : réglage sous lequel sa place et son plein écran sont retenus (d'office
        « panneaux/<nom du panneau> »)."""
        from ..panel_window import DockAsWindow
        host = getattr(dock, '_as_window', None)
        if host is None:
            host = dock._as_window = DockAsWindow(dock, self, self.settings,
                                                  key or f'panneaux/{dock.objectName() or "panneau"}')
        return host

    def toggle_paths_window(self, floating: bool | None = None) -> bool:
        """Liste des opérations et parcours : dans le panneau de droite, ou
        en fenêtre détachée (au choix, retenu) ; rend l'état obtenu."""
        d = self.dock_paths
        floating = not d.isFloating() if floating is None else bool(floating)
        d.setVisible(True)
        d.setFloating(floating)
        if floating:
            scr = self.screen().availableGeometry() if self.screen() is not None else None
            w, h = 460, 760
            if scr is not None:
                h = min(h, scr.height() - 80)
                d.setGeometry(scr.right() - w - 30, scr.top() + 60, w, h)
            else:
                d.resize(w, h)
        else:
            d.raise_()
        self.settings.setValue('fao/liste_detachee', floating)
        return floating

    def _cam_new(self, key: str):
        """Nouveau parcours depuis la palette FAO (ou son raccourci)."""
        if not self.dock_cam.isVisible():
            self.A['cam_panel'].setChecked(True)
        return self.cam_panel.new_operation(key)

    def _machine_tip(self, m) -> str:
        kind = tr('Laser') if m.kind == 'laser' else tr('Fraiseuse')
        tip = f'{kind} : {tr(m.label)}'
        if m.tip:
            tip += '\n' + tr(m.tip)
        if m.plugin:
            tip += '\n' + tr('Machine déclarée par le plugin « {0} »').format(m.plugin)
        return tip

    def _te_machines(self, page) -> None:
        """Disposition TypeEdit 13 : l'onglet FAO de TypeEdit reçoit le groupe « Machine » (fraiseuses et lasers :
        il n'y a là qu'un onglet FAO) et les commandes que les plugins réservent à une machine, dans leurs groupes."""
        from ...plugins import REGISTRY
        self._machine_group(page, None, at_start=True)
        groups: dict = {}
        fao = (tr('FAO'), tr('FAO 2D'), tr('FAO 3D'), tr('FAO laser'))
        for spec in REGISTRY.actions:
            if not spec.posts or spec.key not in self.A or tr(spec.tab) not in fao:
                continue
            title = tr(spec.group or spec.plugin or 'Plugin')
            if title not in groups:
                groups[title] = page.group(title)
            groups[title].add(self.A[spec.key], big=spec.big)

    def _machine_group(self, page, kind: str | None, *, at_start: bool = False) -> None:
        """Le groupe « Machine » d'un ruban FAO : un bouton par machine de ce genre (déclarées par les plugins) ;
        celui de la machine du dessin est enfoncé. Sans machine déclarée : pas de groupe. Les boutons portent le nom de
        la machine, en texte seul : un petit bouton du ruban se réduit à son icône quand la place manque, et toutes
        les machines auraient la même."""
        from PySide6.QtWidgets import QSizePolicy, QToolButton
        from ...cam import machines as MC
        ms = MC.all_machines(kind)                       # None : toutes, fraiseuses puis lasers
        if not ms:
            return
        if kind is None:
            ms = sorted(ms, key=lambda m: m.kind == 'laser')
        g = page.group(tr('Machine'), at_start=at_start)
        for m in ms:
            b = QToolButton()
            b.setDefaultAction(self.A[f'machine_{m.key}'])
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            b.setAutoRaise(True)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setProperty('ribbon_machine', m.key)
            g.add_widget(b)                              # empilés par trois, jamais réduits à l'icône

    def _sync_machine_buttons(self, key: str | None = None) -> None:
        """Le bouton de la machine du dessin enfoncé, les autres relevés."""
        from ...cam import machines as MC
        if key is None:
            key = getattr(self, '_machine_key', '') or ''
        for m in MC.all_machines():
            act = self.A.get(f'machine_{m.key}')
            if act is not None and act.isChecked() != (m.key == key):
                act.blockSignals(True)
                act.setChecked(m.key == key)
                act.blockSignals(False)

    def set_machine(self, key: str) -> bool:
        """La machine choisie dans un ruban FAO : son meilleur post-processeur devient celui du dessin. Rend False si
        elle n'en a pas encore (machine à configurer) : le dessin garde le sien."""
        from ...cam import machines as MC
        from ...cam import post
        m = MC.by_key(key)
        cp = self.cam_panel
        best = MC.resolve(m, post.posts(cp.machines_dir())) if m is not None else ''
        if not best:
            self._sync_machine_buttons()
            self.statusBar().showMessage(tr('{0} : pas encore de post-processeur pour cette machine').format(
                tr(m.label) if m is not None else key), 8000)
            return False
        cp.set_post(best)
        cp.refresh()
        self._sync_machine_buttons()
        self.statusBar().showMessage(tr('Machine : {0}').format(tr(m.label)), 4000)
        return True

    def machine_changed(self, key: str) -> str:
        """Machine du dessin (clé de post-processeur) : actions et panneaux
        des plugins montrés pour elle seule, son bouton enfoncé dans le ruban FAO, la palette réduite à son genre
        (fraiseuse ou laser), plugins prévenus quand elle
        change. Rend la machine (famille de la clé)."""
        from ...cam import machines as MC
        from ...cam import post
        from ...plugins import REGISTRY
        fam = post.family(key or '')
        if getattr(self, '_agent_away', 0):
            return fam
        m = MC.of_post(key or '')
        mkey = m.key if m is not None else ''
        self._sync_machine_buttons(mkey)
        if fam == getattr(self, '_machine', None) and mkey == getattr(self, '_machine_key', None):
            return fam
        self._machine, self._machine_key = fam, mkey

        def shown(posts) -> bool:
            return fam in posts or key in posts or (bool(mkey) and mkey in posts)
        for spec in REGISTRY.actions:
            if spec.posts and spec.key in self.A:
                self.A[spec.key].setVisible(shown(spec.posts))
        for spec in REGISTRY.panels:
            hosted = getattr(getattr(self, 'program_panel', None), 'hosted', {})
            if getattr(spec, 'host', '') == 'programme' and spec.posts and spec.key in hosted:
                self.program_panel.show_section(spec.key, shown(spec.posts))    # une partie de l'onglet Programme
                continue
            dock = self.plugin_docks.get(spec.key) if hasattr(self, 'plugin_docks') else None
            if dock is not None and spec.posts:
                on = shown(spec.posts)
                was = not dock.isHidden()
                self._plugin_docks_on = {**getattr(self, '_plugin_docks_on', {}), spec.key: on}
                dock.setVisible(on)
                if on and not was:
                    self.dock_full_height(dock)           # le panneau de la machine choisie : devant, sur la colonne
        kind = m.kind if m is not None else ''
        if kind != getattr(self, '_machine_kind', ''):   # fraiseuse ↔ laser : la palette ne montre que ses parcours
            self._machine_kind = kind
            palette = getattr(self, 'cam_palette', None)
            if palette is not None:
                palette.refresh()
        for fn in REGISTRY.post_hooks:
            try:
                fn(self, fam)
            except Exception as ex:                       # un plugin ne casse jamais la fenêtre
                self.statusBar().showMessage(tr('Plugin : {0}').format(ex), 10000)
        return fam

    def _plugin_docks(self) -> None:
        """Panneaux ancrés des plugins (cachés tant que la machine ne leur va pas)."""
        from ...plugins import REGISTRY
        self.plugin_docks = {}
        for spec in REGISTRY.panels:
            try:
                w = spec.factory(self)
            except Exception as ex:                       # un plugin ne casse jamais la fenêtre
                self.statusBar().showMessage(tr('Plugin : {0}').format(ex), 10000)
                continue
            if getattr(spec, 'host', '') == 'programme' and getattr(self, 'program_panel', None) is not None:
                self.program_panel.host_panel(spec.key, tr(spec.title), w, shown=not spec.posts)
                continue                                 # une partie de l'onglet Programme, pas un panneau à part
            d = QDockWidget(tr(spec.title), self)
            d.setObjectName(f'plugin_{spec.key}')
            if getattr(spec, 'short', ''):               # son libellé court, pour son onglet (`columns.short_title`)
                d.setProperty('vd_court', tr(spec.short))
            d.setWidget(w)
            area = Qt.DockWidgetArea.LeftDockWidgetArea if spec.area == 'gauche' else Qt.DockWidgetArea.RightDockWidgetArea
            self.addDockWidget(area, d)
            layers = self.findChild(QDockWidget, 'layers')
            if area == Qt.DockWidgetArea.RightDockWidgetArea and layers is not None:
                self.tabifyDockWidget(layers, d)          # en onglet à côté des Calques : empilé, il ferait une
                layers.raise_()                           # colonne plus haute que l'écran
            if spec.posts:
                d.setVisible(False)
            self.plugin_docks[spec.key] = d

    def _plugin_ribbon(self, r) -> None:
        """Actions des plugins dans le ruban : onglet existant (ou nouveau), un groupe par nom."""
        from ...plugins import REGISTRY
        from ..ribbon import RibbonGroup
        groups = {}
        for spec in REGISTRY.actions:
            if spec.key not in self.A:
                continue
            ref = self.A.get(spec.after) if getattr(spec, 'after', '') else None
            if ref is not None and any(g.insert_after(ref, self.A[spec.key], big=spec.big) is not None
                                       for g in r.findChildren(RibbonGroup)):
                continue                                 # à côté du bouton demandé
            if not spec.tab:
                continue
            title = tr(spec.tab)
            if title == tr('FAO') and not any(r.tabText(i) == title for i in range(r.count())):
                title = tr('FAO 2D')                     # l'onglet FAO d'avant
            page = next((r.widget(i).widget() for i in range(r.count()) if r.tabText(i) == title), None) \
                or r.add_tab(title)
            if not page.property('vd_tab_name'):         # un onglet à lui : nommé par le plugin (round 1164)
                page.setProperty('vd_tab_name', 'plugin.' + str(spec.tab))
            key = (title, tr(spec.group or spec.plugin or 'Plugin'))
            if key not in groups:
                groups[key] = page.group(key[1])
            groups[key].add(self.A[spec.key], big=spec.big)

    def _cam_document_changed(self) -> None:
        """Nouveau document : réglage FAO relu, parcours effacés ; parcours
        TypeEdit à côté d'un VND signalés."""
        self.cam_panel.toolpaths = []                    # (ceux de l'autre document : rien à y placer)
        self.cam_panel.refresh()
        self.cam_panel.display([])
        src = self.canvas.doc.source_path
        if src and src.lower().endswith('.vnd'):
            from ...cam import typeedit
            n = len(typeedit.companions(src))
            if n:
                self.statusBar().showMessage(
                    tr('{0} parcours TypeEdit à côté de ce VND : FAO > Parcours TypeEdit pour les voir').format(n),
                    10000)

    def open_nc_program(self, path: str | None = None, add: bool = True):
        """Programme (ISO, Heidenhain, SimPL… des plugins) lu et ajouté aux parcours affichés, dans le calque
        Trajectoires : un parcours par outil, le calque déplié (chaque parcours a son formulaire) ; rend le parcours
        du programme. `add` faux : seulement lu (le visualiseur l'affiche seul)."""
        import os
        from ...cam import ncread
        if path is None:
            from ...plugins import REGISTRY
            extra = ''.join(f'{tr(label)} ({" ".join("*" + e for e in exts)});;'
                            for label, exts, _r, _s in REGISTRY.nc_readers if exts)
            path, _ = QFileDialog.getOpenFileName(self, tr('Lire un programme ISO'), self._last_dir('iso'),
                                                  tr('Programmes ISO (*.nc *.iso *.tap *.ngc *.gcode *.cnc *.txt);;')
                                                  + tr('Heidenhain (*.h);;') + extra + tr('Tous les fichiers (*)'))
            if not path:
                return None
            self._remember_dir('iso', path)
        def read_program():
            with open(path, encoding='utf-8', errors='replace') as f:
                return ncread.read(f.read(), os.path.basename(path), path=path)
        from ..progress import Cancelled, run
        try:                                             # gros programme : lu dans le fil de calcul
            tp = run(self, tr('Lecture de {0}').format(os.path.basename(path)), read_program)
        except Cancelled:
            return None
        except OSError as ex:
            self.statusBar().showMessage(tr('Programme illisible : {0}').format(ex), 8000)
            return None
        panel = self.cam_panel
        if add:                                          # un parcours par outil, chacun sa ligne sous Trajectoires
            parts = list(getattr(tp, 'parts', None) or [])
            for p in parts:
                for k in ('stock', 'machine_seconds'):
                    if getattr(tp, k, None) and not getattr(p, k, None):
                        setattr(p, k, getattr(tp, k))
            panel.display(list(getattr(panel, 'toolpaths', []) or []) + (parts or [tp]))
            lp = getattr(self, 'layers_panel', None)
            if lp is not None and hasattr(lp, 'show_paths'):
                lp.show_paths()
            panel.offer_unknown_tools(parts or [tp])     # outils inconnus : à créer ou à pointer vers un outil existant
        feed, rapid = tp.lengths()
        msg = tr('{0} : {1} mouvement(s), {2} mm en avance, {3} mm en rapide').format(
            os.path.basename(path), len(tp.moves), f'{feed:.1f}', f'{rapid:.1f}')
        if tp.warnings:
            msg += ' — ' + '; '.join(tp.warnings)
        self.statusBar().showMessage(msg, 12000)
        return tp

    def view_nc_program(self, path: str | None = None):
        """Visualiseur : le programme lu, montré seul en 3D (filaire), cadré."""
        panel = self.cam_panel
        before = list(getattr(panel, 'toolpaths', []) or [])
        tp = self.open_nc_program(path, add=False)       # lu une fois, affiché une fois
        if tp is None:
            return None
        parts = list(getattr(tp, 'parts', None) or [])
        for p in parts:                                  # brut et durée machine du programme : sur chaque parcours
            for k in ('stock', 'machine_seconds'):
                if getattr(tp, k, None) and not getattr(p, k, None):
                    setattr(p, k, getattr(tp, k))
        self._ensure_panel3d()
        p3 = getattr(self, 'panel3d', None)
        if p3 is not None:
            p3.stale = False                             # pas de calcul pendant l'affichage : un seul, plus bas
        panel.display(parts or [tp])                     # seul (un parcours par outil) : sans ceux du dessin
        self._nc_hidden = before
        if p3 is not None:
            p3.stale = False                             # l'affichage l'a marquée : le calcul vient plus bas
        self.set_view_mode('3d')
        if p3 is not None:
            p3.stale = True
            if hasattr(p3, 'set_source'):
                p3.set_source('parcours')                # les trajectoires du programme, pas le dessin (calcul)
            elif hasattr(p3, 'refresh'):
                p3.refresh()
            view = getattr(p3, 'view', None)
            if view is not None:
                view.set_display('filaire')
                view.fit()
        return tp

    def rest_dialog(self, exec_dialog: bool = True):
        """La fenêtre de l'aperçu du reste de matière, pour les formes fermées choisies. Rend la fenêtre (None : rien de choisi)."""
        from ...cam import model as M
        from ...core.progress import Cancelled
        from ..rest_preview_dialog import RestPreviewDialog
        try:
            reg = self._region_followed(list(self.canvas.selection), tr('Aperçu du reste de matière'))
        except Cancelled:
            return None
        if reg is None:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées.'), 5000)
            return None
        panel = getattr(self, 'cam_panel', None)
        setup = panel.setup() if panel is not None and hasattr(panel, 'setup') else M.setup_of(self.canvas.doc)
        tools = list(setup.tools) or [M.CamTool(name='Fraise Ø2', kind='droite', diameter=2.0)]
        dlg = RestPreviewDialog(self, reg, tools, source=getattr(self.canvas.doc, 'source_path', None) or '', on_lay=self._lay_rest)
        if exec_dialog:
            dlg.exec()
        return dlg

    def rest_preview(self, tool=None, depth: float | None = None, stock: float = 0.0):
        """Aperçu du reste de matière (TypeEdit) pour les formes fermées
        choisies : la fenêtre, ou sans elle pour l'outil `tool` ; les zones
        sont posées, pleines, sur le calque « Reste de matière ». Rend le
        groupe posé (None : rien à laisser, ou abandon)."""
        from ...cam import strategies as S
        if tool is None:
            dlg = self.rest_dialog()
            return dlg.laid if dlg is not None else None
        reg = self._typeart_region(list(self.canvas.selection))
        if reg is None:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées.'), 5000)
            return None
        rest, r = S.rest_zones(reg, tool, float(depth or 0.0), stock)
        if rest.is_empty or rest.area < 1e-6:
            self.statusBar().showMessage(tr('L\'outil {0} vide tout : aucun reste de matière.').format(tool.name),
                                         6000)
            return None
        return self._lay_rest(tool, rest, r)

    def _lay_rest(self, tool, rest, r: float):
        """Pose les zones `rest`, pleines, sur le calque « Reste de matière ». Rend le groupe posé."""
        from ...core.geom import Path
        from ...core.pathops import _from_shapely
        doc = self.canvas.doc
        L = next((x for x in doc.layers if x.extra.get('rest_preview')), None)
        self.push_undo(tr('Reste de matière'))
        if L is None:
            L = Layer(name=tr('Reste de matière'))
            L.extra['rest_preview'] = True
            doc.layers.append(L)
        path = _from_shapely(rest)
        g = Group(children=[Shape(path=Path([c]), filled=True, tool=self.canvas.current_tool_index)
                            for c in path.contours], name=tr('Reste de matière — {0}').format(tool.name),
                  tool=self.canvas.current_tool_index)
        L.items.append(g)
        self.canvas.invalidate()
        self.layers_panel.refresh()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('Reste de matière : {0} mm² que l\'outil (rayon {1} mm) ne vide pas').format(
            f'{rest.area:.2f}', f'{r:.3f}'), 8000)
        return g

    def setup_sheet(self, path: str | None = None, open_it: bool = True) -> str | None:
        """Fiche de réglage (cam.setupsheet) : HTML écrit à côté du dessin (ou
        au chemin choisi), ouvert dans le navigateur. Rend le chemin."""
        import os
        from ...cam import setupsheet as SS, timing as TM
        if not self.dock_cam.isVisible():
            self.A['cam_panel'].setChecked(True)
        panel = self.cam_panel
        tps = panel.current_paths(dates=False)
        if not tps:
            self.statusBar().showMessage(tr('Aucun parcours : rien à mettre sur la fiche.'), 5000)
            return None
        setup = panel.setup()
        timing = TM.estimate(tps, setup, TM.spec_from_settings(self.settings))
        src = getattr(self.canvas.doc, 'source_path', None) or ''
        title = os.path.splitext(os.path.basename(src))[0] if src else tr('Sans titre')
        if path is None:
            start = (os.path.splitext(src)[0] + ' - fiche.html') if src else self._last_dir('fiche')
            path, _ = QFileDialog.getSaveFileName(self, tr('Fiche de réglage'), start, tr('Page web (*.html)'))
            if not path:
                return None
        from ...io.registry import write_whole_text
        write_whole_text(path, SS.build(self.canvas.doc, setup, tps, timing, title))
        if open_it:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.statusBar().showMessage(tr('Fiche de réglage : {0}').format(path), 6000)
        return path

    def cam_to_drawing(self) -> list:
        """Parcours en dessin : les trajectoires cochées (calculées au besoin)
        en traits ouverts, une forme par parcours, dans le calque « Parcours »."""
        from ...cam import strategies
        from ...core.document import Layer
        from ...core.geom import Path as _P, polyline
        if not self.dock_cam.isVisible():
            self.A['cam_panel'].setChecked(True)
        panel = self.cam_panel
        tps = panel.current_paths(dates=False)           # ceux du programme : recalculés si le dessin a changé
        if not tps:
            self.statusBar().showMessage(tr('Aucun parcours à reprendre.'), 5000)
            return []
        shapes = []
        for tp in tps:
            seen, cs = set(), []
            for c in tp.drawing():                       # passes de Z au même tracé : une seule fois
                key = tuple((round(x, 4), round(y, 4)) for x, y in c)
                if key not in seen:
                    seen.add(key)
                    cs.append(polyline(c))
            if cs:
                sh = Shape(path=_P(cs), tool=self.canvas.current_tool_index)
                sh.name = getattr(tp, 'name', '') or tr('Parcours')
                sh.extra[strategies.DRAWN_PATH] = True   # pas usiné par couleur : choisi seulement
                shapes.append(sh)
        if not shapes:
            return []
        fresh = panel.inputs_current()
        self.push_undo()
        doc = self.canvas.doc
        L = next((l for l in doc.layers if l.name == tr('Parcours')), None)
        if L is None:
            L = Layer(name=tr('Parcours'))
            doc.layers.append(L)
        L.items.extend(shapes)
        self.canvas.invalidate()
        self.canvas.select(shapes)
        self._on_doc_changed()
        if fresh:                                        # traits pas usinés : les parcours restent à jour
            panel.keep_current()
        self.statusBar().showMessage(tr('{0} parcours repris dans le calque « Parcours »').format(len(shapes)), 6000)
        return shapes

    def cam_local_projection(self, model_path: str | None = None):
        """Projection locale (TypeEdit) : l'opération choisie dans la liste FAO
        est posée sur la pièce le long de la courbe sélectionnée."""
        guide = next((c for it in _leaves(self.canvas.selection) if isinstance(it, Shape)
                      for c in it.path.contours if c.segments and not c.closed), None)
        if guide is None:
            self.statusBar().showMessage(tr('Sélectionnez la courbe guide (trait ouvert).'), 6000)
            return None
        if not self.dock_cam.isVisible():
            self.A['cam_panel'].setChecked(True)
        panel = self.cam_panel
        s = panel.setup()
        r = panel._row(panel.ops)
        if r < 0:
            self.statusBar().showMessage(tr('Choisir d\'abord une opération dans la liste FAO'), 5000)
            return None
        op = s.operations[r]
        path = model_path or op.wrap_model
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr('Projection locale'), self._last_dir('modele3d'),
                                                  tr('Modèles 3D (*.stl *.stp *.step *.igs *.iges *.3dxml)'))
            if not path:
                return None
        op.wrap, op.wrap_model = 'locale', path
        op.wrap_guide = [[float(x), float(y)] for x, y in guide.flatten(0.01)]
        panel.save(s)
        panel.ops.selectRow(r)
        self.statusBar().showMessage(tr('Projection locale réglée : recalculer le parcours'), 6000)
        return panel.setup().operations[r]

    def special_tool(self, name: str | None = None):
        """Outil spécial (TypeEdit) : profil de révolution dessiné + axe donné
        par deux marqueurs ; ajouté aux outils du réglage FAO. Rend l'outil."""
        from ...cam import model as M
        _onto, markers, others = self._typeart_selection()
        prof = next((c for it in others if isinstance(it, Shape) for c in it.path.contours
                     if c.segments and not c.closed), None)
        if prof is None or not markers:
            self.statusBar().showMessage(tr('Sélectionnez le profil (trait ouvert), puis les marqueurs de l\'axe.'), 6000)
            return None
        ax = sum(m[0] for m in markers) / len(markers)
        pts = prof.flatten(0.01)
        y0 = min(p[1] for p in pts)
        profile = sorted({(round(abs(p[0] - ax), 6), round(p[1] - y0, 6)) for p in pts}, key=lambda q: (q[1], q[0]))
        if max(r for r, _h in profile) <= 1e-6:
            self.statusBar().showMessage(tr('Le profil est sur l\'axe : rien à faire tourner.'), 6000)
            return None
        rmax = max(r for r, _h in profile)
        panel = getattr(self, 'cam_panel', None)
        s = panel.setup() if panel is not None else M.setup_of(self.canvas.doc)
        t = M.CamTool(name=name or tr('Outil spécial'), kind='profil', diameter=round(2 * rmax, 4),
                      cut_length=round(max(h for _r, h in profile), 4), profile=[list(q) for q in profile],
                      number=max([x.number for x in s.tools] + [0]) + 1, folder=tr('Outils spéciaux'))
        s.tools.append(t)
        if panel is not None:
            panel.save(s)
        else:
            M.store(self.canvas.doc, s)
        self.statusBar().showMessage(tr('Outil spécial T{0} : Ø {1} mm, {2} mm de haut').format(
            t.number, f'{t.diameter:g}', f'{t.cut_length:g}'), 8000)
        return t
