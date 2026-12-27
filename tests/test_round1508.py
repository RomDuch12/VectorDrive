"""Round « drust4 » (26/12) : balayage entre deux chemins parallèles posés de biais — des trous au fond du relief et des
hauteurs fausses, natif comme Python (soustraction de deux nombres presque égaux) ; « Niveaux constants » — le pied des
parois oublié quand une passe tombe à la cote d'un fond plat ; ébauche 3D — un fond plat laissé, plein d'une passe."""
import math
import os
import random
import struct
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402  (réglages et dossiers isolés)

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import galbe, reste_native, sweep  # noqa: E402
from vectordrive.core.document import Document  # noqa: E402

natif = unittest.skipIf(reste_native.NATIVE is None, 'moteur natif absent')
FIELDS = (sweep.two_rails_field, sweep.two_rails_python)


def rails(length, width, deg, n, origin=(0.0, 0.0)):
    """Deux droites parallèles de `n` points, tournées de `deg` ; et le repère (origine, sens, travers)."""
    a = math.radians(deg)
    u, v, o = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)]), np.array(origin)
    first = o + np.multiply.outer(np.linspace(0, length, n), u)
    return first, first + width * v, (o, u, v)


def bump(width, height=5.0):
    """Un profil en bosse, nul aux deux bords."""
    x = np.linspace(0, width, 301)
    return x, height * np.sin(np.pi * x / width)


class DroitesDeBiais(unittest.TestCase):
    def test_every_point_has_its_height(self):
        """Point par point, contre la distance au premier chemin (calculée ici)."""
        for length, width, deg, n in ((200, 150, 27, 2000), (400, 150, 84.6, 2000), (120, 40, 200, 1200)):
            A, B, (o, u, v) = rails(length, width, deg, n, (12.3, -7.1))
            box = np.vstack([A, B])
            X, Y = np.meshgrid(np.arange(box[:, 0].min(), box[:, 0].max(), 2.03),
                               np.arange(box[:, 1].max(), box[:, 1].min(), -2.03))
            s, w = (X - o[0]) * u[0] + (Y - o[1]) * u[1], (X - o[0]) * v[0] + (Y - o[1]) * v[1]
            m = (s > .1) & (s < length - .1) & (w > .1) & (w < width - .1)
            prof = bump(width)
            for field in FIELDS:
                H, ok = field(A, B, prof)(X, Y)
                self.assertEqual(int((m & ~ok).sum()), 0, (field.__name__, deg))
                self.assertLess(np.abs(H - np.interp(w, *prof))[m].max(), 1e-6, (field.__name__, deg))
                self.assertFalse(ok[(s < -.1) | (s > length + .1) | (w < -.1) | (w > width + .1)].any())

    @natif
    def test_whole_relief(self):
        """L'image de la commande : aucun trou dans la bosse."""
        a, b, (o, u, v) = rails(200, 150, 27, 2)
        prof = [(float(x), float(z)) for x, z in zip(*bump(150))]
        img = sweep.sweep_two([tuple(p) for p in a], [tuple(p) for p in b], False, prof,
                              sweep.SweepSpec(kind='deux_chemins', resolution=0.2))
        H, x0, y1, res = galbe.decode(img)
        X, Y = np.meshgrid(x0 + (np.arange(H.shape[1]) + .5) * res, y1 - (np.arange(H.shape[0]) + .5) * res)
        s, w = X * u[0] + Y * u[1], X * v[0] + Y * v[1]
        m = (s > res) & (s < 200 - res) & (w > 5) & (w < 145)
        self.assertGreater(int(m.sum()), 600_000)
        self.assertLess(np.abs(H - 5 * np.sin(np.pi * w / 150))[m].max(), 2e-3)

    @natif
    def test_native_like_python(self):
        """Presque parallèles, de biais, éventail : les mêmes bits par le moteur et en Python."""
        rnd = random.Random(26)
        for k in range(30):
            n = rnd.choice([2, 3, 40, 400])
            A, B, _ = rails(rnd.uniform(5, 200), rnd.uniform(1, 90), rnd.uniform(0, 360), n)
            B = B + np.multiply.outer(np.linspace(0, 1, n), [rnd.choice([0, 1e-9, 1e-5, 3]), 0])
            box, prof = np.vstack([A, B]), bump(rnd.uniform(1, 40))
            xs = np.linspace(box[:, 0].min(), box[:, 0].max(), 50)
            ys = np.linspace(box[:, 1].max(), box[:, 1].min(), 40)
            X, Y = np.meshgrid(xs, ys)
            got = reste_native.rails(A, B, prof, None, k % 2 > 0, xs, ys)
            H, ok = sweep.two_rails_python(A, B, prof, None, k % 2 > 0)(X, Y)
            self.assertIsNotNone(got, k)
            self.assertEqual((got[0].tobytes(), got[1].tobytes()), (H.tobytes(), ok.tobytes()), k)


class CheminsCourbes(unittest.TestCase):
    def test_points_of_the_surface(self):
        """Un point construit entre les deux chemins, à la part v de l'écart, a la hauteur du profil à v."""
        rnd = random.Random(4)
        t = np.linspace(0, 1, 150)
        prof = bump(10.0)
        for k in range(12):
            turn, wave, ratio = rnd.uniform(.3, 6), rnd.choice([0, 0, .3]), rnd.uniform(1.2, 4)
            r = 20 + wave * np.sin(9 * t)
            c = np.column_stack([np.cos(turn * t), np.sin(turn * t)])
            A, B = c * r[:, None], c * (r * ratio)[:, None]
            for field in FIELDS:
                for _ in range(8):
                    i, f, v = rnd.randrange(149), rnd.random(), rnd.uniform(.01, .99)
                    p = (1 - v) * (A[i] + f * (A[i + 1] - A[i])) + v * (B[i] + f * (B[i + 1] - B[i]))
                    H, ok = field(A, B, prof)(np.array([[p[0]]]), np.array([[p[1]]]))
                    self.assertTrue(ok[0, 0], k)
                    self.assertAlmostEqual(H[0, 0], np.interp(10 * v, *prof), 6)

    def test_mirrored_paths(self):
        """Un chemin et son symétrique (axe à 45°) : chaque point atteint, à la hauteur du profil ou plus haut."""
        prof = bump(5.0, 2.0)
        for seed in (3, 8, 13, 17, 30, 84, 96, 112):
            gen, rnd = np.random.default_rng(seed), random.Random(seed)
            A = np.cumsum(gen.normal(size=(9, 2)), axis=0) * 30
            B = A[:, ::-1].copy()
            for field in FIELDS:
                for _ in range(20):
                    i, f, v = rnd.randrange(8), rnd.random(), rnd.uniform(.01, .99)
                    p = (1 - v) * (A[i] + f * (A[i + 1] - A[i])) + v * (B[i] + f * (B[i + 1] - B[i]))
                    H, ok = field(A, B, prof)(np.array([[p[0]]]), np.array([[p[1]]]))
                    self.assertTrue(ok[0, 0], seed)
                    self.assertGreater(H[0, 0], np.interp(5 * v, *prof) - 1e-6, seed)


class NiveauxConstants(unittest.TestCase):
    """Des pavés à cotes rondes, jugés par shapely : le tour des parois à chaque passe, rien d'autre."""
    DEPTH, RADIUS, RES = 5.0, 3.0, 0.1

    def part(self, x, y):
        """Un socle (dessus à -3) et trois bossages (dessus à 0, 0 et -1) : (x0, y0, x1, y1, haut)."""
        return [(x, y, x + 60, y + 40, -3.0), (x + 5, y + 5, x + 25, y + 35, 0.0), (x + 33, y + 5, x + 55, y + 35, 0.0),
                (x + 5, y + 5, x + 55, y + 12, -1.0)]

    def stl(self, boxes, up=0.0):
        """Le fichier de la pièce, son dessus à `up` (en simple précision, comme tout STL)."""
        out = []
        for x0, y0, x1, y1, z1 in boxes:
            c = [(x, y, z) for z in (up - self.DEPTH, up + z1) for y in (y0, y1) for x in (x0, x1)]
            for a, b, e, d in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (1, 3, 7, 5), (3, 2, 6, 7), (2, 0, 4, 6)):
                out += [(c[a], c[b], c[e]), (c[a], c[e], c[d])]
        path = os.path.join(tempfile.mkdtemp(), 'p.stl')
        with open(path, 'wb') as f:
            f.write(b' ' * 80 + struct.pack('<I', len(out)))
            for t in out:
                f.write(struct.pack('<12fH', 0, 0, 0, *np.ravel(t), 0))
        return path

    def passes(self, boxes, slope_min=40.0, up=0.0, **kw):
        """{cote : tracé en avance à cette cote}."""
        tool = model.CamTool(kind='fraise', diameter=2 * self.RADIUS, stepover=0.4, step_down=1.0)
        op = model.Operation(**{'kind': 'niveaux3d', 'tool_id': tool.id, 'depth': 0, 'model_path': self.stl(boxes, up),
                                'resolution': self.RES, 'slope_min': slope_min, 'step_down': 1.0, **kw})
        moves, out = strategies.compute(Document(), model.CamSetup(tools=[tool]), op).moves, {}
        for p, m in zip(moves, moves[1:]):
            if m.kind == 'feed' and abs(m.z - p.z) < 1e-9 and (m.x, m.y) != (p.x, p.y):
                out.setdefault(round(m.z, 6), []).append(((p.x, p.y), (m.x, m.y)))
        return {z: shapely.union_all(shapely.linestrings(v)) for z, v in out.items()}

    def test_every_wall_at_every_pass(self):
        for x, y, slope_min in ((0.0, 0.0, 40), (0.0, 0.0, 0), (612.7, 204.3, 40)):
            boxes = self.part(x, y)
            got = self.passes(boxes, slope_min)
            self.assertEqual(sorted(got), [-5.0, -4.0, -3.0, -2.0, -1.0])
            for z, path in got.items():
                solid = shapely.union_all([shapely.box(*b[:4]) for b in boxes if b[4] > z + 1e-6])
                around = solid.buffer(self.RADIUS, quad_segs=32).boundary
                near = around.intersection(path.buffer(3 * self.RES)).length
                self.assertGreater(near / around.length, 0.98, (x, slope_min, z))       # tout le tour est suivi…
                self.assertLess(path.difference(around.buffer(3 * self.RES)).length, 0.5, (x, slope_min, z))
                self.assertGreater(path.distance(solid), self.RADIUS - self.RES, (x, slope_min, z))    # … sans y mordre

    def test_foot_of_a_chosen_pocket(self):
        """Poche fermée choisie par son contour, au dixième : la passe du fond en fait le tour, que la pièce ait son
        dessus à Z 0 ou soit posée sur Z 0 (les cotes lues sont alors à quelques millionièmes près)."""
        for up, floor in ((0.0, -0.9), (0.0, -1.8), (40.0, -1.8), (150.0, -2.1)):
            boxes = [(0, 0, 60, 50, floor), (0, 0, 15, 50, 0.0), (45, 0, 60, 50, 0.0), (0, 0, 60, 14, 0.0),
                     (0, 36, 60, 50, 0.0)]
            loop = [[15, 14], [45, 14], [45, 36], [15, 36]]
            got = self.passes(boxes, up=up, step_down=0.3, depth=-floor, contours3d=[loop])
            self.assertIn(floor, got, up)
            around = shapely.box(15, 14, 45, 36).buffer(-self.RADIUS).boundary
            near = around.intersection(got[floor].buffer(3 * self.RES)).length
            self.assertGreater(near / around.length, 0.98, (up, floor))
            self.assertLess(got[floor].difference(around.buffer(3 * self.RES)).length, 0.5, (up, floor))

    def test_rough_empties_every_flat(self):
        """Ébauche : le fond plat est vidé à son propre palier, même si sa cote ne tombe pas sur un micron rond, si la
        pièce est posée sur Z 0 ou si une passe tombe juste sous ce palier ; il gardait sinon toute la passe."""
        for up, floor, step in ((0.0, -3.0, 5.0), (0.0, -2.9996, 5.0), (80.0, -3.7, 5.0), (0.0, -3.045, 1.0)):
            boxes = [(*b[:4], floor if b[4] == -3.0 else b[4]) for b in self.part(0.0, 0.0)]
            got = self.passes(boxes, up=up, kind='ebauche3d', step_down=step)
            low = shapely.union_all([p for z, p in got.items() if floor <= z < floor + self.RES])
            self.assertLess(low.distance(shapely.Point(29, 25)), self.RADIUS, (up, floor))
            solid = shapely.union_all([shapely.box(*b[:4]) for b in boxes if b[4] > floor + self.RES])
            self.assertGreater(low.distance(solid), self.RADIUS - 1e-6, (up, floor))


if __name__ == '__main__':
    unittest.main()
