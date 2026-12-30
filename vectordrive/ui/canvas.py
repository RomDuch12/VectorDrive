"""Plan de travail : affichage, zoom, sélection, déplacement, outils.

Repère du document : mm, Y vers le haut. Repère écran : pixels, Y vers le
bas. `view` = transformation document → écran (échelle + décalage).

Le rendu passe par QPainter avec un cache de `QPainterPath` par objet ;
un moteur GPU (QRhi) prendra le relais pour les très gros fichiers.
"""
from __future__ import annotations

import collections
import math
import threading
import time
import weakref

from PySide6.QtCore import QByteArray, QDataStream, QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QFont, QPolygonF, QColor, QKeyEvent, QMouseEvent, QPainter,
                           QPainterPath, QPainterPathStroker, QPen, QPixmap, QTransform,
                           QWheelEvent)
from PySide6.QtWidgets import QWidget

from ..cam import travel
from ..core import geom, geom_native, scene_native
from ..core.document import Document, Group, Image, Item, Shape, Text
from ..core.geom import Affine, Conic, Cubic, Line, Path
from ..core.snap import LABELS as SNAP_LABELS, Snap
from .theme import canvas_colors, ink

HANDLE_PX = 7
#: glisser-déposer de la sélection du dessin (vers la Bibliothèque) : le contenu est la sélection elle-même
SELECTION_MIME = 'application/x-vectordrive-selection'


def selection_token() -> bytes:
    """Ce que porte le glisser-déposer de la sélection : cette instance. Venu d'une autre, il est refusé (la
    sélection à enregistrer ou à déplacer n'est pas la sienne)."""
    import os
    return str(os.getpid()).encode('ascii')


def own_selection_drag(ev) -> bool:
    """Un glisser-déposer de la sélection du dessin parti de cette instance ?"""
    md = ev.mimeData()
    return md.hasFormat(SELECTION_MIME) and bytes(md.data(SELECTION_MIME)) == selection_token()


PICK_PX = 5
#: réglages de la gomme d'office (clic droit sur son bouton, `Canvas.eraser_opts`) : bout (angle en degrés, rondeur
#: en %), écart des courbes réajustées (mm), cible (« auto » : la sélection s'il y en a une, sinon tout)
ERASER_OPTS = {'angle': 0.0, 'roundness': 100.0, 'precision': 0.01, 'target': 'auto'}
#: au-delà de ce nombre de formes approchées (≈ 0,3 s de calcul), la gomme calcule hors du fil de l'interface, avec
#: la barre d'attente (et Annuler)
ERASE_THREAD_SHAPES = 250
#: rectangle de sélection qui prend les objets touchés (touche E : entièrement inclus)
CROSSING_COLOR = '#2e9e4f'


def canvas_background(cc: dict, height: int):
    """Fond du plan de travail : uni, ou dégradé vertical (bg vers bg2)."""
    from PySide6.QtGui import QBrush, QLinearGradient
    if cc.get('bg2') and cc['bg2'] != cc['bg']:
        g = QLinearGradient(0, 0, 0, max(1, height))
        g.setColorAt(0, QColor(cc['bg']))
        g.setColorAt(1, QColor(cc['bg2']))
        return QBrush(g)
    return QColor(cc['bg'])


def conic_cubics_fast(c: Conic, tol: float = 1e-3) -> list:
    """Cubiques d'un arc conique (w < 1 : arc d'ellipse ou de cercle) pour
    l'affichage, sans recherche adaptative : coupes au milieu exactes
    (w' = √((1 + w) / 2)) autant que l'erreur estimée (rayon × θ⁶ / 55 000,
    θ l'angle de l'arc) l'exige, puis une cubique par morceau, points de
    contrôle à 4w / (3(1 + w)) des tangentes. Rend des quadruplets de points."""
    w = c.w
    if not 0.0 < w < 1.0:
        return [(cb.p0, cb.p1, cb.p2, cb.p3) for cb in c.to_cubics(tol)]
    p0, p1, p2 = c.p0, c.p1, c.p2
    theta = 2.0 * math.acos(w)
    sh = math.sin(theta / 2)
    chord = math.hypot(p2[0] - p0[0], p2[1] - p0[1])
    r = chord / (2.0 * sh) if sh > 1e-12 else 0.0
    err = r * theta ** 6 / 55000.0
    depth = 0
    while err > tol and depth < 6:
        err /= 64.0                                   # θ moitié : θ⁶ / 64
        depth += 1
    pieces = [(p0, p1, p2, w)]
    for _ in range(depth):
        nxt = []
        for a0, a1, a2, ww in pieces:
            k = 1.0 + ww
            m1 = ((a0[0] + ww * a1[0]) / k, (a0[1] + ww * a1[1]) / k)
            m2 = ((ww * a1[0] + a2[0]) / k, (ww * a1[1] + a2[1]) / k)
            mid = ((a0[0] + 2 * ww * a1[0] + a2[0]) / (2 * k), (a0[1] + 2 * ww * a1[1] + a2[1]) / (2 * k))
            w2 = math.sqrt(k / 2.0)
            nxt += [(a0, m1, mid, w2), (mid, m2, a2, w2)]
        pieces = nxt
    out = []
    for a0, a1, a2, ww in pieces:
        f = 4.0 * ww / (3.0 * (1.0 + ww))
        out.append((a0, (a0[0] + f * (a1[0] - a0[0]), a0[1] + f * (a1[1] - a0[1])),
                    (a2[0] + f * (a1[0] - a2[0]), a2[1] + f * (a1[1] - a2[1])), a2))
    return out


#: segments à partir desquels `to_qpath` passe par le moteur natif (en dessous, Qt point par point va plus vite)
QPATH_MIN = 24


def to_qpath(p: Path) -> QPainterPath:
    q = QPainterPath()
    # le même chemin, écrit d'un bloc (23/12)
    data = geom_native.qpath_bytes(p) if p.segment_count() >= QPATH_MIN else None
    if data is not None:
        ds = QDataStream(QByteArray(data))
        ds >> q
        if ds.status() == QDataStream.Status.Ok:
            return q
        q = QPainterPath()
    q.setFillRule(Qt.FillRule.OddEvenFill)
    for c in p.contours:
        if not c.segments:
            continue
        q.moveTo(*c.start)
        for s in c.segments:
            if isinstance(s, Line):
                q.lineTo(*s.p1)
            elif isinstance(s, Cubic):
                q.cubicTo(*s.p1, *s.p2, *s.p3)
            elif isinstance(s, Conic):
                if abs(s.w - 1) < 1e-12:
                    q.quadTo(*s.p1, *s.p2)
                else:
                    for _a, c1, c2, c3 in conic_cubics_fast(s, 1e-3):
                        q.cubicTo(*c1, *c2, *c3)
        if c.closed:
            q.closeSubpath()
    return q


def dib_to_qimage(data: bytes):
    """DIB (BITMAPINFOHEADER + palette + pixels) → QImage, via un en-tête
    de fichier BMP reconstitué."""
    import struct
    from ..core import safe_image
    if len(data) < 40:
        return None
    hsize, _w, _h, _pl, bpp, _comp, _sz, _x, _y, clr_used = struct.unpack_from('<IiiHHIIiiI', data, 0)
    ncol = clr_used or (1 << bpp if bpp <= 8 else 0)
    off = 14 + hsize + 4 * ncol
    if off > 14 + len(data):                             # palette plus longue que l'image : abîmée
        return None
    bmp = b'BM' + struct.pack('<IHHI', 14 + len(data), 0, 0, off) + data
    img = safe_image.decode(bmp)
    return None if img.isNull() else img


def display_entry(src) -> tuple:
    """(tracé, QPainterPath, rectangle) : une entrée du cache d'affichage (`Canvas._entry`)."""
    q = to_qpath(src)
    return src, q, _cull_rect(q)


def item_path(it: Item) -> Path | None:
    if isinstance(it, Shape):
        return it.path
    if isinstance(it, Text):
        if it.outline is None:
            _late_outline(it)
        return it.outline
    return None


def _known_path(it: Item) -> Path | None:
    """`item_path` sans calculer le tracé d'un texte qui n'en a pas encore."""
    return it.path if isinstance(it, Shape) else getattr(it, 'outline', None)


#: textes restés sans tracé (police absente ou illisible) : {id : (réf. faible, police, chaîne)} — pas d'essai à chaque
#: rendu, un nouvel essai si la police ou la chaîne change
_NO_OUTLINE: dict = {}


def _late_outline(t: Text) -> None:
    """Texte lu sans tracé (DXF, conversion…) : tracé au premier affichage et gardé dans le texte (demande du 15/11 :
    les cotes des dessins d'outils ne s'affichaient pas). Police absente : rien — pas de police de remplacement ici,
    le texte passe par `missing_fonts` (VD Géo dans une copie de son calque)."""
    if not (t.text or '').strip():
        return
    got = _NO_OUTLINE.get(id(t))
    if got is not None and got[0]() is t and got[1:] == (t.font, t.text):
        return
    from ..core import missing_fonts as MF
    from ..core import text as TX
    try:
        if not MF.absent(t):
            t.outline = TX.outline_for(t)
    except Exception:                                    # noqa: BLE001 — police illisible : le texte reste sans tracé
        pass
    if t.outline is None:
        if len(_NO_OUTLINE) > 20000:
            _NO_OUTLINE.clear()
        _NO_OUTLINE[id(t)] = (weakref.ref(t), t.font, t.text)


def _transformed_shapes(items: list, m, qt: QTransform | None, entries: list, at: int = 0, n: int = 0) -> list:
    """Fil de travail (`Canvas._transform_big`) : [(forme transformée, entrée du cache d'affichage ou None)] — le
    chemin d'affichage d'avant transformé par Qt (QPainterPath : permis hors du fil de l'interface), comme dans
    `transform_selection`. Ne touche ni au dessin ni à la vue. `m` : la matrice de toutes (`qt`, la même pour Qt), ou
    la liste d'une matrice par forme ; `at`, `n` : rang de la première et nombre de formes du travail entier."""
    from ..core import memory
    from ..core import progress as P
    out = []
    ms = m if isinstance(m, (list, tuple)) else None
    with memory.bulk(plain=True):
        for k, (it, e) in enumerate(zip(items, entries)):
            if not k % 500:
                P.step(at + k, n or len(items))
            if ms is not None:
                m = ms[k]
                qt = QTransform(m.a, m.b, m.c, m.d, m.e, m.f)
            t = it.transformed(m)
            if e is not None and t.path:
                q = qt.map(e[1])
                e = (t.path, q, _cull_rect(q))
            else:
                e = None
            out.append((t, e))
    return out


def _transformed_each(jobs: list) -> list:
    """`_transformed_shapes` avec une matrice par forme (`Canvas.transform_each`) ; `jobs` : [(forme, matrice, entrée du
    cache d'affichage ou None)]."""
    from ..core import memory
    out = []
    with memory.bulk(plain=True):                        # une fois pour toutes : une par forme, les collectes repartaient
        for k in range(0, len(jobs), 500):               # entre deux formes (Aligner 20 000 objets : 1 s de plus)
            items, ms, entries = zip(*jobs[k:k + 500])
            out += _transformed_shapes(items, ms, None, entries, k, len(jobs))
    return out


def _bands_of(tp, tol: float, n: int, top=None, air=None, danger=None) -> tuple:
    """Tracés d'un parcours (`Canvas._toolpath_bands`) : ([avances par tranche de profondeur], rapides). Fonction du
    module : bâtie aussi dans un fil de travail (QPainterPath seulement, rien de l'écran). `top` (haut du brut, s'il
    est connu) : les avances hors matière (`cam.travel`) vont dans le tracé `air` ; avec lui, les rapides dans la
    matière dans le tracé `danger`."""
    if air is not None and danger is not None and air.isEmpty() and danger.isEmpty():
        from ..core import vif_native
        got = vif_native.bands(tp, tol, n, top)          # les mêmes tracés, d'un bloc (25/12)
        if got is not None:
            air.swap(got[n + 1])
            danger.swap(got[n + 2])
            return got[:n], got[n]
    bands = [QPainterPath() for _ in range(n)]
    rapid = QPainterPath()
    lines = tp.polylines(tol)
    if air is not None:
        lines = travel.split(lines, top)
    deep = min((z for kind, pts in lines if kind != 'rapid' for _x, _y, z in pts), default=0.0)
    span = -deep if deep < -1e-9 else 0.0
    for kind, pts in lines:
        if kind != 'feed':
            way = rapid if kind == 'rapid' else (air if kind == 'air' else danger)
            way.moveTo(pts[0][0], pts[0][1])
            for x, y, _z in pts[1:]:
                way.lineTo(x, y)
            continue
        cur = at = None
        px, py = pts[0][0], pts[0][1]
        for x, y, z in pts[1:]:
            if z != at:                                  # la tranche ne change qu'avec la cote
                at = z
                b = min(n - 1, int(-z / span * n)) if span and z < 0 else 0
                if b != cur:
                    bands[b].moveTo(px, py)
                    cur, line = b, bands[b].lineTo
            line(x, y)
            px, py = x, y
    return bands, rapid


def _cull_rect(q: QPainterPath) -> QRectF:
    """Rectangle de tri à l'affichage, jamais plat : `QRectF.intersects` est faux pour un rectangle sans largeur ou sans
    hauteur — un trait seul horizontal ou vertical (ligne de cote, axe) n'était pas dessiné (demande du 15/11)."""
    r = q.controlPointRect()
    if r.width() <= 0 or r.height() <= 0:
        e = 1e-6 * max(1.0, r.width(), r.height(), abs(r.x()), abs(r.y()))
        r = r.adjusted(-e, -e, e, e)
    return r


def _polyline_touches(P, rect) -> bool:
    """La polyligne (tableau n × 2) entre-t-elle dans le rectangle ou le
    traverse-t-elle ? Un segment coupe le rectangle si leurs encombrements
    se chevauchent et que les quatre coins ne sont pas tous du même côté."""
    import numpy as np
    x0, y0, x1, y1 = rect
    if ((P[:, 0] >= x0) & (P[:, 0] <= x1) & (P[:, 1] >= y0) & (P[:, 1] <= y1)).any():
        return True
    A, B = P[:-1], P[1:]
    m = ((np.minimum(A[:, 0], B[:, 0]) <= x1) & (np.maximum(A[:, 0], B[:, 0]) >= x0)
         & (np.minimum(A[:, 1], B[:, 1]) <= y1) & (np.maximum(A[:, 1], B[:, 1]) >= y0))
    if not m.any():
        return False
    A, B = A[m], B[m]
    dx, dy = B[:, 0] - A[:, 0], B[:, 1] - A[:, 1]
    s = np.stack([dx * (cy - A[:, 1]) - dy * (cx - A[:, 0])
                  for cx, cy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], axis=1)
    return bool(((s.min(1) <= 0) & (s.max(1) >= 0)).any())


def touches_rect(item: Item, rect, tol: float = 0.01) -> bool:
    """L'objet touche-t-il le rectangle (x0, y0, x1, y1) en mm : un de ses
    traits y entre ou le traverse (`tol` : aplatissement des courbes) ;
    objet plein : le rectangle est dans sa surface ; image : son cadre, tourné avec elle."""
    import numpy as np
    x0, y0, x1, y1 = rect
    for leaf in _leaves([item], visible_only=True):
        if isinstance(leaf, Image):
            P = leaf.corners()
            if _polyline_touches(np.asarray(P + P[:1], float), rect) or QPolygonF(
                    [QPointF(*q) for q in P]).containsPoint(QPointF(x0, y0), Qt.FillRule.OddEvenFill):
                return True
            continue
        p = item_path(leaf)
        if not p:
            continue
        for c in p.contours:
            if not c.segments:
                continue
            b = c.bbox()
            if b[0] > x1 or b[2] < x0 or b[1] > y1 or b[3] < y0:
                continue
            if x0 <= b[0] and b[2] <= x1 and y0 <= b[1] and b[3] <= y1:
                return True
            if _polyline_touches(np.asarray(c.flatten(tol), float), rect):
                return True
        if getattr(leaf, 'filled', False) and to_qpath(p).contains(QPointF((x0 + x1) / 2, (y0 + y1) / 2)):
            return True
    return False


class _Traces:
    """Les tracés de parcours bâtis hors du fil de l'interface (`Canvas._toolpath_bands_later`) : un seul fil, les prend
    l'un après l'autre ; un seul minuteur les range dans le canevas et le repeint, `SHOW_S` au plus souvent (cinq cents
    parcours moyens : un fil et un repeint chacun coûtaient plus que les tracer sur place, 30/12)."""
    SHOW_S = 0.25

    def __init__(self, canvas):
        from PySide6.QtCore import QTimer
        self.canvas = weakref.ref(canvas)
        self.todo, self.made = collections.deque(), collections.deque()
        self.left = 0                                    # donnés et pas encore rangés
        self.running = self.fast = False
        self.lock = threading.Lock()
        self.shown = 0.0
        self.timer = QTimer(canvas)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.poll)
        self.timer.destroyed.connect(lambda _o=None, me=weakref.ref(self): me() and me().release())

    def add(self, job: dict) -> None:
        from . import progress
        self.left += 1
        if not self.fast:
            self.fast = True
            progress._fast_switch(True)                  # le fil de l'interface reprend vite la main
            self.shown = time.monotonic()
            self.timer.start()
        with self.lock:
            self.todo.append(job)
            if self.running:
                return
            self.running = True
        threading.Thread(target=self.work, name='vd-trace-parcours', daemon=True).start()

    def release(self) -> None:
        from . import progress
        with self.lock:
            self.todo.clear()
        if self.fast:
            self.fast = False
            progress._fast_switch(False)

    def work(self) -> None:
        from ..core import progress as P
        P.attach(P.Task())                               # il laisse passer la peinture, comme un calcul suivi
        while True:
            with self.lock:
                if not self.todo:
                    self.running = False
                    return
                job = self.todo.popleft()
            try:
                P.check()
                job['got'] = _bands_of(job['tp'], job['tol'], Canvas.DEPTH_BANDS, job['top'], job['air'], job['danger'])
            except Exception:                            # noqa: BLE001 (refait dans le fil de l'interface)
                pass
            finally:
                job['done'] = True
                self.made.append(job)

    def poll(self) -> None:
        c = self.canvas()
        if c is None:
            return
        end = len(self.made) >= self.left
        if not end and time.monotonic() - self.shown < self.SHOW_S:
            return
        some = bool(self.made)
        while self.made:
            self.left -= 1
            self.put(c, self.made.popleft())
        self.shown = time.monotonic()
        if self.left <= 0:
            self.timer.stop()
            self.release()
        if some:
            c.update()

    @staticmethod
    def put(c, job: dict) -> None:
        tp, moves, key = job['tp'], job['moves'], id(job['tp'])
        if c._tp_pending.get(key) is not job:
            return                                       # remplacé par un calcul plus récent
        del c._tp_pending[key]
        if key in c._tp_cache or tp.moves is not moves or len(moves) != job['count'] \
                or not any(t is tp for t, _c in c.toolpaths):
            return
        got = job.get('got')
        if got is None:                                  # en faute : ici, comme avant (l'erreur se voit)
            job['air'], job['danger'] = QPainterPath(), QPainterPath()
            got = _bands_of(tp, job['tol'], c.DEPTH_BANDS, job['top'], job['air'], job['danger'])
        c._tp_cache[key] = (tp, got[0], got[1], moves, job['count'], job['tol'], job['air'], job['top'], job['danger'])


class Canvas(QWidget):
    cursorMoved = Signal(float, float)
    snapMoved = Signal(float, float, str)   # point accroché (sinon le pointeur) et sa nature ('' : aucune)
    selectionChanged = Signal()
    picked = Signal()                       # objets cliqués ou pris au rectangle, même déjà sélectionnés
    documentChanged = Signal()
    toolFinished = Signal()
    marksChanged = Signal()           # repérage (F11) : marqueurs oubliés, ou ceux d'un autre dessin
    filesDropped = Signal(list, float, float)            # plusieurs fichiers lâchés ensemble (16/12)
    fileDropped = Signal(str, float, float)
    mailDropped = Signal(object)                         # un message glissé sans fichier (`mail_drop.Dropped`, 09/12)
    textRequested = Signal(float, float)
    itemDoubleClicked = Signal(object)
    noteDoubleClicked = Signal(int)         # indice de la note (post-it)
    measured = Signal(str)            # résultat de l'outil de mesure
    viewChanged = Signal()            # zoom ou panoramique (règles)
    guideDoubleClicked = Signal(int)
    obliqueDoubleClicked = Signal(int)
    arrowStepChanged = Signal(float)  # pas des flèches saisi (0 : pas des options)
    toolExitRequested = Signal()      # clic droit (sans glisser) dans un mode : retour à la sélection
    rightClicked = Signal(str)        # clic droit (sans glisser) en sélection : action réglée (F5)
    stepRequested = Signal(int, int)  # Ctrl+flèche : demander le pas, puis déplacer dans ce sens (dx, dy)
    originChanged = Signal()          # origine du dessin déplacée
    bandModeChanged = Signal(bool)    # touche E pendant le rectangle de sélection (vrai : objets touchés)
    #: filtre de sélection (F9) : les natures choisies, None sans filtre. Posé ici, d'office : un attribut absent d'un
    #: objet Qt coûte 14 µs à lire, et `_passes_filter` le lit pour chaque objet du dessin à chaque clic, rectangle de
    #: sélection ou Ctrl+A (09/12 : 0,07 s sur 5 000 objets)
    pick_filter = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._hover_pos = None            # dernière position du pointeur survolant la vue (sans bouton)
        self.selectionChanged.connect(self._hover_cursor_after_change)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAcceptDrops(True)
        self.doc = Document()
        self.scale = 3.0                  # px par mm
        self._views: list = []             # vues précédentes (zoom précédent)
        self._view_t = 0.0
        self.ox, self.oy = 60.0, 600.0    # position écran de l'origine
        self.selection: list[Item] = []
        self.tool = 'select'
        self.nudge_mm = 1.0
        self.arrow_step = None             # pas des flèches saisi après Ctrl+flèche (None : options)
        self.handle_px = HANDLE_PX         # taille des poignées (options)
        self.highlight_px = 2              # épaisseur du trait des objets sélectionnés (options)
        self.step_gap_mm = 0.0             # écart ajouté à ce pas
        #: maintien du bouton avant qu'un glisser déplace la sélection (ms) :
        #: un clic qui bouge un peu ne déplace rien par mégarde (comme TypeEdit)
        self.move_delay_ms = 250
        #: fonction (point écran) → vrai : un déplacement qui sort de la vue et arrive là part en glisser-déposer
        #: (le pointeur sur une Bibliothèque montrée)
        self.drag_out_ok = None
        self._out_grab = None             # point saisi pendant ce glisser-déposer (le reposer dans la vue : déplacé)
        self.show_direction = False       # Ctrl+7 : contours colorés selon leur sens (sans flèche)
        self.show_order_numbers = True    # Ctrl+7 : rang de chaque objet écrit à son départ (round 1176 : cachable)
        self.show_arrows = False          # F10 › Affichage : flèche de sens au départ de chaque contour
        self.intuitive_snap = False       # cotation : accrochage aux points même sans F3 (TypeEdit)
        self._intuitive = None
        self.show_starts = False          # points de départ des contours (carrés), comme TypeEdit
        self.show_nodes = False           # points de contrôle de tous les contours (carré : angle, rond : lisse)
        self.show_fill = False
        self.fill_mode = 'densite'        # Ctrl+9 : 'densite' (teintes qui s'ajoutent) ou 'pair' (par groupe)
        self._parity = None               # … ses tracés (`parity_fill.ParityFill`), au premier usage
        self.tool_colors = True           # Ctrl+8 : traits à la couleur de leur outil (sinon tous à l'encre)
        self.images_under = True          # images peintes sous tous les contours (F10 › Affichage ; `core.underlay`)
        self.image_compare = False        # contours en filaire, d'une couleur contrastée, au-dessus des images
        self.image_ink = self.IMAGE_INK   # … cette couleur
        self._images_seen: dict = {}      # images retouchées pour l'affichage : {id : (image, QImage, octets, réglages)}
        self._retouched_now = None        # … celles du dessin, pour le repeint en cours
        self._light_images: dict = {}     # images claires sur fond transparent (affichées sur fond sombre)
        self._orient: dict = {}           # Ctrl+7 : tracés rangés par sens, par objet
        self.show_grid = False
        self.show_origin = True           # repère de l'origine du dessin
        self.origin_preview = None        # origine glissée depuis le coin des règles
        self.engrave_preview = False       # traits à la largeur réelle de l'outil
        self.solo_layer = None             # onglet de calque : id du seul calque affiché
        self.toolpaths: list = []          # FAO : (parcours, couleur) affichés
        self.toolpaths_visible = True       # calque « Trajectoires » (panneau des calques)
        self.overlays: dict = {}           # aperçus posés par un autre module, hors du document (`set_overlay`)
        #: points d'intersection repérés (fenêtre « Intersections ») : [(x, y, nature)]
        self.cross_marks: list = []
        #: comparaison de dessins montrée (core.compare.Comparison, voir MainWindow.compare_with) ; None : aucune
        self.compare = None
        self._cmp_q: dict = {}
        self.show_rapids = True
        self.toolpath_tops: dict = {}      # id(parcours) → haut de son brut (`cam.travel`), s'il est connu
        self._tp_cache: dict = {}
        self._tp_old: dict = {}        # tracés mis de côté par `set_toolpaths`, repris s'ils valent encore
        self._tp_batch, self._tp_heavy = None, False     # le fil des tracés (`_Traces`), beaucoup à tracer ?
        self._tp_pending: dict = {}    # id(parcours) → tracés en cours dans un fil de travail (`_toolpath_bands`)
        #: id(tracé) → (tracé, QPainterPath, rectangle). Les tracés ne sont
        #: jamais modifiés en place (un objet modifié reçoit un nouveau
        #: tracé) : l'entrée vaut tant que le tracé existe, et sert aussi aux
        #: copies qui le partagent (annuler / refaire, presse-papiers).
        self._cache: dict[int, tuple] = {}
        self._path_stash: list = []       # [(réf. faible du dessin, son `_cache`, sa taille)] des autres onglets
        self._no_stash = None             # réf. faible du dessin d'un onglet qui se ferme (`drop_paths`)
        self._images: dict[int, object] = {}
        self._drag = None                 # état du geste en cours
        self._last_mouse = QPointF()
        self.undo_push = None             # rappel fourni par la fenêtre
        self.ops_guard = None             # de même : les opérations FAO des objets retirés (`_ops_guard`)
        #: stylet d'une tablette graphique (round rtab) : écouteurs fn(canvas, QTabletEvent) → vrai si l'événement est
        #: pris (sinon Qt le rejoue en souris, comme avant) ; `pressure` : facteur de pression posé par un écouteur, lu
        #: par les outils à pinceau (`pressure_scale`) ; None : souris, les tailles réglées
        self.tablet_listeners: list = []
        self.pressure = None
        self.tool_obj = None              # outil interactif (vectordrive.ui.tools)
        self.poly_sides = 6
        #: réglages par défaut des formes paramétrées : type → forme (core.forms)
        self.form_defaults_fn = None
        self.point_dialog_fn = None       # Mode Point : double-clic sur un point (fenêtre principale)
        #: options des prochaines cotes (core.dims.DimStyle)
        self.dim_style_fn = None
        self.star_ratio = 0.5
        self.spiral_turns = 3.0
        self.marker_size = 3.0
        self.symmetric = False            # dessin symétrique (axe vertical au centre de la plaque)
        self.cyclic = 0                   # symétrie cyclique : nombre de copies tournées (0 : sans)
        self.show_notes = True            # notes (post-it) visibles
        self.current_tool_index = 0
        self.dim_text = 3.5
        self.snap = Snap()                # accrochage F3
        self.snap_px = 8
        self._snap_hit = None
        self.band_touch = True                           # rectangle de sélection : objets touchés, sinon inclus
        self._band_key_held = False                      # E enfoncée pendant le rectangle : ses répétitions après lui
        self._tab_held = False                           # Tab enfoncée : échelle depuis le centre (TypeEdit)
        self._snap_cycle = 0                             # Alt : rang du point d'accrochage choisi
        self._snap_cycle_at = None
        self._snap_at = None                             # dernière position accrochée, et ce qu'elle excluait
        self._snap_exclude = ()
        self._mark_pos = None                            # le pointeur, pour poser un marqueur de repérage (F11)
        self._mark_stash = []                            # (dessin, marqueurs) des autres dessins, rendus à leur retour
        # scène en cache : les repeints dus à la souris (aperçus, accrochage,
        # glissés) ne redessinent que les surimpressions
        self._scene = None
        self._scene_k = None
        self._scene_dirty = True
        #: zoom sur un gros dessin : image de la scène mise à l'échelle tout de
        #: suite, rendu net après une courte pause (`ZOOM_REFINE_MS`)
        self._render_ms = 0.0
        self._force_render = False
        #: vue (échelle, ox, oy) laissée par le dernier « Tout voir » ; None : jamais cadré
        self._fit_view = None
        from PySide6.QtCore import QTimer
        self._refine = QTimer(self)
        self._refine.setSingleShot(True)
        self._refine.setInterval(self.ZOOM_REFINE_MS)
        self._refine.timeout.connect(self._refine_now)
        self._prune = False
        self.rot_mode = False             # second clic sur la sélection : poignées de rotation
        self.rot_knob = True              # le bouton de rotation au-dessus du cadre de la sélection (r1087)
        self.pivot = None                 # centre de rotation déplacé (document) ; None : le milieu de la sélection
        self.frozen_picked = []           # objets gelés désignés au clic : à part de la sélection, rien ne les modifie
        self.guide_preview = None         # guide en cours de création depuis une règle
        self.ruler_dragging = None        # la règle d'où il part, tant que le bouton est enfoncé
        self.oblique_preview = None       # ligne de construction en cours : (x, y, angle)
        self._view_emitted = None

    # --- repères ------------------------------------------------------------
    def view(self) -> QTransform:
        return QTransform(self.scale, 0, 0, -self.scale, self.ox, self.oy)

    def to_doc(self, p: QPointF) -> tuple[float, float]:
        return ((p.x() - self.ox) / self.scale, (self.oy - p.y()) / self.scale)

    def to_screen(self, x: float, y: float) -> QPointF:
        return QPointF(self.ox + x * self.scale, self.oy - y * self.scale)

    def snap_doc(self, pos: QPointF, exclude=(), skip_guide=None, skip_oblique=None) -> tuple[float, float]:
        """Point du document sous `pos`, accroché si F3 est actif ; `skip_guide`, `skip_oblique` : le guide qu'on tire,
        qui ne s'accroche pas à lui-même."""
        x, y = self.to_doc(pos)
        hit = None
        if self.snap.enabled:
            self.snap.guides = self.guides if skip_guide is None else \
                [g for i, g in enumerate(self.guides) if i != skip_guide]
            self.snap.obliques = self.oblique_guides if skip_oblique is None else \
                [g for i, g in enumerate(self.oblique_guides) if i != skip_oblique]
            items = [it for L in self.doc.layers if self.layer_shown(L) for it in L.items if it.visible]
            hit = self.snap.query(x, y, self.snap_px / self.scale, items, exclude=exclude)
            self._snap_at, self._snap_exclude = pos, exclude
            if self._snap_cycle:
                if (pos - self._snap_cycle_at).manhattanLength() > self.SNAP_CYCLE_PX:
                    self._snap_cycle = 0                 # la souris est partie : on repart du plus proche
                else:
                    every = self.snap.query_all(x, y, self.snap_px / self.scale, items, exclude=exclude)
                    if every:
                        hit = every[self._snap_cycle % len(every)]
        elif self.intuitive_snap and getattr(self.tool_obj, 'intuitive_snap', False):
            # accrochage intuitif (TypeEdit) : la cotation s'accroche aux points sans F3
            from ..core.snap import Snap
            if self._intuitive is None:
                self._intuitive = Snap(enabled=True, modes={'node', 'middle', 'center', 'intersection', 'quadrant'})
            items = [it for L in self.doc.layers if self.layer_shown(L) for it in L.items if it.visible]
            hit = self._intuitive.query(x, y, self.snap_px / self.scale, items, exclude=exclude)
        self._snap_hit = hit
        out = (hit.x, hit.y) if hit else (x, y)
        self.snapMoved.emit(out[0], out[1], hit.kind if hit else '')   # la barre d'état montre le point accroché
        return out

    def cycle_snap(self) -> bool:
        """Alt (TypeEdit : multi-accrochage) : le point d'accrochage suivant sous le curseur. Rend True s'il y en a un autre."""
        from ..i18n import tr
        pos = self._snap_at
        if not self.snap.enabled or pos is None:
            return False
        x, y = self.to_doc(pos)
        items = [it for L in self.doc.layers if self.layer_shown(L) for it in L.items if it.visible]
        every = self.snap.query_all(x, y, self.snap_px / self.scale, items, exclude=self._snap_exclude)
        if len(every) < 2:
            return False
        if not self._snap_cycle or (pos - self._snap_cycle_at).manhattanLength() > self.SNAP_CYCLE_PX:
            self._snap_cycle, self._snap_cycle_at = 0, pos
        self._snap_cycle += 1
        k = self._snap_cycle % len(every)
        self.measured.emit(tr('Point d\'accrochage {0} sur {1} : {2} (Alt : suivant)').format(
            k + 1, len(every), tr(SNAP_LABELS.get(every[k].kind, every[k].kind))))
        if self.tool_obj is not None:
            self.tool_obj.move(pos, self.snap_doc(pos, self._tool_exclude()), self._Click(pos))
        else:
            self.snap_doc(pos, self._snap_exclude)
        self.overlay_update()
        return True

    def toggle_snap_mark(self) -> tuple:
        """Repérage (F11) : marqueur posé sur le point accroché sous le pointeur, ou retiré s'il y en a un — aussi
        pendant un tracé, un déplacement ou une mise à l'échelle (demande du 19/12). Rend (ce qui s'est passé, point) :
        'pose', 'retire', 'plein', 'aucun' (pas de point précis sous le pointeur), 'eteint', 'accrochage' (repérage
        allumé, accrochage éteint), 'auto'."""
        sn, pos, d = self.snap, self._mark_pos, self._drag or {}
        if not (sn.enabled and sn.tracking):
            return 'accrochage' if sn.tracking else 'eteint', None
        if sn.auto_marks:
            return 'auto', None
        if pos is None:
            return 'aucun', None
        kind = d.get('kind')
        skip = {f'skip_{kind}': d['index']} if kind in ('guide', 'oblique') else {}    # celui qu'on tire
        exclude = self._tool_exclude() if self.tool_obj is not None else \
            self.selection if kind in ('move', 'scale') else ()
        self.snap_doc(pos, exclude, **skip)
        hit = self._snap_hit
        at = (float(hit.x), float(hit.y)) if sn.is_point(hit) else \
            sn.mark_near(*self.to_doc(pos), self.snap_px / self.scale)
        if at is None:
            return 'aucun', None
        what = sn.toggle_mark(*at)
        self.snap_doc(pos, exclude, **skip)              # le repère et ses lignes, sans le marqueur retiré
        self.overlay_update()
        return what, at

    def forget_marks(self, everywhere: bool = False) -> int:
        """Marqueurs du repérage oubliés (Maj+W, Échap avec la flèche) ; `everywhere` : aussi ceux mis de
        côté avec les autres dessins. Leur nombre dans ce dessin."""
        n = self.snap.clear_marks()
        if everywhere:
            self._mark_stash = []
        if n:
            self.marksChanged.emit()                     # la barre d'état se relit tout de suite
            self.overlay_update()
        return n

    def _tool_exclude(self):
        f = getattr(self.tool_obj, 'snap_exclude', None)
        return f() if f else ()

    # --- guides ---------------------------------------------------------------
    @property
    def guides(self) -> list:
        """Guides du document : [['h', y] | ['v', x]] (mm)."""
        return self.doc.extra.setdefault('guides', [])

    def add_guide(self, axis: str, value: float) -> None:
        if self.undo_push:
            self.undo_push()
        self.guides.append([axis, float(value)])
        self.documentChanged.emit()
        self.overlay_update()

    def remove_guide(self, i: int, *, record: bool = True) -> None:
        if record and self.undo_push:
            self.undo_push()
        del self.guides[i]
        self.documentChanged.emit()
        self.overlay_update()

    def guide_at(self, pos: QPointF, px: float = 4.0) -> int | None:
        best, best_d = None, px
        for i, (axis, v) in enumerate(self.guides):
            s = self.to_screen(v, v)
            d = abs(pos.y() - s.y()) if axis == 'h' else abs(pos.x() - s.x())
            if d <= best_d:
                best, best_d = i, d
        return best

    # --- lignes de construction (guides obliques, comme XLINE en DAO) ------------
    #: [[x, y, angle°]] : clé à part des guides droits — une version qui ne la connaît pas l'ignore
    OBLIQUES = 'guides_obliques'
    SNAP_CYCLE_PX = 4                                    # Alt : la souris peut bouger de si peu sans perdre le rang

    @property
    def oblique_guides(self) -> list:
        g = self.doc.extra.get(self.OBLIQUES)
        return g if isinstance(g, list) else []

    def _push_obliques(self) -> None:
        if self.undo_push:
            try:
                self.undo_push(keys=(self.OBLIQUES,))
            except TypeError:                            # rappel sans réglages du document (essais)
                self.undo_push()

    def add_oblique_guide(self, x: float, y: float, angle: float) -> str:
        """Ligne de construction par (x, y) à `angle` degrés ; horizontale ou
        verticale : guide ordinaire. Rend 'h', 'v' ou 'o'."""
        a = float(angle) % 180.0
        if min(a, 180.0 - a) < 1e-6:
            self.add_guide('h', y)
            return 'h'
        if abs(a - 90.0) < 1e-6:
            self.add_guide('v', x)
            return 'v'
        self._push_obliques()
        self.doc.extra.setdefault(self.OBLIQUES, []).append([float(x), float(y), round(a, 9)])
        self.documentChanged.emit()
        self.overlay_update()
        return 'o'

    def remove_oblique(self, i: int, *, record: bool = True) -> None:
        if record:
            self._push_obliques()
        g = self.doc.extra[self.OBLIQUES]
        del g[i]
        if not g:
            self.doc.extra.pop(self.OBLIQUES)
        self.documentChanged.emit()
        self.overlay_update()

    def oblique_at(self, pos: QPointF, px: float = 4.0) -> int | None:
        x, y = self.to_doc(pos)
        best, best_d = None, px / max(self.scale, 1e-12)
        for i, (gx, gy, a) in enumerate(self.oblique_guides):
            t = math.radians(a)
            d = abs(-(x - gx) * math.sin(t) + (y - gy) * math.cos(t))
            if d <= best_d:
                best, best_d = i, d
        return best

    def _paint_guides(self, p: QPainter) -> None:
        gs = list(self.guides)
        if self.guide_preview is not None:
            gs.append(list(self.guide_preview))
        obl = list(self.oblique_guides) + ([list(self.oblique_preview)] if self.oblique_preview is not None else [])
        if not gs and not obl:
            return
        pen = QPen(QColor(canvas_colors()['guide']), 1, Qt.PenStyle.DashLine)
        p.setPen(pen)
        for axis, v in gs:
            s = self.to_screen(v, v)
            if axis == 'h':
                p.drawLine(QPointF(0, s.y()), QPointF(self.width(), s.y()))
            else:
                p.drawLine(QPointF(s.x(), 0), QPointF(s.x(), self.height()))
        if obl:
            R = math.hypot(self.width(), self.height())
            cx, cy = self.width() / 2, self.height() / 2
            for gx, gy, a in obl:
                o = self.to_screen(gx, gy)
                t = math.radians(a)
                ux, uy = math.cos(t), -math.sin(t)            # écran : Y vers le bas
                k = (cx - o.x()) * ux + (cy - o.y()) * uy      # pied du centre de la vue sur la ligne
                mx, my = o.x() + k * ux, o.y() + k * uy
                p.drawLine(QPointF(mx - R * ux, my - R * uy), QPointF(mx + R * ux, my + R * uy))

    # --- origine du dessin ------------------------------------------------------
    @property
    def origin(self) -> tuple[float, float]:
        """Origine des coordonnées affichées (règles, position, barre
        d'état), en mm du dessin ; (0, 0) par défaut. Elle ne déplace rien :
        les fichiers écrits gardent le zéro du dessin."""
        o = self.doc.extra.get('origine')
        try:
            return float(o[0]), float(o[1])
        except (TypeError, ValueError, IndexError):
            return 0.0, 0.0

    def set_origin(self, x: float, y: float) -> None:
        if abs(x) < 1e-12 and abs(y) < 1e-12:
            self.doc.extra.pop('origine', None)
        else:
            self.doc.extra['origine'] = [float(x), float(y)]
        self.documentChanged.emit()
        self.originChanged.emit()
        self.overlay_update()

    def _paint_origin(self, p: QPainter) -> None:
        """Repère de l'origine : flèches X (rouge) et Y (verte)."""
        marks = []
        if self.show_origin:
            marks.append((self.origin, False))
        if self.origin_preview is not None:
            marks.append((self.origin_preview, True))
        for (x, y), preview in marks:
            s = self.to_screen(x, y)
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            f = QFont(self.font())
            f.setPointSizeF(7.5)
            f.setBold(True)
            p.setFont(f)
            L = 34
            for (dx, dy), col, lab in (((1, 0), QColor(215, 48, 39), 'X'), ((0, -1), QColor(26, 152, 80), 'Y')):
                pen = QPen(col, 1.5 if preview else 2, Qt.PenStyle.DashLine if preview else Qt.PenStyle.SolidLine)
                p.setPen(pen)
                e = QPointF(s.x() + dx * L, s.y() + dy * L)
                p.drawLine(s, e)
                head = QPolygonF([e, QPointF(e.x() - dx * 8 + dy * 4, e.y() - dy * 8 + dx * 4),
                                  QPointF(e.x() - dx * 8 - dy * 4, e.y() - dy * 8 - dx * 4)])
                p.setBrush(col)
                p.setPen(QPen(col, 1))
                p.drawPolygon(head)
                p.drawText(QPointF(e.x() + (4 if dx else 5), e.y() + (4 if dx else 4)), lab)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(canvas_colors()['snap']), 1.5))
            p.drawEllipse(s, 4, 4)
            p.restore()

    # --- document -----------------------------------------------------------
    def set_document(self, doc: Document) -> None:
        self.drop_band()                                 # un rectangle tiré dans l'autre dessin
        old, sn = self.doc, self.snap
        self.doc = doc
        if doc is not old and not sn.auto_marks:         # les marqueurs posés restent avec leur dessin : rendus à son
            import weakref                               # retour (onglet, passage de l'assistant dans le sien)
            n, kept = len(sn.tracked), [(r, m) for r, m in self._mark_stash if r() is not None]
            if n:
                kept.append((weakref.ref(old), sn.tracked))
            sn.clear_marks()
            sn.tracked = next((m for r, m in kept if r() is doc), [])
            self._mark_stash = [(r, m) for r, m in kept if r() is not doc]
            if len(sn.tracked) != n:
                self.marksChanged.emit()
        self.selection = []
        self._bb_memo = None
        if doc is old:
            self._cache.clear()
        else:
            self._swap_paths(old, doc)
        self._images_seen.clear()        # celles de l'autre dessin (200 Mo parfois)
        self._views = []                 # zoom précédent : jamais la vue d'un autre dessin
        self.fit()
        self._views = []
        self.selectionChanged.emit()
        self.update()

    #: chemins d'affichage gardés pour les autres onglets : ceux des derniers dessins montrés, à concurrence de tant
    #: d'octets en tout (à peu près : 24 par point, 600 par objet) ; un petit dessin se refait aussi vite
    STASH_DOCS, STASH_BYTES, STASH_MIN = 8, 100_000_000, 500

    def _swap_paths(self, old, doc) -> None:
        """Le dessin montré change : ses chemins d'affichage sont mis de côté, rendus à son retour (25/12 : passer d'un
        onglet de 7 000 objets à l'autre les refaisait tous, 0,4 s chaque fois). Rien ne peut dater : chaque entrée tient
        son tracé et n'est servie que pour lui (`_entry`), ce qui a changé entre-temps se refait. Un dessin fermé
        n'est pas tenu : sa référence est faible, ses chemins partent avec lui (ou dès `drop_paths`)."""
        import weakref
        stash, cache, self._cache = self._path_stash, self._cache, {}
        gone, self._no_stash = self._no_stash, None
        for k, (r, c, _n) in enumerate(stash):
            if r() is doc:
                self._cache = c
                del stash[k]
                break
        if old is None or len(cache) < self.STASH_MIN or (gone is not None and gone() is old):
            return
        live = {id(src) for L in old.layers for leaf in _leaves(L.items) if (src := _known_path(leaf)) is not None}
        if not live.issuperset(cache):                   # les tracés d'avant une modification : pas gardés
            cache = {k: e for k, e in cache.items() if k in live}
        size = sum([e[1].elementCount() for e in cache.values()]) * 24 + 600 * len(cache)

        def forget(ref):
            stash[:] = [x for x in stash if x[0] is not ref]
        stash.append((weakref.ref(old, forget), cache, size))
        while len(stash) > self.STASH_DOCS or stash and sum(x[2] for x in stash) > self.STASH_BYTES:
            del stash[0]

    def drop_paths(self, doc) -> None:
        """L'onglet de `doc` se ferme : ses chemins d'affichage ne sont pas gardés (le dessin peut l'être : Rouvrir un
        onglet fermé)."""
        import weakref
        self._path_stash[:] = [x for x in self._path_stash if x[0]() is not doc]
        self._no_stash = weakref.ref(doc) if doc is self.doc else None
        shown = set() if doc is self.doc else {id(leaf.data) for L in self.doc.layers for leaf in _leaves(L.items)
                                               if isinstance(leaf, Image)}
        for d in (self._images, self._light_images):     # ses images décodées : gardées jusqu'à la fin de la séance
            for k in [k for k in d if k not in shown]:   # (celles d'un autre onglet se redécodent à son retour)
                del d[k]

    def invalidate(self, items=None) -> None:
        """Le document a changé. Les chemins d'affichage restent en cache :
        chaque entrée est revalidée par l'identité de l'objet et de son
        tracé ; les entrées d'objets disparus sont purgées au prochain
        rendu complet."""
        if items is not None:
            for it in items:
                for leaf in _leaves([it]):
                    src = item_path(leaf)
                    if src is not None:
                        self._cache.pop(id(src), None)
        self._prune = True
        self.update()

    def _leaf_count(self) -> int:
        got = scene_native.leaves([L.items for L in self.doc.layers])
        return got[0] if got is not None else sum(1 for L in self.doc.layers for _ in _leaves(L.items))

    def _prune_caches(self) -> None:
        live = set()
        for L in self.doc.layers:
            for leaf in _leaves(L.items):
                src = leaf.data if isinstance(leaf, Image) else item_path(leaf)
                live.add(id(src))
        for d in (self._cache, self._images):
            for k in [k for k in d if k not in live]:
                del d[k]
        self._prune_seen()
        self._prune = False

    def update(self, *args) -> None:
        """Repeint complet (scène recalculée)."""
        self._scene_dirty = True
        super().update(*args)

    def overlay_update(self) -> None:
        """Repeint des seules surimpressions (aperçus d'outils, accrochage,
        rectangle de sélection, glissé) : la scène vient du cache si rien
        d'autre n'a changé."""
        super().update()

    def _entry(self, it: Item):
        """(tracé, QPainterPath, rectangle) de l'objet, depuis le cache."""
        src = item_path(it)
        if not src:
            return None
        e = self._cache.get(id(src))
        if e is not None and e[0] is src:
            return e
        e = display_entry(src)
        self._cache[id(src)] = e
        return e

    def keep_entries(self, entries: list) -> None:
        """Chemins d'affichage calculés d'avance (`display_entry`, dans un fil), mis dans le cache."""
        self._cache.update((id(e[0]), e) for e in entries)

    def _oriented(self, src) -> list:
        """[(sens, QPainterPath)] d'un tracé (Ctrl+7), depuis le cache."""
        e = self._orient.get(id(src))
        if e is None or e[0] is not src:
            from ..core.orient import split
            e = (src, [(k, to_qpath(pth)) for k, pth in split(src).items()])
            self._orient[id(src)] = e
            if len(self._orient) > 20000:
                self._orient = {id(src): e}
        return e[1]

    def orient_colors(self) -> dict:
        """Ctrl+7 : couleur de chaque sens selon le thème — fond sombre : vert et bleu clairs, ouverts en blanc ;
        fond clair : vert et bleu foncés, ouverts en noir."""
        from ..core.orient import colors
        from .icons import dark_theme
        return colors(dark_theme())

    def _qpath(self, it: Item) -> QPainterPath | None:
        e = self._entry(it)
        return e[1] if e else None

    def remember_view(self) -> None:
        """Garde la vue courante pour « zoom précédent » (une rafale de
        molette compte pour un seul pas)."""
        import time
        now = time.monotonic()
        if not (self._views and now - self._view_t < 0.6):
            self._views.append((self.scale, self.ox, self.oy))
            del self._views[:-50]
        self._view_t = now

    def previous_view(self) -> bool:
        if not self._views:
            return False
        self.scale, self.ox, self.oy = self._views.pop()
        self._view_t = 0.0
        self.update()
        return True

    def fit(self, box=None) -> None:
        self.remember_view()
        box = (box or self.doc.bbox(include_plate=True, visible_only=True) or self.doc.bbox(include_plate=True)
               or self.doc.extra.get('page_mm'))
        if box and len(box) == 6:
            box = (box[0], box[1], box[3], box[4])
        if not box:
            box = (0, 0, 200, 150)
        x0, y0, x1, y1 = box
        w, h = max(x1 - x0, 1e-3), max(y1 - y0, 1e-3)
        W, H = max(self.width(), 100), max(self.height(), 100)
        self.scale = min(W / w, H / h) * 0.9
        self.ox = W / 2 - (x0 + w / 2) * self.scale
        self.oy = H / 2 + (y0 + h / 2) * self.scale
        self._fit_view = (self.scale, self.ox, self.oy)
        self.update()

    def zoom_at(self, factor: float, at: QPointF) -> None:
        self.remember_view()
        x, y = self.to_doc(at)
        self.scale = max(1e-3, min(self.scale * factor, 1e5))
        self.ox = at.x() - x * self.scale
        self.oy = at.y() + y * self.scale
        # la vue a changé, pas le dessin : la clé de vue impose le rendu (ou
        # l'aperçu mis à l'échelle sur un gros dessin)
        self.overlay_update()

    # --- rendu --------------------------------------------------------------
    def _view_key(self):
        return (self.scale, self.ox, self.oy, self.width(), self.height(), self.devicePixelRatioF())

    #: rendu au-delà duquel le zoom passe par l'aperçu (ms), pause avant le rendu net
    ZOOM_PREVIEW_MS = 25.0
    ZOOM_REFINE_MS = 140

    def _refine_now(self) -> None:
        self._force_render = True
        self.update()

    def _zoom_preview(self, key) -> float | None:
        """Facteur d'échelle si la vue a seulement zoomé depuis la scène en
        cache et que son rendu est lent ; None sinon."""
        if self._force_render or self._render_ms < self.ZOOM_PREVIEW_MS or self._scene_k is None:
            return None
        if self._scene_k[3:] != key[3:] or self._scene_k[0] == key[0]:
            return None
        k = key[0] / self._scene_k[0]
        return k if 0.02 < k < 50 else None

    def paintEvent(self, ev) -> None:
        key = self._view_key()
        cached = self._scene is not None and not self._scene_dirty
        p = QPainter(self)
        k = self._zoom_preview(key) if cached else None
        if cached and self._scene_k == key:
            p.drawPixmap(0, 0, self._scene)
        elif k is not None:
            # zoom sur un gros dessin : scène en cache mise à l'échelle
            # (écran ancien → nouveau : X = X₀·k + ox − ox₀·k), rendu net après une pause
            p.fillRect(self.rect(), canvas_background(canvas_colors(), self.height()))
            p.save()
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.translate(self.ox - self._scene_k[1] * k, self.oy - self._scene_k[2] * k)
            p.scale(k, k)
            p.drawPixmap(0, 0, self._scene)
            p.restore()
            self._refine.start()
        elif cached and self._drag and self._drag.get('kind') == 'pan' and \
                self._scene_k[0] == key[0] and self._scene_k[3:] == key[3:]:
            # panoramique : image de la scène décalée, recalcul au relâcher
            p.fillRect(self.rect(), canvas_background(canvas_colors(), self.height()))
            p.drawPixmap(QPointF(self.ox - self._scene_k[1], self.oy - self._scene_k[2]), self._scene)
        else:
            dpr = self.devicePixelRatioF()
            pm = QPixmap(max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)))
            pm.setDevicePixelRatio(dpr)
            sp = QPainter(pm)
            import time as _t
            t0 = _t.perf_counter()
            from ..core.progress import painting
            with painting():                             # un calcul en cours attend : 80 × plus court (30/12)
                self._paint_scene(sp)
            sp.end()
            self._render_ms = (_t.perf_counter() - t0) * 1000.0
            self._force_render = False
            self._scene, self._scene_k, self._scene_dirty = pm, key, False
            if getattr(self, '_prune', False) and len(self._cache) > 3 * max(1, self._leaf_count()) + 2000:
                # purge seulement si le cache dépasse nettement le dessin : les
                # états récents d'annuler / refaire restent prêts à afficher
                self._prune_caches()
            p.drawPixmap(0, 0, pm)
        if self._view_emitted != key:
            self._view_emitted = key
            self.viewChanged.emit()
        self._paint_guides(p)
        self._paint_origin(p)
        self._paint_symmetry(p)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_overlays(p)
        self._paint_gesture(p)
        if self.tool_obj is not None:
            self.tool_obj.paint(p)
        self._paint_snap(p)
        p.end()

    def _parity_plan(self, under=()) -> tuple[dict, dict]:
        """Remplissage pair-impair : quand peindre les teintes, et les images à avancer (`parity_fill.plan`) ; rien dans
        l'autre mode, ni quand les contours sont comparés à une image (leur trait seul). `under` : {id : image} de
        celles déjà peintes sous les contours."""
        if not self.show_fill or self.fill_mode != 'pair' or self.image_compare:
            return {}, {}
        if self._parity is None:
            from .parity_fill import ParityFill
            self._parity = ParityFill(self)
        return self._parity.plan((it for L in self.doc.layers if self.layer_shown(L) for it in L.items),
                                 lambda top: [it for it in _leaves([top], visible_only=True) if id(it) not in under])

    def _rows(self, seen: QRectF, fill: int, stops: dict) -> list:
        """Les objets montrés, dans l'ordre, en suites de même aspect : [((couleur, choisi, remplissage, trou, outil),
        [entrées du cache d'affichage])], remplissage 0 : aucun, 1 : hachures (volume 3D), 2 : plein ; et (None, objet)
        pour une image, ou un objet de `stops` ({id : …}, suivi de sa suite). `seen` : la partie montrée du dessin ;
        `fill` : 0 les objets pleins seulement, 1 tous, 2 aucun. Relu en entier à chaque repeint : rien n'est gardé."""
        layers = [L.items for L in self.doc.layers if self.layer_shown(L)]
        color = self._color if self.tool_colors else lambda _leaf: self._black_ink()
        got = scene_native._ask('rows', layers, self.selection, self._cache, seen, self._entry, color, fill, stops)
        return got[0] if got is not None else self._rows_py(layers, seen, color, fill, stops)

    def _rows_py(self, layers: list, seen: QRectF, color, fill: int, stops: dict) -> list:
        out, last = [], None
        sel_ids = {id(x) for x in _leaves(self.selection)}
        for items in layers:
            for leaf in _leaves(items, visible_only=True):
                image = isinstance(leaf, Image)
                if image or id(leaf) in stops:
                    out.append((None, leaf))
                    last = None
                    if image:
                        continue
                e = self._entry(leaf)
                if e is None or not e[2].intersects(seen):
                    continue
                kind = 1 if isinstance(leaf.extra, dict) and 'solide' in leaf.extra else \
                    2 if fill == 1 or (not fill and getattr(leaf, 'filled', False)) else 0
                look = (color(leaf), id(leaf) in sel_ids, kind, 'trou' in leaf.extra, leaf.tool)
                if look != last:
                    out.append((look, []))
                    last = look
                out[-1][1].append(e)
        return out

    def _paint_row(self, p: QPainter, look: tuple, entries: list, hi_px: int, ocolors, pens: dict) -> None:
        """Peint une suite d'objets de même aspect (`_rows`) ; `pens` : les crayons déjà faits pour ce repeint."""
        shade, selected, fill, hole, tool = look

        def pen_of(code, width):
            pen = pens.get((code, width))
            if pen is None:
                pen = pens[code, width] = QPen(QColor(code), width)
                pen.setCosmetic(True)
            return pen
        mark = canvas_colors()['selection'] if selected else shade
        c2 = QColor(shade)                               # remplissage, de la couleur de l'outil
        if fill == 1:                                    # volume 3D : silhouette hachurée (même en Remplissage)
            c2.setAlpha(110)
            brush = QBrush(c2, Qt.BrushStyle.BDiagPattern)
        elif fill == 2:
            c2.setAlpha(90)                              # translucide : les formes dedans restent visibles
            brush = QBrush(c2)
        else:
            brush = QBrush(Qt.BrushStyle.NoBrush)
        wide = self.doc.tool_width(tool) if self.engrave_preview else 0
        directed = self.show_direction and not selected
        draw = p.drawPath
        if not (hole or directed or wide > 0 or (selected and hi_px)):     # le cas courant : un seul réglage du peintre
            p.setPen(pen_of(mark, 0))
            p.setBrush(brush)
            for e in entries:
                draw(e[1])
            return
        for e in entries:
            q, r = e[1], e[2]
            if wide > 0:
                broad = QColor(shade)
                broad.setAlpha(120)
                wp = QPen(broad, wide)
                wp.setCapStyle(Qt.PenCapStyle.RoundCap)
                wp.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(wp)
                p.setBrush(Qt.BrushStyle.NoBrush)
                draw(q)
            big = selected and hi_px and e[0].segment_count() > self.HIGHLIGHT_PATH_SEGMENTS
            p.setPen(pen_of(mark, hi_px if selected and not big else 0))
            p.setBrush(brush)
            if directed:
                if fill:
                    p.setPen(Qt.PenStyle.NoPen)
                    draw(q)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                for key, oq in self._oriented(e[0]):     # Ctrl+7 : vert horaire, bleu anti-horaire, noir ouvert
                    p.setPen(pen_of(ocolors[key], 0))
                    draw(oq)
            else:
                draw(q)
            if hole:                                     # trou de perçage : croix au centre, comme dans TypeEdit
                c, h = r.center(), 0.7 * r.width()
                p.drawLine(QPointF(c.x() - h, c.y()), QPointF(c.x() + h, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - h), QPointF(c.x(), c.y() + h))

    def _paint_scene(self, p: QPainter) -> None:
        """Fond, page, grille, plaque, objets, sens, cadre de sélection."""
        self._inks = {}                                  # encres du repeint : une par couleur d'outil
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cc = canvas_colors()
        p.fillRect(self.rect(), canvas_background(cc, self.height()))
        v = self.view()
        # page de travail
        page = self.doc.extra.get('page_mm')
        if page and len(page) == 6:
            r = v.mapRect(QRectF(page[0], page[1], page[3] - page[0], page[4] - page[1]))
            p.fillRect(r.translated(4, 4), QColor(0, 0, 0, 60))
            p.fillRect(r, QColor(cc['page']))
        else:
            p.fillRect(self.rect(), QColor(cc['blank']))
        if self.show_grid:
            self._paint_grid(p)
        # plaque
        if self.doc.plate and self.doc.plate.visible:
            pl = self.doc.plate
            q = to_qpath(Path([geom.rect(pl.x, pl.y, pl.width, pl.height, pl.corner_radius)]))
            p.save()
            p.setTransform(v)
            p.setBrush(QColor(cc['plate']))
            pen = QPen(QColor(cc['plate_edge']), 0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawPath(q)
            if pl.has_margins():                             # zone gravable : cadre pointillé
                ux0, uy0, ux1, uy1 = pl.usable()
                mp = QPen(QColor(cc['plate_edge']), 0, Qt.PenStyle.DashLine)
                mp.setCosmetic(True)
                p.setPen(mp)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(QRectF(ux0, uy0, ux1 - ux0, uy1 - uy0))
            p.restore()
        # objets
        visible = self.rect()
        inv = v.inverted()[0]
        vis_doc = inv.mapRect(QRectF(visible))
        p.save()
        p.setTransform(v)
        sel_ids = {id(x) for x in _leaves(self.selection)}
        hi_px = self._highlight_px(len(sel_ids))
        ocolors = self.orient_colors() if self.show_direction else None    # Ctrl+7 : thème lu une fois par repeint
        self._prune_seen()
        under = self._images_below()                     # les images d'abord : aucun contour caché dessous (19/12)
        for leaf in under.values():
            self._paint_image(p, leaf, id(leaf) in sel_ids)
        wire = self._wire_pens() if self.image_compare else None
        pair = self.show_fill and self.fill_mode == 'pair'
        fills, early = self._parity_plan(under)          # (après `under` : ces images-là ne coupent rien)
        pens = {}
        for look, found in self._rows(vis_doc, 2 if pair else 1 if self.show_fill else 0, fills):
            if look is None:                             # une image, ou le premier objet d'un groupe à teinter
                if fills and id(found) in fills:
                    for im in early.get(id(found), ()):  # au-dessus, mais ne recouvrant rien : avant les teintes
                        self._paint_image(p, im, id(im) in sel_ids)
                        under[id(im)] = im               # (déjà peinte)
                    self._parity.paint(p, v, vis_doc, fills.pop(id(found)))
                if isinstance(found, Image) and id(found) not in under:
                    self._paint_image(p, found, id(found) in sel_ids)
                continue
            if wire is not None:                         # comparer à l'image : le trait seul, ni remplissage ni sens
                for e in found:
                    self._paint_wire(p, e, wire, look[1])
                continue
            self._paint_row(p, look, found, hi_px, ocolors, pens)
        if None in fills:                                # groupe fini par une image : ses teintes, par-dessus
            self._parity.paint(p, v, vis_doc, fills.pop(None))
        p.restore()
        self._paint_bruts(p, v)
        if self.toolpaths and self.toolpaths_visible:
            self._paint_toolpaths(p, v)
        if self.compare is not None and getattr(self.compare, 'doc', None) is self.doc:
            self._paint_compare(p, v, vis_doc)
        if self.show_direction and self.show_order_numbers:    # numéros cachés : les couleurs seules (round 1176)
            self._paint_directions(p)
        if self.show_arrows:
            self._paint_direction_arrows(p)
        if self.show_starts or self.show_nodes:
            self._paint_points(p)
        if self.cross_marks:
            self._paint_cross_marks(p)
        if getattr(self, 'flash_paths', None) and getattr(self, '_flash_on', False):
            self._paint_flash(p)
        if not (self.tool_obj is not None and type(self.tool_obj).__name__ == 'NodeTool'):
            self._paint_selection(p)

    # --- comparaison de dessins -----------------------------------------------
    #: ajouté (ici seulement), enlevé (dans l'autre seulement), modifié
    COMPARE_COLORS = {'added': '#2fbf71', 'removed': '#e5484d', 'changed': '#f5a524'}

    def _compare_qpath(self, it):
        """QPainterPath d'un objet de la comparaison (texte de l'autre dessin :
        contour calculé une fois)."""
        e = self._cmp_q.get(id(it))
        if e is not None and e[0] is it:
            return e[1]
        from ..core.compare import outline
        pth = outline(it)
        q = to_qpath(pth) if pth else None
        self._cmp_q[id(it)] = (it, q)
        return q

    def _paint_compare(self, p: QPainter, v, vis_doc) -> None:
        cmp_ = self.compare
        p.save()
        p.setTransform(v)
        p.setBrush(Qt.BrushStyle.NoBrush)

        def draw(items, color, width, style=Qt.PenStyle.SolidLine, alpha=255):
            c = QColor(color)
            c.setAlpha(alpha)
            pen = QPen(c, width, style)
            pen.setCosmetic(True)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            for it in items:
                q = self._compare_qpath(it)
                if q is not None and _cull_rect(q).intersects(vis_doc):
                    p.drawPath(q)
        col = self.COMPARE_COLORS
        draw(cmp_.removed, col['removed'], 1.6, Qt.PenStyle.DashLine)
        draw([b for _a, b, _w in cmp_.changed], col['changed'], 1.4, Qt.PenStyle.DashLine)
        draw(cmp_.added, col['added'], 4, alpha=150)
        draw([a for a, _b, _w in cmp_.changed], col['changed'], 4, alpha=150)
        p.restore()
        if cmp_.at is not None and 0 <= cmp_.at < len(cmp_.regions):
            x0, y0, x1, y1 = cmp_.regions[cmp_.at]
            r = QRectF(self.to_screen(x0, y1), self.to_screen(x1, y0)).normalized().adjusted(-6, -6, 6, 6)
            p.setPen(QPen(QColor(canvas_colors()['frame']), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
        # légende : nombres par couleur, en bas à gauche
        fm = p.fontMetrics()
        h = fm.height() + 4
        x, y = 8, self.height() - 8 - h
        for key, n in (('added', len(cmp_.added)), ('removed', len(cmp_.removed)), ('changed', len(cmp_.changed))):
            label = f'{n}'
            w = fm.horizontalAdvance(label) + h + 8
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 110))
            p.drawRoundedRect(QRectF(x, y, w, h), 4, 4)
            p.setBrush(QColor(col[key]))
            p.drawRect(QRectF(x + 4, y + 4, h - 8, h - 8))
            p.setPen(QColor('#ffffff'))
            p.drawText(QRectF(x + h, y, w - h, h), int(Qt.AlignmentFlag.AlignVCenter), label)
            x += w + 4

    # --- FAO : parcours affichés --------------------------------------------
    def set_toolpaths(self, items, tops=None) -> None:
        """Parcours à afficher : [(Toolpath, couleur)] ; `tops` : le haut du brut de chacun (`cam.travel.tops_of`), pour
        tracer ses avances hors matière comme des déplacements."""
        self.toolpaths = list(items)
        self.toolpath_tops = dict(tops or {})
        # les tracés déjà faits des parcours encore montrés sont mis de côté : `_toolpath_bands` les reprend s'ils
        # valent encore, au lieu de les refaire tous (10/12 : un œil cliqué refaisait les tracés de tous les autres
        # parcours — 600 000 mouvements, 0,6 s par clic)
        shown = {id(tp) for tp, _c in self.toolpaths}
        old = {**self._tp_old, **self._tp_cache}
        self._tp_old = {k: e for k, e in old.items() if k in shown}
        same = {id(e[3]): e for e in old.values()}       # un parcours repris tel quel par un nouveau calcul : une copie
        for tp, _c in self.toolpaths:                    # qui a les mêmes mouvements (26/12)
            e = same.get(id(getattr(tp, 'moves', None)))
            if e is not None and type(tp) is type(e[0]):
                self._tp_old.setdefault(id(tp), (tp,) + e[1:])
        self._tp_cache = {}
        # beaucoup à tracer, même en parcours moyens : hors de la peinture (30/12 : dix de 180 000 mouvements d'affilée)
        tol, kept = self._tp_tol(), self._tp_old
        self._tp_heavy = sum(len(tp.moves) for tp, _c in self.toolpaths if getattr(tp, 'moves', None) and
                             (id(tp) not in kept or kept[id(tp)][3] is not tp.moves or kept[id(tp)][5] != tol)) \
            > self.TP_THREAD_MOVES
        self.invalidate()

    #: tranches de profondeur des trajectoires en 2.5D (de la surface au plus profond)
    DEPTH_BANDS = 4

    def _tp_tol(self) -> float:
        """Finesse des arcs des parcours à l'échelle du moment (mm)."""
        return max(0.005, 0.5 / max(self.scale, 1e-6))

    def _toolpath_bands(self, tp, sync: bool = False):
        """Trajectoire en 2.5D : avances rangées par tranche de profondeur
        (une teinte par tranche, de la surface au fond), rapides à part."""
        key = id(tp)
        if key not in self._tp_cache:
            tol = self._tp_tol()
            moves = getattr(tp, 'moves', None)
            count = len(moves) if moves is not None else -1
            e = self._tp_old.pop(key, None)
            top = self.toolpath_tops.get(key)
            # mis de côté par `set_toolpaths` : repris si c'est le même parcours, la même liste de mouvements (un
            # calcul, une reprise, des liaisons refaites la remplacent : `tp.moves = …`), de même longueur, et la même
            # finesse des arcs — le tracé refait serait le même
            if e is not None and e[0] is tp and e[3] is moves and e[4] == count and e[5] == tol and e[7] == top:
                self._tp_cache[key] = e
                return e[1:3]
            if not sync and (count > self.TP_THREAD_MOVES or self._tp_heavy):
                return self._toolpath_bands_later(tp, moves, count, tol, top)
            air, danger = QPainterPath(), QPainterPath()
            bands, rapid = _bands_of(tp, tol, self.DEPTH_BANDS, top, air, danger)
            self._tp_cache[key] = (tp, bands, rapid, moves, count, tol, air, top, danger)
        return self._tp_cache[key][1:3]

    #: parcours de plus de mouvements : leurs tracés sont bâtis dans un fil de travail, le parcours paraît une fois
    #: prêt (4,2 millions de mouvements : 8,5 s de gel de la fenêtre après « Calculer les parcours »)
    TP_THREAD_MOVES = 200_000

    def finish_toolpaths(self) -> None:
        """Les tracés encore en cours, faits ici tout de suite : pour une image du canevas (`grab`), complète."""
        for tp, _c in self.toolpaths:
            self._toolpath_bands(tp, sync=True)
        self.invalidate()

    def _toolpath_bands_later(self, tp, moves, count: int, tol: float, top=None):
        """`_toolpath_bands` d'un gros parcours : les mêmes tracés (`_bands_of`), bâtis dans un fil de travail
        (QPainterPath : permis hors du fil de l'interface), puis gardés et le canevas repeint ; d'ici là, des tracés
        vides (rien n'est montré pour ce parcours). Gardés seulement si le parcours est encore montré, avec la même
        liste de mouvements et la même finesse ; sinon le prochain rendu les redemande."""
        key = id(tp)
        job = self._tp_pending.get(key)
        if job is None or job['tp'] is not tp or job['moves'] is not moves or job['count'] != count \
                or job['tol'] != tol or job['top'] != top:
            job = {'tp': tp, 'moves': moves, 'count': count, 'tol': tol, 'top': top, 'air': QPainterPath(),
                   'danger': QPainterPath(), 'done': False}
            self._tp_pending[key] = job
            if self._tp_batch is None:
                self._tp_batch = _Traces(self)
            self._tp_batch.add(job)
        return [QPainterPath() for _ in range(self.DEPTH_BANDS)], QPainterPath()

    def _toolpath_paths(self, tp):
        """(avances, rapides) en deux chemins (compte des segments, essais)."""
        bands, rapid = self._toolpath_bands(tp, sync=True)
        feed = QPainterPath()
        for b in bands:
            feed.addPath(b)
        return feed, rapid

    def _toolpath_air(self, tp) -> QPainterPath:
        """Les avances hors matière d'un parcours (approches, liaisons, dégagements au-dessus du brut, cam.travel)."""
        self._toolpath_bands(tp)
        e = self._tp_cache.get(id(tp))
        return e[6] if e is not None else QPainterPath()

    def _toolpath_danger(self, tp) -> QPainterPath:
        """Les rapides non verticaux sous le haut du brut (cam.travel) : l'alerte, jamais grise."""
        self._toolpath_bands(tp)
        e = self._tp_cache.get(id(tp))
        return e[8] if e is not None else QPainterPath()

    @staticmethod
    def travel_color() -> str:
        """Le gris des déplacements sur la page et la plaque du thème."""
        cc = canvas_colors()
        return travel.color(cc['page'], cc['blank'], cc['plate'])

    #: au-delà de ce nombre de segments affichés, les parcours sont tracés au trait fin
    HEAVY_PATHS = 200_000

    def heavy_toolpaths(self) -> bool:
        """Beaucoup de segments à tracer : un trait de 1,2 px antialiasé coûte
        100 × plus qu'un trait fin (le contour du trait est calculé segment
        par segment — 2 millions de segments : 23 s contre 0,2 s)."""
        n = sum(b.elementCount() for tp, _c in self.toolpaths for b in self._toolpath_bands(tp)[0])
        # un parcours de plus de `TP_THREAD_MOVES` mouvements, tracés en cours dans un fil : lourd aussi
        return n > self.HEAVY_PATHS or any(self._tp_pending.get(id(tp)) is not None for tp, _c in self.toolpaths)

    #: couleur des zones que signalent les parcours (îles gardées malgré l'arrondi des angles…)
    ZONE_COLOR = '#f08c00'

    def _paint_toolpaths(self, p: QPainter, v) -> None:
        p.save()
        p.setTransform(v)
        p.setBrush(Qt.BrushStyle.NoBrush)
        width = 0 if self.heavy_toolpaths() else 1.2
        n = self.DEPTH_BANDS
        p.setPen(travel.pen(self.travel_color()))      # les déplacements d'abord : l'usinage passe dessus
        for tp, _color in self.toolpaths if self.show_rapids else ():     # « Rapides » : tous les déplacements
            p.drawPath(self._toolpath_bands(tp)[1])
            air = self._toolpath_air(tp)               # approches, liaisons au-dessus du brut
            if not air.isEmpty():
                p.drawPath(air)
        for tp, color in self.toolpaths:
            bands, _rapid = self._toolpath_bands(tp)
            base = QColor(color)
            for i, b in enumerate(bands):              # 2.5D : clair en surface, foncé au fond
                if b.isEmpty():
                    continue
                c = base.lighter(150 - 50 * i // max(1, n - 1)) if i < n // 2 else base.darker(100 + 60 * i // n)
                pen = QPen(c, width)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawPath(b)
        p.setPen(travel.alert_pen())                   # rapides dans la matière : par-dessus tout, toujours montrés
        for tp, _color in self.toolpaths:
            danger = self._toolpath_danger(tp)
            if not danger.isEmpty():
                p.drawPath(danger)
        zones = [z for tp, _c in self.toolpaths for z in (getattr(tp, 'zones', None) or []) if len(z.get('pts') or ()) >= 3]
        if zones:                                      # zones que signalent les parcours (îles gardées…) : orange
            fill = QColor(self.ZONE_COLOR)
            fill.setAlpha(90)
            pen = QPen(QColor(self.ZONE_COLOR), 2.0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(fill)
            for z in zones[:2000]:
                p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in z['pts']]))
        p.restore()

    # --- aperçus posés par-dessus le dessin par un autre module (plugin…), hors du document ----------------------
    #: rayon de prise d'un clic dit aux aperçus (px)
    OVERLAY_PICK_PX = 6.0

    def set_overlay(self, key: str, obj) -> None:
        """L'aperçu `obj` sous la clé `key` (None : retiré), peint par-dessus le dessin et hors du document : ni
        enregistré, ni annulable, ni choisi par un clic. `obj.paint(painter, canvas)` peint en pixels de l'écran
        (`canvas.to_screen(x, y)` place un point du dessin) ; s'il a `clicked(canvas, x, y, tol)`, il apprend chaque
        clic gauche dans la vue (le point du dessin, `tol` : `OVERLAY_PICK_PX` en mm), avant que le clic fasse ce
        qu'il fait sans lui (choisir, tracer…). Un aperçu en faute est ignoré : le dessin n'en souffre pas.
        Le canvas est partagé par tous les onglets de dessin (`set_document`) : un aperçu propre à un dessin le
        retient (weakref de `canvas.doc`) et ne peint ni ne répond que si `canvas.doc` est ce dessin."""
        if obj is None:
            self.overlays.pop(key, None)
        else:
            self.overlays[key] = obj
        self.overlay_update()                            # la scène reste en cache

    def _paint_overlays(self, p: QPainter) -> None:
        for obj in list(self.overlays.values()):
            p.save()
            try:
                obj.paint(p, self)
            except Exception:                            # noqa: BLE001 — un aperçu en faute : ignoré
                pass
            p.restore()

    def _tell_overlays(self, pos: QPointF) -> None:
        if not self.overlays:
            return
        x, y = self.to_doc(pos)
        tol = self.OVERLAY_PICK_PX / max(self.scale, 1e-9)
        for obj in list(self.overlays.values()):
            told = getattr(obj, 'clicked', None)
            if told is None:
                continue
            try:
                told(self, x, y, tol)
            except Exception:                            # noqa: BLE001 — un aperçu en faute : le clic continue
                pass

    # --- contours qui clignotent (formes à la base d'un parcours, `ui.fao_guard`) --------------------------------
    def flash(self, paths, ms: int = 2000) -> None:
        """Les contours `paths` (tracés du dessin) clignotent `ms` millisecondes par-dessus le dessin."""
        from PySide6.QtCore import QTimer
        self.flash_paths = [q for q in paths or [] if q is not None]
        timer = getattr(self, '_flash_timer', None)
        if not self.flash_paths:                         # rien (ou un autre dessin) : arrêté
            if timer is not None:
                timer.stop()
            self._flash_on = False
            self.update()
            return
        qp = QPainterPath()                              # un seul tracé, fait une fois (pas à chaque peinture)
        for q in self.flash_paths[:5000]:
            qp.addPath(to_qpath(q))
        self._flash_qpath, self._flash_smooth = qp, len(self.flash_paths) <= 300
        if timer is None:
            timer = self._flash_timer = QTimer(self)
            timer.setInterval(250)
            timer.timeout.connect(self._flash_tick)
        self._flash_left = max(1, int(ms) // 250)
        self._flash_on = True
        timer.start()
        self.update()

    def _flash_tick(self) -> None:
        self._flash_left -= 1
        self._flash_on = not self._flash_on and self._flash_left > 0
        if self._flash_left <= 0:
            self._flash_timer.stop()
            self.flash_paths = []
            self._flash_on = False
        self.update()

    def _paint_flash(self, p: QPainter) -> None:
        from .cam_panel import COLOUR_BLIND
        p.save()
        smooth = getattr(self, '_flash_smooth', True)    # beaucoup de contours : sans lissage, trait fin
        p.setRenderHint(QPainter.RenderHint.Antialiasing, smooth)
        p.setTransform(self.view())
        pen = QPen(QColor('#d55e00' if COLOUR_BLIND['on'] else '#f03e3e'), 3.0 if smooth else 2.0)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self._flash_qpath)
        p.restore()

    def _paint_cross_marks(self, p: QPainter) -> None:
        """Points d'intersection : cercle rouge (boucle), orange (entre
        contours), violet (entre objets)."""
        from .cam_panel import COLOUR_BLIND
        colors = {'self': '#d55e00', 'contours': '#e69f00', 'objets': '#cc79a7', 'doublon': '#0072b2'} \
            if COLOUR_BLIND['on'] else {'self': '#e03131', 'contours': '#f08c00', 'objets': '#9c36b5',
                                        'doublon': '#1971c2'}
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for x, y, kind in self.cross_marks[:5000]:
            c = self.to_screen(x, y)
            p.setPen(QPen(QColor(colors.get(kind, '#e03131')), 1.6))
            p.drawEllipse(c, 5.0, 5.0)
            p.drawLine(c - QPointF(2.5, 2.5), c + QPointF(2.5, 2.5))
            p.drawLine(c - QPointF(2.5, -2.5), c + QPointF(2.5, -2.5))
        p.restore()

    def _paint_snap(self, p: QPainter) -> None:
        h = self._snap_hit
        if not self.snap.enabled:
            return
        col = QColor(canvas_colors()['snap'])
        if self.snap.tracking and self.snap.tracked:      # marqueurs : petites croix, entourées si posées à la main
            auto = self.snap.auto_marks
            r = 3.0 if auto else 7.0
            p.setPen(QPen(col, 1.2 if auto else 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for x, y in self.snap.tracked:
                c = self.to_screen(x, y)
                p.drawLine(c - QPointF(r, 0), c + QPointF(r, 0))
                p.drawLine(c - QPointF(0, r), c + QPointF(0, r))
                if not auto:
                    p.drawEllipse(c, 4.5, 4.5)
        if h is None:
            return
        c = self.to_screen(h.x, h.y)
        if self._snap_at is not None and (self._snap_at - c).manhattanLength() > 3 * self.snap_px + 4:
            return                                       # repère d'une position passée (zoom, touche, défilement) : rien
        if h.kind in ('tracking', 'extension', 'parallel'):  # lignes de repérage en pointillé, prolongées
            pen = QPen(col, 1.0, Qt.PenStyle.DashLine)
            p.setPen(pen)
            for x0, y0, x1, y1 in self.snap.track_lines:
                a, b = self.to_screen(x0, y0), self.to_screen(x1, y1)
                d = b - a
                n = max(1e-9, (d.x() ** 2 + d.y() ** 2) ** 0.5)
                p.drawLine(a, b + d / n * 40)
        p.setPen(QPen(col, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        r = 5.0
        if h.kind == 'node':
            p.drawRect(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r))
        elif h.kind == 'middle':
            from PySide6.QtGui import QPolygonF
            p.drawPolygon(QPolygonF([QPointF(c.x(), c.y() - r - 1), QPointF(c.x() + r + 1, c.y() + r),
                                     QPointF(c.x() - r - 1, c.y() + r)]))
        elif h.kind == 'center':
            p.drawEllipse(c, r, r)
            p.drawPoint(c)
        elif h.kind == 'perpendicular':
            p.drawLine(c - QPointF(r, -r), c + QPointF(r, r))
            p.drawLine(c - QPointF(r, -r), c - QPointF(r, r))
            p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x(), c.y()))
            p.drawLine(QPointF(c.x(), c.y()), QPointF(c.x(), c.y() + r))
        elif h.kind == 'tangent':
            p.drawEllipse(c, r * 0.8, r * 0.8)
            p.drawLine(c - QPointF(r + 2, r * 0.8), c + QPointF(r + 2, -r * 0.8))
        elif h.kind == 'centroid':
            p.drawEllipse(c, r, r)
            p.drawLine(c - QPointF(r + 2, 0), c + QPointF(r + 2, 0))
            p.drawLine(c - QPointF(0, r + 2), c + QPointF(0, r + 2))
        elif h.kind == 'nearest':
            from PySide6.QtGui import QPolygonF
            p.drawPolygon(QPolygonF([QPointF(c.x() - r, c.y() - r), QPointF(c.x() + r, c.y() - r),
                                     QPointF(c.x() - r, c.y() + r), QPointF(c.x() + r, c.y() + r)]))
        else:
            p.drawLine(c - QPointF(r, r), c + QPointF(r, r))
            p.drawLine(c - QPointF(r, -r), c + QPointF(r, -r))
        at = self._snap_at
        p.setPen(QPen(col, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, self.SNAP_RING_PX, self.SNAP_RING_PX)   # le point accroché, entouré
        if at is not None and (at - c).manhattanLength() > 0.5:
            p.drawLine(QPointF(at), c)                   # le fil : du pointeur au point qu'il prendra

    #: rayon du cercle qui entoure le point accroché (px)
    SNAP_RING_PX = 9.0

    # --- images sous les contours, contours en filaire (demande du 19/12) ----------------------------------------
    #: couleur des contours comparés à une image, tant qu'on n'en choisit pas une autre (rare sur une photo)
    IMAGE_INK = '#ff00d4'

    def _under_rule(self) -> bool:
        """Les images passent-elles dessous ? (toujours pendant une comparaison)"""
        return self.images_under or self.image_compare

    def _goes_under(self, im) -> bool:
        from ..core.underlay import goes_under
        return self.image_compare or goes_under(im, self.images_under)

    def _images_below(self) -> dict:
        """{id: image} des images montrées qui se peignent avant tous les contours, dans l'ordre du dessin."""
        if not self._under_rule():
            return {}
        shown = [L.items for L in self.doc.layers if self.layer_shown(L)]
        got = scene_native.leaves(shown, visible_only=True)
        images = got[1] if got is not None else [leaf for items in shown for leaf in _leaves(items, visible_only=True)
                                                 if isinstance(leaf, Image)]
        return {id(leaf): leaf for leaf in images if self._goes_under(leaf)}

    #: segments du dessin au-delà desquels le filaire passe au trait fin, sans liseré (200 000 : 0,3 s par repeint)
    WIRE_SEGMENTS = 200_000

    def _wire_is_heavy(self) -> bool:
        """Trop d'objets montrés, ou trop de segments, pour un trait épais et son liseré ?"""
        shapes = segments = 0
        for L in self.doc.layers:
            if not self.layer_shown(L):
                continue
            for leaf in _leaves(L.items, visible_only=True):
                src = None if isinstance(leaf, Image) else item_path(leaf)
                shapes += 1
                segments += src.segment_count() if src else 0
                if shapes > self.HIGHLIGHT_MAX or segments > self.WIRE_SEGMENTS:
                    return True
        return False

    def _wire_pens(self) -> dict:
        """Les crayons du filaire : le trait, et le liseré qui le détache d'une image de la même teinte (aucun sur un
        gros dessin : trait fin, cent fois plus rapide)."""
        line = QColor(self.image_ink)
        if not line.isValid():
            line = QColor(self.IMAGE_INK)
        bright = 0.3 * line.redF() + 0.59 * line.greenF() + 0.11 * line.blueF() > 0.55
        halo = QColor('#000000' if bright else '#ffffff')
        halo.setAlpha(150)
        light = self._wire_is_heavy()

        def pen(color, width):
            q = QPen(QColor(color), width)
            q.setCosmetic(True)
            return q
        return {'light': light, 'halo': pen(halo, 3.4), 'line': pen(line, 1.6), 'thin': pen(line, 0),
                'sel': pen(canvas_colors()['selection'], 2.4), 'sel_thin': pen(canvas_colors()['selection'], 0)}

    def _paint_wire(self, p: QPainter, entry, pens: dict, selected: bool) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        if pens['light'] or entry[0].segment_count() > self.HIGHLIGHT_PATH_SEGMENTS:
            p.setPen(pens['sel_thin' if selected else 'thin'])
        else:
            p.setPen(pens['halo'])
            p.drawPath(entry[1])
            p.setPen(pens['sel' if selected else 'line'])
        p.drawPath(entry[1])

    def shown_paths(self, box=None) -> list:
        """Les tracés montrés (formes, textes) ; `box` : ceux dont le rectangle y touche seulement."""
        out = []
        for L in self.doc.layers:
            if not self.layer_shown(L):
                continue
            for leaf in _leaves(L.items, visible_only=True):
                path = None if isinstance(leaf, Image) else item_path(leaf)
                b = path.bbox() if path else None
                if b and (box is None or (b[0] <= box[2] and b[2] >= box[0] and b[1] <= box[3] and b[3] >= box[1])):
                    out.append(path)
        return out

    def _image_as_seen(self, im, q):
        """L'image retouchée pour l'affichage, gardée d'un repeint à l'autre : une seule par image, la dernière."""
        from ..core import underlay
        from . import raster_ops
        view = underlay.view_of(im)
        want = tuple(view[k] for k in ('lumiere', 'contraste', 'seuil', 'inverser'))
        if not any(want):
            self._images_seen.pop(id(im), None)
            return q
        limit = raster_ops.share(len(self._retouched()))
        want += (min(limit, q.width() * q.height()),)
        e = self._images_seen.get(id(im))
        if e is None or e[0] is not im or e[2] is not im.data or e[3] != want:
            e = self._images_seen[id(im)] = (im, raster_ops.adjusted(q, view, limit), im.data, want)
        return e[1]

    def _retouched(self) -> list:
        """Les images du dessin montrées autrement que telles quelles (comptées une fois par repeint)."""
        if self._retouched_now is None:
            from ..core import underlay
            self._retouched_now = [im for _top, im in underlay.images(self.doc) if underlay.KEY in im.extra and any(
                underlay.view_of(im)[k] for k in ('lumiere', 'contraste', 'seuil', 'inverser'))]
        return self._retouched_now

    def _prune_seen(self) -> None:
        """Rend la mémoire des images retouchées qui ne sont plus dans le dessin, ou plus retouchées."""
        self._retouched_now = None
        if self._images_seen:
            live = {id(im) for im in self._retouched()}
            for k in [k for k in self._images_seen if k not in live]:
                del self._images_seen[k]

    def _paint_image(self, p: QPainter, im: Image, selected: bool) -> None:
        e = self._images.get(id(im.data))
        q = e[1] if e is not None and e[0] is im.data else None
        if q is None:
            q = dib_to_qimage(im.data) if im.fmt == 'dib' else None
            if q is None:
                from ..core import safe_image
                q = safe_image.decode(im.data)
            self._images[id(im.data)] = (im.data, q)
        if q is None or q.isNull():
            return
        raw = q
        if 'image_vue' in im.extra:                      # luminosité, contraste, seuil, inversée : à l'affichage
            q = self._image_as_seen(im, q)
        m = im.matrix
        # carré unité (u vers la droite, v vers le bas) → document
        t = QTransform(m.a / q.width(), m.b / q.width(), m.c / q.height(), m.d / q.height(), m.e, m.f)
        p.save()
        p.setTransform(t * p.transform())
        if 'image_vue' in im.extra:                      # réglée dans « Images du dessin »
            from ..core.underlay import view_of
            p.setOpacity(view_of(im)['opacite'])
        light = self._light_images.get(id(im.data))
        if light is None or light[0] is not im.data:
            from .dialogs import light_on_transparent
            light = self._light_images[id(im.data)] = (im.data, light_on_transparent(raw))
        if light[1]:                                     # blanc sur transparent : fond sombre, sinon invisible
            p.fillRect(QRectF(0, 0, q.width(), q.height()), QColor(70, 70, 70))
        p.drawImage(0, 0, q)
        p.restore()
        if selected:
            pen = QPen(QColor(canvas_colors()['selection']), 0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            poly = QPainterPath()
            c = im.corners()
            poly.moveTo(*c[0])
            for pt in c[1:]:
                poly.lineTo(*pt)
            poly.closeSubpath()
            p.drawPath(poly)

    def _black_ink(self) -> str:
        """Encre unique (couleurs d'outils coupées), gardée pour le repeint comme les autres."""
        cache = self.__dict__.setdefault('_inks', {})
        got = cache.get('#000000')
        if got is None:
            got = cache['#000000'] = ink('#000000')
        return got

    def _color(self, it: Item) -> str:
        c = self.doc.item_color(it)
        cache = self.__dict__.setdefault('_inks', {})
        got = cache.get(c)
        if got is None:                                  # thème lu une fois par couleur et par repeint
            got = cache[c] = ink(c)
        return got

    def _paint_grid(self, p: QPainter) -> None:
        step = self.snap.grid_step if self.snap.grid_step > 0 else 10.0
        while step * self.scale < 12:
            step *= 5
        x0, y1 = self.to_doc(QPointF(0, 0))
        x1, y0 = self.to_doc(QPointF(self.width(), self.height()))
        pen = QPen(QColor(*canvas_colors()['grid']), 1)
        p.setPen(pen)
        x = math.floor(x0 / step) * step
        while x <= x1:
            s = self.to_screen(x, 0).x()
            p.drawLine(QPointF(s, 0), QPointF(s, self.height()))
            x += step
        y = math.floor(y0 / step) * step
        while y <= y1:
            s = self.to_screen(0, y).y()
            p.drawLine(QPointF(0, s), QPointF(self.width(), s))
            y += step

    def order_marks(self) -> list:
        """Rang des objets (TypeEdit : ordre des contours) : ceux de la
        sélection dans son ordre, sinon tous les objets affichés dans l'ordre
        du dessin (celui de l'usinage) ; [(rang, (x, y) du départ)]."""
        items = list(self.selection) or [it for it in self.shown_items()]
        out = []
        for n, it in enumerate(items, start=1):
            start = None
            for leaf in _leaves([it]):
                path = item_path(leaf)
                c = next((c for c in (path.contours if path else []) if c.segments), None)
                if c is not None:
                    start = c.segments[0].point(0.0)
                    break
            if start is None:
                bb = it.bbox()
                if not bb:
                    continue
                start = (bb[0], bb[3])
            out.append((n, start))
        return out

    def _paint_directions(self, p: QPainter) -> None:
        """Ctrl+7 (TypeEdit : Ctrl+T) : rang de chaque objet (le sens se lit à la
        couleur des contours ; les flèches sont un réglage à part, `show_arrows`). Pas appelé quand
        « Numéros des contours » est décoché (`show_order_numbers`, round 1176)."""
        p.setPen(QPen(QColor(canvas_colors()['direction']), 1))
        f = p.font()
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        for n, (x, y) in self.order_marks()[:2000]:
            A = self.to_screen(x, y)
            p.drawText(A + QPointF(5, -5), str(n))

    def _paint_direction_arrows(self, p: QPainter) -> None:
        """F10 › Affichage « Flèches de sens » : flèche au départ de chaque
        contour, dans le sens du parcours (indépendante de Ctrl+7)."""
        p.setPen(QPen(QColor(canvas_colors()['direction']), 1))
        for leaf in _leaves(self.shown_items()):
            path = item_path(leaf)
            if not path:
                continue
            for c in path.contours:
                if not c.segments:
                    continue
                s = c.segments[0]
                a, b = s.point(0.0), s.point(0.05)
                A, B = self.to_screen(*a), self.to_screen(*b)
                ang = math.atan2(B.y() - A.y(), B.x() - A.x())
                for da in (2.6, -2.6):
                    p.drawLine(A, A + QPointF(math.cos(ang + da) * 8, math.sin(ang + da) * 8))
                p.drawEllipse(A, 2, 2)

    #: au-delà, les points de contrôle ne sont plus dessinés (lisibilité, vitesse)
    MAX_NODE_MARKS = 20000

    def point_marks(self) -> tuple[list, list]:
        """(départs [(x, y)], points de contrôle [(x, y, lisse)]) des contours
        affichés — ceux demandés par les options d'affichage."""
        from ..core import nodes as N
        starts, marks = [], []
        for leaf in _leaves(self.shown_items()):
            path = item_path(leaf)
            if not path:
                continue
            for c in path.contours:
                if not c.segments:
                    continue
                if self.show_starts:
                    starts.append(tuple(c.segments[0].start))
                if self.show_nodes and len(marks) < self.MAX_NODE_MARKS:
                    for k in range(N.node_count(c)):
                        x, y = N.node_point(c, k)
                        marks.append((x, y, N.is_smooth(c, k)))
        return starts, marks

    def _paint_points(self, p: QPainter) -> None:
        """Points de départ (gros carré plein) et points de contrôle (petit
        carré : angle ; rond : point lisse)."""
        starts, marks = self.point_marks()
        p.save()
        col = QColor(canvas_colors()['direction'])
        p.setPen(QPen(col, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for x, y, smooth in marks:
            c = self.to_screen(x, y)
            if smooth:
                p.drawEllipse(c, 2.5, 2.5)
            else:
                p.drawRect(QRectF(c.x() - 2.5, c.y() - 2.5, 5, 5))
        p.setBrush(col)
        for x, y in starts[:self.MAX_NODE_MARKS]:
            c = self.to_screen(x, y)
            p.drawRect(QRectF(c.x() - 3.5, c.y() - 3.5, 7, 7))
        p.restore()

    #: sélection d'au moins tant d'objets : l'encombrement de ses formes est gardé (`selection_bbox`)
    BBOX_MEMO_MIN = 200
    _bb_memo = None

    def selection_bbox(self):
        """Encombrement de la sélection. Celui des formes d'une grosse sélection est gardé tant que ce sont les mêmes
        tracés (un tracé n'est jamais modifié en place : le même objet, la même liste de contours) ; les textes,
        groupes et images sont relus à chaque fois. Le survol d'une sélection de 20 000 objets le demandait trois
        fois par mouvement de la souris, Ctrl+A trois fois (0,1 s chaque)."""
        sel = self.selection
        if len(sel) < self.BBOX_MEMO_MIN:
            self._bb_memo = None                         # les tracés d'une grosse sélection d'avant : lâchés
            return geom.bbox_union(it.bbox() for it in sel)
        shapes = [it for it in sel if type(it) is Shape]
        paths = [it.path for it in shapes]
        contours = [p.contours for p in paths]           # tenus par le mémo : leurs `id` ne resservent pas
        key = (list(map(id, paths)), list(map(id, contours)), list(map(len, contours)))
        memo = self._bb_memo
        if memo is not None and memo[0] == key:
            part = memo[1]
        else:
            part = scene_native.union(shapes)
            self._bb_memo = (key, part, paths, contours)
        if len(shapes) == len(sel):
            return part
        others = [it for it in sel if type(it) is not Shape]
        return geom.bbox_union([part] + [it.bbox() for it in others])

    #: au-delà, pas de cadre par objet (une sélection de tout un gros dessin)
    FRAMES_MAX = 400
    #: au-delà de tant d'objets choisis, ou de tant de segments, la surbrillance est un trait fin (`_highlight_px`) ;
    #: de même pour un seul tracé de plus de `HIGHLIGHT_PATH_SEGMENTS` segments
    HIGHLIGHT_MAX = 5000
    HIGHLIGHT_SEGMENTS = 50_000
    HIGHLIGHT_PATH_SEGMENTS = 2000

    def _highlight_px(self, leaves: int) -> int:
        """Épaisseur du trait des objets choisis : celle des options ; 0 (trait fin, à la couleur de la sélection)
        pour une très grosse sélection — un trait épais coûte quatre fois un trait fin à tracer (20 000 objets
        choisis : 0,3 s de plus à chaque repeint), et bien plus sur un seul gros tracé (3 000 formes combinées,
        ou le contour d'une hachure : 1 s au lieu de 15 ms)."""
        if leaves > self.HIGHLIGHT_MAX:
            return 0
        n = 0
        for leaf in _leaves(self.selection):
            p = leaf.path if type(leaf) is Shape else (leaf.outline if type(leaf) is Text else None)
            if p:
                n += p.segment_count()
                if n > self.HIGHLIGHT_SEGMENTS:
                    return 0
        return max(1, int(self.highlight_px))

    def selection_frames(self) -> list:
        """Plusieurs objets choisis : le cadre de chacun, à l'écran (un groupe en a un, ses objets non) ; un seul
        objet : aucun, le cadre à poignées est le sien."""
        sel = self.selection
        if not 1 < len(sel) <= self.FRAMES_MAX:
            return []
        out = []
        for it in sel:
            b = it.bbox()
            if b:
                out.append(QRectF(self.to_screen(b[0], b[1]), self.to_screen(b[2], b[3])).normalized())
        return out

    def _paint_bruts(self, p: QPainter, v) -> None:
        """Bruts des ensembles : un cadre pointillé, qui n'est ni gravé ni usiné."""
        from ..core import brut as BR
        pen = None
        for L in self.doc.layers:
            if not self.layer_shown(L):
                continue
            for _it, b in BR.walk(L.items):
                if pen is None:
                    p.save()
                    p.setTransform(v)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    pen = QPen(QColor('#8c4d0d'), 0, Qt.PenStyle.DashLine)
                    pen.setCosmetic(True)
                    p.setPen(pen)
                c = b['corners']
                for k in range(4):
                    a, e = c[k], c[(k + 1) % 4]
                    p.drawLine(QPointF(a[0], a[1]), QPointF(e[0], e[1]))
        if pen is not None:
            p.restore()

    def frozen_selected(self) -> list:
        """Les objets gelés désignés, s'ils sont encore dans le dessin et encore gelés."""
        return [it for it in self.frozen_picked if it.locked and self.doc.layer_of(it) is not None]

    def _paint_frozen(self, p: QPainter) -> None:
        """Un objet gelé désigné : dans sa couleur à lui, sans poignées."""
        frozen = self.frozen_selected()
        if not frozen:
            return
        p.save()
        p.setTransform(self.view())
        pen = QPen(QColor(canvas_colors().get('frozen', '#ff00ff')), 2)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for leaf in _leaves(frozen):
            q = self._qpath(leaf)
            if q is not None:
                p.drawPath(q)
        p.restore()

    def _paint_selection(self, p: QPainter) -> None:
        self._paint_frozen(p)
        bb = self.selection_bbox()
        if not bb:
            return
        a = self.to_screen(bb[0], bb[1])
        b = self.to_screen(bb[2], bb[3])
        r = QRectF(a, b).normalized()
        cc = canvas_colors()
        pen = QPen(QColor(cc['frame']), 1, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)
        frames = self.selection_frames()
        if frames:                                       # plusieurs objets : le cadre de chacun, en points
            p.setPen(QPen(QColor(cc['frame']), 1, Qt.PenStyle.DotLine))
            for f in frames:
                p.drawRect(f)
        p.setPen(QPen(QColor(cc['frame']), 1))
        p.setBrush(QColor(cc['handle']))
        c = self.to_screen(*self.pivot) if self.pivot is not None else r.center()
        if self.rot_mode:
            for h in self._handles(r)[0::2]:
                p.drawEllipse(h, self.handle_px / 2 + 1, self.handle_px / 2 + 1)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, 6, 6)
        else:
            for h in self._handles(r):
                p.drawRect(QRectF(h.x() - self.handle_px / 2, h.y() - self.handle_px / 2, self.handle_px, self.handle_px))
        p.drawLine(c - QPointF(5, 0), c + QPointF(5, 0))
        p.drawLine(c - QPointF(0, 5), c + QPointF(0, 5))
        k = self._knob(r)
        if k is not None:                                # le bouton de rotation, relié au milieu du haut du cadre
            p.setPen(QPen(QColor(cc['frame']), 1))
            p.drawLine(QPointF(r.center().x(), r.top()), k + QPointF(0, self.KNOB_R))
            p.setBrush(QColor(cc['handle']))
            p.drawEllipse(k, self.KNOB_R, self.KNOB_R)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(k.x() - 3, k.y() - 3, 6, 6), 60 * 16, 270 * 16)      # la flèche qui tourne
            p.drawLine(k + QPointF(1.5, -2.6), k + QPointF(3.5, -3.2))

    KNOB_PX = 26.0                                       # le bouton de rotation : au-dessus du cadre, à l'écran
    KNOB_R = 6.0

    def _knob(self, r: QRectF):
        """Où est le bouton de rotation pour le cadre `r` de la sélection (à l'écran) ; None : pas de bouton (autre outil,
        réglage)."""
        if not self.rot_knob or self.tool != 'select' or self.tool_obj is not None:
            return None
        return QPointF(r.center().x(), r.top() - self.KNOB_PX)

    def knob_at(self, pos: QPointF) -> bool:
        """Le bouton de rotation de la sélection sous `pos`."""
        bb = self.selection_bbox() if self.selection else None
        if not bb:
            return False
        k = self._knob(QRectF(self.to_screen(bb[0], bb[1]), self.to_screen(bb[2], bb[3])).normalized())
        return k is not None and abs(k.x() - pos.x()) <= self.KNOB_R + 3 and abs(k.y() - pos.y()) <= self.KNOB_R + 3

    def toggle_rot_mode(self, on=None) -> None:
        """Poignées de rotation ou d'échelle de la sélection (second clic sur elle, le bouton de rotation, Rotation à la
        souris) ; `on` : imposé."""
        from ..i18n import tr
        self.rot_mode = (not self.rot_mode) if on is None else bool(on)
        if self.rot_mode:
            self.measured.emit(tr('Rotation : tirer un coin. Le centre se déplace à la souris, Maj+clic le remet au '
                                  'milieu ; Maj : garder l\'original ; Ctrl : par pas de 15° ; F2 : en chiffres'))
        else:
            self.measured.emit(tr('Échelle : tirer un coin ou un côté. Maj : garder l\'original ; Tab : depuis le '
                                  'centre ; Ctrl : par pas de 100 % ; Ctrl+Alt : un coin sans proportions ; F2 : en '
                                  'chiffres'))
        self.update()

    @staticmethod
    def doc_handles(bb) -> list[tuple[float, float]]:
        """Poignées dans le repère du document (Y vers le haut), dans l'ordre
        haut-gauche, haut, haut-droite, droite, bas-droite, bas, bas-gauche,
        gauche — l'opposée de la poignée i est (i + 4) % 8."""
        x0, y0, x1, y1 = bb
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return [(x0, y1), (cx, y1), (x1, y1), (x1, cy), (x1, y0), (cx, y0), (x0, y0), (x0, cy)]

    def rotation_center(self, bb) -> tuple:
        return self.pivot if self.pivot is not None else ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)

    def pivot_at(self, pos: QPointF) -> bool:
        """Le centre de rotation sous le curseur : au milieu en mode rotation, ou déjà déplacé."""
        if (not self.rot_mode and self.pivot is None) or self.tool != 'select' or self.tool_obj is not None:
            return False
        bb = self.selection_bbox()
        if not bb:
            return False
        q = self.to_screen(*self.rotation_center(bb))
        return abs(q.x() - pos.x()) <= 6 and abs(q.y() - pos.y()) <= 6

    def handle_at(self, pos: QPointF) -> int | None:
        bb = self.selection_bbox()
        if not bb or self.tool != 'select' or self.tool_obj is not None:
            return None
        for i, (x, y) in enumerate(self.doc_handles(bb)):
            if self.rot_mode and i % 2:
                continue                                  # rotation : coins seulement
            q = self.to_screen(x, y)
            if abs(q.x() - pos.x()) <= self.handle_px and abs(q.y() - pos.y()) <= self.handle_px:
                return i
        return None

    @staticmethod
    def scale_matrix(bb, i: int, p, *, free: bool = False, centered: bool = False, anchor=None, whole: bool = False) -> Affine:
        """Transformation qui amène la poignée i en p : coins proportionnels
        (sauf `free`), côtés sur un seul axe ; `centered` : autour du centre ; `anchor` : autour de ce point ;
        `whole` : par pas de 100 %, soit 1, 2, 3 fois ou, en diminuant, 1/2, 1/3."""
        hs = Canvas.doc_handles(bb)
        hx, hy = hs[i]
        if anchor is not None:
            ax, ay = anchor
        else:
            ax, ay = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2) if centered else hs[(i + 4) % 8]
        def ratio(num, den):
            return num / den if abs(den) > 1e-12 else 1.0
        sx = ratio(p[0] - ax, hx - ax)
        sy = ratio(p[1] - ay, hy - ay)
        if i in (1, 5):
            sx = 1.0
        elif i in (3, 7):
            sy = 1.0
        elif not free:
            # projection sur la diagonale : échelle unique, signe conservé
            dx, dy = hx - ax, hy - ay
            s = ((p[0] - ax) * dx + (p[1] - ay) * dy) / max(dx * dx + dy * dy, 1e-24)
            sx = sy = s
        if whole:
            def step(v):
                a = abs(v)
                return math.copysign(max(1.0, round(a)) if a >= 1.0 else 1.0 / max(1.0, round(1.0 / max(a, 1e-6))), v)
            sx, sy = step(sx), step(sy)
        sx = sx if abs(sx) > 1e-6 else 1e-6
        sy = sy if abs(sy) > 1e-6 else 1e-6
        return Affine.translation(ax, ay) @ Affine.scaling(sx, sy) @ Affine.translation(-ax, -ay)

    @staticmethod
    def rotation_matrix(bb, start, p, *, step: float = 0.0, center=None) -> tuple[Affine, float]:
        cx, cy = center if center is not None else ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        a = math.degrees(math.atan2(p[1] - cy, p[0] - cx) - math.atan2(start[1] - cy, start[0] - cx))
        a = (a + 180) % 360 - 180
        if step:
            a = round(a / step) * step
        return Affine.rotation(a, (cx, cy)), a

    @staticmethod
    def _handles(r: QRectF) -> list[QPointF]:
        return [r.topLeft(), QPointF(r.center().x(), r.top()), r.topRight(),
                QPointF(r.right(), r.center().y()), r.bottomRight(),
                QPointF(r.center().x(), r.bottom()), r.bottomLeft(),
                QPointF(r.left(), r.center().y())]

    def _paint_moving(self, p: QPainter) -> int:
        """Sélection en cours de manipulation (repère déjà posé) : ses tracés si
        l'aperçu est actif (TypeEdit : F4), sinon son seul rectangle englobant
        en pointillés ; rend le nombre de tracés dessinés."""
        if not getattr(self, 'drag_preview', True):
            bb = self.selection_bbox()
            if bb:
                p.drawRect(QRectF(bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1]))
            return 0
        n = 0
        for leaf in _leaves(self.selection):
            q = self._qpath(leaf)
            if q is not None:
                p.drawPath(q)
                n += 1
        return n

    def _paint_gesture(self, p: QPainter) -> None:
        d = self._drag
        if not d:
            return
        if d['kind'] == 'band':
            self._band_follow_view(d)
            r = QRectF(d['start'], d['now']).normalized()
            touch = self.band_touch or d.get('boxes', False)
            # objets touchés : vert, tirets longs ; objets inclus : couleur d'aperçu
            band = QColor(CROSSING_COLOR) if touch else QColor(canvas_colors()['preview'])
            p.setPen(QPen(band, 1, Qt.PenStyle.DashDotLine if touch else Qt.PenStyle.DashLine))
            fill = QColor(band)
            fill.setAlpha(30)
            p.setBrush(fill)
            p.drawRect(r)
            if r.width() >= 3 or r.height() >= 3 or d.get('toggled'):    # un simple clic ne montre rien
                from .band_note import paint_note
                paint_note(p, self, d['now'], band, self.band_touch, d.get('boxes', False))
        elif d['kind'] == 'move':
            dx, dy = d['delta']
            p.save()
            p.setTransform(QTransform.fromTranslate(dx, dy) * self.view())
            pen = QPen(QColor(canvas_colors()['selection']), 0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            self._paint_moving(p)
            p.restore()
        elif d['kind'] in ('scale', 'rotate') and d.get('m') is not None:
            m = d['m']
            p.save()
            p.setTransform(QTransform(m.a, m.b, m.c, m.d, m.e, m.f) * self.view())
            pen = QPen(QColor(canvas_colors()['selection']), 0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            self._paint_moving(p)
            p.restore()
            if d['kind'] == 'rotate':
                p.setPen(QColor(canvas_colors()['selection']))
                p.drawText(d['now'] + QPointF(12, -12), f"{d.get('angle', 0.0):.1f}°")
        elif d['kind'] == 'draw':
            path = self._draft_path(d)
            if path:
                p.save()
                p.setTransform(self.view())
                pen = QPen(QColor(canvas_colors()['preview']), 0)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawPath(to_qpath(path))
                p.restore()

    # --- sélection ----------------------------------------------------------
    def toggle_band_mode(self) -> bool:
        """Rectangle de sélection : objets touchés ↔ entièrement inclus (touche E pendant le geste, quel que soit le
        sens du glisser) ; gardé pour les suivants (`bandModeChanged` : la fenêtre le retient). Rend le mode."""
        self.band_touch = not self.band_touch
        self.bandModeChanged.emit(self.band_touch)
        self.overlay_update()
        return self.band_touch

    @property
    def tool(self) -> str:
        """Le nom de l'outil (`tool_obj` : l'outil lui-même) ; en changer abandonne le rectangle de sélection."""
        return self._tool

    @tool.setter
    def tool(self, name: str) -> None:
        if name != getattr(self, '_tool', name):
            self.drop_band()
        self._tool = name

    def drop_band(self) -> bool:
        """Le rectangle de sélection (objets ou points) interrompu : fenêtre quittée, autre onglet, autre outil, bouton
        relâché ailleurs. Il disparaît, rien n'est choisi, et E retrouve son raccourci. Rend vrai s'il y en avait un."""
        if self._drag and self._drag.get('kind') == 'band':
            self._drag = None
        elif getattr(self.tool_obj, 'band', None) is not None:
            t = self.tool_obj                            # Mode Point : les points d'avant le rectangle
            t.sel, t.hsel = (set(x) for x in t.band[3])
            t.band = None
        else:
            return False
        self.overlay_update()
        return True

    def _band_key(self, ev) -> bool:
        """La touche E pendant un rectangle de sélection : prise avant les raccourcis (ShortcutOverride), elle bascule
        le mode. Le rectangle des points (Mode Point) n'a pas de mode, celui de Maj non plus (cadres englobants) : elle
        y est prise sans effet. Encore tenue après le geste, ses répétitions ne lancent rien non plus."""
        t = ev.type()
        if t in (QEvent.Type.FocusOut, QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self._band_key_held = False
            self.drop_band()
            return False
        if t not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease) \
                or ev.key() != Qt.Key.Key_E:
            return False
        if t == QEvent.Type.KeyRelease:
            if not ev.isAutoRepeat():
                self._band_key_held = False
            return False
        d = self._drag if self._drag and self._drag.get('kind') == 'band' else None
        if d is None and getattr(self.tool_obj, 'band', None) is None \
                and not (self._band_key_held and ev.isAutoRepeat()):
            return False
        ev.accept()
        if t == QEvent.Type.KeyPress and not ev.isAutoRepeat():
            self._band_key_held = True
            if d is not None and not d.get('boxes', False):
                d['toggled'] = True
                self.toggle_band_mode()
        return True

    def band_items(self, start: QPointF, now: QPointF, boxes: bool = False) -> list[Item]:
        """Objets de premier niveau pris par le rectangle de sélection
        (coins à l'écran, dans n'importe quel sens) : ceux qu'il contient ;
        `band_touch` (touche E) : aussi ceux qu'il touche (un trait y entre
        ou le traverse). `boxes` (Maj, TypeEdit) : aussi ceux dont la boîte
        englobante y entre."""
        r = QRectF(start, now).normalized()
        a = self.to_doc(r.topLeft())
        b = self.to_doc(r.bottomRight())
        x0, x1 = min(a[0], b[0]), max(a[0], b[0])
        y0, y1 = min(a[1], b[1]), max(a[1], b[1])
        tol = max(0.5 / self.scale, 1e-4)
        out = []
        for L in self.doc.layers:
            if not self.layer_shown(L) or L.locked:
                continue
            for it in scene_native.near(L.items, x0, y0, x1, y1):
                bb = it.bbox()
                if not bb or not it.visible or it.locked or not self._passes_filter(it):
                    continue
                if x0 <= bb[0] and bb[2] <= x1 and y0 <= bb[1] and bb[3] <= y1:
                    out.append(it)
                elif boxes and bb[0] <= x1 and bb[2] >= x0 and bb[1] <= y1 and bb[3] >= y0:
                    out.append(it)
                elif (self.band_touch and bb[0] <= x1 and bb[2] >= x0 and bb[1] <= y1 and bb[3] >= y0
                      and touches_rect(it, (x0, y0, x1, y1), tol)):
                    out.append(it)
        return out

    def _band_follow_view(self, d: dict) -> None:
        """Le coin de départ du rectangle de sélection reste au même point du dessin quand la vue change pendant le
        geste (molette, plusieurs fois, depuis plusieurs centres ; zoom au clavier) : seul l'autre coin suit le
        pointeur."""
        if d.get('start_doc') is not None:
            d['start'] = self.to_screen(*d['start_doc'])

    def select_band(self, d: dict) -> None:
        self.apply_pick(self.band_items(d['start'], d['now'], boxes=d.get('boxes', False)), ctrl=d.get('add', False))
        mode, self.sort_armed = getattr(self, 'sort_armed', None), None
        fn = getattr(self, 'sort_fn', None)
        if mode is not None and fn is not None:         # classement demandé d'avance : le rectangle dit le coin de départ
            fn(mode, from_right=d['start'].x() > d['now'].x(), from_bottom=d['start'].y() > d['now'].y())

    def lasso_items(self, pts: list) -> list:
        """Objets de premier niveau que touche le lasso (polygone en
        coordonnées du dessin) : un de leurs tracés le croise ou y entre ; un
        objet sans tracé (image…) par son encombrement."""
        import shapely
        from shapely.geometry import LineString, box
        try:                                             # tout ce que le trait entoure, même deux fois
            lasso = shapely.union_all(shapely.polygonize([shapely.union_all(LineString([*pts, pts[0]]))]))
        except Exception:
            return []
        if lasso.is_empty:
            return []
        tol = max(0.5 / self.scale, 1e-4)
        out = []
        for L in self.doc.layers:
            if not self.layer_shown(L) or L.locked:
                continue
            for it in scene_native.near(L.items, *lasso.bounds):
                bb = it.bbox()
                if not bb or not it.visible or it.locked or not self._passes_filter(it):
                    continue
                if not lasso.intersects(box(*bb)):
                    continue
                lines = []
                for leaf in _leaves([it]):
                    path = getattr(leaf, 'path', None) or getattr(leaf, 'outline', None)
                    for c in (path.contours if path else []):
                        fl = c.flatten(tol)
                        if len(fl) >= 2:
                            lines.append(LineString(fl))
                if not lines or any(lasso.intersects(g) for g in lines):
                    out.append(it)
        return out

    def apply_pick(self, items: list, ctrl: bool = False) -> None:
        """Objets cliqués ou pris par le rectangle, selon l'opérateur de
        sélection (TypeEdit : standard, zone, ajout, désélection, garder)."""
        from ..core.selsort import combine
        op = getattr(self, 'select_op', 'standard')
        if op == 'standard':
            self.select(items, add=ctrl)
        else:
            self.select(combine(self.selection, items, op, ctrl))
        self.picked.emit()

    def pick(self, pos: QPointF) -> Item | None:
        """Objet de premier niveau sous le curseur (le plus haut d'abord)."""
        got = self.pick_all(pos, first_only=True)
        return got[0] if got else None

    def pick_all(self, pos: QPointF, first_only: bool = False, frozen: bool = False) -> list:
        """Objets de premier niveau sous le curseur, du plus haut au plus bas
        (sélection cyclique) ; `frozen` : seulement les objets gelés. Une image peinte sous les contours vient après
        eux, quel que soit son rang."""
        out, below = [], []
        x, y = self.to_doc(pos)
        tol = PICK_PX / self.scale
        stroker = QPainterPathStroker()
        stroker.setWidth(2 * tol)
        pt = QPointF(x, y)
        for L in reversed(self.doc.layers):
            if not self.layer_shown(L) or L.locked:
                continue
            for top in reversed(scene_native.near(L.items, x, y, x, y, tol)):
                if not top.visible or bool(top.locked) != frozen or not self._passes_filter(top):
                    continue
                bb = top.bbox()
                if not bb or not (bb[0] - tol <= x <= bb[2] + tol and bb[1] - tol <= y <= bb[3] + tol):
                    continue
                image = False                            # une image de cet objet, peinte dessous, est sous le pointeur
                for leaf in _leaves([top]):
                    if isinstance(leaf, Image):
                        b2 = leaf.bbox()
                        if b2[0] <= x <= b2[2] and b2[1] <= y <= b2[3]:
                            if self._goes_under(leaf):
                                image = True
                                continue
                            out.append(top)
                            break
                        continue
                    q = self._qpath(leaf)
                    if q is None:
                        continue
                    if stroker.createStroke(q).contains(pt) or (getattr(leaf, 'filled', False) and q.contains(pt)):
                        out.append(top)
                        break
                else:
                    if image:
                        below.append(top)
                if first_only and out:
                    return out
        return out + below

    def _say_cycled(self, k: int, n: int) -> None:
        from ..i18n import tr
        self.measured.emit(tr('Objet {0} sur {1} sous le curseur (Alt+clic : suivant)').format(k, n))

    def cycle_pick(self, pos: QPointF):
        """Sélection cyclique : l'objet sous le curseur qui suit le seul
        objet choisi (le plus haut sinon) ; rend (objet, rang, nombre)."""
        hits = self.pick_all(pos)
        if not hits:
            return None, 0, 0
        k = 0
        if len(self.selection) == 1:
            k = next(((i + 1) % len(hits) for i, h in enumerate(hits) if h is self.selection[0]), 0)
        self.select([hits[k]])
        return hits[k], k + 1, len(hits)

    def extent_step(self, horizontal: bool) -> float | None:
        """Pas de Ctrl+flèche : largeur (ou hauteur) de la sélection plus
        l'écart des options ; None si la sélection est plate dans ce sens."""
        bb = self.selection_bbox()
        if not bb:
            return None
        size = (bb[2] - bb[0]) if horizontal else (bb[3] - bb[1])
        step = size + self.step_gap_mm
        return step if step > 1e-9 else None

    def pick_frozen(self, pos: QPointF, add: bool = False) -> bool:
        """Un clic sur un objet gelé le désigne, pour pouvoir le dégeler ; Ctrl : plusieurs. Il ne se modifie pas pour autant."""
        got = self.pick_all(pos, first_only=True, frozen=True)
        if not got:
            return False
        if not add:
            self.frozen_picked = got
        elif any(x is got[0] for x in self.frozen_picked):
            self.frozen_picked = [x for x in self.frozen_picked if x is not got[0]]
        else:
            self.frozen_picked = self.frozen_picked + got
        from ..i18n import tr
        self.measured.emit(tr('Objet gelé : il ne se modifie pas ; le bouton Geler le dégèle'))
        self.update()
        return True

    def select(self, items: list[Item], *, add: bool = False) -> None:
        self.rot_mode = False
        self.pivot = None
        if not add:
            self.frozen_picked = []
        frozen = [it for it in items if it.locked]       # d'où que vienne la demande, un objet gelé n'entre pas dans la sélection
        if frozen:
            self.frozen_picked = self.frozen_picked + [it for it in frozen if not any(it is x for x in self.frozen_picked)]
            items = [it for it in items if not it.locked]
        if add:
            ids = {id(i) for i in self.selection}
            for it in items:
                if id(it) in ids:
                    self.selection = [s for s in self.selection if s is not it]
                else:
                    self.selection.append(it)
        else:
            self.selection = list(items)
        self.selectionChanged.emit()
        self.update()

    # --- calques en onglets : un seul calque affiché -----------------------
    def layer_shown(self, L) -> bool:
        """Calque affiché et sélectionnable : visible, et seul calque montré
        quand un onglet de calque est choisi."""
        return L.visible and (self.solo_layer is None or L.id == self.solo_layer)

    def shown_items(self):
        for L in self.doc.layers:
            if self.layer_shown(L):
                yield from (it for it in L.items if it.visible)

    def set_solo(self, layer_id) -> None:
        """Onglet de calque : `layer_id` seul affiché (None = tous)."""
        if layer_id == self.solo_layer:
            return
        self.solo_layer = layer_id
        if layer_id is not None:
            keep = [it for it in self.selection
                    if any(L.id == layer_id and any(x is it for x in L.items) for L in self.doc.layers)]
            if len(keep) != len(self.selection):
                self.selection = keep
                self.selectionChanged.emit()
        self.invalidate()

    def _passes_filter(self, it) -> bool:
        """Filtre de sélection (F9) : l'objet est-il d'une nature choisie ?"""
        active = getattr(self, 'pick_filter', None)
        if active is None:
            return True
        from ..core import selfilter
        return selfilter.allowed(it, active)

    def select_all(self) -> None:
        self.select([it for L in self.doc.layers if self.layer_shown(L) and not L.locked
                     for it in L.items if it.visible and not it.locked and self._passes_filter(it)])

    def invert_selection(self) -> None:
        ids = {id(i) for i in self.selection}
        self.select([it for L in self.doc.layers if self.layer_shown(L) and not L.locked
                     for it in L.items if id(it) not in ids and it.visible and not it.locked and self._passes_filter(it)])

    # --- transformations de la sélection -----------------------------------
    #: dernière transformation faite sur la sélection (Répéter la transformation)
    last_transform: Affine | None = None

    #: une sélection de formes de plus de segments est transformée dans un fil de travail (Déplacer 20 000 formes :
    #: 230 000 segments, environ 1 s de calcul) ; l'interface reste vivante, Annuler ne change rien
    TRANSFORM_THREAD_SEGMENTS = 100_000

    def transform_selection(self, m: Affine, *, record: bool = True) -> bool:
        """La sélection transformée par `m` ; rend vrai si c'est fait, faux sinon (rien de choisi, ou calcul d'une
        grosse sélection annulé : rien n'a changé). `record=False` : l'appelant tient son pas d'annulation — s'il a
        déjà changé le dessin (copies…), à lui de le défaire quand c'est faux."""
        if not self.selection:
            return False
        done = self._transform_big(m, record)
        if done is not None:
            return done
        if record:
            self.last_transform = m
        if record and self.undo_push:
            self.undo_push()
        ids = {id(s): s for s in self.selection}
        new_sel = []
        qt = QTransform(m.a, m.b, m.c, m.d, m.e, m.f)
        from ..core import memory
        with memory.bulk(plain=True):                    # des centaines de milliers de segments neufs : une collecte
            for L in self.doc.layers:                    # avant, pas trois pendant
                for i, it in enumerate(L.items):
                    if id(it) in ids:
                        t = it.transformed(m)
                        L.items[i] = t
                        new_sel.append(t)
                        # chemins d'affichage : transformés par Qt plutôt que reconstruits
                        for old, new in zip(_leaves([it]), _leaves([t])):
                            src = item_path(new)
                            e = self._entry(old) if src else None
                            if e is not None:
                                q = qt.map(e[1])
                                self._cache[id(src)] = (src, q, _cull_rect(q))
        self.selection = new_sel
        self._prune = True                               # (les chemins d'affichage d'avant : pas gardés sans fin)
        self.documentChanged.emit()
        self.selectionChanged.emit()
        self.update()
        return True

    def transform_each(self, moves: list) -> bool:
        """Chaque objet par sa propre matrice (`moves` : [(objet du dessin, matrice)]) en un seul changement du dessin —
        aligner 6 000 objets un par un reparcourait tout le dessin à chacun (22/12 : plusieurs minutes sans réponse).
        Les objets changés deviennent la sélection. Le pas d'annulation est à l'appelant. Rend vrai si c'est fait, faux
        sinon (rien, ou calcul d'une grosse sélection annulé : rien n'a changé)."""
        by_id = {id(it): m for it, m in moves}
        doc = self.doc
        spots = [(L, i, it) for L in doc.layers for i, it in enumerate(L.items) if id(it) in by_id]
        if not spots:
            return False
        items = [it for _L, _i, it in spots]
        if all(type(it) is Shape for it in items):       # comme `_transform_big` : dans un fil si c'est gros
            jobs = [(it, by_id[id(it)], self._entry(it) if it.path else None) for it in items]
            if sum(it.path.segment_count() for it in items) > self.TRANSFORM_THREAD_SEGMENTS:
                from ..i18n import tr
                from .progress import Cancelled, run
                try:
                    got = run(self.window(), tr('Transformer la sélection'), _transformed_each, jobs)
                except Cancelled:
                    return False
                if self.doc is not doc or any(not any(L is x for x in doc.layers) or i >= len(L.items) or
                                              L.items[i] is not it for L, i, it in spots):
                    return False                         # le dessin a changé pendant le calcul : rien n'est posé
            else:
                got = _transformed_each(jobs)
        else:                                            # textes, groupes, images : leurs chemins refaits à l'affichage
            got = [(it.transformed(by_id[id(it)]), None) for it in items]
        for (L, i, _it), (t, e) in zip(spots, got):
            L.items[i] = t
            if e is not None:
                self._cache[id(e[0])] = e
        self.selection = [t for t, _e in got]
        self._prune = True
        self.documentChanged.emit()
        self.selectionChanged.emit()
        self.update()
        return True

    def _transform_big(self, m: Affine, record: bool) -> bool | None:
        """Une grosse sélection de formes seules (ni texte, ni groupe, ni image) : les formes transformées et leurs
        chemins d'affichage calculés dans un fil de travail (`_transformed_shapes`), puis posées ici comme le fait
        `transform_selection` — le même résultat, le même pas d'annulation (pris après le calcul, avant le moindre
        changement). Rend None si la sélection n'est pas de ce genre (rien n'est fait), True si c'est fait, False si
        le calcul est annulé ou si le dessin a changé entre-temps (rien n'est posé)."""
        sel = self.selection
        if not all(type(it) is Shape for it in sel) or \
                sum(it.path.segment_count() for it in sel) <= self.TRANSFORM_THREAD_SEGMENTS:
            return None
        from ..i18n import tr
        from .progress import Cancelled, run
        doc = self.doc
        ids = {id(s) for s in sel}
        spots = [(L, i, it) for L in doc.layers for i, it in enumerate(L.items) if id(it) in ids]
        entries = [self._entry(it) if it.path else None for _L, _i, it in spots]      # le cache : lu dans ce fil
        qt = QTransform(m.a, m.b, m.c, m.d, m.e, m.f)
        try:
            got = run(self.window(), tr('Transformer la sélection'), _transformed_shapes,
                      [it for _L, _i, it in spots], m, qt, entries)
        except Cancelled:
            return False
        if self.doc is not doc or any(not any(L is x for x in doc.layers) or i >= len(L.items) or L.items[i] is not it
                                      for L, i, it in spots):
            return False                                 # le dessin a changé pendant le calcul : rien n'est posé
        if record:
            self.last_transform = m
        if record and self.undo_push:
            self.undo_push()
        new_sel = []
        for (L, i, _it), (t, e) in zip(spots, got):
            L.items[i] = t
            new_sel.append(t)
            if e is not None:
                self._cache[id(e[0])] = e
        self.selection = new_sel
        self._prune = True                               # (les chemins d'affichage d'avant : pas gardés sans fin)
        self.documentChanged.emit()
        self.selectionChanged.emit()
        self.update()
        return True

    #: rayon du raccord et taille du chanfrein entre deux traits (mm), réglés par la fenêtre principale
    fillet_radius = 2.0
    chamfer_size = 2.0

    def fillet_two(self, a, pa, b, pb, radius=None, chamfer: bool = False) -> bool:
        """Raccord entre les traits a et b cliqués en pa et pb (core.fillet2),
        annulable ; l'arc rejoint le premier trait. False si impossible."""
        from ..core import fillet2 as F2
        r = (self.chamfer_size if chamfer else self.fillet_radius) if radius is None else radius
        ia = next((i for i, c in enumerate(a.path.contours) if not c.closed and c.segments), None)
        ib = next((i for i, c in enumerate(b.path.contours) if not c.closed and c.segments), None)
        if ia is None or ib is None:
            return False
        ia = min((i for i, c in enumerate(a.path.contours) if not c.closed and c.segments),
                 key=lambda i: min(geom.dist(pa, s.start) for s in a.path.contours[i].segments))
        ib = min((i for i, c in enumerate(b.path.contours) if not c.closed and c.segments),
                 key=lambda i: min(geom.dist(pb, s.start) for s in b.path.contours[i].segments))
        got = F2.fillet(a.path.contours[ia], pa, b.path.contours[ib], pb, max(0.0, r), chamfer)
        if got is None:
            return False
        na, nb, arc = got
        if self.undo_push:
            self.undo_push()
        ca = list(a.path.contours)
        ca[ia] = na
        if arc is not None:
            ca.append(arc)
        a.path = Path(ca)
        cb = list(b.path.contours)
        cb[ib] = nb
        b.path = Path(cb)
        self.invalidate([a, b])
        self.documentChanged.emit()
        self.update()
        return True

    #: rayon de la gomme (mm)
    eraser_radius = 1.0
    #: textes non vectorisés que le dernier passage de la gomme a épargnés
    erase_spared = 0
    #: le dernier passage a été annulé pendant la barre d'attente (rien n'est posé)
    erase_cancelled = False

    def _erase_texts(self, region, among) -> int:
        """Les textes (non vectorisés) sous la gomme, que la gomme ne détruit pas : leur nombre (ils sont épargnés,
        la barre d'état le dit ; Vectoriser d'abord pour les gommer)."""
        import shapely
        pool = self.selection if among is None and self.selection else None
        chosen = {id(s) for s in _leaves(pool)} if pool else None
        n = 0
        for L in self.doc.layers:
            if not self.layer_shown(L) or getattr(L, 'locked', False):
                continue
            for it in _leaves(L.items, True):
                if isinstance(it, Text) and it.visible and (chosen is None or id(it) in chosen):
                    b = it.bbox()
                    if b and region.intersects(shapely.box(*b)):             # la zone réelle, pas sa boîte
                        n += 1
        return n

    def blob_paint(self, points, radius) -> int:
        """Pinceau à aplat (core.eraser.paint) : la zone peinte, réunie aux
        formes fermées visibles de l'outil courant qu'elle touche, devient une
        forme pleine (annulable). Rend le nombre de formes fondues. `radius` :
        un rayon, ou un par point (pression du stylet)."""
        from ..core import eraser as ER
        from ..core.pathops import _to_shapely
        region = ER.eraser_region(points, radius)
        tool = self.current_tool_index
        touched = []
        for L in self.doc.layers:
            if not self.layer_shown(L) or L.locked:      # une forme d'un calque verrouillé n'est pas fondue
                continue
            for it in L.items:
                if isinstance(it, Shape) and it.visible and not it.locked and it.tool == tool and \
                        any(c.closed for c in it.path.contours):
                    b = it.bbox()
                    if b and _to_shapely(Path([c for c in it.path.contours if c.closed])).intersects(region):
                        touched.append(it)
        new = ER.paint([s.path for s in touched], region)
        if not new.contours:
            return 0
        if self.undo_push:
            self.undo_push()
        ids = {id(s) for s in touched}
        follow = self.ops_guard(touched) if self.ops_guard else None
        home = self.doc.home_for(touched)
        for L in self.doc.layers:
            L.items = [it for it in L.items if id(it) not in ids]
        sh = Shape(path=new, tool=tool, filled=True)
        self.doc.add(sh, home)
        if follow:
            follow()                                     # peinte en plus : aucune opération ne visait cette forme
        self.select([sh])
        self.invalidate()
        self.documentChanged.emit()
        self.update()
        return len(touched)

    def erase(self, points, radius, rect=None) -> int:
        """Gomme (core.eraser) sur les formes de la sélection, sinon toutes
        les formes visibles et libres ; annulable. Rend le nombre d'objets
        touchés. `radius` : un rayon, ou un par point (pression du stylet).
        `rect` : (a, b), le rectangle d'Alt+glisser à la place du passage.
        Réglages (`eraser_opts`, clic droit sur le bouton) : bout (angle,
        rondeur), précision des courbes réajustées, cible (« auto » : la
        sélection s'il y en a une, sinon tout ; « selection » ; « tout »).
        Les textes non vectorisés sont épargnés (`erase_spared`)."""
        from ..core import eraser as ER
        o = dict(ERASER_OPTS, **(getattr(self, 'eraser_opts', None) or {}))
        prec = max(0.001, float(o['precision']))
        smooth = 1.0 / max(self.scale, 1e-9)            # un pixel à l'écran
        self.erase_spared = 0
        self.erase_cancelled = False
        if o['target'] == 'selection' and not self.selection:
            return 0
        if rect is not None:
            (x0, y0), (x1, y1) = rect
            if min(abs(x1 - x0), abs(y1 - y0)) < max(prec, smooth):
                return 0                                 # rectangle plat ou minuscule : rien (comme VectorCraft)
            region = ER.rect_region(*rect)
        else:                                            # le même passage allégé pour toucher et pour couper
            points, radius = ER.simplify_stroke(points, radius, max(prec, smooth))
            region = ER.eraser_region(points, radius, o['angle'], o['roundness'])
        import shapely
        shapely.prepare(region)                          # des milliers de tests « touche-t-elle ? » sur la même zone
        among = [] if o['target'] == 'tout' else None
        self.erase_spared = self._erase_texts(region, among)
        r = region.bounds
        todo = []
        for s in self._punch_targets(among):             # comme l'emporte-pièce : ni caché, ni verrouillé
            b = s.path.bbox()
            if b and not (b[0] > r[2] or b[2] < r[0] or b[1] > r[3] or b[3] < r[1]):
                todo.append(s)                           # loin de la gomme : pas de géométrie à bâtir
        if not todo:
            return 0
        cut = ER.Cutters(points, radius, o['angle'], o['roundness'], prec, smooth=smooth, rect=rect)
        paths = [s.path for s in todo]

        def work():                                      # sans objet Qt : peut tourner hors du fil de l'interface
            return [ER.erase(p, region, prec, cut) for p in paths]
        if len(todo) > ERASE_THREAD_SHAPES:
            from ..i18n import tr
            from .progress import Cancelled, run
            try:                                         # gros geste sur un gros dessin : barre d'attente, Annuler
                got = run(self.window(), tr('Gomme'), work)
            except Cancelled:
                self.erase_cancelled = True              # Annuler pendant la barre : rien n'est posé
                return 0
        else:
            got = work()
        changes = [(s, new) for s, new in zip(todo, got) if new is not None]
        if not changes:
            return 0
        if self.undo_push:
            self.undo_push()
        gone = set()
        for s, new in changes:
            if new.contours:
                s.path = new
            else:
                gone.add(id(s))
        if gone:
            self._drop_leaves(gone)                      # une forme gommée en entier quitte aussi son groupe
        self.invalidate()
        self.documentChanged.emit()
        self.update()
        return len(changes)

    # --- emporte-pièce à la souris (demande du 18/11) -----------------------------------------
    def _punch_targets(self, among=None, skip=()) -> list:
        """Les formes que l'emporte-pièce peut couper : les formes visibles et libres des calques montrés et non
        verrouillés — celles de la sélection seulement, s'il y en a une. `among` : des objets (groupes compris) à la
        place de la sélection ; une liste vide : tout le dessin. `skip` : des objets épargnés (la forme prise pour
        pointeur). Reconnus par leur identifiant, que Ctrl+Z garde (il remet des copies des objets)."""
        def key(s):
            return getattr(s, 'id', None) or id(s)
        pool = self.selection if among is None else among
        chosen = {key(s) for s in _leaves(pool)} if pool else None
        spared = {key(s) for s in _leaves(list(skip))} if skip else set()
        return [s for L in self.doc.layers if self.layer_shown(L) and not getattr(L, 'locked', False)
                for s in _leaves(L.items, True)
                if isinstance(s, Shape) and s.visible and not s.locked and (chosen is None or key(s) in chosen)
                and key(s) not in spared]

    def _drop_leaves(self, gone: set) -> None:
        """Les objets d'identité dans `gone` retirés du dessin, où qu'ils soient (dans un groupe aussi : un groupe
        vidé part avec eux) ; la sélection suit."""
        def keep(items):
            out = []
            for it in items:
                if id(it) in gone:
                    continue
                if isinstance(it, Group):
                    it.children = keep(it.children)
                    if not it.children:
                        continue
                out.append(it)
            return out
        follow = self.ops_guard([it for L in self.doc.layers for it in _leaves(L.items) if id(it) in gone],
                                soft=True) if self.ops_guard else None
        for L in self.doc.layers:
            L.items = keep(L.items)
        self.selection = keep(list(self.selection))
        if follow:
            follow()

    def _punch_nearest(self, dp, reach: float, among=None, skip=()):
        """(forme, rang du contour) du contour le plus proche de `dp` à moins de `reach` mm ; None : aucun."""
        from ..core import punchtool as PT
        best = None
        for s in self._punch_targets(among, skip):
            b = s.bbox()
            if not b or dp[0] < b[0] - reach or dp[0] > b[2] + reach or dp[1] < b[1] - reach or dp[1] > b[3] + reach:
                continue
            i, d = PT.nearest_contour(s.path, dp)
            if i >= 0 and d <= reach and (best is None or d < best[2]):
                best = (s, i, d)
        return best

    def punch_preview(self, dp, spec: dict, among=None, skip=()):
        """Ce que l'emporte-pièce montre sous la souris : (forme posée ou None, morceau retiré ou None) ; `among`,
        `skip` : voir `_punch_targets`."""
        from ..core import punchtool as PT
        kind = spec.get('kind', 'segment')
        if kind == 'segment':
            hit = self._punch_nearest(dp, max(12.0 / max(self.scale, 1e-9), 1e-6), among, skip)
            if hit is None:
                return None, None
            pc = PT.removed_piece(hit[0].path.contours[hit[1]], dp, float(spec.get('length', 0.0)))
            return None, (Path([pc]) if pc is not None and pc.segments else None)
        if kind == 'forme':                              # la forme prise pour pointeur, telle quelle, sous la souris
            return PT.place(spec.get('stamp'), dp), None
        size = float(spec.get('diameter', 0.0)) if kind == 'cercle' else float(spec.get('width', 0.0))
        return PT.region(kind, dp, size, float(spec.get('height', 0.0)), float(spec.get('angle', 0.0))), None

    def punch_at(self, dp, spec: dict, among=None, reach: float | None = None, before=None, skip=()) -> int:
        """L'emporte-pièce appliqué au point `dp` : segment — le contour le plus proche (à 12 px, ou à `reach` mm)
        perd la longueur réglée ; rectangle, cercle, forme — tout ce que la forme couvre est retiré. `among`, `skip` :
        voir `_punch_targets` ; `before()` : appelé à la place du pas d'annulation, juste avant de changer le dessin
        (l'assistant). Annulable ; rend le nombre de formes changées."""
        from ..core import punchtool as PT
        kind = spec.get('kind', 'segment')
        changes = []
        if kind == 'segment':
            near = max(12.0 / max(self.scale, 1e-9), 1e-6) if reach is None else max(float(reach), 1e-6)
            hit = self._punch_nearest(dp, near, among, skip)
            if hit is not None:
                s, i, _d = hit
                rest = PT.remove_length(s.path.contours[i], dp, float(spec.get('length', 0.0)))
                if rest is not None:
                    changes.append((s, Path(list(s.path.contours[:i]) + rest + list(s.path.contours[i + 1:]))))
        else:
            shape, _pc = self.punch_preview(dp, spec)
            if shape is not None:
                for s in self._punch_targets(among, skip):
                    new = PT.punch_region(s.path, shape, bool(getattr(s, 'filled', False)),
                                          open_closed=bool(spec.get('open_closed', False)))
                    if new is not None:
                        changes.append((s, new))
        if not changes:
            return 0
        if before is not None:
            before()
        elif self.undo_push:
            self.undo_push()
        gone = set()
        for s, new in changes:
            kept = [c for c in new.contours if c.segments]
            if kept:
                s.path = Path(kept)
                if getattr(s, 'filled', False) and not any(c.closed for c in kept):
                    s.filled = False                     # une surface ouverte par l'emporte-pièce : un trait
            else:
                gone.add(id(s))
        if gone:
            self._drop_leaves(gone)
        self.invalidate()
        self.documentChanged.emit()
        self.update()
        return len(changes)

    #: saisie de point en cours : ('m2p', [points]) ou ('from', [base]) ; None sinon
    point_mode = None
    #: décalage demandé pour « Depuis » : fonction() → (dx, dy) ou None (fenêtre principale)
    ask_offset_fn = None

    def start_point_mode(self, kind: str) -> bool:
        """Le prochain point de l'outil courant sera le milieu de deux points
        cliqués ('m2p') ou un point de base cliqué plus un décalage ('from')."""
        if self.tool_obj is None:
            return False
        self.point_mode = (kind, [])
        return True

    def _point_modifier(self, dp):
        """Clic pendant une saisie de point : None tant qu'elle n'est pas
        finie, puis le point obtenu (rendu à l'outil)."""
        if self.point_mode is None:
            return dp
        kind, pts = self.point_mode
        pts.append(dp)
        if kind == 'm2p':
            if len(pts) < 2:
                from ..i18n import tr
                self.measured.emit(tr('Milieu : second point'))
                return None
            self.point_mode = None
            return ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
        self.point_mode = None                           # 'from' : base, puis décalage demandé
        off = self.ask_offset_fn() if self.ask_offset_fn is not None else None
        if off is None:
            return None
        return (pts[0][0] + off[0], pts[0][1] + off[1])

    def place_copies(self, items, dx: float, dy: float) -> int:
        """Copies des objets décalées de (dx, dy), ajoutées au calque de
        chacun (annulable) ; rend leur nombre."""
        from ..core.geom import Affine
        if not items:
            return 0
        if self.undo_push:
            self.undo_push()
        m = Affine.translation(dx, dy)
        for it in items:
            L = self.doc.layer_of(it) or self.doc.active_layer
            L.items.append(it.clone().transformed(m))
        self.invalidate()
        self.documentChanged.emit()
        self.update()
        return len(items)

    def tab_marks(self) -> list:
        """Pontets posés à la main sur les formes visibles : [(x, y)]."""
        return [tuple(p[:2]) for L in self.doc.layers if self.layer_shown(L)
                for leaf in _leaves(L.items, True) if isinstance(leaf, Shape)
                for p in (leaf.extra.get('tabs_xy') or [])]

    def lead_marks(self) -> list:
        """Entrées et sorties posées à la main sur les formes visibles : [(x, y)]."""
        return [tuple(p[:2]) for L in self.doc.layers if self.layer_shown(L)
                for leaf in _leaves(L.items, True) if isinstance(leaf, Shape)
                for p in (leaf.extra.get('lead_xy') or [])]

    def lead_pick(self, dp):
        """Au point cliqué : (forme, indice de sa marque, point de la marque), ou (forme, None, point du contour fermé le plus
        proche, à moins de quelques pixels), ou None."""
        import math
        from shapely.geometry import LineString, Point
        tol = 3 * PICK_PX / max(self.scale, 1e-9)
        best = None
        for L in self.doc.layers:
            if not self.layer_shown(L) or L.locked:
                continue
            for leaf in _leaves(L.items, True):
                if not isinstance(leaf, Shape) or not leaf.visible:
                    continue
                for i, m in enumerate(leaf.extra.get('lead_xy') or []):
                    if math.dist(m[:2], dp) <= tol:
                        return leaf, i, (m[0], m[1])
                for c in leaf.path.contours:
                    pts = c.flatten(0.01)
                    if not c.closed or len(pts) < 3:
                        continue
                    ring = LineString(list(pts) + [pts[0]])
                    d = ring.distance(Point(dp))
                    if d <= tol and (best is None or d < best[0]):
                        q = ring.interpolate(ring.project(Point(dp)))
                        best = (d, leaf, (q.x, q.y))
        return None if best is None else (best[1], None, best[2])

    def toggle_tab(self, dp):
        """Pontet à la main au point cliqué : ôté s'il y en a un tout près,
        sinon posé sur le contour fermé le plus proche (à moins de quelques
        pixels). Rend True (posé), False (ôté) ou None (rien)."""
        import math
        from shapely.geometry import LineString, Point
        tol = 3 * PICK_PX / max(self.scale, 1e-9)
        best = None
        for L in self.doc.layers:
            if not self.layer_shown(L) or L.locked:
                continue
            for leaf in _leaves(L.items, True):
                if not isinstance(leaf, Shape) or not leaf.visible:
                    continue
                marks = leaf.extra.get('tabs_xy') or []
                for i, m in enumerate(marks):
                    if math.dist(m[:2], dp) <= tol:
                        if self.undo_push:
                            self.undo_push()
                        left = marks[:i] + marks[i + 1:]      # liste neuve : le pas d'annulation garde l'ancienne
                        if left:
                            leaf.extra['tabs_xy'] = left
                        else:
                            leaf.extra.pop('tabs_xy', None)
                        self.documentChanged.emit()
                        return False
                for c in leaf.path.contours:
                    pts = c.flatten(0.01)
                    if not c.closed or len(pts) < 3:
                        continue
                    ring = LineString(list(pts) + [pts[0]])
                    d = ring.distance(Point(dp))
                    if d <= tol and (best is None or d < best[0]):
                        q = ring.interpolate(ring.project(Point(dp)))
                        best = (d, leaf, (q.x, q.y))
        if best is None:
            return None
        if self.undo_push:
            self.undo_push()
        best[1].extra['tabs_xy'] = [*(best[1].extra.get('tabs_xy') or []), [best[2][0], best[2][1]]]
        self.documentChanged.emit()
        return True

    #: contour de zone : écart toléré entre les traits (mm, 0 : zones fermées seulement)
    boundary_gap = 0.0

    def boundary_at(self, dp, islands: bool = True):
        """Contour de zone : nouvelle forme fermée sur la zone cliquée,
        délimitée par les traits visibles (annulable) ; None si aucune."""
        from ..core.boundary import boundary_at
        paths = []
        for L in self.doc.layers:
            if not self.layer_shown(L):
                continue
            for leaf in _leaves(L.items, True):
                if not leaf.visible:
                    continue
                path = leaf.path if isinstance(leaf, Shape) else getattr(leaf, 'outline', None)
                if path:
                    paths.append(path)
        new = boundary_at(paths, dp, islands=islands, gap=float(self.boundary_gap or 0.0))
        if new is None or not new.contours:
            return None
        if self.undo_push:
            self.undo_push()
        sh = Shape(path=new, tool=self.current_tool_index)
        self.doc.add(sh)
        self.select([sh])
        self.documentChanged.emit()
        self.update()
        return sh

    def stretch(self, rect, dx: float, dy: float) -> int:
        """Étirer : nœuds des formes (de la sélection, sinon toutes les formes
        visibles et libres) pris dans `rect` déplacés de (dx, dy). Annulable ;
        rend le nombre de nœuds déplacés."""
        from ..core import memory
        from ..core import stretch as ST
        shapes = [s for s in _leaves(self.selection) if isinstance(s, Shape)] if self.selection else \
            [s for L in self.doc.layers if self.layer_shown(L) for s in _leaves(L.items, True)
             if isinstance(s, Shape) and s.visible]
        changes, ready = [], []
        move = QTransform.fromTranslate(dx, dy)
        with memory.bulk(plain=True):
            for s in shapes:
                if s.locked or not s.path:
                    continue
                old = s.path
                new, n = ST.stretch_path(old, rect, dx, dy)
                if n:
                    changes.append((s, new, n))
                    e = self._cache.get(id(old)) if '_from' in new.__dict__ else None     # déplacé d'un bloc : son
                    if e is not None and e[0] is old:                                     # chemin d'affichage aussi
                        q = move.map(e[1])
                        ready.append((new, q, _cull_rect(q)))
        if not changes:
            return 0
        if self.undo_push:
            self.undo_push()
        for s, new, _n in changes:
            s.path = new
        self.invalidate([s for s, _p, _n in changes])
        self.keep_entries(ready)
        self.documentChanged.emit()
        self.update()
        return sum(n for _s, _p, n in changes)

    def other_segments(self, it, within=None) -> list:
        """Les segments des objets affichés autres que `it` ; `within` : seulement ceux des objets qui touchent ces bornes."""
        others = []
        for L in self.doc.layers:
            if not self.layer_shown(L):
                continue
            for leaf in _leaves(L.items, True):
                if leaf is it:
                    continue
                path = leaf.path if isinstance(leaf, Shape) else getattr(leaf, 'outline', None)
                if not path:
                    continue
                lb = path.bbox()
                if within is not None and (not lb or lb[0] > within[2] or lb[2] < within[0] or lb[1] > within[3]
                                           or lb[3] < within[1]):
                    continue
                for c in path.contours:
                    others += c.segments
        return others

    def trim_at(self, sp: QPointF, dp, mode: str = 'trim') -> bool:
        """Tronquer (supprimer le morceau cliqué entre deux intersections) ou
        prolonger (le bout le plus proche jusqu'au premier objet) la forme
        sous le curseur. Annulable ; False si rien n'a changé."""
        from ..core import trim as TR
        it = self.pick(sp)
        if not isinstance(it, Shape) or it.locked:
            return False
        others = self.other_segments(it, it.bbox() if mode == 'trim' else None)
        fn = {'trim': TR.trim, 'extend_arc': TR.extend_arc}.get(mode, TR.extend)
        new = fn(it.path, others, dp)
        if new is None:
            return False
        if self.undo_push:
            self.undo_push()
        if any(c.segments for c in new.contours):
            it.path = Path([c for c in new.contours if c.segments])
            self.invalidate([it])
        else:
            L = self.doc.layer_of(it)
            follow = self.ops_guard([it], soft=True) if self.ops_guard else None
            if L is not None:
                L.items = [x for x in L.items if x is not it]
            if follow:
                follow()
            self.selection = [x for x in self.selection if x is not it]
            self.invalidate()
        self.documentChanged.emit()
        self.update()
        return True

    def symmetry_axis(self) -> float:
        """Abscisse de l'axe du dessin symétrique : milieu de la plaque, sinon 0."""
        pl = self.doc.plate
        return pl.x + pl.width / 2 if pl is not None else 0.0

    def symmetry_center(self) -> tuple[float, float]:
        """Centre de la symétrie cyclique : centre de la plaque, sinon l'origine."""
        pl = self.doc.plate
        return (pl.x + pl.width / 2, pl.y + pl.height / 2) if pl is not None else (0.0, 0.0)

    def _paint_symmetry(self, p: QPainter) -> None:
        if self.symmetric:
            p.setPen(QPen(QColor(canvas_colors()['symmetry']), 1, Qt.PenStyle.DashDotLine))
            x = self.to_screen(self.symmetry_axis(), 0).x()
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        if self.cyclic >= 2:
            import math
            p.setPen(QPen(QColor(canvas_colors()['symmetry']), 1, Qt.PenStyle.DashDotLine))
            c = self.to_screen(*self.symmetry_center())
            r = math.hypot(self.width(), self.height())
            for k in range(self.cyclic):
                a = math.radians(90 + 360.0 * k / self.cyclic)
                p.drawLine(c, QPointF(c.x() + r * math.cos(a), c.y() - r * math.sin(a)))
        self._paint_notes(p)

    # --- notes (post-it) -----------------------------------------------------------------
    NOTE_W, NOTE_PAD = 180, 6

    def notes(self) -> list:
        n = self.doc.extra.get('notes') if isinstance(self.doc.extra, dict) else None
        return n if isinstance(n, list) else []

    def _note_rect(self, note) -> QRectF:
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(self.font())
        lines = str(note.get('text', '')).split('\n') or ['']
        h = fm.height() * max(1, len(lines)) + 2 * self.NOTE_PAD
        w = min(self.NOTE_W * 2, max(80, max(fm.horizontalAdvance(l) for l in lines) + 2 * self.NOTE_PAD))
        pt = self.to_screen(float(note.get('x', 0.0)), float(note.get('y', 0.0)))
        return QRectF(pt.x(), pt.y() - h, w, h)

    def note_at(self, pos: QPointF) -> int | None:
        if not self.show_notes:
            return None
        for i in reversed(range(len(self.notes()))):
            if self._note_rect(self.notes()[i]).contains(pos):
                return i
        return None

    def _paint_notes(self, p: QPainter) -> None:
        if not self.show_notes:
            return
        for note in self.notes():
            r = self._note_rect(note)
            p.setPen(QPen(QColor('#b38f00'), 1))
            p.setBrush(QColor(note.get('color') or '#fff2a8'))
            p.drawRect(r)
            p.setPen(QColor('#3a3000'))
            p.drawText(r.adjusted(self.NOTE_PAD, self.NOTE_PAD, -self.NOTE_PAD, -self.NOTE_PAD),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), str(note.get('text', '')))

    def _arm_move(self, drag) -> None:
        """Délai de maintien écoulé : le glisser peut déplacer (curseur
        « déplacement » pour le signaler)."""
        if self._drag is drag and not drag.get('armed'):
            drag['armed'] = True
            self.setCursor(Qt.CursorShape.SizeAllCursor)

    def copy_selection(self, m: Affine) -> list:
        """Copies transformées de la sélection, chacune dans le calque de son
        original ; les originaux ne bougent pas. Annulable ; les copies
        deviennent la sélection."""
        if not self.selection:
            return []
        if self.undo_push:
            self.undo_push()
        out = []
        for it in self.selection:
            c = it.clone().transformed(m)
            L = self.doc.layer_of(it)
            if L is not None:
                L.items.append(c)
            else:
                self.doc.add(c)
            out.append(c)
        self.invalidate()
        self.select(out)
        self.documentChanged.emit()
        return out

    def commit_shape(self, path: Path, *, back_to_select: bool = True) -> Shape:
        """Ajoute une forme dessinée par un outil (annulable), la sélectionne ;
        en dessin symétrique, avec son reflet (raccordé s'il touche l'axe)."""
        if self.symmetric:
            from ..core.symmetric import mirror_join
            from .tools import SNAP_PX
            path = mirror_join(path, self.symmetry_axis(), SNAP_PX / max(self.scale, 1e-9))
        if self.cyclic >= 2:
            # symétrie cyclique : n copies tournées autour du centre de la plaque
            cx, cy = self.symmetry_center()
            path = Path([c.transformed(Affine.rotation(360.0 * k / self.cyclic, (cx, cy)))
                         for k in range(self.cyclic) for c in path.contours])
        if self.undo_push:
            self.undo_push()
        sh = Shape(path=path, tool=self.current_tool_index)
        self.doc.add(sh)
        self.select([sh])
        self.documentChanged.emit()
        if back_to_select:
            self.toolFinished.emit()
        return sh

    def commit_dim(self, dim):
        """Cote paramétrée (core.dims) : groupe annulable, sélectionné ; None pour une cote nulle (deux clics au même
        point, un arc sans longueur), pas posée."""
        from ..core import dims
        if not dims.drawable(dim):
            win = self.window()
            if hasattr(win, 'statusBar'):
                from ..i18n import tr
                win.statusBar().showMessage(tr('Cote nulle : rien n’est posé.'), 4000)
            return None
        if self.undo_push:
            self.undo_push()
        g = dims.group(dim, tool=self.current_tool_index)
        self.doc.add(g)
        self.select([g])
        self.documentChanged.emit()
        return g

    def commit_dimension(self, parts) -> None:
        """Cote = groupe de trois formes : traits, flèches pleines, valeur."""
        from ..core.document import Group
        if self.undo_push:
            self.undo_push()
        lines, heads, txt = parts
        g = Group(children=[Shape(path=lines, tool=self.current_tool_index),
                            Shape(path=heads, filled=True, tool=self.current_tool_index),
                            Shape(path=txt, filled=True, tool=self.current_tool_index)], name='Cote')
        self.doc.add(g)
        self.select([g])
        self.documentChanged.emit()

    # --- souris -------------------------------------------------------------
    #: molette (TypeEdit F5) : 'zoom' ou 'defilement' (Ctrl : zoom, Maj : défilement horizontal)
    wheel_mode = 'zoom'
    #: zoom de la molette inversé (F5) : vers soi pour rapprocher
    wheel_invert = False
    #: clic droit sans glisser, en sélection (TypeEdit F5) : 'aucun', 'zoom', 'annuler', 'poser', 'geler'
    right_click = 'aucun'

    def wheelEvent(self, ev: QWheelEvent) -> None:
        mods = ev.modifiers()
        if self.wheel_mode == 'defilement' and not mods & Qt.KeyboardModifier.ControlModifier:
            d = ev.angleDelta().y() / 120 * 40
            if mods & Qt.KeyboardModifier.ShiftModifier:
                self.ox += d
            else:
                self.oy += d
            self.overlay_update()
            return
        step = ev.angleDelta().y() / 120
        f = 1.2 ** (-step if self.wheel_invert else step)
        self.zoom_at(f, ev.position())

    #: pointeurs montrés au survol d'une poignée de la sélection (ou de son centre de rotation)
    HANDLE_CURSORS = (Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeBDiagCursor,
                      Qt.CursorShape.SizeHorCursor, Qt.CursorShape.CrossCursor, Qt.CursorShape.SizeAllCursor,
                      Qt.CursorShape.PointingHandCursor)     # le bouton de rotation

    def _hover_cursor_after_change(self) -> None:
        """La sélection a changé (Suppr, Échap, Ctrl+A, défaire…) : le pointeur qui montrait une poignée redevient
        celui de l'outil s'il n'y a plus de poignée sous lui — sans attendre que la souris bouge."""
        if getattr(self, '_drag', None) or getattr(self, 'tool', None) != 'select' or \
                getattr(self, 'tool_obj', None) is not None:
            return                                       # (aussi pendant la construction de la vue)
        if self.cursor().shape() not in self.HANDLE_CURSORS:
            return
        pos = self._hover_pos
        shape = self._handle_cursor(pos) if pos is not None else None
        if shape is not None:
            self.setCursor(shape)                        # une poignée de la nouvelle sélection : sa flèche à elle
            return
        if pos is not None and self.oblique_guides and self.oblique_at(pos) is not None:
            return                                       # sur un guide oblique : sa flèche reste
        self.unsetCursor()

    def _handle_cursor(self, pos):
        """Le pointeur d'une poignée de la sélection sous `pos` (ou de son centre de rotation), sinon None."""
        if not self.selection:
            return None
        if self.knob_at(pos):
            return Qt.CursorShape.PointingHandCursor
        h = self.handle_at(pos)
        if self.pivot_at(pos) and (h is None or self.pivot is not None):
            return Qt.CursorShape.SizeAllCursor
        if h is None:
            return None
        if self.rot_mode:
            return Qt.CursorShape.CrossCursor
        return (Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeVerCursor,
                Qt.CursorShape.SizeBDiagCursor, Qt.CursorShape.SizeHorCursor)[h % 4]

    def leaveEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        self._hover_pos = None                           # le pointeur n'est plus sur la vue
        if not self._drag:
            self._mark_pos = None
        if not self._drag and self.tool_obj is None:
            self._drop_snap_mark()                       # ni repère ni fil laissés derrière lui
        super().leaveEvent(ev)

    def _drop_snap_mark(self) -> None:
        self._snap_at = None                             # Alt (point suivant) : pas depuis une position passée
        if self._snap_hit is not None:
            self._snap_hit = None
            self.overlay_update()
            from PySide6.QtGui import QCursor
            x, y = self.to_doc(QPointF(self.mapFromGlobal(QCursor.pos())))
            self.snapMoved.emit(x, y, '')                # la barre d'état : plus de point accroché

    #: au-delà de ce nombre d'objets, la flèche de sélection ne cherche pas d'accroche au survol (le tracé, oui)
    HOVER_SNAP_MAX = 5000

    def _hover_snap_ok(self) -> bool:
        """Accroche cherchée au survol avec la flèche : pas sur un très gros dessin (chaque mouvement de la souris
        parcourrait tout). Le compte est gardé tant que les calques gardent leur nombre d'objets."""
        key = (id(self.doc), tuple(len(L.items) for L in self.doc.layers))
        if getattr(self, '_hover_leaves', (None, 0))[0] != key:
            self._hover_leaves = (key, self._leaf_count())
        return self._hover_leaves[1] <= self.HOVER_SNAP_MAX

    def mousePressEvent(self, ev: QMouseEvent) -> None:
        pos = ev.position()
        self._last_mouse = self._mark_pos = pos
        self._mouse_pressure(ev)
        if ev.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            if self.tool_obj is None:
                self._snap_hit = None                    # la vue défile : le repère ne la suit pas
            self._drag = {'kind': 'pan', 'start': pos, 'ox': self.ox, 'oy': self.oy}
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        self._tell_overlays(pos)                         # aperçus d'un autre module : le clic leur est dit
        if self.tool_obj is not None:
            dp = self.snap_doc(pos, self._tool_exclude())
            dp = self._point_modifier(dp)
            if dp is None:                       # saisie de point en cours (milieu, depuis…)
                self.overlay_update()
                return
            self.snap.anchor = dp                # repérage polaire : depuis le dernier point cliqué
            self.tool_obj.press(pos, dp, ev)
            self.overlay_update()            # un document modifié a déjà forcé le recalcul
            return
        if self.tool != 'select':
            x, y = self.snap_doc(pos)
            self.snap.anchor = (x, y)
            self._drag = {'kind': 'draw', 'tool': self.tool, 'a': (x, y), 'b': (x, y),
                          'mods': ev.modifiers()}
            return
        ni = self.note_at(pos)
        if ni is not None:
            if self.undo_push:
                self.undo_push()                 # déplacer une note s'annule
            n = self.notes()[ni]
            self._drag = {'kind': 'note', 'index': ni, 'start': pos, 'xy': (float(n['x']), float(n['y']))}
            return
        ctrl = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if ev.modifiers() & Qt.KeyboardModifier.AltModifier and not ctrl and self.handle_at(pos) is None \
                and not self.knob_at(pos):               # Alt sur le bouton de rotation : une copie tournée
            it, k, n = self.cycle_pick(pos)              # Alt+clic : objets superposés tour à tour
            if it is not None:
                self._say_cycled(k, n)
                return
        if self.knob_at(pos) and not (self.pivot is not None and self.pivot_at(pos)):   # un centre posé là : lui
            self._drag = {'kind': 'rotate', 'start': pos, 'now': pos, 'bb': self.selection_bbox(), 'handle': None,
                          'p0': self.to_doc(pos), 'm': None, 'knob': True}
            return
        h = self.handle_at(pos)
        if self.pivot_at(pos) and (h is None or self.pivot is not None):
            if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.pivot = None                        # Maj+clic : le centre revient au milieu de la sélection
                self.update()
            else:
                self._drag = {'kind': 'pivot', 'start': pos, 'now': pos}
            return
        gi = self.guide_at(pos) if h is None else None
        if gi is not None and self.pick(pos) is None:
            if self.undo_push:
                self.undo_push()                 # déplacer ou supprimer un guide s'annule
            self._drag = {'kind': 'guide', 'index': gi, 'start': pos}
            return
        oi = self.oblique_at(pos) if h is None and gi is None else None
        if oi is not None and self.pick(pos) is None:
            self._push_obliques()                # ligne de construction : glissée parallèlement, ou supprimée
            self._drag = {'kind': 'oblique', 'index': oi, 'start': pos}
            return
        if h is not None:
            bb = self.selection_bbox()
            kind = 'rotate' if self.rot_mode else 'scale'
            self._drag = {'kind': kind, 'start': pos, 'now': pos, 'bb': bb, 'handle': h,
                          'p0': self.to_doc(pos), 'm': None}
            return
        hit = self.pick(pos)
        op = getattr(self, 'select_op', 'standard')
        if hit is not None and op in ('ajout', 'retrait', 'garder'):
            self.apply_pick([hit])                       # opérateur : le clic choisit, sans déplacer
            return
        if hit is not None:
            if ctrl and op == 'standard':
                self.select([hit], add=True)
                return
            was = any(s is hit for s in self.selection)
            if not was:
                self.select([hit])
            # point saisi : accroché sur l'objet lui-même (on déplace « par » un nœud)
            import time
            self._drag = {'kind': 'move', 'start': pos, 'delta': (0.0, 0.0), 'grab': self.snap_doc(pos),
                          'was_selected': was, 't0': time.monotonic(), 'armed': self.move_delay_ms <= 0}
            if self.move_delay_ms > 0:
                from PySide6.QtCore import QTimer
                drag = self._drag
                QTimer.singleShot(int(self.move_delay_ms), lambda: self._arm_move(drag))
        else:
            if not ctrl and op in ('standard', 'zone'):
                self.select([])
            self._drag = {'kind': 'band', 'start': pos, 'now': pos, 'add': ctrl, 'start_doc': self.to_doc(pos),
                          'boxes': bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)}

    def mouseMoveEvent(self, ev: QMouseEvent) -> None:
        pos = self._mark_pos = ev.position()
        if not ev.buttons() & Qt.MouseButton.LeftButton:
            self.drop_band()                             # bouton relâché hors de l'application : plus de geste
        self._mouse_pressure(ev)
        x, y = self.to_doc(pos)
        self.cursorMoved.emit(x, y)
        d = self._drag
        if not d:
            self._hover_pos = pos
            if self.tool == 'select' and self.tool_obj is None and not self.selection and \
                    self.cursor().shape() in self.HANDLE_CURSORS:
                self.unsetCursor()                       # plus de poignée : le pointeur de l'outil
            if self.tool == 'select' and self.tool_obj is None and (self.guides or self.oblique_guides) and \
                    (not self.selection or self.handle_at(pos) is None):
                gi = self.guide_at(pos)
                if gi is not None:
                    self.setCursor(Qt.CursorShape.SplitVCursor if self.guides[gi][0] == 'h'
                                   else Qt.CursorShape.SplitHCursor)
                    self._drop_snap_mark()                   # sur un guide : le tirer, pas accrocher
                    return
                if self.oblique_at(pos) is not None:
                    self.setCursor(Qt.CursorShape.SizeAllCursor)
                    self._drop_snap_mark()
                    return
                if not self.selection:
                    self.unsetCursor()
            if self.tool == 'select' and self.tool_obj is None and self.selection:
                shape = self._handle_cursor(pos)
                if shape is None:
                    self.unsetCursor()
                else:
                    self.setCursor(shape)
            if self.tool_obj is not None:
                self.tool_obj.move(pos, self.snap_doc(pos, self._tool_exclude()), ev)
                self.overlay_update()
            elif self.snap.enabled:
                had = self._snap_hit
                if self.tool == 'select' and (self._handle_cursor(pos) is not None or not self._hover_snap_ok()):
                    self._drop_snap_mark()               # poignée : un glisser met à l'échelle ; gros dessin : rien au survol
                else:
                    self.snap_doc(pos)                   # aussi avec la flèche : le point qu'un glisser prendrait
                if self.tool != 'select' or had is not None or self._snap_hit is not None:
                    self.overlay_update()
            return
        if d['kind'] == 'pan':
            self.ox = d['ox'] + pos.x() - d['start'].x()
            self.oy = d['oy'] + pos.y() - d['start'].y()
        elif d['kind'] == 'guide':
            gx, gy = self.snap_doc(pos, skip_guide=d['index'])
            g = self.guides[d['index']]
            g[1] = gy if g[0] == 'h' else gx
        elif d['kind'] == 'oblique':
            g = self.oblique_guides[d['index']]
            g[0], g[1] = self.snap_doc(pos, skip_oblique=d['index'])
        elif d['kind'] == 'band':
            self._band_follow_view(d)
            d['now'] = pos
        elif d['kind'] == 'note':
            n = self.notes()[d['index']]
            n['x'] = d['xy'][0] + (pos.x() - d['start'].x()) / self.scale
            n['y'] = d['xy'][1] - (pos.y() - d['start'].y()) / self.scale
        elif d['kind'] == 'move':
            if not d.get('armed', True):
                import time
                if (time.monotonic() - d['t0']) * 1000 < self.move_delay_ms:
                    return                           # pas encore tenu assez longtemps : rien ne bouge
                self._arm_move(d)
            if self.selection and self.drag_out_ok is not None and self.drag_out_ok(ev.globalPosition().toPoint()):
                self.drag_selection_out(d)               # arrivée sur une Bibliothèque (même par-dessus la vue)
                return
            if self.snap.enabled:
                tx, ty = self.snap_doc(pos, exclude=self.selection)
                gx, gy = d['grab']
                dx, dy = tx - gx, ty - gy
            else:
                dx = (pos.x() - d['start'].x()) / self.scale
                dy = -(pos.y() - d['start'].y()) / self.scale
            if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
                if abs(dx) > abs(dy):
                    dy = 0.0
                else:
                    dx = 0.0
            d['delta'] = (dx, dy)
        elif d['kind'] == 'draw':
            d['b'] = self.snap_doc(pos)
            d['mods'] = ev.modifiers()
        elif d['kind'] == 'scale':
            mods = ev.modifiers()
            pt = self.snap_doc(pos, exclude=self.selection)
            ctrl, alt = bool(mods & Qt.KeyboardModifier.ControlModifier), bool(mods & Qt.KeyboardModifier.AltModifier)
            d['m'] = self.scale_matrix(d['bb'], d['handle'], pt, free=ctrl and alt, whole=ctrl and not alt,
                                       centered=self._tab_held or (ctrl and not alt), anchor=self.pivot)
            d['now'] = pos
        elif d['kind'] == 'rotate' and d.get('knob') and d.get('m') is None and \
                (pos - d['start']).manhattanLength() <= 3:
            d['now'] = pos                               # le bouton : un clic qui tremble ne tourne rien
        elif d['kind'] == 'rotate':
            step = 15.0 if ev.modifiers() & Qt.KeyboardModifier.ControlModifier else 0.0
            d['m'], d['angle'] = self.rotation_matrix(d['bb'], d['p0'], self.to_doc(pos), step=step, center=self.pivot)
            d['now'] = pos
        elif d['kind'] == 'pivot':
            self.pivot = self.snap_doc(pos)              # accroché aux points avec F3, ceux de la sélection compris
            d['now'] = pos
        self.overlay_update()

    def mouseReleaseEvent(self, ev: QMouseEvent) -> None:
        d = self._drag
        self._drag = None
        self._snap_hit = None
        if d and d['kind'] == 'pan':
            self.setCursor(self.tool_obj.cursor if self.tool_obj is not None else Qt.CursorShape.ArrowCursor)
            self.update()                    # scène recalculée à la nouvelle position
            moved = (ev.position() - d['start']).manhattanLength() > 3
            if ev.button() == Qt.MouseButton.RightButton and not moved and self.tool != 'select':
                self.toolExitRequested.emit()  # clic droit dans un mode (cote, tracé…) : retour à la sélection
            elif ev.button() == Qt.MouseButton.RightButton and not moved and self.right_click != 'aucun':
                if self.right_click == 'zoom':
                    self.zoom_at(1.5, ev.position())
                else:
                    self.rightClicked.emit(self.right_click)
            return
        if d and d['kind'] == 'note':
            self.documentChanged.emit()
            self.update()
            return
        if self.tool_obj is not None:
            self.tool_obj.release(ev.position(), self.snap_doc(ev.position(), self._tool_exclude()), ev)
            self.update()
            return
        if not d and self.tool != 'select':              # glisser pris par F2 (take_draft) : le pointeur de l'outil
            return                                       # reste
        self.unsetCursor()
        if not d:
            return
        if d['kind'] in ('guide', 'oblique'):
            pos = ev.position()
            if not self.rect().contains(pos.toPoint()):
                if d['kind'] == 'guide':
                    self.remove_guide(d['index'], record=False)     # ramené sur une règle : supprimé
                else:
                    self.remove_oblique(d['index'], record=False)
            elif (pos - d['start']).manhattanLength() > 1:
                self.documentChanged.emit()
            self.update()
            return
        if d['kind'] == 'band':
            self._band_follow_view(d)
            r = QRectF(d['start'], d['now']).normalized()
            if r.width() < 3 and r.height() < 3:
                self.pick_frozen(d['start'], d.get('add', False))
                self.update()
                return
            self.select_band(d)
        elif d['kind'] == 'move':
            dx, dy = d['delta']
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    self.copy_selection(Affine.translation(dx, dy))     # Maj au relâchement : copie
                else:
                    self.transform_selection(Affine.translation(dx, dy))
            elif d.get('was_selected'):
                self.picked.emit()
                self.toggle_rot_mode()                   # second clic sur la sélection : redimensionner / tourner
        elif d['kind'] in ('scale', 'rotate'):
            if d.get('m') is not None and not d['m'].is_identity:
                keep, pivot = self.rot_mode, self.pivot
                mods = ev.modifiers()
                free = d['kind'] == 'scale' and mods & Qt.KeyboardModifier.ControlModifier    # Ctrl+Alt : sans proportions
                if mods & Qt.KeyboardModifier.ShiftModifier or (mods & Qt.KeyboardModifier.AltModifier and not free):
                    self.copy_selection(d['m'])          # Maj ou Alt : l'original reste
                else:
                    self.transform_selection(d['m'])
                self.rot_mode, self.pivot = keep, pivot
            elif ev.modifiers() & Qt.KeyboardModifier.AltModifier and \
                    (ev.position() - d['start']).manhattanLength() <= 3:     # Alt+clic sans geste sur une poignée
                it, k, n = self.cycle_pick(d['start'])
                if it is not None:
                    self._say_cycled(k, n)
            elif d.get('knob') and (ev.position() - d['start']).manhattanLength() <= 3:
                self.toggle_rot_mode()                   # un clic sur le bouton de rotation : les poignées basculent
        elif d['kind'] == 'draw':
            spec = self._draft_spec(d)
            path = self._draft_path(d) if spec is None else spec.build()
            if spec is not None:
                self.commit_form(spec)               # rectangle, cercle, ellipse : paramètres gardés
            elif path:
                self.commit_shape(path)              # symétries, annulation, sélection
            else:
                self.toolFinished.emit()
        self.update()

    def take_gesture(self) -> dict | None:
        """Le déplacement, la rotation ou l'échelle en cours à la souris, qu'on interrompt pour le finir en chiffres."""
        d = self._drag
        if d is None or d.get('kind') not in ('move', 'rotate', 'scale', 'pivot') or not d.get('armed', True):
            return None
        self._drag = None
        self.update()
        return d

    def take_draft(self):
        """Le tracé d'une forme en cours à la souris (rectangle, ellipse, cercle ; polygone, étoile, spirale), qu'on
        interrompt pour le finir en chiffres (F2) : rend la forme commencée — sa position et sa taille à cet instant
        (Ctrl, Maj comme le tracé), le reste aux réglages retenus de l'outil ; sans taille encore : la forme retenue,
        au point du clic. None : aucun tracé de forme en cours. Le glisser est abandonné (aperçu effacé, relâcher le
        bouton ne pose plus rien)."""
        d, take = self._drag, getattr(self.tool_obj, 'take_draft', None)
        self.draft_anchor = None                         # rectangle, ellipse : le coin cliqué et le sens du glisser
        if d is not None and d.get('kind') == 'draw' and d['tool'] in ('rect', 'ellipse', 'circle'):
            self._drag = None
            kind, at, spec = d['tool'], d['a'], self._draft_spec(d)
            mods = d.get('mods') or Qt.KeyboardModifier.NoModifier
            if kind != 'circle' and spec is not None and not (mods & Qt.KeyboardModifier.ShiftModifier):
                (ax, ay), (bx, by) = d['a'], d['b']      # (Maj : tracé depuis le centre, qui reste le centre)
                self.draft_anchor = (ax, ay, 1.0 if bx >= ax else -1.0, 1.0 if by >= ay else -1.0)
        elif take is not None:
            got = take()                                 # polygone, étoile, spirale : l'outil rend son glisser
            if got is None:
                return None
            kind, at, spec = got
        else:
            return None
        keep = self.form_default(kind)
        if spec is None:                                 # pas encore de taille : la forme retenue, au point du clic
            spec = keep
            spec.cx, spec.cy = at
        else:
            for name in ('width', 'height'):             # un côté sans longueur : celui retenu
                if getattr(spec, name, 1.0) < 1e-6:
                    setattr(spec, name, getattr(keep, name))
        self._snap_hit = None
        self.update()
        return spec

    # --- points par coordonnées --------------------------------------------------------
    class _Click:
        """Clic simulé (bouton gauche, sans modificateur) pour un point saisi."""

        def __init__(self, pos):
            self._pos = pos

        def position(self):
            return self._pos

        @staticmethod
        def modifiers():
            return Qt.KeyboardModifier.NoModifier

        @staticmethod
        def button():
            return Qt.MouseButton.LeftButton

        @staticmethod
        def buttons():
            return Qt.MouseButton.LeftButton

    def click_at(self, x: float, y: float) -> bool:
        """Un clic de l'outil de dessin courant au point exact (x, y) du
        dessin, sans accrochage ; False si l'outil n'en prend pas."""
        if self.tool_obj is None:
            return False
        sp = self.to_screen(x, y)
        ev = self._Click(sp)
        tool = self.tool_obj
        tool.press(sp, (x, y), ev)
        if self.tool_obj is tool:                    # l'outil a pu finir (forme posée) au clic
            tool.release(sp, (x, y), ev)
        self.overlay_update()
        return True

    def draw_between(self, a, b):
        """Rectangle, ellipse ou trait de `a` à `b` (outil courant)."""
        d = {'tool': self.tool, 'a': tuple(a), 'b': tuple(b), 'mods': None}
        spec = self._draft_spec(d)
        if spec is not None:
            return self.commit_form(spec)
        path = self._draft_path(d)
        return self.commit_shape(path) if path else None

    def form_default(self, kind: str):
        """Forme par défaut de ce type (réglages de l'outil)."""
        from ..core import forms
        if self.form_defaults_fn is not None:
            try:
                return self.form_defaults_fn(kind)
            except Exception:                         # noqa: BLE001 — réglage illisible
                pass
        return forms.TYPES[kind]()

    def _draft_spec(self, d):
        """Rectangle, cercle ou ellipse tracé, en forme paramétrée ; None sinon."""
        if d['tool'] not in ('rect', 'ellipse', 'circle'):
            return None
        path = self._draft_path(d)
        if path is None:
            return None
        if d['tool'] == 'circle':                        # le centre au premier point, le rayon jusqu'au second
            spec = self.form_default('circle')
            spec.cx, spec.cy = d['a']
            spec.diameter = 2 * math.hypot(d['b'][0] - d['a'][0], d['b'][1] - d['a'][1])
            return spec
        x0, y0, x1, y1 = path.bbox()
        spec = self.form_default(d['tool'])
        spec.cx, spec.cy, spec.width, spec.height = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
        spec.angle = 0.0
        return spec

    def commit_form(self, spec, *, back_to_select: bool = True):
        """Ajoute une forme paramétrée (annulable), la sélectionne ; en
        dessin symétrique ou cyclique, une courbe ordinaire."""
        from ..core import forms
        if self.symmetric or self.cyclic >= 2:
            return self.commit_shape(spec.build(), back_to_select=back_to_select)
        if self.undo_push:
            self.undo_push()
        sh = forms.make(spec, tool=self.current_tool_index)
        self.doc.add(sh)
        self.select([sh])
        self.documentChanged.emit()
        if back_to_select:
            self.toolFinished.emit()
        return sh

    def _draft_path(self, d) -> Path | None:
        (ax, ay), (bx, by) = d['a'], d['b']
        mods = d.get('mods') or Qt.KeyboardModifier.NoModifier
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        from_center = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        w, h = bx - ax, by - ay
        if abs(w) < 1e-6 and abs(h) < 1e-6:
            return None
        t = d['tool']
        if t == 'circle':                           # cercle : du centre au rayon
            return Path([geom.circle((ax, ay), math.hypot(w, h))])
        if t in ('rect', 'ellipse'):
            if ctrl and not from_center:           # carré / cercle
                s = max(abs(w), abs(h))
                w, h = math.copysign(s, w or 1), math.copysign(s, h or 1)
            if from_center:
                x0, y0, W, H = ax - w, ay - h, 2 * w, 2 * h
            else:
                x0, y0, W, H = ax, ay, w, h
            x0, W = (x0 + W, -W) if W < 0 else (x0, W)
            y0, H = (y0 + H, -H) if H < 0 else (y0, H)
            if t == 'rect':
                return Path([geom.rect(x0, y0, W, H)])
            return Path([geom.ellipse((x0 + W / 2, y0 + H / 2), W / 2, H / 2)])
        if t == 'line':
            if ctrl:                                # 0 / 45 / 90°
                ang = round(math.atan2(h, w) / (math.pi / 4)) * (math.pi / 4)
                L = math.hypot(w, h)
                bx, by = ax + L * math.cos(ang), ay + L * math.sin(ang)
            return Path([geom.polyline([(ax, ay), (bx, by)])])
        return None

    def mouseDoubleClickEvent(self, ev: QMouseEvent) -> None:
        pos = ev.position()
        self.last_double = QPointF(pos)                  # le point du double clic (un texte repris : son mot)
        if ev.button() == Qt.MouseButton.MiddleButton:  # double-clic sur la molette : tout voir (TypeEdit)
            self.fit()
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if self.tool_obj is not None:
            self.tool_obj.double(pos, self.snap_doc(pos, self._tool_exclude()), ev)
            self.update()
            return
        ni = self.note_at(pos)
        if ni is not None:
            self.noteDoubleClicked.emit(ni)
            return
        hit = self.pick(pos)
        if hit is not None:
            self.itemDoubleClicked.emit(hit)
            return
        gi = self.guide_at(pos)
        if gi is not None:
            self.guideDoubleClicked.emit(gi)
            return
        oi = self.oblique_at(pos)
        if oi is not None:
            self.obliqueDoubleClicked.emit(oi)

    # --- glisser-déposer -----------------------------------------------------
    def drag_selection_out(self, d, exec_drag: bool = True):
        """Le déplacement en cours sort de la vue : il s'arrête (rien n'a bougé) et la sélection part en
        glisser-déposer — lâchée sur la Bibliothèque : ajoutée ; de nouveau dans la vue : déplacée là ; ailleurs :
        rien. Rend le QDrag."""
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDrag
        self._drag = None
        self._snap_hit = None                            # le repère d'accrochage du déplacement arrêté
        self.unsetCursor()
        self._out_grab = d.get('grab') or self.to_doc(d['start'])
        mime = QMimeData()
        mime.setData(SELECTION_MIME, selection_token())
        drag = QDrag(self)
        drag.setMimeData(mime)
        self.overlay_update()
        if exec_drag:
            try:
                drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.CopyAction)
            finally:
                self._out_grab = None
        return drag

    def _accept_selection(self, ev) -> bool:
        """La sélection sortie de cette vue y revient : déplacée (Maj : copiée) — le curseur le dit."""
        if not (own_selection_drag(ev) and self._out_grab is not None):
            return False
        shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ev.setDropAction(Qt.DropAction.CopyAction if shift else Qt.DropAction.MoveAction)
        ev.accept()
        return True

    def dragEnterEvent(self, ev) -> None:
        from .mail_drop import wanted                    # aussi un message glissé sans fichier (09/12)
        if not self._accept_selection(ev) and (ev.mimeData().hasUrls() or wanted(ev.mimeData())):
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev) -> None:
        from .mail_drop import wanted                    # aussi un message glissé sans fichier (09/12)
        if not self._accept_selection(ev) and (ev.mimeData().hasUrls() or wanted(ev.mimeData())):
            ev.acceptProposedAction()

    def dropEvent(self, ev) -> None:
        if ev.mimeData().hasFormat(SELECTION_MIME):
            if not own_selection_drag(ev):               # d'une autre instance : rien
                return
            grab, self._out_grab = self._out_grab, None
            if grab is not None and self.selection:      # sortie puis revenue : déplacée là (Maj : copie, Ctrl : axe)
                tx, ty = self.snap_doc(ev.position(), exclude=self.selection) if self.snap.enabled else \
                    self.to_doc(ev.position())
                self._snap_hit = None
                dx, dy = tx - grab[0], ty - grab[1]
                mods = ev.modifiers()
                if mods & Qt.KeyboardModifier.ControlModifier:
                    if abs(dx) > abs(dy):
                        dy = 0.0
                    else:
                        dx = 0.0
                if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                    if mods & Qt.KeyboardModifier.ShiftModifier:
                        self.copy_selection(Affine.translation(dx, dy))
                    else:
                        self.transform_selection(Affine.translation(dx, dy))
                ev.setDropAction(Qt.DropAction.CopyAction if mods & Qt.KeyboardModifier.ShiftModifier
                                 else Qt.DropAction.MoveAction)
                ev.accept()
                self.update()
            return
        from .mail_drop import read_drop
        got = read_drop(ev.mimeData())                   # un message glissé d'Outlook ou de Thunderbird sans fichier
        if got is not None:                              # (octets déjà copiés) : lu après le dépôt, pour que la
            ev.setDropAction(Qt.DropAction.CopyAction)   # messagerie qui glisse ne reste pas figée pendant la
            ev.accept()                                  # relecture ; toujours une copie (Maj : jamais déplacé)
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, lambda g=got: self.mailDropped.emit(g))
            return
        x, y = self.to_doc(ev.position())
        files = [url.toLocalFile() for url in ev.mimeData().urls() if url.isLocalFile()]
        if len(files) > 1:                               # les fiches de Mac du lot laissées de côté (16/12)
            self.filesDropped.emit(files, x, y)
        elif files:
            self.fileDropped.emit(files[0], x, y)
        ev.acceptProposedAction()

    # --- clavier ------------------------------------------------------------
    def event(self, ev) -> bool:
        if self._band_key(ev):
            return True
        if ev.type() == QEvent.Type.ShortcutOverride and self.tool_obj is not None \
                and self.tool_obj.wants_key(ev):
            ev.accept()
            return True
        # Échap avec la flèche : pour `keyPressEvent` (marqueurs, geste en cours, sélection vidée) — depuis Qt 6.11,
        # la commande « Sélection » (même touche) la prenait
        if ev.type() == QEvent.Type.ShortcutOverride and ev.key() == Qt.Key.Key_Escape and self.tool == 'select':
            ev.accept()
            return True
        # Tab change le focus avant keyPressEvent : un outil qui le veut (type
        # de cote) le reçoit ici
        if ev.type() == QEvent.Type.KeyPress and ev.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) \
                and self.tool_obj is not None and self.tool_obj.wants_key(ev):
            if self.tool_obj.key(ev):
                self.update()
            return True
        # Tab avec une sélection : elle reste ici pour l'échelle depuis le centre, sans passer au champ suivant
        if ev.type() == QEvent.Type.KeyPress and ev.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) \
                and self.tool_obj is None and self.selection:
            self._tab_held = True
            return True
        if (ev.type() == QEvent.Type.KeyRelease and ev.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
                and not ev.isAutoRepeat()) or ev.type() == QEvent.Type.FocusOut:
            self._tab_held = False
        return super().event(ev)

    # --- stylet d'une tablette graphique (round rtab) ----------------------------------------------------------------
    def tabletEvent(self, ev) -> None:                   # noqa: N802 (API Qt)
        """Le stylet (QTabletEvent : appui, déplacement, relâchement) : proposé aux écouteurs `tablet_listeners`, dans
        l'ordre, jusqu'au premier qui le prend (vrai) — accepté, Qt n'en fait pas d'événement de souris. Personne ne le
        prend (d'office, sans plugin) : ignoré, Qt le rejoue en souris, comme avant. Un écouteur en erreur est noté au
        journal des erreurs et passé."""
        taken = False
        for fn in list(self.tablet_listeners):
            try:
                taken = bool(fn(self, ev))
            except Exception:                            # noqa: BLE001 — un écouteur ne casse pas le plan de travail
                import sys
                from .. import journal
                journal.record(*sys.exc_info(), where='tablette')
                taken = False
            if taken:
                break
        ev.setAccepted(taken)

    def pressure_scale(self) -> float:
        """Le facteur des outils à pinceau (rayon de la gomme et du pinceau à aplat, force de SculptArt et de
        Liquéfier) : `pressure` borné entre 0,02 et 4 ; 1 sans stylet."""
        p = self.pressure
        if p is None:
            return 1.0
        try:
            return min(4.0, max(0.02, float(p)))
        except (TypeError, ValueError):
            return 1.0

    def _mouse_pressure(self, ev) -> None:
        """Un événement de souris qui ne vient pas d'un stylet (ni rejoué d'après lui par Qt ou le système) : plus de
        pression, les outils reprennent leurs tailles réglées."""
        if self.pressure is None:
            return
        from PySide6.QtGui import QPointingDevice
        try:
            stylus = ev.pointerType() in (QPointingDevice.PointerType.Pen, QPointingDevice.PointerType.Eraser) \
                or ev.source() != Qt.MouseEventSource.MouseEventNotSynthesized
        except AttributeError:                           # faux événement (click_at) : la souris
            stylus = False
        if not stylus:
            self.pressure = None

    def keyPressEvent(self, ev: QKeyEvent) -> None:
        if self.tool_obj is not None and self.tool_obj.key(ev):
            self.update()
            return
        k = ev.key()
        if k == Qt.Key.Key_Alt and not ev.isAutoRepeat() and self.cycle_snap():
            return
        dirs = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, 1), Qt.Key.Key_Down: (0, -1)}
        if k in dirs and ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # Ctrl+flèche : « pas de déplacement ? » — la valeur validée déplace
            # la sélection dans ce sens et devient le pas des flèches suivantes
            self.stepRequested.emit(*dirs[k])
            return
        if k in dirs and self.selection:
            mods = ev.modifiers()
            dx, dy = dirs[k]
            if mods & Qt.KeyboardModifier.ShiftModifier:
                step = 10 * self.nudge_mm
            else:
                step = self.arrow_step or self.nudge_mm
            self.transform_selection(Affine.translation(dx * step, dy * step))
            return
        if k == Qt.Key.Key_Escape:
            if self.tool == 'select' and not self._drag and not self.snap.auto_marks:
                self.forget_marks()                      # avec un outil, Échap le finit et les garde
            self._drag = None
            if self.tool_obj is not None:
                self.tool_obj.cancel()
            if self.tool != 'select':
                self.toolFinished.emit()
            else:
                self.select([])
            return
        super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev: QKeyEvent) -> None:
        """Une touche relâchée : à l'outil en cours s'il le veut (`key_release`, vrai : prise), sinon comme avant."""
        release = getattr(self.tool_obj, 'key_release', None)
        if release is not None and release(ev):
            self.update()
            return
        super().keyReleaseEvent(ev)

    def resizeEvent(self, ev) -> None:
        # première taille, ou taille rejouée par Qt (plan de travail redimensionné pendant qu'il était caché :
        # ancienne taille -1) : « Tout voir », sauf si la vue a été zoomée ou déplacée depuis le dernier cadrage
        if ev.oldSize().width() <= 0 and (self._fit_view is None or
                                          self._fit_view == (self.scale, self.ox, self.oy)):
            self.fit()
        super().resizeEvent(ev)


def _leaves(items, visible_only: bool = False):
    for it in items:
        if visible_only and not it.visible:
            continue
        if isinstance(it, Group):
            yield from _leaves(it.children, visible_only)
        else:
            yield it
