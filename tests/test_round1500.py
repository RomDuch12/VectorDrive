"""Round « rposts2 » (25/12) : cycles machine quand le brut dépasse de la plaque, laser en morceaux, filets enroulés."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: E402,F401

from vectordrive.cam import model, strategies as S, tiling as T, wrap as WR  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402


def job(kind, at=((10, 10), (25, 12)), top=0.0, **kw):
    doc = Document()
    doc.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)
    for c in at:
        doc.add(Shape(path=geom.Path([geom.circle(c, 1.65)])))
    tools = [model.CamTool(name='TA', kind='filetage', diameter=2.4, number=1, cut_length=20),
             model.CamTool(name='C', kind='conique', diameter=8, tip=0.2, angle=90, number=2, cut_length=20)]
    op = model.Operation(kind=kind, tool_id=tools[kind != 'taraudage'].id, thread='M4', **{'depth': 2.0, **kw})
    s = model.CamSetup(tools=tools, operations=[op])
    if top:
        s.stock2d = {'kind': 'plaque', 'top': top}
    return doc, s, op


def threads(moves):
    """[(centre, pas, écart de la cote à une hélice régulière)] des filets."""
    import numpy as np
    out, run = [], []
    for a, b in list(zip(moves, moves[1:])) + [(None, None)]:
        if b is not None and b.kind == 'feed' and abs(a.z - b.z) > 1e-9 and math.hypot(a.x - b.x, a.y - b.y) > 1e-9:
            run = run or [(a.x, a.y, a.z)]
            run.append((b.x, b.y, b.z))
        elif run:
            P = np.array(run)
            c = np.linalg.lstsq(np.c_[2 * P[:, :2], np.ones(len(P))], (P[:, :2] ** 2).sum(1), rcond=None)[0][:2]
            t = np.unwrap(np.arctan2(P[:, 1] - c[1], P[:, 0] - c[0]))
            k, z = np.polyfit(t, P[:, 2], 1)
            out.append(((float(c[0]), float(c[1])), abs(k) * 2 * math.pi, float(abs(P[:, 2] - k * t - z).max())))
            run = []
    return out


class Cycles(unittest.TestCase):
    def test_under_the_stock(self):
        """Le brut dépasse de 3 mm : un cycle descendrait en rapide jusqu'à Z 0, dedans."""
        for kind in ('taraudage', 'chanfrein'):
            doc, s, op = job(kind)
            self.assertEqual(len(S.compute(doc, s, op).cycles), 2)       # surface à Z 0 : comme avant
            doc, s, op = job(kind, top=3.0)
            tp = S.compute(doc, s, op)
            self.assertTrue(tp.moves)
            self.assertEqual(tp.cycles, [], kind)
            self.assertTrue([w for w in tp.warnings if 'cycles machine remplacés' in w])
            face = model.Operation(kind='surfacage', tool_id=s.tools[0].id, depth=0.0)
            s.operations.insert(0, face)                                  # surfacé avant : le cycle revient
            self.assertEqual(len(S.compute(doc, s, op).cycles), 2)

    def test_machine_text(self):
        for kw in ({'top': 3.0}, {'z_start': 1.0}):
            doc, s, op = job('texte_machine', depth=0.2, params={'text': 'AB', 'x': 5, 'y': 5}, **kw)
            tp = S.compute(doc, s, op)
            self.assertEqual(tp.cycles, [])
            self.assertEqual(len([w for w in tp.warnings if w.startswith('BLOQUANT') and 'texte machine' in w]), 1)
            self.assertFalse([w for w in tp.warnings if 'remplacés' in w])
        doc, s, op = job('texte_machine', depth=0.2, params={'text': 'AB', 'x': 5, 'y': 5})
        self.assertEqual(len(S.compute(doc, s, op).cycles), 1)

    def test_kept_paths(self):
        """Le parcours d'une session d'avant, son cycle encore là : à recalculer, une fois."""
        doc, s, op = job('taraudage', top=3.0)
        tp = S.compute(doc, s, op)
        self.assertEqual(S.old_paths(s, [tp]), set())
        doc2, s2, op2 = job('taraudage')
        tp.cycles = S.compute(doc2, s2, op2).cycles
        self.assertEqual(S.old_paths(s, [tp]), {op.id})


class Tiles(unittest.TestCase):
    def test_edges_kept(self):
        """Un cadre et des traits posés sur les frontières : gravés une fois, à toutes les cotes."""
        def length(ps):
            return sum(math.dist(a, b) for q in ps for a, b in zip(q, q[1:]))
        for x0 in (0.0, -3.3337, 26.6663):
            for y0 in (0.0, -1.21, 7.7):
                for w in (120.0, 180.0, 200.1, 300.0):
                    for h in (60.0, 110.0, 160.0):
                        tiles = T.plan((x0, y0, x0 + w, y0 + h), 110.0, 110.0)
                        nx = max(t.col for t in tiles)
                        x = round(x0 + w / nx, 6)
                        polys = [[(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h), (x0, y0)],
                                 [(x, y0 + 1), (x, y0 + h - 1)]]
                        got = sum(length(T.cut(polys, t)) for t in tiles)
                        self.assertAlmostEqual(got, length(polys), 3, (x0, y0, w, h))


class Threads(unittest.TestCase):
    def check(self, tp, n=2):
        got = threads(tp.moves)
        self.assertEqual(len(got), n)
        for _c, pitch, off in got:
            self.assertAlmostEqual(pitch, 0.7, 4)
            self.assertLess(off, 1e-6)
        return got

    def test_round_part(self):
        for mode in ('cylindre_y', 'cone_y'):
            for climb in (True, False):
                for lead in ('droit', 'arc'):
                    doc, s, op = job('taraudage', wrap=mode, wrap_radius=20.0, wrap_radius2=30.0, wrap_length=40.0,
                                     wrap_origin=10.0, climb=climb, thread_lead=lead, safe_z=3.0)
                    tp = S.compute(doc, s, op)
                    got = self.check(tp)
                    w = WR.Wrap.of(op)
                    for q in ((10, 10), (25, 12)):                        # sur l'axe du trou percé, à sa hauteur
                        X, Y, Z = w.surface(*q)
                        self.assertLess(min(math.dist(c, (X, Y)) for c, _p, _o in got), 1e-6)
                        low = min(m.z for m in tp.moves if math.dist((m.x, m.y), (X, Y)) < 2)
                        self.assertAlmostEqual(low, Z - 2.0, 6)
                    self.assertFalse(WR.low_rapids_hit(tp.moves, op, s.tools[0]))
                    self.assertEqual(S.old_paths(s, [tp]), set())
                    for a, b in zip(tp.moves, tp.moves[1:]):              # rapides droits : montées, traversées hautes
                        if b.kind == 'rapid':
                            self.assertTrue(math.dist((a.x, a.y), (b.x, b.y)) < 1e-9 or abs(a.z - b.z) < 1e-9)

    def test_copies_and_outside(self):
        doc, s, op = job('taraudage', at=((5, 10),), wrap='cylindre_y', wrap_radius=20.0, wrap_origin=10.0,
                         copies_x=2, copies_dx=10.0, copies_dy=10.0)
        tp = S.compute(doc, s, op)                                        # de part et d'autre du dessus
        self.check(tp)
        self.assertEqual(S.old_paths(s, [tp]), set())
        doc, s, op = job('taraudage', wrap='cylindre_y', wrap_radius=20.0, wrap_origin=10.0, thread_external=True)
        tp = S.compute(doc, s, op)
        self.check(tp)
        self.assertEqual(S.old_paths(s, [tp]), set())

    def test_modelled_part(self):
        """Projeté sur une pièce modelée : un plan en pente (0,5)."""
        tris = [[(-50, -50, -25), (90, -50, 45), (90, 90, 45)], [(-50, -50, -25), (90, 90, 45), (-50, 90, -25)]]
        for mode in ('surface', 'locale'):
            doc, s, op = job('taraudage', wrap=mode, wrap_model='x.stl', wrap_guide=[[0, 20], [40, 20]], safe_z=60.0)
            with mock.patch.object(WR, 'part_triangles', lambda _op: tris):
                tp = S.compute(doc, s, op)
            self.check(tp)

    def test_old_ones(self):
        """Un filet enroulé point par point, gardé d'avant : à recalculer."""
        doc, s, op = job('taraudage', wrap='cylindre_y', wrap_radius=20.0, wrap_origin=10.0)
        plat = model.Operation(**{**op.__dict__, 'wrap': 'none'})
        tp = S.compute(doc, s, op)
        tp.moves = WR.apply(S.compute(doc, s, plat).moves, WR.Wrap.of(op), op.safe_z, s.tolerance, s.tools[0])[0]
        self.assertGreater(max(o for _c, _p, o in threads(tp.moves)), 0.2)
        self.assertEqual(S.old_paths(s, [tp]), {op.id})


if __name__ == '__main__':
    unittest.main()
