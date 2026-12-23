"""Fenêtre principale : construction du ruban, des panneaux ancrés et de la barre d’état ; colonnes.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `BuildMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..icons import icon
from ..ribbon import Ribbon
from ...i18n import tr


class BuildMixin:
    """Méthodes de la fenêtre principale : construction du ruban, des panneaux ancrés et de la barre d’état ; colonnes."""

    def _ribbon_tab_changed(self, i: int) -> None:
        """Mise en forme passe devant (à la main ou par l'outil Texte) : l'onglet d'où l'on vient est retenu, il
        revient quand elle s'en va."""
        r = self.ribbon
        prev = getattr(self, '_ribbon_cur', -1)
        title = getattr(self, 'text_tab_title', None)
        if title is not None and 0 <= i < r.count() and r.tabText(i) == title and prev != i:
            self._text_tab_back = prev
        self._ribbon_prev = prev                         # l'onglet d'avant (Mode Point : celui qui revient)
        self._ribbon_cur = i

    def _ribbon_tab_clicked(self, i: int) -> None:
        """Un onglet du ruban cliqué (pas un onglet qui change de lui-même) : CAD range les panneaux FAO, un onglet
        FAO les rétablit (`ui.columns`)."""
        cols = getattr(self, 'columns', None)
        pg = self.ribbon.page(i) if 0 <= i < self.ribbon.count() else None
        if cols is None or pg is None:
            return
        cols.tab_clicked('cad' if pg.property('vd_cad') in ('2d', '3d') else 'fao' if pg.property('vd_fao') else '')

    def column_panel(self, side: str, button=None):
        """La fenêtre de la colonne `side` (clic droit sur son bouton) : tout ce qu'elle peut accueillir, un œil par
        panneau."""
        cols = getattr(self, 'columns', None)
        return cols.show_panel(side, button) if cols is not None else None

    def _column(self, side: str, on: bool) -> None:
        """La colonne de panneaux `side` (« gauche », « droite ») montrée ou cachée."""
        cols = getattr(self, 'columns', None)
        if cols is not None:
            cols.set_shown(side, bool(on))

    def _dock_follows(self, dock, key: str) -> None:
        """La commande cochable `key` suit le panneau `dock` : ouvert ou fermé — pas seulement recouvert, ou
        découvert, par l'onglet d'un voisin de sa colonne (Qt le dit « invisible » alors), ni caché avec sa colonne,
        ni rangé au lancement par les colonnes pas encore faites, ni caché un instant par Qt quand il se détache (son
        bouton ⧉, tiré à la souris : fermé, il l'est encore une fois les événements passés). Demande du 27/11 : la
        palette FAO détachée, tirée vers une colonne ou sortie des onglets au lancement fermait la FAO à moitié
        (« Opérations » caché)."""
        def follow(v):
            cols = getattr(self, 'columns', None)
            if cols is None or cols.busy() or bool(v) == dock.isHidden():
                return
            if not v:                                    # caché : relu une fois les événements passés
                QTimer.singleShot(0, self, lambda: apply(False))
                return
            apply(True)

        def apply(v):
            cols = getattr(self, 'columns', None)
            if cols is None or cols.busy() or bool(v) == dock.isHidden():
                return
            if self.A[key].isChecked() != bool(v):
                self.A[key].setChecked(bool(v))
        dock.visibilityChanged.connect(follow)

    def dock_actions_follow(self) -> None:
        """Après une colonne cachée ou montrée, des panneaux rangés par l'onglet CAD : « Panneau FAO » dit si la FAO
        est ouverte (ce qui est retenu), « Bibliothèque » si son panneau est montré — sans rien déclencher."""
        self.view3d_tab.sync_lists()
        fao = self.settings.value('vue/panneau_fao', 'false') in (True, 'true')
        for key, on in (('cam_panel', fao), ('symbols', not self.dock_symbols.isHidden())):
            a = self.A.get(key)
            if a is not None and a.isChecked() != on:
                blocked = a.blockSignals(True)
                a.setChecked(on)
                a.blockSignals(blocked)
                a.changed.emit()

    def plugin_dock_allowed(self, dock) -> bool:
        """Le panneau d'un plugin est-il celui de la machine du dessin (ou de toutes) ?"""
        name = dock.objectName()
        return bool(getattr(self, '_plugin_docks_on', {}).get(name[len('plugin_'):], True))

    def _build_ribbon(self) -> None:
        r = self.ribbon = Ribbon()
        r.currentChanged.connect(self._ribbon_tab_changed)
        r.tabBarClicked.connect(self._ribbon_tab_clicked)
        A = self.A
        t = r.add_tab(tr('Fichier'))
        g = t.group(tr('Document'))
        for k in ('new', 'open', 'save', 'saveas'):
            g.add(A[k])
        from PySide6.QtWidgets import QMenu, QToolButton
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        rb = QToolButton()
        rb.setText(tr('Récents'))
        rb.setIcon(icon('open'))
        rb.setIconSize(rb.iconSize() * 1.6)
        rb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        rb.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        rb.setMenu(self.recent_menu)
        rb.setAutoRaise(True)
        rb.setProperty('ribbon_big', False)          # petit bouton, dans la colonne des modèles
        rb.setToolTip(tr('Fichiers ouverts récemment'))
        g.add_widget(rb)
        g.add(A['new_from_template'], big=False)
        g.add(A['save_as_template'], big=False)
        g.add(A['doc_info'], big=False)
        g.add(A['file_previews'], big=False)
        g.add(A['quit'], big=False)
        g = t.group(tr('Import / export'))
        g.add(A['shell_menu'], big=False)
        g.add(A['shell_thumbs'], big=False)
        for k in ('import', 'export', 'proof', 'print'):
            g.add(A[k])
        g.add(A['print_selection'], big=False)
        g.add(A['bat_brut'], big=False)
        g.add(A['bat_mail'], big=False)
        g.add(A['mailcraft_import'], big=False)
        g.add(A['mail_reply'], big=False)
        g.add(A['mailcraft_open'], big=False)
        for k in ('thunderbird_import', 'thunderbird_open', 'outlook_open'):   # 14/12 : comme MailCraft
            g.add(A[k], big=False)
        g.add(A['bat_mail_log'], big=False)
        g.add(A['batch'], big=False)
        g.add(A['export_stl'], big=False)               # aussi pour la 3D : une seule fois, ici
        g = t.group(tr('Comparer'))
        g.add(A['compare'])
        for k in ('compare_next', 'compare_prev', 'compare_close'):
            g.add(A[k], big=False)
        g = t.group(tr('Formes'))                        # dessins semblables, dossiers indexés (27/11)
        g.add(A['shape_search'])
        g.add(A['shape_index'], big=False)
        t = r.add_tab(tr('Edition'))
        g = t.group(tr('Action'))
        g.add(A['undo']); g.add(A['redo'])
        for k in ('undo_list', 'redo_list', 'clear_history'):
            g.add(A[k], big=False)
        g = t.group(tr('Assistant'))
        g.add(A['assistant_ia'])                         # un grand bouton : il ouvre son panneau de colonne
        g = t.group(tr('Presse-papiers'))
        g.add(A['paste'])
        for k in ('cut', 'copy', 'delete', 'oops', 'match_props', 'fill_toggle', 'contour_color',
                  'contour_color_tool'):
            g.add(A[k], big=False)
        g = t.group(tr('Sélection'))
        for k in ('tool_select', 'select_all', 'invert'):
            g.add(A[k])
        g.add(A['select_filter'], big=False)
        g.add(A['drag_preview'], big=False)
        g.add(A['selection_modes'], big=False)
        g.add(A['tool_lasso'], big=False)
        g.add(A['select_same_tool'], big=False)
        g.add(A['select_same_shape'], big=False)
        for k in ('freeze', 'unfreeze', 'hide', 'show_all', 'isolate', 'unisolate'):
            g.add(A[k], big=False)
        g = t.group(tr('Ordre'))
        for k in ('order_front', 'order_back', 'order_forward', 'order_backward'):
            g.add(A[k], big=False)
        g = t.group(tr('Groupes'))
        g.add(A['group']); g.add(A['ungroup'])
        g.add(A['group_reverse'], big=False)
        g.add(A['combine'], big=False); g.add(A['uncombine'], big=False); g.add(A['nest'], big=False)
        g = t.group(tr('Modes'))
        g.add(A['dims'])
        g.add(A['snap'])
        g = t.group(tr('Accrochage'))
        g.add(A['snap_window'])
        for k in ('snap_node', 'snap_intersection', 'snap_middle', 'snap_center', 'snap_centroid', 'snap_quadrant',
                  'snap_perpendicular', 'snap_tangent', 'snap_extension', 'snap_parallel', 'snap_guide',
                  'point_m2p', 'point_from', 'snap_intuitive',
                  'snap_nearest', 'snap_grid', 'snap_tracking', 'snap_mark', 'snap_marks_clear', 'snap_polar'):
            g.add(A[k], big=False)
        t = r.add_tab(tr('Vue'))
        # (Animation, commande 3D : CAO 3D › Vues 3D, 12/12)
        r.set_view_button(A['view_toggle'])               # le va-et-vient 2D / 3D : dans la rangée des onglets seulement
        r.set_mode_button(A['ui_mode'])                   # et celui des modes simple et expert, à côté
        r.set_column_buttons(A['col_left'], A['col_right'])   # puis les deux colonnes de panneaux
        for side, b in zip(('gauche', 'droite'), getattr(r, 'column_buttons', [])):
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)   # clic droit : la fenêtre de la colonne
            b.customContextMenuRequested.connect(lambda _p, s=side, btn=b: self.column_panel(s, btn))
        r.set_window_buttons(*self._window_actions())     # réduire, fenêtre, fermer : montrés en plein écran
        r.show_window_buttons(self.is_full_screen())
        g = t.group(tr('Zoom'))
        for k in ('zoom_fit', 'zoom_sel', 'zoom_in', 'zoom_out', 'refresh'):
            g.add(A[k])
        g.add(A['zoom_prev'], big=False)
        g.add(A['zoom_plate'], big=False)
        g.add(A['tool_zoom'], big=False)
        g = t.group(tr('Contours'))
        for k in ('direction', 'fill', 'engrave_preview', 'grid'):
            g.add(A[k])
        g.add(A['direction_numbers'], big=False)         # les numéros de Ctrl+7 (round 1176)
        g.add(A['show_starts'], big=False)
        g.add(A['show_nodes'], big=False)
        g = t.group(tr('Repères'))
        g.add(A['rulers'])
        g.add(A['clear_guides'])
        g.add(A['guides_dialog'], big=False)
        g.add(A['object_to_guides'], big=False)
        g.add(A['origin_visible'], big=False)
        g.add(A['origin_set'], big=False)
        g.add(A['notes_visible'], big=False)
        g.add(A['work_time'], big=False)
        g = t.group(tr('Affichage'))
        g.add(A['layer_tabs'])
        g.add(A['themes'])
        for k in ('theme_dark', 'theme_editor', 'ribbon_editor', 'ribbon_collapse', 'colour_blind', 'full_screen',
                  'full_screen_taskbar'):
            g.add(A[k], big=False)
        from ..view3d_tab import View3DTab
        self.view3d_tab = View3DTab(self)                # en 3D seulement (20/12)
        self.view3d_tab.build(r)
        t = r.add_tab(tr('FAO 2D'))
        t.setProperty('vd_fao', True)                    # un clic sur cet onglet rétablit les panneaux FAO rangés
        self._machine_group(t, 'fraiseuse')
        g = t.group(tr('Usinage'))
        for k in ('cam_panel', 'tool_library', 'cam_compute', 'cam_post'):
            g.add(A[k])
        g.add(A['cam_panels'], big=False)
        g.add(A['tool_tabs'], big=False)
        g.add(A['tool_leads'], big=False)
        g.add(A['overlay_paths'], big=False)
        g.add(A['overlay_palette'], big=False)
        g = t.group(tr('Voir et simuler'))                # en 3D : ruban FAO 3D
        for k in ('cam_paths_2d', 'cam_simulate'):
            g.add(A[k])
        for k in ('measure_volume', 'special_tool', 'cam_local_projection', 'cam_to_drawing', 'setup_sheet',
                  'rest_preview', 'cam_open_nc', 'cam_view_nc'):
            g.add(A[k], big=False)
        g = t.group(tr('Parcours'))
        for k in ('cam_typeedit', 'cam_clear'):
            g.add(A[k])
        for k in ('cam_wrap_cylinder', 'cam_wrap_cone', 'cam_merge'):   # (projection parallèle : FAO 3D, 12/12)
            g.add(A[k], big=False)
        g = t.group(tr('Découpe'))
        for k in ('cercles', 'octogones', 'portions', 'rectangles', 'triangles', 'rondelle'):
            g.add(A[f'cut_{k}'], big=False)
        t = r.add_tab(tr('FAO 3D'))                      # la pièce 3D : les fonctions de la vue 3D
        t.setProperty('vd_fao', True)
        self._machine_group(t, 'fraiseuse')
        g = t.group(tr('Pièce 3D'))                      # (le bouton 3D : onglet Vue ; ses commandes y passent)
        g.add(A['place_model3d'])
        for k in ('cam3d_stock', 'cam3d_clamping', 'cam3d_to_volumes'):
            g.add(A[k], big=False)
        g = t.group(tr('Clic dans la vue'))
        for k in ('cam3d_pick_faces', 'cam3d_pick_contours', 'cam3d_pick_off', 'cam3d_clear', 'cam3d_measure'):
            g.add(A[k], big=False)
        # libellés courts dans le ruban (nom complet : menus, recherche, F10) : Usinage 3D garde ses libellés en
        # 1920 px avec Segoe UI seule (avant : 1901 px pour 1898, le groupe en icônes seules ; 12/12 soir)
        for k, short in (('cam3d_pocket', tr('Poche au fond')), ('cam3d_contours', tr('Contours → dessin'))):
            A[k].setIconText(short)                      # comme cam3d_measure : Qt remet iconText au bouton à
            A[k].setProperty('ribbon_text', short)       # chaque changement de l'action (activée, info-bulle…)
        g = t.group(tr('Usinage 3D'))
        for k in ('cam3d_auto', 'cam3d_rough', 'cam3d_sweep'):
            g.add(A[k])
        # (projection parallèle : de FAO 2D, 12/12 ; la locale reste en FAO 2D, sa courbe guide est la sélection 2D,
        # et Usinage 3D garde deux colonnes de petits boutons au lieu de trois)
        for k in ('cam3d_levels', 'cam3d_pocket', 'cam3d_holes', 'cam3d_contours', 'cam3d_zone', 'cam_project'):
            g.add(A[k], big=False)
        g = t.group(tr('Usinages'))                      # ceux créés : la liste à droite de la vue 3D
        g.add(A['cam3d_ops_list'])
        for k in ('cam3d_op_edit', 'cam3d_op_tool', 'cam3d_op_remove'):    # les autres : sous la liste
            g.add(A[k], big=False)
        g = t.group(tr('Poser'))
        for k in ('cam3d_rest', 'cam3d_face_up', 'cam3d_body', 'cam3d_surface2d'):
            g.add(A[k], big=False)
        g = t.group(tr('Corps et couleurs'))
        for k in ('cam3d_bodies', 'cam3d_show_bodies', 'cam3d_body_colors', 'cam3d_mechanisms', 'cam3d_colors'):
            g.add(A[k], big=False)
        g = t.group(tr('Calculer et voir'))              # Calculer : seule commande des deux rubans FAO
        for k in ('cam_compute', 'cam_paths_3d', 'cam_sim_3d'):
            g.add(A[k])
        from ...cam import machines as MC
        if MC.all_machines('laser'):                     # les lasers ont leur ruban ; sans machine laser : pas d'onglet
            t = r.add_tab(tr('FAO laser'))
            t.setProperty('vd_fao', True)
            self._machine_group(t, 'laser')
            g = t.group(tr('Marquage'))
            for k in ('cam_panel', 'tool_library', 'cam_compute', 'cam_post'):
                g.add(A[k])
            g.add(A['laser_coupon'], big=False)
            g.add(A['overlay_paths'], big=False)
            g = t.group(tr('Voir'))
            g.add(A['cam_paths_2d'])
            for k in ('cam_open_nc', 'cam_view_nc', 'cam_clear'):
                g.add(A[k], big=False)
        t = r.add_tab(tr('Options'))                     # l'ancien onglet « Modifier »
        g = t.group(tr('Options'))
        from ..options import PAGES
        for slug, _icon in PAGES.values():                # un bouton par onglet de la fenêtre des options
            g.add(A[f'options_{slug}'], big=slug in ('general', 'apparence', 'fao'))
        g = t.group(tr('Configuration'))
        g.add(A['options'])
        g.add(A['shortcuts'], big=False)
        g.add(A['favorites'], big=False)
        g.add(A['settings_export'], big=False)
        g.add(A['settings_import'], big=False)
        g.add(A['mouse_settings'], big=False)
        g.add(A['plate'])
        g.add(A['plate_text'], big=False)
        g.add(A['table'], big=False)
        g.add(A['tools_table'])
        t = r.add_tab(tr('CAD'))                         # en 2D ; en 3D, la page de la création 3D (`_cad_tabs`)
        t.setProperty('vd_cad', '2d')
        cad2d = t
        g = t.group(tr('Création'))
        for k in ('tool_select', 'tool_rect', 'tool_circle', 'tool_ellipse', 'tool_rect3', 'tool_line', 'tool_polyline', 'tool_polycurve',
                  'tool_bezier', 'tool_spline', 'tool_dline', 'tool_breakline', 'tool_polygon', 'tool_polygon_edge',
                  'tool_star',
                  'tool_spiral', 'tool_arc', 'tool_knife_line',
                  'tool_circle3', 'tool_arc_center', 'tool_circle2', 'tool_ellipse_axis', 'tool_tan_circle',
                  'tool_xline',
                  'tool_marker', 'tool_shaper', 'tool_blob', 'form_slot', 'form_ring', 'form_sector', 'form_gear',
                  'tool_sym_ox', 'tool_sym_oy', 'tool_sym_both', 'tool_sym_origin', 'sym_draw',
                  'sym_cyclic', 'arrow', 'tangents', 'note', 'point_xy'):
            g.add(A[k], big=k in ('tool_select', 'tool_rect', 'tool_circle', 'tool_ellipse'))
        from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox
        self.sides = QSpinBox()
        self.sides.setRange(3, 64)
        self.sides.setValue(6)
        self.sides.setPrefix(tr('Côtés '))
        self.sides.valueChanged.connect(lambda v: setattr(self.canvas, 'poly_sides', v))
        g.add_widget(self.sides)
        self.turns = QDoubleSpinBox()
        self.turns.setRange(0.25, 200)
        self.turns.setDecimals(2)
        self.turns.setSingleStep(0.5)
        self.turns.setPrefix(tr('Tours '))
        self.turns.setToolTip(tr('Nombre de tours de la spirale'))
        self.turns.setValue(float(self.settings.value('spirale/tours', 3.0)))
        self.canvas.spiral_turns = self.turns.value()

        def _turns(v):
            self.canvas.spiral_turns = v
            self.settings.setValue('spirale/tours', v)
        self.turns.valueChanged.connect(_turns)
        g.add_widget(self.turns)
        self.marker_size = QDoubleSpinBox()
        self.marker_size.setRange(0.1, 100)
        self.marker_size.setDecimals(2)
        self.marker_size.setPrefix(tr('Marqueur '))
        self.marker_size.setSuffix(' mm')
        self.marker_size.setToolTip(tr('Taille des marqueurs (croix de calage)'))
        self.marker_size.setValue(float(self.settings.value('marqueur/taille', 3.0)))
        self.canvas.marker_size = self.marker_size.value()

        def _marker(v):
            self.canvas.marker_size = v
            self.settings.setValue('marqueur/taille', v)
        self.marker_size.valueChanged.connect(_marker)
        g.add_widget(self.marker_size)
        from PySide6.QtWidgets import QSpinBox as _QSpinBox
        self.cyclic_n = _QSpinBox()
        self.cyclic_n.setRange(2, 72)
        self.cyclic_n.setValue(int(self.settings.value('symetrie/copies', 6)))
        self.cyclic_n.setPrefix(tr('Copies '))
        self.cyclic_n.setToolTip(tr('Symétrie cyclique : nombre de copies autour du centre'))
        self.cyclic_n.valueChanged.connect(self._cyclic_count)
        g.add_widget(self.cyclic_n)
        g = t.group(tr('Texte'))
        g.add(A['tool_text'])
        g.add(A['text_path'], big=False)
        g.add(A['text_arc'], big=False)
        g.add(A['text_box'], big=False)
        g.add(A['text_flow'], big=False)
        g.add(A['text_move_on_path'], big=False)
        g.add(A['char_map'], big=False)
        g.add(A['font_recognize'])                       # un grand bouton : il ouvre son panneau de colonne
        for k in ('fixed', 'prop', 'typo', 'tight_kern', 'tight'):
            g.add(A[f'spacing_{k}'], big=False)
        g.add(A['text_italic'], big=False)
        g.add(A['text_underline'], big=False)
        g.add(A['text_style_options'], big=False)
        g.add(A['text_letters'], big=False)
        g.add(A['tool_letters'], big=False)
        g.add(A['text_arcs'], big=False)
        g.add(A['text_columns'], big=False)
        g.add(A['text_table'], big=False)
        g.add(A['date_auto'], big=False)
        g.add(A['insert_variable'], big=False)
        g.add(A['variables'], big=False)
        g.add(A['variables_produce'], big=False)
        g.add(A['replace_font'], big=False)
        g.add(A['add_svg_font'], big=False)
        g.add(A['font_editor'], big=False)
        g.add(A['text_styles'], big=False)
        g.add(A['to_curves'], big=False)
        # casse, sens, ligne de base : onglet « Mise en forme » (textes sélectionnés)
        for k in ('spell_check', 'find_replace', 'typographic', 'text_merge'):
            g.add(A[k], big=False)
        g = t.group(tr('Mesure'))
        g.add(A['tool_dim'])
        g.add(A['tool_dim_arc'], big=False)
        g.add(A['tool_dim_jogged'], big=False)
        g.add(A['dim_jog_line'], big=False)
        g.add(A['gdt_frame'], big=False)
        g.add(A['dim_inspect'], big=False)
        g.add(A['dim_space'], big=False)
        g.add(A['tool_measure'], big=False)
        g.add(A['tool_measure_rect'], big=False)
        g.add(A['tool_measure_radius'], big=False)
        g.add(A['tool_measure_angle'], big=False)
        g = t.group(tr('Mode Point'))
        g.add(A['tool_node'])
        for k in ('node_delete', 'node_break', 'join', 'node_line', 'node_curve', 'node_on_curve',
                  'node_off_curve', 'node_smooth',
                  'node_symmetric', 'node_align_h', 'node_align_v', 'node_align_line', 'node_average', 'node_start',
                  'tool_start_point', 'node_refine',
                  'node_add', 'node_simplify', 'node_segment', 'node_arc', 'node_angle', 'tool_contour_move', 'node_project_v', 'node_project_h',
                  'node_project_perp'):
            g.add(A[k], big=False)
        g = t.group(tr('Modeler'))
        for k in ('tool_cut_portion', 'tool_contour_erase', 'tool_portion_segment', 'tool_portion_arc', 'tool_portion_curve',
                  'tool_portion_angle'):
            g.add(A[k], big=False)
        g = t.group(tr('Tronquer'))
        g.add(A['tool_trim'])
        g.add(A['tool_extend'])
        g.add(A['tool_extend_arc'], big=False)
        g.add(A['tool_boundary'])
        g.add(A['tool_fillet2'], big=False)
        g.add(A['tool_eraser'], big=False)
        g.add(A['tool_punchout'], big=False)
        g.add(A['punchout_options'], big=False)
        g.add(A['tool_chamfer2'], big=False)
        g = t.group(tr('Déformations'))
        for k in ('fx_zigzag', 'fx_roughen', 'fx_pucker', 'fx_twist', 'fx_scallop'):
            g.add(A[k], big=False)
        g = t.group(tr('Dessin technique'))
        for k in ('cad_divide', 'cad_measure', 'cad_lengthen', 'cad_change', 'cad_center_marks', 'tool_center_line',
                  'crop_marks'):
            g.add(A[k], big=False)
        g = t.group(tr('Symboles'))
        g.add(A['symbols'])
        g.add(A['library_big'], big=False)
        g.add(A['save_symbol'])
        g = t.group(tr('Métiers'))
        g.add(A['barcode'])
        g.add(A['code_plate'], big=False)                # galbe et lissage : onglet 3D
        g.add(A['texture_create'], big=False)
        g.add(A['trace'])
        g.add(A['image_edit'], big=False)
        for k in ('image_panel', 'image_compare', 'image_fit', 'image_gap', 'image_crop'):     # image sous les contours (19/12)
            g.add(A[k], big=False)
        g.add(A['hatch'])
        g.add(A['scribble'], big=False)
        for k in ('braille', 'halftone', 'dial', 'graduation', 'holes', 'stamp', 'equation_curve', 'guilloche'):
            g.add(A[k], big=False)
        t = r.add_tab(tr('Opérations'))
        g = t.group(tr('Booléens'))
        for k in ('bool_union', 'bool_intersect', 'bool_difference', 'bool_xor'):
            g.add(A[k])
        for k in ('pf_divide', 'pf_trim', 'pf_merge', 'pf_crop', 'pf_minus_back', 'tool_shape_builder'):
            g.add(A[k], big=False)
        g = t.group(tr('Contours'))
        for k in ('offset', 'clip', 'fit_frame', 'punch', 'knife'):
            g.add(A[k])
        for k in ('shadow', 'envelope', 'envelope_curves', 'bend_path', 'double_line', 'dash_convert', 'fillet', 'chamfer', 'tool_corners',
                  'tool_liquify', 'liquify_options', 'blend',
                  'blend_curve',
                  'stroke',
                  'var_stroke', 'tool_width', 'nib_stroke', 'normalize', 'remove_loops', 'overkill', 'to_arcs', 'approximate', 'smooth_curve',
                  'tool_smooth', 'segment'):
            g.add(A[k], big=False)
        g = t.group(tr('Transformation'))
        for k in ('mirror_h', 'mirror_v', 'rot90'):
            g.add(A[k])
        for k in ('mirror_axis', 'rot-90', 'rot_free', 'rotate_mouse', 'move_by', 'transform_again', 'transform_again_copy',
                  'transform_each', 'tool_axis_v', 'tool_axis_h', 'tool_align_points',
                  'tool_stretch', 'tool_scale_ref', 'tool_rotate_ref', 'bbox_frame', 'bbox_frame_options'):
            g.add(A[k], big=False)
        g = t.group(tr('Alignement'))
        for k in ('align_left', 'align_hcenter', 'align_right', 'align_top', 'align_vcenter',
                  'align_bottom', 'align_center', 'align_left_out', 'align_right_out', 'align_top_out', 'align_bottom_out',
                  'center_plate', 'center_origin', 'center_plate_h', 'center_plate_v', 'align_plate_left',
                  'align_plate_right', 'align_plate_top', 'align_plate_bottom', 'distribute_h', 'distribute_v', 'distribute_hc',
                  'distribute_vc', 'space_h', 'space_v', 'same_w', 'same_h', 'same_both'):
            g.add(A[k], big=False)
        g = t.group(tr('Contours'))
        for k in ('close_contour', 'open_contour', 'reverse', 'dedupe', 'remove_dup_points', 'remove_aligned',
                  'to_circles', 'convert_curves', 'chain', 'explode', 'remove_contours'):
            g.add(A[k], big=False)
        g = t.group(tr('Duplication'))
        g.add(A['duplicate'])
        for k in ('link_copy', 'link_cut', 'link_master'):
            g.add(A[k], big=False)
        g.add(A['duplicate_scaled'], big=False)
        g.add(A['tool_dup_free'], big=False)
        g.add(A['dup_linear'], big=False)
        g.add(A['dup_circular'], big=False)
        g.add(A['interpolate'], big=False)
        g.add(A['fill_plate'], big=False)
        g.add(A['nesting'], big=False)
        g.add(A['copy_nest'], big=False)
        g.add(A['nest_into'], big=False)
        g.add(A['copy_into_shape'], big=False)
        g.add(A['plate_remnant'], big=False)
        g.add(A['scrap_lines'], big=False)
        g.add(A['nest_report'], big=False)
        g.add(A['marquetry'], big=False)
        g.add(A['leds'], big=False)
        g.add(A['shape_script'], big=False)
        g.add(A['sketch_edit'], big=False)
        g.add(A['perforate'], big=False)
        g = t.group(tr('Mesure'))
        g.add(A['check'])
        g.add(A['purge'], big=False)
        for k in ('perimeter', 'area', 'cad_massprop', 'smart_dims', 'quick_dims'):   # dimensions : Edition
            g.add(A[k], big=False)
        # CAD en 3D (l'ancien onglet 3D, l'ancien TypeArt : reliefs, cartes de hauteurs, vues 3D), à côté de celle de la 2D
        t = r.insert_tab(next(i for i in range(r.count()) if r.page(i) is cad2d) + 1, tr('CAO 3D'))
        t.setProperty('vd_cad', '3d')
        g = t.group(tr('Vues 3D'))                       # 3D : onglet Vue ; pièce placée, parcours : FAO 3D
        for k in ('view_engraver', 'view_iso', 'view_yz', 'view_zx', 'view_light', 'anim_3d',
                  'v3d_origin'):                         # Origine (3D) : le trièdre de la vue 3D (12/12 soir)
            g.add(A[k], big=False)
        g = t.group(tr('Création'))
        g.add(A['galbe'])
        g.add(A['typeart_sweep'])
        for k in ('typeart_dome', 'typeart_extrude', 'typeart_revolution', 'typeart_plane', 'typeart_sweep_two',
                  'relief_prism', 'relief_warp'):
            g.add(A[k], big=False)
        g.add(A['cam3d_faces2d'], big=False)            # faces → calques 2D (`ui.face2d_cmd`)
        g = t.group(tr('Combinaison'))
        from ...core.galbe import MODES as _GM2
        for mk, _l in _GM2:
            g.add(A[f'typeart_mode_{mk}'], big=False)
        g.add(A['typeart_mode_limit'], big=False)
        g.add(A['relief_merge'], big=False)
        g.add(A['tool_relief_probe'], big=False)
        g = t.group(tr('Retouches'))
        g.add(A['galbe_smooth'])
        for k in ('relief_z_align', 'relief_dynamic', 'relief_volume', 'relief_invert', 'relief_slice',
                  'relief_raise', 'relief_basrelief', 'relief_fill', 'relief_border', 'relief_facets', 'relief_keep',
                  'relief_extract',
                  'relief_slices', 'relief_place', 'relief_wrap', 'relief_level',
                  'relief_punch', 'relief_tool',
                  'relief_seamless'):
            g.add(A[k], big=False)
        g = t.group(tr('SculptArt'))
        g.add(A['tool_sculpt'])
        g.add(A['sculpt_brush'], big=False)
        g = t.group(tr('Textures'))
        for k in ('relief_photo', 'relief_model3d', 'relief_primitive', 'relief_revolution', 'relief_bilinear',
                  'relief_fractal',
                  'relief_weave',
                  'relief_tile'):
            g.add(A[k], big=False)
        g = t.group(tr('Duplication'))
        for k in ('relief_copy_linear', 'relief_copy_circular', 'relief_copy_curve'):
            g.add(A[k], big=False)
        g = t.group(tr('Usinage'))
        for k in ('cam_new_relief', 'cam_new_gamme_relief', 'cam_new_finition'):
            if k in A:
                g.add(A[k], big=False)
        t = r.add_tab(tr('Design 3D'))                   # volumes (maillages), rangés comme SolidCraft
        t.setProperty('vd_3d', True)                     # en 3D seulement, comme CAO 3D (`_cad_tabs`, 12/12)
        for title, big, small in self.DESIGN3D_GROUPS:
            g = t.group(tr(title))
            for k in big:
                g.add(A[k])
            for k in small:
                g.add(A[k], big=False)
        t = r.add_tab(tr('Design STEP'))                 # pièces STEP en vraies faces (core.stepgen)
        t.setProperty('vd_3d', True)
        g = t.group(tr('Générateurs'))
        g.add(A['stepgen'])
        for k in ('visserie', 'transmission', 'brut', 'moule', 'bridage'):
            g.add(A[f'stepgen_{k}'], big=False)
        g.add(A['stepgen_edit'], big=False)
        g.add(A['stepgen_drawing'], big=False)
        g.add(A['stepgen_turned'], big=False)
        g = t.group(tr('Sélection 3D'))
        for k in ('cam3d_pick_faces', 'step_similar', 'step_parallel', 'step_coaxial', 'step_tangent',
                  'step_body_faces', 'step_invert', 'step_measure', 'cam3d_clear'):   # clic et effacer : FAO 3D
            g.add(A[k], big=False)
        g = t.group(tr('Modifier un STEP'))
        g.add(A['step_bodies'])
        g.add(A['step_combine'], big=False)
        g.add(A['step_pattern'], big=False)
        g.add(A['step_screw'], big=False)
        g.add(A['step_part_hole'], big=False)
        g = t.group(tr('Dépôt STEP'))
        g.add(A['step_depot'])
        g.add(A['step_depot_folder'], big=False)
        t = r.add_tab(tr('Aide'))
        g = t.group(tr('VectorDrive'))
        g.add(A['guide'])
        g.add(A['about'])
        g.add(A['update'])
        g.add(A['news'])
        g.add(A['command_search'])                       # l'auteur et son adresse : dans À propos seulement (15/11)
        # ordre : onglets de gauche, FAO 2D et FAO 3D les derniers (les onglets ajoutés ensuite, de plugins ou
        # contextuels, se placent avant FAO 2D) ; Options et Aide tout à droite
        pages = {r.tabText(i): r.widget(i) for i in range(r.count())}
        for title in ('FAO 2D', 'FAO 3D', 'FAO laser', 'Options', 'Aide'):
            if tr(title) in pages:                       # « FAO laser » : seulement avec une machine laser
                r.tabBar().moveTab(r.indexOf(pages[tr(title)]), r.count() - 1)
        r.last_left = self._vd_last_left = pages[tr('FAO 2D')]
        r.set_right(r.indexOf(pages[tr('Options')]), rank=0)
        r.set_right(r.indexOf(pages[tr('Aide')]), rank=1)
        pages[tr('Aide')].setProperty('ribbon_both', True)     # aussi dans la disposition TypeEdit 13
        pages[tr('Fichier')].setProperty('ribbon_both', True)  # bandeau Fichier complet, dans les deux
        for title, name in self.VD_TAB_NAMES:            # le nom interne de chaque onglet (round 1164) : celui
            if tr(title) in pages:                       # de son bouton dans l'onglet « VectorDrive » de TypeEdit 13
                r.page(r.indexOf(pages[tr(title)])).setProperty('vd_tab_name', name)
        for i in range(r.count()):                       # les deux CAD (même titre) : par leur vue
            if r.page(i) is not None and r.page(i).property('vd_cad'):
                r.page(i).setProperty('vd_tab_name', 'cad' + str(r.page(i).property('vd_cad')))
        self.file_page = pages[tr('Fichier')]
        r.setCurrentIndex(r.indexOf(pages[tr('CAD')]))
        self._plugin_ribbon(r)
        # onglet contextuel : mise en forme des textes sélectionnés
        from ..textbar import TextFormat
        self.text_tab_title = tr('Mise en forme')
        self.textbar = TextFormat(self, r.add_tab(self.text_tab_title))
        r.setTabVisible(next(i for i in range(r.count()) if r.tabText(i) == self.text_tab_title), False)
        r.finalize()
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # onglets des documents : dans la rangée des onglets du ruban, entre FAO
        # et Options (pas de rangée en plus : la fenêtre garde sa hauteur)
        from ..doctabs import DocTabBar
        self.doc_bar = DocTabBar(r)
        self.doc_bar.newRequested.connect(self.new_document)
        self.doc_bar.closeRequested.connect(lambda i: self.close_tab(i))
        self.doc_bar.tabSelected.connect(self.switch_tab)
        self.doc_bar.tabMoved.connect(self._tab_moved)
        self.doc_bar.renameRequested.connect(lambda i: self._rename_later(i))
        self.doc_bar.released.connect(self._tabs_released)
        self.doc_bar.menuRequested.connect(self.doc_tab_menu)
        r.set_doc_bar(self.doc_bar)
        lay.addWidget(r)
        self.setMenuWidget(w)

    def _build_status(self) -> None:
        sb = self.statusBar()
        self.lbl_sel = QLabel('')
        self.lbl_pos = QLabel(tr('X: — Y: — mm'))
        from ...core.snap import LABELS as _SNAP_LABELS  # la nature du point accroché tient à côté, sans à-coups
        self.lbl_pos.setMinimumWidth(self.lbl_pos.fontMetrics().horizontalAdvance(
            'X: -9999.999  Y: -9999.999 mm  ⌖ ' + max((tr(v) for v in _SNAP_LABELS.values()), key=len)) + 12)
        self.lbl_view = QLabel(tr('Vue XY'))
        self.lbl_snap = QLabel('')
        self.lbl_layer = QLabel('')
        sb.addPermanentWidget(self.lbl_sel)               # (pas étirée : elle couvrait les messages, 19/12)
        sb.addPermanentWidget(self.lbl_layer)
        sb.addPermanentWidget(self.lbl_snap)
        sb.addPermanentWidget(self.lbl_pos)
        sb.addPermanentWidget(self.lbl_view)
        self.lbl_work = QLabel('')
        self.lbl_work.setToolTip(tr('Temps passé sur ce document'))
        sb.addPermanentWidget(self.lbl_work)
        import time
        self._work_last = time.monotonic()                # dernière action (le compteur s'arrête 5 min après)
        self._work_tick_at = self._work_last
        self._work_timer = QTimer(self)
        self._work_timer.setInterval(15000)
        self._work_timer.timeout.connect(self.work_tick)
        self._work_timer.start()
        on = self.settings.value('vue/compteur', 'false') in (True, 'true')
        self.A['work_time'].setChecked(on)
        self._toggle_work_time(on)
        from .. import cam_panel as _cp
        _cp.COLOUR_BLIND['on'] = self.settings.value('vue/daltonien', 'false') in (True, 'true')
        self.A['colour_blind'].setChecked(_cp.COLOUR_BLIND['on'])
        self.canvas.intuitive_snap = self.settings.value('accrochage/intuitif', 'false') in (True, 'true')
        self.A['snap_intuitive'].setChecked(self.canvas.intuitive_snap)
        for which in ('starts', 'nodes'):                 # points de départ / de contrôle affichés
            on = self.settings.value(f'vue/points_{which}', 'false') in (True, 'true')
            self.A['show_' + which].setChecked(on)
            setattr(self.canvas, 'show_' + which, on)
        on = self.settings.value('vue/sens_numeros', 'true') not in (False, 'false')   # numéros de Ctrl+7
        self._check_quietly('direction_numbers', on)
        self.canvas.show_order_numbers = on
