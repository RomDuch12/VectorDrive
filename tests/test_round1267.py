"""Round rgrav5 : relecture du round 1265 (fond repris de la finition au cône liée ; formes fabriquées, sans fichier du
client). Paliers choisis par le calcul : pas d'avertissement de profondeur en une passe (fond d'avant 0,5, profondeur
2,902, passe de l'outil 0,2) ; chaque plongée du fond repris ne descend que d'un palier sous ce qui est déjà vidé ;
une bande étroite qui s'élargit : pas de crête à l'élargissement."""
import copy
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgrav5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import Point, box  # noqa: E402

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
TAN = math.tan(math.radians(15))
RES = 0.02


def height(sim, x, y):
    ny, nx = sim.H.shape
    col = int(round((x - sim.x0) / sim.res))
    row = int(round((y - sim.y0) / sim.res))
    return float(sim.H[min(max(row, 0), ny - 1), min(max(col, 0), nx - 1)])


def run(contour, depth, fine, mill_d=2.0, **kw):
    """Poche d'avant à 0,5 (fraise de Ø `mill_d`), puis la finition au cône `fine` liée, bords seuls."""
    d = Document()
    d.plate = None
    sh = Shape(path=geom.Path([contour]))
    d.add(sh)
    s = M.CamSetup()
    mill = M.CamTool(name='F', diameter=mill_d, number=1)
    s.tools = [mill, fine]
    s.operations = [
        M.Operation(name='Poche', kind='poche', tool_id=mill.id, items=[sh.id], depth=0.5, step_down=0.5),
        M.Operation(name='Finition', kind='vcarve', tool_id=fine.id, items=[sh.id], depth=depth, step_down=depth,
                    vcarve_edges_only=True, link_previous=True, resolution=0.1, **kw)]
    M.store(d, s)
    tps = S.compute_all(d, s)
    assert tps[0].moves and tps[1].moves, [tp.warnings for tp in tps]
    return s, tps


def cone1():
    return M.CamTool(name='V1', kind='conique', diameter=1.0, tip=0.2, angle=30.0, cut_length=15.0, number=7,
                     step_down=0.2)


class Paliers(unittest.TestCase):
    def test_paliers_choisis_sans_avertissement(self):
        # 2,402 mm sous le fond d'avant en paliers de 3 × 0,2 : 4 de 0,6005 (avant : « 0.60 mm en une passe »)
        _s, tps = run(geom.rect(0, 0, 14, 14), 2.902, cone1(), gravure_rule=0)
        self.assertFalse([w for w in tps[1].warnings if 'en une passe' in w], tps[1].warnings)
        self.assertAlmostEqual(min(m.z for m in tps[1].moves), -2.902, places=6)

    def test_une_plongee_un_palier(self):
        # chaque plongée du fond repris (loin des contours de la Finition) entre d'au plus un palier (0,6) dans la
        # matière laissée à ce moment (fond d'avant, palier d'avant)
        s, tps = run(geom.rect(0, 0, 14, 14), 3.0, cone1(), gravure_rule=0)
        full = SIM.simulate(tps, s, res=0.05, margin=1.0)
        cur = copy.copy(full)
        cur.H = np.zeros_like(full.H)
        inner = box(1.2, 1.2, 12.8, 12.8)
        k0, done, seen = len(tps[0].moves), 0, 0
        moves = tps[1].moves
        for i, (a, b) in enumerate(zip(moves, moves[1:]), start=1):
            straight = b.z < a.z - 1e-9 and abs(a.x - b.x) <= 1e-9 and abs(a.y - b.y) <= 1e-9
            if not straight or not inner.contains(Point(b.x, b.y)):
                continue                                                  # pas une descente droite dans le fond
            cur = SIM.simulate_range(tps, s, cur, done, k0 + i)
            done = k0 + i
            top = height(cur, b.x, b.y)
            if b.z < top - 1e-6:
                seen += 1
                self.assertGreaterEqual(b.z, top - 0.6 - 0.02, (i, b, top))
        self.assertGreater(seen, 2)


class Elargissement(unittest.TestCase):
    def test_bande_qui_s_elargit(self):
        # bande de 1,6 mm (vidée à 0,5 par une fraise de Ø 1) qui s'ouvre sur un carré de 6 mm : le fond repris à
        # 1 mm le long de la bande et à l'élargissement, sans crête
        fine = M.CamTool(name='Con 30° 0.2', kind='conique', diameter=0.2, tip=0.2, angle=30.0, cut_length=15.0,
                         number=124, geometry={'D2': 6.0})
        pts = [(0, 0), (6, 0), (6, 2.2), (14, 2.2), (14, 3.8), (6, 3.8), (6, 6), (0, 6), (0, 0)]
        s, tps = run(geom.polyline(pts, closed=True), 1.0, fine, mill_d=1.0)
        sim = SIM.simulate(tps, s, res=RES, margin=1.0)
        for x in (3.0, 5.0, 5.8, 6.0, 6.2, 6.6, 8.0, 10.0, 12.0):
            self.assertLess(height(sim, x, 3.0), -0.95, x)


if __name__ == '__main__':
    unittest.main()
