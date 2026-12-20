"""Round rmors : le porte-outil (simulation) et les mors (prise proposée) contrôlés sur tout le trait, plus seulement
à son bout (20/12) ; l'encombrement d'un arc compte son ventre. Aucun avis sans contact : comparé à un échantillonnage
fin."""
import math
import os
import random
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmors.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import preflight as PF  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.core import workspace as WS  # noqa: E402
from vectordrive.core.document import Document, Plate  # noqa: E402

Mv = M.Move


def cleared(x0, x1, y0, y1, z):
    """Le rectangle vidé jusqu'à `z` par une fraise de 10 mm, sans porte-outil connu."""
    mv = [Mv('rapid', x0, y0, 5), Mv('plunge', x0, y0, z)]
    for k in range(int((y1 - y0) / 4) + 1):
        a, b = (x0, x1) if k % 2 == 0 else (x1, x0)
        mv += [Mv('feed', a, y0 + 4 * k, z), Mv('feed', b, y0 + 4 * k, z)]
    return [*mv, Mv('rapid', mv[-1].x, mv[-1].y, 5)]


def run(moves, before=(), so=3.0, rh=4.0, dia=2.0, kind='fraise', res=0.1, **kw):
    """Les contacts du porte-outil (rayon `rh`, dépassement `so`) de `moves`, après les parcours `before`."""
    big = M.CamTool(name='gros', kind='fraise', diameter=10.0)
    t = M.CamTool(name='fin', kind=kind, diameter=dia, stickout=so, holder_diameter=2 * rh, **kw)
    tps = [M.Toolpath(op_id='a', tool_id=big.id, moves=m) for m in before]
    tps.append(M.Toolpath(op_id='b', tool_id=t.id, moves=moves))
    return SIM.simulate(tps, M.CamSetup(tools=[big, t]), res=res)


class PorteOutil(unittest.TestCase):
    """Deux poches vidées de part et d'autre d'un îlot de 20 mm (X 10 à 30, les bords de coupe compris)."""

    def pockets(self, z=-6.0):
        return [cleared(-10, 5, -8, 8, z), cleared(35, 50, -8, 8, z)]

    def test_un_long_trait_qui_traverse(self):
        """Libre aux deux bouts, dans la matière au milieu."""
        sim = run([Mv('rapid', 0, 0, 5), Mv('plunge', 0, 0, -5), Mv('feed', 40, 0, -5), Mv('rapid', 40, 0, 5)],
                  self.pockets())
        self.assertEqual(len(sim.collisions), 1)
        e = sim.collisions[0]
        self.assertAlmostEqual(e['depth'], 2 - SIM.HOLDER_TOL, places=6)
        self.assertTrue(5 < e['x'] < 35, e)              # là où il touche, pas au bout
        self.assertTrue(any(w.startswith('collision : porte-outil') for w in sim.warnings))

    def test_un_rapide(self):
        sim = run([Mv('rapid', 0, 0, 5), Mv('rapid', 0, 0, -2.5), Mv('rapid', 40, 0, -2.5), Mv('rapid', 40, 0, 5)],
                  self.pockets(), so=1.0)
        self.assertEqual([round(e['depth'], 6) for e in sim.collisions], [1.5 - SIM.HOLDER_TOL])

    def test_une_pente(self):
        """De −4 à −6 : le plus profond est au bord de la sortie de l'îlot, pas au milieu."""
        sim = run([Mv('rapid', 0, 0, 5), Mv('plunge', 0, 0, -4), Mv('feed', 40, 0, -6), Mv('rapid', 40, 0, 5)],
                  self.pockets(-7))
        self.assertEqual(len(sim.collisions), 1)
        e = sim.collisions[0]
        self.assertAlmostEqual(e['depth'], -(e['z'] + 3) - SIM.HOLDER_TOL, places=6)
        self.assertGreater(e['x'], 28)
        self.assertAlmostEqual(e['z'], -4 - 2 * e['x'] / 40, places=6)

    def test_un_arc(self):
        """Un demi-tour au-dessus de la matière : seuls ses bouts sont dans la partie vidée."""
        mv = [Mv('rapid', -6, 0, 5), Mv('plunge', -6, 0, -5), Mv('arc_cw', 6, 0, -5, 0, 0), Mv('rapid', 6, 0, 5)]
        wide = [cleared(-12, 12, -16, 0, -6)]
        self.assertEqual(len(run(mv, wide, rh=3.0).collisions), 1)
        down = [*mv[:2], Mv('arc_ccw', 6, 0, -5, 0, 0), mv[3]]                 # par le bas : vidé
        self.assertEqual(run(down, wide, rh=3.0).collisions, [])

    def test_pas_d_avis_sans_contact(self):
        """Passage déjà vidé, parois à 0,3 mm du porte-outil ; ou porte-outil au-dessus de la matière."""
        line = [Mv('rapid', 0, 0, 5), Mv('plunge', 0, 0, -5), Mv('feed', 40, 0, -5), Mv('feed', 0, 0, -5.5),
                Mv('rapid', 0, 0, 5), Mv('rapid', 0, -12, 5), Mv('rapid', 0, 12, 5)]      # (la carte couvre les parois)
        lane = [[Mv('rapid', -5, 0, 5), Mv('plunge', -5, 0, -6), Mv('feed', 45, 0, -6), Mv('rapid', 45, 0, 5)]]
        self.assertEqual(run(line, lane, rh=4.7).collisions, [])
        self.assertEqual(len(run(line, lane, rh=5.3).collisions), 1)
        self.assertEqual(run(line, so=6.0).collisions, [])
        self.assertEqual(run([*line[:1], Mv('rapid', 40, 0, 5), Mv('rapid', 40, 0, 0.5), Mv('rapid', 0, 0, 0.5)],
                             so=0.2).collisions, [])

    def test_porte_outil_cache_par_l_outil(self):
        """Plus étroit que l'outil : il passe où l'outil a déjà coupé."""
        line = [Mv('rapid', 0, 0, 5), Mv('plunge', 0, 0, -5), Mv('feed', 40, 0, -5), Mv('rapid', 40, 0, 5)]
        self.assertEqual(run(line, rh=0.8).collisions, [])

    def test_comme_un_echantillonnage_fin(self):
        """Au hasard : un avis si, et seulement si, les mêmes traits recoupés tous les 0,05 mm en donnent un."""
        seen = [0, 0]
        for seed in range(40):
            rnd = random.Random(seed)
            mv, z = [Mv('rapid', 12, 8, 3)], 3.0
            for i in range(rnd.randint(3, 9)):
                x, y = rnd.uniform(0, 24), rnd.uniform(0, 16)
                if z > 0 or rnd.random() < 0.25:
                    if z <= 0:
                        mv.append(Mv('rapid', mv[-1].x, mv[-1].y, 3))
                    mv.append(Mv('rapid', x, y, 3))
                    z = -rnd.uniform(0.2, 1.5 + 0.6 * i)
                    mv.append(Mv('plunge', x, y, z))
                else:
                    z = z if rnd.random() < 0.6 else -rnd.uniform(0.2, 5)
                    mv.append(Mv('feed', x, y, z))
            mv += [Mv('rapid', mv[-1].x, mv[-1].y, 3), Mv('rapid', -12, -12, 3), Mv('rapid', 36, 28, 3)]
            fine = mv[:1]
            for a, b in zip(mv, mv[1:]):
                n = max(1, math.ceil(math.dist((a.x, a.y, a.z), (b.x, b.y, b.z)) / 0.05))
                fine += [Mv(b.kind, *(p + (q - p) * k / n for p, q in zip((a.x, a.y, a.z), (b.x, b.y, b.z))))
                         for k in range(1, n + 1)]
            kw = dict(so=rnd.uniform(1, 4), rh=rnd.choice((1.5, 3.0, 5.0)), res=0.2)
            got, want = run(mv, **kw).collisions, run(fine, **kw).collisions
            self.assertEqual(bool(got), bool(want), seed)
            seen[bool(got)] += 1
        self.assertGreater(min(seen), 5, seen)


class Mors(unittest.TestCase):
    """La coupe la plus basse près des mors : faces à Y ± 10, longues de 40 ; fraise de 2 mm, marge 0,5 : |Y| ≥ 8,5."""

    def low(self, *moves, rot=0.0, kind='etau', **params):
        t = M.CamTool(kind='fraise', diameter=2.0)
        el = WS.Element(kind, rot=rot, params=params or {'opening': 20.0, 'jaw_w': 40.0})
        return WS.deepest_near_jaws(el, [M.Toolpath(op_id='o', tool_id=t.id, moves=list(moves))], M.CamSetup(tools=[t]))

    def test_un_trait_qui_longe_le_mors(self):
        self.assertAlmostEqual(self.low(Mv('rapid', -60, 9, 5), Mv('plunge', -60, 9, -3), Mv('feed', 60, 9, -3)), -3)
        self.assertIsNone(self.low(Mv('rapid', -60, 8.4, 5), Mv('plunge', -60, 8.4, -3), Mv('feed', 60, 8.4, -3)))
        self.assertAlmostEqual(self.low(Mv('rapid', 9, -60, 5), Mv('plunge', 9, -60, -3), Mv('feed', 9, 60, -3),
                                        rot=90.0), -3)

    def test_en_pente_la_cote_exacte(self):
        """−1 → −5 sur 120 mm : le plus bas près des mors est à X 21,5, pas au bout."""
        got = self.low(Mv('rapid', -60, 9, 5), Mv('plunge', -60, 9, -1), Mv('feed', 60, 9, -5))
        self.assertAlmostEqual(got, -1 - 4 * 81.5 / 120, places=9)

    def test_un_rapide_ne_compte_pas(self):
        self.assertIsNone(self.low(Mv('rapid', -60, 9, -3), Mv('rapid', 60, 9, -3)))

    def test_un_arc(self):
        start = (Mv('rapid', -9, 0, 5), Mv('plunge', -9, 0, -2))
        self.assertAlmostEqual(self.low(*start, Mv('arc_cw', 9, 0, -2, 0, 0)), -2)
        got = self.low(*start, Mv('arc_cw', 9, 0, -4, 0, 0))                   # en hélice : à la sortie de la zone
        self.assertAlmostEqual(got, -2 - 2 * (math.pi - math.asin(8.5 / 9)) / math.pi, places=9)
        self.assertIsNone(self.low(Mv('rapid', -8, 0, 5), Mv('plunge', -8, 0, -2), Mv('arc_cw', 8, 0, -2, 0, 0)))

    def test_mandrin(self):
        start = (Mv('rapid', -5, 5, 5), Mv('plunge', -5, 5, -2))
        self.assertAlmostEqual(self.low(*start, Mv('arc_cw', 5, 5, -2, 0, 5), kind='mandrin', clamp=20.0), -2)
        self.assertIsNone(self.low(*start, Mv('arc_ccw', 5, 5, -2, 0, 5), kind='mandrin', clamp=20.0))
        self.assertIsNone(self.low(*start, Mv('feed', 5, 5, -2), kind='mandrin', clamp=20.0))


class Encombrement(unittest.TestCase):
    def test_le_ventre_d_un_arc(self):
        tp = M.Toolpath(op_id='o', tool_id='t', moves=[
            Mv('rapid', 0, 0, 5), Mv('plunge', 0, 0, -1), Mv('arc_cw', 20, 0, -1, 10, 0)])
        self.assertEqual(tp.bbox(), (0, 0, -1, 20, 0, 5), 'd’office inchangé : en-têtes des fichiers')
        for got, want in zip(tp.bbox(arcs=True), (0, 0, -1, 20, 10, 5)):
            self.assertAlmostEqual(got, want)
        tp.moves[-1] = Mv('arc_ccw', 10, 10, -1, 10, 0)                        # trois quarts de tour
        for got, want in zip(tp.bbox(arcs=True), (0, -10, -1, 20, 10, 5)):
            self.assertAlmostEqual(got, want)

    def test_un_arc_qui_sort_de_la_plaque(self):
        t = M.CamTool(kind='fraise', diameter=2.0)
        doc = Document(plate=Plate(x=0, y=0, width=100, height=20))
        for up, out in ((4.0, False), (15.0, True)):
            tp = M.Toolpath(op_id='o', name='P', tool_id=t.id, moves=[
                Mv('rapid', 40, up, 5), Mv('plunge', 40, up, -1), Mv('arc_cw', 60, up, -1, 50, up)])
            notes = [x for _lv, x in PF.inspect(doc, M.CamSetup(tools=[t]), [tp]).notes]
            self.assertEqual(any('sort de la plaque' in x for x in notes), out, notes)


if __name__ == '__main__':
    unittest.main()
