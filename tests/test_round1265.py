"""Round rgrav4 : relecture du round 1264 (fond repris de la finition au cône liée ; formes fabriquées, sans fichier du
client). Le fond repris en paliers sûrs (3 mm sous un fond à 0,5 : plus d'une seule passe), l'avertissement de
profondeur en une passe avec des paliers réglés trop grands ; une poche autour d'une lettre (îlot) : le fond repris
autour, rien sur la lettre ; l'avertissement de profondeur automatique nulle nomme la Finition."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgrav4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, Point, box  # noqa: E402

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


def run(contours, depth, fine, simulate=True, **kw):
    """Poche d'avant à 0,5 (fraise Ø 2) sur toutes les formes, puis la finition au cône `fine` liée, bords seuls."""
    d, ids = doc_of(*contours)
    s = M.CamSetup()
    mill = M.CamTool(name='F2', diameter=2.0, number=1)
    s.tools = [mill, fine]
    s.operations = [
        M.Operation(name='Poche', kind='poche', tool_id=mill.id, items=list(ids), depth=0.5, step_down=0.5),
        M.Operation(name='Finition', kind='vcarve', tool_id=fine.id, items=list(ids), depth=depth, step_down=depth,
                    vcarve_edges_only=True, link_previous=True, resolution=0.1, **kw)]
    M.store(d, s)
    tps = S.compute_all(d, s)
    assert tps[0].moves and tps[1].moves, [tp.warnings for tp in tps]
    return tps, (SIM.simulate([tp for tp in tps if tp.moves], s, res=RES, margin=1.0) if simulate else None)


def cone1():
    return M.CamTool(name='V1', kind='conique', diameter=1.0, tip=0.2, angle=30.0, cut_length=15.0, number=7,
                     step_down=0.2)


class Paliers(unittest.TestCase):
    def test_trois_mm_en_paliers(self):
        # 3 mm sous un fond à 0,5 (pointe 0,2, passe de l'outil 0,2) : paliers d'au plus 0,6 mm (avant : une passe)
        tps, sim = run([geom.rect(0, 0, 14, 14)], 3.0, cone1(), gravure_rule=0)
        inner = box(1.2, 1.2, 12.8, 12.8)                                 # loin des contours de la Finition
        zs = sorted({round(m.z, 4) for m in tps[1].moves
                     if m.kind != 'rapid' and m.z < -0.51 and inner.contains(Point(m.x, m.y))})
        self.assertGreaterEqual(len(zs), 5, zs)
        self.assertAlmostEqual(zs[0], -3.0, places=4)
        steps = [b - a for a, b in zip(zs, zs[1:] + [-0.5])]
        self.assertLessEqual(max(steps), 0.6 + 1e-6, zs)
        self.assertFalse(any(w.startswith('fond repris') for w in tps[1].warnings), tps[1].warnings)
        floor = [height(sim, 4 + 0.1 * i, 4 + 0.1 * j) for i in range(61) for j in range(61)]
        self.assertLess(sorted(floor)[len(floor) // 2], -2.9)

    def test_paliers_regles_trop_grands_dits(self):
        tps, _sim = run([geom.rect(0, 0, 14, 14)], 3.0, cone1(), simulate=False, gravure_rule=0, vcarve_step=1.5)
        self.assertTrue(any(w.startswith('fond repris : ') and 'en une passe' in w for w in tps[1].warnings),
                        tps[1].warnings)


class Ilot(unittest.TestCase):
    def test_poche_autour_d_une_lettre(self):
        # cadre 20 × 12, « lettre » 4 × 4 au milieu : la poche à 0,5 tout autour, le fond repris à 1 mm autour d'elle
        fine = M.CamTool(name='Con 30° 0.2', kind='conique', diameter=0.2, tip=0.2, angle=30.0, cut_length=15.0,
                         number=124, geometry={'D2': 6.0})
        tps, sim = run([geom.rect(0, 0, 20, 12), geom.rect(8, 4, 4, 4)], 1.0, fine)
        for x, y in ((4, 6), (16, 6), (10, 2), (10, 10)):
            self.assertLess(height(sim, x, y), -0.95, (x, y))
        for x, y in ((10, 6), (8.05, 6), (11.95, 6), (10, 4.05)):         # la lettre intacte
            self.assertGreater(height(sim, x, y), -0.01, (x, y))
        letter = box(8, 4, 12, 8).buffer(0.1 + TAN - 0.01)   # le rayon du cône à 1 mm (0,368), à la tolérance près
        moves = tps[1].moves
        for a, b in zip(moves, moves[1:]):
            if b.kind != 'rapid' and min(a.z, b.z) < -0.01:
                seg = LineString([(a.x, a.y), (b.x, b.y)]) if (a.x, a.y) != (b.x, b.y) else Point(a.x, a.y)
                self.assertFalse(letter.intersects(seg), (a, b))


class AvisNomme(unittest.TestCase):
    def test_finition_nommee(self):
        out = {}
        for kw in ({}, {'vcarve_edges_only': True}):
            d, ids = doc_of(geom.rect(0, 0, 10, 6))
            s = M.CamSetup()
            t = M.CamTool(name='C', kind='conique', diameter=0.2, tip=0.2, angle=30.0, cut_length=15.0)
            s.tools = [t]
            op = M.Operation(kind='vcarve', tool_id=t.id, items=ids, depth=0.0, **kw)
            s.operations = [op]
            M.store(d, s)
            out[bool(kw)] = [w for w in S.compute(d, s, op).warnings if 'profondeur automatique nulle' in w]
        self.assertTrue(out[False] and out[False][0].startswith('gravure 2,5D : '), out)
        self.assertTrue(out[True] and out[True][0].startswith('finition : '), out)    # avant : « gravure 2,5D : »


if __name__ == '__main__':
    unittest.main()
