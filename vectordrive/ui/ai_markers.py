"""Les marqueurs de l'assistant IA dans son panneau (demande du 17/12 : « possibilité d'ajouter marqueurs dessin pour
faciliter la rédaction d'instruction : on marque un point, une zone ronde ou rectangle, un contour, une sélection, une
surface. On peut alors les nommer pour y faire le focus ») : les boutons qui les posent, leur liste (afficher/masquer,
renommer au double clic, couleur, supprimer, focus), leur dessin par-dessus le plan de travail (un aperçu du canevas,
hors du document : ni enregistré comme objet, ni usiné, ni exporté, ni imprimé) et la citation `@nom` complétée à la
frappe dans la demande. La logique est dans `agent.markers`."""
from __future__ import annotations

import math

from PySide6.QtCore import QObject, QPointF, QRectF, QStringListModel, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QPainterPath, QPen, QPixmap, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QCompleter, QHBoxLayout, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..agent import markers as M
from ..i18n import tr
from .tools import ContourMoveTool, Tool

#: la clé de l'aperçu posé sur le canevas
OVERLAY_KEY = 'ia_marqueurs'
#: la nature de l'outil du canevas pendant qu'on pose un marqueur
TOOL_KEY = 'ia_marqueur'
#: en deçà (pixels), un glisser est un clic
DRAG_PX = 4.0


def _kind_label(kind: str) -> str:
    return {'point': tr('Point'), 'rond': tr('Zone ronde'), 'rectangle': tr('Zone rectangle'),
            'contour': tr('Contour'), 'selection': tr('Sélection'), 'surface': tr('Surface')}.get(kind, kind)


def _prompt(kind: str) -> str:
    return {'point': tr('Marqueur : cliquez le point'),
            'rond': tr('Marqueur : cliquez le centre puis glissez (ou cliquez) jusqu’au rayon'),
            'rectangle': tr('Marqueur : glissez le rectangle (ou cliquez deux coins)'),
            'contour': tr('Marqueur : cliquez sur le contour d’une forme'),
            'surface': tr('Marqueur : cliquez dans une région fermée')}.get(kind, '')


def _pen(color, w: float = 2.0, style=Qt.PenStyle.SolidLine) -> QPen:
    p = QPen(QColor(color), w, style)
    p.setCosmetic(True)
    return p


def _path_of(contours) -> QPainterPath:
    from ..core.geom import Path
    from .canvas import to_qpath
    return to_qpath(Path(list(contours)))


class MarkerTool(Tool):
    """Poser un marqueur au plan de travail : point (clic), zone ronde (centre puis rayon), rectangle (glisser ou deux
    clics), contour (clic sur un contour), surface (clic dans une région fermée). `done(géométrie)` reçoit le
    marqueur, puis l'outil rend la main ; Échap ou clic droit : abandon."""
    cursor = Qt.CursorShape.CrossCursor
    find = ContourMoveTool.find

    def __init__(self, canvas, kind: str, done):
        super().__init__(canvas)
        self.kind, self.done = kind, done
        self.a = self.b = None                           # premier point (centre, coin) et point courant
        self._down = None                                # point écran de l'appui
        self.over = None                                 # (forme, indice) du contour ou de la région sous le curseur
        if _prompt(kind):
            self.c.measured.emit(_prompt(kind))

    def _finish(self, geometry) -> None:
        cb, self.done = self.done, None
        self.a = self.b = self.over = None
        if cb is not None and geometry is not None:
            cb(geometry)
        self.c.toolFinished.emit()

    def _raw(self, sp):
        return self.c.to_doc(sp)

    def press(self, sp, dp, ev):
        k = self.kind
        if k == 'point':
            self._finish({'x': float(dp[0]), 'y': float(dp[1])})
        elif k == 'contour':
            hit = self.find(sp, self._raw(sp))
            if hit is None:
                self.c.measured.emit(tr('Aucun contour sous le pointeur : cliquez sur le trait d’une forme'))
                return
            self._finish({'objet': hit[0].id, 'contour': int(hit[1])})
        elif k == 'surface':
            x, y = self._raw(sp)
            got = M.surface_at(self.c.doc, x, y, shown=self.c.layer_shown)
            if got is None:
                self.c.measured.emit(tr('Aucune région fermée sous le pointeur'))
                return
            sh, oi, holes = got
            self._finish({'x': float(x), 'y': float(y), 'objet': sh.id, 'contour': int(oi), 'trous': list(holes)})
        elif self.a is None:                             # rond, rectangle : le premier point
            self.a = self.b = tuple(dp)
            self._down = QPointF(sp)
        else:                                            # le second clic
            self.b = tuple(dp)
            self._close()

    def move(self, sp, dp, ev):
        if self.kind in ('contour', 'surface'):
            raw = self._raw(sp)
            if self.kind == 'contour':
                self.over = self.find(sp, raw)
            else:
                got = M.surface_at(self.c.doc, raw[0], raw[1], shown=self.c.layer_shown)
                self.over = got
            self.c.overlay_update()
        elif self.a is not None:
            self.b = tuple(dp)
            self.c.overlay_update()

    def release(self, sp, dp, ev):
        if self.a is None or self._down is None:
            return
        if math.hypot(sp.x() - self._down.x(), sp.y() - self._down.y()) > DRAG_PX:
            self.b = tuple(dp)
            self._close()
        self._down = None                                # un simple clic : le second clic finira

    def _close(self) -> None:
        a, b = self.a, self.b
        if self.kind == 'rond':
            r = math.hypot(b[0] - a[0], b[1] - a[1])
            if r <= 1e-6:
                return
            self._finish({'cx': float(a[0]), 'cy': float(a[1]), 'r': float(r)})
        else:
            if abs(b[0] - a[0]) <= 1e-6 or abs(b[1] - a[1]) <= 1e-6:
                return
            self._finish({'x0': float(min(a[0], b[0])), 'y0': float(min(a[1], b[1])),
                          'x1': float(max(a[0], b[0])), 'y1': float(max(a[1], b[1]))})

    def paint(self, p):
        from ..core import geom
        color = M.COLORS[len(M.load(self.c.doc)) % len(M.COLORS)]
        if self.kind == 'contour' and self.over is not None:
            sh, ci = self.over
            if ci < len(sh.path.contours):
                self.preview(p, geom.Path([sh.path.contours[ci]]), color)
        elif self.kind == 'surface' and self.over is not None:
            sh, oi, holes = self.over
            cs = sh.path.contours
            q = _path_of([cs[i] for i in [oi] + list(holes) if i < len(cs)])
            p.save()
            p.setTransform(self.c.view())
            fill = QColor(color)
            fill.setAlpha(60)
            p.setBrush(QBrush(fill))
            p.setPen(_pen(color))
            p.drawPath(q)
            p.restore()
        elif self.a is not None and self.b is not None:
            a, b = self.a, self.b
            if self.kind == 'rond':
                r = max(math.hypot(b[0] - a[0], b[1] - a[1]), 1e-6)
                self.preview(p, geom.Path([geom.circle((a[0], a[1]), r)]), color)
            else:
                self.preview(p, geom.Path([geom.rect(min(a[0], b[0]), min(a[1], b[1]), abs(b[0] - a[0]),
                                                     abs(b[1] - a[1]))]), color)

    def cancel(self):
        self.a = self.b = self.over = self._down = None
        self.done = None


M_GEOMETRY = {'rond': ('cx', 'cy', 'r'), 'rectangle': ('x0', 'y0', 'x1', 'y1'), 'selection': ('objets',),
              'contour': ('objet', 'contour'), 'surface': ('objet', 'contour', 'trous')}   # ce qui fait une zone


class MarkerOverlay:
    """Les marqueurs visibles du dessin affiché, peints par-dessus le plan de travail (`Canvas.set_overlay`) : jamais
    dans le document. Le canevas est partagé par les onglets : on lit toujours `canvas.doc`.

    Peints une fois dans une image gardée (avec leurs remplissages translucides) : un repeint du canevas (pointeur,
    accrochage…) ne fait que la poser. Elle est refaite quand la vue, la taille, les marqueurs ou le dessin
    changent (`gen` : augmenté par `MarkersBox.doc_changed` à chaque changement du dessin)."""

    def __init__(self):
        self.gen = 0
        self._key = None
        self._pm = None
        self._memo = {}

    def invalidate(self) -> None:
        self.gen += 1

    def paint(self, p, canvas) -> None:
        doc = canvas.doc
        raw = (getattr(doc, 'extra', None) or {}).get(M.KEY)
        if not raw:
            return
        t = canvas.view()
        dpr = canvas.devicePixelRatioF()
        key = (id(doc), self.gen, repr(raw), canvas.width(), canvas.height(), dpr,
               t.m11(), t.m12(), t.m21(), t.m22(), t.dx(), t.dy())
        if key != self._key or self._pm is None:
            from PySide6.QtGui import QPainter
            pm = QPixmap(max(1, int(canvas.width() * dpr)), max(1, int(canvas.height() * dpr)))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            q.setFont(p.font())
            try:
                self._draw(q, canvas)
            finally:
                q.end()
            self._pm, self._key = pm, key
        p.drawPixmap(0, 0, self._pm)

    def _draw(self, p, canvas) -> None:
        doc = canvas.doc
        shown = [m for m in M.load(doc) if m.get('visible', True)]
        if not shown:
            return
        idx = M.index(doc) if any(m['type'] in ('contour', 'surface', 'selection') for m in shown) else {}
        font = QFont(p.font())
        font.setBold(True)
        font.setPointSizeF(max(7.0, font.pointSizeF() * 0.9))
        self._memo = {}                                  # un même contour marqué plusieurs fois : un seul tracé
        for m in shown:
            color = QColor(m.get('couleur') or M.COLORS[0])
            if not color.isValid():
                color = QColor(M.COLORS[0])
            anchor = self._shape(p, canvas, m, idx, color)
            if anchor is not None:
                self._label(p, canvas, anchor, m['nom'] + (' ?' if M.missing(idx, m) else ''), color, font)
        self._memo = {}

    def _qpath(self, idx, m, holes: bool):
        """Le tracé (coordonnées du dessin) du contour d'un marqueur, avec ses trous pour une surface."""
        key = (m.get('objet'), m.get('contour'), tuple(m.get('trous', ())) if holes else None)
        got = self._memo.get(key)
        if got is None:
            got = self._memo[key] = _path_of([M.contour_of(idx, m)] + (M.holes_of(idx, m) if holes else []))
        return got

    def _shape(self, p, canvas, m, idx, color):
        """Le marqueur dessiné ; rend son point d'étiquette (dessin), None s'il n'a plus de géométrie."""
        k = m['type']
        p.save()
        try:
            if k == 'point':
                s = canvas.to_screen(m['x'], m['y'])
                p.setPen(_pen(color, 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(s, 6, 6)
                p.drawLine(QPointF(s.x() - 10, s.y()), QPointF(s.x() + 10, s.y()))
                p.drawLine(QPointF(s.x(), s.y() - 10), QPointF(s.x(), s.y() + 10))
                return (m['x'], m['y'])
            box = M.focus_box(canvas.doc, m, idx, margin=0.0)
            if box is None:
                return None
            same = ('zone', k, color.rgba()) + tuple(str(m.get(f)) for f in M_GEOMETRY.get(k, ()))
            if same in self._memo:                       # la même zone de la même couleur déjà peinte : son
                return (box[0], box[3])                  # étiquette seulement (le voile ne s'épaissit pas)
            self._memo[same] = True
            p.setTransform(canvas.view())
            fill = QColor(color)
            fill.setAlpha(45)
            if k == 'rond':
                p.setPen(_pen(color, 2, Qt.PenStyle.DashLine))
                p.setBrush(QBrush(fill))
                p.drawEllipse(QPointF(m['cx'], m['cy']), m['r'], m['r'])
            elif k == 'rectangle':
                p.setPen(_pen(color, 2, Qt.PenStyle.DashLine))
                p.setBrush(QBrush(fill))
                p.drawRect(QRectF(box[0], box[1], box[2] - box[0], box[3] - box[1]))
            elif k == 'selection':
                p.setPen(_pen(color, 1.5, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                for i in m['objets']:
                    bb = idx[i][0].bbox() if i in idx else None
                    if bb:
                        p.drawRect(QRectF(bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1]))
            elif k == 'contour':
                p.setPen(_pen(color, 3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(self._qpath(idx, m, False))
            else:                                        # surface : la région pleine et ses trous
                p.setPen(_pen(color, 2))
                p.setBrush(QBrush(fill))
                p.drawPath(self._qpath(idx, m, True))
            return (box[0], box[3])
        finally:
            p.restore()

    @staticmethod
    def _label(p, canvas, at, text, color, font) -> None:
        s = canvas.to_screen(*at)
        fm = QFontMetrics(font)
        w, h = fm.horizontalAdvance(text) + 8, fm.height() + 2
        r = QRectF(s.x() + 4, s.y() - h - 4, w, h)
        p.save()
        p.setFont(font)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(color))
        p.drawRoundedRect(r, 3, 3)
        p.setPen(QPen(QColor('#ffffff')))
        p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), text)
        p.restore()


class MentionCompleter(QObject):
    """La citation `@nom` complétée à la frappe dans la demande : après un @, les marqueurs dont le nom commence par
    ce qui est tapé ; Entrée ou Tab (ou un clic) met le nom choisi."""

    def __init__(self, box, edit):
        super().__init__(edit)
        self.box, self.edit = box, edit
        self.model = QStringListModel([], self)
        self.completer = QCompleter(self.model, self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer.setWidget(edit)
        self.completer.activated.connect(lambda t: self.insert(t))
        self._just = False                               # un nom vient d'être mis : la touche qui l'a pris ne passe pas
        edit.textChanged.connect(lambda: self.update())
        edit.mention_open = lambda: self.completer.popup().isVisible()
        edit.mention_key = self.key                      # `PlainInput.keyPressEvent` la consulte d'abord

    def update(self) -> list:
        """Les noms proposés pour la citation en cours (popup montrée), [] s'il n'y en a pas."""
        popup = self.completer.popup()
        if self._just:
            return []
        cur = self.edit.textCursor()
        got = M.mention_prefix(self.edit.toPlainText(), cur.position())
        names = M.completions(got[1], self.box.markers()) if got else []
        if not names or (len(names) == 1 and names[0].lower() == got[1].lower()):
            popup.hide()
            return []
        self.model.setStringList(names)
        self.completer.setCompletionPrefix('')
        rect = self.edit.cursorRect()
        rect.setWidth(max(120, popup.sizeHintForColumn(0) + 24))
        self.completer.complete(rect)
        return names

    def insert(self, name: str) -> bool:
        """Le nom mis à la place de ce qui suit le @ (suivi d'une espace)."""
        cur = self.edit.textCursor()
        got = M.mention_prefix(self.edit.toPlainText(), cur.position())
        if got is None or not name:
            return False
        self._just = True
        end = cur.position()
        cur.setPosition(got[0] + 1)
        cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(name + ' ')
        self.edit.setTextCursor(cur)
        self.completer.popup().hide()
        QTimer.singleShot(0, lambda: setattr(self, '_just', False))
        return True

    def key(self, ev) -> bool:
        """La touche qui choisit dans la liste ouverte, prise ici (rien de plus dans la demande) : Entrée ou Tab
        mettent la ligne courante (la 1re s'il n'y en a pas), Échap ou Maj+Tab ferment la liste. Rend vrai si la
        touche est prise. QCompleter passe la touche à l'éditeur avant son propre traitement : acceptée ici, il
        ne fait plus rien — d'où le choix fait ici."""
        k = ev.key()
        pick = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab)
        if k not in pick + (Qt.Key.Key_Backtab, Qt.Key.Key_Escape) \
                or ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return False
        popup = self.completer.popup()
        if popup.isVisible():
            if k in pick:
                row = popup.currentIndex()
                names = self.model.stringList()
                name = str(row.data()) if row.isValid() and row.data() else (names[0] if names else '')
                popup.hide()
                self.insert(name)
            else:
                popup.hide()
            return True
        return self._just


class MarkersBox(QWidget):
    """« Marqueurs » dans le panneau de l'assistant : un onglet à côté de la discussion (`wrap`, il en partage la
    place : le panneau ne grandit pas), « Ajouter ▾ » (les six natures), « Focus » et « Supprimer » dans le coin des
    onglets, la liste du dessin affiché (case : montré ; double clic : renommer ; Suppr) ; le clic droit sur la
    liste : Focus, Renommer, Couleur, Masquer/Afficher, Supprimer, et les six natures."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.win = panel, panel.win
        self._filling = False
        self.completer = None
        self.tabs = None                                 # les onglets Discussion | Marqueurs (`wrap`)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(2)
        from PySide6.QtWidgets import QMenu
        self.btn_new = QToolButton()
        self.btn_new.setText(tr('Ajouter'))
        self.btn_new.setToolTip(tr('Poser un marqueur sur le dessin'))
        self.btn_new.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        kinds = QMenu(self.btn_new)
        kinds.setToolTipsVisible(True)
        tips = {'point': tr('Un point : un clic (accroché)'),
                'rond': tr('Une zone ronde : le centre, puis le rayon à la souris'),
                'rectangle': tr('Une zone rectangle : glisser'),
                'contour': tr('Un contour : un clic sur le contour d’une forme (l’objet et le contour retenus)'),
                'selection': tr('La sélection actuelle, figée (les objets retenus)'),
                'surface': tr('Une surface : un clic dans une région fermée (la forme pleine avec ses trous)')}
        self.kind_actions = {}
        for kind in M.KIND_KEYS:
            act = kinds.addAction(_kind_label(kind), lambda k=kind: self.start(k))
            act.setToolTip(tips[kind])
            self.kind_actions[kind] = act
        self.btn_new.setMenu(kinds)
        v = lay
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([tr('Nom'), tr('Nature')])
        self.tree.setRootIsDecorated(False)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setMinimumHeight(self.fontMetrics().lineSpacing() * 2)     # la place de la discussion, pas plus
        self.tree.setToolTip(tr('Case : afficher ou masquer ; double clic : renommer ; clic droit : focus, couleur, '
                                'supprimer'))
        self.tree.itemChanged.connect(lambda it, col: self._changed(it, col))
        self.tree.itemDoubleClicked.connect(lambda it, col: self.tree.editItem(it, 0))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(lambda pos: self.menu(pos))
        v.addWidget(self.tree, 1)
        # Focus, Supprimer et Ajouter : dans le coin des onglets (la liste seule dans l'onglet : quand le
        # panneau est bas, elle défile au lieu d'être recouverte)
        self.corner = QWidget()
        row = QHBoxLayout(self.corner)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.btn_focus = QToolButton()
        self.btn_focus.setText(tr('Focus'))
        self.btn_focus.setToolTip(tr('La vue cadrée sur le marqueur choisi, ses objets sélectionnés'))
        self.btn_focus.clicked.connect(lambda _=False: self.focus())
        self.btn_remove = QToolButton()
        self.btn_remove.setText(tr('Supprimer'))
        self.btn_remove.setToolTip(tr('Le marqueur seulement (touche Suppr dans la liste) : le dessin ne change pas'))
        self.btn_remove.clicked.connect(lambda _=False: self.remove())
        for b in (self.btn_focus, self.btn_remove, self.btn_new):
            row.addWidget(b)
        from PySide6.QtGui import QKeySequence, QShortcut
        key = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.tree)
        key.setContext(Qt.ShortcutContext.WidgetShortcut)
        key.activated.connect(lambda: self.remove())
        self.overlay = MarkerOverlay()
        canvas = getattr(self.win, 'canvas', None)
        if canvas is not None:
            canvas.set_overlay(OVERLAY_KEY, self.overlay)
        # le dessin changé (documentChanged, Supprimer, Ctrl+Z…) : `MainWindow._on_doc_changed` appelle doc_changed
        self.refresh()

    # --- le dessin affiché ------------------------------------------------------------------------------------
    def doc(self):
        return getattr(getattr(self.win, 'canvas', None), 'doc', None)

    def markers(self) -> list:
        return M.load(self.doc())

    def _say(self, text: str) -> None:
        self.panel.status.setText(text)

    def _touched(self) -> None:
        """Le dessin marqué modifié (les marqueurs vont dans son .vdz) ; la liste et le canevas redits."""
        doc = self.doc()
        tab = self.panel._current_tab()
        self.panel._mark_doc(doc, tab, True)
        self.refresh()
        canvas = getattr(self.win, 'canvas', None)
        if canvas is not None:
            canvas.overlay_update()

    def doc_changed(self) -> None:
        """Le dessin a changé (objet supprimé, rendu par Ctrl+Z…) : les orphelins redits dans la liste, l'image des
        marqueurs refaite au prochain repeint."""
        self.overlay.invalidate()
        try:
            if self.markers() or self.tree.topLevelItemCount():
                self.refresh()
        except RuntimeError:                             # le panneau détruit avant la fenêtre
            pass

    def showEvent(self, ev):                             # noqa: N802 — nom imposé par Qt
        """La liste montrée : redite (le dessin a pu changer pendant qu'elle était cachée)."""
        super().showEvent(ev)
        self.doc_changed()

    # --- la liste ---------------------------------------------------------------------------------------------
    def wrap(self, discussion):
        """Les onglets « Discussion » (`discussion` : la pile des discussions du panneau) et « Marqueurs » (cette
        liste), « Ajouter ▾ » dans leur coin ; rend le widget à mettre dans le panneau."""
        from PySide6.QtWidgets import QTabWidget
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(discussion, tr('Discussion'))
        self.tabs.addTab(self, tr('Marqueurs'))
        self.tabs.setTabToolTip(1, tr('Des repères posés sur le dessin (point, zone, contour, sélection, surface), '
                                      'nommés, à citer dans la demande par @nom (par exemple @M1) : sa géométrie '
                                      'exacte part avec elle. Hors de l’historique du dessin (Ctrl+Z ne les touche '
                                      'pas), gardés dans le .vdz, jamais usinés, exportés ni imprimés'))
        self.tabs.setCornerWidget(self.corner, Qt.Corner.TopRightCorner)
        self.tabs.currentChanged.connect(lambda _i: self._corner())
        self._corner()
        self.refresh()
        return self.tabs

    def _corner(self) -> None:
        """Focus et Supprimer : montrés avec la liste seulement (renommer : double clic) ; Ajouter toujours."""
        on = self.tabs is not None and self.tabs.currentIndex() == 1
        for b in (self.btn_focus, self.btn_remove):
            b.setVisible(on)

    def expand(self, on: bool) -> None:
        """La liste des marqueurs montrée (sinon la discussion)."""
        if self.tabs is not None:
            self.tabs.setCurrentIndex(1 if on else 0)

    def refresh(self) -> None:
        """La liste des marqueurs du dessin affiché (orphelins signalés)."""
        doc = self.doc()
        markers = M.load(doc)
        idx = M.index(doc) if any(m['type'] in ('contour', 'surface', 'selection') for m in markers) else {}
        keep = self.current_name()
        self._filling = True
        try:
            self.tree.clear()
            for m in markers:
                it = QTreeWidgetItem([m['nom'], _kind_label(m['type'])])
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Checked if m.get('visible', True) else Qt.CheckState.Unchecked)
                it.setData(0, Qt.ItemDataRole.UserRole, m['nom'])
                pm = QPixmap(12, 12)
                pm.fill(QColor(m.get('couleur') or M.COLORS[0]))
                it.setIcon(0, QIcon(pm))
                gone = M.missing(idx, m)
                if gone:
                    it.setText(1, _kind_label(m['type']) + ' — ' + tr('orphelin'))
                    it.setToolTip(1, tr('Un objet de ce marqueur a été supprimé ou changé : le marqueur reste, sa '
                                        'géométrie est perdue'))
                    it.setForeground(1, QBrush(QColor('#c92a2a')))
                self.tree.addTopLevelItem(it)
                if m['nom'] == keep:
                    self.tree.setCurrentItem(it)
        finally:
            self._filling = False
        self.tree.resizeColumnToContents(0)
        n = len(markers)
        if self.tabs is not None:
            self.tabs.setTabText(1, tr('Marqueurs ({0})').format(n) if n else tr('Marqueurs'))
        for b in (self.btn_focus, self.btn_remove):
            b.setEnabled(bool(n))

    def current_name(self) -> str:
        it = self.tree.currentItem()
        return str(it.data(0, Qt.ItemDataRole.UserRole) or '') if it is not None else ''

    def _item(self, name: str):
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if str(it.data(0, Qt.ItemDataRole.UserRole) or '').lower() == str(name).lower():
                return it
        return None

    def _changed(self, it, col: int) -> None:
        if self._filling or col != 0:
            return
        old = str(it.data(0, Qt.ItemDataRole.UserRole) or '')
        m = M.find(self.markers(), old)
        if m is None:
            return
        on = it.checkState(0) == Qt.CheckState.Checked
        if on != bool(m.get('visible', True)):
            self.set_visible(old, on)
            return
        if it.text(0) != old:
            name = it.text(0)
            QTimer.singleShot(0, lambda: self.rename(old, name))     # pas pendant la fin de l'édition

    # --- poser ------------------------------------------------------------------------------------------------
    def start(self, kind: str) -> bool:
        """Poser un marqueur : la sélection figée tout de suite ; les autres à la souris au plan de travail."""
        canvas = getattr(self.win, 'canvas', None)
        if canvas is None or self.doc() is None:
            return False
        if kind == 'selection':
            sel = list(getattr(canvas, 'selection', None) or [])
            if not sel:
                self._say(tr('Sélectionnez d’abord les objets à marquer'))
                return False
            return self.add('selection', {'objets': [it.id for it in sel]}) is not None
        if canvas.tool_obj is not None:
            canvas.tool_obj.cancel()
        canvas.tool = TOOL_KEY
        canvas.snap.clear_tracking()
        canvas.tool_obj = MarkerTool(canvas, kind, lambda g, k=kind: self.add(k, g))
        canvas.setCursor(canvas.tool_obj.cursor)
        canvas.setFocus()
        self._say(_prompt(kind))
        return True

    def add(self, kind: str, geometry: dict, name: str = '') -> dict | None:
        """Un marqueur posé dans le dessin affiché ; rend le marqueur (None : refusé, dit)."""
        try:
            m = M.add(self.doc(), kind, geometry, name=name)
        except ValueError as ex:
            self._say(tr('Trop de marqueurs dans ce dessin') if 'too many' in str(ex) else
                      tr('Marqueur refusé : nom déjà pris ou géométrie illisible'))
            return None
        self._touched()
        self.expand(True)
        it = self._item(m['nom'])
        if it is not None:
            self.tree.setCurrentItem(it)
        self._say(tr('Marqueur {0} posé : citez-le par @{0} dans la demande').format(m['nom']))
        return m

    # --- changer ----------------------------------------------------------------------------------------------
    def rename(self, old: str, new: str) -> bool:
        m = M.change(self.doc(), old, nom=new)
        if m is None:
            self._say(tr('Nom refusé : vide, déjà pris, ou avec @ ou crochets'))
            self.refresh()
            return False
        self._touched()
        it = self._item(m['nom'])
        if it is not None:
            self.tree.setCurrentItem(it)
        return True

    def edit_name(self, name: str = '') -> None:
        it = self._item(name) if name else self.tree.currentItem()
        if it is not None:
            self.tree.setCurrentItem(it)
            self.tree.editItem(it, 0)

    def set_visible(self, name: str, on: bool) -> bool:
        if M.change(self.doc(), name, visible=on) is None:
            return False
        self._touched()
        return True

    def set_color(self, name: str, color=None) -> bool:
        """La couleur d'un marqueur ; sans `color` : choisie dans la fenêtre des couleurs."""
        if color is None:
            from PySide6.QtWidgets import QColorDialog
            m = M.find(self.markers(), name)
            got = QColorDialog.getColor(QColor(m.get('couleur') if m else M.COLORS[0]), self, tr('Couleur du marqueur'))
            if not got.isValid():
                return False
            color = got.name()
        if not QColor(color).isValid() or M.change(self.doc(), name, couleur=QColor(color).name()) is None:
            return False
        self._touched()
        return True

    def remove(self, name: str = '') -> bool:
        name = name or self.current_name()
        if not name or not M.remove(self.doc(), name):
            return False
        self._touched()
        self._say(tr('Marqueur {0} supprimé (le dessin ne change pas)').format(name))
        return True

    def focus(self, name: str = '') -> dict | None:
        """Le focus sur un marqueur : la vue cadrée, ses objets sélectionnés."""
        m = M.find(self.markers(), name or self.current_name())
        canvas = getattr(self.win, 'canvas', None)
        if m is None or canvas is None:
            return None
        got = M.focus(canvas, m)
        self._say(tr('Marqueur {0} : orphelin, son objet a été supprimé').format(m['nom']) if got['orphan'] and
                  not got['bbox'] else tr('Focus sur {0}').format(m['nom']))
        return got

    def menu(self, pos, exec_menu: bool = True):
        """Le clic droit sur la liste ; `exec_menu` faux : le menu construit, pas montré (essais)."""
        from PySide6.QtWidgets import QMenu
        it = self.tree.itemAt(pos) if pos is not None else self.tree.currentItem()
        m = QMenu(self.tree)
        if it is not None:
            self.tree.setCurrentItem(it)
            name = str(it.data(0, Qt.ItemDataRole.UserRole) or '')
            on = it.checkState(0) == Qt.CheckState.Checked
            m.addAction(tr('Focus'), lambda: self.focus(name))
            m.addAction(tr('Renommer'), lambda: self.edit_name(name))
            m.addAction(tr('Couleur…'), lambda: self.set_color(name))
            m.addAction(tr('Masquer') if on else tr('Afficher'), lambda: self.set_visible(name, not on))
            m.addSeparator()
            m.addAction(tr('Supprimer'), lambda: self.remove(name))
        for kind in M.KIND_KEYS:
            m.addAction(tr('Nouveau : {0}').format(_kind_label(kind)), lambda k=kind: self.start(k))
        if exec_menu:
            m.exec(self.tree.viewport().mapToGlobal(pos))
            m.deleteLater()
        return m

    # --- la demande -----------------------------------------------------------------------------------------
    def attach_input(self, edit) -> None:
        """La citation @nom complétée à la frappe dans `edit` (la demande)."""
        self.completer = MentionCompleter(self, edit)

    def context_for(self, text: str) -> tuple:
        """(bloc à joindre à la demande, noms cités) pour les marqueurs que `text` cite par @nom."""
        doc = self.doc()
        got = M.cited(text, M.load(doc))
        return M.context(doc, got), [m['nom'] for m in got]
