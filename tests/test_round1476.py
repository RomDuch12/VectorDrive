"""Round dgeo (24/12 : « invest debug improve ») — outils de dessin jugés par leur résultat, avec un contrôle
indépendant (distances, aires, points relus) : segmentation,
approximation, cotes, congés, cercle tangent, ajuster, cadran, règle,
textes sur courbe, codes 2D, imbrication selon la forme."""
import copy
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dgeo.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import barcode, dial, dims, fitcurve, geom as G, graduation  # noqa: E402
from vectordrive.core import nesting, tancircle, trim  # noqa: E402
from vectordrive.core import text as TX  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape, Text  # noqa: E402

A = G.Affine


def line(c, tol=1e-4) -> LineString:
    return LineString(c.flatten(tol))


def gap(a, b) -> float:
    return line(a).hausdorff_distance(line(b))


def near(case, p, q, tol=1e-6):
    case.assertLess(math.dist(p, q), tol, (p, q))


class TestDroites(unittest.TestCase):
    def test_segments_keep_the_start_of_each_curve(self):
        """Segmentation : pas de trou entre deux morceaux, le cercle reste à l'écart demandé."""
        for c in (G.circle((0, 0), 10), G.rect(0, 0, 40, 20, 5), G.arc((0, 0), 10, 0, 90)):
            out = fitcurve.segment(G.Path([c]), 0.01).contours[0]
            for a, b in zip(out.segments, out.segments[1:]):
                near(self, a.end, b.start)
            near(self, out.start, c.start)
            self.assertLess(gap(c, out), 0.02)
            self.assertAlmostEqual(out.length(), c.length(), delta=0.05)


class TestApproximation(unittest.TestCase):
    def test_long_sides_do_not_bulge(self):
        """Un polygone aux angles faibles ne devient pas un cercle."""
        dodecagon = [(30 * math.cos(math.radians(30 * i)), 30 * math.sin(math.radians(30 * i))) for i in range(12)]
        for c in (G.star((0, 0), 20, 8, 3), G.polyline(dodecagon, closed=True)):
            out = fitcurve.approximate(G.Path([c]), 0.01).contours[0]
            self.assertLess(gap(c, out), 0.05)
            self.assertLessEqual(len(out.segments), len(c.close().segments))

    def test_side_then_small_steps(self):
        """Un long côté suivi d'un arc en petits segments : le côté reste droit, l'arc devient courbe."""
        pts = [(0.0, 0.0), (40.0, 0.0)] + [(40 + 10 * math.sin(a), 10 - 10 * math.cos(a))
                                           for a in (math.radians(3 * i) for i in range(1, 61))] + [(0.0, 20.0)]
        c = G.polyline(pts)
        out = fitcurve.approximate(G.Path([c]), 0.01).contours[0]
        self.assertLess(gap(c, out), 0.05)
        self.assertLess(len(out.segments), 15)

    def test_flattened_circle_still_becomes_curves(self):
        c = G.polyline(G.circle((0, 0), 18).flatten(0.01)[:-1], closed=True)
        out = fitcurve.approximate(G.Path([c]), 0.02).contours[0]
        self.assertLessEqual(len(out.segments), 8)
        self.assertTrue(all(isinstance(s, G.Cubic) for s in out.segments))


class TestCotes(unittest.TestCase):
    MOVES = {'90': A.rotation(90, (3, 4)), '-90': A.rotation(-90), '180': A.rotation(180), '30': A.rotation(30),
             'miroir x': A.mirror_x(5), 'miroir y': A.mirror_y(5), 'oblique': A.reflection((0, 0), (1, 1)),
             'échelle': A.scaling(2, 2)}

    def test_value_and_line_follow(self):
        """La valeur et la ligne de cote, comparées au tracé d'avant transformé."""
        rng = random.Random(4)
        for kind in ('horizontale', 'verticale', 'libre'):
            for name, m in self.MOVES.items():
                for _ in range(8):
                    pts = [(rng.uniform(-50, 50), rng.uniform(-50, 50)) for _ in range(2)]
                    d = dims.Dim(kind, pts, rng.choice([-10, 12]), dims.DimStyle(ext_lines=False))
                    e = dims.from_dict(dims.transformed(dims.to_dict(d), m))
                    s = 2 if name == 'échelle' else 1
                    self.assertAlmostEqual(e.value(), d.value() * s, 6, (kind, name))
                    was, now = dims.build(d)[0].transformed(m).contours[0], dims.build(e)[0].contours[0]
                    ends = min(max(math.dist(was.start, now.start), math.dist(was.end, now.end)),
                               max(math.dist(was.start, now.end), math.dist(was.end, now.start)))
                    self.assertLess(ends, 1e-6, (kind, name))

    def test_quarter_turn_changes_axis(self):
        d = dims.to_dict(dims.Dim('horizontale', [(0, 0), (30, 12)], 10))
        self.assertEqual(dims.transformed(d, A.rotation(90))['kind'], 'verticale')
        self.assertEqual(dims.transformed(d, A.translation(3, 4))['kind'], 'horizontale')


class TestConges(unittest.TestCase):
    def test_two_corners_too_close(self):
        """Rayon plus grand que la moitié du côté : pas de contour qui se croise."""
        for kind, size in (('fillet', 7.0), ('chamfer', 7.0), ('fillet', -7.0)):
            out = G.corner_contour(G.rect(0, 0, 14, 10), size, kind)
            self.assertTrue(line(out).is_simple, (kind, size))
        ok = G.corner_contour(G.rect(0, 0, 14, 14), 7.0, 'fillet')         # juste assez de place : un cercle
        self.assertAlmostEqual(abs(ok.signed_area()), math.pi * 49, delta=0.1)
        one = G.corner_contour(G.rect(0, 0, 14, 10), 7.0, 'fillet', {0})   # un seul coin : il a la place
        self.assertAlmostEqual(abs(one.signed_area()), 140 - 49 * (1 - math.pi / 4), delta=0.1)

    def test_implicit_closing_side(self):
        r = G.rect(0, 0, 30, 20)
        got = G.corner_contour(G.Contour(list(r.segments[:-1]), True), 3.0, 'fillet')
        self.assertAlmostEqual(abs(got.signed_area()), abs(G.corner_contour(r, 3.0, 'fillet').signed_area()), 6)


class TestClic(unittest.TestCase):
    def test_tangent_takes_the_clicked_side(self):
        c = G.rect(0, 0, 30, 20)
        for path in (G.Path([c]), G.Path([G.Contour(list(c.segments[:-1]), True)])):
            for p in ((15, 0), (30, 10), (15, 20), (0, 10)):
                _kind, a, b = tancircle.pick(path, p)
                self.assertLess(LineString([a, b]).distance(LineString([p, (p[0] + 1e-9, p[1])])), 1e-6, p)

    def test_trim_on_the_closing_side(self):
        """Contour fermé sans segment de fermeture : le morceau cliqué est ôté, pas un autre."""
        c = G.rect(0, 0, 30, 20)
        cutters = [G.Line((-5, 5), (5, 5)), G.Line((-5, 15), (5, 15))]
        side = next(i for i, s in enumerate(c.segments) if abs(s.point(0.5)[0]) < 1e-9)
        segs = c.segments[side + 1:] + c.segments[:side]                   # le côté gauche ferme le contour
        out = trim.trim(G.Path([G.Contour(list(segs), True)]), cutters, (0, 10))
        self.assertEqual(len(out.contours), 1)
        self.assertAlmostEqual(out.contours[0].length(), 90.0, 6)
        inner = G.Contour(list(G.rect(10, 5, 5, 30).segments), True)       # et il coupe les autres contours
        k = next(i for i, s in enumerate(inner.segments) if abs(s.point(0.5)[0] - 10) < 1e-9)
        implicit = G.Contour(list(inner.segments[k + 1:] + inner.segments[:k]), True)
        got = trim.trim(G.Path([c, implicit]), [], (12.5, 20))
        self.assertAlmostEqual(got.contours[0].length(), 95.0, 6)


class TestCadranRegle(unittest.TestCase):
    MOVES = (A.translation(100, 50), A.rotation(30, (5, 5)), A.scaling(2, 2), A.rotation(90) @ A.translation(3, 4))

    def same(self, g, new):
        """Les graduations refaites, là où elles étaient."""
        a, b = g.children[0].path, new.children[0].path
        self.assertEqual(len(a.contours), len(b.contours))
        for x, y in zip(a.contours, b.contours):
            near(self, x.start, y.start)
            near(self, x.end, y.end)

    def test_dial(self):
        g0 = dial.build(dial.DialSpec(), (10.0, 20.0))
        for m in self.MOVES + (A.mirror_y(4),):
            g = g0.transformed(m)
            d = dict(g.extra['dial'])
            center = tuple(d.pop('center'))
            self.same(g, dial.build(dial.DialSpec.from_dict(d), center))
        self.assertEqual(g0.extra['dial']['center'], [10.0, 20.0])         # l'original ne bouge pas

    def test_graduation_edited_in_the_window(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.close)
        for m in self.MOVES:
            doc = Document()
            g = graduation.build(graduation.GraduationSpec(), (10.0, 20.0)).transformed(m)
            doc.active_layer.items.append(g)
            w.canvas.doc = doc
            with mock.patch.object(w, '_graduation_dialog', side_effect=lambda spec: spec):
                w.edit_graduation(g)
            new = doc.active_layer.items[0]
            self.assertIsNot(new, g)
            self.same(g, new)
        g = graduation.build(graduation.GraduationSpec(), (10.0, 20.0)).transformed(A.mirror_y(4))
        d = g.extra['graduation']
        self.assertAlmostEqual(d['origin'][0], g.children[0].bbox()[0], 6)  # retournée : elle repart de la gauche
        self.assertNotIn('angle', d)


class TestTexte(unittest.TestCase):
    def text(self, **extra) -> Text:
        t = Text(text='Abg 12', font='Arial', size=5.0, extra=extra)
        t.outline = TX.outline_for(t)
        if not t.outline:
            self.skipTest('police absente')
        return t

    def test_rebuilt_where_it_was(self):
        """Un texte sur courbe ou sur arc, transformé puis refait (saisie, variable) : même place, même hauteur."""
        curve = G.arc((0, 0), 40, 150, -120)
        warp = {'center': [0, 0], 'radius': 30.0, 'angle': 90.0, 'clockwise': True, 'mode': 'incline'}
        for extra in ({'on_path': curve}, {'on_path': curve, 'path_offset': 9.0}, {'arc_warp': warp}):
            for m in (A.translation(13, 7), A.rotation(30, (5, 5)), A.rotation(90), A.scaling(2, 2, (3, 3))):
                t = self.text(**extra).transformed(m)
                again = copy.copy(t)
                again.extra = dict(t.extra)
                for a, b in zip(t.outline.bbox(), TX.outline_for(again).bbox()):
                    self.assertAlmostEqual(a, b, delta=0.02)
        self.assertEqual(warp['center'], [0, 0])

    def test_text_taken_off_the_curve_keeps_its_height(self):
        t = self.text(on_path=G.arc((0, 0), 40, 150, -120)).transformed(A.scaling(2, 2))
        t.extra.pop('on_path')
        t.text = 'H'
        bb = TX.outline_for(t).bbox()
        self.assertAlmostEqual(bb[3] - bb[1], 10.0, delta=0.1)


class TestCodes(unittest.TestCase):
    def test_both_copies_of_the_qr_format(self):
        """Les 15 bits du format, relus aux deux endroits de la norme."""
        for text, level in (('A', 'L'), ('A', 'M'), ('A', 'Q'), ('A', 'H'), ('A' * 100, 'M')):
            g = barcode.qrcode(text, level)
            n = len(g)
            first = [g[8][i] for i in range(6)] + [g[8][7], g[8][8], g[7][8]] + [g[14 - i][8] for i in range(9, 15)]
            second = [g[n - 1 - i][8] for i in range(7)] + [g[8][n - 15 + i] for i in range(7, 15)]
            self.assertEqual(first, second, (level, n))
            self.assertTrue(g[n - 8][8])

    def test_datamatrix_beyond_latin1(self):
        """« € » n'est plus « ? » : relu par un lecteur du commerce s'il est là, sinon différent du code de « ? »."""
        self.assertNotEqual(barcode.datamatrix('12 €'), barcode.datamatrix('12 ?'))
        try:
            import numpy as np
            import zxingcpp
        except ImportError:
            return
        for text in ('12 €', 'l’œuvre', 'Série é 12', 'ABC-123'):
            grid = np.pad(np.array(barcode.datamatrix(text)), 3)
            img = np.where(np.kron(grid, np.ones((8, 8), bool)), 0, 255).astype(np.uint8)
            got = zxingcpp.read_barcodes(img)
            self.assertEqual([r.text for r in got], [text])


class TestImbrication(unittest.TestCase):
    def test_margin_kept_by_curves(self):
        """Des disques et des arcs : la marge demandée, au centième."""
        items = [Shape(path=G.Path([G.circle((0, 0), r)])) for r in (13.3, 9.7, 21.1)]
        items += [Shape(path=G.Path([G.ellipse((0, 0), 17, 8, 35)]))]
        plate = Plate(width=120, height=90)
        for corner in ('haut_gauche', 'bas_droit'):
            spec = nesting.NestSpec(margin=3.0, gap=1.0, copies=1)
            spec.shape, spec.tighten, spec.precision, spec.corner = True, False, 1.0, corner
            res = nesting.nest(items, plate, spec)
            self.assertEqual(len(res.placed), 4)
            for it, m in res.placed:
                b = it.path.transformed(m).bbox()
                self.assertGreater(min(b[0] - 3, b[1] - 3, 117 - b[2], 87 - b[3]), -0.0101, (corner, b))


if __name__ == '__main__':
    unittest.main()
