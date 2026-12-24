"""Round 1486 (24/12, « invest debug improve ») : défauts des fichiers qui entrent et sortent."""
import math
import os
import pathlib
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

import vectordrive.vdconvert as VC
from vectordrive.core import variables as V
from vectordrive.core.document import Document, Group, Image, Layer, Shape
from vectordrive.core.geom import Affine, Path, circle, rect
from vectordrive.io import batch, colors, postscript, registry, svg

HEAD = b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 100 100\n%%EndComments\n%%EndProlog\n'
END = b'\nshowpage\n%%EOF\n'
MM = 25.4 / 72
SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" ' \
      'height="100mm" viewBox="0 0 100 100">'


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


def png(w=20, h=10) -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice
    q = QImage(w, h, QImage.Format.Format_RGB32)
    q.fill(QColor('red'))
    b = QBuffer()
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    q.save(b, 'PNG')
    return bytes(b.data())


def many(n=40) -> Document:
    return Document(layers=[Layer(name='a', items=[Shape(path=Path([circle((20 * i, 0), 8)])) for i in range(n)])])


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def put(self, name, data) -> pathlib.Path:
        p = self.dir / name
        p.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
        return p


class TestPostScript(unittest.TestCase):
    def read(self, body: bytes, head=HEAD):
        items, report = postscript.read_bytes(head + body + END)
        return [tuple(v / MM for v in it.path.bbox()) for it in items], items, report

    def test_sums_are_done(self):
        for body, box in ((b'1 2 add 0 moveto 5 5 lineto stroke', (3, 0, 5, 5)),
                          (b'20 dup moveto 50 60 lineto stroke', (20, 20, 50, 60)),
                          (b'10 20 exch moveto 50 60 lineto stroke', (20, 10, 50, 60)),
                          (b'/x 20 def x 10 moveto x neg 50 lineto stroke', (-20, 10, 20, 50)),
                          (b'2 4 mul 2 div dup scale 0 0 moveto 5 5 lineto stroke', (0, 0, 20, 20))):
            boxes, _items, report = self.read(body)
            self.assertEqual(len(boxes), 1, body)
            for a, b in zip(boxes[0], box):
                self.assertAlmostEqual(a, b, 6, body)
            self.assertEqual(report, [], body)

    def test_units_of_the_prologue(self):
        head = b'%!PS-Adobe-3.0 EPSF-3.0\n%%EndComments\n/mm {72 25.4 div mul} bind def\n/marge 5 def\n%%EndProlog\n'
        boxes, items, report = self.read(b'marge mm 0 moveto 15 mm 30 mm lineto stroke', head)
        self.assertEqual(report, [])
        for a, b in zip(items[0].path.bbox(), (5, 0, 15, 30)):
            self.assertAlmostEqual(a, b, 6)

    def test_what_is_not_computed_is_said(self):
        for body in (b'16#A 10 moveto 30 30 lineto stroke', b'true {0 0 moveto 5 5 lineto stroke} if',
                     b'10 sqrt dup scale 0 0 moveto 5 5 lineto stroke'):
            self.assertIn('à comparer', ' '.join(self.read(body)[2]), body)

    def test_a_name_given_another_value(self):
        self.assertTrue(self.read(b'/x 20 def /x 30 sin def x 10 moveto 50 50 lineto stroke')[2])

    def test_rounded_corner(self):
        for op, rest in ((b'arct', b''), (b'arcto', b' pop pop pop pop')):
            _b, items, report = self.read(b'10 10 moveto 60 10 60 60 10 ' + op + rest + b' 60 50 lineto stroke')
            self.assertEqual(report, [])
            pts = [p for poly in (c.flatten(1e-4) for c in items[0].path.contours) for p in poly]
            on = [p for p in pts if p[0] / MM > 50.001 and p[1] / MM < 19.999]
            self.assertGreater(len(on), 5)
            for x, y in on:
                self.assertAlmostEqual(math.hypot(x / MM - 50, y / MM - 20), 10, 2)
            self.assertAlmostEqual(items[0].path.contours[0].end[1] / MM, 50, 6)

    def test_colors(self):
        for body, color in ((b'0.6 1 1 sethsbcolor 1 1 moveto 3 3 lineto stroke', '#0066ff'),
                            (b'/DeviceRGB setcolorspace 0 0 1 setcolor 1 1 moveto 3 3 lineto stroke', '#0000ff'),
                            (b'0 1 1 0 (Rouge) 0 x 1 1 m 3 3 l 4 0 l f', '#ff0000'),
                            (b'0 1 1 0 (Rouge) 0 X 1 1 m 3 3 l 4 0 l S', '#ff0000')):
            self.assertEqual(self.read(body)[1][0].extra['_color'], color, body)


class TestCutFiles(Folder):
    def test_partial_drawing_is_said(self):
        for ext in ('dxf', 'eps', 'plt', 'step'):
            p = self.dir / f'x.{ext}'
            registry.save_document(many(), p)
            raw = p.read_bytes()
            self.assertNotIn('coupé', ' '.join(registry.open_document(p).report), ext)
            at = raw.rfind(b'OBJECTS') if ext == 'dxf' else len(raw) // 2
            q = self.put(f'c.{ext}', raw[:at])
            doc = registry.open_document(q)
            self.assertTrue(any(doc.iter_leaves()), ext)
            self.assertIn('coupé', doc.report[0], ext)

    def test_nothing_left(self):
        registry.save_document(many(), self.dir / 'x.dxf')
        for name, data in (('c.dxf', (self.dir / 'x.dxf').read_bytes()[:900]), ('c.eps', HEAD + b'gsave 10 10'),
                           ('c.svg', SVG + '<path d="M0 0L5')):
            with self.assertRaisesRegex(ValueError, 'incomplet', msg=name):
                registry.open_document(self.put(name, data))

    def test_a_whole_eps_without_eof(self):
        self.assertEqual(postscript.read_bytes(HEAD + b'1 1 moveto 3 3 lineto stroke\n')[1], [])

    def test_empty_drawing_is_said(self):
        for name, data in (('v.svg', SVG + '</svg>'), ('v.eps', HEAD + END)):
            self.assertIn('ni tracé', ' '.join(registry.open_document(self.put(name, data)).report), name)

    def test_pictures(self):
        q = QImage(120, 90, QImage.Format.Format_RGB32)
        for y in range(90):
            for x in range(120):
                q.setPixelColor(x, y, QColor(x * 2, y * 2, (x * y) % 255))
        for ext in ('jpg', 'bmp'):
            p = self.dir / f'x.{ext}'
            q.save(str(p))
            self.assertNotIn('coupée', ' '.join(registry.open_document(p).report))
            c = self.put(f'c.{ext}', p.read_bytes()[:-1500])
            self.assertIn('coupée', ' '.join(registry.open_document(c).report), ext)


class TestPictures(Folder):
    def jpeg(self, name, dpi, orientation=1) -> pathlib.Path:
        """Un JPEG de 200 × 100 dont seul l'EXIF donne la résolution."""
        q = QImage(200, 100, QImage.Format.Format_RGB32)
        q.fill(QColor('red'))
        q.save(str(self.dir / 'n.jpg'))
        raw = (self.dir / 'n.jpg').read_bytes()
        size = struct.unpack('>H', raw[4:6])[0]
        self.assertEqual(raw[2:4], b'\xff\xe0')
        x, y = dpi
        at = 8 + 2 + 4 * 12 + 4
        tiff = b'II*\0' + struct.pack('<IH', 8, 4) + struct.pack('<HHII', 0x112, 3, 1, orientation) \
            + struct.pack('<HHII', 0x11A, 5, 1, at) + struct.pack('<HHII', 0x11B, 5, 1, at + 8) \
            + struct.pack('<HHII', 0x128, 3, 1, 2) + struct.pack('<I', 0) + struct.pack('<IIII', x, 1, y, 1)
        body = b'Exif\0\0' + tiff
        return self.put(name, raw[:2] + b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body + raw[4 + size:])

    def size(self, p):
        x0, y0, x1, y1 = registry.open_document(p).bbox()
        return round(x1 - x0, 1), round(y1 - y0, 1)

    def test_resolution_of_the_exif(self):
        self.assertEqual(self.size(self.jpeg('a.jpg', (300, 300))), (16.9, 8.5))
        self.assertEqual(self.size(self.jpeg('b.jpg', (72, 72))), (52.9, 26.5), '72 : inconnue')

    def test_it_turns_with_the_picture(self):
        self.assertEqual(self.size(self.jpeg('a.jpg', (400, 100), 6)), (25.4, 12.7))

    def test_pages_of_a_tiff(self):
        def page(at, following):                             # 1 × 1 px, gris 8 bits, sans compression
            tags = ((256, 3, 1, 1), (257, 3, 1, 1), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (273, 4, 1, 8),
                    (277, 3, 1, 1), (278, 3, 1, 1), (279, 4, 1, 1))
            return struct.pack('<H', len(tags)) + b''.join(struct.pack('<HHII', *t) for t in tags) + \
                struct.pack('<I', following)
        n = len(page(0, 0))
        p = self.put('p.tif', b'II*\0' + struct.pack('<I', 10) + b'\x80\0' + page(10, 10 + n) + page(10 + n, 0))
        self.assertIn('2 pages', ' '.join(registry.open_document(p).report))


class TestSvg(Folder):
    def test_a_layer_name_never_breaks_the_file(self):
        doc = Document(layers=[Layer(name='Gravé\x0b & <1>\x00', items=[Shape(path=Path([rect(0, 0, 5, 5)]))])])
        text = svg.to_string(doc)
        self.assertIsNotNone(ET.fromstring(text))
        self.assertEqual(svg.read_data(text.encode()).layers[0].name, 'Gravé & <1>')

    def test_holes_stay_open_elsewhere(self):
        from PySide6.QtCore import QByteArray
        from PySide6.QtSvg import QSvgRenderer
        s = Shape(path=Path([rect(0, 0, 40, 40), rect(10, 10, 20, 20)]))     # même sens
        s.filled = True
        q = QImage(40, 40, QImage.Format.Format_RGB32)
        q.fill(QColor('white'))
        p = QPainter(q)
        QSvgRenderer(QByteArray(svg.to_string(Document(layers=[Layer(name='a', items=[s])])).encode())).render(p)
        p.end()
        self.assertEqual(q.pixelColor(20, 20).name(), '#ffffff')
        self.assertNotEqual(q.pixelColor(4, 20).name(), '#ffffff')

    def test_what_is_left_out_is_said(self):
        for body, word in (('<image width="5" height="5" xlink:href="a.png"/>', 'image'),
                           ('<text><textPath xlink:href="#p">Abc</textPath></text>', 'texte'),
                           ('<use xlink:href="#absent"/>', 'absent'),
                           ('<g clip-path="url(#c)"><circle r="5"/></g>', 'détourage'),
                           ('<text y="9"><tspan x="1" y="9">A</tspan><tspan x="60" y="9">B</tspan></text>', 'place'),
                           ('<text x="1 9 30" y="9">ABC</text>', 'place')):
            report = svg.read_data(f'{SVG}<rect width="9" height="9"/>{body}</svg>'.encode()).report
            self.assertIn(word, ' '.join(report), body)

    def test_an_ordinary_text_has_no_remark(self):
        for body in ('<text x="1" y="9">A<tspan font-weight="bold">B</tspan></text>',
                     '<text x="1" y="9"><tspan x="1" y="9">A</tspan><tspan x="1" y="19">B</tspan></text>',
                     '<text x="1" y="9"><tspan x="1" dy="0">A</tspan><tspan x="1" dy="9">B</tspan></text>'):
            self.assertNotIn('place', ' '.join(svg.read_data(f'{SVG}{body}</svg>'.encode()).report), body)

    def test_colors(self):
        for text, want in (('crimson', '#dc143c'), ('RebeccaPurple', '#663399'), ('#f00f', '#ff0000'),
                           ('hsl(120, 100%, 50%)', '#00ff00'), ('hsl(240deg 100% 25%)', '#000080'), ('nimporte', None)):
            self.assertEqual(colors.parse_css(text), want, text)


class TestHpgl(Folder):
    def test_language_given_by_the_driver(self):
        p = self.put('a.plt', '\x1b%-12345X@PJL SET RESOLUTION=600\r\n@PJL ENTER LANGUAGE=HPGL2\r\nIN;SP1;PU0,0;'
                              'PD400,0;PU;\x1b%-12345X')
        self.assertEqual([round(v, 3) for v in registry.open_document(p).bbox()], [0, 0, 10, 0])


class TestWritten(Folder):
    def drawing(self):
        im = Image(data=png(), fmt='png', matrix=Affine(20, 0, 0, 10, 0, 50))
        return Document(layers=[Layer(name='a', items=[Shape(path=Path([rect(0, 0, 5, 5)])), Group(children=[im])])])

    def test_pictures_left_out_are_said(self):
        for ext, said in (('svg', True), ('eps', True), ('dxf', True), ('pdf', False), ('vdz', False)):
            doc = self.drawing()
            registry.save_document(doc, self.dir / f'a.{ext}')
            self.assertEqual('image' in ' '.join(doc.report), said, ext)
        doc = self.drawing()
        doc.layers[0].items[1].visible = False
        registry.save_document(doc, self.dir / 'b.svg')
        self.assertEqual(doc.report, [])

    def test_title_of_a_pdf(self):
        from pypdf import PdfReader
        for name in ('Plaque été œuvre', 'plaque 12'):
            registry.save_document(many(1), self.dir / f'{name}.pdf')
            self.assertEqual(PdfReader(str(self.dir / f'{name}.pdf')).metadata.title, name)

    def test_the_original_is_never_overwritten(self):
        src = self.put('é.svg', SVG + '<text x="1" y="9">A</text></svg>')
        before = src.read_bytes()
        dest, _n = VC.convert(src, 'svg', keep=False)
        self.assertEqual((src.read_bytes(), dest.name), (before, 'é (2).svg'))
        import VectorDrive
        with mock.patch('builtins.print'), mock.patch('vectordrive.plugins.load'):
            VectorDrive.convert(str(src), 'svg', None)
        self.assertEqual(src.read_bytes(), before)
        self.assertTrue((self.dir / 'é (3).svg').exists())

    def test_a_batch_keeps_its_own_drawings(self):
        svg.write(many(2), self.dir / 'p.svg')
        registry.save_document(many(1), self.dir / 'p.dxf')
        before = (self.dir / 'p.svg').read_bytes()
        res = batch.convert([self.dir / 'p.dxf', self.dir / 'p.svg'], self.dir, 'svg', overwrite=True)
        self.assertEqual((self.dir / 'p.svg').read_bytes(), before)
        self.assertEqual((len(res.done), len(res.skipped)), (0, 2))
        self.assertIn('écraserait', res.skipped[0][1])

    def test_a_batch_says_what_was_left_out(self):
        src = self.put('a.svg', SVG + '<rect width="9" height="9"/><image width="5" height="5" href="x"/></svg>')
        res = batch.convert([src], self.dir / 'out', 'dxf')
        self.assertIn('image', res.notes[0][1])

    def test_export_shows_the_remark(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        try:
            w.canvas.set_document(self.drawing())
            path = str(self.dir / 'e.svg')
            with mock.patch('vectordrive.ui.mainwin.export.QFileDialog.getSaveFileName', return_value=(path, '')):
                w.export_whole_dialog()
            self.assertIn('image', w.statusBar().currentMessage())
            from vectordrive.ui import export_dialog
            left = export_dialog.export_items(w, list(w.canvas.doc.layers[0].items), path)
            self.assertIn('image', ' '.join(left))
        finally:
            w.modified = False
            w.close()


class TestData(unittest.TestCase):
    def rows(self, text, **k):
        t = V.parse_data(text, **k)
        return t.names, t.rows

    def test_a_cell_on_several_lines(self):
        self.assertEqual(self.rows('Nom;Adresse\r\nDupont;"1 rue\nParis"\r\nDurand;x\r\n'),
                         (['Nom', 'Adresse'], [['Dupont', '1 rue\nParis'], ['Durand', 'x']]))

    def test_a_lone_quote_keeps_the_rest(self):
        self.assertEqual(len(self.rows('Nom;N\n"Dupont;1\nDurand;2\nMartin;3\n')[1]), 3)
        self.assertEqual(self.rows('Nom;N\n5" pipe;1\n6" pipe;2\n')[1], [['5" pipe', '1'], ['6" pipe', '2']])

    def test_commas_inside_the_columns(self):
        self.assertEqual(self.rows('Nom;Adresse, ville, pays\nA;1, P, F\n'),
                         (['Nom', 'Adresse, ville, pays'], [['A', '1, P, F']]))
        self.assertEqual(self.rows('a,b\n1,2\n')[1], [['1', '2']])

    def test_note_for_excel_and_empty_rows(self):
        self.assertEqual(self.rows('sep=;\r\nNom;N\r\nA;1\r\n;\r\n;;\r\n'), (['Nom', 'N'], [['A', '1']]))

    def test_marks_inside_a_text(self):
        self.assertEqual(self.rows('Nom;N\nA\x0bB;1\n')[1], [['A\x0bB', '1']])


if __name__ == '__main__':
    unittest.main()
