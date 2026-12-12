"""Round rdec3d2 (campagne du 10/12 : « invest debug improve until 17pm ») — découpe 3D, deux lenteurs corrigées
sans changer un seul mouvement :
- identité : chaque parcours est comparé, mouvement pour mouvement, à celui de l'ancien chemin gardé ici en
  référence (`old_join`, `old_free` : le code du round précédent, remis à la place du neuf le temps d'un calcul) ;
- chaque pièce ne cherche plus sa partie du contour commun à chaque cote (nombre de recherches compté, pas de durée) ;
- un tiré de cône entier se contrôle sur deux disques, un tiré sans pièce à portée sur aucun ; un cône plus court
  que la profondeur garde ses 17 jalons, et son refus a son propre avis."""
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdec3d2.ini'))

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

SQUARES = [[(0, 0), (8, 0), (8, 8), (0, 8)], [(8.6, 0), (16, 0), (16, 8), (8.6, 8)]]
FAR = [(30, 0), (38, 0), (38, 8), (30, 8)]
BOWTIE = [[(0, 0), (6, 4), (0, 8)], [(12, 0), (12, 8), (6, 4)]]
A_OUT = [(0, 0), (4, 12), (7, 12), (11, 0), (8.4, 0), (7.6, 3), (3.4, 3), (2.6, 0)]
A_IN = [(4.1, 5), (6.9, 5), (5.5, 10)]
CHAIN = [[(0, 0), (8, 0), (8, 8), (0, 8)], [(9.2, 0), (17.2, 0), (17.2, 8), (9.2, 8)],
         [(17.7, 0), (25.7, 0), (25.7, 8), (17.7, 8)]]
SPIKE = [(0, 0), (10, -1.05), (10, 1.05)]
WALL = [(-2.895, -4), (-2.815, -4), (-2.815, 4), (-2.895, 4)]
ELL = [(0, 0), (12, 0), (12, 5), (5, 5), (5, 12), (0, 12)]
FRAME = [(-8, -6), (14, -6), (14, 6), (-8, 6)]


def star(cx, cy, ro=3.0, ri=2.2, n=24, a0=0.0):
    return [(cx + (ro if k % 2 == 0 else ri) * math.cos(math.pi * k / n + a0),
             cy + (ro if k % 2 == 0 else ri) * math.sin(math.pi * k / n + a0)) for k in range(2 * n)]


def grid(side, pitch=6.9):
    """Grille d'étoiles de 48 sommets, à 0,9 mm l'une de l'autre."""
    return [star(pitch * i, pitch * j) for i in range(side) for j in range(side)]


def cone(angle=60.0, tip=0.2, diameter=6.0):
    return model.CamTool(name='Cône', kind='conique', diameter=diameter, tip=tip, angle=angle, number=3,
                         cut_length=8.0)


def cut3d(rings, tool, **kw):
    """Parcours d'une découpe 3D des contours `rings` (un seul objet, pair-impair)."""
    d = Document()
    d.plate = None
    sh = d.add(Shape(path=geom.Path([geom.polyline(list(r), closed=True) for r in rings]), tool=1))
    op = model.Operation(name='d3', kind='decoupe3d', tool_id=tool.id, items=[sh.id], **kw)
    s = model.CamSetup()
    s.tools = [tool]
    s.operations = [op]
    S.clear_toolpath_cache()
    return S.compute(d, s, op)


def old_join(self, ci, k, out):
    """`_Crowd._join` du round précédent : la partie de chaque pièce cherchée dans un arbre des parties."""
    z, r = self.levels[k]
    if k not in self.blobs:
        whole = S.buffer_checked(self.reg, r, S._quad_segs(max(r, self.tol), self.tol))
        parts = [p for p in getattr(whole, 'geoms', [whole]) if not p.is_empty]
        self.blobs[k] = (parts, shapely.STRtree(parts) if parts else None)
    parts, tree = self.blobs[k]
    for i in ([int(i) for i in tree.query(self.comps[ci], predicate='intersects')] if tree is not None else []):
        if (k, i) in self.done:
            continue
        self.done.add((k, i))
        for m in (int(m) for m in self.tree.query(parts[i], predicate='intersects')):
            self.merged.add(m)
            if m != ci:
                self._upto(m, k, out)
        out.append((parts[i], z))


def old_free(self, comp, discs):
    """`_PullGuard.free` du round précédent : tous les jalons, toutes les enveloppes, leur réunion."""
    xs, ys, rs = zip(*discs)
    ds = shapely.buffer(shapely.points(xs, ys), [max(r - self.margin, 1e-6) for r in rs], quad_segs=32)
    swept = shapely.union_all(shapely.convex_hull(shapely.union(ds[:-1], ds[1:])))
    if self.tree is not None:
        hit = len(self.tree.query(swept, predicate='intersects')) > 0
    else:
        hit = not comp.covers(swept)
    self.skipped += hit
    return not hit


def moves_of(tp) -> list:
    return [(m.kind, m.x, m.y, m.z, bool(m.is_arc)) for m in tp.moves]


def both(rings, tool, **kw):
    """(parcours de l'ancien chemin, parcours du neuf) du même calcul."""
    with mock.patch.object(S._Crowd, '_join', old_join), mock.patch.object(S._PullGuard, 'free', old_free):
        old = cut3d(rings, tool, **kw)
    return old, cut3d(rings, tool, **kw)


def notes(tp) -> list:
    """Les avis, sans la cause d'un tiré refusé (le texte du cône trop court est neuf)."""
    return sorted(w for w in tp.warnings if 'non usiné' not in w)


def random_stars(seed):
    """Étoiles tirées au sort, dehors ou en îlots d'un cadre, tirés au sommet et au pied (graine fixe)."""
    from shapely.geometry import Polygon
    rnd = random.Random(5000 + seed)
    tool = rnd.choice([cone(), cone(30.0, 0.1), cone(diameter=1.0), cone(90.0, 0.3)])
    rings, x = [], 0.0
    for _k in range(rnd.randint(1, 3)):
        n, ro = rnd.randint(3, 7), rnd.uniform(3, 6)
        rings.append(star(x + ro, 0.0, ro, ro * rnd.uniform(0.2, 0.8), n, rnd.uniform(0, 6.28)))
        x += 2 * ro + rnd.choice([-1.0, 0.1, 0.3, 0.8, 1.5, 3.0])
    fill = shapely.union_all([Polygon(r) for r in rings])
    outline = [list(g.exterior.coords)[:-1] for g in getattr(fill, 'geoms', [fill])]
    side = rnd.choice(['exterieur', 'interieur', 'ilots'])
    if side == 'ilots':
        outline, side = [[(-4, -9), (x + 6, -9), (x + 6, 9), (-4, 9)]] + outline, 'interieur'
    return outline, tool, dict(depth=rnd.choice([0.6, 1.0, 1.5]), side=side, corner_pull=True, foot_pull=True,
                               foot_pull_min=rnd.choice([5.0, 22.5]), corner_pull_z=rnd.choice([0.0, 0.5]))


class TestSamePaths(unittest.TestCase):
    """Les parcours ne changent pas : l'ancien chemin et le neuf, mouvement pour mouvement."""

    def same(self, label, rings, tool, **kw):
        old, new = both(rings, tool, **kw)
        self.assertTrue(new.moves, label)
        self.assertEqual(moves_of(new), moves_of(old), label)
        self.assertEqual(notes(new), notes(old), label)
        self.assertEqual(sum('non usiné' in w for w in new.warnings) > 0,
                         sum('non usiné' in w for w in old.warnings) > 0, label)

    def test_neighbours(self):
        deep = dict(depth=2.0, step_down=0.25, side='exterieur')
        self.same('carrés', SQUARES + [FAR], cone(), depth=1.0, step_down=0.34, side='exterieur')
        self.same('chaîne', CHAIN, cone(), **deep)
        self.same('chaîne retournée', [[(25.7 - x, y) for x, y in r] for r in CHAIN], cone(), **deep)
        self.same('chaîne en rampe', CHAIN, cone(), ramp=True, **deep)
        self.same('triangles', BOWTIE, cone(30.0, 0.1), depth=1.0, side='exterieur', foot_pull=True)
        self.same('étoiles serrées', grid(4), cone(), **deep)
        self.same('étoiles espacées', grid(3, 10.0), cone(), **deep)

    def test_pulls(self):
        both_pulls = dict(depth=1.0, corner_pull=True, foot_pull=True)
        self.same('étoiles serrées', grid(3), cone(), side='exterieur', step_down=0.5, **both_pulls)
        self.same('étoiles espacées', grid(2, 10.0), cone(), side='exterieur', **both_pulls)
        self.same('étoile vidée', [star(0, 0)], cone(), side='interieur', **both_pulls)
        self.same('lettre vidée', [A_OUT, A_IN], cone(), side='interieur', **both_pulls)
        self.same('lettre', [A_OUT, A_IN], cone(), side='exterieur', corner_pull_z=0.5, **both_pulls)
        self.same('paroi mince', [SPIKE, WALL], cone(), side='exterieur', foot_pull_min=5.0, **both_pulls)
        self.same('paroi mince en îlot', [FRAME, SPIKE, WALL], cone(), side='interieur', foot_pull_min=5.0,
                  **both_pulls)
        self.same('équerre', [ELL], cone(), side='exterieur', **both_pulls)
        self.same('équerre, surépaisseur', [ELL], cone(), side='exterieur', stock=0.1, **both_pulls)
        self.same('pointe fine', [ELL], cone(20.0, 0.02), side='exterieur', **both_pulls)   # rayon sous le jeu au bout
        for side in ('exterieur', 'interieur'):
            self.same('cône court ' + side, [ELL], cone(diameter=1.0), side=side, depth=1.5, corner_pull=True,
                      foot_pull=True)

    def test_random_stars(self):
        for seed in range(24):
            rings, tool, kw = random_stars(seed)
            self.same(f'tirage {seed}', rings, tool, **kw)


class TestLessWork(unittest.TestCase):
    """Le travail épargné, compté (aucune durée)."""

    def test_a_piece_looks_for_its_part_once(self):
        # 25 étoiles serrées, 8 cotes dont 6 communes : avant, une recherche par pièce et par cote commune dans le
        # contour commun (plus de 150) ; maintenant les pièces de chaque partie sont relevées à la création
        real, seen = shapely.STRtree.query, []

        def spy(self, geometry, predicate=None, distance=None):
            seen.append(predicate)
            return real(self, geometry, predicate=predicate, distance=distance)

        with mock.patch.object(shapely.STRtree, 'query', spy):
            tp = cut3d(grid(5), cone(), depth=2.0, step_down=0.25, side='exterieur')
        self.assertIn('25 pièce(s)', ' '.join(tp.warnings))
        self.assertLess(seen.count('intersects'), 25)

    def discs(self, rings, tool, **kw):
        """Tailles des lots de disques construits par le contrôle des tirés pendant un calcul."""
        real, sizes = shapely.buffer, []

        def spy(geometry, distance, *a, **k):
            if np.ndim(geometry) == 1:
                sizes.append(len(geometry))
            return real(geometry, distance, *a, **k)

        with mock.patch.object(shapely, 'buffer', spy):
            tp = cut3d(rings, tool, **kw)
        return sizes, ' '.join(tp.warnings)

    def test_two_discs_for_a_whole_cone(self):
        # tiré au sommet d'une équerre : avant, 17 disques et 16 enveloppes ; le rayon varie en ligne droite
        sizes, text = self.discs([ELL], cone(), depth=1.0, side='exterieur', corner_pull=True)
        self.assertEqual(sizes, [2])
        self.assertIn('1 tiré(s) d\'angle', text)
        self.assertNotIn('non usiné', text)

    def test_nothing_built_when_no_piece_is_near(self):
        # tirés au pied d'une pièce seule : la course reste à un rayon de son propre sommet, aucune pièce à portée
        sizes, text = self.discs([ELL], cone(), depth=1.0, side='exterieur', foot_pull=True)
        self.assertEqual(sizes, [])
        self.assertIn('5 tiré(s) d\'angle au pied', text)
        # une voisine dans la course : le contrôle fin est fait, le tiré refusé
        sizes, text = self.discs([SPIKE, WALL], cone(), depth=1.0, side='exterieur', foot_pull=True,
                                 foot_pull_min=5.0)
        self.assertIn(2, sizes)
        self.assertIn('1 tiré(s) d\'angle non usiné', text)

    def test_a_short_cone_keeps_its_full_check_and_says_why(self):
        sizes, text = self.discs([ELL], cone(diameter=1.0), depth=1.5, side='exterieur', corner_pull=True)
        self.assertEqual(sizes, [17])                                  # rayon cassé au corps du cône : tous les jalons
        self.assertIn('1 tiré(s) d\'angle non usiné(s) : le cône est plus court que la profondeur', text)
        self.assertNotIn('pièce voisine', text)                        # la cause est l'outil, pas une paroi
        # un tiré refusé par une paroi garde l'avis d'avant
        _sizes, text = self.discs([A_OUT, A_IN], cone(), depth=1.0, side='interieur', foot_pull=True)
        self.assertIn('1 tiré(s) d\'angle non usiné(s) : le cône y sortirait de la chute', text)
        self.assertNotIn('plus court', text)


if __name__ == '__main__':
    unittest.main()
