"""Fenêtre principale VectorDrive, ergonomie TypeEdit (voir
`docs/typeedit_ui.md`)."""
from __future__ import annotations

import copy
import os
import pathlib

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QDockWidget, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QLabel, QLineEdit, QMainWindow,
                               QMenu, QMessageBox, QVBoxLayout, QWidget, QDialog, QDialogButtonBox)

from .. import __version__
from .. import winpaths  # noqa: F401 — lecteur verrouillé, réseau perdu : « absent » plutôt qu'une erreur
from ..core import geom
from ..core.document import Document, Group, Layer, Plate, Shape, Text, new_id
from ..core.geom import Affine
from ..io import registry
from .canvas import Canvas, _leaves, item_path
from .icons import icon
from .layers import LayersPanel
from .ribbon import Ribbon
from ..i18n import tr
# (les imports ci-dessus restent tous, même ceux qui ne servent plus ici : des essais remplacent `main_window.<nom>`)
from . import mainwin  # méthodes de la fenêtre rangées par sujet : vectordrive/ui/mainwin/
# classes et fonctions de ce module passées dans mainwin/_shared.py (mêmes objets, importables d'ici)
from .mainwin._shared import (ReferenceGrid, DimSpinBox, PlateDialog, _LogoSignals, io_colors_keep, _ShowWatch,
                              _align_box)

#: Au-delà, le périmètre n'est plus recalculé à chaque sélection (gros dessins).
PERIMETER_LIVE_LIMIT = 200_000
#: seul événement que regarde le filtre posé sur toute l'application
_CONTEXT_MENU = QEvent.Type.ContextMenu
_SHORTCUT_OVERRIDE = QEvent.Type.ShortcutOverride
_KEY_PRESS = QEvent.Type.KeyPress
#: touches virtuelles Windows de la rangée des chiffres (VK_0 … VK_9), quelle que soit la disposition
_VK_DIGITS = range(0x30, 0x3A)


class DimensionsPanel(QWidget):
    """F2 : dimensions et positionnement de la sélection."""

    def __init__(self, win: 'MainWindow'):
        super().__init__()
        self.win = win
        form = QFormLayout(self)
        self.fields = {}
        #: « % » de la largeur et de la hauteur : agrandir ou réduire (revient à 100 % une fois appliqué)
        self.pct = {}
        from PySide6.QtWidgets import QHBoxLayout
        top, xy = QHBoxLayout(), QFormLayout()           # X et Y, la grille de référence à leur droite
        top.addLayout(xy, 1)
        form.addRow(top)
        #: Mode Point : ce que disent X et Y (les points choisis, pas la forme), caché sinon (demande du 09/12)
        self.pts_note = QLabel()
        self.pts_note.setWordWrap(True)
        self.pts_note.setVisible(False)
        form.addRow(self.pts_note)
        for key, label in (('x', 'X'), ('y', 'Y'), ('w', tr('Largeur L')), ('h', tr('Hauteur H'))):
            sb = DimSpinBox() if key in 'wh' else QDoubleSpinBox()
            sb.setDecimals(3)
            sb.setRange(-1e6, 1e6)
            sb.setSuffix(' mm')
            sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            sb.setKeyboardTracking(False)
            sb.editingFinished.connect(self.apply)
            self.fields[key] = sb
            if key not in 'wh':
                xy.addRow(label, sb)
                continue
            sb.setToolTip(tr('Une cote en mm, ou un pourcentage : « 120% » agrandit, « 80% » réduit, « +20% » et '
                             '« -20% » ajoutent ou retirent'))
            p = QDoubleSpinBox()
            p.setRange(0.01, 100000)
            p.setDecimals(2)
            p.setValue(100)
            p.setSuffix(' %')
            p.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            p.setKeyboardTracking(False)
            p.setToolTip(tr('Agrandir ou réduire la largeur de ce pourcentage (avec Conserver les proportions : la '
                            'hauteur aussi)') if key == 'w' else
                         tr('Agrandir ou réduire la hauteur de ce pourcentage (avec Conserver les proportions : la '
                            'largeur aussi)'))
            p.editingFinished.connect(lambda k=key: self._percent(k))
            self.pct[key] = p
            row = QHBoxLayout()
            row.addWidget(sb, 3)
            row.addWidget(p, 2)
            form.addRow(label, row)
        #: épaisseur en Z et son « % » : grisés tant que la sélection n'a pas de hauteur (le dessin est en 2D)
        self.z_size, self.z_pct = QDoubleSpinBox(), QDoubleSpinBox()
        for z, suffix in ((self.z_size, ' mm'), (self.z_pct, ' %')):
            z.setDecimals(3 if z is self.z_size else 2)
            z.setRange(0, 1e6)
            z.setSuffix(suffix)
            z.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            z.setEnabled(False)
            z.setToolTip(tr('Épaisseur en Z : pour un objet qui en a une (le dessin est en 2D)'))
        self.z_pct.setValue(100)
        row = QHBoxLayout()
        row.addWidget(self.z_size, 3)
        row.addWidget(self.z_pct, 2)
        form.addRow(tr('Épaisseur Z'), row)
        self.anchor = ReferenceGrid(self._set_reference)
        self.anchor.setToolTip(tr('Le point du cadre que donnent X et Y, et autour duquel se font largeur, hauteur, '
                                  'rotation et échelle (Ctrl + 1 à 9 du pavé numérique)'))
        self.anchor.set_point(self._saved_reference())
        top.addWidget(self.anchor, 0, Qt.AlignmentFlag.AlignVCenter)       # à droite de X et Y : le panneau ne grandit pas
        wide = max(self.fontMetrics().horizontalAdvance(t) for t in (
            tr('Largeur L'), tr('Hauteur H'), tr('Épaisseur Z'), tr('Périmètre'), tr('Rotation'), tr('Échelle')))
        for k in 'xy':                                   # X et Y alignés avec les lignes du dessous
            xy.labelForField(self.fields[k]).setMinimumWidth(wide)
        self.keep = QCheckBox(tr('Conserver les proportions (F2)'))
        self.keep.setToolTip(tr('F2 ouvre les dimensions ; chaque F2 suivant, dans les dimensions, coche ou décoche '
                                'cette case'))
        self.keep.setChecked(True)
        form.addRow(self.keep)
        self.perim = QLabel('—')
        form.addRow(tr('Périmètre'), self.perim)
        self.rot = QDoubleSpinBox()
        self.rot.setRange(-360, 360)
        self.rot.setDecimals(3)
        self.rot.setSuffix(' °')
        self.rot.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.rot.setKeyboardTracking(False)
        self.rot.setToolTip(tr('Tourner la sélection de cet angle autour du point de référence (sens trigonométrique)'))
        self.rot.editingFinished.connect(self._rotate)
        form.addRow(tr('Rotation'), self.rot)
        self.scale = QDoubleSpinBox()
        self.scale.setRange(0.01, 100000)
        self.scale.setDecimals(3)
        self.scale.setValue(100)
        self.scale.setSuffix(' %')
        self.scale.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.scale.setKeyboardTracking(False)
        self.scale.setToolTip(tr('Mettre la sélection à cette échelle autour du point de référence'))
        self.scale.editingFinished.connect(self._scale)
        form.addRow(tr('Échelle'), self.scale)
        # Tab : les cotes d'abord (largeur, hauteur, Z), puis leurs « % », puis rotation et échelle
        order = [self.fields['x'], self.fields['y'], self.fields['w'], self.fields['h'], self.z_size,
                 self.pct['w'], self.pct['h'], self.z_pct, self.rot, self.scale]
        for a, b in zip(order, order[1:]):
            QWidget.setTabOrder(a, b)
        self.tab_order = order
        self._loading = False
        # Entrée (valeur appliquée) ou Échap : retour au plan de travail, pour que
        # les flèches et Ctrl+C / Ctrl+V agissent de nouveau sur le dessin
        for sb in list(self.fields.values()) + list(self.pct.values()) + [self.rot, self.scale]:
            sb.lineEdit().returnPressed.connect(win._back_to_canvas)
            sb.installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:                       # noqa: N802 — API Qt
        """Échap dans un champ : retour au dessin (un raccourci du champ serait en conflit avec « Sélection »)."""
        if ev.type() == QEvent.Type.ShortcutOverride and ev.key() == Qt.Key.Key_Escape:
            ev.accept()
            return True
        if ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
            self.win._back_to_canvas()
            return True
        return super().eventFilter(obj, ev)

    def showEvent(self, ev) -> None:
        """Montré : à jour (en Mode Point, le panneau caché ne suit pas chaque mouvement d'un point)."""
        super().showEvent(ev)
        self.refresh()

    def _saved_reference(self):
        try:
            v = str(self.win.settings.value('f2/reference', '0.5,0.5')).split(',')
            return float(v[0]), float(v[1])
        except (TypeError, ValueError, IndexError):
            return 0.5, 0.5

    def _set_reference(self, pt) -> None:
        self.win.settings.setValue('f2/reference', f'{pt[0]},{pt[1]}')
        self.refresh()

    def set_reference_key(self, digit: int) -> bool:
        """Ctrl + `digit` du pavé numérique : le point de référence à la même place que la touche (7 : haut gauche,
        5 : centre, 3 : bas droite). Rend faux pour une autre touche."""
        pt = ReferenceGrid.point_of_key(digit)
        if pt is None:
            return False
        self.anchor.set_point(pt)
        self._set_reference(pt)
        label = next(lb for p, lb in ReferenceGrid.POINTS if p == pt)
        self.win.statusBar().showMessage(tr('Référence : {0}').format(tr(label)), 3000)
        return True

    def _ref_point(self, bb=None):
        """Le point de référence dans le cadre de la sélection."""
        bb = bb or self.win.canvas.selection_bbox()
        if not bb:
            return None
        fx, fy = self.anchor.point()
        return bb[0] + fx * (bb[2] - bb[0]), bb[1] + fy * (bb[3] - bb[1])

    def _rotate(self) -> None:
        a = self.rot.value()
        c = self._ref_point()
        self.rot.blockSignals(True)
        self.rot.setValue(0)
        self.rot.blockSignals(False)
        if c and abs(a) > 1e-12:
            self.win.canvas.transform_selection(Affine.rotation(a, c))

    def _percent(self, key: str) -> None:
        """« % » de la largeur (`key` 'w') ou de la hauteur ('h') : la sélection agrandie ou réduite autour du point de
        référence ; avec Conserver les proportions, l'autre cote suit. Le champ revient à 100 %."""
        sb = self.pct[key]
        k = sb.value() / 100
        sb.blockSignals(True)
        sb.setValue(100)
        sb.blockSignals(False)
        c = self._ref_point()
        if not c or abs(k - 1) < 1e-12:
            return
        kx = k if key == 'w' or self.keep.isChecked() else 1.0
        ky = k if key == 'h' or self.keep.isChecked() else 1.0
        self.win.canvas.transform_selection(
            Affine.translation(*c) @ Affine.scaling(kx, ky) @ Affine.translation(-c[0], -c[1]))

    def has_focus(self) -> bool:
        """Le focus clavier est-il dans le panneau (un de ses champs) ?"""
        from PySide6.QtWidgets import QApplication
        fw = QApplication.focusWidget()
        return fw is not None and (fw is self or self.isAncestorOf(fw))

    def _scale(self) -> None:
        k = self.scale.value() / 100
        c = self._ref_point()
        self.scale.blockSignals(True)
        self.scale.setValue(100)
        self.scale.blockSignals(False)
        if c and abs(k - 1) > 1e-12:
            self.win.canvas.transform_selection(
                Affine.translation(*c) @ Affine.scaling(k) @ Affine.translation(-c[0], -c[1]))

    def points(self) -> list:
        """Mode Point (demande du 09/12) : les points choisis de la forme active, en et hors courbe ; vide hors du
        Mode Point ou sans point choisi (le panneau dit alors la sélection entière)."""
        fn = getattr(self.win.canvas.tool_obj, 'selected_points', None)
        return fn() if fn is not None else []

    @staticmethod
    def _bbox_of(pts):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    def refresh(self) -> None:
        pts = self.points()                              # Mode Point : les points choisis, pas la forme
        bb = self._bbox_of(pts) if pts else self.win.canvas.selection_bbox()
        self._loading = True
        self._shown = None                               # X et Y tels qu'affichés (`_move_points`)
        en = bb is not None
        xy = (self.fields['x'], self.fields['y'])
        for sb in list(self.fields.values()) + list(self.pct.values()) + [self.rot, self.scale]:
            sb.setEnabled(en and (not pts or sb in xy))  # Mode Point : X et Y seuls se tapent
        self.pts_note.setVisible(bool(pts))
        if pts:
            self.pts_note.setText(tr('Mode Point : X et Y donnent la position du point choisi — taper une valeur '
                                     'le déplace') if len(pts) == 1 else
                                  tr('Mode Point : X et Y donnent le point de référence de l’encadrement des {0} '
                                     'points choisis — taper une valeur les déplace ensemble ; L et H : leur '
                                     'étendue').format(len(pts)))
        if bb:
            ox, oy = self.win.canvas.origin                # position lue depuis l'origine du dessin
            rx, ry = self._ref_point(bb)
            self.fields['x'].setValue(rx - ox)
            self.fields['y'].setValue(ry - oy)
            self._shown = (self.fields['x'].value(), self.fields['y'].value())
            self.fields['w'].setValue(bb[2] - bb[0])
            self.fields['h'].setValue(bb[3] - bb[1])
            L = self.win.selection_length(limit=PERIMETER_LIVE_LIMIT)
            self.perim.setText(f'{L:.3f} mm' if L is not None else tr('… (calcul en cours)')
                               if getattr(self.win, '_lengths_job', None) is not None else tr('— (Mesure → Périmètre)'))
        else:
            self.perim.setText('—')
        self._loading = False

    def _move_points(self, pts) -> None:
        """Mode Point : X ou Y tapé — les points choisis vont ensemble à la position dite (le point de référence de
        leur encadrement) ; une valeur laissée telle qu'elle était affichée ne bouge pas. Un pas d'annulation."""
        rx, ry = self._ref_point(self._bbox_of(pts))
        ox, oy = self.win.canvas.origin
        x, y = self.fields['x'].value(), self.fields['y'].value()
        sx, sy = getattr(self, '_shown', None) or (None, None)      # retenus par `refresh`, arrondis par Qt
        dx = x + ox - rx if sx is None or abs(x - sx) > 1e-9 else 0.0
        dy = y + oy - ry if sy is None or abs(y - sy) > 1e-9 else 0.0
        if not (dx or dy):
            return
        tool = self.win.canvas.tool_obj
        self.win.push_undo()
        tool._translate_selected(dx, dy)                 # (un point hors courbe attaché à un nœud choisi : une fois)
        self.win.canvas.overlay_update()

    def apply(self) -> None:
        if self._loading:
            return
        pts = self.points()
        if pts:
            return self._move_points(pts)
        c = self.win.canvas
        bb = c.selection_bbox()
        if not bb:
            return
        cx, cy = self._ref_point(bb)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        ox, oy = c.origin
        nx, ny = self.fields['x'].value() + ox, self.fields['y'].value() + oy
        nw, nh = self.fields['w'].value(), self.fields['h'].value()
        sx = nw / w if w > 1e-9 else 1.0
        sy = nh / h if h > 1e-9 else 1.0
        if self.keep.isChecked():
            # la valeur modifiée l'emporte
            if abs(nw - w) > 1e-9:
                sy = sx
            elif abs(nh - h) > 1e-9:
                sx = sy
        if abs(sx - 1) < 1e-12 and abs(sy - 1) < 1e-12 and abs(nx - cx) < 1e-9 and abs(ny - cy) < 1e-9:
            return
        m = Affine.translation(nx, ny) @ Affine.scaling(sx, sy) @ Affine.translation(-cx, -cy)
        c.transform_selection(m)


class _UpdateSignals(QObject):
    """Relais entre le fil de vérification des mises à jour et l'interface."""
    found = Signal(object)
    failed = Signal(str)


def _with_history(cls):
    """Les commandes de volumes notent de quoi se rejouer (core.history3d)."""
    import functools
    from ..core.history3d import RECORDED

    def recorded(name, fn):
        @functools.wraps(fn)
        def run(self, *args, **kwargs):
            return self._hist_run(name, fn, args, kwargs)
        return run
    for name in RECORDED:
        setattr(cls, name, recorded(name, getattr(cls, name)))
    return cls


@_with_history
class MainWindow(*mainwin.MIXINS, QMainWindow):
    def __init__(self):
        super().__init__()
        # réglages : fichier des tests (VECTORDRIVE_SETTINGS), VectorDrive.ini
        # à côté de l'exe en mode portable, sinon le registre du poste
        from .. import portable
        self.settings = portable.settings()
        from . import fields
        fields.install_later()                           # champs de valeur : double-clic, virgule ou point
        from . import resources
        resources.collect_here()                         # jamais une fenêtre détruite d'un autre fil
        self.canvas = Canvas()
        self.canvas.undo_push = self.push_undo
        self.canvas.ops_guard = self._ops_guard
        from PySide6.QtWidgets import QStackedWidget
        self.stage = QStackedWidget()                  # plan de travail : 2D (dessin) ou 3D (pièce)
        self.stage.addWidget(self._with_rulers(self.canvas))
        self.setCentralWidget(self.stage)
        self.panel3d = None
        self._refresh3d = QTimer(self)
        self._refresh3d.setSingleShot(True)
        self._refresh3d.setInterval(500)
        self._refresh3d.timeout.connect(self._refresh_3d_if_visible)
        self._apply_style()
        self._undo: list = []
        self._redo: list = []
        self._clipboard: list = []
        self.path: str | None = None
        self.modified = False
        #: onglets de documents (voir doctabs) ; l'onglet affiché vit dans la fenêtre
        self.docs: list = []
        self.doc_index = -1
        #: dossier de la session silencieuse (posé par le lanceur : start_session) ; None : pas de session
        self.session_dir = None
        self._test_session()
        from .. import plugins
        plugins.load()
        if plugins.UNANSWERED:                     # un dossier de plugins sur un partage muet au lancement (15/12)
            QTimer.singleShot(0, self, lambda: self.statusBar().showMessage(tr(
                'Plugins non chargés : le partage réseau de {0} n’a pas répondu au lancement. Relancez '
                'VectorDrive quand il sera joignable.').format(' ; '.join(plugins.UNANSWERED)), 30000))
        self._build_actions()
        from . import assistant_buttons
        assistant_buttons.install(self)            # les boutons IA personnalisés : leurs commandes (favoris)
        self.layout_active = False                 # disposition TypeEdit 13 du ruban
        self._te_layout = None
        self._te_actions: list = []
        self._custom_relays: list = []             # boutons des onglets à soi au libellé choisi
        self.fav_bar = None                        # la barre des favoris (tout en haut), s'il y en a
        self.fav_search = None                     # son champ de recherche (round 1175 : `fav_search`)
        self._build_ribbon()
        self._build_custom_tab(restyle=False)
        self.apply_ribbon_layout(restyle=False)
        self.refresh_favorites()                   # disposition d'office (VectorDrive) : déjà là sans elle
        self._build_docks()
        self._build_status()
        self._apply_shortcuts()
        self._plugin_docks()
        from .columns import Columns
        self.columns = Columns(self)                     # barres de titre, colonnes de gauche et de droite
        for hook in plugins.REGISTRY.window_hooks:
            try:
                hook(self)
            except Exception as ex:                   # un plugin ne casse jamais la fenêtre
                self.statusBar().showMessage(tr('Plugin : {0}').format(ex), 10000)
        self._machine = None
        try:
            self.machine_changed(self.cam_panel.setup().post)
        except Exception:                             # pas de réglage FAO lisible : rien à montrer
            pass
        self.set_ui_mode(self.ui_mode(), announce=False)     # mode simple ou expert retenu
        on = self.settings.value('vue/regles', 'true') in (True, 'true')
        self.A['rulers'].setChecked(on)
        self._toggle_rulers(on)
        from .theme import current
        self.A['theme_dark'].blockSignals(True)
        self.A['theme_dark'].setChecked(current().dark)
        self.A['theme_dark'].blockSignals(False)
        self.ribbon.collapsedChanged.connect(self._ribbon_collapsed)
        try:                                       # « suivre le système » : Windows passe en clair / sombre
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_scheme_changed)
        except (AttributeError, RuntimeError):
            pass
        self.canvas.toolpaths_visible = self.settings.value('vue/calque_trajectoires', True) in (True, 'true')
        tabs = self.settings.value('vue/onglets_calques', 'false') in (True, 'true')
        self.A['layer_tabs'].setChecked(tabs)
        try:                                                 # rayon d'attraction (fenêtre F3)
            self.canvas.snap_px = max(2, min(50, int(self.settings.value('accrochage/rayon', 8))))
        except (TypeError, ValueError):
            pass
        self._toggle_layer_tabs(tabs)
        self.canvas.cursorMoved.connect(self._on_cursor)
        self.canvas.snapMoved.connect(self._on_snap)
        self.canvas.selectionChanged.connect(self._on_selection)
        self.canvas.picked.connect(lambda: self._forget_align_ref())     # recliqué : à lui de servir
        self.canvas.documentChanged.connect(self._on_doc_changed)
        self.canvas.toolFinished.connect(lambda: self.set_tool('select'))
        self.canvas.marksChanged.connect(lambda: self._snap_status())
        self.canvas.toolExitRequested.connect(lambda: self.set_tool('select'))
        self.canvas.fileDropped.connect(lambda path, x, y: self._file_by_hand(path, x, y))
        self.canvas.filesDropped.connect(lambda files, x, y: self._files_dropped(files, x, y))
        self.setAcceptDrops(True)                        # un fichier lâché hors du plan de travail : ouvert (16/12)
        self.canvas.mailDropped.connect(lambda got: self._mail_dropped(got))     # mail glissé sans fichier (09/12)
        self.canvas.textRequested.connect(self.new_text)
        self.canvas.itemDoubleClicked.connect(self._item_double_clicked)
        self.canvas.noteDoubleClicked.connect(lambda i: self.edit_note(i))
        # formes paramétrées : réglages des outils ; clic droit sur leurs boutons
        from . import form_dialog as _FD
        self.canvas.form_defaults_fn = lambda kind: _FD.defaults(self.settings, kind)
        from . import dim_dialog as _DD
        self.canvas.dim_style_fn = lambda: _DD.default_style(self.settings, self.canvas.dim_text)
        self.canvas.leader_text_fn = self.leader_text
        self.canvas.ask_length_fn = self._ask_length
        self.canvas.ask_angle_fn = self._ask_angle
        self.canvas.ask_offset_fn = self._ask_offset
        self.canvas.knife_fn = self.knife_line
        self.canvas.sort_fn = self.sort_selection
        self.canvas.duplicate_fn = self.duplicate
        self.canvas.knife_marks_fn = self.knife_marks
        self.canvas.ask_step_fn = lambda horizontal, start=None: self.ask_arrow_step(horizontal, start=start)
        try:
            self.canvas.fillet_radius = abs(float(self.settings.value('coins/fillet', 2.0)))   # congé creusé : son rayon
            self.canvas.chamfer_size = float(self.settings.value('coins/chamfer', 2.0))
        except (TypeError, ValueError):
            pass
        self.canvas.eraser_radius = max(0.05, self._cad_value('gomme', 'radius', 1.0))     # retenus (round 1145)
        self.eraser_opts_load()                          # forme, précision, cible de la gomme (round rgomme)
        self.canvas.breakline_size = max(0.0, self._cad_value('ligne_coupure', 'size', 0.0))
        self.canvas.breakline_ext = max(0.0, self._cad_value('ligne_coupure', 'extension', 0.0))
        self.canvas.rightClicked.connect(self._on_right_click)
        self.apply_mouse_settings()
        self.canvas.point_dialog_fn = lambda hit: self.point_dialog(hit)
        self.canvas.relief_replace_fn = self._relief_swap
        self.canvas.sculpt_params = self.sculpt_params()
        from PySide6.QtWidgets import QApplication as _QA
        fields.install()
        fields.share(_QA.instance(), self, (_SHORTCUT_OVERRIDE, _KEY_PRESS, _CONTEXT_MENU))
        from . import wheelguard
        wheelguard.install(_QA.instance())               # la molette ne change pas une liste déroulante au survol
        from . import pathmemory
        pathmemory.install()                             # chaque fenêtre de fichier rouvre là où l'on a choisi
        from . import fullclose
        fullclose.install(_QA.instance())                # toute fenêtre en plein écran : un « ✕ » pour la fermer
        self.vd_own_close = True                         # (sauf celle-ci : ses boutons sont dans le ruban)
        from .. import journal
        journal.install(self)                            # une erreur inattendue : au journal et dans la barre d'état
        self.A['notes_visible'].blockSignals(True)
        self.A['notes_visible'].setChecked(True)
        self.A['notes_visible'].blockSignals(False)
        self.canvas.measured.connect(lambda s: self.statusBar().showMessage(s, 15000))
        self.canvas.arrowStepChanged.connect(self._arrow_step_changed)
        self.canvas.stepRequested.connect(self.arrow_step_move)
        self.canvas.originChanged.connect(self._origin_changed)
        self.canvas.bandModeChanged.connect(                             # touche E pendant le rectangle : retenu
            lambda on: self.settings.setValue('dessin/rectangle_selection', 'touche' if on else 'inclus'))
        self.apply_options()
        from .reveal import keep_folder_choice
        keep_folder_choice(self.settings)                  # l'ancienne case du BAT, devenue un choix de F10 (15/12)
        from ..core import fonts as _fonts
        _fonts.rebase()                                    # les polices des dossiers des réglages ne sont pas « installées »
        self._fonts_gen = _fonts.generation()              # ses dessins naissent avec les polices d'aujourd'hui
        self.new_document()
        self._startup_view()
        # sa taille minimale à elle : sans cela Qt lui impose la somme de celles de ses panneaux, et l'agrandit de
        # force — au-delà de l'écran quand des panneaux s'empilent (le plein écran ne tenait plus)
        self.setMinimumSize(*self.MIN_WINDOW)
        self.resize(1400, 900)
        self._upd = _UpdateSignals()
        self._upd.found.connect(self._update_found)
        self._upd.failed.connect(self._update_failed)
        self._upd_silent = True
        if self.settings.value('maj/auto', 'false') in (True, 'true'):
            QTimer.singleShot(4000, self, lambda: self._after_reopening(self._startup_update_check))
        QTimer.singleShot(1500, self, lambda: self._after_reopening(self._auto_news))     # (15/12) après la reprise

    def tabifyDockWidget(self, first, second) -> None:           # noqa: N802 (API Qt)
        """`second` mis en onglet avec `first`. Depuis PySide6 6.12, rien ne se passe s'il est déjà dans d'autres
        onglets : il en est sorti d'abord, montré ou caché comme il était, sans que ses commandes réagissent."""
        others = self.tabifiedDockWidgets(second)
        if others and first not in others:
            hidden, act = second.isHidden(), second.toggleViewAction()
            was = second.blockSignals(True), act.blockSignals(True)
            try:
                self.removeDockWidget(second)
                super().tabifyDockWidget(first, second)
                second.setVisible(not hidden)
            finally:
                second.blockSignals(was[0])
                act.blockSignals(was[1])
            return
        super().tabifyDockWidget(first, second)

    def restoreState(self, state, version: int = 0) -> bool:     # noqa: N802 (API Qt)
        """La disposition remise sans toucher aux panneaux rangés dans un groupe (`Columns`) : Qt garde leur nom à leur
        ancienne place et, depuis PySide6 6.11, va les y chercher et les sort du groupe — leur nom lui est caché."""
        cols = getattr(self, 'columns', None)
        away = [(d, d.objectName()) for d in (cols.docks() if cols is not None else ())
                if getattr(d, '_vd_in_group', None) is not None]
        for d, name in away:
            d.setObjectName('~' + name)
        try:
            return super().restoreState(state, version)
        finally:
            for d, name in away:
                d.setObjectName(name)

    def _effect_probe(self) -> tuple:
        """Ce qu'une commande peut changer de visible : dessin et annulation,
        sélection, outil, vue, onglets, panneaux, cases cochées, messages,
        presse-papiers, parcours, plan de travail."""
        from PySide6.QtWidgets import QApplication
        c = self.canvas
        cp = getattr(self, 'cam_panel', None)
        stage = getattr(self, 'stage', None)
        p3 = getattr(self, 'panel3d', None)
        view3 = getattr(p3, 'view', None)
        simple = tuple((k, v) for k, v in vars(c).items()
                       if isinstance(v, (bool, int, float, str)) and not k.startswith(self._FX_NOISE))
        return (len(self._undo), getattr(self, '_undo_pushes', 0), len(self._redo), bool(self.modified), id(c.doc),
                tuple(map(id, c.selection)),
                getattr(c, 'tool', ''), self._fx_counts[0], self._fx_counts[1], id(self._clipboard),
                len(self._clipboard), self.ribbon.currentIndex() if hasattr(self, 'ribbon') else -1,
                tuple(a.isChecked() for a in self.A.values()),
                tuple(d.isVisible() for d in self.findChildren(QDockWidget)), self.isVisible(),
                self.full_screen_mode(),
                id(self.centralWidget()), len(getattr(cp, 'toolpaths', None) or []) if cp is not None else 0,
                len(c.doc.extra), simple, id(QApplication.focusWidget()),
                id(stage.currentWidget()) if stage is not None else 0,
                (getattr(view3, 'yaw', 0), getattr(view3, 'pitch', 0), getattr(view3, 'zoom', 0)))

    def _build_docks(self) -> None:
        self.dims = DimensionsPanel(self)
        d = QDockWidget(tr('Dimensions (F2)'), self)
        d.setObjectName('dims')
        from .columns import narrow
        d.setWidget(narrow(self.dims))                   # large : défile, sa colonne rétrécit (29/11, écran de 1920 px)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
        self.layers_panel = LayersPanel(self)
        d2 = QDockWidget(tr('Calques'), self)
        d2.setObjectName('layers')
        d2.setWidget(narrow(self.layers_panel))          # idem
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d2)
        from .symbols import SymbolPanel
        self.symbols = SymbolPanel(self.settings)
        self.symbols.insertRequested.connect(self._panel_activated)
        self.symbols.printRequested.connect(lambda p: self.print_file(p))
        self.symbols.saveRequested.connect(self.save_as_symbol)
        self.symbols.addSelectionRequested.connect(lambda f: self.add_selection_to_library(f, fallback=False))
        self.symbols.bigRequested.connect(lambda: self.library_window())
        d3 = QDockWidget(tr('Bibliothèque'), self)
        d3.setObjectName('symbols')
        d3.setWidget(self.symbols)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d3)
        self.tabifyDockWidget(d2, d3)
        self._dock_follows(d3, 'symbols')
        self.dock_symbols = d3
        self.canvas.drag_out_ok = self._library_shown   # un déplacement qui arrive sur la Bibliothèque : vers elle
        from .cam_panel import CamPanel
        self.cam_panel = CamPanel(self)
        from .cam_palette import CamPalette
        self.cam_palette = CamPalette(self)
        self.cam_panel.palette_buttons = self.cam_palette.items
        d4 = QDockWidget(tr('FAO : parcours'), self)
        d4.setObjectName('fao')
        d4.setWidget(self.cam_palette)
        # à gauche, comme la fenêtre « Créer un parcours » de TypeEdit : les parcours disponibles
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, d4)
        self.resizeDocks([d4], [300], Qt.Orientation.Horizontal)      # le dessin garde la place
        # à droite (ou en fenêtre détachée) : opérations et parcours calculés
        d5 = QDockWidget(tr('FAO : opérations et parcours'), self)
        d5.setObjectName('fao_liste')
        from .fit import VScroll
        d5.setWidget(VScroll(self.cam_panel))          # défile en hauteur : la fenêtre tient dans l'écran
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d5)
        self.tabifyDockWidget(d2, d5)
        d2.raise_()
        on = self.settings.value('vue/panneau_fao', 'false') in (True, 'true')
        d4.setVisible(on)
        d5.setVisible(on)
        self._dock_follows(d4, 'cam_panel')
        self.dock_cam = d4
        self.dock_paths = d5
        from .program_window import ProgramPanel
        # le programme machine : caché jusqu'à sa première ouverture, puis dans sa colonne à lui (demande du 01/12 ;
        # avant, détaché d'office)
        self.program_panel = ProgramPanel(self)
        d6 = QDockWidget(tr('Programme machine'), self)
        d6.setObjectName('programme')
        d6.setWidget(self.program_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d6)
        d6.setFloating(True)
        d6.setVisible(False)
        self.dock_program = d6
        # le texte du programme dans une colonne à part, collée à celle de la fenêtre Programme, quand des parties de
        # plugin y sont montrées (demande du 20/11 : la colonne Datron, le SimPL à côté) ; détachable comme les autres
        d6t = QDockWidget(tr('Programme : texte'), self)
        d6t.setObjectName('programme_texte')
        d6t.setWidget(QWidget())
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d6t)
        d6t.setVisible(False)
        self.dock_program_text = d6t
        d6t.visibilityChanged.connect(lambda on: QTimer.singleShot(0, self, self._program_text_shown) if on else None)
        d6.visibilityChanged.connect(lambda _on: QTimer.singleShot(0, self, self._program_window_shown))
        d6t.dockLocationChanged.connect(lambda _a: setattr(self.program_panel, '_laid', None))   # déplacée : à refaire
        d6t.topLevelChanged.connect(lambda _f: setattr(self.program_panel, '_laid', None))
        d6.dockLocationChanged.connect(lambda _a: QTimer.singleShot(0, self, self.program_panel.follow_program_side))
        d6.topLevelChanged.connect(lambda _f: QTimer.singleShot(0, self, self.program_panel.follow_program_side))
        # « Reconnaître une police » : un panneau de colonne (à droite d'office), son contenu fait la première fois
        d7 = QDockWidget(tr('Reconnaître une police'), self)
        d7.setObjectName('polices')
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d7)
        d7.setVisible(False)
        d7.visibilityChanged.connect(lambda on: self.font_panel() if on else None)   # remis par la session aussi
        self.dock_fonts = d7
        # Accrochages et Défaire / Refaire : des panneaux de colonne comme les autres (demande du 15/11, 20 h 02) —
        # Accrochages à droite, en onglet avec Calques (et Dimensions) ; Défaire / Refaire à gauche ; masqués tant
        # qu'on ne les demande pas (F3, le tableau des panneaux). Un poste déjà réglé garde sa disposition.
        from .snap_window import SnapWindow
        self._snap_window = SnapWindow(self, embedded=True)
        d8 = QDockWidget(tr('Accrochages'), self)
        d8.setObjectName('accrochages')
        d8.setWidget(narrow(self._snap_window))          # large : défile, sa colonne rétrécit (29/11)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d8)
        d8.setVisible(False)                             # masqué avant d'être rangé : l'onglet de devant ne change pas
        self.tabifyDockWidget(d2, d8)
        d8.visibilityChanged.connect(lambda on: self._snap_window.sync() if on else None)
        self.dock_snap = d8
        from .history_panel import HistoryPanel
        self.history_panel = HistoryPanel(self)
        d9 = QDockWidget(tr('Défaire / Refaire'), self)
        d9.setObjectName('historique')
        d9.setProperty('vd_court', tr('Défaire'))        # le libellé de son onglet
        d9.setWidget(self.history_panel)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, d9)
        d9.setVisible(False)
        self.dock_history = d9
        # « Assistant IA » (demande du 17/11) : un panneau de colonne (à droite d'office), son contenu fait la
        # première fois qu'il paraît ; masqué tant qu'on ne le demande pas
        d10 = QDockWidget(tr('Assistant IA'), self)
        d10.setObjectName('assistant')
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d10)
        d10.setVisible(False)
        d10.visibilityChanged.connect(lambda on: self.assistant_panel() if on else None)   # remis par la session aussi
        self.dock_assistant = d10
        # « Couleur » (demande du 15/11, 20 h 02 ; réponse du 17/11 à la question 46 : la palette) : les couleurs du
        # dessin, un clic colore la sélection et choisit la couleur courante ; à gauche d'office, masqué tant qu'on ne
        # le demande pas
        from .color_panel import ColorPanel
        self.color_panel = ColorPanel(self)
        d11 = QDockWidget(tr('Couleur'), self)
        d11.setObjectName('couleur')
        d11.setWidget(self.color_panel)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, d11)
        d11.setVisible(False)
        self.dock_color = d11
        # « Dessins semblables » (demande du 28/11 : « recherche de forme devient un élément affichable en colonne ») :
        # un panneau de colonne (à droite d'office), son contenu fait la première fois qu'il paraît ; masqué tant qu'on
        # ne le demande pas (Fichier › Formes)
        d12 = QDockWidget(tr('Dessins semblables'), self)
        d12.setObjectName('formes')
        d12.setProperty('vd_court', tr('Formes'))        # le libellé de son onglet
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d12)
        d12.setVisible(False)
        d12.visibilityChanged.connect(lambda on: self.shape_panel() if on else None)   # remis par la session aussi
        self.dock_shapes = d12
        from .templates_panel import make_dock           # « Modèles FAO » (demande du 07/12) : un panneau de colonne,
        make_dock(self)                                  # son contenu fait la première fois qu'il paraît
        from .view3d_tab import make_docks               # « Éléments », « Usinages » : en 3D seulement (20/12)
        make_docks(self)
        from .guide import make_dock as make_guide       # « Guide des commandes » (F1, demande du 22/12)
        make_guide(self)
        from .fao_guard import Guard                     # formes à la base d'un parcours : l'alarme (17/11, 0 h 15)
        self.fao_guard = Guard(self)
        self.cam_panel.ops.itemSelectionChanged.connect(lambda: self.program_panel.follow_op())
        for dk in (d4, d5):                              # détachés : légèrement translucides (Options, FAO)
            dk.topLevelChanged.connect(lambda _f: self.apply_cam_opacity())
        from .overlay import Overlay
        self.overlays = {'paths': Overlay(self, d5, 'fao_liste'), 'palette': Overlay(self, d4, 'fao_parcours')}

    def _selection_info(self) -> None:
        """Taille et centre de la sélection (centre lu depuis l'origine du dessin)."""
        sel = self.canvas.selection
        bb = self.canvas.selection_bbox()
        if sel and bb:
            n = len(sel)
            kind = tr('Groupe(s)') if all(isinstance(s, Group) for s in sel) else tr('Courbe(s)')
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            ox, oy = self.canvas.origin
            cx, cy = (bb[0] + bb[2]) / 2 - ox, (bb[1] + bb[3]) / 2 - oy
            txt = (f'{n} {kind} (L {w:.3f} mm, H {h:.3f} mm)  '
                   f'[ Cx {cx:.3f} mm  Cy {cy:.3f} mm ]')
            # barre d'état, toujours : le périmètre des contours fermés, la longueur des ouverts (demande du 15/11,
            # 19 h 35)
            closed, opened = self.selection_lengths(limit=PERIMETER_LIVE_LIMIT) or (0.0, 0.0)
            if closed > 0:
                txt += '  ' + tr('Périmètre {0:.3f} mm').format(closed)
            if opened > 0:
                txt += '  ' + tr('Longueur {0:.3f} mm').format(opened)
        else:
            txt = ''
        self.lbl_sel.setText(txt)
        self.lbl_sel.setToolTip(txt)                     # fenêtre étroite : le texte coupé se lit dans la bulle
        self.ribbon.info.clear()                         # la barre d'état seule, au pied de la fenêtre : plus rien dans
        #                                                  la rangée des onglets (demande du 18/11 soir)
        self.dims.refresh()

    def _faces2d_by_face(self) -> bool:
        """Faces → calques 2D : un calque par face (réglage F10 › Général, clic droit du bouton) ?"""
        from .options import value
        return bool(value(self.settings, 'vue3d/faces2d_par_face'))

    def _faces2d_each(self, on: bool) -> None:
        """« Un calque par face » coché ou non : retenu (F10 › Général le montre aussi)."""
        self.settings.setValue('vue3d/faces2d_par_face', bool(on))
        self.statusBar().showMessage(tr('Faces → calques 2D : un calque par face') if on
                                     else tr('Faces → calques 2D : un calque par plan commun'), 5000)

    def resizeEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        super().resizeEvent(ev)
        self._hold_full_screen()

    def moveEvent(self, ev) -> None:                      # noqa: N802 (API Qt)
        super().moveEvent(ev)
        self._hold_full_screen()

    def dragEnterEvent(self, ev) -> None:                 # noqa: N802 (API Qt)
        # un glisser parti de VectorDrive (panneau, bibliothèque, onglet) n'ouvre jamais rien ; seuls les fichiers
        # qu'il lit sont acceptés (17/12)
        if ev.source() is None and self._droppable(self._local_files(ev.mimeData())):
            ev.setDropAction(Qt.DropAction.CopyAction)     # jamais déplacé : l'explorateur garde le fichier
            ev.accept()

    dragMoveEvent = dragEnterEvent                         # noqa: N815 (API Qt)

    def dropEvent(self, ev) -> None:                      # noqa: N802 (API Qt)
        files = self._local_files(ev.mimeData()) if ev.source() is None else []
        if self._droppable(files):
            ev.setDropAction(Qt.DropAction.CopyAction)
            ev.accept()                                    # ouverts après le dépôt : l'explorateur n'attend pas
            QTimer.singleShot(0, self, lambda: self._open_dropped(files))

    def changeEvent(self, ev) -> None:                     # noqa: N802 (API Qt)
        super().changeEvent(ev)
        if ev.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(0, self.fonts_rescan)         # retour dans VectorDrive : une police installée entre-temps

    def _close_later(self) -> None:
        """La fermeture demandée pendant un calcul ou une écriture, reprise quand il est fini."""
        from PySide6.QtWidgets import QApplication
        from . import progress
        if progress.busy() or QApplication.activeModalWidget() is not None:
            QTimer.singleShot(200, self, self._close_later)
            return
        self._close_waits = False
        self.close()

    def closeEvent(self, ev) -> None:
        from . import progress
        if getattr(self, '_session_due', False):         # les onglets de la session d'abord : fermée juste après
            self._close_due = True
            ev.ignore()
            return
        if progress.busy() and getattr(self, '_reopening', None) is None:    # l'écriture en cours s'arrêtait là
            ev.ignore()
            if not getattr(self, '_close_waits', False):
                self._close_waits = True
                self.statusBar().showMessage(tr('Fermeture dès que le calcul en cours est fini…'))
                QTimer.singleShot(200, self, self._close_later)
            return
        # les BAT commencés d'abord (19/12), une seule question ; fermeture refusée plus loin : ils sont toujours là
        if getattr(self, '_reopening', None) is None and not self._bat_leave(self.docs):
            ev.ignore()
            return
        self._bats_settled = True
        try:
            self._close_window(ev)
        finally:
            self._bats_settled = False
        if getattr(self, '_closing', False):
            for t in self.docs:
                self._bat_drop(t)

    def _close_window(self, ev) -> None:
        """La fermeture elle-même (`closeEvent`)."""
        from . import instance
        job = getattr(self, '_reopening', None)
        if job is not None:                              # (15/12) session en cours de reprise : fermée juste après,
            job.close_after = True                       # rien d'écrit à moitié
            ev.ignore()
            return
        box = getattr(self, '_font_editor_box', None)
        if box is not None and not box.ask_discard():    # le dessin se garde avec la session, pas la police en cours
            ev.ignore()
            return
        self.finish_typing()                             # le texte qui s'écrit est fini avant d'être gardé
        refused = self._open_before_closing()            # reçus à l'instant (double clic) : gardés avec la session
        saved = False
        if self.session_dir is not None:                 # session silencieuse : tout est gardé, sans question
            try:
                self.save_session()
                saved = True
            except Exception as ex:                      # disque plein, droits… : on demande, comme avant
                self.statusBar().showMessage(tr('Session non enregistrée : {0}').format(ex), 10000)
                keep, self.session_dir = self.session_dir, None
                ok = self._confirm_discard()
                self.session_dir = keep
                if not ok:
                    ev.ignore()
                    self._say_refused(refused)           # la fenêtre reste : dit à l'écran aussi
                    return
        if saved or self._confirm_discard():
            self._closing = True
            if not saved:                                # sans session : les onglets gardés à l'instant reviendront
                self._remember_reopen()                  # d'eux-mêmes au prochain lancement
            tabs = getattr(self, 'workspaces', None)
            for i in range(tabs.count() - 1, 0, -1) if tabs is not None else ():
                self.close_workspace(i)                 # logiciels encastrés arrêtés
            self._clear_autosave()
            lock = getattr(self, '_session_lock', None)
            if lock is not None:                         # la session est libre pour la fenêtre suivante
                lock.unlock()
                self._session_lock = None
                self.session_dir = None
            server, self._instance_server = getattr(self, '_instance_server', None), None
            if server is not None:                       # un lancement qui attend son accusé est coupé maintenant, la
                instance.hang_up(server)                 # session libre : il ouvre sa fenêtre, avec elle (19/12)
            self.remember_window()                       # sa place et sa taille : pour le prochain lancement
            self._release_favorites()                    # avant la destruction des commandes (plantage, 15/11)
            srv = getattr(self, '_agent_server', None)
            if srv is not None:                          # plus d'assistant sur une fenêtre fermée
                srv.stop()
            dock = getattr(self, 'dock_assistant', None)
            chat = dock.widget() if dock is not None else None
            if chat is not None and hasattr(chat, 'shutdown'):
                chat.shutdown()                          # la demande en cours s'arrête, plus aucun outil
            panel = getattr(self, '_shape_panel', None)
            if panel is not None:                        # Dessins semblables : ses changements retenus s'il est montré
                from shiboken6 import isValid            # (masqué : déjà faits ; ne pas écraser ceux d'une autre
                if isValid(panel):                       # fenêtre avec des réglages périmés)
                    if not self.dock_shapes.isHidden():
                        panel.save()
                    panel._closed = True                 # plus rien d'écrit (Qt masque ses panneaux à la fin, 1185)
            job = getattr(self, '_shape_job', None)
            if job is not None and job.running:          # l'index des formes : le fichier en cours fini, l'index gardé
                job.cancel()
                job.wait(5)
            ev.accept()
        else:
            ev.ignore()
            self._say_refused(refused)

    # --- reprendre une ancienne version portable (demandes du 27/11) ----------------------------------------------
    def adoption_text(self, res) -> str:
        """Le bilan d'une reprise (`app_update.Adopted`) : le dossier repris, les fichiers, les onglets passés avec
        leurs parcours, les dossiers favoris et de la bibli, le carnet de clients du BAT (`book_lines`), les fichiers
        remplacés et leur copie de secours, une copie arrêtée, les échecs — rien de passé sous silence."""
        lines = [tr('Repris de « {0} » ({1}) : {2} fichier(s), {3} onglet(s) avec leurs parcours, {4} dossier(s) '
                    'favori(s), {5} dossier(s) de la bibliothèque.').format(res.name, res.folder, res.copied, res.tabs,
                                                                     res.favorites, res.bibli)]
        replaced = list(getattr(res, 'replaced', None) or [])
        if replaced:
            lines.append(tr('Remplacé(s), copie de secours gardée : {0}').format(' ; '.join(replaced)))
        if getattr(res, 'stopped', False):
            lines.append(tr('Copie arrêtée : la bibliothèque et les données ne sont peut-être pas toutes reprises. '
                            'F10 › Mises à jour › « Reprendre d’une ancienne version… » la termine, sans rien '
                            'remplacer.'))
        if res.failed:
            more = len(res.failed) - 5
            shown = ' ; '.join(res.failed[:5]) + (f' … (+{more})' if more > 0 else '')
            lines.append(tr('Échecs : {0}').format(shown))
        if res.skipped:
            lines.append(tr('{0} fichier(s) déjà là, différent(s), gardé(s) tel(s) quel(s).').format(
                len(res.skipped)))
        if getattr(res, 'kept', 0):
            lines.append(tr('{0} réglage(s) déjà posé(s) ici gardé(s) (dossiers favoris et de la bibliothèque : '
                            'réunis).').format(res.kept))
        if getattr(res, 'book', None) is not None:
            lines += MainWindow.book_lines(res.book, res.book_taken, res.book_here, res.book_local, backups=False)
        if getattr(res, 'language', ''):
            lines.append(tr('La langue reprise (« {0} ») prendra effet au prochain lancement.').format(res.language))
        return '\n'.join(lines)

    def eventFilter(self, obj, ev):                      # noqa: N802 — API Qt
        """Clic droit sur le bouton d'un outil de forme (ruban, barres) :
        ses paramètres. Filtre posé sur toute l'application : sortie
        immédiate pour tout autre événement (souris, peinture…). Ctrl + une
        touche de la rangée des chiffres : `_digit_row`."""
        t = ev.type()
        if t == _SHORTCUT_OVERRIDE or t == _KEY_PRESS:
            return self._digit_row(ev)
        if t != _CONTEXT_MENU:
            return False
        r = getattr(self, 'ribbon', None)
        if r is not None and obj is r.tabBar():            # onglet du ruban : renommer, supprimer, nouvel onglet
            self._ribbon_tab_menu(r.tabBar().tabAt(ev.pos()), ev.globalPos())
            return True
        if obj is not None and (obj is getattr(self, 'fav_bar', None) or obj is getattr(self, 'te_quickbar', None)):
            self._fav_bar_menu(ev.globalPos())           # la barre des favoris, hors d'un bouton : les gérer
            return True
        from PySide6.QtWidgets import QToolButton
        if isinstance(obj, QToolButton) and obj.defaultAction() is not None \
                and obj.contextMenuPolicy() != Qt.ContextMenuPolicy.CustomContextMenu:   # le sien (colonnes)
            kw = self._button_menu_args(obj)
            if kw is not None:                           # le menu du ruban (aussi celui d'un résultat de la
                self._ribbon_button_menu(obj, ev.globalPos(), **kw)      # recherche des favoris : round 1175)
                return True
            settings = self._tool_settings(obj.defaultAction())
            if settings is not None:                     # hors du ruban (barres) : les réglages de l'outil
                settings()
                return True
        return super().eventFilter(obj, ev)

    def _digit_row(self, ev) -> bool:
        """Ctrl + une touche de la rangée des chiffres, quelle que soit la
        disposition du clavier : la commande de Ctrl+chiffre (AZERTY : Ctrl+&
        … Ctrl+à = Ctrl+1 … Ctrl+0, comme TypeEdit — Qt n'y voit que & é \" …).
        Avec Maj (le chiffre lui-même en AZERTY) : la même commande, si Ctrl+Maj+
        chiffre n'en a pas à lui. La touche qui donne déjà un chiffre sans Maj
        est laissée à Qt (pavé numérique compris : Qt y retrouve Ctrl+chiffre)."""
        import sys
        from PySide6.QtWidgets import QApplication
        if sys.platform != 'win32' or QApplication.activeModalWidget() is not None or \
                QApplication.activePopupWidget() is not None or hasattr(QApplication.activeWindow(), 'own_tab'):
            return False                                 # touches virtuelles de Windows ; fenêtre modale, BAT : à elle
        mods = ev.modifiers()
        if not mods & Qt.KeyboardModifier.ControlModifier or mods & Qt.KeyboardModifier.AltModifier:
            return False
        vk = ev.nativeVirtualKey()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if vk not in _VK_DIGITS or (not shift and Qt.Key.Key_0.value <= int(ev.key()) <= Qt.Key.Key_9.value):
            return False
        if ev.type() == _KEY_PRESS:                      # la commande est partie avec ShortcutOverride
            if getattr(self, '_digit_eaten', None) == vk:
                self._digit_eaten = None
                return True
            return False
        self._digit_eaten = None                         # nouvelle touche : rien en attente
        seqs = [QKeySequence('Ctrl+Shift+' + chr(vk))] if shift else []
        seqs.append(QKeySequence('Ctrl+' + chr(vk)))
        act = next((a for seq in seqs for a in self.A.values()
                    if a.isEnabled() and any(s == seq for s in a.shortcuts())), None)
        if act is None:
            return False
        ev.accept()                                      # aucun autre raccourci (Ctrl+- sur la touche 6 en AZERTY)
        self._digit_eaten = vk
        QTimer.singleShot(0, act.trigger)                # hors du traitement de la touche (fenêtre modale possible)
        return True

    def _minimal_group(self, g, title: str):
        """Points minimaux (F10 › Dessin) d'un groupe de hachures, d'ombre ou de tampon : ses tracés calculés avec le
        moins de nœuds possible, les objets d'origine tels quels. Le calcul (`curvefit.group_paths`, par paquets,
        annulable) ne touche pas au groupe ; les tracés sont affectés ici, dans le fil de l'interface. Annuler, ou
        un groupe trop chargé (`GROUP_MAX_NODES`) : tel que calculé."""
        fit = self.points_tolerance()
        if g is None or fit <= 0:
            return g
        from ..core import curvefit
        from .progress import Cancelled, run
        if curvefit.group_nodes(g) > curvefit.GROUP_MAX_NODES:
            self.statusBar().showMessage(tr('Points minimaux : plus de {0} nœuds, tracés laissés tels quels').format(
                curvefit.GROUP_MAX_NODES), 8000)
            return g
        try:
            got = run(self, title, curvefit.group_paths, g, fit)
        except Cancelled:
            return g
        for i, p in (got or {}).items():
            g.children[i].path = p
        return g
