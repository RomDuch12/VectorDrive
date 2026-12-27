"""Round « rflux » (23/12) : PDF, AI, EPS, SVG et HPGL écrits et lus par le moteur natif, à l'octet et au bit près comme
en Python. Les essais « natif » sont sautés si le moteur du poste date d'avant (repli Python, éprouvé quand même).
ESSAIS_RFLUX=20 : vingt fois plus de cas tirés au sort."""
import math
import os
import pathlib
import random
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core import memory  # noqa: E402
from vectordrive.core.document import Document, Group, Shape  # noqa: E402
from vectordrive.io import flux_native as FN, hpgl, pdf, postscript, svg  # noqa: E402

natif = unittest.skipIf(FN.KIT is None, 'moteur natif sans ces fonctions : repli Python')
MANY = int(os.environ.get('ESSAIS_RFLUX', '1'))


def bits(o):
    """Un résultat, ses nombres au bit près (signe des zéros compris) et leurs types."""
    if isinstance(o, float):
        return type(o).__name__, 'nan' if o != o else struct.pack('>d', o)
    if isinstance(o, G.Contour):
        return bits(o.segments), o.closed
    if isinstance(o, G.Path):
        return bits(o.contours)
    if isinstance(o, G.Segment):
        return type(o).__name__, bits(o.controls()), bits(getattr(o, 'w', 0))
    if isinstance(o, Shape):
        return bits(o.path), o.tool, o.filled, o.name, bits(sorted(o.extra.items()))
    if isinstance(o, Group):
        return 'groupe', bits(o.children), o.name
    if isinstance(o, Document):
        return [(L.name, L.visible, L.tool, bits(L.items)) for L in o.layers], o.report
    if isinstance(o, (list, tuple)):
        return type(o).__name__, [bits(x) for x in o]
    return type(o).__name__, o


def one(fn):
    try:
        return bits(fn())
    except (ValueError, ArithmeticError, IndexError) as ex:
        return type(ex).__name__, str(ex)


def python():
    """Le calcul en Python, sans le moteur natif."""
    return mock.patch.object(FN, 'KIT', None)


def both(fn):
    got = one(fn)
    with python():
        return got, one(fn)


def coord(rnd):
    k = rnd.random()
    if k < 0.15:
        return rnd.randrange(-3200, 3200) / 32.0         # à égalité au quatrième chiffre
    if k < 0.2:
        return rnd.choice((0.0, -0.0, 1e-5, -4e-5, 5e-5, 1e-300, 1234567.89125, -99999.99995))
    return rnd.uniform(-200, 200)


def point(rnd):
    return coord(rnd), coord(rnd)


def contour(rnd, lost=True):
    if rnd.random() < 0.2:
        return G.circle(point(rnd), rnd.uniform(0.01, 80))
    if rnd.random() < 0.15:
        return G.rect(*point(rnd), rnd.uniform(1, 60), rnd.uniform(1, 60), rnd.uniform(0, 9))
    p, segs = point(rnd), []
    for _ in range(rnd.randrange(0, 9)):
        q, k = point(rnd), rnd.random()
        if k < 0.4:
            segs.append(G.Line(p, q))
        elif k < 0.7:
            segs.append(G.Cubic(p, point(rnd), point(rnd), q))
        elif k < 0.8:
            segs.append(G.Conic(p, point(rnd), q, 1.0))
        elif k < 0.9:
            segs.append(G.Conic(p, point(rnd), q, rnd.choice((0.3, 0.70710678, 1.7, rnd.uniform(0.01, 3)))))
        else:
            arcs = G.bulge_segment(p, q, rnd.uniform(-2, 2))
            segs += [s if rnd.random() < 0.7 or not isinstance(s, G.Conic) else
                     G.Conic(s.p0, s.p1, s.p2, round(s.w, rnd.randrange(4, 9))) for s in arcs]
        if lost and rnd.random() < 0.01:                 # hors de l'ordinaire : en Python
            segs.append(rnd.choice((G.Line(q, (1, 2)), G.Line(q, (1e20, 0.0)),
                                    G.RunCubic(q, q, p, p, (q, q, p), 1))))
        p = q
    return G.Contour(segs, rnd.random() < 0.5)


def path(rnd, lost=True):
    return G.Path([contour(rnd, lost) for _ in range(rnd.randrange(0, 5))])


def matrix(rnd):
    return rnd.choice((G.Affine(), G.Affine.scaling(72 / 25.4), G.Affine.translation(3, -2),
                       G.Affine(*(rnd.uniform(-3, 3) for _ in range(6)))))


def drawing(seed, n=40):
    rnd = random.Random(seed)
    d = Document()
    for k in range(n):
        s = Shape(path=path(rnd, False), tool=rnd.randrange(4), filled=rnd.random() < 0.3)
        d.add(Group(children=[s]) if rnd.random() < 0.1 else s)
    return d


@natif
class Nombres(unittest.TestCase):
    """Les nombres écrits : `f'{v:.4f}'`, arrondi au pair à égalité, sans zéros inutiles."""

    def test_numbers_are_python_s(self):
        from vectordrive import vdpathops as V
        rnd = random.Random(1)
        ties = [k / 32 for k in range(-4000, 4000)] + [k / 32 + 1e6 for k in range(400)]
        near = [math.nextafter(v, s) for v in ties[::7] for s in (math.inf, -math.inf)]
        odd = [0.0, -0.0, 5e-324, -5e-324, 2.2250738585072014e-308, 5e-5, -5e-5, 0.00015, 0.99995, 9.99995, 0.03125,
               -0.03125, 0.09375, 99999999999999.0, 12345678901234.567, 1e13 + 0.03125, 2.0 ** 46 + 0.0078125]
        free = [rnd.uniform(-1, 1) * 10.0 ** rnd.randrange(-12, 14) for _ in range(40000 * MANY)]
        for v in ties + near + odd + free:
            self.assertEqual(V.flux_num(v), pdf._f(v), repr(v))
        self.assertEqual(V.flux_num(0.03125), '0.0312')      # au pair : ni 0,0313 ni autre chose
        self.assertEqual(V.flux_num(0.09375), '0.0938')
        self.assertEqual(V.flux_num(-0.00004), '0')
        for v in (math.inf, -math.inf, math.nan, 1e14, -1e300):
            self.assertIsNone(V.flux_num(v))


@natif
class Ecrire(unittest.TestCase):
    def test_paths_write_the_same_text(self):
        rnd, served = random.Random(2), 0
        for k in range(1500 * MANY):
            p, m, h = path(rnd), matrix(rnd), coord(rnd)
            a, b = both(lambda: pdf.path_ops(p, m))
            self.assertEqual(a, b, k)
            a, b = both(lambda: svg.path_d(p, h))
            self.assertEqual(a, b, k)
            served += FN.lines(p, m, FN.PDF_WORDS) is not None and FN.svg_d(p, h) is not None
        self.assertGreater(served, 1200 * MANY)

    def test_files_are_the_same_bytes(self):
        d = pathlib.Path(tempfile.mkdtemp())
        for seed in range(4 * MANY):
            doc = drawing(seed)
            for mod, ext in ((pdf, 'pdf'), (postscript, 'eps'), (svg, 'svg'), (hpgl, 'plt')):
                f = d / f'a.{ext}'
                mod.write(doc, f)
                got = f.read_bytes()
                with python():
                    mod.write(doc, f)
                self.assertEqual(got, f.read_bytes(), (seed, ext))

    def test_plotter_tracks(self):
        rnd = random.Random(3)
        for k in range(400 * MANY):
            n = rnd.choice((1, 2, 3, 20, 300))
            pts = [(rnd.uniform(0, 3), rnd.uniform(0, 3)) for _ in range(n)]
            if k % 3 == 0:                               # serrés, à égalité au demi-pas du traceur
                pts = [(i * 0.0125, (i % 3) * 0.0125) for i in range(n)]
            doc = Document()
            doc.add(Shape(path=G.Path([G.Contour([G.Line(a, b) for a, b in zip(pts, pts[1:])], k % 2 == 0)])))
            with mock.patch.object(hpgl, 'THIN_CHUNK', rnd.choice((4000, 7, 50))):
                a, b = both(lambda: hpgl.write_text(doc))
            self.assertEqual(a, b, k)


@natif
class LirePdf(unittest.TestCase):
    WORDS = (b'm', b'l', b'c', b'v', b'y', b'h', b're', b'S', b'f', b'f*', b'q', b'Q', b'cm', b'n', b'W', b'rg', b'w')
    ODD = (b'%x (y\n', b'/N#41m', b'/A#zz#e9', b'/', b'\x00', b'+5', b'-.5', b'5.', b'1e3', b'--2', b'1.2.3', b'{',
           b'}', b'\x0b', b'\xe9', b'BIx', b'9' * 400, b'1' + b'0' * 70)
    TEXT = (b'(a(b)\\)c)', b'<4 1>', b'[1 (x) /N]', b'[', b']', b'(', b')', b'>', b'<', b'<<', b'BI', b'true', b'Tj',
            b'[[1] 2]')

    def stream(self, rnd, wild):
        out = []
        for _ in range(rnd.randrange(1, 60)):
            w = rnd.choice(self.WORDS)
            n = {b'm': 2, b'l': 2, b'c': 6, b'v': 4, b'y': 4, b're': 4, b'cm': 6, b'rg': 3, b'w': 1}.get(w, 0)
            n += rnd.random() < 0.02 and rnd.choice((-1, 1))
            out += [b'%.*f' % (rnd.randrange(5), coord(rnd)) for _ in range(n)] + [w]
            if rnd.random() < 0.05:
                out.append(rnd.choice(self.ODD + (self.TEXT if wild else ())))
        return b''.join(t + rnd.choice((b' ', b'\n', b'\r\n', b'  ')) for t in out)

    def test_streams_split_the_same(self):
        rnd, served = random.Random(4), 0
        for k in range(3000 * MANY):
            data = self.stream(rnd, k % 2)
            got, want = FN.pdf_ops(data), pdf.fast_operations(data)
            if got is None:
                continue
            served += 1
            flat = [x for a, op in got for x in ([(a, op)] if op is not None else a.ops())]
            self.assertEqual(bits(flat), bits(want), data)
        self.assertGreater(served, 1500 * MANY)

    def run_ops(self, data, m):
        out, report = [], []
        pdf._run(pdf._operations(data, None), m, None, None, out, report, 0)
        return out, report

    def test_shapes_are_the_same(self):
        rnd = random.Random(5)

        class Flux:
            def __init__(self, data):
                self.data = data

            def get_data(self):
                return self.data
        for k in range(300 * MANY):
            data, m = self.stream(rnd, False), matrix(rnd)
            if FN.pdf_ops(data) is None:
                continue
            a, b = both(lambda: self.run_ops(Flux(data), m))
            self.assertEqual(a, b, data)

    def test_odd_matrix_goes_through_python(self):
        """Une matrice démesurée : la suite de tracés repasse une à une par le chemin d'avant."""
        class Flux:
            def get_data(self):
                return b'1e0 m 1 2 m 3 4 l 9 9 5 6 7 8 v h S'
        big = G.Affine(1e70, 0, 0, 1e70, 0, 0)
        a, b = both(lambda: self.run_ops(Flux(), big))
        self.assertEqual(a, b)
        self.assertEqual(len(a[1][0][1]), 1)

    def test_deep_arrays_are_left_to_python(self):
        self.assertIsNone(FN.pdf_ops(b'[' * 5000 + b']' * 5000 + b' TJ'))


@natif
class LirePostscript(unittest.TestCase):
    HEAD = (b'%!PS-Adobe-3.0\n/M {moveto} def /D /lineto load def /ff {closepath fill} def '
            b'/T {gsave moveto} def\n%%EndProlog\n')
    MOVES = ((b'moveto', 2), (b'm', 2), (b'M', 2), (b'mo', 2), (b'rmoveto', 2))
    WORDS = MOVES + ((b'lineto', 2), (b'L', 2), (b'D', 2), (b'l', 2), (b'curveto', 6), (b'c', 6), (b'v', 4), (b'Y', 4),
                     (b'rlineto', 2), (b'rcurveto', 6), (b'closepath', 0), (b'h', 0))
    REST = ((b'stroke', 0), (b'fill', 0), (b'ff', 0), (b'newpath', 0), (b'gsave', 0), (b'grestore', 0), (b'T', 2),
            (b'clip', 0), (b'n', 0), (b'setrgbcolor', 3), (b'concat', 6), (b'rotate', 1), (b're', 4), (b'arc', 5))
    ODD = (b'% note\n', b'%%BeginData: 3\n1 2 moveto\n%%EndData\n', b'(1 2 moveto)', b'{ 3 4 lineto }', b'[1 2]',
           b'<41>', b'inconnu', b'1_0', b'inf', b'1e400', b'a\\(b', b'7', b'5.e1', b'+.5', b'\x00', b'/m')

    def body(self, rnd):
        out = [b'10 10 moveto']
        for _ in range(rnd.randrange(1, 60)):
            w, n = rnd.choice(self.WORDS if rnd.random() < 0.8 else self.REST)
            n = max(0, n + (rnd.random() < 0.03 and rnd.choice((-1, 1, 70))))
            out += [b'%.*f' % (rnd.randrange(5), coord(rnd)) for _ in range(n)] + [w]
            if rnd.random() < 0.05:
                out.append(rnd.choice(self.ODD))
        return self.HEAD + b''.join(t + rnd.choice((b' ', b'\n', b'\r', b'\t')) for t in out) + b'stroke showpage\n'

    def test_files_read_the_same(self):
        rnd = random.Random(6)
        for k in range(1500 * MANY):
            raw = self.body(rnd)
            a, b = both(lambda: postscript.read_bytes(raw))
            self.assertEqual(a, b, raw)

    def test_move_without_its_numbers(self):
        """« 5 moveto » n'a pas d'effet : la suite prend la matrice du moment, sans toucher au tracé gardé par gsave."""
        for mid in (b'180 rotate 5 moveto', b'gsave 5 moveto', b'2 2 scale gsave moveto'):
            raw = (self.HEAD + b'0 0 moveto 9 9 lineto ' + mid + b' 1 2 lineto 3 4 lineto stroke grestore '
                   b'7 7 lineto stroke\n')
            a, b = both(lambda: postscript.read_bytes(raw))
            self.assertEqual(a, b, mid)

    def test_long_path_is_followed(self):
        raw = self.HEAD + b'0 0 M ' + b'1 2 D 3 4 5 6 7 8 curveto ' * 500 + b'stroke\n'
        postscript.read_bytes(raw)                       # (mots retenus au passage)
        with mock.patch.object(postscript, '_operator', wraps=postscript._operator) as op:
            shapes, report = postscript.read_bytes(raw + b'0 0 M ' + b'1 2 D 3 4 5 6 7 8 curveto ' * 500 + b'stroke\n')
        self.assertEqual([len(c.segments) for s in shapes for c in s.path.contours], [1000, 1000])
        self.assertEqual(report, [])
        self.assertLess(op.call_count, 1100)             # le second tracé : suivi d'un coup


@natif
class LireSvg(unittest.TestCase):
    NEED = {'M': 2, 'L': 2, 'H': 1, 'V': 1, 'C': 6, 'S': 4, 'Q': 4, 'T': 2, 'A': 7, 'Z': 0}

    def d(self, rnd):
        out = ['M 1 2'] if rnd.random() < 0.9 else []
        for _ in range(rnd.randrange(1, 14)):
            c = rnd.choice('MLHVCSQTAAZ')
            for i in range(rnd.choice((1, 1, 2)) if c != 'Z' else 1):
                v = [f'{coord(rnd):.{rnd.randrange(6)}{rnd.choice("fffe")}}' for _ in range(self.NEED[c])]
                if c == 'A':
                    v[0:2] = rnd.choice(((v[0], v[1]), ('5', '5'), ('0', '3'), ('300', '250')))
                    v[3:5] = rnd.choice((['0', '1'], ['1', '0'], ['0', '0'], ['1', '1'], ['01' + v[5]], ['3', '0.5']))
                    if len(v) == 6:                      # drapeaux collés à la valeur qui les suit
                        del v[4]
                if rnd.random() < 0.01:
                    v.append(rnd.choice(('7', '#', 'e', 'x', '٣', '1e999', '')))
                out.append((c if rnd.random() < 0.5 else c.lower()) * (i == 0) + rnd.choice((' ', ',', '\n')).join(v))
        return ' '.join(out)

    def test_paths_read_the_same(self):
        rnd, served = random.Random(7), 0
        for k in range(4000 * MANY):
            d, m = self.d(rnd), matrix(rnd)
            a, b = both(lambda: svg.parse_path(d, m))
            self.assertEqual(a, b, d)
            served += FN.svg_path(d, m) is not None
        self.assertGreater(served, 2500 * MANY)

    def test_messages_are_kept(self):
        for d in ('1 2 L', 'M 1', 'M 1 2 X', 'M 1 2 Z 3 4', 'M 1 2 ! 3', 'M 1 2 A 1 2 3'):
            a, b = both(lambda: svg.parse_path(d, G.Affine()))
            self.assertEqual(a, b)
            self.assertEqual(a[0], 'SvgError', d)


@natif
class LireHpgl(unittest.TestCase):
    OPS = ('PU', 'PD', 'PA', 'PR', 'PD', 'PD', 'pd', 'SP', 'SC', 'IP', 'RO', 'CI', 'AA', 'EA', 'IN', 'PM', 'BZ', 'DT')
    ODD = ('"PD1,2;"', 'LBPD 1,2\x03', 'PE<=AB;', '\x1b.Y', '²', '1e5', '..', '+-3', '\n', ' ')

    def test_files_read_the_same(self):
        rnd = random.Random(8)
        for k in range(1500 * MANY):
            out = ['IN;SP1;']
            for _ in range(rnd.randrange(1, 40)):
                op = rnd.choice(self.OPS)
                n = {'SP': 1, 'SC': 4, 'IP': 4, 'RO': 1, 'CI': 1, 'AA': 3, 'EA': 2, 'IN': 0, 'PM': 1, 'BZ': 6,
                     'DT': 0}.get(op, rnd.choice((0, 1, 2, 4, 40)))
                v = [str(rnd.choice((0, 90, 180, rnd.randrange(-4000, 4000), round(coord(rnd), 3)))) for _ in range(n)]
                out.append(op + rnd.choice((',', ' ')).join(v) + rnd.choice((';', ';', '', '\n')))
                if rnd.random() < 0.05:
                    out.append(rnd.choice(self.ODD))
            text = ''.join(out)

            def read():
                st = hpgl._parse(text)
                return sorted(st.by_pen.items()), st.x, st.y, st.cr, len(st.texts), st.guessed, st.sheets
            a, b = both(read)
            self.assertEqual(a, b, text)

    def test_text_outside_latin_1(self):
        a, b = both(lambda: sorted(hpgl.read_text('SP1;PU0,0;PD10,20,٣;LBé…\x03PD5,5;')[0].items()))
        self.assertEqual(a, b)


class Fichiers(unittest.TestCase):
    """Un dessin écrit puis relu, avec et sans le moteur natif ; vrai aussi sur un poste sans moteur neuf."""

    def test_round_trip(self):
        d = pathlib.Path(tempfile.mkdtemp())
        for seed in range(3 * MANY):
            doc = drawing(100 + seed)
            for mod, ext in ((pdf, 'pdf'), (postscript, 'eps'), (svg, 'svg'), (hpgl, 'plt')):
                f = d / f'a.{ext}'
                mod.write(doc, f)
                a, b = both(lambda: mod.read(f))
                self.assertEqual(a, b, (seed, ext))
                self.assertTrue(any(L.items for L in mod.read(f).layers))

    def test_python_alone(self):
        """Moteur d'avant (`FLUX_API` absent) ou calcul forcé en Python : aucune fonction native."""
        with mock.patch.object(FN, '_mod', object()):
            self.assertIsNone(FN._kit())
        with mock.patch.object(FN, 'FORCE_PYTHON', True):
            self.assertIsNone(FN._kit())
        with python():
            self.assertEqual(pdf.path_ops(G.Path([G.Contour([G.Line((0.03125, -0.0), (1.5, 2.0))], True)]), G.Affine()),
                             ['0.0312 0 m', '1.5 2 l', 'h'])

    def test_collector_waits_while_reading(self):
        """Des centaines de milliers de segments neufs : le ramasse-miettes attend la fin, puis reprend."""
        seen = []
        real = postscript._Reader.run

        def run(reader):
            seen.append(memory.collecting())
            real(reader)
        with mock.patch.object(postscript._Reader, 'run', run):
            postscript.read_bytes(b'%!PS\n0 0 moveto 1 1 lineto stroke\n')
        self.assertEqual(seen, [False])
        self.assertTrue(memory.collecting())
        with self.assertRaises(svg.SvgError):
            svg.read_data(b'pas du SVG')
        self.assertTrue(memory.collecting())


if __name__ == '__main__':
    unittest.main()
