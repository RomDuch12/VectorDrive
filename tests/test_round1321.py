"""Round rdec3d (campagne du 10/12 : « invest debug improve until 17pm ») — découpe 3D, justesse mesurée par un
calcul indépendant du code vérifié (l'empreinte du cône à la surface et une carte de hauteurs, refaites ici, contre
le dessin refait en shapely) :
- découpe 3D extérieure : l'outil qui tourne autour d'une pièce n'entame plus sa voisine (deux carrés à 0,6 mm, deux
  triangles qui se touchent par la pointe) ; aux cotes où le cône passe entre elles il y passe encore, et une pièce
  isolée garde son parcours ;
- le contour commun de pièces trop proches n'est jamais usiné à pleine matière : les passes plus hautes de toutes
  les pièces qu'il entoure sont faites avant lui (ordre des cotes autour de chaque pièce, matière enlevée par
  millimètre de parcours comparée à celle d'une pièce seule) ;
- un tiré d'angle ne sort plus de la chute (contre-poinçon d'un A en découpe intérieure, triangles en découpe
  extérieure), même devant une paroi mince (contrôle continu de la course) et avec un cône plus court que la
  profondeur (rayon réel du cône à chaque cote) ; les tirés justes restent."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdec3d.ini'))

import numpy as np  # noqa: E402
from shapely.geometry import Point, Polygon  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.cam.model import arc_points  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

#: entame tolérée (mm) : l'aplatissement des courbes, des deux côtés (un défaut d'avant valait de 0,15 à 1,2 mm)
EPS = 0.025

SQUARES = [[(0, 0), (8, 0), (8, 8), (0, 8)], [(8.6, 0), (16, 0), (16, 8), (8.6, 8)]]
FAR = [(30, 0), (38, 0), (38, 8), (30, 8)]
BOWTIE = [[(0, 0), (6, 4), (0, 8)], [(12, 0), (12, 8), (6, 4)]]
A_OUT = [(0, 0), (4, 12), (7, 12), (11, 0), (8.4, 0), (7.6, 3), (3.4, 3), (2.6, 0)]
A_IN = [(4.1, 5), (6.9, 5), (5.5, 10)]
#: deux carrés à 2 mm : le cône de 60° passe entre eux jusqu'à 1,5 mm de profondeur, plus au-delà
WIDE = [[(0, 0), (8, 0), (8, 8), (0, 8)], [(10, 0), (18, 0), (18, 8), (10, 8)]]
#: trois carrés à 1,2 mm puis 0,5 mm : les deux derniers se rejoignent avant le premier
CHAIN = [[(0, 0), (8, 0), (8, 8), (0, 8)], [(9.2, 0), (17.2, 0), (17.2, 8), (9.2, 8)],
         [(17.7, 0), (25.7, 0), (25.7, 8), (17.7, 8)]]
#: une pointe de 12° (son tiré au pied court sur 5,8 mm) et une paroi de 0,08 mm en travers de cette course
SPIKE = [(0, 0), (10, -1.05), (10, 1.05)]
WALL = [(-2.895, -4), (-2.815, -4), (-2.815, 4), (-2.895, 4)]
ELL = [(0, 0), (12, 0), (12, 5), (5, 5), (5, 12), (0, 12)]


def cone(angle=60.0, tip=0.2, diameter=6.0):
    return model.CamTool(name='Cône', kind='conique', diameter=diameter, tip=tip, angle=angle, number=3,
                         cut_length=8.0)


def cut3d(rings, tool, **kw):
    """(parcours, opération) d'une découpe 3D des contours `rings` (un seul objet, pair-impair)."""
    d = Document()
    d.plate = None
    sh = d.add(Shape(path=geom.Path([geom.polyline(list(r), closed=True) for r in rings]), tool=1))
    op = model.Operation(name='d3', kind='decoupe3d', tool_id=tool.id, items=[sh.id], **kw)
    s = model.CamSetup()
    s.tools = [tool]
    s.operations = [op]
    S.clear_toolpath_cache()
    return S.compute(d, s, op), op


def runs(tp, step=0.05):
    """Suites de points des mouvements de coupe (une suite entre deux rapides), tous les `step` mm."""
    prev, run = None, []
    for m in tp.moves:
        here = (m.x, m.y, m.z)
        if m.kind == 'rapid':
            if len(run) > 1:
                yield run
            run = []
        elif prev is not None:
            pts = [prev] + (list(arc_points(prev, m, 0.002)) if m.is_arc else [here])
            for a, b in zip(pts, pts[1:]):
                n = max(1, int(math.ceil(math.dist(a, b) / step)))
                run.extend(tuple(a[c] + (b[c] - a[c]) * k / n for c in range(3)) for k in range(0 if not run else 1,
                                                                                               n + 1))
        prev = here
    if len(run) > 1:
        yield run


def cuts(tp, step=0.05):
    """Points des mouvements de coupe sous la surface."""
    return [p for run in runs(tp, step) for p in run if p[2] < -1e-9]


def footprint(tool, z: float) -> float:
    """Rayon de l'empreinte du cône à la surface quand sa pointe est à la cote z (refait ici)."""
    return min(tool.tip / 2 + (-z) * math.tan(math.radians(tool.angle) / 2), tool.diameter / 2)


def worst_outside(tp, tool, keep) -> float:
    """Découpe extérieure : la plus grande entame de la matière à garder `keep` (0 : aucune)."""
    return max([footprint(tool, p[2]) - keep.distance(Point(p[0], p[1])) for p in cuts(tp)] + [0.0])


def worst_inside(tp, tool, cavity) -> float:
    """Découpe intérieure : le plus grand débord hors de la forme vidée `cavity` (0 : aucun)."""
    worst = 0.0
    edge = cavity.boundary
    for p in cuts(tp):
        pt = Point(p[0], p[1])
        d = edge.distance(pt)
        worst = max(worst, footprint(tool, p[2]) - (d if cavity.contains(pt) else -d))
    return worst


class Stock:
    """Carte de hauteurs du brut (surface à 0), pas `res` : chaque position de l'outil y imprime le cône."""

    def __init__(self, box, res=0.04):
        self.res, self.x0, self.y0 = res, box[0], box[1]
        self.xs = box[0] + res * np.arange(int((box[2] - box[0]) / res) + 1)
        self.ys = box[1] + res * np.arange(int((box[3] - box[1]) / res) + 1)
        self.h = np.zeros((len(self.ys), len(self.xs)))

    def stamp(self, x, y, z, tool) -> float:
        """Imprime le cône, pointe en (x, y, z) ; rend le volume enlevé (mm³)."""
        if z >= 0:
            return 0.0
        big = footprint(tool, z)
        i0, i1 = max(0, int((x - big - self.x0) / self.res)), int((x + big - self.x0) / self.res) + 2
        j0, j1 = max(0, int((y - big - self.y0) / self.res)), int((y + big - self.y0) / self.res) + 2
        rho = np.hypot(self.xs[i0:i1][None, :] - x, self.ys[j0:j1][:, None] - y)
        surf = z + np.maximum(rho - tool.tip / 2, 0.0) / math.tan(math.radians(tool.angle) / 2)
        surf[rho > big] = np.inf
        win = self.h[j0:j1, i0:i1]
        new = np.minimum(win, surf)
        vol = float((win - new).sum()) * self.res ** 2
        self.h[j0:j1, i0:i1] = new
        return vol


def chip_load(tp, tool, box, window=1.0) -> float:
    """La plus grande quantité de matière enlevée par millimètre de parcours (mm³/mm), sur `window` mm de suite : la
    charge de l'outil. Une passe à pleine matière en enlève plusieurs fois plus qu'une passe prise après la
    précédente."""
    stock = Stock(box)
    worst = 0.0
    for run in runs(tp, 0.04):
        stock.stamp(*run[0], tool)
        steps = [(math.dist(a, b), stock.stamp(*b, tool)) for a, b in zip(run, run[1:])]
        k, length, vol = 0, 0.0, 0.0
        for d, v in steps:
            length, vol = length + d, vol + v
            while length - steps[k][0] >= window:
                length, vol, k = length - steps[k][0], vol - steps[k][1], k + 1
            if length >= window:
                worst = max(worst, vol / length)
    return worst


def levels_in_order(tp, op, tool, zone) -> list:
    """Autour d'une pièce (`zone(x, y)`), les cotes des passes dans l'ordre où l'outil y coupe pour la première
    fois : rangs de `op_levels`, qui doivent se suivre (0, 1, 2…) — une cote sautée est une passe à pleine matière."""
    zs = [round(z, 6) for z in S.op_levels(op, tool)]
    seen = []
    for run in runs(tp, 0.2):
        for a, b in zip(run, run[1:]):                                # (à plat à une cote : une passe, pas une plongée)
            if abs(a[2] - b[2]) < 1e-9 and round(b[2], 6) in zs and zone(b[0], b[1]):
                k = zs.index(round(b[2], 6))
                if k not in seen:
                    seen.append(k)
    return seen


class TestNeighbours(unittest.TestCase):
    """Découpe 3D extérieure de pièces voisines."""

    def test_the_neighbour_is_left_alone(self):
        tool = cone()
        tp, _op = cut3d(SQUARES + [FAR], tool, depth=1.0, step_down=0.34, side='exterieur')
        keep = unary_union([Polygon(r) for r in SQUARES + [FAR]])
        # avant : l'outil qui tournait autour d'un carré passait à 1 mm de profondeur dans l'autre (0,75 mm en surface)
        self.assertLessEqual(worst_outside(tp, tool, keep), EPS)
        self.assertTrue(any('trop proche' in w for w in tp.warnings), tp.warnings)
        # à la première passe (rayon 0,29 : deux rayons < 0,6), le cône passe encore entre les deux carrés
        between = [p for p in cuts(tp) if 8.2 < p[0] < 8.4 and 1.0 < p[1] < 7.0]
        self.assertTrue(between)
        self.assertGreater(min(p[2] for p in between), -0.35)
        # le fond est fait autour des deux carrés réunis, une seule fois : un tour, pas deux
        low = [m for m in tp.moves if m.kind != 'rapid' and abs(m.z + 1.0) < 1e-9 and m.x < 20]
        ring = Polygon(SQUARES[0]).union(Polygon(SQUARES[1])).buffer(footprint(tool, -1.0)).exterior.length
        length = sum(math.dist((a.x, a.y), (b.x, b.y)) for a, b in zip(low, low[1:]))
        self.assertLess(length, 1.3 * ring)
        self.assertGreater(length, 0.9 * ring)

    def test_a_lone_piece_keeps_its_path(self):
        tool = cone()
        tp, _op = cut3d(SQUARES + [FAR], tool, depth=1.0, step_down=0.34, side='exterieur')
        alone, _op = cut3d([FAR], tool, depth=1.0, step_down=0.34, side='exterieur')
        mine = [(m.kind, round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in tp.moves if m.kind != 'rapid'
                and m.x > 25]
        ref = [(m.kind, round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in alone.moves if m.kind != 'rapid']
        self.assertEqual(mine, ref)                                   # mouvement pour mouvement, dans l'ordre
        self.assertEqual(sum('trop proche' in w for w in tp.warnings), 1)
        self.assertIn('2 pièce(s)', next(w for w in tp.warnings if 'trop proche' in w))

    def test_pieces_that_touch_by_a_corner(self):
        tool = cone(30.0, 0.1)
        tp, _op = cut3d(BOWTIE, tool, depth=1.0, side='exterieur')
        keep = unary_union([Polygon(r) for r in BOWTIE])
        self.assertLessEqual(worst_outside(tp, tool, keep), EPS)      # avant : 0,3 mm dans la pointe de l'autre
        self.assertTrue(tp.moves)

    def test_the_common_contour_is_never_cut_in_full_material(self):
        # relecture du 10/12, point (a) : le contour commun était usiné avec la première pièce, avant les passes
        # hautes de sa voisine — autour d'elle, d'un coup à 1,75 mm de profondeur (2,2 fois la charge d'une passe)
        tool = cone()
        how = dict(depth=2.0, step_down=0.25, side='exterieur')
        alone, _op = cut3d([WIDE[0]], tool, **how)
        usual = chip_load(alone, tool, (-3, -3, 21, 11))              # la charge d'une pièce seule, mêmes réglages
        tp, op = cut3d(WIDE, tool, **how)
        self.assertLessEqual(worst_outside(tp, tool, unary_union([Polygon(r) for r in WIDE])), EPS)
        n = len(S.op_levels(op, tool))
        self.assertEqual(levels_in_order(tp, op, tool, lambda x, y: x < 6), list(range(n)))
        self.assertEqual(levels_in_order(tp, op, tool, lambda x, y: x > 12), list(range(n)))   # avant : [6, 7, 0…]
        self.assertLess(chip_load(tp, tool, (-3, -3, 21, 11)), 1.25 * usual)

    def test_a_chain_of_three_pieces(self):
        # les deux dernières se rejoignent à la 2e passe, la première les rejoint à la 4e : chacune a toutes ses
        # passes hautes avant le contour qui l'entoure avec les autres
        tool = cone()
        how = dict(depth=2.0, step_down=0.25, side='exterieur')
        alone, _op = cut3d([CHAIN[0]], tool, **how)
        usual = chip_load(alone, tool, (-3, -3, 29, 11))
        for rings in (CHAIN, [[(25.7 - x, y) for x, y in r] for r in CHAIN]):
            tp, op = cut3d(rings, tool, **how)
            self.assertLessEqual(worst_outside(tp, tool, unary_union([Polygon(r) for r in rings])), EPS)
            n = len(S.op_levels(op, tool))
            for zone in (lambda x, y: x < 6, lambda x, y: 11 < x < 15, lambda x, y: x > 20):
                self.assertEqual(levels_in_order(tp, op, tool, zone), list(range(n)))
            self.assertLess(chip_load(tp, tool, (-3, -3, 29, 11)), 1.25 * usual)
            self.assertIn('3 pièce(s)', next(w for w in tp.warnings if 'trop proche' in w))


class TestPulls(unittest.TestCase):
    """Tirés d'angle : jamais hors de la chute."""

    def test_foot_pull_inside_a_letter(self):
        tool = cone()
        tp, _op = cut3d([A_OUT, A_IN], tool, depth=1.0, side='interieur', foot_pull=True)
        cavity = Polygon(A_OUT, [A_IN])
        # avant : le tiré au pied du sommet du contre-poinçon (31°) allait à 2,5 mm, au-delà du haut de la lettre
        self.assertLessEqual(worst_inside(tp, tool, cavity), EPS)
        self.assertTrue(any('non usiné' in w for w in tp.warnings), tp.warnings)
        self.assertTrue(any('au pied' in w for w in tp.warnings), tp.warnings)      # les tirés justes restent

    def test_foot_pull_between_pieces(self):
        tool = cone()
        plain, _op = cut3d(BOWTIE, tool, depth=1.0, side='exterieur')
        tp, _op = cut3d(BOWTIE, tool, depth=1.0, side='exterieur', foot_pull=True)
        keep = unary_union([Polygon(r) for r in BOWTIE])
        self.assertLessEqual(worst_outside(tp, tool, keep), EPS)
        self.assertGreater(len(tp.moves), len(plain.moves))           # les tirés des angles libres sont faits
        self.assertTrue(any('non usiné' in w for w in tp.warnings), tp.warnings)

    def test_a_thin_wall_across_the_pull(self):
        # relecture du 10/12, point (b) : quatre ou cinq disques contrôlés le long du tiré — une paroi de 0,08 mm
        # passait entre deux disques, et le tiré la coupait en deux à la cote la plus basse
        tool = cone()
        how = dict(depth=1.0, foot_pull=True, foot_pull_min=5.0)
        tp, _op = cut3d([SPIKE, WALL], tool, side='exterieur', **how)
        keep = unary_union([Polygon(SPIKE), Polygon(WALL)])
        self.assertLessEqual(worst_outside(tp, tool, keep), EPS)
        self.assertIn('1 tiré(s) d\'angle non usiné', ' '.join(tp.warnings))
        self.assertTrue(any('au pied' in w for w in tp.warnings), tp.warnings)      # ceux de la base de la pointe
        # la même pointe et la même paroi en îlots d'une forme vidée
        frame = [(-8, -6), (14, -6), (14, 6), (-8, 6)]
        tp, _op = cut3d([frame, SPIKE, WALL], tool, side='interieur', **how)
        self.assertLessEqual(worst_inside(tp, tool, Polygon(frame, [SPIKE, WALL])), EPS)
        self.assertIn('1 tiré(s) d\'angle non usiné', ' '.join(tp.warnings))
        # sans la paroi, le tiré de la pointe est juste : il reste
        tp, _op = cut3d([SPIKE], tool, side='exterieur', **how)
        self.assertLessEqual(worst_outside(tp, tool, Polygon(SPIKE)), EPS)
        self.assertIn('3 tiré(s) d\'angle au pied', ' '.join(tp.warnings))
        self.assertNotIn('non usiné', ' '.join(tp.warnings))

    def test_a_cone_shorter_than_the_depth(self):
        # le rayon du cône ne grandit plus au-dessus de son corps (Ø 1 : 0,69 mm de haut) : à 1,5 mm de profondeur,
        # un tiré d'angle au sommet garde ce rayon plus longtemps que la pente de sa course — il mordait les deux
        # parois de son angle ; il n'est plus usiné
        tool = cone(diameter=1.0)
        tp, _op = cut3d([ELL], tool, depth=1.5, side='exterieur', corner_pull=True)
        self.assertLessEqual(worst_outside(tp, tool, Polygon(ELL)), EPS)
        self.assertTrue(any('non usiné' in w for w in tp.warnings), tp.warnings)
        # avec un cône assez haut, les mêmes tirés sont justes : ils restent
        tool = cone()
        tp, _op = cut3d([ELL], tool, depth=1.0, side='exterieur', corner_pull=True, foot_pull=True)
        self.assertLessEqual(worst_outside(tp, tool, Polygon(ELL)), EPS)
        text = ' '.join(tp.warnings)
        self.assertIn('1 tiré(s) d\'angle', text)
        self.assertIn('5 tiré(s) d\'angle au pied', text)
        self.assertNotIn('non usiné', text)


if __name__ == '__main__':
    unittest.main()
