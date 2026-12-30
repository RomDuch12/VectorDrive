"""Round 1528 — décalage d'une région forme par forme, crénage lu dans les octets de la police, départ le plus proche
par le moteur natif, passes à mi-pas du fond d'une gravure, aperçu de « Pièce du dessin » sans calcul fait deux fois."""
import math
import os
import random
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import shapely

import tests  # noqa: F401 — réglages isolés
from vectordrive.cam import advanced as A, model as M, post_native as PN, strategies as S
from vectordrive.core import brep as B, fonts, geom, pathops, progress, stepdraw as D
from vectordrive.core.document import Document, Shape
from vectordrive.core.geom import Path


def letters(n: int = 8, seed: int = 4) -> list:
    """n × n étoiles, ronds et rectangles écartés de 14 mm, un trou dans un sur trois."""
    r = random.Random(seed)
    out = []
    for k in range(n * n):
        x, y, s = 14 * (k % n), 14 * (k // n), r.uniform(6, 12)
        out.append(geom.star((x, y), s / 2, s / 3, 5, 10 * k) if k % 3 == 0 else geom.circle((x, y), s / 2) if k % 3 == 1
                   else geom.rect(x - s / 2, y - s / 2, s, s, 0.0))
        if k % 3 == 1:
            out.append(geom.circle((x, y), s / 5))
    return out


def region(contours):
    return S.region([Path(contours)], 0.01)


class TestOffsetRegion(unittest.TestCase):
    def test_same_as_one_buffer(self):
        shapes = region(letters())
        plate = shapely.box(*shapes.buffer(5).bounds).difference(shapes)
        for g in (shapes, plate):
            for d in (-1.0, -0.3, 0.3, 1.0, 4.0):
                for join, limit in (('round', 5.0), ('mitre', 4.0), ('bevel', 5.0)):
                    with self.subTest(geom=g.geom_type, d=d, join=join):
                        want = g.buffer(d, quad_segs=6, join_style=join, mitre_limit=limit)
                        got = pathops.offset_region(g, d, 6, join, limit)
                        self.assertTrue(got.is_valid)
                        self.assertLess(got.symmetric_difference(want).area, 1e-3)

    def test_done_shape_by_shape(self):
        shapes = region(letters())
        with mock.patch.object(pathops, '_by_forms', wraps=pathops._by_forms) as many:
            pathops.offset_region(shapes, 1.0, 8, 'mitre')
            pathops.offset_region(shapes, 9.0)
            self.assertEqual(many.call_count, 2)
            pathops.offset_region(shapes, 0.001)         # petit décalage arrondi : d'un tenant
            pathops.offset_region(region(letters(2)), 1.0, 8, 'mitre')
            self.assertEqual(many.call_count, 2)

    def test_other_geometries(self):
        line = shapely.LineString([(0, 0), (5, 0)])
        self.assertTrue(pathops.offset_region(line, 1.0).equals(line.buffer(1.0)))
        self.assertTrue(pathops.offset_region(shapely.Polygon(), 1.0).is_empty)
        self.assertTrue(pathops.offset_region(region(letters()), -50.0).is_empty)

    def test_geos_trouble_falls_back(self):
        shapes = region(letters())
        with mock.patch.object(pathops, '_by_forms', side_effect=shapely.errors.GEOSException('x')):
            got = pathops.offset_region(shapes, 9.0)
        self.assertTrue(got.equals(shapes.buffer(9.0)))

    def test_cancel(self):
        task = progress.Task('essai')
        token = progress.attach(task)
        try:
            task.cancel()
            with self.assertRaises(progress.Cancelled):
                pathops.offset_region(region(letters()), 9.0)
        finally:
            progress.detach(token)


class TestFloorShells(unittest.TestCase):
    def test_nothing_left_between_passes(self):
        """Tout le fond est à moins de 0,76 pas d'un tour, sauf les coins."""
        fs = 0.4
        for base in (shapely.box(0, 0, 20, 2.3), region(letters(3)), shapely.box(0, 0, 9, 9).difference(
                shapely.Point(4, 4).buffer(2.2))):
            shells = A._floor_shells(base, fs, 6, 0.01)
            self.assertGreater(len(shells), 1)
            lines = shapely.union_all([shapely.boundary(g) for g in shells])
            far = base.difference(lines.buffer(0.76 * fs, quad_segs=16)).buffer(-0.02)
            self.assertLess(max((p.length for p in shapely.get_parts(far)), default=0.0), 5 * fs)
            for a, b in zip(shells, shells[1:]):
                self.assertTrue(a.buffer(1e-6).covers(b))


class TestKerning(unittest.TestCase):
    def files(self):
        out = []
        for name in ('Arial', 'Calibri', 'Segoe UI', 'Times New Roman', 'Verdana', 'DejaVu Sans'):
            got = fonts.find_font(name)
            if got and str(got[0]).lower().endswith(('.ttf', '.otf', '.ttc')):
                out.append((str(got[0]), got[1]))
        return out

    def test_same_as_python(self):
        from fontTools.ttLib import TTFont
        done = 0
        for path, index in self.files():
            f, g = (TTFont(path, fontNumber=index, lazy=True) for _k in range(2))
            self.addCleanup(f.close)
            self.addCleanup(g.close)
            fast = fonts._native_kerning(f)
            if fast is None:
                continue
            slow, cmap = fonts._python_kerning(g), f.getBestCmap()
            names = [cmap[c] for c in range(33, 256) if c in cmap]
            for a in names[:110]:
                for b in names[:110]:
                    self.assertEqual(fast(a, b), slow(a, b), (path, a, b))
            self.assertFalse(f.isLoaded('GPOS'))         # jamais décodée en entier
            done += 1
        if not done:
            self.skipTest('aucune police à crénage GPOS sur ce poste')

    def test_broken_table_goes_to_python(self):
        class Font(dict):
            def isLoaded(self, _tag):
                return False

            def getTableData(self, _tag):
                return b'\x00\x01\x00\x00\x00\x0a\x00\x0c\x00\xff'
        self.assertIsNone(fonts._native_kerning(Font(GPOS=1)))
        self.assertIsNone(fonts._native_kerning(Font()))


class TestStart(unittest.TestCase):
    def test_nearest_vertex(self):
        r = random.Random(6)
        for k in range(400):
            digits = r.choice((0, 2, 12))                # (à l'unité : des égalités, le premier sommet l'emporte)
            pts = [(round(r.uniform(-9, 9), digits), round(r.uniform(-9, 9), digits)) for _j in range(r.randint(9, 40))]
            pts.append(pts[0])
            here = (round(r.uniform(-9, 9), digits), round(r.uniform(-9, 9), digits), 0.0)
            want = min(range(len(pts) - 1), key=lambda i: math.dist(pts[i], here[:2]))
            if PN.ready():
                self.assertEqual(PN.start_rank(pts, here), want)
            self.assertEqual(S._start_nearest(pts, True, here)[0], pts[want])
        self.assertIsNone(PN.start_rank([(0.0, float('nan'))] * 12, (0.0, 0.0)))


class TestTightPassage(unittest.TestCase):
    def test_slit_as_wide_as_the_tool(self):
        """Une poche dont un bras est large comme la fraise, à un dixième de micron près : traversé tout droit, et non par
        des dizaines de milliers de boucles (165 s de calcul)."""
        from outils import fuzz_cam as F
        r = random.Random(401043)
        r.choice(range(19))
        doc = Document()
        doc.add(Shape(path=F.drawing(r), tool=1))
        t = M.CamTool(name='f', diameter=0.5, step_down=0.5, cut_length=10)
        op = M.Operation(kind='trochoidal', tool_id=t.id, depth=0.2, troch_geom='poche', corner_opt=True)
        tp = S.compute(doc, M.CamSetup(tools=[t], operations=[op]), op)
        self.assertGreater(len(tp.moves), 1000)
        self.assertLess(len(tp.moves), 20000)


class TestPlateMesh(unittest.TestCase):
    @staticmethod
    def volume(t) -> float:
        return float(np.einsum('ij,ij->i', t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)

    def test_volume_and_closed(self):
        for b in D.bodies(Path(letters(3)), 3.0):
            t = B.mesh(b, touch=set())
            self.assertTrue(np.array_equal(t, B.mesh(b)))
            edges: dict = {}
            for tri in np.round(t, 7).tolist():
                for i in range(3):
                    e = (tuple(tri[i]), tuple(tri[(i + 1) % 3]))
                    edges[e] = edges.get(e, 0) + 1
            self.assertTrue(all(edges.get((q, p)) == n for (p, q), n in edges.items()))
            self.assertAlmostEqual(self.volume(t) / B.volume(b), 1.0, delta=0.005)

    def test_checks_kept(self):
        two = [B.Circle(0, 0, 5), B.Circle(4, 0, 5)]
        for loops in (two, [B.Circle(0, 0, 5), B.Circle(0, 0, 5)]):
            with self.assertRaises(B.BrepError):
                B.check(B.Body('x', [B.Slab(0.0, 2.0, loops)]))
        with self.assertRaises(D.DrawError):
            D.bodies(Path([geom.circle((0, 0), 5), geom.circle((4, 0), 5)]), 2.0)


if __name__ == '__main__':
    unittest.main()
