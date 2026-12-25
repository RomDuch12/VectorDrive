"""Round 1489 (25/12, « invest debug improve ») : page des fichiers écrits, SVG tel qu'on le voit, pièces maillées
et IGES, faces 3D vers calques 2D."""
import math
import os
import pathlib
import re
import tempfile
import unittest
import zipfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import shapely
from PySide6.QtWidgets import QApplication

from tests.test_round777 import Ent, build, line, plane_patch
from vectordrive.core import face2d, faces3d
from vectordrive.core.document import Document, Group, Layer, Plate, Shape
from vectordrive.core.geom import Path, rect
from vectordrive.io import (hpgl, iges, iges_write, mesh3d, mesh_exchange, model3d, pdf, postscript, raster, registry,
                            svg)

SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" ' \
      'height="100mm" viewBox="0 0 100 100">'


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


def box(x, y, w=10, h=10, **k) -> Shape:
    return Shape(path=Path([rect(x, y, w, h)]), **k)


def shown(d) -> list:
    return list(d.iter_leaves(visible_only=True))


def read(body, head=SVG):
    return svg.read_data(f'{head}{body}</svg>'.encode())


def polygon(path):
    """Surface pair-impair du tracé, refaite par shapely (y vers le haut, page de 100)."""
    out = shapely.Polygon()
    for c in path.contours:
        out = out.symmetric_difference(shapely.Polygon(c.flatten(0.0005)).buffer(0))
    return out


def cuboid(o=(0, 0, 0), s=(10, 20, 5)):
    P = np.array([[x, y, z] for x in (0, 1.) for y in (0, 1.) for z in (0, 1.)])
    F = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]     # vers le dehors
    T = np.array([P[[a, b, c]] for q in F for a, b, c in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))])
    return T * np.array(s) + np.array(o)


def volume(T):
    return float(np.einsum('ij,ij->', T[:, 0], np.cross(T[:, 1], T[:, 2]))) / 6


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)


class TestPage(Folder):
    def hidden_layer(self):
        return Document(layers=[Layer(name='vu', items=[box(0, 0, 40, 20)]),
                                Layer(name='cache', visible=False, items=[box(500, 500)])])

    def hidden_member(self):
        it = box(300, 300)
        it.visible = False
        return Document(layers=[Layer(name='vu', items=[box(0, 0, 40, 20), Group(children=[Group(children=[it])])])])

    def test_only_what_is_seen(self):
        for d in (self.hidden_layer(), self.hidden_member()):
            svg.write(d, self.dir / 'a.svg')
            self.assertIn('width="40mm" height="20mm"', (self.dir / 'a.svg').read_text('utf-8'))
            pdf.write(d, self.dir / 'a.pdf', margin_mm=0)
            w, h = re.search(rb'MediaBox \[0 0 ([\d.]+) ([\d.]+)', (self.dir / 'a.pdf').read_bytes()).groups()
            self.assertAlmostEqual(float(w) * 25.4 / 72, 40, 2)
            self.assertAlmostEqual(float(h) * 25.4 / 72, 20, 2)
            postscript.write(d, self.dir / 'a.eps')
            w, h = re.search(r'HiResBoundingBox: 0 0 (\S+) (\S+)', (self.dir / 'a.eps').read_text('latin-1')).groups()
            self.assertAlmostEqual(float(w) * 25.4 / 72, 40, 2)
            im = raster.render(d, raster.RasterSpec(dpi=25.4, margin=0))
            self.assertEqual((im.width(), im.height()), (40, 20))

    def test_the_drawing_comes_back_in_place(self):
        d = self.hidden_layer()
        d.layers[1].items = [box(-500, -500)]
        svg.write(d, self.dir / 'a.svg')
        for a, b in zip(svg.read(self.dir / 'a.svg').bbox(), (0, 0, 40, 20)):
            self.assertAlmostEqual(a, b, 4)

    def test_hpgl_origin(self):
        d = self.hidden_member()
        d.layers[0].items[1].children[0].children[0].path = Path([rect(-300, -300, 5, 5)])
        self.assertIn('PU0,0;', hpgl.write_text(d)[0])

    def test_unchanged_otherwise(self):
        d = Document(layers=[Layer(name='a', items=[box(5, 5)])], plate=Plate(x=-10, y=0, width=100, height=50))
        self.assertEqual(d.page_box(), d.bbox(include_plate=True))
        self.assertEqual(d.page_box(include_plate=False), d.bbox())
        d.layers[0].visible = False                      # rien à voir : le dessin entier, comme avant
        self.assertEqual(d.page_box(include_plate=False), d.bbox())

    def test_iges_leaves_hidden_objects_out(self):
        self.assertEqual(iges_write.to_string(self.hidden_member())[1], 1)


class TestSvg(unittest.TestCase):
    def test_current_color(self):
        d = read('<g color="red"><path d="M0 0h10v10z" fill="none" stroke="currentColor"/></g>'
                 '<path d="M20 0h10v10z" style="color:#00f;fill:currentColor"/>')
        self.assertEqual([d.item_color(it) for it in shown(d)], ['#ff0000', '#0000ff'])

    def test_invisible_shapes_are_put_aside(self):
        d = read('<path stroke="none" d="M0 0h24v24H0z" fill="none"/><path d="M5 5h10" stroke="black"/>')
        self.assertEqual(len(shown(d)), 1)
        self.assertEqual(len(list(d.iter_leaves())), 2)
        self.assertIn('invisible', ' '.join(d.report))
        self.assertFalse(any(it.extra for it in d.iter_leaves()))

    def test_kept_when_in_doubt(self):
        frame = '<rect width="9" height="9" fill="none"/>'
        self.assertEqual(len(shown(read(frame))), 1)     # tout le dessin est ainsi
        d = read('<style>g rect{stroke:red}</style><g>' + frame + '</g><path d="M5 5h10" stroke="black"/>')
        self.assertEqual(len(shown(d)), 2)               # une règle de style non lue

    def test_a_damaged_path_does_not_refuse_the_file(self):
        d = read('<path d="M0 0L10 10 20 0L30 zz"/><path d="M1 1C2 2 3"/><rect x="50" width="5" height="5"/>')
        boxes = [tuple(round(v, 6) for v in it.bbox()) for it in shown(d)]
        self.assertIn((0, 90, 20, 100), boxes)
        self.assertIn((50, 95, 55, 100), boxes)
        self.assertIn('2 tracé(s) abîmé(s)', ' '.join(d.report))

    def test_switch_shows_one_branch(self):
        d = read('<switch><foreignObject width="9" height="9"/><rect width="5" height="5"/>'
                 '<rect x="50" width="5" height="5"/></switch>')
        self.assertEqual([tuple(it.bbox()) for it in shown(d)], [(0, 95, 5, 100)])
        self.assertEqual(d.report, [])
        d = read('<switch><rect systemLanguage="de" width="1" height="1"/><rect systemLanguage="fr-FR,en" width="2" '
                 'height="2"/><rect width="3" height="3"/></switch>')
        self.assertEqual([round(it.bbox()[2]) for it in shown(d)], [2])

    def marks(self, attrs, body, **k):
        shape = '<path d="M0 0L10 5L0 10z"/>'
        d = read(f'<defs><marker id="m" {attrs}>{k.get("shape", shape)}</marker></defs>{body}')
        return d, [tuple(round(v, 4) for v in it.bbox()) for it in shown(d)[1:]]

    def test_arrows(self):
        attrs = 'viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto"'
        _d, got = self.marks(attrs, '<path d="M10 50H60" stroke="black" marker-end="url(#m)"/>')
        self.assertEqual(got, [(54, 47, 60, 53)])        # la pointe au bout du trait
        _d, got = self.marks(attrs, '<path d="M10 50V80" stroke="black" stroke-width="2" marker-end="url(#m)"/>')
        self.assertEqual(got, [(4, 20, 16, 32)])         # tournée vers le bas, deux fois plus grande
        _d, got = self.marks(attrs.replace('auto', 'auto-start-reverse'),
                             '<line x1="10" y1="50" x2="60" y2="50" stroke="red" style="marker:url(#m)"/>')
        self.assertEqual(got, [(10, 47, 16, 53), (54, 47, 60, 53)])
        d, got = self.marks('refX="1" refY="1" markerUnits="userSpaceOnUse"',
                            '<polyline points="10,10 20,10 20,20 30,20" fill="none" stroke="red" stroke-width="3" '
                            'marker-mid="url(#m)"/>', shape='<circle cx="1" cy="1" r="1" fill="context-stroke"/>')
        self.assertEqual(got, [(19, 89, 21, 91), (19, 79, 21, 81)])
        self.assertEqual({d.item_color(it) for it in shown(d)}, {'#ff0000'})

    def test_clipping(self):
        head = '<clipPath id="c"><circle cx="50" cy="50" r="20"/></clipPath>'
        d = read(head + '<g clip-path="url(#c)"><rect x="45" y="45" width="10" height="10"/>'
                 '<rect x="40" y="40" width="60" height="10"/><rect x="80" y="80" width="5" height="5"/></g>')
        a, b = shown(d)
        self.assertEqual(tuple(round(v, 6) for v in a.bbox()), (45, 45, 55, 55))
        want = shapely.Point(50, 50).buffer(20, 512).intersection(shapely.box(40, 50, 100, 60))
        self.assertLess(polygon(b.path).symmetric_difference(want).area, 0.01)
        self.assertEqual(d.report, [])

    def test_clipping_moved_nested_and_in_a_copy(self):
        d = read('<clipPath id="c"><rect width="20" height="20"/></clipPath><clipPath id="e"><rect x="10" width="99" '
                 'height="99"/></clipPath><defs><g id="g" clip-path="url(#c)"><rect width="40" height="5"/></g></defs>'
                 '<g transform="translate(30 30)" clip-path="url(#e)"><use xlink:href="#g"/></g>')
        self.assertEqual([tuple(round(v, 5) for v in it.bbox()) for it in shown(d)], [(40, 65, 50, 70)])

    def test_strokes_that_overflow_are_said(self):
        head = '<clipPath id="c"><rect width="20" height="20"/></clipPath>'
        d = read(head + '<path clip-path="url(#c)" d="M0 15H90" stroke="red"/><path clip-path="url(#c)" '
                 'd="M50 50H90" stroke="red"/>')
        self.assertEqual([round(it.bbox()[2]) for it in shown(d)], [90])
        self.assertIn('dépassant', ' '.join(d.report))

    def test_what_cannot_be_followed_is_said(self):
        for clip in ('', '<clipPath id="c"><text>A</text></clipPath>',
                     '<clipPath id="c" clipPathUnits="objectBoundingBox"><rect width="1" height="1"/></clipPath>'):
            d = read(clip + '<g clip-path="url(#c)"><rect width="50" height="5"/></g>')
            self.assertEqual(len(shown(d)), 1)
            self.assertIn('détourage', ' '.join(d.report))


class TestMeshes(Folder):
    def test_inside_out_part(self):
        T = np.concatenate([cuboid(), cuboid((0, 0, 5), (4, 4, 3))])
        self.assertGreater(volume(T), 0)
        for t in (T, T[:, ::-1]):
            got = {L.name: L.items[0].bbox() for L in mesh3d.top_view(t).layers}
            self.assertEqual(got['Pz 8'], (0, 0, 4, 4))
            self.assertNotIn('Pz 0', got)
        self.assertIn('Pz 5', [L.name for L in mesh3d.top_view(cuboid()[2:]).layers])      # ouvert : tel quel

    def write(self, lod='', faces=True, matrix='1 0 0 0 1 0 0 0 1 0 0 0', other=False):
        T = cuboid()
        pos = ','.join(' '.join(f'{v:g}' for v in p) for p in T.reshape(-1, 3))
        tri = ' '.join(str(i) for i in range(3 * len(T)))
        mesh = f'<Faces><Face triangles="{tri}"/></Faces><VertexBuffer><Positions>{pos}</Positions></VertexBuffer>'
        rep = f'<X xmlns="u" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><Rep xsi:type="PolygonalRepType">' \
              f'{lod.replace("MESH", mesh)}{mesh if faces else ""}</Rep></X>'
        link = '<InstanceRep id="{0}"><IsAggregatedBy>2</IsAggregatedBy><IsInstanceOf>{1}</IsInstanceOf></InstanceRep>'
        more = '<ReferenceRep id="8" associatedFile="urn:3DXML:autre.CATRep"/>' + link.format(9, 8) if other else ''
        prod = f'<M xmlns="u"><ProductStructure root="1"><Reference3D id="1"/><Reference3D id="2"/>' \
               f'<Instance3D id="3"><IsAggregatedBy>1</IsAggregatedBy><IsInstanceOf>2</IsInstanceOf>' \
               f'<RelativeMatrix>{matrix}</RelativeMatrix></Instance3D>' \
               f'<ReferenceRep id="4" associatedFile="urn:3DXML:p.3DRep"/>' \
               f'{link.format(5, 4)}{more}</ProductStructure></M>'
        p = self.dir / 'x.3dxml'
        with zipfile.ZipFile(p, 'w') as z:
            z.writestr('prod.3dxml', prod)
            z.writestr('p.3DRep', rep)
        return p

    COARSE = '<PolygonalLOD accuracy="1"><Faces><Face triangles="0 1 2"/></Faces><VertexBuffer><Positions>0 0 0,' \
             '99 0 0,0 99 0</Positions></VertexBuffer></PolygonalLOD>'

    def test_3dxml_levels_of_detail(self):
        self.assertAlmostEqual(volume(mesh3d.read_3dxml(self.write(self.COARSE))), 1000)
        fine = self.COARSE + '<PolygonalLOD accuracy="0.1">MESH</PolygonalLOD>'
        self.assertAlmostEqual(volume(mesh3d.read_3dxml(self.write(fine, faces=False))), 1000)

    def test_3dxml_mirrored_part(self):
        self.assertAlmostEqual(volume(mesh3d.read_3dxml(self.write(matrix='-1 0 0 0 1 0 0 0 1 0 0 0'))), 1000)

    def test_3dxml_missing_part_is_said(self):
        p = self.write(other=True)
        self.assertIn('autre.CATRep', mesh3d.read(p).report[0])
        self.assertIn('autre.CATRep', model3d.from_mesh(p).notes[0])
        self.assertEqual(model3d.from_mesh(self.write()).notes, [])

    def test_cut_archives(self):
        p = self.write()
        q = self.dir / 'y.3mf'
        mesh_exchange.write_3mf(q, [('b', cuboid(), None)])
        for f in (p, q):
            f.write_bytes(f.read_bytes()[:-40])
            with self.assertRaisesRegex(ValueError, 'incomplet'):
                registry.open_document(f)

    def test_cut_obj(self):
        p = self.dir / 'o.obj'
        mesh_exchange.write_obj(p, [('b', cuboid(), None)])
        raw = p.read_bytes()
        faces = raw.index(b'\nf ')
        self.assertEqual(mesh_exchange.read_obj(raw).warnings, [])
        self.assertEqual(mesh_exchange.read_obj(raw.rstrip()).warnings, [])     # sans retour final, mais entier
        self.assertEqual(mesh_exchange.read_obj(b'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3').warnings, [])
        for n in range(faces + 9, len(raw) - 2):
            if raw[n - 1:n] == b'\n' or raw[:n].endswith(b'\nf') or raw[n:n + 1] == b'\n':
                continue                                 # coupé juste entre deux lignes : rien ne le distingue toujours
            self.assertIn('coupé', ' '.join(mesh_exchange.read_obj(raw[:n]).warnings), raw[n - 12:n])
        with self.assertRaisesRegex(ValueError, 'incomplet'):
            mesh_exchange.read_obj(raw[:faces - 3])


class TestIges(Folder):
    def test_surfaces_of_a_subfigure(self):
        s = plane_patch(0, 0, 10, 20, 3)
        s.status = '00000200'
        fig = Ent(308, [0, '1Hf', 1, s], status='00000200')
        path = build([s, fig, Ent(408, [fig, 100, 0, 2, 1.0]), Ent(408, [fig, 200, 0, 0, 2.0])])
        T = iges.triangles(path)
        got = sorted((round(z, 6), round(T[T[:, :, 2].mean(1).round(6) == round(z, 6)][:, :, 0].min(), 6))
                     for z in {float(v) for v in T[:, :, 2].mean(1).round(6)})
        self.assertEqual(got, [(5, 100), (6, 200)])
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        self.assertAlmostEqual(float(n[:, 2].sum()) / 2, 200 + 800, 6)
        self.assertEqual([L.name for L in iges.read(path).layers][:2], ['IGES Pz 6', 'IGES Pz 5'])

    def test_a_definition_never_placed_is_still_read(self):
        s = plane_patch(0, 0, 10, 20, 3)
        s.status = '00000000'
        self.assertEqual(len(iges.triangles(build([s, Ent(308, [0, '1Hf', 1, s], status='00000200')]))), 2)

    def test_texts_are_said(self):
        doc = iges.read(build([line((0, 0, 0), (9, 0, 0)), Ent(212, [1, 1, 5, 5, 1, 1.57, 0, 0, 0, 0, 0, 0, '1HA'],
                                                              status='00000100')]))
        self.assertIn('212', ' '.join(doc.report))

    def test_cut_file(self):
        path = pathlib.Path(build([line((i, 0, 0), (i, 9, 0)) for i in range(40)]))
        raw = path.read_bytes()
        self.assertNotIn('coupé', ' '.join(iges.read(path).report))
        rows = raw.split(b'\n')
        path.write_bytes(b'\n'.join(rows[:-20])[:-7])
        self.assertIn('coupé', iges.read(path).report[0])
        path.write_bytes(b'\n'.join(rows[:20])[:-7])
        with self.assertRaisesRegex(ValueError, 'incomplet'):
            registry.open_document(path)


class TestFaces(unittest.TestCase):
    SQUARE = [(0, 0), (30, 0), (30, 30), (0, 30)]

    def flat(self, holes, turn=0.0):
        """Une face à trous, maillée, tournée autour de X : (surface à plat, contours, bord incohérent)."""
        pg = shapely.Polygon(self.SQUARE, holes)
        T = np.array([[(x, y, 5.0) for x, y in list(t.exterior.coords)[:3]]
                      for t in shapely.constrained_delaunay_triangles(pg).geoms])
        down = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])[:, 2] < 0
        T[down] = T[down][:, ::-1]
        c, s = math.cos(turn), math.sin(turn)
        T = T @ np.array([[1, 0, 0], [0, c, s], [0, -s, c]])
        m = model3d.Model3D(T.astype(np.float32), np.zeros((len(T), 3), np.float32), np.zeros((0, 2, 3)), 'p')
        info = {}
        fl, _left = face2d.extract(m, np.unique(m.face_ids()).tolist(), info=info)
        paths = [p for f in fl for p in f['paths']]
        return pg.area, sum(polygon(p).area for p in paths), sum(len(p.contours) for p in paths), info['gap'], T

    def test_holes_that_touch(self):
        for holes in ([[(5, 5), (10, 5), (10, 10), (5, 10)], [(10, 10), (15, 10), (15, 15), (10, 15)]],
                      [[(0, 15), (5, 10), (5, 20)]],
                      [[(5, 5), (9, 5), (9, 9)], [(9, 9), (15, 9), (15, 15)], [(15, 15), (20, 15), (20, 22)]]):
            for turn in (0.0, 0.7, math.pi):
                want, got, n, gap, T = self.flat(holes, turn)
                self.assertAlmostEqual(got, want, 2)
                self.assertEqual((n, gap), (1 + len(holes), 0))
                for loop in faces3d.boundary_loops(T):
                    self.assertEqual(len(np.unique(loop[:-1].round(5), axis=0)), len(loop) - 1)


if __name__ == '__main__':
    unittest.main()
