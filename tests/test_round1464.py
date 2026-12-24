"""Round « rfich » (23/12) : copie pour TypeEdit, VND et .vdz écrits et relus par le moteur natif, à l'octet et au bit
près comme en Python, sur des dessins tirés au sort, des cas inhabituels et des fichiers abîmés. Les essais « natif »
sont sautés si le moteur du poste date d'avant (repli Python)."""
import copy
import io
import math
import os
import pickle
import random
import struct
import tempfile
import time
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import tests  # noqa: F401,E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape, Text  # noqa: E402
from vectordrive.io import fich_native as FN  # noqa: E402
from vectordrive.io import native, te_clip, vnd  # noqa: E402
from vectordrive.io import vnd_write as W  # noqa: E402
from vectordrive.io.mfc import Archive, MfcClass, MfcObject  # noqa: E402

app = QApplication.instance() or QApplication([])
natif = unittest.skipIf(FN.KIT is None, 'moteur natif sans ces fonctions : repli Python')


def bits(o, seen=None):
    """Une valeur, ses nombres au bit près et leurs types ; objets MFC et objets du dessin dépliés."""
    if isinstance(o, float):
        return 'f', 'nan' if o != o else struct.pack('>d', o)
    if isinstance(o, dict):
        return 'd', [(bits(k), bits(v)) for k, v in o.items()]
    if isinstance(o, G.Contour):
        return bits(o.segments), o.closed
    if isinstance(o, G.Path):
        return bits(o.contours)
    if isinstance(o, G.Segment):
        return type(o).__name__, bits(o.controls()), bits(getattr(o, 'w', 0)), bits(getattr(o, 'off', 0))
    if isinstance(o, vnd.ContourProps):
        return bits(o.rows)
    if isinstance(o, MfcObject):
        return o.cls.name, o.cls.schema, o.start, o.end, bits(o.fields), bits(o.children)
    if isinstance(o, G.Affine):
        return bits(o.to_tuple())
    if isinstance(o, Group):
        return 'G', o.name, o.tool, o.visible, o.locked, bits(o.extra), bits(o.children)
    if isinstance(o, Shape):
        return 'S', o.name, o.tool, o.visible, o.locked, o.filled, bits(o.extra), bits(o.path)
    if isinstance(o, Text):
        return 'T', o.name, o.text, o.tool, o.visible, bits(o.extra), bits(o.matrix), bits(o.outline)
    if isinstance(o, Layer):
        return o.name, o.tool, o.visible, bits(o.extra), bits(o.items)
    if isinstance(o, Document):
        return bits(o.layers), bits(o.extra), list(o.report), repr(o.plate), repr(o.tools)
    if isinstance(o, (list, tuple)):
        return type(o).__name__, [bits(x) for x in o]
    return type(o).__name__, o


def both(fn, raw=False):
    """`fn()` avec le moteur natif, puis en Python : le résultat ou l'erreur, le même tirage d'identifiants."""
    out = []
    for kit in (FN.KIT, None):
        dice = random.Random(7)
        with mock.patch.object(FN, 'KIT', kit), mock.patch('os.urandom', dice.randbytes):
            try:
                got = fn()
                out.append(got if raw else bits(got))
            except Exception as ex:                      # noqa: BLE001 — la même erreur des deux côtés
                out.append((type(ex).__name__, str(ex)))
    return out


def contour(r, odd):
    n = r.choice((1, 2, 3, 5, 12))
    x, y = r.uniform(-300, 300), r.uniform(-300, 300)
    p = first = (x, y)
    segs = []

    def near():
        q = (x + r.uniform(-20, 20), y + r.uniform(-20, 20))
        return (round(q[0]), round(q[1])) if odd and r.random() < .1 else q
    for _ in range(n):
        q = near()
        k = r.random()
        if k < .4:
            segs.append(G.Line(p, q))
        elif k < .7:
            segs.append(G.Cubic(p, near(), near(), q))
        elif k < .97 or not odd:
            segs.append(G.Conic(p, near(), q, r.choice((.5, .7071067811865476, 1.0, 1.6))))
        else:
            segs.append(G.RunCubic(p, near(), near(), q, (near(), near(), near()), 1))
        p = q
    closed = r.random() < .7
    if closed and r.random() < .6:
        segs.append(G.Line(p, first))
    c = G.Contour(segs, closed)
    if odd and r.random() < .05:
        c = G.Contour([], closed)
    if odd and r.random() < .05:                         # aller et retour : aire nulle
        c = G.Contour([G.Line((0., 0.), (9., 3.)), G.Line((9., 3.), (0., 0.))], True)
    if odd and r.random() < .03:
        bad = r.choice((math.nan, math.inf, 2e9))
        c.segments.append(G.Line((bad, 0.), (1., 1.)))
    return c


def shape(r, odd=True):
    s = Shape(path=G.Path([contour(r, odd) for _ in range(r.choice((1, 1, 2, 4)))]), tool=r.randrange(4))
    if odd:
        s.name = r.choice(('', '', 'cadre', 'pièce é', 'œ → ∞'))
        s.visible = r.random() > .1
        s.filled = r.random() < .2
        if r.random() < .2:
            s.extra['couleur'] = '#12aB34'
        if r.random() < .1:
            s.extra['note'] = {'a': [1, 2.5, 'é'], 'b': None}
    return s


def drawing(seed, n=14, odd=True):
    r = random.Random(seed)
    d = Document()
    for k in range(2):
        if k:
            d.layers.append(Layer(name='Découpe « 2 »', tool=1))
        for _ in range(n):
            it = shape(r, odd)
            if r.random() < .15:
                it = Group(children=[it, shape(r, odd), Group(children=[shape(r, odd)])], name='gr')
            elif r.random() < .1:
                it = Text(text='Texte é', size=5.0, tool=2, outline=shape(r, odd).path)
            d.layers[k].items.append(it)
    return d


def vnd_bytes(d, **k):
    with mock.patch.object(FN, 'KIT', None):
        return W.write_document(d, **k)[0]


def read_vnd(data):
    p = os.path.join(tempfile.mkdtemp(), 'a.vnd')
    with open(p, 'wb') as f:
        f.write(data)
    d = vnd.read(p)
    d.source_path = ''
    return d


def newer(root):
    """L'arbre aux en-têtes de TypeEdit 14 et 15 (`CObDao` 10, `CObjGuid` 3)."""
    if 'guid_ver' in root.fields:
        root.fields.update(version=10, guid_ver=3)
    for ch in list(root.children) + list(root.fields.get('fixed', ())):
        newer(ch)
    return root


@natif
class SameBytes(unittest.TestCase):

    def test_numbers(self):
        """Les nombres écrits comme `repr`, sur des bits quelconques."""
        r = random.Random(1)
        v = [struct.unpack('<d', r.randbytes(8))[0] for _ in range(60000)]
        v += [r.randrange(1, 1 << r.randrange(1, 54), 2) * 2.0 ** r.randrange(-90, 90) for _ in range(300000)]
        v = [x for x in v if math.isfinite(x)] + [r.uniform(-1e3, 1e3) for _ in range(60000)]
        v += [round(r.uniform(-1e4, 1e4), 3) for _ in range(20000)] + [10.0 ** k for k in range(-320, 309)]
        self.assertEqual(FN._mod.fich_repr(v), [repr(x) for x in v])

    def test_te_copy(self):
        n = 0
        for seed in range(60):
            d = drawing(seed, odd=seed % 3 > 0)
            for kw in ({'doc': d}, {'doc': d, 'origin': (12.5, -3.0)}, {}):
                items = [x for L in d.layers for x in L.items]
                a, b = both(lambda: te_clip.build(items, **kw), raw=True)
                self.assertEqual(a, b, seed)
                n += isinstance(a, bytes)
                if isinstance(a, bytes):
                    x, y = both(lambda: te_clip.read(a))
                    self.assertEqual(x, y, seed)
        self.assertGreater(n, 150)

    def test_vnd(self):
        for seed in range(40):
            d = drawing(seed, odd=seed % 3 > 0)
            for kw in ({}, {'split_tools': True}, {'live_texts': True}):
                a, b = both(lambda: W.write_document(d, **kw), raw=True)
                self.assertEqual(a, b, seed)
            data = a[0]
            x, y = both(lambda: read_vnd(data))
            self.assertEqual(x, y, seed)
            x, y = both(lambda: W.check_written(d, data))
            self.assertEqual(x, y, seed)
            x, y = both(lambda: vnd.parse(data)[0])
            self.assertEqual(x, y, seed)
            x, y = both(lambda: vnd.structure_signature(vnd.parse(data)[0]))
            self.assertEqual(x, y, seed)

    def test_vnd_again(self):
        """Relu puis réenregistré : tel quel, un objet déplacé, retouché, effacé, ajouté."""
        for seed in range(24):
            data = vnd_bytes(drawing(seed, odd=seed % 2 > 0))
            a, b = both(lambda: W.write_document(read_vnd(data)), raw=True)
            self.assertEqual(a, b, seed)
            self.assertEqual(a[0], data)

            def change(way):
                d = read_vnd(data)
                items = d.layers[0].items
                r = random.Random(way)
                k = r.randrange(len(items))
                if way == 0:
                    items[k] = items[k].transformed(G.Affine.translation(3.0, -1.5))
                elif way == 1:
                    items[k] = items[k].transformed(G.Affine.translation(1e-10, 0.0))
                elif way == 2:
                    del items[k]
                elif way == 3:
                    items.append(shape(r, False))
                elif way == 4:
                    items[k].name = 'autre nom'
                    d.layers[0].name = 'Autre'
                return W.write_document(d)
            for way in range(5):
                a, b = both(lambda: change(way), raw=True)
                self.assertEqual(a, b, (seed, way))

    def test_newer_typeedit(self):
        """En-têtes de TypeEdit 14 et 15 : relus, comptés et réécrits de même."""
        data = vnd_bytes(drawing(3, odd=False))
        with mock.patch.object(FN, 'KIT', None):
            root = newer(vnd.parse(data)[0])
            w = W.MfcWriter()
            w.write_object(root)
            data = data[:vnd.archive_start(data)] + bytes(w.buf) + data[vnd.parse(data)[0].fields['tail_offset']:]
        self.assertTrue(any(isinstance(c, FN.Read) for c in vnd.parse(data)[0].children[0].children))
        for fn in (lambda: read_vnd(data), lambda: vnd.parse(data)[0], lambda: W.v13_issues(vnd.parse(data)[0]),
                   lambda: W.rewrite(data), lambda: W.write_document(read_vnd(data))):
            a, b = both(fn)
            self.assertEqual(a, b)

    def test_damaged_vnd(self):
        """Octets changés, fichier coupé : même dessin, mêmes remarques, ou même erreur."""
        data = vnd_bytes(drawing(5, n=5, odd=False))
        lo = vnd.archive_start(data)
        r = random.Random(4)
        kept = 0
        for k in range(500):
            b = bytearray(data)
            at = r.randrange(lo, lo + (len(data) - lo) * 2 // 3)
            if k % 5 == 0:
                b = b[:at]
            elif k % 5 == 1:
                b[at:at + 8] = struct.pack('<d', r.choice((math.nan, math.inf, 1e300)))
            else:
                b[at] = r.randrange(256)
            x, y = both(lambda: read_vnd(bytes(b)))
            self.assertEqual(x, y, k)
            kept += len(x) > 2
        self.assertGreater(kept, 100)

    def test_vdz(self):
        def write(d):
            f = io.BytesIO()
            native.write(d, f)
            return zipfile.ZipFile(f).read('document.json')
        for seed in range(60):
            d = drawing(seed, odd=seed % 3 > 0)
            a, b = both(lambda: write(d), raw=True)
            self.assertEqual(a, b, seed)
            self.assertEqual(a, native.dumps(native.to_dict(d)).encode())
            x, y = both(lambda: native._document(a))
            self.assertEqual(x, y, seed)
            self.assertEqual([i.id for i in native._document(a).iter_leaves()], [i.id for i in d.iter_leaves()])

    def test_odd_vdz(self):
        """JSON retouché à la main ou abîmé : même dessin, ou même erreur."""
        text = native.dumps(native.to_dict(drawing(8, n=4))).encode()
        cases = [text.replace(b',', b' ,\n '), text.replace(b'"path":[', b'"p\\u0061th":['), text.replace(b'.', b''),
                 text.replace(b'"path":[', b'"path":7,"x":[', 1), text.replace(b'"segs"', b'"seg"', 1),
                 text.replace(b'"closed":true,', b'', 1), text.replace(b'["L",', b'["L",01.5,', 1), text[:-1],
                 text + b' ', text + b'x', b'[]', b'', b'\xff' + text,
                 text.replace(b'"path":[', b'"path":null,"y":[', 1),
                 text.replace(b'"path":[', b'"path":-1,"y":[', 1), text.replace(b'"path":[', b'"path":[],"path":[', 1),
                 b'{"format":"VectorDrive","layers":[{"items":[' + b'{"kind":"group","children":[' * 90
                 + b']}' * 90 + b']}]}']
        r = random.Random(2)
        for _ in range(400):
            b = bytearray(text)
            at = r.randrange(len(b))
            b[at:at + r.choice((0, 1, 1, 3))] = r.choice((b'', b'0', b'-', b'"', b'[', b'}', b'e5', b'1.5', b','))
            cases.append(bytes(b))
        kept = 0
        for k, t in enumerate(cases):
            x, y = both(lambda: native._document(t))
            if isinstance(x[0], str) and 'inconnu' not in x[1]:
                self.assertEqual(x[0], y[0], k)
            self.assertEqual(x, y, k)
            kept += not isinstance(x[0], str)
        self.assertGreater(kept, 60)

    def test_ink(self):
        for seed in range(12):
            leaves = list(drawing(seed, odd=False).iter_leaves())
            self.assertEqual(W.ink_pixels(leaves), set(W.ink_pixels_by_leaf(leaves)))


@natif
class Tree(unittest.TestCase):
    """L'arbre MFC d'une zone lue ou écrite d'un bloc, demandé après coup."""

    def zones(self):
        root, _ar = vnd.parse(vnd_bytes(drawing(3, odd=False)))
        return [c for L in root.children for c in L.children if isinstance(c, FN.Read)]

    def test_opened(self):
        z = self.zones()[0]
        kids = z.children
        self.assertIs(type(z), MfcObject)
        self.assertIs(z.children, kids)
        self.assertEqual(kids[0].children[0].cls.name, 'CContour')
        data = vnd_bytes(drawing(3, odd=False))
        a, b = (vnd.parse(data)[0].children[0].children[3] for _ in range(2))
        self.assertIsInstance(a, FN.Read)
        self.assertTrue(a == b)
        c = self.zones()[2]
        self.assertEqual(bits(pickle.loads(pickle.dumps(c))), bits(c))
        c = copy.copy(self.zones()[2])
        self.assertIs(type(c), MfcObject)
        with self.assertRaises(AttributeError):
            self.zones()[3].inconnu

    def test_reference_inside(self):
        """Un objet d'une zone lue d'un bloc, repris plus loin par son indice : le même objet."""
        s = shape(random.Random(1), False)
        with mock.patch.object(FN, 'KIT', None):
            zs = [W._zone(s) for _ in range(3)]
            w = W.MfcWriter()
            for o in (zs[0], zs[1], zs[1].children[0].children[0], zs[1].children[0], zs[2]):
                w.write_object(o)

        def read():
            ar = Archive(bytes(w.buf), 0, vnd.READERS)
            FN.install(ar)
            got = [ar.read_object() for _ in range(5)]
            self.assertIs(got[2], got[1].children[0].children[0])
            self.assertIs(got[3], got[1].children[0])
            return got
        ar = Archive(bytes(w.buf), 0, vnd.READERS)
        FN.install(ar)
        self.assertEqual([isinstance(ar.read_object(), FN.Read) for _ in range(2)], [False, True])
        a, b = both(read)
        self.assertEqual(a, b)

    def test_written_twice(self):
        """La même zone neuve écrite deux fois : une référence, comme avant."""
        s = shape(random.Random(1), False)

        def write():
            a, b = W._zone(s), W._zone(s)
            w = W.MfcWriter()
            for o in (a, b, b, a):
                w.write_object(o)
            return bytes(w.buf)
        self.assertEqual(*both(write, raw=True))

    def test_class_seen_late(self):
        w = W.MfcWriter()
        w.write_object(MfcObject(MfcClass('CZone', 1), W._obdao_fields(W.EMPTY_BBOX)))
        w.write_object(W._zone(shape(random.Random(1), False)))
        ar = Archive(bytes(w.buf), 0, vnd.READERS)
        self.assertEqual([len(ar.read_object().children) for _ in range(2)], [0, 1])


@natif
class Speed(unittest.TestCase):

    def test_faster(self):
        d = drawing(1, n=700, odd=False)
        items = [x for L in d.layers for x in L.items]
        for it in items:
            it.bbox()

        def best(fn):
            out = []
            for _ in range(3):
                t = time.perf_counter()
                fn()
                out.append(time.perf_counter() - t)
            return min(out)
        for fn in (lambda: te_clip.build(items, doc=d), lambda: W.write_document(d)):
            fast = best(fn)
            with mock.patch.object(FN, 'KIT', None):
                slow = best(fn)
            self.assertLess(fast, slow * .7)


class Fallback(unittest.TestCase):

    def test_without_engine(self):
        """Sans moteur natif, tout s'écrit et se relit."""
        with mock.patch.object(FN, 'KIT', None):
            d = drawing(3, odd=False)
            back = read_vnd(W.write_document(d)[0])
            self.assertEqual(len(back.layers[0].items), len(d.layers[0].items))
            text = native.dumps(native.to_dict(d)).encode()
            self.assertEqual(native.dumps(native.to_dict(native._document(text))).encode(), text)

    def test_old_engine(self):
        class Old:
            GEOM_API = 1
        with mock.patch.object(FN, '_mod', Old):
            self.assertIsNone(FN._kit())


if __name__ == '__main__':
    unittest.main()
