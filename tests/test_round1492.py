"""Round 1492 : électroérosion à fil, contre-épreuve du round 1491. Une étoile d'un seul trait, une boucle refaite à
l'intérieur du contour, un contour du dessus croisé étaient coupés dans la pièce sans un mot ; un creux plus étroit que
le fil aussi ; un parcours gardé d'une session d'avant s'écrivait encore. Et ce qui ne doit pas être refusé."""
import copy
import math
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np

from vectordrive.cam import model as M, strategies as S
from vectordrive.cam.post import robocut, robocut_u01
from vectordrive.core import geom
from vectordrive.core.document import Document, Plate, Shape

STAR = [(20 + 15 * math.cos(math.radians(90 + 144 * k)), 20 + 15 * math.sin(math.radians(90 + 144 * k)))
        for k in range(5)]
TURNS = np.linspace(0, 2 * math.pi, 200, endpoint=False)
SNAIL = [(20 + (6 + 10 * math.cos(w)) * math.cos(w), 20 + (6 + 10 * math.cos(w)) * math.sin(w)) for w in TURNS]
EIGHT = [(35 + 20 * math.sin(w), 25 + 16 * math.sin(2 * w)) for w in TURNS]
SQUARE = [(5, 5), (25, 5), (25, 25), (5, 25)]
RADIUS = 0.145                                           # fil de 0,25 et étincelage de 0,02


def slot(w):
    """Un carré entaillé d'une fente de 20 mm, large de w."""
    return [(5, 5), (30, 5), (30, 15), (10, 15), (10, 15 + w), (30, 15 + w), (30, 30), (5, 30)]


def cut(rings, side='exterieur', **params):
    doc, setup = Document(), M.CamSetup()
    doc.plate = Plate(80, 60, thickness=5.0)
    shapes = [Shape(path=geom.Path([geom.polyline(r, True)])) for r in rings]
    for s in shapes:
        doc.add(s)
    if params.get('inclinaison') == 'haut_bas':
        params.update(bas=shapes[0].id, haut=shapes[1].id, angle_max=85.0)
    op = M.Operation(name='Fil', kind='fil_edm', side=side, items=[s.id for s in shapes], order_mode='dessin',
                     params={'guides': 40.0, 'epaisseur': 5.0, **params})
    setup.operations = [op]
    return S.compute(doc, setup, op), setup


def said(tp, word, start=''):
    return [w for w in tp.warnings if word in w and w.startswith(start)]


def bitten(ring, tp, span=(0.3, 0.7)):
    """Profondeur entamée par le fil à gauche du trait `ring`, au milieu (`span`) des côtés (calculé ici)."""
    b = [q[:2] for x in tp.cycles[-1]['blocs'] if x['op'] == 'coupe' and x['role'] in ('approche', 'contour')
         for q in x['pts']]
    a, b = np.array(b[:-1], float), np.array(b[1:], float)
    worst = 0.0
    for p, q in zip(np.array(ring, float), np.array(ring[1:] + ring[:1], float)):
        t = (q - p) / np.hypot(*(q - p))
        for h in np.arange(0.01, 0.3, 0.01):             # à gauche du trait : dans la pièce
            pts = p + (q - p) * np.linspace(*span, 9)[:, None] + h * np.array([-t[1], t[0]])
            for z in pts:
                d = b - a
                n = np.maximum((d * d).sum(1), 1e-18)
                u = np.clip(((z - a) * d).sum(1) / n, 0, 1)
                if np.hypot(*(z - a - u[:, None] * d).T).min() < RADIUS - 0.005:
                    worst = max(worst, float(h))
    return worst


class Crossed(unittest.TestCase):
    def test_loop_inside_itself_is_refused(self):
        for ring in (STAR, STAR[::-1], SNAIL):
            tp, setup = cut([ring])
            self.assertTrue(said(tp, 'se croise', 'BLOQUANT'), tp.warnings)
            for post in (robocut, robocut_u01):
                got = post.write([tp], setup, title='X')
                self.assertEqual(got.text, '')
                self.assertTrue(any('se croise' in w for w in got.warnings))
        for side in ('interieur', 'sur'):                # un trou en étoile : ce qui tombe seul est recoupé
            self.assertFalse(said(cut([STAR], side)[0], 'BLOQUANT'))

    def test_the_star_was_cut_through(self):
        tp, _s = cut([STAR], compensation='calcul')
        self.assertGreater(bitten(STAR[::-1], tp, (0.4, 0.6)), 0.2)     # une saignée entière dans la pièce
        self.assertLess(bitten(SQUARE, cut([SQUARE], compensation='calcul')[0]), 0.011)

    def test_top_contour_too(self):
        crossed = [SQUARE[0], SQUARE[2], SQUARE[1], SQUARE[3]]
        for rings, no in (([SQUARE, crossed], True), ([crossed, SQUARE], True), ([SQUARE, SQUARE], False)):
            got = cut(rings, inclinaison='haut_bas')[0]
            self.assertEqual(bool(said(got, 'se croise', 'BLOQUANT')), no, got.warnings)

    def test_not_refused_wrongly(self):
        def circle(n, a=0.0):
            return [(40 + 20 * math.cos(a + 2 * math.pi * k / n), 30 + 20 * math.sin(a + 2 * math.pi * k / n))
                    for k in range(n)]
        for name, ring in (('deux fois', SQUARE * 2), ('points doublés', [p for p in SQUARE for _ in (0, 1)]),
                           ('cercle deux fois, points décalés', circle(141) + circle(97, 0.01)),
                           ('pincé', [(5, 5), (25, 5), (15, 15), (25, 25), (5, 25), (15, 15)]),
                           ('départ repassé', [(5, 5), (30, 5), (30, 30), (5, 30), (5, 5), (12, 5), (12, 5)])):
            for side in ('exterieur', 'interieur'):
                self.assertFalse(said(cut([ring], side)[0], 'BLOQUANT'), (name, side))


class Narrow(unittest.TestCase):
    def test_slot_narrower_than_the_wire_is_said(self):
        for w in (0.1, 0.2, 0.25):
            tp, _s = cut([slot(w)], compensation='calcul')
            self.assertGreater(bitten(slot(w), tp), 0.02)
            self.assertEqual(len(said(tp, 'creux plus étroit', 'ATTENTION')), 1, tp.warnings)
            self.assertTrue(said(cut([slot(w)])[0], 'creux plus étroit'))         # la commande décale : pareil
            self.assertFalse(said(cut([slot(w)[::-1]], 'interieur')[0], 'creux'))   # un trou : c'est une languette
        for w in (0.3, 0.5, 3.0):
            tp, _s = cut([slot(w)], compensation='calcul')
            self.assertLess(bitten(slot(w), tp), 0.011)
            self.assertFalse(said(tp, 'creux'), w)

    def test_line_drawn_there_and_back(self):
        ring = [(5, 5), (25, 5), (25, 15), (40, 15), (25, 15), (25, 25), (5, 25)]
        self.assertTrue(said(cut([ring], 'interieur')[0], 'creux plus étroit'))
        self.assertFalse(said(cut([ring])[0], 'creux'))

    def test_wire_thrown_across_the_part(self):
        ring = [(5, 5), (25, 5), (25, 15), (40, 15.01), (25, 14.99), (25, 25), (5, 25)]     # une pointe retournée
        tp, setup = cut([ring], compensation='calcul')
        self.assertLess(min(m.x for m in tp.moves), 4.5)                          # le trajet ressort de l'autre côté
        self.assertTrue(said(tp, 'en traversant la forme', 'BLOQUANT'), tp.warnings)
        self.assertEqual(robocut.write([tp], setup, title='X').text, '')


class Kept(unittest.TestCase):
    def test_path_of_an_older_session(self):
        for ring, side, again in ((STAR, 'exterieur', True), (EIGHT, 'interieur', True), (STAR, 'interieur', False),
                                  (SQUARE, 'exterieur', False)):
            tp, setup = cut([ring], side)
            self.assertEqual(S.old_paths(setup, [tp]), set())                       # calculé aujourd'hui : rien
            old = copy.deepcopy(tp)
            old.warnings = [w for w in old.warnings if 'se croise' not in w]        # la 1.344.0 ne disait rien
            self.assertEqual(S.old_paths(setup, [old]), {tp.op_id} if again else set())


class Trochoidal(unittest.TestCase):
    def test_a_side_of_a_star_says_what_is_left(self):
        tool = M.CamTool(id='f', name='F', kind='fraise', diameter=2.0, number=1, cut_length=9)
        for ring, no in (([(2 * x, 2 * y) for x, y in STAR], True), ([(2 * x, 2 * y) for x, y in SQUARE], False)):
            for side in ('gauche', 'droite'):
                doc, setup = Document(), M.CamSetup(tools=[tool])
                doc.add(Shape(path=geom.Path([geom.polyline(ring, True)])))
                op = M.Operation(kind='trochoidal', tool_id='f', depth=1.0, troch_geom='rainure', troch_side=side,
                                 troch_mode='manuel')
                setup.operations = [op]
                self.assertEqual(bool(said(S.compute(doc, setup, op), 'se croise')), no, side)



class Stroke(unittest.TestCase):
    def test_edge_at_half_width_everywhere(self):
        """Un trait de 0,1 mm : l'aire était juste, un morceau du bord à plus de 0,04 mm de sa place."""
        from vectordrive.core import parallel
        ring = [(-16.45, 23.65), (-16.98, 28.62), (-19.66, 32.85), (-19.93, 32.42), (-19.92, 32.42), (-15.01, 31.51),
                (-15.01, 31.51), (-17.67, 35.74), (-22.46, 37.15), (-25.93, 32.26)]
        got = parallel.stroke_checked(geom.Path([geom.Contour([geom.Line(a, b) for a, b in zip(
            ring, ring[1:] + ring[:1])], True)]), 0.1)[0]
        edge = [np.array([p[:2] for p in c.flatten(0.001)], float) for c in got.contours]
        edge = np.concatenate([p[:-1] + (p[1:] - p[:-1]) * k / 40 for p in edge for k in range(40)])
        near = np.full(len(edge), 1e9)
        for a, b in zip(np.array(ring), np.array(ring[1:] + ring[:1])):
            if (a == b).all():
                continue
            t = np.clip(((edge - a) @ (b - a)) / ((b - a) @ (b - a)), 0, 1)
            near = np.minimum(near, np.hypot(*(edge - a - t[:, None] * (b - a)).T))
        self.assertLess(np.abs(near - 0.05).max(), 0.012)


if __name__ == '__main__':
    unittest.main()
