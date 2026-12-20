"""Round rvcarve : la part en Python de la gravure 2,5D liée (Finition au cône, `cam/finish.py`). Le nœud le plus près
d'un point n'est plus cherché dans les neuf cases de la grille quand le rayon est petit devant la case (une case suffit
presque toujours) ; les bouts d'axe sans issue sont retirés sans refaire la liste des départs de tous les nœuds. Mêmes
nœuds, mêmes graphes, mêmes parcours au bit près : les versions d'avant sont recopiées ici pour comparer."""
import hashlib
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rvcarve.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

from vectordrive.cam import finish as F  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402


# --- les versions d'avant (round 1398), pour comparer ------------------------------------------------------------

def old_near(g, p, radius):
    cx, cy = int(math.floor(p[0] / g.cell)), int(math.floor(p[1] / g.cell))
    best, bd = None, radius
    for i in range(cx - 1, cx + 2):
        for j in range(cy - 1, cy + 2):
            for n in g.cells.get((i, j), ()):
                d = math.dist(g.pos[n][:2], p[:2])
                if d <= bd:
                    best, bd = n, d
    return best


def old_drop(g, limit):
    dead = set()
    for k, e in enumerate(g.he):
        if k in dead or e[4] != 'axe' or k % 2:
            continue
        free = len(g.out[e[0]]) == 1 or len(g.out[e[1]]) == 1
        length = sum(math.dist(a[:2], b[:2]) for a, b in zip(e[2], e[2][1:]))
        if free and length < limit:
            dead |= {k, e[3]}
    if not dead:
        return
    for n, hs in list(g.out.items()):
        g.out[n] = [h for h in hs if h not in dead]
        if not g.out[n]:
            del g.out[n]
    for k in dead:
        g.he[k][4] = 'dos'


def as_before():
    """Le code d'avant à la place du neuf, le temps d'un bloc `with`."""
    near = mock.patch.object(F._Graph, 'near', old_near)
    drop = mock.patch.object(F, '_drop_short_leaves', old_drop)

    class Both:
        def __enter__(self):
            near.__enter__()
            drop.__enter__()

        def __exit__(self, *exc):
            drop.__exit__(*exc)
            near.__exit__(*exc)
    return Both()


# --- dessins d'essai (fabriqués) ---------------------------------------------------------------------------------

def square(x0, y0, x1, y1):
    return geom.polyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], closed=True)


def poly(pts):
    return geom.polyline(pts, closed=True)


def drawing(*paths):
    doc = Document()
    layer = Layer(name='Plan 1', items=[Shape(path=geom.Path([p])) for p in paths])
    doc.layers[:] = [layer]
    doc.active = layer.id
    doc.plate = Plate(width=300, height=200)
    return doc


def letters():
    """Un cadre, des formes à angles vifs, une branche étroite, une île dans un trou, un trait courbe : tirés d'angle,
    axes et anneaux."""
    wave = [(12 + 0.4 * k, 14 + 3 * math.sin(k / 3)) for k in range(40)]
    wave += [(x, y + 1.1) for x, y in wave[::-1]]
    return drawing(square(0, 0, 60, 40),
                   poly([(5, 5), (25, 5), (25, 9), (9, 9), (9, 30), (5, 30)]),
                   poly([(30, 5), (55, 5), (42, 35)]),
                   square(8, 32, 28, 37),
                   square(10, 33, 26, 36),
                   poly([(33, 10), (37, 10), (37.6, 25), (33.4, 25)]),
                   poly(wave))


def cone(tip=0.2, angle=30.0):
    return M.CamTool(name='k', kind='conique', diameter=6.0, tip=tip, angle=angle, step_down=0.5)


def finition(doc, **kw):
    k = cone()
    setup = M.CamSetup(tools=[k])
    op = M.Operation(kind='vcarve', tool_id=k.id, depth=1.0, climb=True)
    op.vcarve_step = 0.5
    op.vcarve_edges_only = True
    for key, v in kw.items():
        setattr(op, key, v)
    setup.operations = [op]
    return [S.compute(doc, setup, op, (0.0, 0.0))]


def linked(doc):
    """Comme le banc de 40 gravures, en petit : poche Ø2 à 0,15 de surépaisseur, puis cône 0,2 lié en paliers de
    0,2 (Finition, fond repris, petites poches)."""
    f2, k = M.CamTool(name='f2', kind='fraise', diameter=2.0, step_down=0.3), cone(0.2)
    setup = M.CamSetup(tools=[f2, k])
    p = M.Operation(kind='poche', name='P', tool_id=f2.id, depth=0.4, stock=0.15)
    v = M.Operation(kind='vcarve', name='V', tool_id=k.id, depth=0.4, resolution=0.05, vcarve_edges_only=True)
    v.link_previous, v.vcarve_step = True, 0.2
    setup.operations = [p, v]
    return S.compute_all(doc, setup)


def print_of(tps) -> str:
    """Empreinte des mouvements à pleine précision (repr des flottants), avertissements compris."""
    h = hashlib.sha256()
    for x in tps:
        for m in x.moves:
            h.update(f'{m.kind} {m.x!r} {m.y!r} {m.z!r} {m.cx!r} {m.cy!r} {m.fin}\n'.encode())
        h.update('\n'.join(x.warnings).encode())
    return h.hexdigest()


def count_moves(tps) -> int:
    return sum(len(x.moves) for x in tps)


class CountingCells(dict):
    """Les cases d'une grille, qui comptent les cases lues."""
    reads = 0

    def get(self, key, default=None):
        CountingCells.reads += 1
        return super().get(key, default)


def scattered(seed, cell):
    """Des points au hasard, en paquets à moins du rayon les uns des autres, sur les bords des cases, loin de
    l'origine et en négatif."""
    rnd = random.Random(seed)
    pts = []
    for _k in range(400):
        x, y = rnd.uniform(-1, 1), rnd.uniform(-1, 1)
        pts.append((x, y, -0.1))
        for _j in range(rnd.randint(0, 3)):
            pts.append((x + rnd.uniform(-1.5e-4, 1.5e-4), y + rnd.uniform(-1.5e-4, 1.5e-4), -0.1))
    for i in range(-5, 6):
        pts += [(i * cell, 0.3, 0.0), (i * cell + 5e-5, 0.3, 0.0), (0.2, i * cell - 5e-5, 0.0),
                (i * cell, i * cell, 0.0)]
    for _k in range(100):
        x, y = 1e5 + rnd.uniform(0, 1), -2e4 - rnd.uniform(0, 1)
        pts += [(x, y, 0.0), (x + 4e-5, y - 3e-5, 0.0)]
    return pts


# --- essais ------------------------------------------------------------------------------------------------------

class Grille(unittest.TestCase):

    def build(self, cell, seed):
        g = F._Graph(True, cell)
        pts = scattered(seed, cell)
        for k in range(0, len(pts), 37):
            g.chain(pts[k:k + 37], 'anneau')
        return g, pts

    def test_near_same_node_as_the_nine_cells(self):
        for cell, seed in ((0.06, 1), (0.003, 2), (1.0, 3)):
            g, pts = self.build(cell, seed)
            rnd = random.Random(seed)
            queries = pts[::3] + [(x + rnd.uniform(-3e-4, 3e-4), y + rnd.uniform(-3e-4, 3e-4))
                                  for x, y, _z in pts[1::5]]
            for r in (0.0, 1e-4, 3e-4, cell / 8 - 1e-9, cell / 8, cell):
                for q in queries:
                    self.assertEqual(g.near(q, r), old_near(g, q, r), (cell, r, q))

    def test_graph_built_as_before(self):
        for cell, seed in ((0.06, 4), (0.003, 5)):
            a, _pts = self.build(cell, seed)
            with as_before():
                b, _pts = self.build(cell, seed)
            self.assertEqual((a.pos, a.he, a.out, a.faces()), (b.pos, b.he, b.out, b.faces()))

    def test_small_radius_reads_fewer_cells(self):
        g, pts = self.build(0.06, 6)
        g.cells = CountingCells(g.cells)
        CountingCells.reads = 0
        for p in pts[:300]:
            g.near(p, 1e-4)
        self.assertLess(CountingCells.reads, 2 * 300)            # avant : 9 par point
        CountingCells.reads = 0
        for p in pts[:300]:
            g.near(p, 0.06)                                       # rayon de la case : les neuf, comme avant
        self.assertEqual(CountingCells.reads, 9 * 300)

    def test_moved_node_still_found(self):
        """Un nœud déplacé reste dans la case de sa création : après un `move`, les neuf cases, comme avant."""
        g = F._Graph(True, 0.06)
        g.chain([(0.0595, 0.01, -0.2), (0.0, 0.01, -0.2)], 'axe')
        g.move(0, (0.06004, 0.01, -0.2))                          # passé dans la case voisine
        q = (0.06006, 0.01)
        self.assertEqual(old_near(g, q, 1e-4), 0)
        self.assertEqual(g.near(q, 1e-4), 0)
        self.assertEqual(g.node((0.06006, 0.01, -0.2)), 0)


class Feuilles(unittest.TestCase):

    def graph(self):
        g = F._Graph(True, 0.06)
        g.chain([(0, 0, -0.3), (2, 0, -0.3), (2, 2, -0.3), (0, 2, -0.3), (0, 0, -0.3)], 'anneau')
        g.chain([(4, 0, -0.3), (6, 0, -0.3), (6, 2, -0.3), (4, 0, -0.3)], 'anneau')
        g.edge([(2, 2, -0.3), (2.05, 2.05, -0.35), (2.1, 2.1, -0.4)], 'axe')    # bout sans issue de 0,14 mm
        g.edge([(0, 2, -0.3), (-1, 3, -0.6)], 'axe')                          # trop long : gardé
        return g

    def test_short_leaf_dropped_as_before(self):
        a, b = self.graph(), self.graph()
        F._drop_short_leaves(a, 0.24)
        old_drop(b, 0.24)
        self.assertEqual((a.he, a.out, a.faces()), (b.he, b.out, b.faces()))
        self.assertEqual((a.he[14][4], a.he[15][4], a.he[16][4]), ('dos', 'dos', 'axe'))
        self.assertNotIn(a.he[14][1], a.out)

    def test_untouched_nodes_keep_their_lists(self):
        g = self.graph()
        before = {n: hs for n, hs in g.out.items()}
        F._drop_short_leaves(g, 0.24)
        touched = {g.he[14][0], g.he[15][0]}
        kept = [n for n in before if n not in touched]
        self.assertGreater(len(kept), 5)
        for n in kept:
            self.assertIs(g.out[n], before[n], n)                 # avant : toutes les listes refaites

    def test_level_graphs_as_before(self):
        doc = letters()
        k = cone()
        op = M.Operation(kind='vcarve', tool_id=k.id, depth=1.0, climb=True)
        reg = S.region([g for it in S.source_items(doc, op) if (g := S.item_geometry(it))], 0.01)
        tan_h = math.tan(math.radians(15))
        qs = S._quad_segs(0.2, 0.01)
        for z, wall_right in ((-0.3, True), (-1.0, False), (-0.6, True)):
            g, short = F._level_graph(reg, z, 0.1, tan_h, op, 0.05, qs, wall_right)
            with as_before():
                h, short2 = F._level_graph(reg, z, 0.1, tan_h, op, 0.05, qs, wall_right)
            self.assertGreater(len(g.he), 200)
            self.assertEqual((g.pos, g.he, g.out, g.faces(), short), (h.pos, h.he, h.out, h.faces(), short2))


class Parcours(unittest.TestCase):
    """Le parcours calculé avec le code neuf, puis avec celui d'avant à sa place : les mêmes mouvements au bit près."""

    def same(self, run, at_least):
        new = run()
        with as_before():
            old = run()
        self.assertGreater(count_moves(new), at_least)
        self.assertEqual(count_moves(new), count_moves(old))
        self.assertEqual(print_of(new), print_of(old))

    def test_simple_square(self):
        self.same(lambda: finition(drawing(square(0, 0, 10, 6))), 10)

    def test_finition_by_passes(self):
        self.same(lambda: finition(letters()), 200)

    def test_finition_3d_only_other_side(self):
        self.same(lambda: finition(letters(), climb=False, finish_3d_only=True), 50)

    def test_linked_in_layers(self):
        self.same(lambda: linked(letters()), 500)


if __name__ == '__main__':
    unittest.main()
