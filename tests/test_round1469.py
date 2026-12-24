"""Round « drust » (24/12) : ce que des fichiers écrits par d'autres logiciels perdaient ou déformaient sans le dire —
tableaux de blocs et attributs DXF, `<use>`, `<symbol>`, feuilles de style et objets masqués des SVG, pages tournées des
PDF —, le trait de fermeture perdu à l'enregistrement DXF, et les paniques du moteur natif sur des cotes démesurées."""
import math
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402  (réglages et dossiers isolés)

import ezdxf  # noqa: E402

from vectordrive.core import coons, envelope, geom as G, geom_native, pathbend  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape, Text  # noqa: E402
from vectordrive.io import dxf, dxf_native, pdf, svg  # noqa: E402


def leaves(items):
    for it in items:
        if isinstance(it, Group):
            yield from leaves(it.children)
        else:
            yield it


def shapes(doc):
    return [i for L in doc.layers for i in leaves(L.items)]


def boxes(doc, k=1.0):
    return sorted(tuple(round(v / k, 3) + 0.0 for v in i.bbox()) for i in shapes(doc) if isinstance(i, Shape))


class Folder(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = pathlib.Path(d.name)


class TestDxf(Folder):
    def written(self, path, native):
        f = self.dir / 'x.dxf'
        doc = Document(layers=[Layer(name='A', items=[Shape(path=path)])])
        with mock.patch.object(dxf_native, 'KIT', dxf_native.KIT if native else None):
            dxf.write(doc, f)
        return f

    def test_implicit_closing_segment_is_kept(self):
        """Contour fermé dont le dernier point n'est pas le départ : la polyligne écrite est fermée."""
        open_end = G.Contour([G.Line((0, 0), (30, 0)), G.Line((30, 0), (30, 40))], True)
        back = G.Contour([G.Line((0, 0), (30, 0)), G.Line((30, 0), (30, 40)), G.Line((30, 40), (0, 0))], True)
        for native in (True, False):
            for c in (open_end, back):
                with self.subTest(native=native, points=len(c.segments)):
                    f = self.written(G.Path([c]), native)
                    e, = ezdxf.readfile(f).modelspace().query('LWPOLYLINE')
                    self.assertTrue(e.closed)
                    self.assertEqual(len(e), 3)
                    got, = shapes(dxf.read(f))
                    self.assertAlmostEqual(got.path.length(), 120.0, places=9)

    def test_open_contour_stays_open(self):
        c = G.Contour([G.Line((0, 0), (30, 0)), G.Line((30, 0), (30, 40))], False)
        for native in (True, False):
            e, = ezdxf.readfile(self.written(G.Path([c]), native)).modelspace().query('LWPOLYLINE')
            self.assertFalse(e.closed)
            self.assertEqual(len(e), 3)

    def block(self, **attribs):
        d = ezdxf.new()
        b = d.blocks.new('PIECE')
        b.add_circle((0, 0), 5)
        b.add_attdef('REF', (0, 10), dxfattribs={'height': 3})
        return d, d.modelspace().add_blockref('PIECE', (100, 50), dxfattribs=attribs)

    def read(self, d):
        d.saveas(self.dir / 'b.dxf')
        return dxf.read(self.dir / 'b.dxf')

    def test_block_array_gives_every_copy(self):
        d, _e = self.block(column_count=3, row_count=2, column_spacing=20, row_spacing=30)
        got = boxes(self.read(d))
        self.assertEqual(got, sorted((95.0 + 20 * i, 45.0 + 30 * j, 105.0 + 20 * i, 55.0 + 30 * j)
                                     for i in range(3) for j in range(2)))

    def test_turned_block_array(self):
        d, _e = self.block(column_count=2, column_spacing=20, rotation=90)
        self.assertEqual(boxes(self.read(d)), [(95.0, 45.0, 105.0, 55.0), (95.0, 65.0, 105.0, 75.0)])

    def test_block_array_is_bounded_and_said(self):
        d, _e = self.block(column_count=30, row_count=30, column_spacing=20, row_spacing=30)
        with mock.patch.object(dxf, 'INSERT_MAX', 50):
            doc = self.read(d)
        self.assertEqual(len(shapes(doc)), 51)
        self.assertIn('dessin partiel', doc.report[0])

    def test_filled_attributes_are_read(self):
        d, e = self.block()
        e.add_attrib('REF', 'Repère 12', (100, 60), dxfattribs={'height': 3})
        e.add_attrib('CACHE', 'secret', (100, 70), dxfattribs={'height': 3, 'flags': 1})
        t, = [i for i in shapes(self.read(d)) if isinstance(i, Text)]
        self.assertEqual((t.text, t.matrix.e, t.matrix.f), ('Repère 12', 100.0, 60.0))


HEAD = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" '
        'height="100mm" viewBox="0 0 100 100">%s</svg>')
KEPT = '<rect x="1" y="1" width="1" height="1"/>'
KEPT_BOX = (1, 98, 2, 99)


class TestSvg(unittest.TestCase):
    def check(self, body, *want):
        self.assertEqual(boxes(svg.read_data((HEAD % body).encode())), sorted(tuple(map(float, w)) for w in want), body)

    def test_reused_group_keeps_its_transform(self):
        self.check('<defs><g id="a" transform="translate(3,3)"><rect width="5" height="5"/></g></defs>'
                   '<use href="#a" x="10"/>', (13, 92, 18, 97))

    def test_symbol_and_inner_svg_at_their_size(self):
        self.check('<symbol id="s" viewBox="0 0 10 10"><rect width="10" height="10"/></symbol>'
                   '<use href="#s" x="10" y="10" width="20" height="20"/>', (10, 70, 30, 90))
        self.check('<svg x="10" y="10" width="50" height="50" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>',
                   (10, 40, 60, 90))

    def test_hidden_objects_stay_out(self):
        self.check('<g visibility="hidden"><rect width="5" height="5"/>'
                   '<rect visibility="visible" x="1" y="1" width="1" height="1"/></g>', KEPT_BOX)
        for sheet, mark in (('.h{display:none}', 'class="k h"'), ('#h,p{display:none}', 'id="h"'),
                            ('/* x */ rect.h{visibility:hidden}', 'class="h"')):
            self.check(f'<style>{sheet}</style><rect {mark} width="5" height="5"/>{KEPT}', KEPT_BOX)

    def test_most_precise_rule_wins(self):
        self.check('<style>.a.b{display:inline} .a{display:none}</style><rect class="a b" x="1" y="1" width="1" '
                   'height="1"/>', KEPT_BOX)

    def test_colours_of_a_style_sheet_give_the_tools(self):
        body = ('<style>.r{fill:#ff0000}.b{fill:#0000ff}</style><rect class="r" width="5" height="5"/>'
                '<rect class="b" x="9" width="5" height="5"/>')
        a, b = shapes(svg.read_data((HEAD % body).encode()))
        self.assertNotEqual(a.tool, b.tool)

    def test_lengths_with_units(self):
        self.check('<rect x="10%" y="10%" width="50%" height="20%"/>', (10, 70, 60, 90))
        self.check('<rect width="96px" height="1in"/>', (0, 4, 96, 100))
        self.check('<ellipse cx="50" cy="50" rx="10"/>', (40, 40, 60, 60))
        self.check('<rect width="10" height="10" style="transform:translate(5px,5px)"/>', (5, 85, 15, 95))

    def test_view_box_is_not_stretched(self):
        for more, want in (('', (50.0, 0.0, 150.0, 100.0)), ('preserveAspectRatio="none"', (0.0, 0.0, 200.0, 100.0)),
                           ('preserveAspectRatio="xMinYMid"', (0.0, 0.0, 100.0, 100.0))):
            raw = (f'<svg xmlns="http://www.w3.org/2000/svg" width="200mm" height="100mm" viewBox="0 0 10 10" {more}>'
                   '<rect width="10" height="10"/></svg>')
            self.assertEqual(boxes(svg.read_data(raw.encode())), [want], more)

    def test_text_font_size_from_its_group(self):
        a, = shapes(svg.read_data((HEAD % '<text font-size="20">A</text>').encode()))
        b, = shapes(svg.read_data((HEAD % '<g font-size="20" text-anchor="middle"><text>A</text></g>').encode()))
        self.assertEqual((a.size, b.align), (b.size, 'center'))


class TestPdf(Folder):
    def page(self, more: bytes):
        body = b'10 20 30 5 re S'
        objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 200] /Contents 4 0 R ' + more + b' >>',
                b'<< /Length %d >>\nstream\n' % len(body) + body + b'\nendstream']
        out, at = b'%PDF-1.4\n', []
        for k, o in enumerate(objs, 1):
            at.append(len(out))
            out += b'%d 0 obj\n' % k + o + b'\nendobj\n'
        start = len(out)
        out += b'xref\n0 5\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % a for a in at)
        f = self.dir / 'p.pdf'
        f.write_bytes(out + b'trailer << /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF' % start)
        return boxes(pdf.read(f), 25.4 / 72)

    def test_turned_page_as_shown_by_a_reader(self):
        for turn, want in ((b'0', (10, 20, 40, 25)), (b'90', (20, 60, 25, 90)), (b'180', (60, 175, 90, 180)),
                           (b'270', (175, 10, 180, 40)), (b'-90', (175, 10, 180, 40)), (b'(x)', (10, 20, 40, 25))):
            self.assertEqual(self.page(b'/Rotate ' + turn), [tuple(map(float, want))], turn)

    def test_true_size_of_a_large_page(self):
        self.assertEqual(self.page(b'/UserUnit 2'), [(20.0, 40.0, 80.0, 50.0)])
        self.assertEqual(self.page(b'/UserUnit -1'), [(10.0, 20.0, 40.0, 25.0)])


@unittest.skipIf(geom_native.KIT is None, 'moteur natif absent : repli Python')
class TestNoPanic(unittest.TestCase):
    """Une panique du moteur natif n'est pas une `Exception` : elle traversait les garde-fous de l'application."""

    def outcome(self, fn, native):
        with mock.patch.object(geom_native, 'KIT', geom_native.KIT if native else None):
            try:
                return [[v for p in s.controls() for v in p] for c in fn().contours for s in c.segments]
            except Exception as ex:                      # noqa: BLE001 — la même que le code Python
                return type(ex).__name__

    def same(self, fn):
        a, b = self.outcome(fn, True), self.outcome(fn, False)
        self.assertEqual(repr(a), repr(b))

    def test_undefined_box(self):
        """Boîte sans largeur définie (objet aux coordonnées NaN ou infinies) : pas d'index hors du guide ou du côté.
        (Des nombres à virgule partout : le moteur natif laisse les entiers au code Python.)"""
        guide = pathbend.Guide(G.Contour([G.Conic((0.0, 0.0), (0.0, 50.0), (80.0, 0.0), 0.0)], True))
        sides = [[(0.0, 0.0), (0.5, 0.1), (1.0, 0.0)], [(1.0, 0.0), (1.0, 1.0)], [(1.0, 1.0), (0.0, 1.0)],
                 [(0.0, 1.0), (0.0, 0.0)]]
        for seg in (G.Cubic((0.0, 48.0), (20.0, 0.0), (0.0, 48.0), (5.0, 35.0)), G.Line((0.0, 0.0), (8.0, 1.0))):
            p = G.Path([G.Contour([seg], False)])
            for box in ((math.nan, -40.0, -4.0, 2.0), (-77.0, 1e5, math.inf, 73.0), (0.0, 0.0, 10.0, 10.0)):
                for turn in range(4):
                    with self.subTest(what='coons', seg=type(seg).__name__, box=box, turn=turn):
                        self.same(lambda: envelope.map_path(p, coons.mapping(sides, turn, box), 5.0))
                for align in pathbend.ALIGNS:
                    with self.subTest(what='courber', seg=type(seg).__name__, box=box, align=align):
                        spec = pathbend.BendSpec(align=align)
                        self.same(lambda: pathbend.bend_path(p, pathbend.mapping(guide, spec, box, 0, 0.5), 0.5, 5.0))


if __name__ == '__main__':
    unittest.main()
