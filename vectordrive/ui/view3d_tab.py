"""Onglet de ruban « Vue 3D » (demande du 20/12 : « Mode 3D : le canva3D est trop chargé […] migrer tout ce qui s'est
ajouté dans un nouveau ruban-onglet "vue 3D" seulement visible en mode 3D »).

En 3D, la vue occupe toute la place du dessin 2D. Ce qui l'entourait est ici :
- l'onglet `View3DTab` : vues, affichage, relief et coupe, lecture, outils. Ses boutons sont des commandes comme les
  autres (`A['v3d_…']` : favoris, clic droit, recherche, F10, assistant) ; ses listes et curseurs reflètent ceux du
  panneau de la vue (`Panel3D`), qui gardent l'état et font le travail ;
- les listes « Éléments » et « Usinages » : deux panneaux de colonne (`DOCKS`), masqués tant qu'on ne les demande pas,
  jamais montrés en 2D.

L'onglet se choisit au passage en 3D ; au retour en 2D, celui d'où l'on venait revient. Ruban plié, onglet masqué par
l'utilisateur, panneau 3D hors de la fenêtre principale : la vue reprend sa barre compacte (`Panel3D.set_hosted`)."""
from __future__ import annotations

from PySide6.QtCore import QObject, QSize, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox, QHBoxLayout, QLabel, QSlider,
                               QToolButton, QWidget)

from ..i18n import tr
from .icons import icon

#: les deux listes : sorte → (nom du panneau de colonne, réglage « montrée », sa commande, sa colonne d'office)
DOCKS = {'elements': ('vue3d_elements', 'vue3d/elements', 'v3d_elements', 'gauche'),
         'ops': ('vue3d_usinages', 'vue3d/usinages', 'cam3d_ops_list', 'droite')}
#: commandes de la lecture → commande de `Player`
PLAY = {'v3d_first': 'debut', 'v3d_prev': 'arriere', 'v3d_play': 'lecture', 'v3d_next': 'avant', 'v3d_last': 'fin'}


def elements() -> tuple:
    """Les éléments de la vue 3D, dans l'ordre : (clé, icône, libellé, bulle)."""
    return (('matiere', 'v3d_matter', tr('Pièce'),
             tr('La pièce : le modèle 3D, ses volumes, ou la matière usinée (surface du relief)')),
            ('plaque', 'v3d_stock', tr('Plaque'),
             tr('Plaque de travail (bloc de matière, ses arêtes en filaire) : décocher pour ne voir que les '
                'trajectoires et la surface usinée')),
            ('parcours', 'v3d_paths', tr('Trajectoires'),
             tr('Les trajectoires : le calque Trajectoires du dessin, en 2D et en 3D ; chaque parcours a sa '
                'case dans la liste Éléments (son œil)')),
            ('rapides', 'v3d_rapids', tr('Rapides'),
             tr('Déplacements rapides des parcours (en pointillé gris, comme les approches et les liaisons '
                'au-dessus du brut)')),
            ('outil', 'v3d_tool', tr('Outil'), tr('L’outil à sa place pendant la lecture des parcours')),
            ('grille', 'grid', tr('Grille'), tr('Grille au sol sous la pièce (pas affiché en haut à gauche)')),
            ('triedre', 'v3d_triad', tr('Trièdre'), tr('Trièdre des axes X, Y, Z en bas à gauche')),
            ('origine', 'v3d_origin', tr('Origine'),
             tr('L’origine du programme (X0 Y0 Z0) dans la vue : un rond, une croix et ses axes X, Y, Z ; pièce '
                '3D : Z0 en haut de la pièce')),
            ('cotes', 'v3d_dims', tr('Cotes'),
             tr('Cotes de la pièce (X × Y × Z) et légende des parcours, en surimpression')))


def _buttons() -> tuple:
    """Les commandes neuves qui pressent un bouton du panneau de la vue : (commande, bouton de `Panel3D.icon_buttons`,
    icône, libellé, touche, cochable, bulle)."""
    xray = tr('Matière et modèle 3D translucides : les parcours (et le dessin) se voient au travers — 0 : opaque')
    return (('v3d_top', 'v3d_top', 'v3d_top', tr('Dessus'), '7', False, tr('La vue 3D, de dessus')),
            ('v3d_front', 'v3d_front', 'v3d_front', tr('Face'), '1', False, tr('La vue 3D, de face')),
            ('v3d_side', 'v3d_side', 'v3d_side', tr('Côté'), '3', False, tr('La vue 3D, de côté')),
            ('v3d_fit', 'zoom_fit', 'zoom_fit', tr('Tout voir'), 'F', False, tr('Cadrer toute la pièce')),
            ('v3d_ortho', 'v3d_ortho', 'v3d_ortho', tr('Orthogonale'), 'O, 5', True,
             tr('Projection sans perspective : les cotes se lisent à l\'écran')),
            ('v3d_wire', 'v3d_wire', 'v3d_wire', tr('Filaire'), '', True, tr('Filaire (arêtes, parcours)')),
            ('v3d_shaded', 'v3d_shaded', 'v3d_shaded', tr('Ombré'), '', True,
             tr('La pièce et la matière en faces ombrées')),
            ('v3d_edges', 'v3d_edges', 'v3d_edges', tr('Arêtes'), '', True, tr('Ombré et arêtes')),
            ('v3d_xray', 'v3d_xray', 'v3d_xray', tr('Transparence'), '', True, xray),
            ('v3d_refresh', 'refresh', 'zoom_fit', tr('Recalculer'), '', False,
             tr('La vue 3D refaite d’après le dessin et les parcours')),
            ('v3d_image', 'v3d_image', 'v3d_image', tr('Image…'), '', False,
             tr('Enregistrer la vue 3D en image (PNG, JPEG)')))


# --- commandes ------------------------------------------------------------------------------------------------------
def actions(win, a) -> None:
    """Les commandes de l'onglet (`a` : `MainWindow._act`). Leur nom dit « (3D) » dans la recherche et F10 ; leur
    bouton du ruban, le libellé court d'avant."""
    from PySide6.QtGui import QActionGroup
    from .view3d import ELEMENTS_DEFAULT

    def add(key, short, slot, ic, checkable, tip):
        act = a(key, tr('{0} (3D)').format(short), slot, None, ic, checkable=checkable, tip=tip)
        act.setIconText(short)                           # comme cam3d_measure : Qt remet iconText au bouton
        act.setProperty('ribbon_text', short)
        return act

    def check(key, on=True):
        was = win.A[key].blockSignals(True)
        win.A[key].setChecked(on)
        win.A[key].blockSignals(was)

    for key, button, ic, label, keys, checkable, tip in _buttons():
        slot = (lambda on, b=button: _press(win, b, on)) if checkable else (lambda b=button: _press(win, b))
        add(key, label, slot, ic, checkable, tip + (f'  ({keys})' if keys else ''))
    group = QActionGroup(win)                            # filaire, ombré, arêtes : l'un des trois
    for key in ('v3d_wire', 'v3d_shaded', 'v3d_edges'):
        group.addAction(win.A[key])
    check('v3d_wire')
    for el, ic, label, tip in elements():
        key = action_of(el)
        if key not in win.A:                             # l'origine : sa commande « Origine (3D) » d'avant
            add(key, label, lambda on, e=el: _element(win, e, on), ic, True, tip)
        check(key, el not in ELEMENTS_DEFAULT['hidden'])
    add('v3d_elements', tr('Éléments'), lambda on: win.view3d_tab.toggle_list('elements', on), 'v3d_elements', True,
        tr('La liste des éléments de la vue 3D, dans une colonne : une case par élément, parcours, corps et calque'))
    check('v3d_elements', wanted(win, 'elements'))
    for key, label, ic, tip in (
            ('v3d_first', tr('Début'), 'v3d_first', tr('Lecture des parcours : au début')),
            ('v3d_prev', tr('Mouvement précédent'), 'v3d_prev', tr('Lecture des parcours : un mouvement en arrière')),
            ('v3d_play', tr('Lecture / pause'), 'v3d_play', tr('Lecture des parcours, ou pause  (Espace dans la vue)')),
            ('v3d_next', tr('Mouvement suivant'), 'v3d_next', tr('Lecture des parcours : un mouvement en avant')),
            ('v3d_last', tr('Fin'), 'v3d_last', tr('Lecture des parcours : à la fin, tout l’usinage'))):
        add(key, label, lambda k=PLAY[key]: _play(win, k), ic, False, tip)


def action_of(element: str) -> str:
    """La commande d'un élément de la vue."""
    return {'matiere': 'v3d_matter', 'plaque': 'v3d_stock', 'parcours': 'v3d_paths', 'rapides': 'v3d_rapids',
            'outil': 'v3d_tool', 'grille': 'v3d_grid', 'triedre': 'v3d_triad', 'origine': 'v3d_origin',
            'cotes': 'v3d_dims'}[element]


def _panel(win):
    """La vue 3D montrée ; rend son panneau."""
    if win.view_mode() != '3d':
        win.set_view_mode('3d')
    return win.panel3d


def _press(win, button: str, on=None) -> None:
    """Un bouton du panneau de la vue pressé (`on` : mis dans cet état ; un style d'affichage décoché : rien)."""
    b = _panel(win).icon_buttons[button]
    if on is None or (b.isChecked() != bool(on) and (on or b.group() is None)):
        b.click()


def _element(win, key: str, on: bool) -> None:
    _panel(win).set_element(key, on)


def _play(win, what: str) -> None:
    p = _panel(win).player
    if not len(p.moves):
        win.statusBar().showMessage(tr('Aucun parcours à lire dans la vue 3D : calculer les parcours, ou les montrer '
                                       '(leur œil)'), 6000)
        return
    p.command(what)


# --- les deux panneaux de colonne -----------------------------------------------------------------------------------
def wanted(win, kind: str) -> bool:
    """La liste est-elle demandée (réglage retenu ; d'office : non) ?"""
    return win.settings.value(DOCKS[kind][1], False) in (True, 'true', '1', 1)


def make_docks(win) -> None:
    """Les panneaux « Éléments (vue 3D) » et « Usinages (vue 3D) », vides et masqués : leur contenu vient avec la vue
    (`View3DTab.adopt`)."""
    areas = {'gauche': Qt.DockWidgetArea.LeftDockWidgetArea, 'droite': Qt.DockWidgetArea.RightDockWidgetArea}
    win.docks_3d = {}
    for kind, title, short in (('elements', tr('Éléments de la vue 3D'), tr('Éléments')),
                               ('ops', tr('Usinages de la vue 3D'), tr('Usinages'))):
        d = QDockWidget(title, win)
        d.setObjectName(DOCKS[kind][0])
        d.setProperty('vd_court', short)                 # le libellé de son onglet
        d.setProperty('vd_3d', True)                     # en 3D seulement (`Columns.offered`)
        win.addDockWidget(areas[DOCKS[kind][3]], d)
        d.setVisible(False)
        d.toggleViewAction().setVisible(False)           # menu des panneaux : en 3D seulement
        d.visibilityChanged.connect(lambda _v, k=kind: win.view3d_tab.dock_changed(k))
        win.docks_3d[kind] = d


# --- l'onglet -------------------------------------------------------------------------------------------------------
class _Row(QWidget):
    """Une petite rangée de l'onglet : un libellé, un réglage."""

    def __init__(self, *widgets):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(4)
        for w in widgets:
            lay.addWidget(QLabel(w) if isinstance(w, str) else w)


def _slider(width: int) -> QSlider:
    s = QSlider(Qt.Orientation.Horizontal)
    s.setFixedWidth(width)
    return s


class View3DTab(QObject):
    """L'onglet « Vue 3D » de la fenêtre `win` et ses deux panneaux de colonne."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.panel = None                                # le panneau de la vue suivi (`adopt`)
        self.scroll = None                               # la page, dans le ruban
        self._back = None                                # l'onglet d'où l'on est passé en 3D
        self._busy = False
        self._front: set = set()                         # listes devant dans leurs onglets, au départ de la 3D
        self._ahead: list = []                           # panneaux devant, avant que les listes ne se montrent

    def build(self, r) -> None:
        """La page et ses groupes, à la fin des onglets de gauche du ruban `r`."""
        A = self.win.A
        page = r.add_tab(tr('Vue 3D'))
        page.setProperty('vd_3d', True)                  # en 3D seulement (`_cad_tabs`)
        self.page = page
        self.scroll = next(r.widget(i) for i in range(r.count()) if r.page(i) is page)
        self.scroll.setProperty('ribbon_both', True)     # dans la disposition TypeEdit 13 aussi
        g = page.group(tr('Vues'))
        for k in ('v3d_top', 'v3d_fit'):                 # peu de grands boutons : tout l'onglet tient à 1366 de large
            g.add(A[k])
        for k in ('v3d_front', 'v3d_side', 'v3d_ortho', 'view_engraver', 'view_iso'):
            g.add(A[k], big=False)
        g = page.group(tr('Affichage'))
        for k in ('v3d_wire', 'v3d_shaded', 'v3d_edges', 'v3d_xray'):
            g.add(A[k], big=False)
        self.alpha = _slider(96)
        g.add_widget(_Row(self.alpha))
        self.colors = QComboBox()
        g.add_widget(_Row(self.colors))
        for el, _ic, _label, _tip in elements():
            g.add(A[action_of(el)], big=False)
        g = page.group(tr('Listes'))
        for k in ('v3d_elements', 'cam3d_ops_list'):
            g.add(A[k])
        g = page.group(tr('Relief et coupe'))
        self.source = QComboBox()
        self.source.setFixedWidth(170)
        g.add_widget(_Row(self.source))
        self.exag = QDoubleSpinBox()
        self.fill = QCheckBox(tr('Contours évidés'))
        g.add_widget(_Row(tr('Relief ×'), self.exag))
        g.add_widget(_Row(self.fill))
        self.clip = _slider(96)
        g.add_widget(_Row(tr('Coupe'), self.clip))
        self.finesse = QComboBox()
        g.add_widget(_Row(tr('Finesse'), self.finesse))
        g = page.group(tr('Lecture'))
        row = _Row()
        for k in PLAY:
            b = QToolButton(row)
            b.setDefaultAction(A[k])
            b.setAutoRaise(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setIconSize(QSize(18, 18))
            row.layout().addWidget(b)
        self.speed = QComboBox()
        self.follow = QCheckBox(tr('Suivre l\'outil'))
        row.layout().addWidget(self.speed)
        g.add_widget(row)
        self.slider = _slider(140)
        g.add_widget(_Row(self.slider, self.follow))
        from .flow import ElideLabel
        self.counter = ElideLabel('')
        self.counter.setFixedWidth(250)
        g.add_widget(_Row(self.counter))
        g = page.group(tr('Outils'))
        for k in ('v3d_refresh', 'anim_3d'):
            g.add(A[k])
        for k in ('v3d_image', 'cam3d_measure'):
            g.add(A[k], big=False)
        # réglages reflétés : (celui du ruban, celui du panneau de la vue)
        self.pairs = [(getattr(self, n), lambda p, n=n: getattr(p, n))
                      for n in ('source', 'exag', 'fill', 'clip', 'finesse', 'colors', 'alpha')]
        self.pairs += [(getattr(self, n), lambda p, n=n: getattr(p.player, n)) for n in ('speed', 'follow', 'slider')]
        for w, of in self.pairs:
            self._signal(w).connect(lambda *_a, w=w, of=of: self._to_panel(w, of))
        r.folded.connect(lambda: self.follow_ribbon())

    # --- réglages reflétés -----------------------------------------------------------------------------------------
    @staticmethod
    def _signal(w):
        return w.currentIndexChanged if isinstance(w, QComboBox) else w.toggled if isinstance(w, QCheckBox) \
            else w.valueChanged

    @staticmethod
    def _get(w):
        return w.currentIndex() if isinstance(w, QComboBox) else w.isChecked() if isinstance(w, QCheckBox) \
            else w.value()

    @staticmethod
    def _set(w, v) -> None:
        (w.setCurrentIndex if isinstance(w, QComboBox) else w.setChecked if isinstance(w, QCheckBox)
         else w.setValue)(v)

    def _to_panel(self, w, of) -> None:
        """Un réglage changé dans le ruban : le même dans le panneau de la vue, qui fait le travail."""
        if self._busy or self.panel is None:
            return
        other = of(self.panel)
        if self._get(other) != self._get(w):
            self._set(other, self._get(w))

    def _mirror(self, w, other) -> None:
        """`w` (ruban) comme `other` (panneau de la vue), sans rien déclencher."""
        was = w.blockSignals(True)
        try:
            if not isinstance(w, (QComboBox, QCheckBox)) and \
                    (w.minimum(), w.maximum()) != (other.minimum(), other.maximum()):
                w.setRange(other.minimum(), other.maximum())
            if self._get(w) != self._get(other):
                self._set(w, self._get(other))
            on = other.isEnabledTo(other.parentWidget())
            if w.isEnabled() != on:
                w.setEnabled(on)
        finally:
            w.blockSignals(was)

    def adopt(self, panel) -> None:
        """Le panneau de la vue, qui vient d'être fait : ses réglages reflétés ici, ses listes dans leurs panneaux de
        colonne."""
        self.panel = panel
        self._busy = True
        for w, of in self.pairs:
            other = of(panel)
            w.setToolTip(other.toolTip())
            if isinstance(w, QComboBox):
                w.clear()
                for i in range(other.count()):
                    w.addItem(other.itemText(i), other.itemData(i))
            elif isinstance(w, QDoubleSpinBox):
                w.setDecimals(other.decimals())
                w.setSingleStep(other.singleStep())
            self._signal(other).connect(lambda *_a, w=w, o=other: self._mirror(w, o))
        self._busy = False
        for name, b in panel.icon_buttons.items():       # boutons cochables du panneau → commandes du ruban
            key = next((k for k, n, *_r in _buttons() if n == name), None)
            if key is not None and b.isCheckable():
                b.toggled.connect(lambda on, k=key: self._check(k, on))
        for el, b in panel.elem_buttons.items():
            b.toggled.connect(lambda on, k=action_of(el): self._check(k, on))
        panel.barChanged.connect(self.sync)
        panel.player.changed.connect(self.sync_player)
        for kind, w in (('elements', panel.elements), ('ops', panel.ops_list)):
            w.docked = True                              # montrée ou masquée par son panneau, plus d'elle-même
            w.title.setVisible(kind == 'ops')            # (« Éléments » : le titre du panneau le dit)
            self.win.docks_3d[kind].setWidget(w)
            w.setVisible(True)
        panel.lists = self
        self.sync()

    def _check(self, key: str, on: bool) -> None:
        a = self.win.A[key]
        if a.isChecked() != bool(on):
            was = a.blockSignals(True)
            a.setChecked(bool(on))
            a.blockSignals(was)
            if on and a.actionGroup() is not None:       # signaux bloqués : le groupe n'a rien vu
                for other in a.actionGroup().actions():
                    if other is not a and other.isChecked():
                        self._check(self.win._action_key(other), False)
                a.actionGroup().addAction(a)
            a.changed.emit()                             # son bouton se repeint

    def sync(self) -> None:
        """Tout l'onglet comme la vue (un onglet de dessin remis, la vue refaite, une touche)."""
        p = self.panel
        if p is None:
            return
        for w, of in self.pairs:
            self._mirror(w, of(p))
        for key, name, *_r in _buttons():
            b = p.icon_buttons[name]
            if b.isCheckable():
                self._check(key, b.isChecked())
        for el, b in p.elem_buttons.items():
            self._check(action_of(el), b.isChecked())
        self.sync_player()

    def sync_player(self) -> None:
        """La lecture : curseur, compteur, ▶ ou ⏸."""
        pl = self.panel.player
        n = len(pl.moves)
        self._mirror(self.slider, pl.slider)
        self.slider.setEnabled(n > 0)
        text = pl.label.text() if n else tr('Aucun parcours à lire')
        if self.counter.text() != text:
            self.counter.setText(text)
        name = 'v3d_pause' if pl.timer.isActive() else 'v3d_play'
        a = self.win.A['v3d_play']
        if a.property('vd_icon') != name:
            a.setProperty('vd_icon', name)
            a.setIcon(icon(name))

    # --- 2D ↔ 3D ---------------------------------------------------------------------------------------------------
    def shown(self) -> bool:
        """L'onglet est-il là, ruban déplié ? Sinon la vue garde sa barre compacte."""
        r = self.win.ribbon
        i = r.indexOf(self.scroll)
        return i >= 0 and r.isTabVisible(i) and not r.collapsed

    def follow_ribbon(self) -> None:
        """La barre compacte de la vue : seulement sans cet onglet."""
        if self.panel is not None:
            self.panel.set_hosted(self.shown())

    def entering(self) -> None:
        """Avant le passage en 3D : l'onglet choisi, pour le retour."""
        self._back = self.win.ribbon.currentWidget()

    def entered(self) -> None:
        """Passé en 3D : l'onglet choisi, les listes demandées remontrées."""
        r = self.win.ribbon
        i = r.indexOf(self.scroll)
        if i >= 0 and r.isTabVisible(i):
            r.setCurrentIndex(i)
        self._panels(True)

    def leaving(self) -> bool:
        """Avant le retour en 2D : l'onglet est-il choisi (celui d'avant le remplacera) ?"""
        return self.win.ribbon.currentWidget() is self.scroll

    def left(self, chosen: bool) -> None:
        """Revenu en 2D : l'onglet d'avant, s'il est toujours là ; les listes masquées, sans oublier qu'on les veut."""
        r = self.win.ribbon
        i = r.indexOf(self._back) if self._back is not None else -1
        if chosen and i >= 0 and r.isTabVisible(i):
            r.setCurrentIndex(i)
        self._back = None
        self._panels(False)

    # --- les listes, en colonne ------------------------------------------------------------------------------------
    def _panels(self, on: bool) -> None:
        cols = getattr(self.win, 'columns', None)
        docks = self.win.docks_3d
        for d in docks.values():
            d.toggleViewAction().setVisible(on)
        if cols is None:
            return
        if not on:
            there = {k: d for k, d in docks.items() if not d.isHidden()}
            self._front = {k for k, d in there.items() if cols.in_front(d)}
            if there:
                again = [b for d in there.values() for b in self._before(d)]
                cols._quiet(lambda: [d.setVisible(False) for d in there.values()] + [b.raise_() for b in again])
        else:
            back = {k: d for k, d in docks.items() if wanted(self.win, k) and d.isHidden() and not cols.kept_hidden(d)}
            if back:
                front = [d.objectName() for k, d in back.items() if k in self._front]
                # leur onglet repris sans passer devant ceux qui y sont (comme les panneaux FAO, onglet CAD)
                self._note_ahead()
                cols._quiet(lambda: [d.setVisible(True) for d in back.values()])
                cols.regroup(list(back.values()))
                again = [d for d in back.values() if d.objectName() in front]
                cols._quiet(lambda: [d.raise_() for d in self._ahead + again])
        self.sync_lists()

    def _note_ahead(self) -> None:
        cols, mine = self.win.columns, list(self.win.docks_3d.values())
        self._ahead = [d for d in cols.docks() if d not in mine and cols.in_front(d)]

    def _before(self, dock) -> list:
        """Les panneaux que la liste `dock`, devant dans ses onglets, recouvre depuis qu'elle est montrée."""
        if not self.win.columns.in_front(dock):
            return []
        mates = self.win.tabifiedDockWidgets(dock)
        return [d for d in self._ahead if d in mates and not d.isHidden()]

    def toggle_list(self, kind: str, on: bool) -> None:
        """La liste montrée (dans sa colonne, devant) ou masquée ; retenu."""
        self.win.settings.setValue(DOCKS[kind][1], bool(on))
        d, cols = self.win.docks_3d[kind], self.win.columns
        if not on:
            if not d.isHidden():
                again = self._before(d)
                cols.close(d)
                cols._quiet(lambda: [b.raise_() for b in again])
        else:
            _panel(self.win)                             # en 3D : elle a pu paraître avec la vue
            if not cols.in_front(d):
                self._note_ahead()
            if d.isFloating():
                d.setVisible(True)
                d.raise_()
            else:
                cols.show_in(d, cols.side(d) or DOCKS[kind][3], True)
            (self.panel.elements if kind == 'elements' else self.panel.ops_list).fill()
        self.sync_lists()

    def dock_changed(self, kind: str) -> None:
        """Un des deux panneaux montré ou masqué d'ailleurs (sa croix, le tableau des panneaux, une session remise) :
        relu une fois les événements passés — retenu en 3D ; en 2D, il se recache."""
        cols = getattr(self.win, 'columns', None)
        if cols is None or cols.busy():
            return
        QTimer.singleShot(0, self, lambda: self._settled(kind))

    def _settled(self, kind: str) -> None:
        cols, d = self.win.columns, self.win.docks_3d[kind]
        if cols.busy() or not self.win.isVisible():
            return
        on = not d.isHidden()
        if self.win.view_mode() != '3d':
            if on:
                cols._quiet(lambda: d.setVisible(False))
        elif on != wanted(self.win, kind) and not cols.kept_hidden(d):
            self.win.settings.setValue(DOCKS[kind][1], on)
            if on and self.panel is not None:
                (self.panel.elements if kind == 'elements' else self.panel.ops_list).fill()
        self.sync_lists()

    def sync_lists(self) -> None:
        """Les deux commandes cochées comme leurs panneaux (en 2D : comme on les veut en 3D)."""
        in3d = self.win.view_mode() == '3d'
        for kind, (_name, _key, act, _side) in DOCKS.items():
            self._check(act, not self.win.docks_3d[kind].isHidden() if in3d else wanted(self.win, kind))
        p = self.panel
        if p is not None and p.list_btn.isChecked() != self.win.A['v3d_elements'].isChecked():
            was = p.list_btn.blockSignals(True)
            p.list_btn.setChecked(self.win.A['v3d_elements'].isChecked())
            p.list_btn.blockSignals(was)
