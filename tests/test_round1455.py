"""Round rfaor : contrôles d'un programme plus rapides (« Réécrit en rust une partie du code pour améliorer les perfs »).
Le moteur natif (`cam/fao_native.py`) rend au bit près ce que rend le code Python — lecture du G-code, segments de coupe,
écart entre l'outil et la matière —, et les objets des opérations, lus une fois par calcul, sont les mêmes."""
import copy
import math
import os
import random
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np

from vectordrive.cam import fao_native as FN
from vectordrive.cam import model, ncread, postcheck, rapid_check as RC, simulate, strategies
from vectordrive.core import geom, surface2d
from vectordrive.core.document import Document, Group, Shape

M = model.Move


def python():
    """Le code Python seul, comme avec un moteur natif d'avant ce round."""
    return mock.patch.object(FN, 'NATIVE', None)


def bits(v):
    return struct.pack('<d', v) if isinstance(v, float) else v


def moves_of(tp):
    return [(m.kind, *(bits(v) for v in (m.x, m.y, m.z, m.cx, m.cy)), m.fin, sorted(vars(m))) for m in tp.moves]


def read(tp):
    return (moves_of(tp), [bits(f) for f in tp.feeds], tp.lines, tp.warnings, tp.tool_changes, tp.tool_infos,
            tp.spindles, tp.tapers)


def number(r):
    v = r.choice((r.uniform(-50, 50), r.randint(-9, 9), 0.0, r.uniform(-1e-3, 1e-3), r.uniform(-1e6, 1e6)))
    s = r.choice(('%.3f', '%.0f', '%.4f', '%+.2f', '%.6f')) % v
    if r.random() < 0.15 and '.' in s:
        s = s.replace('0.', '.', 1) if s.lstrip('+-').startswith('0.') else s.rstrip('0')
    return s


def program(r, n):
    """Des lignes ordinaires, et d'autres qui le sont moins : commentaires, cycles, relatif, pouces, plans, arcs par R…"""
    out, x, y = ['%', 'O1000 (ESSAI)', 'G21 G90 G17', 'T1 M06 (FRAISE 2)', 'S8000 M03', 'G0 X0 Y0 Z5'], 0.0, 0.0
    for k in range(n):
        q = r.random()
        num = f'N{10 * k} ' if r.random() < 0.2 else ''
        if q < 0.55:
            words = [c + number(r) for c in 'XYZ' if r.random() < 0.5]
            out.append(num + r.choice(('', 'G1', 'G01 ', 'G0 ', 'G1')) + r.choice(('', ' ')).join(words)
                       + (' F' + number(r).lstrip('+-') if r.random() < 0.2 else ''))
        elif q < 0.8:                                    # arc vrai, centre relatif ou absolu
            cx, cy, R = r.uniform(-20, 20), r.uniform(-20, 20), r.uniform(0.01, 30)
            a, b = r.uniform(0, 6.3), r.uniform(0, 6.3)
            if r.random() < 0.1:
                b = a
            x, y = cx + R * math.cos(a), cy + R * math.sin(a)
            u, v = cx + R * math.cos(b), cy + R * math.sin(b)
            out.append(f'G1 X{x:.4f} Y{y:.4f}')
            i, j = (cx, cy) if r.random() < 0.03 else (cx - x, cy - y)
            out.append(num + f'G{r.choice("23")} X{u:.4f} Y{v:.4f} I{i:.4f} J{j:.4f}')
        else:
            out.append(r.choice((
                '', '   ', '(note)', 'G1 X1 (fin)', 'X1 ; note', 'G91', 'G90', 'G20', 'G21', 'G18', 'G17', 'G19 G2 Y3 Z1 J1 K0',
                'G81 X1 Y2 Z-1 R1', 'X4 Y5', 'G80', 'G2 X5 Y5 R9', 'G3 X1 Y1', 'x5 y6', 'G1 X1 X2', 'G0 G1 X3', 'X1.2.3',
                'X 1 2', 'X-', 'M08', 'T2 M06 (CONE)', 'S900', 'G90.1', 'G91.1', 'G51 T1.5', 'G50', 'G1X+.5Y-.25', 'X5.',
                'G1\tX2\tY3', 'X1E2', 'Xé1', 'I1 J1', 'F', 'G1.0 X3', 'G02', 'Z-0', 'X-0.0 Y0', 'G99', 'G4 P1', 'N5', 'N5 N6 X1')))
    return '\n'.join(out)


def tool(kind='fraise', d=2.0):
    t = model.CamTool(name='F', number=1, diameter=d, kind=kind, spindle=8000, feed=600, plunge=200)
    if kind == 'conique':
        t.angle, t.tip = 60.0, 0.2
    if kind == 'profil':
        t.profile = [(0.2, 0.0), (0.5, 0.4), (d / 2, 1.0)]
    return t


class Native(unittest.TestCase):
    def setUp(self):
        if not FN.ready():
            self.skipTest('moteur natif sans ces fonctions : le code Python sert')

    def test_program_read_the_same(self):
        for seed in range(40):
            r = random.Random(seed)
            text = program(r, 80).replace('\n', r.choice(('\n', '\r\n')))
            for ij in (None, True, False):
                got = read(ncread.read_iso(text, ij_abs=ij))
                with python():
                    self.assertEqual(got, read(ncread.read_iso(text, ij_abs=ij)), (seed, ij))
        for text in ('', '\n\n', 'G1 X1', '%', 'G2 X1 Y1 I0.5 J0.5'):
            got = read(ncread.read_iso(text))
            with python():
                self.assertEqual(got, read(ncread.read_iso(text)), text)

    def test_ordinary_lines_are_read_together(self):
        text = '\n'.join(f'G1 X{k / 10:.1f} Y{k % 7}' for k in range(5000))
        with mock.patch.object(ncread, '_clean', side_effect=ncread._clean) as slow:
            tp = ncread.read_iso(text)
        self.assertEqual((len(tp.moves), slow.call_count, tp.lines[-1]), (5000, 0, 5000))

    def test_cut_segments(self):
        r = random.Random(5)
        for n in [0, 1, 2] + [r.randint(3, 60) for _ in range(60)]:
            tps, big = [], r.choice((1.0, 1.0, 1e-6)) if n > 5 else 1e4
            for _ in range(r.randint(1, 3)):
                ms = [M(r.choice(('rapid', 'feed', 'plunge', 'arc_cw', 'arc_ccw')),
                        *(r.choice((0.0, -0.0, 1.0, r.uniform(-9, 9), r.randint(-3, 3))) * big for _ in range(5)))
                      for _ in range(n)]
                if ms and r.random() < 0.2:              # arc entier, arc sans rayon
                    ms += [M('arc_cw', ms[-1].x, ms[-1].y, 1.0, 3.0, 4.0), M('arc_ccw', 5.0, 5.0, 1.0, ms[-1].x, ms[-1].y)]
                tps.append(model.Toolpath('o', 't', ms))
            got = [a.tobytes() for a in postcheck.cut_segments(tps)]
            with python():
                self.assertEqual(got, [a.tobytes() for a in postcheck.cut_segments(iter(tps))])
        odd = [model.Toolpath('o', 't', [M('rapid', 0, 0, 0), M('feed', math.nan, 1, 0), M('feed', 2, math.inf, 0)])]
        got = postcheck.cut_segments(odd)
        with python():
            self.assertEqual([a.tobytes() for a in got], [a.tobytes() for a in postcheck.cut_segments(odd)])

    def test_gaps(self):
        rng, r = np.random.default_rng(9), random.Random(9)
        for k in range(160):
            t = tool(('fraise', 'boule', 'conique', 'profil')[k % 4], r.choice((0.3, 1.0, 3.0, 6.0)))
            res = r.choice((0.05, 0.1, 0.25))
            run = RC.Run('p', t, steps=[('rapid', 0, 0, 5, 0, 0, 0), ('feed', r.uniform(3, 8), r.uniform(3, 8), -1, 0, 0, 0)])
            box = r.choice((None, (1, 1, -5, 4, 4, 0)))
            m = RC._Map([run], box, r.choice((0.0, 0.5)), int(100 / res ** 2))
            cut = rng.random(m.H.shape) < r.choice((0.0, 0.3, 0.9))
            m.H[cut] = np.minimum(m.H[cut], -rng.random(int(cut.sum())))
            probe = RC._Probe(t, m.res)
            self.assertIsNotNone(probe.native)
            n = r.choice((1, 2, 40))
            P = np.column_stack([rng.uniform(-8, 14, n), rng.uniform(-8, 14, n), rng.uniform(-1.5, 3, n)])
            if r.random() < 0.3:                         # pile entre deux cellules, au ras de la surface
                P[0] = (m.x0 + 2.5 * m.res, m.y0 + 3.5 * m.res, 0.0)
            need = r.choice((0.05, 2.0, 50.0))
            got = probe.gaps(m, P, need)
            probe.native = None
            for a, b in zip(got, probe.gaps(m, P, need)):
                self.assertEqual((a.dtype, a.tobytes()), (b.dtype, b.tobytes()), k)
        probe = RC._Probe(t, m.res)
        self.assertIsNone(FN.rapid_gaps(probe.native, m.H, m.H0, np.array([[0.0, math.nan, 1.0]]), m.x0, m.y0, 1.0, 0.0))

    def test_same_cases_reported(self):
        r = random.Random(3)
        seen = 0
        for _ in range(12):
            t, ms, x, y = tool(r.choice(('fraise', 'conique', 'boule')), r.choice((1.0, 3.0))), [M('rapid', 0, 0, 5)], 0, 0
            for _k in range(40):
                x, y = r.uniform(0, 20), r.uniform(0, 20)
                ms += [M('rapid', x, y, r.choice((5.0, 1.0, 0.02, -0.2))), M('plunge', x, y, -0.5),
                       M('feed', x + 2, y, -0.5), M('arc_ccw', x + 2, y + 2, -0.5, x + 2, y + 1), M('rapid', x + 2, y + 2, 1.0)]
            s = model.CamSetup(tools=[t], operations=[model.Operation(name='A', kind='gravure', tool_id=t.id)])
            tps = [model.Toolpath(s.operations[0].id, t.id, ms)]
            got = RC.check_toolpaths(tps, s, None, top=0.0, max_cells=60000)
            with python():
                self.assertEqual(repr(got), repr(RC.check_toolpaths(tps, s, None, top=0.0, max_cells=60000)))
            seen += len(got)
        self.assertGreater(seen, 20)


class Fallback(unittest.TestCase):
    """Sans ces fonctions dans le moteur natif : tout marche en Python."""

    def test_works_without_the_native_functions(self):
        with python():
            tp = ncread.read_iso('G21 G90\nG0 X0 Y0 Z5\nG1 Z-1 F100\nG2 X2 Y0 I1 J0\nG0 Z5')
            self.assertEqual([m.kind for m in tp.moves], ['rapid', 'plunge', 'arc_cw', 'rapid'])
            self.assertGreater(len(postcheck.cut_segments([tp])[0]), 10)
            self.assertIsNone(RC._Probe(tool(), 0.1).native)
        old = mock.Mock(spec=['STAMP_API'], STAMP_API=1)
        self.assertFalse(getattr(old, 'FAO_API', 0) == FN.API)

    def test_different_math_is_refused(self):
        bad = mock.Mock(fao_math=lambda x, y: (0.0, 0.0, 0.0, 0.0, 0.0))
        with mock.patch.object(FN, 'NATIVE', bad), mock.patch.object(FN, '_SAME_MATH', None):
            self.assertIsNone(FN.iso_reader())
            self.assertIsNone(FN.cut_segments([], 0.005))


class CutRadius(unittest.TestCase):
    def test_one_by_one_as_all_at_once(self):
        for kind in ('fraise', 'boule', 'conique', 'profil'):
            at = simulate.cut_radius_of(tool(kind, 3.0), 1.5, 0.05)
            ds = [0.0, -1.0, 1e-12, 0.3, 0.4, 0.999, 1.0, 5.0, math.inf, math.nan] + [k / 97 for k in range(200)]
            self.assertEqual([at(d) for d in ds], at.many(ds).tolist())


def drawing(r, n):
    d = Document()

    def shape():
        sh = Shape(path=geom.Path([geom.circle((r.uniform(0, 90), r.uniform(0, 90)), 1.0)]), tool=r.randint(1, 3))
        sh.visible = r.random() < 0.9
        if r.random() < 0.05:
            sh.extra[surface2d.OUTLINE] = True
        if r.random() < 0.1:
            sh.extra[strategies.DRAWN_PATH] = True
        return sh

    def group(depth):
        g = Group(children=[group(depth - 1) if depth and r.random() < 0.3 else shape() for _ in range(r.randint(0, 4))])
        g.visible = r.random() < 0.9
        return g
    for _ in range(n):
        d.layers[0].items.append(group(2) if r.random() < 0.3 else shape())
    return d


def every(items):
    for it in items:
        yield it
        if isinstance(it, Group):
            yield from every(it.children)


class SourceItems(unittest.TestCase):
    def test_same_items_in_the_same_order(self):
        for seed in range(60):
            r = random.Random(seed)
            d = drawing(r, 25)
            if seed % 5 == 0:
                d.layers.append(copy.deepcopy(d.layers[0]))     # mêmes identifiants sur deux calques
            ids = [it.id for it in every(d.layers[0].items)]
            token = strategies._LEAVES.set({})
            try:
                for _ in range(12):
                    op = model.Operation(kind='contour', items=r.sample(ids, r.choice((0, 1, 5))) + r.choice(([], ['x'])),
                                         sources=r.sample([1, 2, 3], r.randint(0, 2)))
                    only = r.choice((None, None, [], r.sample(ids, 6)))
                    got = strategies.source_items(d, op, only)
                    inner = strategies._LEAVES.set(None)
                    try:
                        want = strategies.source_items(d, op, only)
                    finally:
                        strategies._LEAVES.reset(inner)
                    self.assertEqual([id(i) for i in got], [id(i) for i in want], seed)
                d.layers[0].items.append(drawing(r, 1).layers[0].items[0])      # objet ajouté : calque relu
                n = len(strategies.source_items(d, model.Operation(kind='contour')))
            finally:
                strategies._LEAVES.reset(token)
            self.assertEqual(n, len(strategies.source_items(d, model.Operation(kind='contour'))))

    def test_drawing_is_read_once_per_computation(self):
        n = 30
        d, s = Document(), model.CamSetup(tools=[tool()])
        s.operations = []
        for k in range(n):
            sh = Shape(path=geom.Path([geom.circle((k * 10.0, 0.0), 3.0)]), tool=1)
            d.add(sh)
            s.operations.append(model.Operation(name=f'o{k}', kind='contour', tool_id=s.tools[0].id, items=[sh.id], depth=0.5))
        with mock.patch.object(surface2d, 'is_outline', side_effect=surface2d.is_outline) as seen:
            tps = strategies.compute_all(d, s)
        self.assertTrue(all(tp.moves for tp in tps))
        self.assertLess(seen.call_count, 6 * n)          # avant : quatre lectures de tout le dessin par opération
        self.assertIsNone(strategies._LEAVES.get())


if __name__ == '__main__':
    unittest.main()
