"""Round rgrav3 : relecture du round 1259 (fond repris de la finition au cône liée ; formes fabriquées, sans fichier du
client). Liaisons au fond seulement dans la zone vidée (deux fonds séparés par de la matière jamais touchée) ; pas de
gradin sous le mur d'une poche d'avant ; un surfaçage d'avant ne fait pas reprendre toute la région ; profondeur du
fond comme celle de la Finition ; profondeur automatique nulle dite."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgrav3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, box  # noqa: E402

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
TAN = math.tan(math.radians(15))
RES = 0.02


def doc_of(*contours):
    d = Document()
    d.plate = None
    ids = []
    for c in contours:
        sh = Shape(path=geom.Path([c]))
        d.add(sh)
        ids.append(sh.id)
    return d, ids


def height(sim, x, y):
    ny, nx = sim.H.shape
    col = int(round((x - sim.x0) / RES))
    row = int(round((y - sim.y0) / RES))
    return float(sim.H[min(max(row, 0), ny - 1), min(max(col, 0), nx - 1)])


def run(contours, before, finish_items, depth=1.0, **kw):
    """`before` : (nature, outil, rangs des formes, profondeur) de l'opération d'avant ; puis la finition au cône 0,2
    (D2 = 6) liée, bords seuls, sur les formes `finish_items`."""
    d, ids = doc_of(*contours)
    s = M.CamSetup()
    kind, tool, items, z = before
    fine = kw.pop('tool', None) or M.CamTool(name='Con 30° 0.2', kind='conique', diameter=0.2, tip=0.2, angle=30.0,
                                             cut_length=15.0, number=124, geometry={'D2': 6.0})
    s.tools = [tool, fine]
    s.operations = [
        M.Operation(name='Avant', kind=kind, tool_id=tool.id, items=[ids[i] for i in items], depth=z, step_down=z),
        M.Operation(name='Finition', kind='vcarve', tool_id=fine.id, items=[ids[i] for i in finish_items],
                    depth=depth, step_down=depth, vcarve_edges_only=True, link_previous=True, resolution=0.1, **kw)]
    M.store(d, s)
    tps = S.compute_all(d, s)
    assert tps[0].moves and tps[1].moves, [tp.warnings for tp in tps]
    return tps, SIM.simulate([tp for tp in tps if tp.moves], s, res=RES, margin=1.0)


def mill():
    return M.CamTool(name='F2', diameter=2.0, number=1)


class Liaisons(unittest.TestCase):
    def test_pas_de_rainure_entre_deux_fonds(self):
        # une même région (30 × 10) ; deux poches d'avant à 0,5, séparées par de la matière jamais touchée
        big, p1, p2 = geom.rect(0, 0, 30, 10), geom.rect(2, 2, 6, 6), geom.rect(22, 2, 6, 6)
        tps, sim = run([big, p1, p2], ('poche', mill(), [1, 2], 0.5), [0])
        self.assertLess(height(sim, 5, 5), -0.95)                         # les deux fonds repris
        self.assertLess(height(sim, 25, 5), -0.95)
        for x in (12, 15, 18):                                            # avant : rainure à 1 mm de P1 à P2
            self.assertGreater(height(sim, x, 5), -0.01, x)
        ok = box(2, 2, 8, 8).union(box(22, 2, 28, 8)).buffer(0.01).union(
            box(0, 0, 30, 10).exterior.buffer(0.1 + 1.0 * TAN + 0.05))     # fonds, contours de la Finition
        moves = tps[1].moves
        for a, b in zip(moves, moves[1:]):
            if b.kind != 'rapid' and a.z < -0.55 and b.z < -0.55:
                self.assertTrue(ok.covers(LineString([(a.x, a.y), (b.x, b.y)])), (a, b))


class Mur(unittest.TestCase):
    def test_pas_de_gradin_hors_de_la_poche(self):
        # la poche d'avant ne couvre qu'une partie de la région : rien sous son mur, dans la partie jamais touchée
        tps, sim = run([geom.rect(0, 0, 20, 10), geom.rect(2, 2, 6, 6)], ('poche', mill(), [1], 0.5), [0])
        self.assertLess(height(sim, 5, 5), -0.95)
        for x, y in ((8.06, 5), (8.2, 5), (8.4, 5), (5, 8.06), (5, 8.3)):  # avant : jusqu'à 0,4 mm au-delà
            self.assertGreater(height(sim, x, y), -0.01, (x, y))


class Surfacage(unittest.TestCase):
    def test_surfacage_pas_repris(self):
        big = M.CamTool(name='F6', diameter=6.0, number=2)
        _tps, sim = run([geom.rect(0, 0, 12, 8)], ('surfacage', big, [0], 0.2), [0])
        self.assertGreater(height(sim, 6, 4), -0.25)                      # avant : vidé à 1 mm à la pointe


class Profondeur(unittest.TestCase):
    def test_comme_la_finition(self):
        # corps 1 mm, profondeur 3 (le cône n'atteint pas la surface), ancienne règle : la Finition va à 3 mm, le
        # fond repris aussi (avant : borné à (0,5 − 0,1) / tan 15° = 1,49 mm)
        cone = M.CamTool(name='V1', kind='conique', diameter=1.0, tip=0.2, angle=30.0, cut_length=15.0, number=7)
        tps, sim = run([geom.rect(0, 0, 14, 14)], ('poche', mill(), [0], 0.5), [0], depth=3.0, tool=cone,
                       gravure_rule=0)
        self.assertAlmostEqual(min(m.z for m in tps[1].moves), -3.0, places=6)
        floor = [height(sim, 4 + 0.1 * i, 4 + 0.1 * j) for i in range(61) for j in range(61)]
        self.assertLess(sorted(floor)[len(floor) // 2], -2.9)            # médiane du milieu (avant : −1,49)

    def test_profondeur_automatique_nulle_dite(self):
        d, ids = doc_of(geom.rect(0, 0, 10, 6))
        s = M.CamSetup()
        t = M.CamTool(name='C', kind='conique', diameter=0.2, tip=0.2, angle=30.0, cut_length=15.0)
        s.tools = [t]
        op = M.Operation(kind='vcarve', tool_id=t.id, items=ids, depth=0.0, vcarve_edges_only=True)
        s.operations = [op]
        M.store(d, s)
        tp = S.compute(d, s, op)
        self.assertTrue(any('profondeur automatique nulle' in w for w in tp.warnings), tp.warnings)


if __name__ == '__main__':
    unittest.main()
