"""Round 1498 : les parcours de poche, de reprise, de détourage et de rainure trochoïdale jugés en profondeur. Une poche
en spirale plongeait droit dans la matière pleine malgré « Entrée en rampe » ; la reprise de matière ignorait la rampe et
« Profondeurs des passes » ; derrière un pontet, l'outil redescendait presque à pic à l'avance de coupe ; une finition
trochoïdale disparaissait et des passes plus écartées que l'outil laissaient des bandes, sans un mot."""
import math
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import shapely

from vectordrive.cam import model as M, strategies as S
from vectordrive.core import geom
from vectordrive.core.document import Document, Shape


def rect(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]



def disc(cx, cy, r, n=180):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


SQUARE = rect(5, 5, 25, 25)
STEP = 0.5                                               # passe en Z des outils


def run(rings, *ops, closed=True):
    doc, setup = Document(), M.CamSetup()
    setup.tools = [M.CamTool(id=k, name=k, kind='fraise', diameter=d, number=i + 1, cut_length=20, step_down=STEP,
                             stepover=0.4) for i, (k, d) in enumerate((('f', 2.0), ('p', 1.0), ('g', 4.0)))]
    shapes = [Shape(path=geom.Path([geom.polyline(r, closed)])) for r in rings]
    for s in shapes:
        doc.add(s)
    setup.operations = [M.Operation(**{'tool_id': 'f', 'side': 'interieur', 'depth': 1.0,
                                       'items': [s.id for s in shapes], **o}) for o in ops]
    return S.compute_all(doc, setup), setup


def steps(tp):
    """(avant, après) de chaque déplacement, le départ sous Z 0 ou l'arrivée."""
    return [(a, b) for a, b in zip(tp.moves, tp.moves[1:]) if min(a.z, b.z) < -1e-9]


def drops(tp):
    """Les descentes à la verticale sous la cote déjà atteinte : (de, à), Z 0 pour un départ au-dessus."""
    out, low = [], 0.0
    for a, b in steps(tp):
        if b.kind != 'rapid' and b.z < low - 1e-9 and math.hypot(b.x - a.x, b.y - a.y) < 1e-9:
            out.append((min(a.z, 0.0), b.z))
        low = min(low, b.z)
    return out


def steepest(tp):
    """La pente (degrés) la plus forte d'une descente à l'avance de coupe."""
    return max([math.degrees(math.atan2(a.z - b.z, math.hypot(b.x - a.x, b.y - a.y))) for a, b in steps(tp)
                if b.kind == 'feed' and b.z < a.z - 1e-9 and a.z <= 1e-9] or [0.0])


def swept(tp, r):
    lines = [((a.x, a.y), (b.x, b.y)) for a, b in steps(tp) if b.kind != 'rapid' and (a.x, a.y) != (b.x, b.y)]
    return shapely.union_all(shapely.buffer(shapely.linestrings(lines), r))


class Rampe(unittest.TestCase):
    def pocket(self, **o):
        return run([SQUARE], {'kind': 'poche', 'ramp_angle': 10.0, **o})[0][0]

    def test_spirale(self):
        tp = self.pocket(pocket_spiral=True, ramp=True, ramp_helix=0.0)
        self.assertEqual(drops(tp), [])                  # avant : une plongée droite de 0,5 mm par passe
        self.assertLess(steepest(tp), 10.5)
        self.assertAlmostEqual(min(m.z for m in tp.moves), -1.0)

    def test_spirale_meme_surface(self):
        a = swept(self.pocket(pocket_spiral=True, ramp=True, ramp_helix=0.0), 1.0)
        b = swept(self.pocket(pocket_spiral=True), 1.0)
        self.assertLess(a.symmetric_difference(b).area, 0.05)

    def test_sans_rampe_inchange(self):
        tp = self.pocket(pocket_spiral=True)
        self.assertEqual([round(a - b, 6) for a, b in drops(tp)[:1]], [STEP])

    def test_reste_en_rampe(self):
        tp = run([SQUARE], {'kind': 'poche', 'tool_id': 'g'},
                 {'kind': 'reste', 'ref_tool_id': 'g', 'ramp': True, 'ramp_angle': 10.0})[0][1]
        self.assertTrue(tp.moves)
        self.assertEqual(drops(tp), [])
        self.assertLess(steepest(tp), 10.5)

    def test_pontets(self):
        """Pontets droits et passes en rampe : derrière un pontet, on replonge sur place."""
        for o in ({'ramp': True, 'ramp_angle': 2.0}, {'link_passes': True}):
            tp = run([disc(20, 20, 10)], {'kind': 'contour', 'side': 'exterieur', 'depth': 2.0, 'tabs': 3,
                                          'tab_height': 1.0, 'tool_id': 'p', **o})[0][0]
            self.assertLess(steepest(tp), 15.0, o)       # avant : plus de 45°
            self.assertAlmostEqual(min(m.z for m in tp.moves), -2.0)


class Reste(unittest.TestCase):
    def test_profondeurs_des_passes(self):
        for g in (0, 885):                               # hors gamme, dans une gamme
            tp = run([SQUARE], {'kind': 'poche', 'tool_id': 'g'},
                     {'kind': 'reste', 'ref_tool_id': 'g', 'pass_depths': '0,3 0,2', 'gamme_rule': g})[0][1]
            z = sorted({round(m.z, 3) for m in tp.moves if m.z < 0}, reverse=True)
            self.assertEqual(z, [-0.3, -0.5, -0.7, -0.9, -1.0], g)       # avant : -0.5 et -1


class Bandes(unittest.TestCase):
    def said(self, **o):
        tp = run([SQUARE], {'kind': 'poche', 'tool_id': 'p', **o})[0][0]
        return [w for w in tp.warnings if 'passes écartées' in w], tp

    def test_passes_trop_ecartees(self):
        for o in ({}, {'pocket_mode': 'balayage'}):
            said, tp = self.said(stepover_mm=1.5, **o)
            left = shapely.Polygon(SQUARE).buffer(-0.5).buffer(0.5).difference(swept(tp, 0.5)).area
            self.assertEqual(len(said), 1, o)
            self.assertGreater(left, 50)                 # de la matière reste bien, et l'avis en donne la surface
            self.assertAlmostEqual(float(said[0].split(' mm²')[0].split()[-1]), left, delta=0.1 * left)

    def test_rien_a_dire(self):
        for o in ({'stepover_mm': 1.0}, {'stepover_mm': 0.5}, {}, {'pocket_mode': 'balayage'}):
            self.assertEqual(self.said(**o)[0], [], o)


class Trochoidal(unittest.TestCase):
    WEDGE = [(0.9, 3.2), (6.0, 5.8), (5.6, 18.0), (5.2, 21.7)]           # un coin long et étroit

    def test_finition_gardee(self):
        """Une grande part du bord hors de portée des boucles : la finition s'y arrête, elle ne disparaît pas."""
        o = {'kind': 'trochoidal', 'troch_geom': 'detourage', 'troch_fin_n': 1, 'troch_mode': 'auto'}
        tp = run([self.WEDGE], o)[0][0]
        self.assertTrue(any(m.fin for m in tp.moves))    # avant : aucune, sans un mot
        self.assertTrue([w for w in tp.warnings if 'trop étroit' in w])
        wall = shapely.Polygon(self.WEDGE)
        self.assertLess(swept(tp, 1.0).difference(wall.buffer(0.01)).area, 1e-6)     # jamais hors de la forme

    def test_finition_simple_inchangee(self):
        o = {'kind': 'trochoidal', 'troch_geom': 'detourage', 'troch_fin_n': 1, 'troch_mode': 'auto'}
        tp = run([SQUARE], o)[0][0]
        self.assertTrue(any(m.fin for m in tp.moves))
        self.assertEqual([w for w in tp.warnings if 'trop étroit' in w], [])


class Garde(unittest.TestCase):
    def test_vide_n_est_pas_a_recalculer(self):
        """Angles arrondis sur un tracé ouvert : rien à usiner, et rien à recalculer à chaque ouverture."""
        for closed, o in ((False, {}), (True, {'stock_z': 3.0}), (True, {'tool_id': 'absent'})):
            tps, setup = run([SQUARE], {'kind': 'contour', 'corner_round': 0.5, **o}, closed=closed)
            self.assertEqual(tps[0].moves, [])
            self.assertEqual(S.old_paths(setup, tps), set(), o)

    def test_ancien_toujours_a_recalculer(self):
        tps, setup = run([SQUARE], {'kind': 'contour', 'corner_round': 0.5})
        self.assertEqual(S.old_paths(setup, tps), set())
        tps[0].warnings = []                             # calculé avant : sans l'avis
        self.assertEqual(S.old_paths(setup, tps), {setup.operations[0].id})
        tps[0].moves, tps[0].warnings = [], ['détourage intérieur : outil trop gros pour la forme']
        self.assertEqual(S.old_paths(setup, tps), {setup.operations[0].id})         # la pièce entière emportée


if __name__ == '__main__':
    unittest.main()
