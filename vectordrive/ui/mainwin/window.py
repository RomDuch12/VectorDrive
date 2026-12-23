"""Fenêtre principale : fenêtre : thème, plein écran, géométrie retenue.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `WindowMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction

from ..icons import icon
from ...i18n import tr


class WindowMixin:
    """Méthodes de la fenêtre principale : fenêtre : thème, plein écran, géométrie retenue."""

    # --- thème ----------------------------------------------------------------
    def set_dark(self, on: bool) -> None:
        """Thème sombre ou clair préféré (F10 > Apparence), tout de suite."""
        from ..options import value
        key = value(self.settings, 'vue/theme_sombre' if on else 'vue/theme_clair')
        self.set_theme(key or ('sombre' if on else 'clair'))

    def set_theme(self, key: str) -> None:
        """Applique le thème `key` (ou « systeme ») tout de suite : palette,
        styles, icônes, plan de travail, règles ; le réglage est gardé."""
        from PySide6.QtWidgets import QApplication
        from ..theme import apply_theme
        self.settings.setValue('vue/theme', key)
        apply_theme(QApplication.instance(), key, self.settings)
        self._refresh_theme()

    def _refresh_theme(self) -> None:
        from ..rulers import Ruler
        from ..theme import current
        self._apply_style()
        cols = getattr(self, 'columns', None)
        if cols is not None:
            cols.dress_tabs(refresh=True)                # les icônes des onglets de panneaux : l'encre du thème
        from PySide6.QtCore import QTimer               # les icônes des commandes (750, 0,3 s à dessiner la première
        QTimer.singleShot(0, self, lambda: self._refresh_theme_icons())     # fois) : juste après, pas dans le même gel
        act = self.A['theme_dark']
        act.blockSignals(True)
        act.setChecked(current().dark)
        act.blockSignals(False)
        self.layers_panel.refresh()
        self.canvas.invalidate()
        for r in self.findChildren(Ruler):
            r.update()
        self._apply_ribbon_options()
        self.apply_ribbon_layout()

    def _refresh_theme_icons(self) -> None:
        """Les icônes des commandes à l'encre du thème appliqué (`_refresh_theme`, au retour à la boucle d'évènements :
        la bascule de thème d'un gros dessin gelait l'interface 1 à 1,5 s d'un bloc ; en deux temps, moins de 1 s)."""
        for a in self.findChildren(QAction):
            name = a.property('vd_icon')
            if name:
                a.setIcon(icon(name))
            elif a.property('vd_badge'):                 # un bouton IA : son icône marquée, à l'encre du thème
                from ..assistant_buttons import badge_icon
                a.setIcon(badge_icon(a.property('vd_badge')))

    def _apply_style(self) -> None:
        """Feuille de style du thème (ruban, panneaux, barre d'état)."""
        from .. import themes as T
        from ..options import value
        from ..theme import current
        from .. import column_tabs as CT
        st = self.settings
        self.setStyleSheet(T.stylesheet(current(), density=value(st, 'vue/densite'), radius=value(st, 'vue/arrondi'),
                                        captions=value(st, 'vue/legendes'))
                           + CT.sheet(current(), CT.percent(st), value(st, 'vue/densite'), CT.base_points()))

    def _apply_ribbon_options(self) -> None:
        from .. import words
        from ..options import value
        from ..ribbon import ICON_SIZES
        st = self.settings
        words.set_short(value(st, words.KEY))              # avant le ruban : ses boutons les écrivent
        big, small = ICON_SIZES.get(value(st, 'vue/ruban_icones'), ICON_SIZES['normales'])
        self.ribbon.configure(big=big, small=small, labels=value(st, 'vue/ruban_libelles'),
                              captions=value(st, 'vue/legendes') != 'aucune')
        self.ribbon.set_collapsed(value(st, 'vue/ruban_reduit'))
        if getattr(self, 'panel3d', None) is not None:
            self.panel3d.restyle()                         # la barre de la vue 3D : mêmes libellés, encre du thème
        act = self.A['ribbon_collapse']
        act.blockSignals(True)
        act.setChecked(self.ribbon.collapsed)
        act.blockSignals(False)

    def _set_ribbon_collapsed(self, on: bool) -> None:
        self.settings.setValue('vue/ruban_reduit', bool(on))
        self.ribbon.set_collapsed(on)

    def _ribbon_collapsed(self, on: bool) -> None:
        self.settings.setValue('vue/ruban_reduit', bool(on))
        act = self.A['ribbon_collapse']
        act.blockSignals(True)
        act.setChecked(on)
        act.blockSignals(False)

    def _system_scheme_changed(self, *_a) -> None:
        if str(self.settings.value('vue/theme', '')) == 'systeme':
            self.set_theme('systeme')

    def _fill_theme_menu(self, menu) -> None:
        """Menu Thème : clairs, sombres, des plugins, les miens ; suivre le système."""
        from PySide6.QtGui import QActionGroup
        from .. import themes as T
        from ..theme_editor import swatch_icon
        menu.clear()
        cur = str(self.settings.value('vue/theme', T.DEFAULT_KEY) or T.DEFAULT_KEY)
        group = QActionGroup(menu)
        allt = T.all_themes()
        sections = [(tr('Thèmes clairs'), [t for t in allt.values() if not t.dark and t.source in ('intégré', 'TypeEdit')]),
                    (tr('Thèmes sombres'), [t for t in allt.values() if t.dark and t.source in ('intégré', 'TypeEdit')]),
                    (tr('Thèmes des plugins'), [t for t in allt.values() if t.source == 'plugin']),
                    (tr('Mes thèmes'), [t for t in allt.values() if t.source == 'utilisateur'])]
        for title, items in sections:
            if not items:
                continue
            menu.addSection(title)
            for t in items:
                act = menu.addAction(swatch_icon(t), tr(t.name))
                act.setCheckable(True)
                act.setChecked(t.key == cur)
                act.setData(t.key)
                group.addAction(act)
                act.triggered.connect(lambda _=False, k=t.key: self.set_theme(k))
        menu.addSeparator()
        act = menu.addAction(tr('Suivre le thème du système (clair ou sombre)'))
        act.setCheckable(True)
        act.setChecked(cur == 'systeme')
        act.setData('systeme')
        group.addAction(act)
        act.triggered.connect(lambda _=False: self.set_theme('systeme'))
        menu.addAction(self.A['theme_editor'])

    def _popup_theme_menu(self) -> None:
        from PySide6.QtGui import QCursor
        self.theme_menu.popup(QCursor.pos())

    def theme_editor(self, exec_dialog: bool = True):
        from ..theme_editor import ThemeEditor
        dlg = ThemeEditor(self)
        if exec_dialog:
            dlg.exec()
        return dlg
        for w in (self.ruler_h, self.ruler_v):
            w.update()

    def set_full_screen(self, on: bool) -> bool:
        """Plein écran (F12, ou Maj+F11) ou retour à la fenêtre agrandie ; retenu. Barre des tâches gardée
        (option) : la fenêtre sans cadre sur la zone de travail de l'écran."""
        if on:
            self.remember_window()                       # la fenêtre d'avant : rendue en quittant le plein écran
            self._enter_full_screen()
        else:
            self._leave_full_screen()
            if self.restore_last_window():
                self.show()                              # à sa place et sa taille d'avant (agrandie si elle l'était)
            else:
                self.showMaximized()
            self.raise_()
            self.activateWindow()
        self.settings.setValue('fenetre/plein_ecran', bool(on))
        self._check_quietly('full_screen', bool(on))
        return bool(on)

    def _window_actions(self) -> tuple:
        """(Réduire, Fenêtre, Fermer) : les boutons que la barre de titre ne porte plus en plein écran. Leur texte est
        leur signe ; ce qu'ils font est dans leur bulle."""
        got = self.__dict__.get('_window_acts')
        if got is None:
            from PySide6.QtGui import QAction
            got = []
            for sign, tip, slot in (('—', tr('Réduire VectorDrive dans la barre des tâches'),
                                     lambda: self.showMinimized()),
                                    ('❐', tr('Quitter le plein écran : la fenêtre (F12 passe à l\'état suivant)'),
                                     lambda: self.set_full_screen(False)),
                                    ('✕', tr('Fermer VectorDrive'), lambda: self.close())):
                act = QAction(sign, self)
                act.setToolTip(tip)
                act.triggered.connect(lambda _on=False, f=slot: f())
                got.append(act)
            self._window_acts = got = tuple(got)
        return got

    def _sync_window_buttons(self) -> None:
        r = getattr(self, 'ribbon', None)
        if r is not None:
            r.show_window_buttons(self.is_full_screen())

    def cycle_full_screen(self) -> str:
        """F12 (ou Maj+F11), appuis successifs : plein écran, puis plein écran avec la barre des tâches de Windows,
        puis la fenêtre ; rend l'état obtenu : 'full', 'taskbar' ou 'window'."""
        if not self.is_full_screen():
            self.set_keep_taskbar(False)
            self.set_full_screen(True)
            return 'full'
        if not self.keeps_taskbar():
            self.set_keep_taskbar(True)                  # repris aussitôt, la barre gardée
            self._check_quietly('full_screen', True)
            return 'taskbar'
        self.set_full_screen(False)
        return 'window'

    #: plein écran en gardant la barre des tâches de Windows
    TASKBAR_KEY = 'fenetre/plein_ecran_barre'

    #: taille minimale de la fenêtre (px) : petite, pour qu'elle tienne dans tout écran
    MIN_WINDOW = (640, 480)

    def keeps_taskbar(self) -> bool:
        return self.settings.value(self.TASKBAR_KEY, 'false') in (True, 'true')

    def set_keep_taskbar(self, on: bool) -> bool:
        """Plein écran en gardant la barre des tâches (ou non) ; retenu, et repris aussitôt en plein écran."""
        self.settings.setValue(self.TASKBAR_KEY, bool(on))
        self._check_quietly('full_screen_taskbar', bool(on))
        if self.is_full_screen():
            self._enter_full_screen()                    # déjà sans cadre : seule sa place change
        return bool(on)

    def is_full_screen(self) -> bool:
        """En plein écran, la barre des tâches gardée ou non."""
        return bool(self.full_screen_mode())

    def full_screen_mode(self) -> str:
        """'' (la fenêtre), 'full' (tout l'écran) ou 'taskbar' (la barre des tâches de Windows gardée). Tenu ici,
        pas déduit de Qt : les deux pleins écrans sont la fenêtre sans cadre, posée par nous."""
        return getattr(self, '_full_mode', '')

    def _full_screen_rect(self):
        """Où poser la fenêtre : tout l'écran, ou sa zone de travail quand la barre des tâches est gardée."""
        from PySide6.QtWidgets import QApplication
        screen = self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry() if self.keeps_taskbar() else screen.geometry()

    def _enter_full_screen(self) -> None:
        """Plein écran, ou changement de plein écran : la fenêtre sans cadre sur tout l'écran (Windows passe alors
        sa barre des tâches dessous) ou sur la zone de travail. Pas `showFullScreen` : avec le liseré qu'on lui
        posait pour la vue 3D, Qt ne se croyait plus en plein écran et F12 ne bouclait pas."""
        if not self.is_full_screen():
            if self.isFullScreen():
                self.showNormal()
            self.setWindowState(Qt.WindowState.WindowNoState)
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)   # la fenêtre est cachée : montrée plus bas
        self._full_mode = 'taskbar' if self.keeps_taskbar() else 'full'
        self.setGeometry(self._full_screen_rect())
        self.show()
        self._frame_full_screen()                        # une fois la fenêtre montrée : son style natif est posé
        self.raise_()
        self.activateWindow()                            # l'appui suivant sur F12 doit lui arriver
        self._watch_screen()
        self._sync_window_buttons()

    def _leave_full_screen(self) -> None:
        if self.is_full_screen():
            self._full_mode = ''
            self._frame_full_screen()
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, False)
        elif self.isFullScreen():
            self.showNormal()
        self._sync_window_buttons()

    def _watch_screen(self) -> None:
        """L'écran change de taille (résolution, barre des tâches déplacée) : le plein écran le suit."""
        screen = self.screen()
        seen = self.__dict__.setdefault('_watched_screens', [])
        if screen is None or any(s is screen for s in seen):
            return
        seen.append(screen)
        screen.geometryChanged.connect(self._refit_full_screen)
        screen.availableGeometryChanged.connect(self._refit_full_screen)

    def _refit_full_screen(self, *_a) -> None:
        if self.is_full_screen() and not self.isMinimized():
            self.setGeometry(self._full_screen_rect())

    def full_screen_holds(self) -> bool:
        """En plein écran, la fenêtre est bien là où elle doit être (tout l'écran, ou sa zone de travail)."""
        return not self.is_full_screen() or self.isMinimized() or self.geometry() == self._full_screen_rect()

    def _hold_full_screen(self) -> None:
        """Quelque chose a déplacé ou retaillé la fenêtre en plein écran (un panneau trop haut, une mise en page) :
        elle reprend sa place au prochain tour de la boucle d'événements — une fois, pas en boucle."""
        if self.full_screen_holds() or getattr(self, '_holding', False):
            return
        self._holding = True

        def back():
            self._holding = False
            if not self.full_screen_holds():
                self.setGeometry(self._full_screen_rect())
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, back)

    def _frame_full_screen(self) -> None:
        """Le liseré d'un pixel quand la fenêtre couvre tout l'écran ; retiré dans les autres états."""
        if self.full_screen_mode() == 'full':
            done = self._border_in_full_screen()
        else:
            from .. import winborder
            winborder.set_border(self, False)
            done = False
        # le liseré prend un pixel de chaque côté à la surface, que Qt croit toujours entière : deux pixels de marge
        # à droite et en bas, pour que rien ne soit coupé
        self.setContentsMargins(0, 0, 2 if done else 0, 2 if done else 0)

    def _border_in_full_screen(self) -> bool:
        """Windows : un liseré d'un pixel autour de la fenêtre qui couvre tout l'écran — sa surface, vue 3D OpenGL
        comprise, fait alors un pixel de moins que l'écran de chaque côté. Sans lui elle passerait en plein écran
        exclusif : l'image clignote, menus et bulles paraissent mal. Qt retire toute bordure d'une fenêtre sans
        cadre : `ui.winborder` la lui rend. Rend vrai si c'est fait (faux hors de Windows)."""
        from .. import winborder
        return winborder.set_border(self, True)

    def wants_full_screen(self) -> bool:
        """Plein écran au lancement : comme la dernière fois ; d'office tant que rien n'est retenu."""
        return self.settings.value('fenetre/plein_ecran', 'true') in (True, 'true')

    #: place et taille de la dernière fenêtre (hors plein écran), pour tout nouveau lancement
    GEOMETRY_KEY = 'fenetre/geometrie'

    def remember_window(self) -> bool:
        """Retient la fenêtre telle qu'elle est — sa place, sa taille, agrandie ou non. Pas en plein écran (c'est la
        fenêtre d'avant qui compte), ni réduite, ni avant d'avoir été montrée."""
        if self.is_full_screen() or self.isMinimized() or not self.isVisible():
            return False
        self.settings.setValue(self.GEOMETRY_KEY, bytes(self.saveGeometry().toBase64()).decode('ascii'))
        return True

    def restore_last_window(self) -> bool:
        """Remet la fenêtre à sa place et sa taille retenues (à faire avant de la montrer) ; faux : rien de retenu."""
        from PySide6.QtCore import QByteArray
        raw = str(self.settings.value(self.GEOMETRY_KEY, '') or '')
        try:
            return bool(raw) and bool(self.restoreGeometry(QByteArray.fromBase64(raw.encode('ascii'))))
        except (ValueError, TypeError):
            return False

    def show_at_start(self, session: bool = False) -> str:
        """Montre la fenêtre au lancement : en plein écran s'il l'était la dernière fois — ou si rien n'est retenu,
        c'est l'état d'office, avec la barre des tâches visible —, sinon à sa place et sa taille de la dernière fois
        (celles de la session, sinon celles retenues à la fermeture), sinon agrandie. Rend 'full', 'taskbar',
        'window' ou 'maximized'."""
        if not self.settings.contains('fenetre/plein_ecran') and not self.settings.contains(self.TASKBAR_KEY):
            self.set_keep_taskbar(True)                  # tout premier démarrage : la barre des tâches reste visible
        if self.wants_full_screen():
            if session:
                self.restore_panels()                    # les panneaux de la session (le plein écran prend la place)
            self.set_full_screen(True)
            return self.full_screen_mode()
        if (session and self.restore_window()) or self.restore_last_window():
            self.show()
            return 'window'
        self.showMaximized()
        return 'maximized'

    def toggle_overlay(self, which: str, on: bool | None = None) -> bool:
        """Fenêtre FAO (« paths » : outils, opérations et parcours ;
        « palette » : créer un parcours) en plein écran translucide, ou de
        retour à sa place ; rend l'état obtenu."""
        ov = self.overlays[which]
        return ov.set_active(not ov.active if on is None else on)
