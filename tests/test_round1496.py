"""Round 1496 : l'outil d'un côté du contour, toutes natures d'opération. « Angles arrondis » emportait les cloisons et
les languettes plus minces que deux fois l'arrondi ; la finition oubliait l'arrondi et le décalage demandé ; la rainure
trochoïdale passait à travers son propre tracé ; des endroits où l'outil n'entre pas étaient laissés sans un mot ; un fil
penché entamait l'autre bord d'un creux, au bout de l'épaisseur."""
import copy
import math
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np

from vectordrive.cam import model as M, strategies as S
from vectordrive.core import geom
from vectordrive.core.document import Document, Plate, Shape

TOOL = 1.0                                               # Ø de la fraise


def rect(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def slot(w):
    """Un carré entaillé d'une fente de 20 mm, large de w."""
    return [(5, 5), (30, 5), (30, 15), (10, 15), (10, 15 + w), (30, 15 + w), (30, 30), (5, 30)]


TONGUE = [(5, 5), (20, 5), (20, 14), (35, 14), (35, 15.5), (20, 15.5), (20, 25), (5, 25)]     # une languette de 1,5
POCKETS = [rect(5, 5, 12, 20), rect(18, 5, 12, 20)]      # deux formes, une cloison de 1 mm entre elles
ARC = (7 - math.sqrt(2), 7 - math.sqrt(2))               # le milieu de l'angle (5, 5) arrondi de 2 mm


def run(rings, closed=True, tool=TOOL, **op):
    doc, setup = Document(), M.CamSetup()
    setup.tools = [M.CamTool(id='f', name='F', kind='fraise', diameter=tool, number=1, cut_length=20, step_down=1.0)]
    shapes = [Shape(path=geom.Path([geom.polyline(r, closed)])) for r in rings]
    for s in shapes:
        doc.add(s)
    op = M.Operation(**{'kind': 'contour', 'tool_id': 'f', 'depth': 2.0, 'items': [s.id for s in shapes], **op})
    setup.operations = [op]
    return S.compute(doc, setup, op), setup


def cuts(tp):
    """Les segments coupés, à plat."""
    out, prev = [], None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid' and min(prev.z, m.z) < 0:
            a = (prev.x, prev.y, prev.z)
            pts = [a, *M.arc_points(a, m, 0.002)] if m.is_arc else [a, (m.x, m.y, m.z)]
            out += [(p[:2], q[:2]) for p, q in zip(pts, pts[1:])]
        prev = m
    return np.array(out, float)


def gap(tp, points):
    """La plus petite distance du centre de l'outil à chacun des `points`."""
    seg = cuts(tp)
    a, d = seg[:, 0], seg[:, 1] - seg[:, 0]
    out = []
    for p in np.array(points, float):
        t = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-18), 0, 1)
        out.append(np.hypot(*(p - a - t[:, None] * d).T).min())
    return np.array(out)


def along(pts):
    pts = np.array(pts, float)
    return np.concatenate([a + (b - a) * np.linspace(0, 1, 100)[:, None] for a, b in zip(pts, pts[1:])])


def said(tp, word):
    return [w for w in tp.warnings if word in w]


class RoundedCorners(unittest.TestCase):
    def test_partition_between_two_forms_is_kept(self):
        for more in ({}, {'finish': True, 'stock': 0.2}):
            tp, _s = run(POCKETS, side='interieur', corner_round=1.0, **more)
            self.assertGreater(gap(tp, [(17.5, y) for y in range(7, 24)]).min(), 0.98)         # l'axe de la cloison
            self.assertTrue(said(tp, 'plus mince(s) que deux fois'))

    def test_tongue_is_kept(self):
        tp, _s = run([TONGUE], side='exterieur', corner_round=1.0)
        self.assertGreater(gap(tp, [(x, 14.75) for x in range(21, 34)]).min(), 0.75 + TOOL / 2 - 0.02)
        self.assertTrue(said(tp, 'plus mince(s) que deux fois'))

    def test_corners_are_still_rounded(self):
        tp, _s = run([rect(5, 5, 20, 20)], side='exterieur', corner_round=2.0)
        self.assertFalse(said(tp, 'plus mince'))
        self.assertAlmostEqual(gap(tp, [ARC])[0], TOOL / 2, delta=0.01)

    def test_very_sharp_angle_cut_short_is_said(self):
        tp, _s = run([[(5, 5), (25, 5), (5, 16.5)]], side='exterieur', corner_round=1.0)
        self.assertTrue(said(tp, 'très aigu'))

    def test_path_of_an_older_session(self):
        for more, again in (({'corner_round': 1.0}, True), ({}, False)):
            tp, setup = run([TONGUE], side='exterieur', **more)
            self.assertEqual(S.old_paths(setup, [tp]), set())
            old = copy.deepcopy(tp)
            old.warnings = []
            self.assertEqual(S.old_paths(setup, [old]), {tp.op_id} if again else set())


class Finishing(unittest.TestCase):
    def test_follows_the_rounding(self):
        tp, _s = run([rect(5, 5, 20, 20)], side='exterieur', corner_round=2.0, finish=True, stock=0.2)
        self.assertAlmostEqual(gap(tp, [ARC])[0], TOOL / 2, delta=0.01)      # l'ébauche seule : 0,7

    def test_follows_the_extra_offset(self):
        for side in ('exterieur', 'interieur'):
            tp, _s = run([rect(5, 5, 20, 20)], side=side, offset_add=0.3, finish=True, stock=0.2)
            self.assertAlmostEqual(gap(tp, [(15, 5)])[0], TOOL / 2 + 0.3, delta=0.01)

    def test_one_full_depth_cut_in_a_closed_passage_is_said(self):
        for w, no in ((1.2, True), (3.0, False)):
            tp, _s = run([slot(w)], side='exterieur', finish=True, stock=0.3)
            self.assertEqual(bool(said(tp, "l'ébauche n'est pas allée")), no, w)


class Left(unittest.TestCase):
    def test_slot_the_tool_does_not_enter(self):
        for w, no in ((0.8, True), (1.2, False)):
            for more in ({}, {'kind': 'laser_decoupe'}):
                tp, _s = run([slot(w)], side='exterieur', **more)
                self.assertEqual(bool(said(tp, "n'entre pas")), no, (w, more, tp.warnings))

    def test_trochoidal_contour(self):
        for w, no in ((1.4, True), (6.0, False)):
            self.assertEqual(bool(said(run([slot(w)], side='exterieur', trochoidal=True)[0], "n'entre pas")), no, w)
        forms = [rect(5, 5, 12, 20), rect(18.4, 5, 12, 20)]
        for kind in ({'trochoidal': True}, {'kind': 'trochoidal', 'troch_geom': 'detourage', 'troch_fin_n': 0}):
            self.assertTrue(run(forms, side='exterieur', **kind)[0].warnings, kind)

    def test_square_angles_say_nothing(self):
        self.assertEqual(run([rect(5, 5, 20, 20)], side='interieur')[0].warnings, [])


class CornerLoops(unittest.TestCase):
    """Les prolongements d'une boucle d'angle traversaient une pièce mince ; la boucle tournait derrière."""
    FAR = {'loop_length': 8.0, 'loop_radius': 1.0}

    def test_thin_neighbour_is_not_crossed(self):
        wall = rect(28.5, 3, 1, 37)                      # une pièce de 1 mm, à 3,5 mm de l'autre
        tp, _s = run([rect(5, 5, 20, 20), wall], side='exterieur', corner_loops=True, **self.FAR)
        self.assertTrue(said(tp, 'boucle(s)'))
        self.assertGreater(gap(tp, along([(29, 3.5), (29, 39)])).min(), 0.98)

    def test_knife(self):
        doc, setup = Document(), M.CamSetup()
        setup.tools = [M.CamTool(id='k', name='K', kind='couteau', diameter=1.0, tip=0.25, number=1, cut_length=5)]
        shapes = [Shape(path=geom.Path([geom.polyline(r, True)])) for r in (rect(5, 5, 20, 20), rect(28.5, 3, 1, 37))]
        for s in shapes:
            doc.add(s)
        op = M.Operation(kind='vinyle', tool_id='k', depth=0.2, knife_mode='boucles', items=[s.id for s in shapes],
                         **self.FAR)
        setup.operations = [op]
        self.assertGreater(gap(S.compute(doc, setup, op), along([(29, 3.5), (29, 39)])).min(), 0.2)

    def test_free_loops_stay(self):
        tp, _s = run([rect(5, 5, 20, 20)], side='exterieur', corner_loops=True, **self.FAR)
        self.assertTrue(said(tp, ' 4 boucle(s)'), tp.warnings)


class TrochoidalSlot(unittest.TestCase):
    def test_open_line_folded_on_itself(self):
        entry = [(23.4, 11.4), (23.1, 11.7), (2.5, 11.8), (11.6, 9.7)]       # entrée « dehors » à travers le tracé
        corner = [(33.5, 24.1), (31.0, 25.9), (31.4, 13.2), (44.3, 18.8), (32.9, 21.8), (41.2, 24.9)]       # un coin
        for line, more in ((entry, {'troch_entry': 'dehors', 'troch_fin_n': 1, 'troch_exit': 'place'}),
                           (corner, {'troch_entry': 'helice', 'stock': 0.2})):
            tp, _s = run([line], False, tool=2.0, kind='trochoidal', troch_geom='rainure', troch_side='droite',
                         troch_mode='manuel', troch_slot=5.0, troch_loop='d', **more)
            self.assertGreater(len(cuts(tp)), 100)
            self.assertGreater(gap(tp, along(line)).min(), 0.98, more)

    def test_neighbour_line_cut_is_said(self):
        for far, no in ((1.0, True), (12.0, False)):
            tp, _s = run([[(5, 5), (35, 5)], [(5, 5 + far), (35, 5 + far)]], False, kind='trochoidal',
                         troch_geom='rainure', troch_side='gauche')
            self.assertEqual(bool(said(tp, 'passe sur un tracé')), no, tp.warnings)


class LeaningWire(unittest.TestCase):
    def cut(self, w, angle, **params):
        doc, setup = Document(), M.CamSetup()
        doc.plate = Plate(80, 60, thickness=20.0)
        shape = Shape(path=geom.Path([geom.polyline(slot(w), True)]))
        doc.add(shape)
        op = M.Operation(name='Fil', kind='fil_edm', side='exterieur', items=[shape.id],
                         params={'guides': 60.0, 'epaisseur': 20.0, 'inclinaison': 'constante' if angle else 'aucune',
                                 'angle': angle, 'compensation': 'calcul', **params})
        setup.operations = [op]
        return S.compute(doc, setup, op), setup

    def test_other_wall_at_the_far_end(self):
        lean, wire = 20 * math.tan(math.radians(2)), 0.29                    # 0,70 mm de chaque côté, et la saignée
        for w, no in ((2 * lean + wire - 0.1, True), (2 * lean + wire + 0.1, False)):
            for more in ({}, {'compensation': 'g41'}):
                self.assertEqual(bool(said(self.cut(w, -2.0, **more)[0], 'fil penché')), no, w)
        self.assertFalse(said(self.cut(1.0, 2.0)[0], 'fil penché'))                      # penché vers la pièce
        self.assertTrue(said(self.cut(1.0, 2.0, plan_prog=20.0)[0], 'fil penché'))       # dessin donné en haut
        self.assertFalse(said(self.cut(1.0, 0.0)[0], 'creux'))

    def test_path_of_an_older_session(self):
        for w, angle, again in ((1.0, -2.0, True), (0.1, 0.0, True), (2.0, -2.0, False), (1.0, 0.0, False)):
            tp, setup = self.cut(w, angle)
            self.assertEqual(S.old_paths(setup, [tp]), set())
            old = copy.deepcopy(tp)
            old.warnings = [x for x in old.warnings if 'creux' not in x]
            self.assertEqual(S.old_paths(setup, [old]), {tp.op_id} if again else set(), (w, angle))


if __name__ == '__main__':
    unittest.main()
