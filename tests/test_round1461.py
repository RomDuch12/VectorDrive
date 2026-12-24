"""Round « rdxf » (23/12) : les entités courantes d'un DXF écrites et lues par le moteur natif — même fichier à l'octet
près, même dessin au bit près qu'avec ezdxf seul, sur des dessins et des fichiers tirés au sort, abîmés compris. Sans le
moteur natif (repli), les essais « natif » sont sautés."""
import io
import math
import os
import pathlib
import random
import re
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import ezdxf  # noqa: E402

from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402
from vectordrive.io import colors, dxf, dxf_native as N  # noqa: E402

natif = unittest.skipIf(N.KIT is None, 'moteur natif sans ces fonctions : repli sur ezdxf')
#: ce qui change d'une écriture à l'autre : dates, identifiants tirés, marque d'ezdxf
VARIES = re.compile(rb'(\$TD\w+|\$\w+GUID)(\r?\n *\d+\r?\n)[^\r\n]*|\d+\.\d+\.\d+ @ [^\r\n]*')


def num(v):
    return (type(v).__name__, struct.pack('>d', v)) if isinstance(v, float) else (type(v).__name__, v)


def seg(s):
    return type(s).__name__, [num(v) for p in s.controls() for v in p], num(getattr(s, 'w', 0))


def drawing(d):
    """Tout ce qui est lu, les nombres au bit près et leur type."""
    return ([(L.name, L.visible, [(i.tool, [(c.closed, [seg(s) for s in c.segments]) for c in i.path.contours])
                                  if type(i) is Shape else re.sub(r"id='\w+'", '', repr(i)) for i in L.items])
             for L in d.layers], d.report, repr(d.tools), repr(d.extra))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())

    def without(self):
        return mock.patch.object(N, 'KIT', None)

    def written(self, d):
        """Le dessin écrit avec, puis sans le moteur natif ; égaux, hors dates."""
        out = []
        for kit in (N.KIT, None):
            f = self.dir / 'e.dxf'
            with mock.patch.object(N, 'KIT', kit):
                dxf.write(d, f)
            out.append(VARIES.sub(b'', f.read_bytes()))
        if out[0] != out[1]:
            a, b = (x.split(b'\r\n') for x in out)
            k = next((i for i, (p, q) in enumerate(zip(a, b)) if p != q), min(len(a), len(b)))
            self.fail(f'ligne {k} : {a[k - 12:k + 4]} au lieu de {b[k - 12:k + 4]}')
        return f

    def same_reading(self, f, expect=None):
        """Le fichier lu avec, puis sans : même dessin, ou même refus. `expect` : entités lues à part au moins."""
        got = []
        for kit in (N.KIT, None):
            with mock.patch.object(N, 'KIT', kit):
                try:
                    got.append(drawing(dxf.read(f)))
                except Exception as ex:                  # noqa: BLE001 — le refus est comparé
                    got.append((type(ex).__name__, str(ex)))
        if got[0] != got[1]:
            keep = pathlib.Path(tempfile.mkdtemp()) / 'ecart.dxf'
            keep.write_bytes(pathlib.Path(f).read_bytes())
            self.fail(f'{keep} : {str(got[0])[:1500]}\nau lieu de\n{str(got[1])[:1500]}')
        if expect is not None:
            L = N.load(f)
            n = sum(b - a for a, b in L.runs.values()) if L else 0
            self.assertGreaterEqual(n, expect)
        return got[0]


def some(rnd):
    """Une coordonnée : ordinaire le plus souvent, parfois ronde, minuscule, énorme ou −0."""
    k = rnd.random()
    if k < 0.7:
        return rnd.uniform(-200.0, 200.0)
    if k < 0.9:
        return float(rnd.randrange(-20, 20)) / 4
    return rnd.choice([-0.0, 0.0, 1e-7, -3.5e-5, 1e16, 123456789012345680.0, 1e22, 0.0001, 9999999999999998.0])


def contour(rnd):
    pt = lambda: (some(rnd), some(rnd))                  # noqa: E731
    k = rnd.randrange(9)
    if k == 0:
        return G.circle((rnd.uniform(-9, 9), rnd.uniform(-9, 9)), rnd.uniform(0.01, 50))
    if k == 1:
        return G.rect(rnd.uniform(-9, 9), 0.0, 4.0, 3.0, rnd.choice([0.0, 0.5]))
    if k == 2:
        return G.polyline([pt() for _ in range(rnd.randrange(2, 9))], closed=rnd.random() < .5)
    if k == 3:                                           # un arc seul, ou un arc d'ellipse
        return G.Contour(G.arc_conics((1.0, 2.0), 5.0, rnd.choice([5.0, 3.0]), some(rnd), rnd.uniform(-350, 350)))
    segs, p = [], pt()
    first = p
    for _ in range(rnd.randrange(1, 8)):
        q, j = pt(), rnd.randrange(5 if k > 6 else 3)
        if j == 0:
            segs.append(G.Line(p, q))
        elif j == 1:
            segs.append(G.Cubic(p, pt(), pt(), q))
        elif j == 2:
            segs.append(G.Conic(p, pt(), q, 1.0))
        elif j == 3:
            segs.append(G.Conic(p, pt(), q, rnd.uniform(0.2, 1.8)))
        else:
            segs.append(G.RunCubic(p, pt(), pt(), q, (pt(), pt()), 1))
        p = q
    e = rnd.choice([None, 0.0, 1e-10, 1e-9, 1e-7, 1e-3])
    if e is not None and max(map(abs, first + p)) < 1e4:     # revenu au départ, ou presque
        segs.append(G.Line(p, (first[0] + e, first[1])))
    return G.Contour(segs, rnd.random() < .6)


@natif
class Writing(Base):
    def test_shortest_numbers_like_python(self):
        rnd = random.Random(1)
        vals = [0.0, -0.0, 5e-324, 1.7976931348623157e308, 2.2250738585072014e-308,
                0.1, 1 / 3, 1e15, 1e16, 1e17, 0.0001, 0.00001]
        vals += [2.0 ** k for k in range(-1074, 1024)] + [10.0 ** k for k in range(-320, 308)]
        vals += [round(rnd.uniform(-1e4, 1e4), rnd.randrange(12)) for _ in range(40_000)]
        bits = [struct.unpack('<d', struct.pack('<Q', rnd.getrandbits(64)))[0] for _ in range(60_000)]
        vals += [v for v in bits if math.isfinite(v)] + [math.nextafter(2.0 ** k, 0) for k in range(-1000, 1000)]
        vals += [rnd.getrandbits(53) / 2.0 ** rnd.randrange(-20, 60) for _ in range(300_000)]    # à mi-chemin, parfois
        self.assertEqual([(a, repr(v)) for a, v in zip(N._mod.dxf_repr(vals), vals) if a != repr(v)][:5], [])

    def test_random_drawings_same_file(self):
        rnd = random.Random(2)
        for turn in range(6):
            d = Document()
            d.layers = [Layer(name=n) for n in ('0', 'Pièce', 'a/b "x"', 'Plan 1')]
            for _ in range(40):
                p = G.Path([contour(rnd) for _ in range(rnd.choice([1, 1, 2]))])
                d.add(Shape(path=p, tool=rnd.randrange(5)), rnd.choice(d.layers))
            if turn % 3 == 1:
                d.extra['dxf_calques_outils'] = True
            with mock.patch.object(colors, 'DXF_BLACK_TRUE', turn % 2 == 0):
                f = self.written(d)
            self.same_reading(f, 40)

    def test_what_is_out_of_the_ordinary_goes_through_ezdxf(self):
        d = Document()
        ok = G.polyline([(0.0, 0.0), (1.0, 1.0)])
        for c in (ok, G.Contour([G.Line((0, 0), (3, 4)), G.Line((3, 4), (5, 5))]), ok, G.Contour([], True), ok):
            d.add(Shape(path=G.Path([c]), tool=1))
        with mock.patch.object(dxf, '_write_contour', wraps=dxf._write_contour) as slow:
            self.written(d)
        self.assertEqual(slow.call_count, 5)             # les quatre sans le moteur, celui à nombres entiers avec
        self.same_reading(self.dir / 'e.dxf', 4)

    def test_big_drawing_makes_no_entity_per_contour(self):
        d = Document()
        for k in range(300):
            d.add(Shape(path=G.Path([G.circle((k * 3.0, 0.0), 1.0)]), tool=k % 3))
        with mock.patch.object(dxf, '_write_contour', side_effect=AssertionError('par ezdxf')):
            dxf.write(d, self.dir / 'g.dxf')
        self.assertEqual(len(ezdxf.readfile(self.dir / 'g.dxf').modelspace()), 300)


def entities(doc, msp, rnd, n):
    """`n` entités posées par ezdxf : courantes, et d'autres qui restent à lui."""
    pt = lambda: (rnd.uniform(-50, 50), rnd.uniform(-50, 50))    # noqa: E731
    for name, kw in (('A', {'color': 3}), ('caché', {'color': 5}), ('Éé', {'true_color': 0x123456})):
        if name not in doc.layers:
            doc.layers.add(name, **kw)
    doc.layers.get('caché').off()
    new = doc.dxfversion > 'AC1009'
    b = doc.blocks.new('B')
    b.add_line((0, 0), (1, 1))
    b.add_circle((0, 0), 2, dxfattribs={'color': 0})
    b.add_point((0, 0))
    for _ in range(n):
        at = {'layer': rnd.choice(['0', 'A', 'A', 'caché', 'Éé', 'sans table']),
              'color': rnd.choice([256, 7, 1, 0, 5, 255])}
        if new and rnd.random() < .2:
            at['true_color'] = rnd.getrandbits(24)
        k = rnd.randrange(13)
        if k == 0:
            msp.add_line(pt(), pt(), dxfattribs=at)
        elif k == 1:
            msp.add_circle(pt(), rnd.uniform(.1, 9), dxfattribs=at)
        elif k == 2:
            msp.add_arc(pt(), rnd.uniform(.1, 9), rnd.uniform(-90, 400), rnd.uniform(-90, 400), dxfattribs=at)
        elif k in (3, 4):
            pts = [(*pt(), rnd.choice([0, 0, 1, -.3, 1e-13])) for _ in range(rnd.randrange(1, 7))]
            pts += pts[-1:] if rnd.random() < .3 else []
            if new:
                e = msp.add_lwpolyline(pts, format='xyb', close=rnd.random() < .5, dxfattribs=at)
                if rnd.random() < .2:
                    e.dxf.extrusion = rnd.choice([(0, 0, 1), (0, 0, -1), (0, 1, 0)])
                    e.dxf.elevation = 2.5
            else:
                msp.add_polyline2d(pts, format='xyb', close=rnd.random() < .5, dxfattribs=at)
        elif k == 5:
            msp.add_polyline2d([pt() for _ in range(4)], close=True, dxfattribs=at)
        elif k == 6:
            msp.add_polyline3d([(*pt(), 1.0) for _ in range(4)], dxfattribs=at)
        elif k == 7:
            msp.add_blockref('B', pt(), dxfattribs=dict(at, rotation=rnd.uniform(0, 90)))
        elif k == 8:
            msp.add_text('abc', dxfattribs=dict(at, height=3))
        elif new:
            cp = [pt() for _ in range(rnd.randrange(4, 14))]
            if rnd.random() < .3:
                cp[-1] = cp[0]                           # fermée : ezdxf la lit à l'envers
            if rnd.random() < .2:
                cp[1] = cp[0]
                cp[2] = cp[3]                            # un morceau droit
            m = len(cp) - 4
            inner = sorted(rnd.choice([rnd.uniform(.01, 9.99), float(rnd.randrange(1, 9)), 1 / 3]) for _ in range(m))
            u0 = rnd.choice([0.0, 0.0, -2.5])
            e = msp.add_spline(dxfattribs=at)
            e.control_points, e.dxf.degree = cp, 3
            e.knots = [u0] * 4 + inner + [10.0] * 4
            if rnd.random() < .3:
                e.dxf.knot_tolerance = rnd.choice([1e-7, 1e-9, 1e-3, 0.5])
            if rnd.random() < .1:
                e.weights = [1.0] * len(cp)


@natif
class Reading(Base):
    def make(self, seed, version, n=70):
        doc = ezdxf.new(version, setup=True)
        doc.header['$INSUNITS'] = seed % 3 and 4 or 1
        entities(doc, doc.modelspace(), random.Random(seed), n)
        if version != 'R12':
            doc.paperspace().add_line((0, 0), (900, 900))
        f = self.dir / 'l.dxf'
        doc.saveas(f)
        return f

    def test_random_files_same_drawing(self):
        for seed in range(18):
            self.same_reading(self.make(seed, ('R2010', 'R12', 'R2000')[seed % 3]), 20)

    def test_old_files_without_handles(self):
        s = re.sub(r'(?m)^ *5\r?\n[0-9A-F]+\r?\n', '', self.make(1, 'R12').read_text('cp1252'))
        f = self.dir / 's.dxf'
        f.write_text(s, 'cp1252')
        self.same_reading(f)

    def test_minimal_file(self):
        f = self.dir / 'm.dxf'
        f.write_text('0\nSECTION\n2\nENTITIES\n0\nLINE\n8\nCoupe\n10\n0\n20\n0\n11\n1e1\n21\n+5.5\n0\nENDSEC\n0\nEOF')
        got = self.same_reading(f)
        self.assertEqual(got[0][0][0], 'Coupe')

    def test_damaged_files_same_answer(self):
        """Étiquettes changées, doublées, enlevées au hasard : même dessin, ou même refus."""
        rnd = random.Random(7)
        base = {}
        for v in ('R12', 'R2010'):
            s = self.make(5, v, 25).read_text('utf-8' if v == 'R2010' else 'cp1252')
            lines = s.split('\n')
            base[v] = lines, next(i for i, x in enumerate(lines) if x == 'ENTITIES')
        f = self.dir / 'x.dxf'
        for turn in range(150):
            lines, at = base[('R12', 'R2010')[turn % 2]]
            end = next(i for i in range(at, len(lines)) if lines[i] == 'ENDSEC')
            lines = list(lines)
            for _ in range(rnd.choice([1, 1, 2])):
                i = rnd.randrange(at + 1, end - 2) // 2 * 2 + (at + 1) % 2
                k = rnd.randrange(8)
                if k == 0:
                    lines[i] = str(rnd.choice([5, 8, 10, 20, 30, 40, 42, 62, 67, 70, 71, 100, 210, 330, 999, 1000]))
                elif k == 1:
                    lines[i + 1] = rnd.choice(['', ' 1 ', '0', '1.5',
                                               'nan', 'inf', '1e400', '-3', 'x', '1_0', '16', '1F'])
                elif k == 2:
                    lines[i:i + 2] = []
                elif k == 3:
                    lines[i:i] = lines[i:i + 2]
                elif k == 4:
                    lines[i:i] = rnd.choice([['999', 'note'], ['67', '1'], ['102', '{A'],
                                             ['0', 'LINE'], ['0', 'SEQEND'],
                                             ['0', 'EOF'], ['0', 'ENDSEC'],
                                             ['1001', 'X'], ['60', '1'], ['8', 'A\\U+00E9']])
                elif k == 5:
                    j = rnd.randrange(at + 1, end - 2) // 2 * 2 + (at + 1) % 2
                    lines[i:i + 2], lines[j:j + 2] = lines[j:j + 2], lines[i:i + 2]
                elif k == 6:
                    lines[i + 1] = lines[i + 1] + rnd.choice([' ', '\r', '0'])
                else:
                    lines = lines[:i + rnd.randrange(2)] if rnd.random() < .3 else lines
                    break
            f.write_bytes('\n'.join(lines).encode('utf-8'))
            with self.subTest(turn=turn):
                self.same_reading(f)

    def test_same_handle_twice_or_paper_owner_is_left_to_ezdxf(self):
        f = self.make(3, 'R2010')
        doc = ezdxf.readfile(f)
        line = next(e for e in doc.modelspace() if e.dxftype() == 'LINE')
        paper = doc.block_records.get('*Paper_Space').dxf.handle
        model = doc.block_records.get('*Model_Space').dxf.handle
        s = f.read_text('utf-8')
        one = f'LINE\n  5\n{line.dxf.handle}\n330\n{model}\n'
        self.assertEqual(s.count(one), 1)
        block = next(e for e in doc.blocks.get('B')).dxf.handle
        for new in (one.replace(line.dxf.handle, block), one.replace(f'330\n{model}', f'330\n{paper}')):
            g = self.dir / 'h.dxf'
            g.write_text(s.replace(one, new), 'utf-8')
            self.assertIsNone(N.load(g))
            self.same_reading(g)

    def test_order_kept_and_no_marker_left(self):
        doc = ezdxf.new('R2010')
        msp = doc.modelspace()
        for k in range(6):
            msp.add_circle((k * 10, 0), 1)
            msp.add_ellipse((k * 10 + 5, 0), (2, 0), .5)
        f = self.dir / 'o.dxf'
        doc.saveas(f)
        got = dxf.read(f)
        xs = [round(sum(i.path.bbox()[::2]) / 2) for i in got.layers[0].items]
        self.assertEqual(xs, list(range(0, 60, 5)))
        self.assertEqual([L.name for L in got.layers], ['0'])
        self.same_reading(f, 6)

    def test_common_entities_never_reach_ezdxf(self):
        d = Document()
        for k in range(200):
            d.add(Shape(path=G.Path([contour(random.Random(k))]), tool=0))
        f = self.dir / 'n.dxf'
        dxf.write(d, f)
        with mock.patch.object(ezdxf, 'readfile', side_effect=AssertionError('par ezdxf')):
            self.assertEqual(sum(len(L.items) for L in dxf.read(f).layers), 200)
        self.assertLess(len(N.load(f).doc.entitydb), 300)

    def test_cancel_and_unexpected_error(self):
        from vectordrive.core import progress
        f = self.make(2, 'R2010')
        want = drawing(dxf.read(f))
        with mock.patch.object(N.Loaded, 'items', side_effect=progress.Cancelled):
            self.assertRaises(progress.Cancelled, dxf.read, f)
        with mock.patch.object(N.Loaded, 'items', side_effect=ValueError('panne')):
            self.assertEqual(drawing(dxf.read(f)), want)     # relu par ezdxf


class Fallback(Base):
    def test_without_the_engine(self):
        d = Document()
        d.add(Shape(path=G.Path([G.rect(0.0, 0.0, 4.0, 3.0, 0.5)]), tool=1))
        with self.without():
            dxf.write(d, self.dir / 'r.dxf')
            got = dxf.read(self.dir / 'r.dxf')
        self.assertEqual(len(got.layers[0].items), 1)
        for s in got.layers[0].items[0].path.contours[0].segments:
            for p in s.controls():
                self.assertEqual({type(v) for v in p}, {float})      # et non des nombres de numpy

    def test_missing_file_same_error(self):
        self.assertRaises(dxf.DxfError, dxf.read, self.dir / 'absent.dxf')

    def test_bad_text_stream(self):
        f = self.dir / 'b.dxf'
        f.write_bytes(io.BytesIO(b'\x00\xff rien').getvalue())
        self.assertRaises(dxf.DxfError, dxf.read, f)


if __name__ == '__main__':
    unittest.main()
