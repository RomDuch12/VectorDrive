"""Round relief2 (demande du 01/12) : « améliorer l'option FAO "pas de passe entre derniere fraise et cadre extérieur
en appliquant pair impair (cad pas de passe entre 2 passages précédents qui ne sont pas séparès d'une parte du logo)
cela implique que l'option fait qu'on ne passe uniquement entre fraise précédente et logo; » — la case de gravure en
relief agit dans toutes les régions d'un cadre lues en pair-impair (l'intérieur d'un O, un îlot dans ce trou), et dans
une gamme la première fraise fait son passage, chaque outil suivant ne passe qu'entre le passage de l'outil d'avant et
les formes."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, MultiLineString, Point, box  # noqa: E402

from vectordrive.cam import gamme, model as M, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant (round 1205) : '
FRAME = (0, 0, 100, 60)
DEPTH = 0.5
TAN = math.tan(math.radians(30))                 # cône à 60°
D_FLAT = 0.1 + DEPTH * TAN                       # pointe de 0,2 : le rayon du cône au fond
RING = (FRAME, (30, 15, 40, 30), (35, 20, 30, 20))                       # un O : son intérieur, 30 × 20, à usiner
NESTED = (FRAME, (20, 10, 60, 40), (25, 15, 50, 30), (45, 25, 10, 10))   # un O, et dans son trou un carré (îlot à trou)
FAR = (FRAME, (10, 20, 10, 10), (80, 20, 10, 10))                         # deux formes éloignées
CLOSE = (FRAME, (35, 20, 10, 10), (46.5, 20, 10, 10))                     # deux formes à 1,5 mm l'une de l'autre


def scene(rects):
    d = Document()
    d.plate = None
    for x, y, w, h in rects:
        d.add(Shape(path=geom.Path([geom.rect(x, y, w, h)]), tool=1))
    return d


def logo_edges(rects):
    """Les bords des formes (tous les contours sauf le cadre)."""
    return MultiLineString([list(box(x, y, x + w, y + h).exterior.coords) for x, y, w, h in rects[1:]])


def cone(tip=0.2):
    return M.CamTool(name=f'V60-{tip:g}', kind='conique', angle=60.0, tip=tip, diameter=6.0)


def mill(d=2.0):
    return M.CamTool(name=f'F{d:g}', kind='fraise', diameter=d)


def run(kind, rects, **kw):
    d = scene(rects)
    setup = M.setup_of(d)
    if kind == 'vcarve':
        t = cone()
        op = dict(kind='vcarve', depth=DEPTH, tool_id=t.id, resolution=0.05)
    else:
        t = mill()
        op = dict(kind='poche', depth=DEPTH, tool_id=t.id, stepover_mm=1.0)
    setup.tools = [t]
    op.update(kw, finish_skip_frame=True)
    return S.compute(d, setup, M.Operation(**op))


def gamme_ops(tools, rects, band=True):
    d = scene(rects)
    setup = M.setup_of(d)
    setup.tools = list(tools)
    steps = [gamme.Step(t.id, 'contournage' if i else 'balayage') for i, t in enumerate(tools)]
    setup.operations = gamme.build(setup, steps, DEPTH, skip_frame=True, relief_band=band)
    return d, setup


def cuts(tp, at=None):
    """Les traits en avance, à plat (x, y) ; `at` : seulement ceux à cette cote."""
    out, prev = [], None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid' and (m.x, m.y) != prev[:2] and \
                (at is None or (abs(m.z - at) < 1e-6 and abs(prev[2] - at) < 1e-6)):
            out.append(LineString([prev[:2], (m.x, m.y)]))
        prev = (m.x, m.y, m.z)
    return out


def points(tp):
    return [Point(c) for s in cuts(tp) for c in s.coords]


def farthest(tp, rects) -> float:
    """La plus grande distance d'un point de coupe (centre de l'outil) aux formes."""
    edges = logo_edges(rects)
    return max(edges.distance(p) for p in points(tp))


def crossings(tp, a, b) -> list:
    """Les points où les traits coupent le segment a-b, en distance depuis a."""
    v = LineString([a, b])
    out = []
    for s in cuts(tp):
        x = s.intersection(v)
        out += [Point(a).distance(p) for p in getattr(x, 'geoms', [x]) if not p.is_empty and p.geom_type == 'Point']
    return out


class EvenOdd(unittest.TestCase):
    """Pair-impair : l'intérieur d'un O (et un îlot à trou dedans) seulement le long des formes."""

    def test_pocket_ring_inside_only_along_the_shapes(self):
        tp = run('poche', RING, relief_band=True)
        self.assertLess(farthest(tp, RING), 1.0 + 0.02, BEFORE + 'l’intérieur du O vidé en entier')
        inner = box(35, 20, 65, 40)
        xs = crossings(tp, (50, 20), (50, 40))                             # dans le trou, à mi-largeur
        self.assertTrue(any(abs(y - 1.0) < 0.02 for y in xs) and any(abs(y - 19.0) < 0.02 for y in xs))
        self.assertFalse(any(1.1 < y < 18.9 for y in xs))                  # rien entre les deux passages
        self.assertTrue(any(inner.contains(p) for p in points(tp)))        # le trou a bien son tour
        full = run('poche', RING)
        self.assertGreater(farthest(full, RING), 5.0)                      # sans la case : vidé
        tp = run('poche', RING + ((110, 0, 30, 30),), relief_band=True)    # une poche à part, hors du cadre : vidée
        alone = box(110, 0, 140, 30)
        self.assertTrue(any(alone.boundary.distance(p) > 10.0 and alone.contains(p) for p in points(tp)))
        self.assertFalse(crossings(tp, (50, 21.1), (50, 38.9)))

    def test_cone_ring_inside_only_along_the_shapes(self):
        tp = run('vcarve', RING, relief_band=True)
        self.assertLess(farthest(tp, RING), D_FLAT + 0.02, BEFORE + 'l’intérieur du O vidé en entier')
        inner = box(35, 20, 65, 40)
        self.assertTrue(any(inner.contains(p) for p in points(tp)))
        self.assertTrue(any('rien jusqu’au cadre' in w for w in tp.warnings))

    def test_cone_centre_line_ring(self):
        tp = run('vcarve', RING, relief_band=True, vcarve_mode='axe')
        self.assertLess(farthest(tp, RING), D_FLAT + 0.02, BEFORE + 'ligne médiane au milieu du trou')

    def test_nested_island_with_hole(self):
        tp = run('poche', NESTED, relief_band=True)
        self.assertLess(farthest(tp, NESTED), 1.0 + 0.02, BEFORE + 'l’îlot à trou vidé en entier')
        xs = crossings(tp, (25, 30), (45, 30))                             # de l’intérieur du O au carré
        self.assertTrue(any(abs(x - 1.0) < 0.02 for x in xs) and any(abs(x - 19.0) < 0.02 for x in xs))
        self.assertFalse(any(1.1 < x < 18.9 for x in xs))

    def test_cleared_by_counts_only_the_passage(self):
        d = scene(RING)
        op = M.Operation(kind='poche', depth=DEPTH, tool_id=mill(2.0).id, finish_skip_frame=True, relief_band=True)
        got = S.cleared_by(d, op, mill(2.0), 0.01)
        self.assertFalse(got.contains(Point(50, 30)), BEFORE + 'le milieu du trou compté vidé')
        self.assertTrue(got.contains(Point(36.5, 30)))
        self.assertFalse(got.contains(Point(50, 50)))                      # ni le fond jusqu’au cadre


class GammeBetween(unittest.TestCase):
    """Gamme : la première fraise fait son passage, la suivante seulement entre lui et les formes."""

    def test_first_mill_does_its_passage(self):
        d, setup = gamme_ops([mill(2.0), mill(0.5)], FAR)
        rough, rest = setup.operations
        self.assertEqual(rest.kind, 'reste')
        tp = S.compute(d, setup, rough)
        self.assertTrue(cuts(tp), BEFORE + 'la grosse fraise sautée')
        self.assertFalse(any('sauté' in w for w in tp.warnings))
        xs = crossings(tp, (0, 25), (30, 25))
        self.assertTrue(any(abs(x - 9.0) < 0.02 for x in xs) and any(abs(x - 21.0) < 0.02 for x in xs))
        self.assertLess(farthest(tp, FAR), 1.0 + 0.02)                    # rien au milieu, entre les deux bandes
        self.assertFalse(crossings(tp, (22, 25), (78, 25)))
        self.assertEqual(gamme.band_reach(setup, rest), 2.0)               # la bande : le passage de Ø 2

    def test_rest_nothing_between_far_shapes(self):
        d, setup = gamme_ops([mill(2.0), mill(0.5)], FAR)
        tp = S.compute(d, setup, setup.operations[1])
        self.assertFalse(cuts(tp), BEFORE + 'un tour de la petite fraise autour des formes')

    def test_rest_takes_the_corners_of_the_ring_inside_only(self):
        d, setup = gamme_ops([mill(2.0), mill(0.5)], RING)
        tp = S.compute(d, setup, setup.operations[1])
        pts = points(tp)
        for cx, cy in ((35, 20), (65, 20), (35, 40), (65, 40)):            # les angles du trou, que Ø 2 laisse
            self.assertTrue(any(Point(cx, cy).distance(p) < 1.0 for p in pts), (cx, cy))
        self.assertLess(max(min(Point(c).distance(p) for c in ((35, 20), (65, 20), (35, 40), (65, 40)))
                            for p in pts), 1.5, BEFORE + 'des passes loin des angles')
        self.assertFalse(crossings(tp, (50, 45), (50, 50)), BEFORE + 'un tour autour du O, dans le cadre')

    def test_rest_between_close_shapes(self):
        d, setup = gamme_ops([mill(2.0), mill(0.5)], CLOSE)
        rough, rest = setup.operations
        a = S.compute(d, setup, rough)
        self.assertFalse(crossings(a, (45.2, 25), (46.3, 25)))             # Ø 2 n’entre pas entre les deux
        b = S.compute(d, setup, rest)
        self.assertTrue(crossings(b, (45.0, 25), (46.5, 25)))              # Ø 0,5 y passe : entre ses formes
        self.assertLess(farthest(b, CLOSE), 1.0 + 0.02)
        self.assertFalse(crossings(b, (40, 30.1), (40, 35)), BEFORE + 'un tour au-dessus des formes')

    def test_cone_after_mill_stays_in_the_passage(self):
        d, setup = gamme_ops([mill(2.0), cone()], RING)
        rough, fin = setup.operations
        self.assertTrue(cuts(S.compute(d, setup, rough)), BEFORE + 'la grosse fraise sautée')
        tp = S.compute(d, setup, fin)
        self.assertTrue(cuts(tp))
        self.assertLess(farthest(tp, RING), 1.0 + DEPTH * TAN + 0.02)     # le centre de la fraise, au plus (relief4)


class Tips(unittest.TestCase):
    def test_gamme_dialog_tip(self):
        from vectordrive.ui.gamme_dialog import GammeDialog
        d = scene(RING)
        s = M.setup_of(d)
        f = mill(2.0)
        s.tools = [f]
        dlg = GammeDialog(None, s, [gamme.Step(f.id)], DEPTH)
        self.addCleanup(dlg.deleteLater)
        tip = dlg.w_band.toolTip()
        self.assertIn('outil d’avant', tip, BEFORE + 'la bande du dernier outil')
        self.assertNotIn('sauté', tip)

    def test_form_tips(self):
        from vectordrive.ui import cam_panel as CP
        for kind in ('reste', 'poche'):
            o = M.Operation(kind=kind, depth=0.3)
            d = CP.FieldsDialog(None, 'Opération', o)
            self.addCleanup(d.deleteLater)
            self.addCleanup(d.close)
            d.show()
            tip = d.widgets['relief_band'].toolTip()
            self.assertIn('pair-impair', tip, BEFORE + kind)
            self.assertNotIn('dernier outil', tip)


if __name__ == '__main__':
    unittest.main()
