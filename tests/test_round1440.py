"""Chasse « programmes machine » (22/12) : un cycle de la machine n'est donné que s'il usine ce que montre le parcours,
un filet garde sa main dans une plaque retournée, un texte machine tourne avec la plaque, une forme à cheval sur deux
panneaux est coupée."""
import math
import unittest

from vectordrive.cam import model as M, panels, post, strategies as S
from vectordrive.core import geom as G
from vectordrive.core.document import Document, Shape


def _paths(kind, shapes, tool=None, **op):
    d = Document()
    for c in shapes:
        d.add(Shape(path=G.Path([c]), tool=0))
    t = tool or M.CamTool(name='F2', diameter=2.0, number=1, step_down=0.5, cut_length=10)
    s = M.CamSetup()
    s.tools = [t]
    s.operations = [M.Operation(kind=kind, tool_id=t.id, **{'depth': 1.0, **op})]
    return S.compute_all(d, s), s


def _hand(moves, center):
    """Main du filet : +1 à droite (sens trigonométrique en montant), −1 à gauche."""
    turn = 0.0
    for a, b in zip(moves, moves[1:]):
        if b.kind not in ('rapid', 'plunge') and abs(b.z - a.z) > 1e-9:
            u, v = (a.x - center[0], a.y - center[1]), (b.x - center[0], b.y - center[1])
            turn += (u[0] * v[1] - u[1] * v[0]) * (b.z - a.z)
    return math.copysign(1, turn)


FORMES = [G.circle((15, 20), 8), G.rect(28, 12, 20, 15)]


def _fil():
    return M.CamTool(name='Fil', diameter=2.5, number=5, cut_length=10)


class TestCyclesFideles(unittest.TestCase):
    def test_simples_gardes(self):
        for kind, op in (('contour', {}), ('contour', {'side': 'interieur'}), ('poche', {}), ('poche', {'ramp': True}),
                         ('poche', {'stock': 0.1, 'finish': True}), ('contour', {'stock': 0.1, 'finish': True})):
            self.assertEqual(len(_paths(kind, FORMES, **op)[0][0].cycles), 2, (kind, op))

    def test_reglage_que_le_cycle_ne_dit_pas(self):
        for op in ({'stock': 0.2}, {'offset_add': 0.5}, {'trochoidal': True},
                   {'corner_loops': True}, {'corner_round': 1.0}, {'ramp': True}, {'pass_depths': '0,6 0,4'},
                   {'climb': False}):
            tp = _paths('contour', FORMES, **op)[0][0]
            self.assertTrue(tp.moves, op)
            self.assertEqual(tp.cycles, [], op)
        for op in ({'stock': 0.2}, {'pass_depths': '0,6 0,4'}, {'climb': False}):
            self.assertEqual(_paths('poche', FORMES, **op)[0][0].cycles, [], op)

    def test_outil_conique(self):
        t = M.CamTool(name='C90', kind='conique', diameter=6, angle=90, tip=0.1, number=7, cut_length=5, step_down=1)
        for kind in ('contour', 'poche'):
            tp = _paths(kind, FORMES, tool=t, depth=0.5)[0][0]
            self.assertTrue(tp.moves)
            self.assertEqual(tp.cycles, [], kind)

    def test_filets(self):
        hole = [G.circle((12, 12), 1.65)]
        self.assertEqual(len(_paths('taraudage', hole, tool=_fil(), thread='M4', depth=3.0)[0][0].cycles), 1)
        for op in ({'thread_external': True}, {'pitch': 0.5}):
            tp = _paths('taraudage', hole, tool=_fil(), thread='M4', depth=3.0, **op)[0][0]
            self.assertTrue(tp.moves)
            self.assertEqual(tp.cycles, [], op)


class TestOrientation(unittest.TestCase):
    RECT = (0.0, 0.0, 50.0, 40.0)

    def test_main_du_filet_gardee(self):
        centers = [(12.0, 12.0), (30.0, 25.0)]
        for op in ({}, {'thread_left': True}, {'climb': False}, {'thread_external': True}, {'thread_lead': 'arc'}):
            tps, s = _paths('taraudage', [G.circle(c, 1.65) for c in centers], tool=_fil(), thread='M4', depth=3.0,
                            **op)
            for how, fn in post.ORIENTATIONS.items():
                out = post.oriented(tps, how, self.RECT, setup=s)[0][0]
                self.assertEqual(len(out.moves), len(tps[0].moves))
                for c in centers:
                    n = fn(*c, 50.0, 40.0)
                    near = [m for m in out.moves if math.dist((m.x, m.y), n) < 6]
                    self.assertTrue(near, (op, how))
                    self.assertEqual(_hand(near, n), -1 if op.get('thread_left') else 1, (op, how))
                    r = 3.25 if op.get('thread_external') else 0.75
                    down = [m for m in near if m.kind == 'feed' and -2.9 < m.z < -0.1]
                    self.assertTrue(all(abs(math.dist((m.x, m.y), n) - r) < 1e-6 for m in down), (op, how))

    def test_texte_machine_tourne(self):
        tp = M.Toolpath('a', 'b', cycles=[{'kind': 'texte_machine', 'x': 10.0, 'y': 5.0, 'rotation': 30.0}])
        want = {'normal': 30, 'r180': 210, 'r90h': 300, 'r90a': 120, 'miroir_x': 330, 'miroir_y': 330,
                'miroir_r90h': 60, 'miroir_r90a': 240}
        for how, angle in want.items():
            self.assertAlmostEqual(post.oriented([tp], how, self.RECT)[0][0].cycles[0]['rotation'], angle, 6, how)


class TestPanneaux(unittest.TestCase):
    def test_forme_a_cheval(self):
        left, right = panels.Panel(1, 1, 1, 0, 0, 30, 45), panels.Panel(2, 1, 2, 30, 0, 60, 45)
        for kind in ('poche', 'contour', 'surfacage'):
            tps, _s = _paths(kind, FORMES)
            got = panels.split(tps, [left, right])
            for p in (left, right):                      # le rectangle va de X 28 à 48 : ses mouvements, coupés
                self.assertEqual(got[p.rank][0].cycles, [], (kind, p.rank))
                xs = [m.x for m in got[p.rank][0].moves]
                self.assertTrue(p.x1 - 1e-6 <= min(xs) and max(xs) <= p.x2 + 1e-6, (kind, p.rank))
        tps, _s = _paths('poche', FORMES)                # bord entre les deux formes : un cycle de chaque côté
        got = panels.split(tps, [panels.Panel(1, 1, 1, 0, 0, 25, 45), panels.Panel(2, 1, 2, 25, 0, 60, 45)])
        self.assertEqual([len(got[k][0].cycles) for k in (1, 2)], [1, 1])


if __name__ == '__main__':
    unittest.main()
