"""Round rpair (demande du 29/11) : « la fao ne respecte pas le pair-impair binaire (creuse le dragon qui devrait
être en relief non ?) ». La région usinée suit la règle pair-impair sur l'ensemble des contours fermés de l'opération,
un contour tracé deux fois comptant une fois ; un contour qui se croise lui-même donne ses faces pair-impair, comme
l'affichage."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpair.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, Point, Polygon, box  # noqa: E402

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : un contour tracé deux fois s’annulait (XOR) et tout ce qu’il entoure changeait de parité'


def ring(cx, cy, r, n=240, start=0.0, reverse=False):
    """Le cercle en polyligne de n côtés, parti de l'angle `start` (le même bord qu'un cercle en 4 courbes, autrement
    tracé)."""
    pts = [(cx + r * math.cos(start + 2 * math.pi * k / n), cy + r * math.sin(start + 2 * math.pi * k / n))
           for k in range(n)]
    return geom.polyline(pts[::-1] if reverse else pts, closed=True)


# un médaillon : cadre F (creusé), disque C40 (bord en relief), C36 tracé deux fois (le fond creusé), motif carré MO
# en relief dans ce fond, trou H dans le motif (creusé)
F = geom.rect(0, 0, 100, 100)
C40 = geom.circle((50, 50), 40)
C36 = geom.circle((50, 50), 36)
C36_BIS = ring(50, 50, 36, start=1.0, reverse=True)
MO = geom.rect(35, 35, 30, 30)
H = geom.circle((50, 50), 5)
D40, D36, DH = (Point(50, 50).buffer(r, quad_segs=64) for r in (40, 36, 5))
MOTIF = box(35, 35, 65, 65)
CARVED = box(0, 0, 100, 100).difference(D40).union(D36.difference(MOTIF)).union(DH)
RELIEF = MOTIF.difference(DH)                                         # le motif reste en relief, son trou est creusé


def medallion():
    doc = Document()
    doc.plate = Plate(width=120.0, height=120.0)
    doc.layers = [Layer(name='A', items=[Shape(path=geom.Path([F])),
                                         Shape(path=geom.Path([C40, C36, C36_BIS, MO, H]))])]
    return doc


def compute(doc, kind, tool, **kw):
    setup = M.setup_of(doc)
    setup.tools.append(tool)
    op = M.Operation(kind=kind, tool_id=tool.id, depth=1.0, **kw)
    setup.operations.append(op)
    M.store(doc, setup)
    token = S._PREVIOUS.set([])
    try:
        return S.compute(doc, setup, op, (0.0, 0.0))
    finally:
        S._PREVIOUS.reset(token)


def cut_segments(tp, laser=False):
    out, prev = [], None
    for m in tp.moves:
        cur = (m.x, m.y, m.z)
        if prev is not None and m.kind != 'rapid' and (laser or (cur[2] < -1e-6 and prev[2] < -1e-6)):
            out.append(LineString([prev[:2], cur[:2]]) if math.dist(prev[:2], cur[:2]) > 1e-9 else Point(cur[:2]))
        prev = cur
    return out


class Region(unittest.TestCase):
    def test_doubled_contour_counts_once(self):
        reg = S.region([geom.Path([F]), geom.Path([C40, C36, C36_BIS, MO, H])], 0.01)
        self.assertLess(reg.symmetric_difference(CARVED).area, 0.5, BEFORE)
        self.assertFalse(reg.contains(Point(40, 40)), BEFORE)          # dans le motif : en relief
        self.assertTrue(reg.contains(Point(50, 50)))                   # son trou : creusé
        self.assertTrue(reg.contains(Point(50, 75)), BEFORE)           # le fond, entre C36 et le motif
        self.assertFalse(reg.contains(Point(50, 88)))                  # entre C40 et C36 : le bord en relief
        self.assertTrue(reg.contains(Point(5, 5)))                     # le cadre
        three = S.region([geom.Path([F]), geom.Path([C40, C36, C36_BIS, MO, H]),
                          geom.Path([ring(50, 50, 36, 720, 0.3)])], 0.01)
        self.assertLess(three.symmetric_difference(CARVED).area, 0.5)  # trois fois : toujours un seul bord

    def test_overlaps_and_double_in_another_object(self):
        a, b = geom.rect(0, 0, 20, 20), geom.rect(10, 0, 20, 20)
        b_bis = geom.polyline([(30, 20), (30, 0), (10, 0), (10, 20)], closed=True)   # le même, sens et départ autres
        reg = S.region([geom.Path([a]), geom.Path([b]), geom.Path([b_bis])], 0.01)
        want = box(0, 0, 20, 20).symmetric_difference(box(10, 0, 30, 20))   # chevauchement : pair-impair, vide
        self.assertLess(reg.symmetric_difference(want).area, 1e-6, BEFORE)
        inner = S.region([geom.Path([F]), geom.Path([MO]), geom.Path([geom.rect(40, 40, 20, 20)]),
                          geom.Path([geom.rect(45, 45, 10, 10)]), geom.Path([geom.rect(45, 45, 10, 10)])], 0.01)
        nest = box(0, 0, 100, 100).difference(MOTIF).union(box(40, 40, 60, 60).difference(box(45, 45, 55, 55)))
        self.assertLess(inner.symmetric_difference(nest).area, 1e-6, BEFORE)   # forme dans un trou dans une forme

    def test_close_but_distinct_contours_stay(self):
        reg = S.region([geom.Path([geom.circle((0, 0), 10), geom.circle((0, 0), 9.9)])], 0.01)
        self.assertAlmostEqual(reg.area, math.pi * (100 - 9.9 ** 2), delta=0.05)   # 0,1 mm d'écart : deux bords
        self.assertEqual(S.doubles([Polygon([(0, 0), (1, 0), (1, 1)])]), set())

    def test_self_crossing_contour_like_the_display(self):
        from vectordrive.ui.canvas import to_qpath
        bow = geom.polyline([(0, 0), (10, 10), (10, 0), (0, 10)], closed=True)          # nœud papillon
        star = geom.polyline([(30 + 10 * math.cos(math.radians(90 + 144 * k)),
                               10 * math.sin(math.radians(90 + 144 * k))) for k in range(5)], closed=True)
        path = geom.Path([bow, star])
        reg = S.region([path], 0.01)
        self.assertAlmostEqual(reg.area, 50 + 77.57, delta=0.1, msg='avant : buffer(0) perdait une boucle du nœud '
                               'papillon et remplissait le cœur de l’étoile')
        q = to_qpath(path)                                             # l'affichage rempli (pair-impair de Qt)
        for x in range(-1, 42):
            for y in range(-11, 12):
                px, py = x + 0.37, y + 0.29
                self.assertEqual(reg.contains(Point(px, py)), q.contains(QPointF(px, py)), (px, py))


class Strategies(unittest.TestCase):
    """Chaque stratégie qui vide ou suit une région laisse le motif en relief et creuse le fond autour."""

    def check(self, tp, laser=False, inner=1.5):
        segs = cut_segments(tp, laser)
        self.assertTrue(segs, tp.warnings)
        relief = RELIEF.buffer(-0.05)
        bad = [s for s in segs if s.intersects(relief)]
        self.assertFalse(bad, BEFORE + f' — {len(bad)} passe(s) dans le motif, vers {bad[0].coords[0] if bad else ""}')
        self.assertTrue(any(s.intersects(D36.difference(MOTIF).buffer(-inner)) for s in segs), 'le fond est usiné')

    def test_pocket(self):
        self.check(compute(medallion(), 'poche', M.CamTool(name='f', kind='fraise', diameter=2.0)))

    def test_sweep(self):
        self.check(compute(medallion(), 'poche', M.CamTool(name='f', kind='fraise', diameter=2.0),
                           pocket_mode='balayage'))

    def test_inside_contour(self):
        self.check(compute(medallion(), 'contour', M.CamTool(name='f', kind='fraise', diameter=2.0),
                           side='interieur'), inner=0.5)

    def test_vcarve(self):
        self.check(compute(medallion(), 'vcarve', M.CamTool(name='c', kind='conique', diameter=8.0, tip=0.2,
                                                             angle=30.0)))

    def test_laser_fill(self):
        self.check(compute(medallion(), 'laser_gravure', M.CamTool(name='l', kind='laser', diameter=0.1)),
                   laser=True)

    def test_finish_te(self):
        tp = compute(medallion(), 'vcarve', M.CamTool(name='c', kind='conique', diameter=8.0, tip=0.2, angle=30.0),
                     vcarve_edges_only=True)                           # la Finition relevée dans TE13 (`finish_te`)
        self.check(tp, inner=0.3)

    def test_gamme_cone_step(self):
        tp = compute(medallion(), 'vcarve', M.CamTool(name='c', kind='conique', diameter=8.0, tip=0.2, angle=30.0),
                     gamme_rule=885)                                   # un cône de la gamme (`gamme.cone_step`)
        self.check(tp, inner=0.3)


class Warning(unittest.TestCase):
    """Le parcours dit combien de contours en double ont été comptés une fois (l'écran rempli les montre annulés)."""

    def doubles_notes(self, tp):
        return [w for w in tp.warnings if 'en double' in w]

    def test_warning_once_with_count(self):
        fraise = M.CamTool(name='f', kind='fraise', diameter=2.0)
        tp = compute(medallion(), 'poche', fraise)
        self.assertEqual(self.doubles_notes(tp), [S.DOUBLES_NOTE.format(1)], 'avant : rien n’était dit')
        self.assertIn('Superposés', S.DOUBLES_NOTE)
        clean = Document()
        clean.layers = [Layer(name='A', items=[Shape(path=geom.Path([F, C40, C36, MO, H]))])]
        self.assertEqual(self.doubles_notes(compute(clean, 'poche', M.CamTool(name='f', kind='fraise',
                                                                              diameter=2.0))), [])
        self.assertIsNone(S._DOUBLES.get())                            # hors calcul : rien de retenu
        S.region([geom.Path([C36, C36_BIS])], 0.01)                    # une région hors calcul : sans effet

    def test_region_made_twice_counts_once(self):
        cone = M.CamTool(name='c', kind='conique', diameter=8.0, tip=0.2, angle=30.0)
        tp = compute(medallion(), 'vcarve', cone, stock=0.2, vcarve_finish=True)   # gravure puis sa finition
        self.assertEqual(self.doubles_notes(tp), [S.DOUBLES_NOTE.format(1)], 'le plus grand nombre, pas la somme')
        doc = medallion()
        setup = M.setup_of(doc)
        setup.tools.append(cone)
        op = M.Operation(kind='vcarve', tool_id=cone.id, depth=1.0, link_previous=True)
        setup.operations.append(op)
        M.store(doc, setup)
        linked = S.compute_linked(doc, setup, op, [], (0.0, 0.0))     # lié au parcours précédent
        self.assertEqual(self.doubles_notes(linked), [S.DOUBLES_NOTE.format(1)])


class Cost(unittest.TestCase):
    def test_many_concentric_rings(self):
        import time
        rings = [Point(0, 0).buffer(1 + 0.02 * k, quad_segs=16) for k in range(2000)]   # guilloché : tout s'emboîte
        rings.insert(700, Point(0, 0).buffer(1 + 0.02 * 700, quad_segs=16).reverse())
        t = time.perf_counter()
        got = S.doubles(rings, 0.01)
        self.assertEqual(got, {701})                                   # le second tracé, seul écarté
        self.assertLess(time.perf_counter() - t, 5.0)

    def test_micro_loop_dropped(self):
        poly = Polygon([(0, 0), (10, 10), (10, 9.99), (9.98, 10)])     # une boucle de 3e-5 mm² à un bout
        faces = S.even_odd_faces(poly, 0.01)
        self.assertEqual(faces.geom_type, 'Polygon')                   # la micro-boucle écartée
        self.assertAlmostEqual(faces.area, 0.0999, delta=0.002)       # la grande boucle seule


if __name__ == '__main__':
    unittest.main()
