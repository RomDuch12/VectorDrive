"""Fenêtre principale : commandes : lancement et suivi, raccourcis, mode simple ou expert, assistant IA et agent.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `CommandsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence

from ..icons import icon
from ...i18n import tr

from ._shared import _ShowWatch


class CommandsMixin:
    """Méthodes de la fenêtre principale : commandes : lancement et suivi, raccourcis, mode simple ou expert, assistant
    IA et agent."""

    # --- actions ------------------------------------------------------------
    def _act(self, key, text, slot, shortcut=None, icon_name=None, checkable=False, tip=None):
        a = QAction(text, self)
        a.setProperty('vd_key', key)
        if icon_name:
            from ..icons import PARTAGE_VOULU, command_icon, free_variant
            icon_name = command_icon(key, icon_name)    # sa variante quand elle partageait l'icône d'une autre (28/11)
            taken = self.__dict__.setdefault('_icon_keys', {})                      # icône → sa commande
            if taken.setdefault(icon_name, key) != key and key not in PARTAGE_VOULU:   # déjà prise (plugin, machine)
                icon_name = free_variant(key, icon_name, text)
                taken.setdefault(icon_name, key)
            a.setIcon(icon(icon_name))
            a.setProperty('vd_icon', icon_name)        # icône refaite au changement de thème
        if shortcut:
            seqs = shortcut if isinstance(shortcut, (list, tuple)) else [shortcut]
            a.setShortcuts([QKeySequence(s) for s in seqs])
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        a.setCheckable(checkable)
        if tip or shortcut:
            sc = shortcut if isinstance(shortcut, str) else (shortcut[0] if shortcut else '')
            a.setToolTip(f'{tip or text}' + (f'  ({sc})' if sc else ''))
            a.setStatusTip(tip or text)
        # le nom de la commande d'abord : il nomme le pas d'annulation que la commande pose
        if checkable:
            a.toggled.connect(lambda _on, act=a: self._note_command(act))
            a.toggled.connect(lambda on, act=a, run=slot: self._toggled_command(act, run, on))
        else:
            a.triggered.connect(lambda _=False, act=a: self._note_command(act))
            # « triggered » passe checked (False) : jamais dans le premier paramètre
            # de la commande (options_dialog(exec_dialog), center_on_plate(axis)…)
            a.triggered.connect(lambda _=False, s=slot, act=a: self._run_command(act, s))
        from .. import freeze_probe                      # la commande finie, après son slot, quelle qu'en soit l'issue
        (a.toggled if checkable else a.triggered).connect(lambda _=False: freeze_probe.command_done())   # (refus…)
        self.addAction(a)
        self.A[key] = a
        return a

    #: attributs du plan de travail qui bougent tout seuls (mesures d'affichage) : pas un effet
    _FX_NOISE = ('_last', '_render', '_view_t', '_work', '_paint', '_frame', '_fps', '_tick', '_hover', '_cursor')

    def _run_command(self, act, slot) -> None:
        """Commande lancée ; si rien de visible n'a changé (ni fenêtre ni
        message, rien au dessin, à la vue, à la sélection…), la barre d'état le
        dit avec la raison probable : jamais un bouton muet."""
        from PySide6.QtWidgets import QApplication
        if self._lock_refuses(act):                      # l'onglet tenu par l'assistant (24/11), ou dont le BAT est
            self._tab_refused()                          # ouvert (19/12) ; même lancée par une autre (Ctrl+K)
            return
        if getattr(self, '_fx_depth', 0):                # commande lancée par une autre : sans contrôle
            return slot()
        if self._wants_copy(act):
            slot = lambda run=slot: self._on_copy_of_selection(run, str(act.property('vd_key') or ''))
        if not hasattr(self, '_fx_counts'):
            self._fx_counts = [0, 0]                     # messages de la barre d'état, presse-papiers du système
            self.statusBar().messageChanged.connect(lambda _m: self._fx_counts.__setitem__(0, self._fx_counts[0] + 1))
            QApplication.clipboard().dataChanged.connect(
                lambda: self._fx_counts.__setitem__(1, self._fx_counts[1] + 1))
        before = self._effect_probe()
        steps = self.step_state() if str(act.property('vd_key') or '') in self.AT_ONCE else None
        watch = _ShowWatch(self)
        app = QApplication.instance()
        app.installEventFilter(watch)
        self._fx_depth = 1
        try:
            slot()
        finally:
            self._fx_depth = 0
            app.removeEventFilter(watch)
            watch.deleteLater()
        if steps is not None:
            self.drop_idle_step(steps)
        if watch.shown:
            return
        try:
            unchanged = self._effect_probe() == before
        except RuntimeError:                              # fenêtre fermée par la commande
            return
        if unchanged:
            self._silent_command(act)

    #: commandes que Maj applique à une copie de la sélection (TypeEdit : « Conserver la sélection ») : celles qui agissent
    #: d'un coup. Pas les outils à la souris ; pas En segment, En angle, Portion en arc, où Maj désigne l'autre portion.
    KEEP_ORIGINAL = frozenset(('combine', 'uncombine', 'to_curves', 'remove_loops', 'explode', 'punch', 'to_arcs', 'segment',
                               'reverse', 'approximate', 'smooth_curve', 'chain', 'fillet', 'chamfer', 'join', 'node_refine', 'node_align_h',
                               'node_align_line',
                               'node_align_v', 'node_line', 'node_curve', 'align_left', 'align_right', 'align_top',
                               'align_bottom', 'align_hcenter', 'align_vcenter', 'align_center', 'align_left_out',
                               'align_right_out', 'align_top_out', 'align_bottom_out', 'align_plate_left', 'align_plate_right',
                               'align_plate_top', 'align_plate_bottom', 'center_plate', 'center_plate_h', 'center_plate_v',
                               'space_h', 'space_v', 'distribute_hc', 'distribute_vc', 'same_w', 'same_h', 'same_both',
                               'convert_curves', 'stroke', 'clip', 'mirror_h', 'mirror_v', 'rot90', 'rot-90'))

    #: commandes faites d'un coup (une fenêtre de réglages au plus) qui posent leur pas de Défaire avant de savoir
    #: si elles changent quelque chose : sans effet, il est retiré (`drop_idle_step`) et Refaire garde les siens.
    #: Jamais une commande qui laisse une fenêtre ouverte ou un outil à la souris : le pas servirait encore.
    AT_ONCE = frozenset(('transform_each', 'spacing_fixed', 'spacing_typo', 'spacing_prop', 'spacing_tight',
                         'spacing_tight_kern', 'text_on_baseline', 'text_style_options', 'reverse', 'explode',
                         'to_circles', 'to_arcs', 'convert_curves', 'close_contour', 'center_plate', 'center_plate_h',
                         'center_plate_v', 'align_plate_left', 'align_plate_right', 'align_plate_top',
                         'align_plate_bottom', 'align_left', 'align_right', 'align_top', 'align_bottom',
                         'align_hcenter', 'align_vcenter', 'align_center', 'space_h', 'space_v', 'distribute_hc',
                         'distribute_vc', 'same_w', 'same_h', 'same_both', 'group_reverse', 'bool_union',
                         'bool_intersect', 'bool_difference', 'bool_xor'))

    @staticmethod
    def _shift_held() -> bool:
        from PySide6.QtWidgets import QApplication
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def _ctrl_on(self, key: str) -> bool:
        """Ctrl enfoncée sur cette commande ; celle de son propre raccourci ne compte pas."""
        act = self.A.get(key)
        return self._ctrl_held() and not (act is not None and any('Ctrl' in s.toString() for s in act.shortcuts()))

    def _held_on(self, key: str) -> bool:
        """Ctrl ou Maj enfoncée sur cette commande ; celles de son propre raccourci ne comptent pas."""
        act = self.A.get(key)
        own = ' '.join(s.toString() for s in act.shortcuts()) if act is not None else ''
        return (self._ctrl_held() and 'Ctrl' not in own) or (self._shift_held() and 'Shift' not in own)

    def _wants_copy(self, act) -> bool:
        """Maj enfoncée sur une de ces commandes, avec une sélection. Un raccourci qui contient lui-même Maj ne compte pas."""
        return (str(act.property('vd_key') or '') in self.KEEP_ORIGINAL and bool(self.canvas.selection) and self._shift_held()
                and not any('Shift' in s.toString() for s in act.shortcuts())
                # Aligner H, V hors du Mode Point : des objets répartis ; la copie du premier et du dernier resterait
                # sur eux, gravée deux fois (19/12)
                and not (act.property('vd_key') in ('node_align_h', 'node_align_v')
                         and type(self.canvas.tool_obj).__name__ != 'NodeTool'))

    def _copy_selection_in_place(self) -> list:
        """Une copie de chaque objet sélectionné, juste au-dessus de lui ; les copies deviennent la sélection."""
        doc = self.canvas.doc
        self.push_undo()
        copies = []
        for it in list(self.canvas.selection):
            layer = doc.layer_of(it)
            c = it.clone()
            at = next((i for i, x in enumerate(layer.items) if x is it), len(layer.items) - 1) if layer is not None else 0
            (layer or doc.active_layer).items.insert(at + 1, c)
            copies.append(c)
        self.canvas.select(copies)
        return copies

    def _on_copy_of_selection(self, slot, key: str = '') -> None:
        """Lance la commande sur une copie de la sélection, annulable d'un coup. Si elle ne fait rien (fenêtre annulée,
        message), la copie est retirée : elle resterait invisible sur l'original et serait gravée deux fois."""
        originals = list(self.canvas.selection)
        was, kept = self._align_ref, self._kept_reference()
        ref = None
        if key.startswith('align_') and not key.startswith('align_plate_'):
            # la référence d'un alignement n'est pas copiée : sa copie resterait sur elle, gravée deux fois (19/12)
            ref = kept if kept is not None else originals[0] if len(originals) >= 2 else None
            if ref is not None and kept is None:
                self.canvas.select(originals[1:])
        elif key.startswith('same_'):
            ref = kept                                   # le modèle de Même taille : pas copié non plus
        elif key.startswith(('distribute_', 'space_')):
            self.canvas.select(self._with_reference(originals))
        copies = self._copy_selection_in_place()
        if ref is not None:
            self._align_ref = (ref.id, frozenset(c.id for c in copies))
        mark = self._undo[-1]
        try:
            slot()
        finally:
            at = next((i for i, s in enumerate(self._undo) if s is mark), None)
            if at is not None and at + 1 < len(self._undo):
                del self._undo[at + 1]                   # copie et commande : un seul pas
                if ref is not None:                      # Défaire rendra la sélection des originaux
                    from .arrange import AlignLabel
                    label = AlignLabel.of(self._label_of(mark), [s.id for s in originals], kept)
                    self._undo[at] = (*mark[:6], label, *mark[7:])
            elif at is not None:
                ids = {id(c) for c in copies}
                for L in self.canvas.doc.layers:
                    L.items[:] = [x for x in L.items if id(x) not in ids]
                del self._undo[at]
                self.canvas.select(originals)
                self._align_ref = was
                self.canvas.invalidate()

    def _silent_command(self, act) -> None:
        """« Commande » n'a rien changé : la raison probable (rien de
        sélectionné, aucun parcours calculé), sinon ce que fait la commande."""
        name = act.text().replace('&', '').rstrip('…').strip()
        key = str(act.property('vd_key') or '')
        if key.startswith(('zoom_', 'view_')) or key == 'refresh':
            return                                       # la vue montre déjà ce qu'il faut : rien à dire
        why = []
        if not self.canvas.selection:
            why.append(tr('rien n\'est sélectionné'))
        cp = getattr(self, 'cam_panel', None)
        if key.startswith('cam_') and cp is not None:
            if not cp.setup().operations:
                why.append(tr('aucune opération d\'usinage'))
            elif not getattr(cp, 'toolpaths', None):
                why.append(tr('aucun parcours calculé'))
        if key.startswith(('relief_', 'typeart_')) and self._typeart_selection()[0] is None:
            why.append(tr('aucun relief sélectionné'))
        if key.startswith('solid_') and not self._selected_solids():
            why.append(tr('aucun volume sélectionné'))
        tip = (act.statusTip() or '').strip()
        text = ', '.join(why) if why else (tip if tip and tip != act.text() else tr('rien à faire ici'))
        self.statusBar().showMessage(tr('« {0} » n\'a rien changé : {1}').format(name, text), 8000)

    def _note_command(self, act) -> None:
        """Dernière commande lancée : nomme le pas d'annulation qui suit."""
        import time
        self._last_cmd = (act.text().replace('&', '').rstrip('…'), time.monotonic())
        from .. import freeze_probe
        freeze_probe.note_command(self._last_cmd[0])     # dite au journal des gels si elle gèle la fenêtre

    # --- raccourcis clavier ---------------------------------------------------
    def _apply_shortcuts(self) -> None:
        from PySide6.QtGui import QKeySequence
        from .. import shortcuts as SC
        if not hasattr(self, '_default_shortcuts'):
            self._default_shortcuts = {k: [s.toString(QKeySequence.SequenceFormat.PortableText)
                                           for s in a.shortcuts()] for k, a in self.A.items()}
        scheme, te, custom = SC.load(self.settings)
        SC.apply(self.A, SC.effective(self._default_shortcuts, scheme, te, custom))
        if getattr(self, '_snap_kept', False):           # les touches des marqueurs, dites dans la barre d'état et F3
            self._apply_snap_marks()

    def shortcuts_dialog(self, exec_dialog: bool = True, embedded: bool = False):
        """Les raccourcis clavier, dans leur fenêtre ; `embedded` : la page de l'onglet Raccourcis des options (F10),
        rendue sans être montrée (la fenêtre des options les retient à son OK)."""
        from .. import shortcuts as SC
        scheme, te, custom = SC.load(self.settings)
        dlg = SC.dialog_class()(self, self.A, self._default_shortcuts, scheme, te, custom,
                                places=self.action_places(), embedded=embedded)
        if not exec_dialog or embedded:
            return dlg
        if dlg.exec():
            SC.save(self.settings, dlg.scheme, dlg.te_entries, dlg.custom)
            self._apply_shortcuts()
        return dlg

    def action_places(self) -> dict:
        """{clé d'une commande : « Onglet › Groupe » du ruban} : le premier endroit où elle est, parmi les onglets
        montrés, les onglets contextuels de TypeEdit 13, puis les onglets masqués (marqués) ; boutons et leurs menus
        (pour la fenêtre des raccourcis)."""
        r = getattr(self, 'ribbon', None)
        out: dict = {}
        if r is None:
            return out
        keys: dict = {}
        for k, a in self.A.items():
            keys.setdefault(id(a), []).append(k)
        order = [i for i in range(r.count()) if r.isTabVisible(i)]
        order += [i for i in range(r.count()) if not r.isTabVisible(i) and r.widget(i).property('te_context')]
        order += [i for i in range(r.count()) if i not in order]
        for i in order:
            page = r.page(i)
            side = None if r.isTabVisible(i) or r.widget(i).property('te_context') else self.tab_for_mode(i)
            tab = r.tabText(i) if r.isTabVisible(i) or r.widget(i).property('te_context') \
                else tr('{0} (en 3D)').format(r.tabText(i)) if side == '3d' \
                else tr('{0} (en 2D)').format(r.tabText(i)) if side == '2d' \
                else tr('{0} (onglet masqué)').format(r.tabText(i))      # 3D seulement : dit (12/12)
            for g in page.groups() if page is not None else ():
                for b, _big in g._entries:
                    acts = [getattr(b, 'defaultAction', lambda: None)()]
                    menu = getattr(b, 'menu', lambda: None)()
                    if menu is not None:
                        acts += list(menu.actions())
                    for act in acts:
                        for k in keys.get(id(act), ()) if act is not None else ():
                            out.setdefault(k, f'{tab} › {g.title.text()}')
        return out

    def _cam_wrap(self, kind: str):
        if not self.dock_cam.isVisible():
            self.A['cam_panel'].setChecked(True)
        return self.cam_panel.wrap_op(kind)

    def _cam(self, what: str):
        if not self.dock_cam.isVisible():
            self.A['cam_panel'].setChecked(True)
        return getattr(self.cam_panel, what)()

    # --- modes simple et expert ----------------------------------------------------------------
    def ui_mode(self) -> str:
        """'simple' ou 'expert' : le mode retenu."""
        from .. import modes
        return modes.current(self.settings)

    def _plugin_action_keys(self) -> tuple:
        from ...plugins import REGISTRY
        return tuple(spec.key for spec in REGISTRY.actions)

    def _mode_filter(self):
        """Le filtre du mode simple : fonction(commande) → son bouton est-il montré ? La répartition d'office
        (`ui.modes.SIMPLE`, machines, plugins), puis les choix de l'utilisateur."""
        from .. import modes
        from ..ribbon_editor import RelayAction
        keys = {id(a): k for k, a in self.A.items()}
        plugin = set(self._plugin_action_keys())
        plus, minus = modes._keys(self.settings, modes.PLUS), modes._keys(self.settings, modes.MINUS)

        def allowed(action) -> bool:
            src = action.src if isinstance(action, RelayAction) else action
            key = keys.get(id(src))
            if key is None:                              # pas une commande de la fenêtre : toujours montrée
                return True
            if key in minus:
                return False
            return modes.default_simple(key, plugin) or key in plus
        return allowed

    def set_ui_mode(self, mode: str, announce: bool = True) -> str:
        """Passe en mode simple (l'essentiel du ruban) ou expert (tout) ; le mode est retenu. Rend le mode."""
        from .. import modes
        mode = mode if mode in modes.MODES else 'expert'
        self.settings.setValue(modes.KEY, mode)
        self.A['ui_mode'].setProperty('vd_mode', mode)
        r = self.ribbon
        r.set_mode_filter(self._mode_filter() if mode == 'simple' else None)
        cp = getattr(self, 'cam_panel', None)
        if cp is not None and hasattr(cp, 'apply_mode'):
            cp.apply_mode(mode)                          # panneau FAO : « Réglage… » en mode expert
        b = getattr(r, 'mode_button', None)
        if b is not None:
            b.update()
        if announce:
            self.statusBar().showMessage(
                tr('Mode simple : l\'essentiel du ruban ; clic droit sur un bouton pour le réserver au mode expert')
                if mode == 'simple' else tr('Mode expert : toutes les commandes'), 6000)
        return mode

    def toggle_ui_mode(self) -> str:
        return self.set_ui_mode('expert' if self.ui_mode() == 'simple' else 'simple')

    def simple_mode_dialog(self, exec_dialog: bool = True):
        """« Commandes du mode simple… » (Options › Général) : la liste des commandes du ruban, à cocher pour le mode
        simple (réponse du 16/11 à la question 10). Rend la fenêtre."""
        from ..modes_dialog import SimpleModeDialog
        dlg = SimpleModeDialog(self)
        if exec_dialog:
            dlg.exec()
            dlg.deleteLater()
        return dlg

    # --- assistant : le serveur MCP local (demande du 15/11, question 42) --------------------------------
    def agent_server(self):
        """Le serveur MCP local de la fenêtre (`agent.server.LocalServer`), fait à la demande — pas lancé pour
        autant : voir `agent_sync`."""
        srv = getattr(self, '_agent_server', None)
        if srv is None:
            from ...agent.server import LocalServer
            srv = self._agent_server = LocalServer(self)
        return srv

    def agent_sync(self, on: bool | None = None) -> str:
        """Met le serveur MCP local dans l'état du réglage `agent/serveur` (`on` : le règle d'abord) : lancé sur le
        port et avec le jeton des réglages, ou arrêté. Rend '' ou la raison pour laquelle il n'est pas lancé."""
        from ...agent import server as AS
        st = self.settings
        if on is not None:
            st.setValue(AS.KEY_ON, bool(on))
        self._agent_error = ''
        srv = getattr(self, '_agent_server', None)
        if st.value(AS.KEY_ON, False) not in (True, 'true', 1, '1'):
            if srv is not None:
                srv.stop()
            return ''
        srv = self.agent_server()
        port, token = AS.port_of(st), AS.token_of(st)
        if srv.running and srv.port == port:
            srv.token = token                            # un jeton neuf vaut aussitôt, sans relancer
            return ''
        try:
            srv.start(port, token)
        except OSError:
            self._agent_error = tr('Le port {0} est déjà pris (une autre fenêtre de VectorDrive ?) : le serveur MCP local n’est pas lancé.').format(port)
            self.statusBar().showMessage(self._agent_error, 10000)
        return self._agent_error

    def agent_dialog(self, exec_dialog: bool = True):
        """« Assistant (serveur MCP)… » (Options › Général) : lancer le serveur local, et de quoi y brancher un
        assistant. Rend la fenêtre."""
        from ..agent_dialog import AgentDialog
        dlg = AgentDialog(self)
        if exec_dialog:
            dlg.exec()
            dlg.deleteLater()
        return dlg

    def assistant_panel(self):
        """Le contenu du panneau « Assistant IA » (`ui.assistant_panel`), fait la première fois."""
        from ..assistant_panel import AssistantPanel
        d = self.dock_assistant
        w = d.widget()
        if not isinstance(w, AssistantPanel):
            w = AssistantPanel(self)
            d.setWidget(w)
            w.show()
        return w

    def show_assistant_panel(self):
        """« Assistant IA » : son panneau, dans sa colonne (à droite la première fois, puis celle retenue), mis
        devant, la demande prête à écrire. Rend son contenu."""
        d = self.dock_assistant
        p = self.assistant_panel()
        cols = getattr(self, 'columns', None)
        if cols is not None and not d.isFloating() \
                and not self.settings.value('panneaux_colonnes/place/assistant', ''):
            cols.move(d, cols.side(d) or 'droite')       # la première fois : en onglet dans sa colonne, retenu
        else:
            d.setVisible(True)
            d.raise_()
        p.input.setFocus()
        return p

    def run_ai_button(self, bid: str) -> bool:
        """Un bouton IA personnalisé (favoris, raccourci) : le panneau de l'assistant montré, sa demande lancée."""
        from ...agent import ai_buttons as AB
        p = self.show_assistant_panel()
        b = AB.find(self.settings, bid)
        ok = p.run_button(bid)
        self.statusBar().showMessage(tr('Bouton IA « {0} » lancé').format(b.label) if ok and b is not None
                                     else p.status.text(), 5000)
        return ok

    # --- l'onglet tenu par l'assistant (demande du 24/11 : « Assistant IA verrouille son onglet pour travailler jusque
    # fin travail ou annul user, on doit pouvoir travailler sur les autres onglets ») ---------------------------------
    #: commandes permises dans l'onglet tenu : la vue, les onglets, les fenêtres — rien qui change le dessin
    AGENT_FREE = frozenset(('new', 'open', 'doc_close', 'doc_next', 'doc_prev', 'new_from_template', 'quit',
                            'grid', 'show_starts', 'show_nodes', 'full_screen', 'full_screen_taskbar', 'theme_dark',
                            'themes', 'theme_editor', 'reopen_tab', 'assistant_ia', 'options', 'about',
                            'command_search', 'news'))

    #: commandes à cocher qui changent le dessin (le texte choisi) : refusées dans l'onglet tenu
    AGENT_TOGGLE_REFUSED = frozenset(('text_compress_line', 'text_compress_para'))

    def agent_tab(self):
        """L'onglet (DocTab) tenu par l'assistant pendant sa demande, ou None."""
        ref = getattr(self, '_agent_ref', None)
        t = ref() if ref is not None else None
        return t if t is not None and any(x is t for x in self.docs) else None

    def agent_lock(self, tab) -> None:
        """L'assistant tient `tab` (DocTab) le temps de sa demande ; None : il le rend."""
        import weakref
        self._agent_ref = weakref.ref(tab) if tab is not None else None
        self._agent_sel = None                           # sa sélection d'un outil à l'autre : une demande à la fois
        if tab is not None:                              # un pinceau pris avant ne peint pas ce qu'il choisira
            self._format_brush = None
            self._props_brush = None
        self._sync_tabs()

    def agent_tab_locked(self) -> bool:
        """On regarde l'onglet tenu par l'assistant (pas pendant qu'il y passe lui-même) : il n'est pas à modifier."""
        t = self.agent_tab()
        return (t is not None and not getattr(self, '_agent_visit', 0) and 0 <= self.doc_index < len(self.docs)
                and self.docs[self.doc_index] is t)

    def _lock_free(self, act) -> bool:
        key = str(act.property('vd_key') or '')
        return key in self.AGENT_FREE or key.startswith(('zoom_', 'view_'))

    def _agent_refused(self) -> None:
        self.statusBar().showMessage(tr('L’assistant travaille dans cet onglet : il le rend à la fin de sa demande '
                                        '(ou « Arrêter l’assistant ») ; les autres onglets restent libres.'), 6000)

    def _agent_stop(self) -> None:
        dock = getattr(self, 'dock_assistant', None)
        ai = dock.widget() if dock is not None else None
        if hasattr(ai, 'stop'):
            ai.stop()

    def _agent_lock_view(self) -> None:
        """L'onglet affiché est-il tenu ? Plan de travail sans clic ni touche, ruban et panneaux grisés (sauf
        l'assistant), bandeau « Arrêter » — ou tout rendu."""
        if getattr(self, '_agent_visit', 0) or getattr(self, 'canvas', None) is None:
            return
        agent, bat = self.agent_tab_locked(), self.bat_tab_locked()     # … ou son BAT est ouvert (19/12)
        before, locked = getattr(self, '_locked_by', (False, False)), agent or bat
        if (agent, bat) == before:
            return
        self._locked_by = (agent, bat)
        from PySide6.QtWidgets import QDockWidget
        from .. import agent_lock as AL
        if getattr(self, '_agent_filter', None) is None:
            self._agent_filter = AL.InputLock(self.tab_locked, self._tab_refused, self)
            for name in ('canvas', 'ruler_h', 'ruler_v', 'ruler_corner'):     # les règles : guides, origine
                w = getattr(self, name, None)
                if w is not None:
                    w.installEventFilter(self._agent_filter)
            self._agent_banner = AL.Banner(self._agent_stop, self)
            self.statusBar().addPermanentWidget(self._agent_banner)
            from .bat import BatBanner
            self._bat_banner = BatBanner(self.show_bat, self)
            self.statusBar().addPermanentWidget(self._bat_banner)
        self._agent_banner.setVisible(agent)
        self._bat_banner.setVisible(bat)
        if bat != before[1]:
            self._bat_windows(bat)
        if locked == any(before):                        # d'un dessin protégé à un autre : déjà grisé
            return
        if locked:
            mine = getattr(self, 'dock_assistant', None)
            r = getattr(self, 'ribbon', None)            # ses pages, pas le ruban : la barre des onglets de dessin
            pages = [r.widget(k) for k in range(r.count())] if r is not None else []    # (dans son coin) reste
            widgets = [w for w in pages + [getattr(self, 'layer_bar', None)]
                       + [d.widget() for d in self.findChildren(QDockWidget) if d is not mine] if w is not None]
            self._agent_off = [w for w in widgets if w.isEnabled()]
            for w in self._agent_off:
                w.setEnabled(False)
            return
        for w in getattr(self, '_agent_off', None) or ():
            try:
                w.setEnabled(True)
            except RuntimeError:                         # détruit entre-temps
                pass
        self._agent_off = []

    def _cam_rows(self, rows=None):
        """Les lignes choisies de la liste des opérations (FAO) : rendues, ou remises (`rows`)."""
        ops = getattr(getattr(self, 'cam_panel', None), 'ops', None)
        if ops is None:
            return []
        if rows is None:
            return sorted({ix.row() for ix in ops.selectionModel().selectedRows()})
        from PySide6.QtCore import QItemSelectionModel
        sm = ops.selectionModel()
        sm.clearSelection()
        for r in rows:
            if 0 <= r < ops.rowCount():
                sm.select(ops.model().index(r, 0), QItemSelectionModel.SelectionFlag.Select
                          | QItemSelectionModel.SelectionFlag.Rows)
        return rows

    def agent_visit(self, tab):
        """Le temps d'un outil de l'assistant, son onglet `tab` devient l'onglet de travail (pas affiché : la fenêtre
        n'est pas redessinée), puis celui de l'utilisateur revient tel quel — sélection, outil en cours, vue, calque
        seul, pinceau de mise en forme, lignes choisies de la FAO. LookupError : l'onglet n'est plus là."""
        import contextlib
        import weakref

        @contextlib.contextmanager
        def visit():
            i = next((k for k, t in enumerate(self.docs) if t is tab), -1)
            if i < 0:
                raise LookupError('onglet fermé')
            c = self.canvas
            self._agent_visit = getattr(self, '_agent_visit', 0) + 1
            if i == self.doc_index:                      # son onglet affiché : rien à basculer (le verrou s'efface)
                try:
                    mine = getattr(self, '_agent_sel', None)  # sa sélection, d'un outil à l'autre (un passage
                    if mine is not None and mine[0]() is tab:     # de l'utilisateur ailleurs l'a vidée)
                        alive = {id(it) for it in c.doc.iter_items()}
                        sel = [it for it in mine[1] if id(it) in alive]
                        if [id(x) for x in sel] != [id(x) for x in c.selection]:
                            c.select(sel)
                            self._align_ref = mine[3]
                        if mine[2] != self._cam_rows():
                            self._cam_rows(mine[2])
                    yield
                finally:
                    try:
                        self._agent_sel = (weakref.ref(tab), list(c.selection), self._cam_rows(), self._align_ref)
                    finally:
                        self._agent_visit -= 1
                return
            back = self.docs[self.doc_index]             # l'onglet (pas son indice : un outil peut en ouvrir un)
            keep = {'sel': list(c.selection), 'tool': c.tool_obj, 'name': getattr(c, 'tool', None),
                    'views': list(c._views), 'solo': c.solo_layer,
                    'brush': self._format_brush, 'props': getattr(self, '_props_brush', None),
                    'align': self._align_ref,
                    'rot': (c.rot_mode, c.pivot, list(c.frozen_picked)),
                    'rows': self._cam_rows(), 'guard': getattr(self, 'fao_guard', None),
                    'held': getattr(self, '_undo_held', False),
                    'stale': getattr(self.panel3d, 'stale', None) if self.panel3d is not None else None}
            # pas redessinés pendant le passage (le reste de la fenêtre l'est : une barre de progression reste vue)
            frozen = [w for w in (c, getattr(self, 'layers_panel', None), getattr(self, 'cam_panel', None))
                      if w is not None and w.updatesEnabled()]
            for w in frozen:
                w.setUpdatesEnabled(False)
            c.tool_obj = None                            # l'outil de l'utilisateur, à moitié tracé : mis de côté
            self.fao_guard = None                        # l'alarme FAO veille sur l'onglet de l'utilisateur
            self._props_brush = None                     # son pinceau « reproduire les propriétés » aussi
            self._undo_held = False                      # sa fenêtre ouverte dans un `one_undo` : pas nos pas à nous
            # ailleurs : ni le ruban (Mise en forme, panneaux de la sélection) ni la machine ne suivent son dessin
            self._agent_away = getattr(self, '_agent_away', 0) + 1
            loaded = False
            try:
                self._store_current()
                self._load_tab(i, quiet=True)
                loaded = True
                c.solo_layer = (tab.view_state or {}).get('solo')   # son affichage à lui (calque seul)
                mine = getattr(self, '_agent_sel', None)  # sa sélection d'un outil à l'autre
                if mine is not None and mine[0]() is tab:
                    alive = {id(it) for it in c.doc.iter_items()}
                    c.select([it for it in mine[1] if id(it) in alive])
                    self._align_ref = mine[3]            # et sa référence d'alignement
                    self._cam_rows(mine[2])
                yield
            finally:
                try:
                    try:
                        if loaded:                       # son travail, sans la vue de l'utilisateur
                            self._agent_sel = (weakref.ref(tab), list(c.selection), self._cam_rows(), self._align_ref)
                            self._store_work()
                    finally:                             # quoi qu'il arrive : l'onglet de l'utilisateur revient
                        k = next((n for n, t in enumerate(self.docs) if t is back), None)
                        self._load_tab(k if k is not None else max(0, min(self.doc_index, len(self.docs) - 1)),
                                       quiet=True)
                    c._views = keep['views']
                    c.solo_layer = keep['solo']
                    c.tool_obj = keep['tool']
                    if keep['name'] is not None:
                        c.tool = keep['name']
                        act = self.A.get(f'tool_{keep["name"]}')    # son bouton d'outil, enfoncé de nouveau
                        if act is not None and act.isCheckable() and not act.isChecked():
                            was = act.blockSignals(True)
                            act.setChecked(True)
                            act.blockSignals(was)
                    c.select(keep['sel'])
                    c.rot_mode, c.pivot, c.frozen_picked = keep['rot']
                    self._cam_rows(keep['rows'])
                    if self.panel3d is not None and keep['stale'] is not None:
                        self.panel3d.stale = keep['stale']
                finally:
                    self.fao_guard = keep['guard']
                    self._undo_held = keep['held']
                    self._format_brush = keep['brush']   # après la sélection remise : rien n'est peint
                    self._props_brush = keep['props']
                    self._align_ref = keep['align']
                    self._agent_away -= 1
                    self._agent_visit -= 1
                    for w in frozen:
                        try:
                            w.setUpdatesEnabled(True)
                        except RuntimeError:
                            pass
                    self._sync_tabs()
                    self._history_changed()
        return visit()
