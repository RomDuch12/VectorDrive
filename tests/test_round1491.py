"""Round 1491 : FAO, tracés fermés qui se croisent. La finition d'une rainure trochoïdale en oubliait un morceau, le
trait épais du laser n'en marquait qu'une partie, le fil d'électroérosion passait du mauvais côté d'une boucle sans un
mot. Jugé point par point, distances calculées ici, sans shapely ni l'application."""
import math
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np

from vectordrive.cam import model as M, strategies as S
from vectordrive.cam.model import arc_points
from vectordrive.core import geom
from vectordrive.core.document import Document, Plate, Shape

#: un tracé croisé que la rainure (10 mm, outil Ø 4) couvre presque entier
SLOT = [(1.07, 4.99), (6.18, 0.52), (4.51, 7.19), (2.78, 0.32)]
EIGHT = [(35 + 20 * math.sin(w), 25 + 16 * math.sin(2 * w)) for w in np.linspace(0, 2 * math.pi, 120, endpoint=False)]
SQUARE = [(10, 10), (30, 10), (30, 30), (10, 30)]


def dist(points, a, b):
    """Distance de chaque point au plus proche des segments a → b."""
    out = np.full(len(points), 1e9)
    for p, q in zip(np.asarray(a, float), np.asarray(b, float)):
        d = q - p
        length = float(d @ d)
        t = np.clip(((points - p) @ d) / length, 0, 1) if length else np.zeros(len(points))
        out = np.minimum(out, np.hypot(*(points - p - t[:, None] * d).T))
    return out


def grid(pts, margin, n=90):
    lo, hi = np.min(pts, 0) - margin, np.max(pts, 0) + margin
    x, y = np.meshgrid(np.linspace(lo[0], hi[0], n), np.linspace(lo[1], hi[1], n))
    return np.c_[x.ravel(), y.ravel()]


def compute(shapes, op, tool=None, plate=None):
    doc, setup = Document(), M.CamSetup()
    if plate:
        doc.plate = plate
    for s in shapes:
        path = s if isinstance(s, geom.Path) else geom.Path([geom.polyline(s, True)])
        doc.layers[0].items.append(Shape(path=path))
    if tool:
        setup.tools = [tool]
        op = dict(op, tool_id=tool.id)
    setup.operations = [M.Operation(**op)]
    return S.compute(doc, setup, setup.operations[0])


def cuts(tp, z):
    a, b, prev = [], [], None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid':
            pts = [prev] + (list(arc_points(prev, m, 0.002)) if m.is_arc else [(m.x, m.y, m.z)])
            for p, q in zip(pts, pts[1:]):
                if max(p[2], q[2]) <= z + 1e-6:
                    a.append(p[:2])
                    b.append(q[:2])
        prev = (m.x, m.y, m.z)
    return a, b


class Slot(unittest.TestCase):
    def test_finishing_covers_the_whole_slot(self):
        d, width = 4.0, 10.0
        tool = M.CamTool(id='f', name='F', kind='fraise', diameter=d, number=1, cut_length=9)
        for k in range(len(SLOT)):                       # le défaut dépend du sommet de départ
            ring = SLOT[k:] + SLOT[:k]
            tp = compute([ring], dict(kind='trochoidal', depth=1.0, troch_geom='rainure', troch_slot=width,
                                      troch_mode='manuel', troch_fin_n=1, troch_fin_e=0.1), tool)
            p = grid(ring, width)
            line, tooled = dist(p, ring, ring[1:] + ring[:1]), dist(p, *cuts(tp, -1.0))
            with self.subTest(depart=k):
                self.assertFalse(((line < width / 2 - 0.03) & (tooled > d / 2 + 0.01)).any(), 'matière oubliée')
                self.assertFalse(((line > width / 2 + 0.03) & (tooled < d / 2 - 0.01)).any(), 'matière mordue')

    def test_a_side_of_an_eight_says_what_is_left(self):
        tool = M.CamTool(id='f', name='F', kind='fraise', diameter=2.0, number=1, cut_length=9)
        op = dict(kind='trochoidal', depth=1.0, troch_geom='rainure', troch_mode='manuel')
        for side in ('gauche', 'droite'):
            self.assertTrue(any('se croise' in w for w in compute([EIGHT], dict(op, troch_side=side), tool).warnings))
            self.assertFalse(any('se croise' in w for w in compute([SQUARE], dict(op, troch_side=side), tool).warnings))

    def test_a_side_of_an_open_crossed_line_says_what_is_left(self):
        tool = M.CamTool(id='f', name='F', kind='fraise', diameter=2.0, number=1, cut_length=9)
        op = dict(kind='trochoidal', depth=1.0, troch_geom='rainure', troch_mode='manuel')
        for pts, said in (([(0, 0), (60, 60), (60, 0), (0, 60)], True), ([(0, 0), (60, 0), (60, 40), (0, 40)], False)):
            line = geom.Path([geom.polyline(pts, False)])
            for side in ('gauche', 'droite'):
                got = compute([line], dict(op, troch_side=side), tool).warnings
                self.assertEqual(any('ouvert se croise' in w for w in got), said, (side, got))


class LaserLine(unittest.TestCase):
    def test_thick_line_marked_everywhere(self):
        tool = M.CamTool(id='l', name='L', kind='laser', diameter=0.05, number=1)
        star = [(10 + 8 * math.cos(math.radians(90 + 144 * k)), 10 + 8 * math.sin(math.radians(90 + 144 * k)))
                for k in range(5)]
        for ring, far in ((EIGHT, 0.75), (star, 1.8), (SQUARE, 0.75)):   # les pointes de l'étoile sont en onglet
            tp = compute([ring], dict(kind='laser', depth=0.0, line_width=1.0, line_step=0.1), tool)
            p = grid(ring, 1.0, 150)
            line, beam = dist(p, ring, ring[1:] + ring[:1]), dist(p, *cuts(tp, 1.0))
            self.assertFalse(((line < 0.4) & (beam > 0.105)).any(), 'trait non marqué')
            self.assertFalse(((line > far) & (beam < 0.05)).any(), 'marqué hors du trait')


class Wire(unittest.TestCase):
    def cut(self, shapes, side='exterieur'):
        tp = compute(shapes, dict(kind='fil_edm', side=side, order_mode='dessin'), plate=Plate(70, 50, thickness=5.0))
        return tp, next(c for c in tp.cycles if c.get('kind') == 'fil_edm')

    def test_an_eight_is_refused_on_one_side(self):
        for ring in (EIGHT, EIGHT[::-1]):
            for side in ('exterieur', 'interieur'):
                got = self.cut([ring], side)[0].warnings
                self.assertTrue(any(w.startswith('BLOQUANT') and 'se croise' in w for w in got), got)
            self.assertFalse(any('se croise' in w for w in self.cut([ring], 'sur')[0].warnings))
        self.assertFalse(any('se croise' in w for w in self.cut([SQUARE])[0].warnings))
        ring = [(10, 10), (30, 10), (30, 30.1), (30.1, 30), (10, 30)]     # un coin dépassé de 0,1 mm : rien à dire
        self.assertFalse(any('se croise' in w for w in self.cut([ring])[0].warnings))

    def test_hole_in_either_lobe_is_a_hole(self):
        for ring in (EIGHT, EIGHT[::-1]):
            for x in (22, 48):
                cy = self.cut([geom.Path([geom.circle((x, 25), 3)]), ring])[1]
                self.assertEqual([c['cote'] for c in cy['contours']], ['interieur', 'exterieur'], x)


class Common(unittest.TestCase):
    def test_same_buffer_when_nothing_crosses(self):
        import shapely
        lines = [shapely.LineString(SQUARE + SQUARE[:1]), shapely.LineString([(0, 0), (9, 9), (9, 0), (0, 9)])]
        for g, h in zip(S.widened(lines, 1.5, 8), shapely.buffer(lines, 1.5, quad_segs=8)):
            self.assertEqual(shapely.to_wkb(g), shapely.to_wkb(h))
        self.assertEqual(S.crossed_faces(SQUARE), [])
        self.assertEqual({t for _f, t in S.crossed_faces(EIGHT)}, {1, -1})


if __name__ == '__main__':
    unittest.main()
