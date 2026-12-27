"""Round « vtexte » (24/12) : textes, points minimaux, longueurs, hachures et imbrication selon la forme plus vite,
mémoire rendue à la fermeture d'un onglet. Le résultat est celui du code Python resté en place, au bit près, avec le
moteur natif et sans lui ; rien n'est gardé d'un geste à l'autre."""
import gc
import math
import os
import random
import tempfile
import unittest
import weakref
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import curvefit, fitcurve, fonts, geom, hatch, memory, nesting_shape  # noqa: E402
from vectordrive.core import text as TX  # noqa: E402
from vectordrive.core import texte_native as TN  # noqa: E402
from vectordrive.core.document import Document, Shape, Text  # noqa: E402

app = QApplication.instance() or QApplication([])
natif = unittest.skipIf(TN.NATIVE is None, 'moteur natif sans ces fonctions : repli Python')
SEEDS = int(os.environ.get('RVTEXTE_TIRAGES', '40'))


def python():
    """Tout en Python le temps du bloc."""
    return mock.patch.object(TN, 'NATIVE', None)


def curve(rnd, n: int) -> tuple:
    """(points, tangentes) d'une courbe de n points, lisse ou bruitée."""
    size = 10 ** rnd.uniform(-1, 2.5)
    t = np.linspace(0.0, rnd.uniform(0.3, 7.0), n)
    P = np.column_stack([np.cos(t) * size, np.sin(t * rnd.uniform(0.4, 2.0)) * size]) + rnd.uniform(-300, 300)
    if rnd.random() < 0.4:
        P = P + np.array([[rnd.gauss(0, size * 1e-3) for _ in range(2)] for _ in range(n)])
    return P, fitcurve._unit(P[1] - P[0]), fitcurve._unit(P[-2] - P[-1]), size


def segment(rnd, k: float):
    p = [(rnd.uniform(-k, k), rnd.uniform(-k, k)) for _ in range(4)]
    return rnd.choice([geom.Line(*p[:2]), geom.Cubic(*p), geom.Conic(*p[:3], rnd.uniform(0.1, 2.5))])


class TestAjustement(unittest.TestCase):
    def test_same_segments(self):
        for seed in range(SEEDS):
            rnd = random.Random(seed)
            P, t0, t1, size = curve(rnd, rnd.choice([3, 4, 7, 8, 9, 40, 65, 129, 400]))
            tol = size * 10 ** rnd.uniform(-4, -1)
            want = [fitcurve._to_segment(c, tol) for c in fitcurve.fit_points(P, t0, t1, tol)]
            self.assertEqual(repr(fitcurve.fit_segments(P, t0, t1, tol)), repr(want), seed)
            with python():
                self.assertEqual(repr(fitcurve.fit_segments(P, t0, t1, tol)), repr(want), seed)

    @natif
    def test_native_is_used(self):
        P, t0, t1, _size = curve(random.Random(3), 60)
        self.assertIsNotNone(TN.fit_segments(P, t0, t1, 0.01))
        with mock.patch.object(fitcurve, 'fit_points', side_effect=AssertionError('refait en Python')):
            fitcurve.fit_segments(P, t0, t1, 0.01)

    def test_odd_points_left_to_python(self):
        """Points confondus ou valeurs non finies : le moteur natif rend la main."""
        P = np.zeros((5, 2))
        self.assertIsNone(TN.fit_segments(P, np.array([1.0, 0.0]), np.array([-1.0, 0.0]), 0.01))
        P = np.array([[0.0, 0.0], [math.nan, 1.0], [2.0, 0.0]])
        self.assertIsNone(TN.fit_segments(P, np.array([1.0, 0.0]), np.array([-1.0, 0.0]), 0.01))

    def test_whole_contours(self):
        """Simplifier et points minimaux : le même tracé avec et sans moteur natif."""
        rnd = random.Random(8)
        for k in range(4):
            pts = [((20 + k + 3 * math.sin(a / 9) + rnd.gauss(0, 2e-3)) * math.cos(a / 40),
                    (20 + 3 * math.cos(a / 11)) * math.sin(a / 40)) for a in range(251)]
            c = geom.Contour([geom.Line(a, b) for a, b in zip(pts, pts[1:])], False)
            got = [fitcurve.approximate_contour(c, 0.02), curvefit.minimal_contour(c, 0.02)]
            with python():
                want = [fitcurve.approximate_contour(c, 0.02), curvefit.minimal_contour(c, 0.02)]
            self.assertEqual(repr(got), repr(want))


class TestLongueurs(unittest.TestCase):
    def test_same_lengths(self):
        rnd = random.Random(5)
        for n in (1, 127, 128, 129, 300):
            segs = [segment(rnd, 10 ** rnd.uniform(-3, 3)) for _ in range(n)]
            with python(), mock.patch.object(geom, '_LENGTHS_BY', 10 ** 9):
                want = geom.batch_lengths(segs)          # d'un bloc : le calcul d'avant
            self.assertEqual(repr(geom.batch_lengths(segs)), repr(want), n)
            with python():
                self.assertEqual(repr(geom.batch_lengths(segs)), repr(want), n)


def old_lines(polys, spacing: float, angle: float) -> list:
    """`hatch._lines` d'avant, trait par trait : mêmes formules, un trait sur deux parcouru à l'envers."""
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    edges = []
    for P in polys:
        if len(P) < 3:
            continue
        q = np.stack([P[:, 0] * ca + P[:, 1] * sa, -P[:, 0] * sa + P[:, 1] * ca], 1)
        edges.append(np.concatenate([q, np.roll(q, -1, axis=0)], 1))
    E = np.concatenate(edges)
    out, back = [], False
    lo, hi = min(E[:, 1].min(), E[:, 3].min()), max(E[:, 1].max(), E[:, 3].max())
    for k in range(math.floor(lo / spacing) + 1, math.ceil(hi / spacing)):
        y = k * spacing
        xs = sorted(x0 + (x1 - x0) * ((y - y0) / (y1 - y0)) for x0, y0, x1, y1 in E.tolist()
                    if (y0 <= y < y1) or (y1 <= y < y0))
        if not xs:
            continue
        row = [(p, q) for p, q in zip(xs[::2], xs[1::2]) if q - p > 1e-9]
        row = [(q, p) for p, q in reversed(row)] if back else row
        back = not back
        out += [((p * ca - y * sa, p * sa + y * ca), (q * ca - y * sa, q * sa + y * ca)) for p, q in row]
    return out


class TestHachures(unittest.TestCase):
    def test_same_lines_ordinary_numbers(self):
        polys = [np.array(c.flatten(0.01), float) for c in
                 (geom.circle((3.0, 4.0), 7.3), geom.rect(-20.0, -3.0, 11.0, 9.0), geom.circle((3.0, 4.0), 2.1))]
        polys.insert(1, np.array([[0.0, 0.0], [1.0, 1.0]]))       # trop court : passé, comme avant
        for angle in (0.0, 33.3, 90.0):
            got, want = hatch._lines(polys, 0.37, angle), old_lines(polys, 0.37, angle)
            self.assertEqual(got, want)                  # au bit près
            self.assertEqual({type(v) for a, b in got for v in (*a, *b)}, {float})      # avant : np.float64

    def test_nothing_to_fill(self):
        self.assertEqual(hatch._lines([], 0.5, 0.0), [])
        self.assertEqual(hatch._lines([np.array([[0.0, 0.0], [1.0, 1.0]])], 0.5, 0.0), [])

    def test_collector_waits_to_the_end(self):
        """L'encombrement et les longueurs aussi, pas seulement les traits."""
        seen = []
        old = geom.batch_lengths

        def spy(segs):
            seen.append(memory.collecting())
            return old(segs)
        with mock.patch.object(geom, 'batch_lengths', spy):
            hatch.build_from(geom.Path([geom.rect(0, 0, 30, 20)]), hatch.HatchSpec(spacing=0.5))
        self.assertTrue(seen)
        self.assertNotIn(True, seen)
        self.assertTrue(memory.collecting())


class TestImbrication(unittest.TestCase):
    def pose(self, mask):
        p = nesting_shape._Pose.__new__(nesting_shape._Pose)
        p.mask, p.area, p.reach = mask, int(mask.sum()), 0
        p._halo, p._spectrum, p._native = mask, None, {}
        return p

    def test_same_place(self):
        """La première place libre, dans les deux sens, à mesure que la plaque se remplit : force brute."""
        for seed in range(max(6, SEEDS // 4)):
            gen, rnd = np.random.default_rng(seed), random.Random(seed)
            for vertical in (False, True):
                sheet = nesting_shape._Sheet(rnd.randint(20, 40), rnd.choice([30, 64, 65, 100]), vertical)
                for _ in range(8):
                    mask = gen.random((rnd.randint(1, 12), rnd.randint(1, 25))) < 0.8
                    mask[0, 0] = True
                    p, (h, w) = self.pose(mask), mask.shape
                    spots = [(r, c) for r in range(sheet.ny - h + 1) for c in range(sheet.nx - w + 1)
                             if not (sheet.occupied[r:r + h, c:c + w] & mask).any()]
                    want = min(spots, key=lambda s: s[::-1] if vertical else s, default=None)
                    if p.area > sheet.ny * sheet.nx - sheet.used:
                        want = None
                    self.assertEqual(sheet.find(p), want, (seed, vertical))
                    with python():
                        sheet._board = None
                        self.assertEqual(sheet.find(p), want, (seed, vertical))
                    if want is not None:
                        sheet.put(p, *want)

    @natif
    def test_no_fourier(self):
        sheet = nesting_shape._Sheet(30, 30)
        sheet.put(self.pose(np.ones((5, 5), bool)), 0, 0)
        with mock.patch.object(np.fft, 'rfft2', side_effect=AssertionError('transformée de Fourier')):
            self.assertEqual(sheet.find(self.pose(np.ones((4, 4), bool))), (0, 5))


class FakeFont:
    """Une police TrueType d'essai : sa table de caractères, comptée."""
    asked = 0

    def __init__(self, shift):
        self.shift = shift

    def getBestCmap(self):
        FakeFont.asked += 1
        return {ord(c): f'g{ord(c)}' for c in 'AVOT'}


class TestCrenage(unittest.TestCase):
    def fonts(self, shift):
        return (mock.patch.object(fonts, 'load', lambda *_a: FakeFont(shift)),
                mock.patch.object(fonts, 'kerning', lambda *_a: lambda a, b: shift + int(a[1:]) - int(b[1:])))

    def test_pairs_as_before(self):
        ff = ('essai_vtexte.ttf', 0)
        a, b = self.fonts(-3)
        with a, b:
            FakeFont.asked = 0
            kern = TX._kerner(ff)
            self.assertEqual(FakeFont.asked, 0)          # une seule lettre : la police n'est pas ouverte
            pairs = [(p, q) for p in 'AVOTé' for q in 'AVOTé'] * 3
            got = [kern(p, q) for p, q in pairs]
            self.assertEqual(FakeFont.asked, 1)          # avant : une fois par paire
            self.assertEqual(got, [TX._kern(ff, p, q) for p, q in pairs])

    def test_changed_font_is_read_again(self):
        ff = ('essai_vtexte.ttf', 0)
        a, b = self.fonts(-3)
        with a, b:
            before = TX._kerner(ff)('A', 'V')
        a, b = self.fonts(12)
        with a, b:
            self.assertEqual(TX._kerner(ff)('A', 'V'), before + 15)

    def test_builtin_font(self):
        ff = fonts.find_font('VD Géo')
        kern = TX._kerner(ff)
        for p, q in ('AV', 'To', 'LT', 'nn'):
            self.assertEqual(kern(p, q), TX._kern(ff, p, q))

    def test_outlines_in_one_go(self):
        d = Document()
        for k in range(3):
            d.add(Text(text=f'AV{k}', font='VD Géo', size=5.0))
        for it in d.iter_leaves():
            it.outline = None
        seen, old = [], TX.outline_for

        def spy(t, *a, **k):
            seen.append(memory.collecting())
            return old(t, *a, **k)
        with mock.patch.object(TX, 'outline_for', spy):
            self.assertEqual(TX.ensure_outlines(d), 3)
        self.assertEqual(seen, [False] * 3)
        self.assertTrue(all(it.outline for it in d.iter_leaves()))
        self.assertEqual(TX.ensure_outlines(d), 0)


def big_document(n: int) -> Document:
    d = Document()
    d.add(Shape(path=geom.Path([geom.rect(k % 100, k // 100, 0.5, 0.5) for k in range(n)])))
    return d


class TestMemoire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.modified = False
        cls.win.close()
        cls.win.deleteLater()

    def close(self, doc) -> tuple:
        """(dessin encore vivant ?, collectes demandées) après l'ouverture et la fermeture de son onglet."""
        w = self.win
        path = os.path.join(tempfile.mkdtemp(), 'essai.vdz')
        w._open_in_tab(doc, path)
        w._links_state()                                 # la barre d'état a regardé ses liens
        ref = weakref.ref(doc)
        del doc
        w.modified = False
        with mock.patch.object(memory, 'give_back') as back:
            self.assertTrue(w.close_tab(w.doc_index, answer='non'))
            for _ in range(5):
                app.processEvents()
        return ref, back.call_count

    def test_large_drawing_given_back(self):
        with mock.patch.object(memory, 'LARGE', 2000):
            doc = big_document(700)
            self.assertTrue(memory.is_large(doc))
            holder = [doc]
            del doc
            ref, count = self.close(holder.pop())
        gc.collect()
        self.assertIsNone(ref())                         # avant : retenu par la recherche des copies liées
        self.assertEqual(count, 1)

    def test_small_drawing_left_alone(self):
        ref, count = self.close(big_document(5))
        gc.collect()
        self.assertIsNone(ref())
        self.assertEqual(count, 0)

    def test_links_follow_the_drawing(self):
        """Un autre dessin : une autre mémoire des liens ; le même : la même."""
        w = self.win
        a = w._links_state()
        self.assertIs(w._links_state(), a)
        old = w.canvas.doc
        try:
            w.canvas.doc = Document()
            self.assertIsNot(w._links_state(), a)
        finally:
            w.canvas.doc = old


class TestBarreDeTexte(unittest.TestCase):
    def test_all_texts_laid_out(self):
        from vectordrive.ui.textbar import TextFormat
        texts = [Text(text=f'Repère {k}', font='VD Géo', size=4.0) for k in range(3)]
        seen, old = [], TX.outline_for

        def spy(t):
            seen.append(memory.collecting())
            return old(t)
        with mock.patch.object(TX, 'outline_for', spy):
            TextFormat._lay_out(texts)
        self.assertEqual(seen, [False] * 3)
        self.assertEqual([repr(t.outline.contours) for t in texts], [repr(old(t).contours) for t in texts])


if __name__ == '__main__':
    unittest.main()
