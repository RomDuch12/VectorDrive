"""Round « rsorties » (19/12 : « passer aussi les images sous les contours dans l'export PNG/JPEG, le PDF et le BAT ») :
dans les fichiers écrits, une image descend sous les contours, jusqu'au dernier plein qu'elle couvre (un logo posé sur
un fond s'y voit toujours), et garde l'opacité de l'écran ; chaque objet n'y est qu'une fois. Réglage éteint, les
fichiers sont ceux d'avant, à l'octet. Images et tracés fabriqués ici."""
import os
import pathlib
import random
import re
import tempfile
import tracemalloc
import unittest
import zlib
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsorties.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice, QSize  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QTransform  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import geom, underlay  # noqa: E402
from vectordrive.core.document import Document, Group, Image, Layer, Shape  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402
from vectordrive.io import batch, native, pdf, proof, raster  # noqa: E402

GREEN, BLUE, RED, BLACK = (0, 160, 0), (0, 0, 220), (220, 0, 0), (0, 0, 0)
AIDS = dict(lumiere=40, contraste=30, seuil=50, inverser=True)


def use_rule(under):
    """Le réglage commun ; avant ce round, il n'existait pas et les fichiers gardaient l'ordre du dessin."""
    if hasattr(underlay, 'use_rule'):
        underlay.use_rule(under)


def data(col, alpha=255, fmt='PNG') -> bytes:
    q = QImage(20, 20, QImage.Format.Format_ARGB32 if fmt == 'PNG' else QImage.Format.Format_RGB32)
    q.fill(QColor(*col, alpha))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert q.save(buf, fmt)
    return bytes(buf.data())


def image(x=0.0, y=0.0, size=20.0, col=GREEN, **view) -> Image:
    im = Image(data=data(col), fmt='png', matrix=Affine(size, 0, 0, -size, x, y + size), name='Photo')
    if view:
        underlay.set_view(im, **view)
    return im


def line(x=5.0, y=5.0, size=10.0, filled=False) -> Shape:
    """Un carré, au trait, noir par l'export sans couleur d'outil."""
    return Shape(path=geom.Path([geom.rect(x, y, size, size)]), filled=filled)


def surface(x=-5.0, y=-5.0, size=30.0) -> Shape:
    """Un carré plein : un fond, plus grand que l'image d'office."""
    return line(x, y, size, True)


def drawing(*above, shapes=None) -> Document:
    """Les contours sur le premier calque, les images sur celui du dessus."""
    return Document(layers=[Layer(name='Contours', items=list(shapes or [line()])),
                            Layer(name='Photos', items=list(above))])


def coloured(doc) -> Document:
    """Les pleins du dessin en jaune, les traits en noir (par l'outil), pour les distinguer."""
    for n, (tool, col) in enumerate(zip(doc.tools, ('#000000', '#ffcc00'))):
        tool.color = col
        for x in doc.iter_leaves():
            if isinstance(x, Shape) and x.filled == bool(n):
                x.tool = tool.index
    return doc


def png(doc, **kw):
    kw = {'line_mm': 0.6, 'tool_widths': False, 'tool_colors': False, **kw}
    return raster.render(doc, raster.RasterSpec(dpi=254, margin=0.0, **kw))      # 10 pixels par mm


def at(q, x, y, low=0.0) -> tuple:
    """La couleur au point (x, y) du dessin ; `low` : le bas et la gauche de son cadre."""
    c = q.pixelColor(int((x - low) * 10), int(q.height() - (y - low) * 10))
    return c.red(), c.green(), c.blue(), c.alpha()


def order(prims) -> list:
    """Ce qui montre le dessin, dans l'ordre de la page : 'image', 'plein' ou 'trait' ('plein+trait' : les deux)."""
    return ['image' if pr.image is not None else '+'.join(['plein'] * bool(pr.fill) + ['trait'] * (pr.width > 0))
            for pr in prims if pr.image is not None or pr.layer == 'dessin']


def streams(raw: bytes) -> list:
    """Les opérations de chaque page d'un PDF."""
    return [zlib.decompress(m) for m in
            re.findall(rb'/Filter /FlateDecode >>\nstream\n(.*?)\nendstream', raw, re.S)]


def steps(raw: bytes) -> list:
    """Ce que peint la première page d'un PDF, dans l'ordre : 'f*' (plein), 'S' (trait), 'B*' (les deux), 'Im0'…"""
    return re.findall(r'(?m)^(?:q .*/(Im\d+) Do Q|(f\*|S|B\*))$', streams(raw)[0].decode())


def painted(raw: bytes) -> list:
    return [a or b for a, b in steps(raw)]


def alphas(raw: bytes) -> list:
    """Les opacités des images d'un PDF (leur masque), une par image qui en a."""
    return [max(zlib.decompress(m)) for m in
            re.findall(rb'/DeviceGray [^>]*>>\nstream\n(.*?)\nendstream', raw, re.S)]


def pixels(q) -> np.ndarray:
    q = q.convertToFormat(QImage.Format.Format_RGB32)
    return np.frombuffer(bytes(q.constBits()), np.uint8).reshape(q.height(), q.width(), 4)[..., :3].astype(int)


def info(**kw):
    kw = {'legend': False, 'dims': False, 'dims_each': False, 'title_block': False, 'scale_mode': 'reelle',
          'prices': False, **kw}
    return proof.ProofInfo(**kw)


def around(px, pick) -> np.ndarray:
    """Le plus clair (`np.max`) ou le plus sombre (`np.min`) des neuf pixels autour de chacun."""
    wide = np.pad(px, ((1, 1), (1, 1), (0, 0)), mode='edge')
    h, w = px.shape[:2]
    return pick([wide[a:a + h, b:b + w] for a in range(3) for b in range(3)], axis=0)


class Files(unittest.TestCase):

    def setUp(self):
        use_rule(True)
        self.addCleanup(use_rule, True)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def pdf(self, doc, name='x.pdf') -> bytes:
        pdf.write(doc, self.dir / name)
        return (self.dir / name).read_bytes()

    def bat(self, doc, items=None, **kw) -> bytes:
        self.got = proof.write(doc, self.dir / 'bat.pdf', info(**kw), items)
        return (self.dir / 'bat.pdf').read_bytes()

    # --- les traits au-dessus des images ---------------------------------------------------------------------------
    def test_png_shows_the_outline_over_the_image(self):
        q = png(drawing(image()))
        self.assertEqual(at(q, 5, 10)[:3], BLACK, 'le trait est caché par l’image')
        self.assertEqual(at(q, 10, 10)[:3], GREEN)
        raster.write(drawing(image()), self.dir / 'x.jpg', raster.RasterSpec(
            dpi=254, margin=0.0, tool_colors=False, tool_widths=False, line_mm=0.6))
        self.assertLess(max(at(QImage(str(self.dir / 'x.jpg')), 5, 10)[:3]), 60)

    def test_pdf_ai_and_proof_show_the_outline_over_the_image(self):
        for name in ('x.pdf', 'x.ai'):                   # une seule fois : un PDF rouvert n'a pas de contour en double
            self.assertEqual(painted(self.pdf(drawing(image()), name)), ['Im0', 'S'], name)
        self.assertEqual(painted(self.bat(drawing(image())))[-3:-1], ['Im0', 'S'])      # (puis l'en-tête)
        self.assertEqual(order(proof.build(drawing(image()), info())[0]), ['image', 'trait'])

    def test_an_image_kept_above_stays_above(self):
        doc = drawing(image(dessus=True))
        self.assertEqual(at(png(doc), 5, 10)[:3], GREEN)
        self.assertEqual(painted(self.pdf(doc)), ['S', 'Im0'])
        self.assertEqual(order(proof.build(doc, info())[0]), ['trait', 'image'])

    def test_images_keep_their_own_order_across_layers_and_groups(self):
        low, high = image(col=RED), image(col=BLUE)
        doc = Document(layers=[Layer(items=[low]), Layer(items=[line()]), Layer(items=[Group(children=[high])])])
        q = png(doc)
        self.assertEqual(at(q, 2, 2)[:3], BLUE, 'l’image du calque du dessus couvre l’autre')
        self.assertEqual(at(q, 5, 10)[:3], BLACK)
        prims = proof.build(doc, info())[0]
        self.assertEqual([pr.image for pr in prims if pr.image is not None], [low, high])
        self.assertEqual(order(prims), ['image', 'image', 'trait'])
        self.assertEqual(painted(self.pdf(doc)), ['Im0', 'Im1', 'S'])

    def test_hidden_images_stay_out(self):
        gone, grouped, off = image(), image(), image()
        gone.visible = grouped.visible = False
        doc = drawing(gone, Group(children=[grouped]))
        doc.layers.append(Layer(items=[off], visible=False))
        self.assertFalse((pixels(png(doc)) == GREEN[::-1]).all(axis=2).any())
        self.assertEqual(painted(self.pdf(doc)), ['S'])
        self.assertNotIn('image', order(proof.build(doc, info())[0]))

    def test_proof_of_a_selection_follows_the_drawing_not_the_clicks(self):
        s, low, high = line(), image(col=RED), image(col=BLUE)
        doc = Document(layers=[Layer(items=[s]), Layer(items=[low]), Layer(items=[high])])
        prims = proof.build(doc, info(), [high, s, low])[0]
        self.assertEqual([pr.image for pr in prims if pr.image is not None], [low, high])
        self.assertEqual(order(prims), ['image', 'image', 'trait'])

    def test_export_of_a_selection(self):
        from vectordrive.ui.export_dialog import selection_document
        s, im, other = line(), image(opacite=0.5), image(40, 0)
        doc = Document(layers=[Layer(items=[s]), Layer(items=[im, other])])
        q = png(selection_document(doc, [im, s]), include_plate=False)
        self.assertEqual(q.width(), 200)
        self.assertEqual(at(q, 5, 10)[:3], BLACK)
        self.assertNotEqual(at(q, 2, 2)[:3], GREEN, 'son opacité est perdue')

    def test_proof_views_and_brut(self):
        doc = drawing(image())
        raw = self.bat(doc, scale_mode='vues')           # taille réelle et agrandissement : l'image deux fois, un objet
        self.assertEqual([x for x in painted(raw) if x.startswith('Im')], ['Im0', 'Im0'])
        prims = proof.build(doc, info(scale_mode='vues'))[0]
        self.assertEqual([x for x in order(prims) if x != 'plein'], ['image', 'trait'] * 2)
        brut = {'corners': [[0, 0], [20, 0], [20, 20], [0, 20]], 'cotes': 'aucune'}
        with mock.patch.object(proof, 'bruts_on_page', lambda *a: [(None, brut)]):
            prims = proof.build(doc, info())[0]
        where = next(i for i, pr in enumerate(prims) if pr.image is not None)
        self.assertIn(proof.BRUT_COLOR, [pr.color for pr in prims[where:]], 'le brut est caché par l’image')

    # --- une image s'arrête au-dessus du dernier plein qu'elle couvre ----------------------------------------------
    def test_a_logo_on_a_filled_background_is_still_there(self):
        doc = drawing(image(), shapes=[surface()])
        q = png(doc)
        self.assertEqual((at(q, 10, 10, -5)[:3], at(q, -3, 10, -5)[:3]), (GREEN, BLACK))
        for name in ('x.pdf', 'x.ai'):
            self.assertEqual(painted(self.pdf(doc, name)), ['f*', 'Im0'], name)      # un plein sans trait
        self.assertEqual(order(proof.build(doc, info())[0]), ['plein+trait', 'image'])
        self.assertEqual(painted(self.bat(doc))[-3:-1], ['B*', 'Im0'])          # (puis l'en-tête)

    def test_a_fill_asked_by_the_output_hides_no_logo(self):
        doc = drawing(image(), shapes=[line(-5, -5, 30)])            # une plaque au trait, « Contours fermés remplis »
        q = png(doc, filled=True)
        self.assertEqual((at(q, 10, 10, -5)[:3], at(q, -3, 10, -5)[:3]), (GREEN, BLACK))
        q = png(doc, filled=True, orientation=True)
        self.assertEqual((at(q, 10, 10, -5)[:3], at(q, -3, 10, -5)[:3]), (GREEN, BLACK))
        self.assertEqual(order(proof.build(doc, info(fill=True, fill_mode='teinte'))[0]), ['plein+trait', 'image'])

    def test_a_surface_above_the_image_stays_above(self):
        doc = Document(layers=[Layer(items=[image()]), Layer(items=[line(5, 5, 10, True)])])
        self.assertEqual(at(png(doc), 10, 10)[:3], BLACK)
        self.assertEqual(painted(self.pdf(doc)), ['Im0', 'f*'])
        self.assertEqual(order(proof.build(doc, info())[0]), ['image', 'plein+trait'])

    def test_an_outline_under_the_fill_stays_hidden(self):
        doc = coloured(drawing(image(0, 0, 10), line(2, -3, 4), shapes=[line(5, 5, 10), surface()]))
        q = png(doc, tool_colors=True)                   # un carré sous le fond, la photo sur le fond, un carré devant
        self.assertEqual([at(q, x, y, -5)[:3] for x, y in ((5, 8), (12, 5), (8, 8), (2, 0.5))],
                         [GREEN, (255, 204, 0), GREEN, BLACK])
        for name in ('x.pdf', 'x.ai'):
            raw = self.pdf(doc, name)
            self.assertEqual((painted(raw), streams(raw)[0].count(b'W n')), (['S', 'f*', 'Im0', 'S'], 0), name)
        raw = self.bat(doc)
        self.assertEqual((painted(raw)[-5:-1], streams(raw)[0].count(b'W n')), (['S', 'B*', 'Im0', 'S'], 0))
        self.assertEqual(order(proof.build(doc, info())[0]), ['trait', 'plein+trait', 'image', 'trait'])

    def test_only_a_fill_really_covered_stops_an_image(self):
        ring = Shape(path=geom.Path([geom.rect(-9, -9, 40, 40), geom.rect(-2, -2, 24, 24)]), filled=True)
        inside = line(3, 3, 14, True)
        turned = image()                                 # un losange : ses coins n'atteignent pas ceux de son cadre
        turned.matrix = Affine(10, 10, 10, -10, 0, 10)
        for name, im, fill, stops in (('dans le trou d’un plein', image(), ring, False),
                                      ('sur l’anneau', image(-5), ring, True),
                                      ('un plein à côté', image(), line(21, 0, 9, True), False),
                                      ('un petit plein dessous', image(), inside, True),
                                      ('posée au milieu d’un plein', image(8, 8, 4), inside, True),
                                      ('au coin du cadre d’un losange', turned, line(0, 0, 4, True), False),
                                      ('sur le losange', turned, line(0, 0, 6, True), True)):
            with self.subTest(name):
                doc = drawing(im, shapes=[fill, line()])
                self.assertEqual(painted(self.pdf(doc)), ['f*', 'Im0', 'S'] if stops else ['Im0', 'f*', 'S'])
                self.assertEqual(order(proof.build(doc, info())[0]),
                                 ['plein+trait', 'image', 'trait'] if stops else ['image', 'plein+trait', 'trait'])

    def test_images_that_overlap_keep_their_order(self):
        low, high = image(0, 0, 20, GREEN), image(15, 0, 20, BLUE)
        fill = line(16, 2, 3, True)                      # sous le recouvrement : la verte, puis la bleue, sur lui
        doc = Document(layers=[Layer(items=[line(1, 8, 30), fill, line(2, 2, 8), low, line(17, 1, 9), high])])
        self.assertEqual([pr.image for pr in proof.build(doc, info())[0] if pr.image is not None], [low, high])
        self.assertEqual(painted(self.pdf(doc)), ['S', 'f*', 'Im0', 'Im1', 'S', 'S'])
        underlay.set_view(low, dessus=True)              # la verte reste à son rang, la bleue reste devant elle
        self.assertEqual(painted(self.pdf(doc)), ['S', 'f*', 'S', 'Im0', 'Im1', 'S'])

    def reread(self, doc) -> list:
        """Les objets du PDF de `doc` rouvert, dans l'ordre : (nature, plein ?, cadre)."""
        from vectordrive.io import registry
        self.pdf(doc, 'r.pdf')
        return [(type(x).__name__, bool(getattr(x, 'filled', False)), tuple(round(v, 1) + 0.0 for v in x.bbox()))
                for x in registry.open_document(self.dir / 'r.pdf').iter_leaves()]

    def test_a_pdf_opened_again_has_no_outline_of_its_own(self):
        doc = drawing(image(15, 5, 10), shapes=[line(0, 0, 40), surface(0, 0, 40)])   # (bord du logo : serait gravé)
        self.assertEqual([x[:2] for x in self.reread(doc)], [('Shape', False), ('Shape', True), ('Image', False)])

    def test_an_imported_pdf_written_again_keeps_its_photo(self):
        from vectordrive.io import registry
        ops = ['0 0 1 rg', '0 0 113 57 re', 'f', 'q 28 0 0 28 42 14 cm /Im0 Do Q']        # un fond, une photo dessus
        (self.dir / 'client.pdf').write_bytes(proof.pdf_bytes(ops, 113, 57, [proof.image_streams(image())], 'x'))
        doc = registry.open_document(self.dir / 'client.pdf')
        self.assertEqual([type(x).__name__ for x in doc.iter_leaves()], ['Shape', 'Image'])
        self.assertEqual(painted(self.pdf(doc)), ['f*', 'Im0'])
        self.assertEqual(at(png(doc), 20, 10)[:3], GREEN)
        self.assertEqual(order(proof.build(doc, info())[0]), ['plein+trait', 'image'])
        self.assertEqual([x[0] for x in self.reread(doc)], ['Shape', 'Image'])

    # --- des dessins au hasard -------------------------------------------------------------------------------------
    SIDE = 60

    def random_drawing(self, seed, fills=True, ranks=True) -> Document:
        """Un cadre, puis des formes noires et des images de couleur, mêlées, parfois dans un groupe."""
        rnd = random.Random(seed)
        items = [line(0, 0, self.SIDE)]
        for _ in range(rnd.randint(6, 12)):
            w, h = rnd.uniform(6, 30), rnd.uniform(6, 30)
            x, y = rnd.uniform(0, self.SIDE - w), rnd.uniform(0, self.SIDE - h)
            if rnd.random() < 0.4:
                im = Image(data=data(rnd.choice((GREEN, BLUE, RED))), fmt='png', matrix=Affine(w, 0, 0, -h, x, y + h))
                if ranks and rnd.random() < 0.25:
                    underlay.set_view(im, dessus=True)
                items.append(im)
            else:
                path = (geom.rect(x, y, w, h) if rnd.random() < 0.5
                        else geom.ellipse((x + w / 2, y + h / 2), w / 2, h / 2))
                items.append(Shape(path=geom.Path([path]), filled=fills and rnd.random() < 0.5))
        if rnd.random() < 0.5:
            items[2:4] = [Group(children=items[2:4])]
        return Document(layers=[Layer(items=items[:5]), Layer(items=items[5:])])

    def outputs(self, doc) -> dict:
        """Le dessin dans chaque fichier, relu en pixels."""
        out = {'png': pixels(png(doc, line_mm=0.3)), 'png rempli': pixels(png(doc, line_mm=0.3, filled=True))}
        for name, kw in (('bat', {}), ('bat teinte', dict(fill=True, fill_mode='teinte'))):
            from vectordrive.ui.printing import paint_prims
            prims, PW, PH = proof.build(doc, info(**kw))
            q = QImage(int(PW * 5), int(PH * 5), QImage.Format.Format_RGB32)
            q.fill(QColor('white'))
            p = QPainter(q)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint_prims(p, prims, QTransform(5, 0, 0, -5, 0, PH * 5))
            p.end()
            out[name] = pixels(q)
        try:
            from PySide6.QtPdf import QPdfDocument
        except ImportError:
            return out
        pdf.write(doc, self.dir / 'h.pdf')
        d = QPdfDocument()
        d.load(str(self.dir / 'h.pdf'))
        size = d.pagePointSize(0)
        q = QImage(int(size.width() * 2), int(size.height() * 2), QImage.Format.Format_RGB32)
        q.fill(QColor('white'))
        p = QPainter(q)
        p.drawImage(0, 0, d.render(0, QSize(q.width(), q.height())))
        p.end()
        d.close()
        out['pdf'] = pixels(q)
        return out

    @staticmethod
    def near_ink(px) -> np.ndarray:
        """Les pixels touchés par un trait, et leurs voisins."""
        ink = np.pad((px < 250).any(axis=2), 1)
        return np.any([np.roll(ink, (a, b), (0, 1)) for a in (-1, 0, 1) for b in (-1, 0, 1)], axis=0)[1:-1, 1:-1]

    def test_random_drawings_only_gain_outlines(self):
        changed = 0
        for seed in range(12):
            doc = self.random_drawing(seed)
            use_rule(False)                              # les fichiers d'avant
            before = self.outputs(doc)
            lines = Document(layers=[Layer(items=[Shape(path=x.path) for x in doc.iter_leaves()
                                                  if isinstance(x, Shape)])])
            traces = self.outputs(lines)
            filled = Document(layers=[Layer(items=[Shape(path=x.path) for x in doc.iter_leaves()
                                                   if isinstance(x, Shape) and not x.filled])])
            traces['pdf'] = self.outputs(filled).get('pdf')      # un plein y est sans trait
            traces['png rempli'], traces['bat teinte'] = traces['png'], traces['bat']
            use_rule(True)
            for name, after in self.outputs(doc).items():
                moved = (abs(after - before[name]) > 3).any(axis=2)
                self.assertFalse((moved & ~self.near_ink(traces[name])).any(), f'{name}, dessin {seed} : pas un trait')
                changed += bool(moved.any())
        self.assertGreater(changed, 10, 'rien n’a changé : essai sans objet')

    def test_random_drawings_keep_each_object_once_and_in_order(self):
        for seed in range(25):
            doc = self.random_drawing(200 + seed)
            use_rule(False)
            before, pages = self.reread(doc), [order(proof.build(doc, info())[0])]
            use_rule(True)
            after = self.reread(doc)
            pages.append(order(proof.build(doc, info())[0]))
            self.assertEqual(len(before), sum(1 for _ in doc.iter_leaves()), f'dessin {seed}')
            self.assertEqual(sorted(after), sorted(before), f'dessin {seed}')
            self.assertEqual([x for x in after if x[0] != 'Image'], [x for x in before if x[0] != 'Image'])
            self.assertEqual(*([x for x in page if x != 'image'] for page in pages))
            self.assertEqual(*(page.count('image') for page in pages))

    def test_random_outlines_hidden_by_a_fill_stay_hidden(self):
        for seed in range(12):
            doc = coloured(self.random_drawing(318 + seed))
            alone = Document(layers=[Layer(items=[x for x in doc.iter_leaves() if isinstance(x, Shape)])],
                             tools=doc.tools)            # sans ses images : un trait caché par un plein n'y est pas
            got, want = pixels(png(doc, tool_colors=True)), pixels(png(alone, tool_colors=True))
            black = (got < 60).all(axis=2)
            self.assertFalse((black & (around(want, np.min) > 60).any(axis=2)).any(), f'dessin {seed}')

    def test_random_previews_are_the_pdf(self):
        try:
            from PySide6.QtPdf import QPdfDocument
        except ImportError:
            self.skipTest('QtPdf absent')
        from vectordrive.ui.printing import paint_prims
        for seed in range(6):
            doc = coloured(self.random_drawing(400 + seed))
            prims, PW, PH = proof.build(doc, info(image_dpi=300))
            size = QSize(round(PW * 8), round(PH * 8))
            seen = QImage(size, QImage.Format.Format_RGB32)
            seen.fill(QColor('white'))
            p = QPainter(seen)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint_prims(p, prims, QTransform(8, 0, 0, -8, 0, PH * 8))
            p.end()
            self.bat(doc, image_dpi=300)
            d = QPdfDocument()
            d.load(str(self.dir / 'bat.pdf'))
            page = QImage(size, QImage.Format.Format_RGB32)
            page.fill(QColor('white'))
            p = QPainter(page)
            p.drawImage(0, 0, d.render(0, size))
            p.end()
            d.close()
            box = [pr.path.bbox() for pr in prims if pr.layer == 'dessin' and pr.image is None]
            x0, y1 = min(b[0] for b in box), max(b[3] for b in box)      # le dessin, sans l'en-tête de la page
            cut = np.s_[int((PH - y1) * 8) - 4:int((PH - y1 + self.SIDE) * 8) + 4,
                        int(x0 * 8) - 4:int((x0 + self.SIDE) * 8) + 4]
            inner = np.ones((size.height(), size.width()), bool)         # sauf au bord des images : non lissé en PDF
            for m in (pr.matrix for pr in prims if pr.image is not None):
                for x in (m.e, m.e + m.a):
                    inner[:, int(x * 8) - 1:int(x * 8) + 2] = False
                for y in (m.f, m.f + m.d):
                    inner[int((PH - y) * 8) - 1:int((PH - y) * 8) + 2] = False
            a, b = pixels(seen)[cut], pixels(page)[cut]
            for one, two in ((a, b), (b, a)):            # à un pixel près : les traits ne sont pas lissés pareil
                off = ((one < around(two, np.min) - 40) | (one > around(two, np.max) + 40)).any(axis=2) & inner[cut]
                self.assertFalse(off.any(), f'dessin {seed} : {int(off.sum())} pixels')

    def test_random_outlines_are_all_over_the_images(self):
        for seed in range(8):
            doc = self.random_drawing(100 + seed, fills=False, ranks=False)
            got = self.outputs(doc)
            leaves = list(doc.iter_leaves())
            use_rule(False)                              # le même dessin, ses images mises devant tout
            first = Document(layers=[Layer(items=[x for x in leaves if isinstance(x, Image)]
                                           + [x for x in leaves if not isinstance(x, Image)])])
            for name, px in self.outputs(first).items():
                if name in ('png', 'bat', 'pdf'):
                    self.assertLessEqual(abs(px - got[name]).max(), 6, f'{name}, dessin {seed}')
            use_rule(True)

    def test_a_big_drawing_under_photos_stays_quick(self):
        import time
        items = [line(i % 100, i // 100, 0.8, i % 2 == 0) for i in range(10000)]
        for rank in (10000, 6000, 3000):
            items.insert(rank, image(0, 0, 100))
        items.append(image(200, 0, 9))                   # rien dessous : sous tout

        def look(x):
            return (x, x.matrix) if isinstance(x, Image) else (None, x.path if x.filled else None)
        t = time.perf_counter()
        got = underlay.sink(items, look)
        self.assertLess(time.perf_counter() - t, 5.0)
        self.assertEqual(sorted(map(id, got)), sorted(map(id, items)))
        self.assertIs(got[0], items[-1])

    # --- page 2 ------------------------------------------------------------------------------------------------------
    def test_page_two_of_the_proof_is_left_alone(self):
        logo = image(col=BLUE)
        prims = [proof.Prim(geom.Path([geom.rect(10, 10, 50, 20)]), (0, 0, 0), 0.5, True),
                 proof.Prim(geom.Path([]), image=logo, matrix=logo.matrix)]
        two = []
        for under in (True, False):
            use_rule(under)
            quote = SimpleNamespace(prims=prims, width=210, height=297, fields=None, rappels=['Numéro vide.'])
            with mock.patch.object(proof, 'quote_page_of', lambda *a: quote):
                raw = self.bat(drawing(image(lumiere=20, opacite=0.5)), quote_page=True)
            self.assertEqual(self.got['pages'], 2)
            self.assertEqual(self.got['rappels'][0], 'Numéro vide.')
            self.assertIn('telle quelle', self.got['rappels'][-1])
            self.assertEqual(alphas(raw), [128], 'l’opacité de la photo a gagné la page 2')
            two.append(streams(raw)[1])
        self.assertEqual(two[0], two[1])
        self.assertGreater(two[0].index(b'/Im1 Do'), two[0].index(b'B*'), 'la page 2 garde son propre ordre')

    # --- opacité -------------------------------------------------------------------------------------------------
    def test_opacity_is_the_one_on_screen(self):
        doc = drawing(image(opacite=0.5))
        self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(at(png(doc), 2, 2)[:3], (127, 207, 127))))
        clear = png(doc, transparent=True)
        self.assertAlmostEqual(at(clear, 2, 2)[3], 128, delta=2)
        self.assertEqual(at(clear, 5, 10), (0, 0, 0, 255))
        self.assertEqual(alphas(self.pdf(doc)), [128])
        self.assertEqual(alphas(self.bat(doc)), [128])
        self.assertEqual(alphas(self.pdf(drawing(image()))), [])
        half = image(opacite=0.5)
        half.data = data(GREEN, alpha=100)
        self.assertEqual(alphas(self.pdf(drawing(half))), [50])

    def test_opacity_costs_no_big_memory(self):
        q = QImage(1500, 1500, QImage.Format.Format_RGB32)
        q.fill(QColor(*GREEN))
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        q.save(buf, 'PNG')
        peaks = []
        for opacity in (1.0, 0.5):
            im = image(opacite=opacity)
            im.data = bytes(buf.data())
            tracemalloc.start()
            try:
                st = proof.image_streams(im)
                peaks.append(tracemalloc.get_traced_memory()[1])
            finally:
                tracemalloc.stop()
        self.assertEqual(max(zlib.decompress(st[3])), 128)
        self.assertLess(peaks[1] - peaks[0], 3 * 1500 * 1500, 'plus de trois octets de plus par pixel')

    def test_opacity_in_the_preview_the_print_and_the_proof_as_an_image(self):
        from vectordrive.ui.batdialog import render_page
        doc = drawing(image(opacite=0.5))
        q = render_page(doc, info(), 840, 1188).toImage()
        prims = [pr for pr in proof.build(doc, info())[0] if pr.layer == 'dessin']
        (w, h, rgb, _a), _m = proof.drawing_image(prims, 210, 297, 100)
        for px in (pixels(q)[..., ::-1], np.frombuffer(zlib.decompress(rgb), np.uint8).reshape(h, w, 3).astype(int)):
            self.assertTrue((abs(px - (127, 207, 127)) <= 3).all(axis=2).any())
            self.assertFalse((px == GREEN).all(axis=2).any())

    # --- réglage éteint, et dessins sans image ---------------------------------------------------------------------
    def test_switched_off_the_files_are_those_of_before(self):
        doc = Document(layers=[Layer(items=[line(1, 1, 5, True), line()]),
                               Layer(items=[image(), Group(children=[image(12, 0, 9, RED)])]),
                               Layer(items=[line(14, 2, 4)])])
        items = [doc.layers[2].items[0], doc.layers[1].items[0], doc.layers[0].items[1]]

        def files():
            q = png(doc)
            return [bytes(q.constBits()), self.pdf(doc), self.pdf(doc, 'x.ai'), self.bat(doc),
                    self.bat(doc, scale_mode='vues', fill=True, fill_mode='teinte'), self.bat(doc, items=items)]
        on = files()
        use_rule(False)
        off = files()
        self.assertEqual([a != b for a, b in zip(on, off)], [True] * 4 + [False, True], 'tout rempli : rien ne descend')
        self.assertEqual(order(proof.build(doc, info())[0]), ['plein+trait', 'trait', 'image', 'image', 'trait'])
        self.assertEqual(order(proof.build(doc, info(), items)[0]), ['trait', 'image', 'trait'], 'l’ordre des clics')
        self.assertEqual(painted(off[1]), ['f*', 'S', 'Im0', 'Im1', 'S'])
        for im in (x for _top, x in underlay.images(doc)):     # « au-dessus » partout : au rang du dessin, de même
            underlay.set_view(im, dessus=True)
        self.assertEqual(files()[:5], off[:5])
        use_rule(True)
        self.assertEqual(files()[:5], off[:5])

    def test_without_an_image_the_rule_changes_nothing(self):
        doc = Document(layers=[Layer(items=[surface(), line(8, 8)]), Layer(items=[line(2, 2)])])
        items = [doc.layers[1].items[0], doc.layers[0].items[0]]
        one = self.pdf(doc), self.bat(doc), self.bat(doc, items=items)
        use_rule(False)
        self.assertEqual(one, (self.pdf(doc), self.bat(doc), self.bat(doc, items=items)))

    # --- réglages d'aide à l'écran -----------------------------------------------------------------------------------
    def test_screen_aids_stay_out_and_it_is_said(self):
        plain, aided = drawing(image()), drawing(image(**AIDS))
        self.assertTrue((pixels(png(plain)) == pixels(png(aided))).all())
        self.assertEqual(self.pdf(plain), self.pdf(aided))
        self.bat(plain)
        self.assertNotIn('rappels', self.got)
        for as_image in (False, True):
            self.bat(aided, as_image=as_image)
            self.assertIn('telle quelle', ' '.join(self.got.get('rappels', [])))

    # --- lots ----------------------------------------------------------------------------------------------------
    def lot(self, doc, fmt='pdf', run=lambda fn, jobs: [fn(*job) for job in jobs], **kw):
        native.write(doc, self.dir / 'a.vdz')
        (self.dir / 'out').mkdir(exist_ok=True)
        with mock.patch.object(batch, '_run_jobs', run):
            got = batch.convert([self.dir / 'a.vdz'], self.dir / 'out', fmt, overwrite=True, **kw)
        self.assertEqual(len(got.done), 1, got)
        return got

    def test_a_batch_in_another_process_is_told_the_rule(self):
        def run(fn, jobs):
            use_rule(True)                               # un autre processus : le réglage d'office
            return [fn(*job) for job in jobs]
        use_rule(False)
        self.lot(drawing(image()), run=run)
        self.assertEqual(painted((self.dir / 'out' / 'a.pdf').read_bytes()), ['S', 'Im0'])

    def test_a_batch_says_the_image_is_written_as_it_is(self):
        self.assertEqual(self.lot(drawing(image(opacite=0.5))).notes, [])
        self.assertIn('telle quelle', str(self.lot(drawing(image(**AIDS))).notes))
        self.assertNotIn('telle quelle', str(self.lot(drawing(image(**AIDS)), 'svg').notes),
                         'aucune image dans un SVG')
        self.assertIn('telle quelle', str(self.lot(drawing(image(**AIDS)), 'svg', proof=True).notes), 'son BAT en a')

    def test_the_command_line_says_it_too(self):
        from vectordrive import vdconvert
        native.write(drawing(image(**AIDS)), self.dir / 'a.vdz')
        self.assertIn('telle quelle', ' '.join(vdconvert.convert(self.dir / 'a.vdz', 'pdf')[1]))
        self.assertNotIn('telle quelle', ' '.join(vdconvert.convert(self.dir / 'a.vdz', 'svg')[1]))


class Window(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        cls.w.show()
        app.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        for d in cls.w.docs:
            d.modified = False
        cls.w.close()
        app.processEvents()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.w.canvas.set_document(drawing(image(lumiere=40)))

    def _back(self):
        self.w.settings.remove('vue/images_dessous')
        self.w.apply_options()

    def export(self, name, only=False):
        from vectordrive.ui.export_dialog import export_items
        items = [it for L in self.w.canvas.doc.layers for it in L.items]
        export_items(self.w, items, str(self.dir / name), {'marge': 0.0, 'dpi': 25.4}, only)
        return (self.dir / name).read_bytes()

    def test_the_option_drives_the_files(self):
        self.addCleanup(self._back)
        self.w.apply_options()
        self.assertEqual(painted(self.export('x.pdf')), ['Im0', 'S'])
        self.w.settings.setValue('vue/images_dessous', False)
        self.w.apply_options()
        self.assertEqual(painted(self.export('x.pdf')), ['S', 'Im0'])

    def test_comparing_and_the_gap_map_never_reach_a_file(self):
        c = self.w.canvas
        self.w.set_image_view(underlay.images(c.doc)[0][1].id, dessus=True)
        before = self.export('a.png'), self.export('a.pdf')
        self.assertTrue(self.w.toggle_image_gap(True, underlay.images(c.doc)[0][1].id))
        self.addCleanup(self.w.toggle_image_gap, False)
        c.image_compare = True
        self.addCleanup(setattr, c, 'image_compare', False)
        self.assertEqual(before, (self.export('a.png'), self.export('a.pdf')))

    def test_the_assistant_is_told_about_its_copy(self):
        import json
        from vectordrive.agent import tools
        with mock.patch.dict(os.environ, {'VECTORDRIVE_ASSISTANT_DIR': str(self.dir / 'assistant')}):
            box = tools.ToolSet(self.w, extended=True)

            def notes(name, fmt):
                return ' '.join(json.loads(box.call('save_copy', {'name': name, 'format': fmt})[0]['text'])
                                .get('notes', []))
            self.assertIn('screen aids', notes('Une', 'pdf'))
            self.assertNotIn('screen aids', notes('Deux', 'vdz'))

    def test_tooltips_no_longer_say_screen_only(self):
        from vectordrive.ui import options
        tip = options.BY_KEY['vue/images_dessous'].tip
        self.assertNotIn('écran seulement', tip)
        self.assertIn('BAT', tip)


if __name__ == '__main__':
    unittest.main()
