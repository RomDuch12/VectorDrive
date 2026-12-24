"""Round « rscene » (23/12) : gestes sur un gros dessin. Le plan de travail peint par suites d'objets de même aspect,
les objets près du pointeur triés une fois, les pas de Défaire copiés par le moteur natif. Rien n'est gardé d'un
repeint à l'autre : l'image est celle d'avant, pixel pour pixel, après chaque modification ; avec le moteur natif et
sans lui."""
import math
import os
import random
import tempfile
import unittest
import uuid
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
from PySide6.QtCore import QBuffer, QByteArray, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import brut, geom, linked, scene_native as SN  # noqa: E402
from vectordrive.core import document as D  # noqa: E402
from vectordrive.core.document import Document, Group, Image, Layer, Plate, Shape, Text  # noqa: E402
from vectordrive.core.geom import Affine, Path  # noqa: E402
from vectordrive.core.snap import FLAT_TOL, KINDS, Snap, refine_crossing  # noqa: E402,F401
from vectordrive.ui import canvas as CV  # noqa: E402
from vectordrive.ui.canvas import _leaves, canvas_background, canvas_colors, to_qpath  # noqa: E402

app = QApplication.instance() or QApplication([])
KIT = SN.KIT
natif = unittest.skipIf(KIT is None, 'moteur natif sans ces fonctions : repli Python')
SEEDS = int(os.environ.get('RSCENE_TIRAGES', '6'))


def old_scene(self, p) -> None:
    """`Canvas._paint_scene` d'avant : un réglage du peintre par objet."""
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
    for L in self.doc.layers:
        if not self.layer_shown(L):
            continue
        for leaf in _leaves(L.items, visible_only=True):
            if fills and id(leaf) in fills:
                for im in early.get(id(leaf), ()):   # au-dessus, mais ne recouvrant rien : avant les teintes
                    self._paint_image(p, im, id(im) in sel_ids)
                    under[id(im)] = im               # (déjà peinte)
                self._parity.paint(p, v, vis_doc, fills.pop(id(leaf)))
            if isinstance(leaf, Image):
                if id(leaf) not in under:
                    self._paint_image(p, leaf, id(leaf) in sel_ids)
                continue
            e = self._entry(leaf)
            if e is None:
                continue
            q, r = e[1], e[2]
            if not r.intersects(vis_doc):
                continue
            if wire is not None:                     # comparer à l'image : le trait seul, ni remplissage ni sens
                self._paint_wire(p, e, wire, id(leaf) in sel_ids)
                continue
            color = QColor(self._color(leaf) if self.tool_colors else self._black_ink())
            if self.engrave_preview:
                w = self.doc.tool_width(leaf.tool)
                if w > 0:
                    wide = QColor(color)
                    wide.setAlpha(120)
                    wp = QPen(wide, w)
                    wp.setCapStyle(Qt.PenCapStyle.RoundCap)
                    wp.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    p.setPen(wp)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(q)
            pen = QPen(color, 0)
            pen.setCosmetic(True)
            if id(leaf) in sel_ids:
                big = hi_px and e[0].segment_count() > self.HIGHLIGHT_PATH_SEGMENTS
                pen = QPen(QColor(cc['selection']), 0 if big else hi_px)
                pen.setCosmetic(True)
            p.setPen(pen)
            if isinstance(leaf.extra, dict) and 'solide' in leaf.extra:
                c2 = QColor(color)                     # volume 3D : silhouette hachurée (même en Remplissage)
                c2.setAlpha(110)
                p.setBrush(QBrush(c2, Qt.BrushStyle.BDiagPattern))
            elif not pair and (self.show_fill or getattr(leaf, 'filled', False)):     # (pair-impair : déjà fait)
                c2 = QColor(color)                   # Ctrl+9 : rempli de la couleur de l'outil
                c2.setAlpha(90)                      # translucide : les formes dedans restent visibles
                p.setBrush(c2)
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
            if self.show_direction and id(leaf) not in sel_ids:
                if p.brush().style() != Qt.BrushStyle.NoBrush:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawPath(q)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                for key, oq in self._oriented(e[0]):     # Ctrl+7 : vert horaire, bleu anti-horaire, noir ouvert
                    op_ = QPen(QColor(ocolors[key]), 0)
                    op_.setCosmetic(True)
                    p.setPen(op_)
                    p.drawPath(oq)
            else:
                p.drawPath(q)
            if 'trou' in leaf.extra:
                # trou de perçage : croix au centre, comme dans TypeEdit
                c, h = r.center(), 0.7 * r.width()
                p.drawLine(QPointF(c.x() - h, c.y()), QPointF(c.x() + h, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - h), QPointF(c.x(), c.y() + h))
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


def _polyline_crossings(P: np.ndarray, Q: np.ndarray) -> list[tuple[float, float]]:
    """Points de croisement de deux polylignes (tous les couples de
    morceaux, en numpy)."""
    if len(P) < 2 or len(Q) < 2:
        return []
    a, b = P[:-1], P[1:]
    c, d = Q[:-1], Q[1:]
    # élimination rapide par boîtes
    ax0, ax1 = np.minimum(a[:, 0], b[:, 0]), np.maximum(a[:, 0], b[:, 0])
    ay0, ay1 = np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1])
    cx0, cx1 = np.minimum(c[:, 0], d[:, 0]), np.maximum(c[:, 0], d[:, 0])
    cy0, cy1 = np.minimum(c[:, 1], d[:, 1]), np.maximum(c[:, 1], d[:, 1])
    m = ((ax0[:, None] <= cx1[None]) & (cx0[None] <= ax1[:, None])
         & (ay0[:, None] <= cy1[None]) & (cy0[None] <= ay1[:, None]))
    I, J = np.nonzero(m)
    if not len(I):
        return []
    r = b[I] - a[I]
    s = d[J] - c[J]
    den = r[:, 0] * s[:, 1] - r[:, 1] * s[:, 0]
    ok = np.abs(den) > 1e-18
    w = c[J] - a[I]
    with np.errstate(divide='ignore', invalid='ignore'):
        t = (w[:, 0] * s[:, 1] - w[:, 1] * s[:, 0]) / den
        u = (w[:, 0] * r[:, 1] - w[:, 1] * r[:, 0]) / den
    ok &= (t >= -1e-9) & (t <= 1 + 1e-9) & (u >= -1e-9) & (u <= 1 + 1e-9)
    pts = a[I][ok] + t[ok][:, None] * r[ok]
    return [(float(px), float(py)) for px, py in pts]


def old_intersection(self, x, y, tol, cands):
    """Intersection la plus proche du curseur entre deux segments candidats."""
    best, best_d, pair = None, tol, None
    flats: dict[int, np.ndarray] = {}

    def flat(k):                                     # aplatis seulement s'il le faut
        if k not in flats:
            flats[k] = self._flat(cands[k][-1])
        return flats[k]
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            a, b = cands[i], cands[j]
            if a[0] == b[0] and a[1] == b[1]:
                n = a[3]
                if abs(a[2] - b[2]) == 1 or (a[4] and abs(a[2] - b[2]) == n - 1):
                    continue                         # segments voisins : leur point commun est un nœud
            for px, py in _polyline_crossings(flat(i), flat(j)):
                d = math.hypot(px - x, py - y)
                if d < best_d:
                    best, best_d, pair = (px, py), d, (a[-1], b[-1])
    if best is not None:
        best = refine_crossing(pair[0], pair[1], best)
        best_d = math.hypot(best[0] - x, best[1] - y)
    return best, best_d


def png(w=24, h=16, alpha=False):
    im = QImage(w, h, QImage.Format.Format_ARGB32)
    im.fill(QColor(200, 120, 40, 0 if alpha else 255))
    for k in range(h):
        im.setPixelColor(k, k, QColor('white' if alpha else 'black'))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    im.save(buf, 'PNG')
    return bytes(data)


PNG = png(), png(alpha=True)


def one(rnd, size=60.0, images=True):
    """Un objet au hasard : forme, texte tracé ou vide, image, avec les données qui changent son aspect."""
    x, y = rnd.uniform(0, size), rnd.uniform(0, size)
    k = rnd.randrange(9 if images else 8)
    if k == 8:
        it = Image(data=rnd.choice(PNG), fmt='png', matrix=Affine(
            rnd.uniform(3, 15), rnd.uniform(-2, 2), rnd.uniform(-2, 2), -rnd.uniform(3, 15), x, y))
        if rnd.random() < 0.4:
            it.extra['image_vue'] = {'opacite': rnd.random(), 'dessus': rnd.random() < 0.5}
    else:
        c = [lambda: geom.rect(x, y, 9.0, 6.0, 1.0), lambda: geom.circle((x, y), rnd.uniform(0.5, 6)),
             lambda: geom.star((x, y), 6.0, 2.5, 5), lambda: geom.polygon((x, y), 4.0, 6),
             lambda: geom.polyline([(x, y), (x + rnd.choice((0, 12)), y + 7), (x + 3, y - 5)]),
             lambda: geom.polyline([(int(x), int(y)), (int(x) + 9, int(y))]),
             lambda: geom.rect(x, y, 5.0, 5.0, 0.0), lambda: None][k]()
        path = Path([c] if c is not None else [])
        it = Text(text='A', outline=path if rnd.random() < 0.9 else None) if rnd.random() < 0.2 else \
            Shape(path=path, filled=rnd.random() < 0.3)
    it.tool, it.visible, it.locked = rnd.randrange(5), rnd.random() < 0.9, rnd.random() < 0.05
    dress(it, rnd)
    return it


def dress(it, rnd):
    if rnd.random() < 0.35:
        it.extra.update(rnd.choice((
            {'couleur': '#12ab34'}, {'couleur': '#12AB3'}, {'couleur': 'rouge'}, {'te_color': ('#445566', it.tool)},
            {'te_color': ['#445566', it.tool + 1]}, {'te_color': ('#FFFFFF', it.tool)}, {'te_color': None},
            {'trou': 1}, {'solide': {}}, {'rien': 0}, {'couleur': None, 'te_color': ('#aa0000', it.tool)},
            {'brut': {'corners': [[1, 1], [30, 1], [30, 20], [1, 20]]}}, {'brut': 3})))


def drawing(seed, n=70, images=True):
    rnd = random.Random(seed)
    doc = Document(layers=[Layer(name=f'C{k}') for k in range(3)])
    for _ in range(n):
        it = one(rnd, images=images)
        if rnd.random() < 0.15:
            it = Group(children=[it] + [one(rnd, images=images) for _ in range(rnd.randrange(4))],
                       visible=rnd.random() < 0.9)
            if rnd.random() < 0.4:
                it = Group(children=[it, one(rnd, images=images)])
        doc.add(it, rnd.choice(doc.layers))
    if rnd.random() < 0.5:
        doc.plate = Plate(width=70, height=60)
    for t in doc.tools[:3]:
        t.width = rnd.choice((0.0, 1.5))
    return doc


def plain(n, seed=3):
    """Un dessin ordinaire de `n` formes."""
    rnd = random.Random(seed)
    doc = Document(layers=[Layer(), Layer()])
    for k in range(n):
        x, y = k % 40 * 6.0 + rnd.random(), k // 40 * 6.0
        c = geom.circle((x, y), 2.0) if k % 2 else geom.rect(x, y, 4.0, 3.0, 0.5)
        doc.add(Shape(path=Path([c]), tool=k // 50 % 3), doc.layers[k % 2])
    return doc


def picture(c, paint):
    im = QImage(c.width(), c.height(), QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(0)
    p = QPainter(im)
    paint(c, p)
    p.end()
    return im


class Painting(unittest.TestCase):
    def setUp(self):
        self.c = CV.Canvas()
        self.c.resize(420, 330)
        self.addCleanup(self.c.deleteLater)

    def same(self, what=''):
        """L'image du repeint, avec et sans moteur natif, est celle que ferait l'ancien repeint sans rien de gardé."""
        c = self.c
        got = []
        for kit in (KIT, None):
            with mock.patch.object(SN, 'KIT', kit):
                got.append(picture(c, CV.Canvas._paint_scene))
        kept = dict(c._cache)
        for d in (c._cache, c._orient, c._images, c._images_seen, c._light_images):
            d.clear()
        c._parity = None
        ref = picture(c, old_scene)
        c._cache.update(kept)
        for kit, im in zip(('natif', 'python'), got):
            self.assertTrue(im == ref, f'{what} : {kit}')
        return ref

    def test_same_pixels_in_every_mode(self):
        c = self.c
        for seed in range(SEEDS):
            rnd = random.Random(seed + 1000)
            c.set_document(drawing(seed))
            c.selection = rnd.sample([it for L in c.doc.layers for it in L.items], rnd.choice((0, 1, 12)))
            views = [(c.scale, c.ox, c.oy), (c.scale * 3.3, c.ox - 150, c.oy + 210)]
            for mode in ({}, {'show_fill': True}, {'show_fill': True, 'fill_mode': 'pair'}, {'show_direction': True},
                         {'show_direction': True, 'show_fill': True}, {'engrave_preview': True},
                         {'image_compare': True},
                         {'tool_colors': False}, {'highlight_px': 5}, {'HIGHLIGHT_MAX': 0}, {'images_under': False},
                         {'HIGHLIGHT_PATH_SEGMENTS': 3},
                         {'images_under': False, 'show_fill': True, 'fill_mode': 'pair'},
                         {'solo_layer': c.doc.layers[1].id}):
                before = {k: getattr(c, k) for k in mode}
                for k, v in mode.items():
                    setattr(c, k, v)
                for c.scale, c.ox, c.oy in views:
                    self.same(f'tirage {seed}, {mode}')
                for k, v in before.items():
                    setattr(c, k, v)
                c.__dict__.pop('HIGHLIGHT_MAX', None)
                c.__dict__.pop('HIGHLIGHT_PATH_SEGMENTS', None)

    def test_never_an_old_picture(self):
        """Tout ce qui change sur place, sans prévenir le plan de travail : le repeint suivant le montre."""
        c = self.c
        c.set_document(drawing(77, images=True))
        rnd = random.Random(9)
        last = self.same('au départ')
        changed = 0
        for step in range(60):
            tops = [it for L in c.doc.layers for it in L.items]
            it = rnd.choice(list(_leaves(tops)))
            k = step % 12
            if k == 0:
                it.tool = (it.tool + 1) % 5
            elif k == 1:
                it.visible = not it.visible
            elif k == 2:
                it.extra['couleur'] = f'#{rnd.randrange(1 << 24):06x}'
            elif k == 3:
                it.extra.clear()
                dress(it, rnd)
            elif k == 4 and isinstance(it, Shape):
                it.path = it.path.transformed(Affine.translation(3, 2))
            elif k == 5 and isinstance(it, Shape):
                it.filled = not it.filled
            elif k == 6:
                c.doc.layers[step % 3].visible = not c.doc.layers[step % 3].visible
            elif k == 7:
                c.doc.tools[it.tool].color = f'#{rnd.randrange(1 << 24):06x}'
            elif k == 8:
                c.selection = rnd.sample(tops, 3)
            elif k == 9:
                L = rnd.choice(c.doc.layers)
                rnd.shuffle(L.items)
            elif k == 10 and isinstance(it, Shape) and it.path.contours:
                it.path.contours[0] = geom.circle((30, 30), 4 + step / 9)   # sur place : le même tracé
                c._cache.pop(id(it.path), None)          # (comme avant : `invalidate(items)`)
            elif k == 11:
                c.doc.layers[0].items.append(one(rnd))
                c.doc.layers[1].items.pop()
            now = self.same(f'étape {step}')
            changed += now != last
            last = now
        self.assertGreater(changed, 30)

    def test_emptied_path_disappears(self):
        c = self.c
        doc = Document()
        doc.add(Shape(path=Path([geom.rect(0, 0, 10, 10)])))
        c.set_document(doc)
        full = self.same()
        doc.layers[0].items[0].path.contours.clear()
        self.assertFalse(self.same() == full)

    def test_one_setting_per_run(self):
        """Avant : crayon et pinceau refaits à chaque objet, trois fois le temps du dessin lui-même."""
        c = self.c
        c.set_document(plain(400))
        for kit in (KIT, None):
            with mock.patch.object(SN, 'KIT', kit):
                rows = c._rows(QRectF(-1e4, -1e4, 2e4, 2e4), 0, {})
                self.assertEqual(sum(len(es) for _k, es in rows), 400)
                self.assertLess(len(rows), 20)
                self.assertEqual(c._rows(QRectF(-1e4, -1e4, 1, 1), 0, {}), [])

    @natif
    def test_native_rows_are_the_python_ones(self):
        c = self.c
        for seed in range(20):
            c.set_document(drawing(seed))
            c.selection = c.doc.layers[0].items[::3]
            seen = c.view().inverted()[0].mapRect(QRectF(80, 60, 200, 200))
            some = [leaf for leaf in _leaves(c.doc.layers[2].items)][::4]
            for fill in (0, 1, 2):
                stops = {id(x): 1 for x in some} if fill else {}
                args = [L.items for L in c.doc.layers], c.selection, c._cache, seen, c._entry, c._color, fill, stops
                got = KIT.rows(*args)
                self.assertIsNotNone(got)
                with mock.patch.object(SN, 'KIT', None):
                    ref = c._rows(seen, fill, stops)
                self.assertEqual([k for k, _v in got[0]], [k for k, _v in ref])
                for (k, a), (_k, b) in zip(got[0], ref):
                    self.assertTrue(a is b if k is None else len(a) == len(b) and all(x is y for x, y in zip(a, b)))
                self.assertEqual(got[1], len({id(x) for x in _leaves(c.selection)}))

    def test_unknown_items_go_to_python(self):
        """Un objet d'une classe d'un plugin, une donnée inhabituelle, un groupe très profond : peints comme avant."""
        class Odd(Shape):
            pass
        c = self.c
        deep = Shape(path=Path([geom.circle((20, 20), 5)]))
        for _ in range(170):
            deep = Group(children=[deep])
        for it in (Odd(path=Path([geom.rect(1, 1, 9, 9)])), deep,
                   Shape(path=Path([geom.rect(1, 1, 9, 9)]), extra={'couleur': 12}),
                   Shape(path=Path([geom.rect(1, 1, 9, 9)]), tool=np.int64(2))):
            doc = plain(30)
            doc.add(it)
            c.set_document(doc)
            if KIT is not None:
                self.assertIsNone(SN._ask('rows', [L.items for L in doc.layers], [], {}, QRectF(0, 0, 9, 9),
                                          c._entry, c._color, 0, {}))
            self.same()

    def test_an_error_is_not_hidden(self):
        c = self.c
        c.set_document(plain(3))
        with mock.patch.object(c, '_color', side_effect=ZeroDivisionError):
            for kit in (KIT, None):
                with mock.patch.object(SN, 'KIT', kit), self.assertRaises(ZeroDivisionError):
                    c._rows(QRectF(-1e4, -1e4, 2e4, 2e4), 0, {})


class Near(unittest.TestCase):
    def both(self, fn):
        out = []
        for kit in (KIT, None):
            with mock.patch.object(SN, 'KIT', kit):
                out.append(fn())
        return out

    def test_near_and_union(self):
        for seed in range(30):
            rnd = random.Random(seed)
            items = [it for L in drawing(seed).layers for it in L.items]
            for _ in range(20):
                x0, y0, tol = rnd.uniform(-5, 70), rnd.uniform(-5, 70), rnd.choice((0.0, 0.5, 4.0))
                x1, y1 = x0 + rnd.choice((0, 8)), y0 + rnd.choice((0, 30))
                ref = [it for it in items if (b := it.bbox()) and b[0] - tol <= x1 and x0 <= b[2] + tol
                       and b[1] - tol <= y1 and y0 <= b[3] + tol]
                for got in self.both(lambda: SN.near(items, x0, y0, x1, y1, tol)):
                    self.assertEqual([id(x) for x in got], [id(x) for x in ref])
            ref = geom.bbox_union(it.bbox() for it in items)
            for got in self.both(lambda: SN.union(items)):
                self.assertEqual(repr(got), repr(ref))
        self.assertEqual(self.both(lambda: SN.union([])), [None, None])

    def test_box_follows_the_path(self):
        a = Shape(path=Path([geom.rect(0, 0, 10, 10)]))
        a.bbox()
        a.path.contours.append(geom.rect(50, 0, 10, 10))
        self.assertEqual(SN.union([a]), a.bbox())
        a.path = Path([geom.rect(100, 0, 10, 10)])
        self.assertEqual(SN.near([a], 5, 5, 5, 5, 1), [])
        self.assertEqual(SN.near([a], 105, 5, 105, 5, 1), [a])

    def test_same_snap_points(self):
        """Les points accrochés, un par un, sont ceux de l'accrochage qui lisait tout le dessin."""
        hits = set()
        for seed in range(SEEDS):
            rnd = random.Random(seed)
            items = [it for L in drawing(seed, 60, images=seed % 2 == 0).layers for it in L.items if it.visible]
            modes = {'node', 'intersection', 'middle', 'center'} if seed % 3 else set(KINDS)
            pair = [Snap(enabled=True, modes=set(modes)) for _ in range(3)]
            for s in pair:
                s.guides, s.obliques = [('v', 20.0), ('h', 33.0)], [(5.0, 5.0, 30.0)]
            for k in range(120):
                x, y, tol = rnd.uniform(-3, 70), rnd.uniform(-3, 70), rnd.choice((0.3, 1.5, 4.0))
                out = rnd.sample(items, 2) if k % 5 == 0 else ()
                got = []
                for s, kit in zip(pair, (KIT, None, None)):
                    if k % 20 == 0:
                        s.anchor = (x + 5, y - 3)
                    with mock.patch.object(SN, 'KIT', kit):
                        if s is pair[2]:
                            with mock.patch.object(Snap, '_around', staticmethod(lambda _x, _y, _t, its: list(its))), \
                                    mock.patch.object(Snap, '_intersection', old_intersection):
                                h = s.query(x, y, tol, items, exclude=out), s.query_all(x, y, tol, items, exclude=out)
                        else:
                            h = s.query(x, y, tol, items, exclude=out), s.query_all(x, y, tol, items, exclude=out)
                    got.append((repr(h), s.ext_ends, s.par_dir, s.track_lines))
                    hits.add(h[0].kind if h[0] else None)
                self.assertEqual(got[0], got[2])
                self.assertEqual(got[1], got[2])
        self.assertTrue({'node', 'intersection', 'middle', 'center'} <= hits, hits)

    def test_far_items_are_not_read(self):
        """Avant : l'encombrement de tout le dessin relu à chaque nature de points."""
        doc = plain(600)
        items = [it for L in doc.layers for it in L.items]
        s = Snap(enabled=True, anchor=(0, 0),
                 modes={'node', 'intersection', 'perpendicular', 'parallel', 'extension', 'nearest'})
        near = SN.near(items, 50, 20, 50, 20, 3.0)
        with mock.patch.object(Snap, '_candidates', autospec=True, side_effect=Snap._candidates) as fn:
            s.query(50, 20, 1.0, items)
        self.assertGreater(fn.call_count, 2)
        for call in fn.call_args_list:
            self.assertEqual([id(x) for x in call.args[4]], [id(x) for x in near])
        self.assertLess(len(near), 10)

    def test_same_picks(self):
        c = CV.Canvas()
        self.addCleanup(c.deleteLater)
        c.resize(420, 330)
        for seed in range(SEEDS):
            rnd = random.Random(seed)
            c.set_document(drawing(seed))
            c.doc.layers[0].locked = seed % 3 == 2
            every = lambda items, *_a: list(items)       # noqa: E731
            for _ in range(60):
                a, b = (QPointF(rnd.uniform(0, 420), rnd.uniform(0, 330)) for _ in 'ab')
                c.band_touch = rnd.random() < 0.7
                pts = [c.to_doc(QPointF(rnd.uniform(0, 420), rnd.uniform(0, 330))) for _ in range(4)]
                ask = (lambda: c.pick_all(a), lambda: c.pick_all(b, first_only=True),
                       lambda: c.pick_all(a, frozen=True), lambda: c.band_items(a, b),
                       lambda: c.band_items(a, b, boxes=True), lambda: c.lasso_items(pts))
                with mock.patch.object(SN, 'near', every):
                    ref = [[id(x) for x in f()] for f in ask]
                for got in self.both(lambda: [[id(x) for x in f()] for f in ask]):
                    self.assertEqual(got, ref)


class Steps(unittest.TestCase):
    def test_struct_copy(self):
        class Odd(Shape):
            pass
        doc = drawing(5)
        doc.add(Odd(path=Path([geom.rect(0, 0, 1, 1)]), extra={'a': [1]}))
        doc.add(Group(children=[Odd(), Group(children=[Shape()])], extra={'b': 1}))
        ref = [[D.struct_copy(it) for it in L.items] for L in doc.layers]

        def twin(a, b, src):
            self.assertIs(type(a), type(b))
            self.assertEqual(list(a.__dict__), list(b.__dict__))
            for k, v in b.__dict__.items():
                if k == 'children':
                    self.assertEqual(len(a.children), len(v))
                    self.assertIsNot(a.children, src.children)
                    for x, y, z in zip(a.children, v, src.children):
                        twin(x, y, z)
                elif k == 'extra':
                    self.assertEqual(list(a.extra.items()), list(v.items()))
                    self.assertIsNot(a.extra, src.extra)
                else:
                    self.assertIs(a.__dict__[k], v)
            self.assertIsNot(a, src)
        for kit in (KIT, None):
            with mock.patch.object(SN, 'KIT', kit):
                for L, was, now in zip(doc.layers, ref, D.struct_copy_layers(doc.layers)):
                    self.assertEqual(len(was), len(now.items))
                    for a, b, src in zip(now.items, was, L.items):
                        twin(a, b, src)

    def test_fold_steps(self):
        """Mêmes tracés repliés, avec et sans moteur natif."""
        seen = []
        for kit in (KIT, None):
            with mock.patch.object(SN, 'KIT', kit):
                doc, stack, out = plain(60), [], []
                for k in range(7):
                    stack.append((D.struct_copy_layers(doc.layers),))
                    out.append(D.fold_steps(stack, doc.layers))
                    L = doc.layers[k % 2]
                    for i in range(0, 30, 1 + k % 3):
                        L.items[i] = L.items[i].transformed(Affine.translation(1, k))
                    out.append([type(p) is Path for s in stack for p in D._own_paths(s[0])])
                self.assertGreater(sum(n for n in out if isinstance(n, int)), 0)
                self.assertTrue(all(type(p) is Path for p in D._own_paths(doc.layers)))
                seen.append(out)
        self.assertEqual(*seen)

    def test_new_ids(self):
        ids = {D.new_id() for _ in range(3000)}
        self.assertEqual(len(ids), 3000)
        for i in ids:
            u = uuid.UUID(i)
            self.assertEqual((u.version, u.variant, u.hex), (4, uuid.RFC_4122, i))

    def test_clone(self):
        g = Group(children=[Shape(extra={'vnd_obj': 1, 'a': 2}), Group(children=[Shape()])])
        s = Shape(extra={'vnd_obj': 1, 'vnd_shift': (1, 2), 'a': 2}, tool=4)
        a, b = s.clone(), g.clone()
        self.assertEqual((a.extra, a.tool, s.extra['vnd_obj']), ({'a': 2}, 4, 1))
        self.assertNotEqual(a.id, s.id)
        self.assertEqual(b.children[0].extra, {'a': 2})
        self.assertNotEqual(b.children[1].children[0].id, g.children[1].children[0].id)

    def test_brut_and_links(self):
        for seed in range(20):
            doc = drawing(seed)
            for L in doc.layers:
                for only in (True, False):
                    got = []
                    for kit in (KIT, None):
                        with mock.patch.object(SN, 'KIT', kit):
                            got.append([(id(a), id(b)) for a, b in brut.walk(L.items, only)])
                    self.assertEqual(*got)
            it = Shape(path=Path([geom.rect(0, 0, 5, 5)]))
            doc.add(it)
            cache = {'x': 1}
            linked.prime(doc, cache)
            self.assertEqual(cache, {})
            inner = Group(children=[Group(children=[linked.make(it)])])
            doc.add(inner)
            linked.prime(doc, cache)
            self.assertEqual(list(cache), [it.id])
            doc.layers[0].items[doc.layers[0].items.index(it)] = it.transformed(Affine.scaling(2, 2))
            self.assertEqual(len(linked.sync(doc, cache)), 1)
            self.assertAlmostEqual(inner.bbox()[2] - inner.bbox()[0], 10)

    def test_counts(self):
        doc = drawing(4)
        lists = [L.items for L in doc.layers]
        for only in (False, True):
            ref = [leaf for its in lists for leaf in _leaves(its, only)]
            got = SN.leaves(lists, only)
            if KIT is not None:
                self.assertEqual((got[0], [id(x) for x in got[1]]),
                                 (len(ref), [id(x) for x in ref if isinstance(x, Image)]))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def test_picture_after_undo_redo_and_edits(self):
        """Le plan de travail montré après chaque geste : celui que peindrait un plan de travail neuf."""
        w, c = self.w, self.w.canvas
        c.set_document(drawing(21, 50))
        c.resize(420, 330)
        c.fit()

        def check(what):
            app.processEvents()
            if c._scene is None or c._scene_dirty:
                c.grab()
            shown = c._scene.toImage().convertToFormat(QImage.Format.Format_RGB32)
            other = CV.Canvas()
            try:
                other.resize(c.size())
                for k in ('doc', 'scale', 'ox', 'oy', 'selection', 'rot_mode', 'show_grid', 'show_fill',
                          'fill_mode', 'solo_layer',
                          'highlight_px', 'handle_px', 'rot_knob', 'snap', 'show_direction', 'tool_colors',
                          'show_starts',
                          'show_nodes', 'show_arrows', 'show_order_numbers', 'images_under',
                          'image_compare', 'image_ink'):
                    setattr(other, k, getattr(c, k))
                ref = picture(other, old_scene).convertToFormat(QImage.Format.Format_RGB32)
            finally:
                other.deleteLater()
            self.assertTrue(shown == ref, what)
        check('ouvert')
        c.select_all()
        check('tout choisi')
        c.select([it for it in c.doc.layers[1].items if it.visible and not it.locked][:1])
        for k in range(3):
            c.transform_selection(Affine.translation(4, 3))
            check(f'déplacé {k}')
        w.push_undo('Couleur')
        D.set_own_color(c.selection, '#ff8800')
        c.invalidate()
        check('couleur')
        for k in range(4):
            w.undo()
            check(f'défait {k}')
        for k in range(4):
            w.redo()
            check(f'refait {k}')
        c.doc.layers[1].visible = False
        c.invalidate()
        check('œil fermé')
        c.doc.layers[1].visible = True
        c.set_solo(c.doc.layers[2].id)
        check('un seul calque')
        c.set_solo(None)
        c.set_document(drawing(22, 40))
        check('autre dessin')
        w._clipboard = [it.clone() for it in c.doc.layers[0].items[:5]]
        w.canvas.doc.layers[0].items += [it.clone().transformed(Affine.translation(9, 9)) for it in w._clipboard]
        c.invalidate()
        check('collé')

    def test_lengths_of_the_selection(self):
        w, c = self.w, self.w.canvas
        c.set_document(plain(120))
        c.selection = [it for L in c.doc.layers for it in L.items]
        paths = [it.path for it in c.selection]
        ref = sum(p.length() for p in paths), sum(p.lengths()[0] for p in [Path(p.contours) for p in paths])
        for p in paths[:60]:
            p.lengths()
        for kit in (KIT, None):
            with mock.patch.object(SN, 'KIT', kit):
                for _ in range(2):
                    self.assertEqual(w.selection_length(limit=10 ** 6), ref[0])
                    self.assertAlmostEqual(w.selection_lengths(limit=10 ** 6)[0], ref[1], places=9)
        c.selection[0].path.contours[0:] = [geom.rect(0, 0, 100, 100)]
        c.selection[0].path.contours.append(geom.rect(0, 0, 100, 100))
        got = w.selection_length()
        self.assertEqual(got, sum(Path(list(p.contours)).length() for p in paths))
        c.selection = []
        self.assertEqual((w.selection_length(), w.selection_lengths()), (0, (0.0, 0.0)))


if __name__ == '__main__':
    unittest.main()
