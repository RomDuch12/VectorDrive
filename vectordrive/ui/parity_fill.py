"""Remplissage (Ctrl+9) en pair-impair (demande du 19/12 : « new=coloration 0-1 pair-impair (si 1 contour groupé et
inclus dans un autre, sa surface intérieure ne sera pas colorée, seulement la surface grand-petit) »).

Le mode d'avant remplit chaque objet à son tour, translucide : les teintes s'ajoutent. Ici une surface est colorée ou
elle ne l'est pas : les contours fermés d'un même groupe (groupes dans le groupe compris) comptent ensemble, en
pair-impair ; les objets qui ne sont pas groupés ensemble restent pleins chacun, et leurs surfaces communes gardent la
même teinte. Tout est peint opaque dans une image à part, posée une seule fois en translucide. La règle est celle du
peintre de Qt (`OddEvenFill`) : aucune géométrie calculée.

Un petit groupe d'une seule couleur est un seul tracé (gardé d'un repeint à l'autre) ; à plusieurs couleurs, ou très
fourni, ses objets sont peints l'un sur l'autre en « ou exclusif » : la même règle au pixel, et chaque surface garde la
couleur de son contour."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF, QTransform

from ..core.document import Image
from ..core.geom import Path

#: la teinte : celle du remplissage d'avant (sur 255)
ALPHA = 90
#: éléments (points) au-delà desquels un groupe d'une seule couleur n'est plus peint en un seul tracé : le peintre de
#: Qt y passe un temps qui croît plus vite que le nombre de contours (10 800 objets : 1,1 s, contre 0,1 s un par un)
MERGE_MAX = 1500
#: écart sous lequel un contour non déclaré fermé l'est quand même (mm)
GAP = 1e-6


def _is_closed(c) -> bool:
    return bool(c.segments) and (c.closed or (len(c.segments) > 1 and c.closing_gap() <= GAP))


def plan(items, leaves_of, covers) -> tuple[dict, dict]:
    """Quand peindre les remplissages : ({id(objet) : groupes à remplir avant de le dessiner}, {le même id : images à
    peindre avant ces remplissages}) ; None : après le dernier objet. `items` : les objets de premier niveau montrés, du
    dessous au dessus ; `leaves_of(objet)` : ses objets simples ; un groupe est la liste des siens. Une image qui
    recouvre une forme de la suite (`covers(image, formes)`) la coupe : ce qui est dessous reste dessous. Celle qui n'en
    recouvre aucune se peint avant la suite, sans que rien ne change ailleurs, et les teintes restent unies."""
    fills, early = {}, {}
    at, run, seen = None, [], []                         # la suite : où la peindre, ses groupes, leurs formes
    for top in items:
        leaves = list(leaves_of(top))
        if run and at is None and leaves:                # la suite attendait l'objet d'après une image : le voici
            at = id(leaves[0])
        shapes, cut, free = [], -1, []
        for k, it in enumerate(leaves):
            if not isinstance(it, Image):
                shapes.append(it)
            elif not (seen or shapes) or covers(it, seen + shapes):
                cut, free = k, []
            else:
                free.append(it)
        if cut >= 0 and run:
            fills[at] = run
            at, run, seen = None, [], []
        if shapes:
            if not run:
                at = id(leaves[cut + 1]) if cut + 1 < len(leaves) else None
            run.append(shapes)
            seen += shapes
        if free and run:
            early.setdefault(at, []).extend(free)
    if run:
        fills[at] = run
    return fills, early


class ParityFill:
    """Le remplissage pair-impair d'un plan de travail `c` (`Canvas`), et ses tracés gardés."""

    def __init__(self, c):
        self.c = c
        self._closed: dict = {}                          # id(tracé) → (tracé, QPainterPath des contours fermés ou None)
        self._merged: dict = {}                          # id(1er tracé du groupe) → (identités, tracés, un seul tracé)

    def closed_qpath(self, entry):
        """Le tracé à remplir d'une entrée du cache du plan de travail (tracé, QPainterPath, rectangle) : ses contours
        fermés seuls ; None s'il n'y en a pas."""
        src, q, _r = entry
        e = self._closed.get(id(src))
        if e is None or e[0] is not src:
            shut = [k for k in src.contours if _is_closed(k)]
            if len(shut) == len(src.contours):
                e = (src, q)
            else:
                from .canvas import to_qpath
                e = (src, to_qpath(Path(shut)) if shut else None)
            self._closed[id(src)] = e
        return e[1]

    def _merge(self, paths: list) -> QPainterPath:
        """Les tracés d'un groupe en un seul, pair-impair ; gardé tant que ce sont les mêmes."""
        key = tuple(map(id, paths))
        e = self._merged.get(key[0])
        if e is None or e[0] != key:
            q = QPainterPath()
            q.setFillRule(Qt.FillRule.OddEvenFill)
            for one in paths:
                q.addPath(one)
            e = self._merged[key[0]] = (key, paths, q)
        return e[2]

    def covers(self, im, shapes) -> bool:
        """L'image recouvre-t-elle l'une de ces formes (trait compris) ? Son cadre tourné avec elle, contre la surface
        de la forme ; contre son rectangle seul si elle est très fournie."""
        quad = QPainterPath()
        quad.addPolygon(QPolygonF([QPointF(*q) for q in im.corners()]))
        quad.closeSubpath()
        m = 3.0 / self.c.scale                           # le trait, en surbrillance compris
        box = quad.boundingRect().adjusted(-m, -m, m, m)
        for it in shapes:
            e = self.c._entry(it)
            if e is not None and e[2].intersects(box) and (
                    e[1].elementCount() > MERGE_MAX or quad.intersects(e[1])):
                return True
        return False

    def plan(self, items, leaves_of) -> tuple[dict, dict]:
        """`plan` du repeint qui commence. Les tracés d'objets disparus ne s'accumulent pas."""
        got = plan(items, leaves_of, self.covers)
        n = sum(len(leaves) for groups in got[0].values() for leaves in groups)
        for d in (self._closed, self._merged):
            if len(d) > 3 * n + 2000:
                d.clear()
        return got

    def paint(self, p: QPainter, view, vis_doc: QRectF, groups: list, top: int = 0) -> None:
        """Remplit les `groups` (`plan`) sur la scène `p`, d'une seule teinte ; `view` : dessin → écran, `vis_doc` : la
        partie montrée du dessin ; `top` : la ligne de `p` où commence l'écran (`PageFill` : une bande de l'image)."""
        c = self.c
        dpr = c.devicePixelRatioF()
        layer = lp = None
        for leaves in groups:
            parts = []                                   # (tracé, couleur, rectangle) montrés de ce groupe
            for leaf in leaves:
                if isinstance(leaf.extra, dict) and 'solide' in leaf.extra:
                    continue                             # volume 3D : ses hachures
                e = c._entry(leaf)
                if e is None or not e[2].intersects(vis_doc):
                    continue                             # hors de la vue : il ne change la parité d'aucun pixel montré
                q = self.closed_qpath(e)
                if q is not None:
                    parts.append((q, c._color(leaf) if c.tool_colors else c._black_ink(), e[2]))
            if not parts:
                continue
            if lp is None:
                layer = QImage(max(1, int(c.width() * dpr)), max(1, int(c.height() * dpr)),
                               QImage.Format.Format_ARGB32_Premultiplied)
                layer.setDevicePixelRatio(dpr)
                layer.fill(0)
                lp = QPainter(layer)
                lp.setRenderHint(QPainter.RenderHint.Antialiasing)
                lp.setPen(Qt.PenStyle.NoPen)
                lp.setTransform(view)
            if len(parts) > 1 and (len({str(col) for _q, col, _r in parts}) > 1
                                   or sum(q.elementCount() for q, _col, _r in parts) > MERGE_MAX):
                self._paint_xor(lp, view, parts, dpr)
                continue
            lp.setBrush(QColor(parts[0][1]))
            lp.drawPath(parts[0][0] if len(parts) == 1 else self._merge([q for q, _col, _r in parts]))
        if lp is None:
            return
        lp.end()
        p.save()
        p.resetTransform()
        p.setOpacity(ALPHA / 255)
        p.drawImage(0, top, layer)
        p.restore()

    def _paint_xor(self, lp: QPainter, view, parts: list, dpr: float) -> None:
        """Un groupe à plusieurs couleurs, ou très fourni : ses tracés en « ou exclusif », dans une image à part."""
        box = QRectF()
        for _q, _col, r in parts:
            box = box.united(r)
        at = view.mapRect(box).adjusted(-2, -2, 2, 2).intersected(QRectF(self.c.rect())).toAlignedRect()
        if at.isEmpty():
            return
        img = QImage(max(1, round(at.width() * dpr)), max(1, round(at.height() * dpr)),
                     QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(0)
        g = QPainter(img)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setPen(Qt.PenStyle.NoPen)
        g.setCompositionMode(QPainter.CompositionMode.CompositionMode_Xor)
        g.translate(-at.x(), -at.y())
        g.setTransform(view, True)
        for q, col, _r in sorted(parts, key=lambda e: -e[2].width() * e[2].height()):    # du plus grand au plus petit :
            g.setBrush(QColor(col))                      # un plein dans un trou prend la couleur de son contour
            g.drawPath(q)
        g.end()
        lp.save()
        lp.resetTransform()
        lp.drawImage(at.topLeft(), img)
        lp.restore()


class PageFill:
    """La même coloration dans une image écrite (`io.raster.render`, demande du 22/12) : ce que `ParityFill` lit d'un
    plan de travail, pour une page `w` × `h` px à `scale` px par mm ; peinte par bandes, la mémoire reste petite."""
    BAND = 2048

    def __init__(self, doc, w: int, h: int, scale: float, view, tool_colors: bool = True):
        self.doc, self.w, self.h, self.scale, self.view = doc, w, h, scale, view
        self.tool_colors = tool_colors
        self._cache: dict = {}
        self._high = h
        self.fill = ParityFill(self)

    def _entry(self, it):
        from .canvas import _cull_rect, item_path, to_qpath
        src = item_path(it)
        if not src:
            return None
        e = self._cache.get(id(src))
        if e is None or e[0] is not src:
            q = to_qpath(src)
            e = self._cache[id(src)] = (src, q, _cull_rect(q))
        return e

    def _color(self, leaf):
        return self.doc.item_color(leaf)

    def _black_ink(self) -> str:
        return '#000000'

    def width(self) -> int:
        return self.w

    def height(self) -> int:
        return self._high

    def rect(self) -> QRectF:
        return QRectF(0, 0, self.w, self._high)

    def devicePixelRatioF(self) -> float:                # noqa: N802 (comme un widget)
        return 1.0

    def plan(self, leaves_of, under=()) -> tuple[dict, dict]:
        """`ParityFill.plan` des calques visibles ; `under` : {id : image} de celles peintes sous les contours."""
        return self.fill.plan((it for L in self.doc.layers if L.visible for it in L.items),
                              lambda top: [it for it in leaves_of([top]) if id(it) not in under])

    def paint(self, p: QPainter, groups: list) -> None:
        for y in range(0, self.h, self.BAND):
            self._high = min(self.BAND, self.h - y)
            v = QTransform(self.view) * QTransform.fromTranslate(0, -y)
            self.fill.paint(p, v, v.inverted()[0].mapRect(self.rect()), groups, top=y)
