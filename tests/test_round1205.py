"""Round rrelief2 : suite du round 1203 (demande du 29/11 : gravure en relief, « pas d'usinage entre le passage de la
dernière fraise et le cadre extérieur ») — le tri « le long d'une forme ou du cadre » le long des traits, les îlots à
trous, le cône de gamme sauté, le bord de la bande, ce qu'une poche limitée vide, les traits avec leur forme, la case
de la reprise et le nombre limité grisé seulement quand la case agit."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrelief2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, Point, box  # noqa: E402

from vectordrive.cam import gamme, model as M, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant (round 1203) : '
FRAME = (0, 0, 100, 60)
DEPTH = 0.5
TAN = math.tan(math.radians(30))                 # cône à 60°
D_FLAT = 0.1 + DEPTH * TAN                       # pointe de 0,2 : le rayon du cône au fond
TWO = (FRAME, (20, 0.6, 20, 20), (60, 0.6, 20, 20))                       # deux formes près du même côté du cadre
HOLED = (FRAME, (20, 10, 60, 40), (25, 15, 50, 30), (45, 25, 10, 10))   # un O, et dans lui un îlot à trou
ISLAND = (FRAME, (30, 15, 40, 30), (35, 20, 30, 20))                     # un O : son intérieur, un îlot


def scene(rects):
    d = Document()
    d.plate = None
    for x, y, w, h in rects:
        d.add(Shape(path=geom.Path([geom.rect(x, y, w, h)]), tool=1))
    return d


def cone(tip=0.2):
    return M.CamTool(name=f'V60-{tip:g}', kind='conique', angle=60.0, tip=tip, diameter=6.0)


def mill(d=2.0):
    return M.CamTool(name=f'F{d:g}', kind='fraise', diameter=d)


def run(kind='vcarve', rects=TWO, **kw):
    d = scene(rects)
    setup = M.setup_of(d)
    if kind == 'vcarve':
        t = cone()
        op = dict(kind='vcarve', depth=DEPTH, tool_id=t.id, resolution=0.05)
    else:
        t = mill()
        op = dict(kind='poche', depth=DEPTH, tool_id=t.id, stepover_mm=1.0)
    setup.tools = [t]
    op.update(kw)
    return S.compute(d, setup, M.Operation(**op))


def gamme_ops(tools, rects=TWO, band=True, finish3d=True):
    d = scene(rects)
    setup = M.setup_of(d)
    setup.tools = list(tools)
    steps = [gamme.Step(t.id, 'contournage' if i else 'balayage', finish3d=finish3d) for i, t in enumerate(tools)]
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


def length_in(tp, zone):
    return sum(s.intersection(zone).length for s in cuts(tp))


def crossings(tp, y: float, x0: float, x1: float, at=None) -> list:
    """Les x où les traits coupent la ligne y, entre x0 et x1 (`at` : seulement ceux à cette cote)."""
    v = LineString([(x0, y), (x1, y)])
    xs = []
    for s in cuts(tp, at):
        x = s.intersection(v)
        xs += [p.x for p in getattr(x, 'geoms', [x]) if not p.is_empty and p.geom_type == 'Point']
    return xs


def bottom_passage(test, tp):
    """Les deux formes de TWO gardent leur passage au fond, à D_FLAT d'elles : au-dessus et sur chaque côté."""
    for logo in (box(20, 0.6, 40, 20.6), box(60, 0.6, 80, 20.6)):
        top = [p for s in cuts(tp, -DEPTH) for p in map(Point, s.coords) if p.y > 20.7
               and logo.boundary.distance(p) < 1.0]
        test.assertTrue(top and all(abs(logo.boundary.distance(p) - D_FLAT) < 0.03 for p in top), logo.bounds)
        x0, x1 = logo.bounds[0], logo.bounds[2]
        for x in (x0 - D_FLAT, x1 + D_FLAT):                               # les côtés, à mi-hauteur, au fond
            test.assertTrue(any(abs(c - x) < 0.03 for c in crossings(tp, 10, x - 1, x + 1, -DEPTH)), (logo.bounds, x))


def straight_entries(tp, zone) -> list:
    """Les descentes droites dans la matière depuis le dessus (même x, y ; de z ≥ 0 sous la surface), dans `zone`."""
    out, prev = [], None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid' and abs(m.x - prev[0]) < 1e-9 and abs(m.y - prev[1]) < 1e-9 \
                and prev[2] > -1e-6 and m.z < -0.05 and zone.contains(Point(m.x, m.y)):
            out.append((m.x, m.y))
        prev = (m.x, m.y, m.z)
    return out


class AlongTheShapes(unittest.TestCase):
    """Bloquant 1 : deux formes près du même côté du cadre — l'outil ne longe pas le cadre entre elles."""

    def test_cone_does_not_follow_the_frame_between_two_shapes(self):
        band = run(finish_skip_frame=True, relief_band=True)
        gap = box(41, 0.05, 59, 0.55)                                      # entre les deux, le long du cadre
        self.assertLess(length_in(band, gap), 1e-6, BEFORE + 'le long du cadre entre les deux formes')
        bottom_passage(self, band)                                         # leurs passages gardés, au fond
        d, setup = gamme_ops([mill(2.0), cone()])                         # le cône de gamme : de même
        tp = S.compute(d, setup, setup.operations[1])
        self.assertLess(length_in(tp, gap), 1e-6)
        bottom_passage(self, tp)

    def test_gamme_contour_keeps_the_passage_of_shapes_near_the_frame(self):
        """Cône de gamme en contour 2D (sans finition 3D) : une forme fondue dans le contour extérieur du cadre garde
        son tour (avec la case ; sans elle, rien ne change : voir NOTES)."""
        d, setup = gamme_ops([mill(2.0), cone()], finish3d=False)
        fin = setup.operations[1]
        self.assertEqual(fin.vcarve_mode, 'contour')
        tp = S.compute(d, setup, fin)
        self.assertTrue(cuts(tp), BEFORE + 'rien : le tour des formes retiré avec le contour du cadre')
        bottom_passage(self, tp)
        self.assertLess(length_in(tp, box(41, 0.05, 59, 0.55)), 1e-6)
        d, setup = gamme_ops([mill(2.0), cone()], band=False, finish3d=False)
        self.assertFalse(cuts(S.compute(d, setup, setup.operations[1])))   # sans la case : comme avant

    def test_pocket_does_not_follow_the_frame_between_two_shapes(self):
        band = run('poche', finish_skip_frame=True, relief_band=True)
        gap = box(42, 0.05, 58, 1.5)
        self.assertLess(length_in(band, gap), 1e-6, BEFORE + 'le long du cadre entre les deux formes')
        self.assertTrue(any(abs(x - 41.0) < 0.02 for x in crossings(band, 10, 40.0, 45.0)))   # un tour, au rayon
        self.assertTrue(any(abs(x - 59.0) < 0.02 for x in crossings(band, 10, 55.0, 60.0)))
        a = run('poche', finish_skip_frame=True)
        self.assertGreater(length_in(a, gap), 10.0)                        # sans la case : vidée jusqu'au cadre


class HoledIsland(unittest.TestCase):
    """Bloquant 2 : un îlot à trou (l'intérieur d'un O, une lettre dedans) n'est pas un cadre."""

    def test_pocket_finish_does_the_island_outline(self):
        band = run('poche', rects=HOLED, finish_skip_frame=True, relief_band=True, finish=True, stock=0.2)
        xs = crossings(band, 20, 25.0, 30.0)                               # l'îlot : de x = 25 à la lettre
        self.assertTrue(any(abs(x - 26.2) < 0.02 for x in xs))             # l'ébauche, à r + surépaisseur
        self.assertTrue(any(abs(x - 26.0) < 0.02 for x in xs), BEFORE + 'pas de finition du tour de l’îlot')

    def test_gamme_rest_takes_the_island_corners(self):
        d, setup = gamme_ops([mill(2.0), mill(0.5)], rects=HOLED)
        rest = setup.operations[1]
        self.assertEqual(rest.kind, 'reste')
        tp = S.compute(d, setup, rest)
        corner = box(25, 15, 26.2, 16.2)                                   # un angle de l'îlot, que Ø 2 laisse
        self.assertGreater(length_in(tp, corner), 0.05, BEFORE + 'angles de l’îlot non repris')


class SkippedCone(unittest.TestCase):
    """Mineur 3 : un cône sauté n'a rien fait — le suivant ne compte pas sur lui dans les îlots."""

    def test_next_cone_does_the_islands(self):
        d3, s3 = gamme_ops([mill(3.0), cone(1.0), cone(0.2)], rects=ISLAND)
        mid, last = s3.operations[1], s3.operations[2]
        self.assertFalse(S.compute(d3, s3, mid).moves)                     # le cône du milieu : sauté
        d2, s2 = gamme_ops([mill(3.0), cone(0.2)], rects=ISLAND)            # le même, sans cône au milieu
        island = box(35.01, 20.01, 64.99, 39.99)
        want = length_in(S.compute(d2, s2, s2.operations[1]), island)
        got = length_in(S.compute(d3, s3, last), island)
        self.assertGreater(want, 1.0)
        self.assertAlmostEqual(got, want, delta=0.01 * want, msg=BEFORE + 'îlot laissé au cône sauté')
        self.assertTrue(gamme.skipped(s3, mid))
        self.assertFalse(gamme.skipped(s3, last))


class BandEdge(unittest.TestCase):
    """Mineur 4 : la bande d'un cône s'arrête où sa pointe va au fond — sa pente reste au bord, sans paroi droite."""

    def test_cone_passage_is_its_reach_at_the_bottom(self):
        d, setup = gamme_ops([mill(2.0), cone()])
        fin = setup.operations[1]
        self.assertAlmostEqual(gamme.passage(setup, fin), 0.1 + DEPTH * TAN + 0.1, 6, BEFORE + 'son rayon en surface')

    def test_mill_wider_than_the_tip_is_skipped(self):
        d, setup = gamme_ops([mill(0.3), cone()])
        tp = S.compute(d, setup, setup.operations[0])
        self.assertEqual(len(cuts(tp)), 0, BEFORE + 'une paroi droite sous la pente du cône')
        self.assertTrue(any('sauté' in w for w in tp.warnings))
        d, setup = gamme_ops([mill(0.2), cone()])
        tp = S.compute(d, setup, setup.operations[0])
        logos = box(20, 0.6, 40, 20.6).union(box(60, 0.6, 80, 20.6))
        reach = max(logos.boundary.distance(Point(c)) for s in cuts(tp) for c in s.coords if Point(c).y > 20.7)
        self.assertLess(reach + 0.1, gamme.passage(setup, setup.operations[1]) + 0.01)   # au fond : dans la pointe


class Cleared(unittest.TestCase):
    """Mineur 5 : ce qu'une poche limitée au passage vide (pour la reprise des restes d'après)."""

    def test_skipped_tool_clears_nothing(self):
        d, setup = gamme_ops([mill(3.0), cone()])
        rough = setup.operations[0]
        got = S.cleared_by(d, rough, setup.tool(rough.tool_id), 0.01, setup=setup)
        self.assertTrue(got is None or got.is_empty, BEFORE + 'la bande comptée vidée')

    def test_laps_and_unfinished_stock(self):
        d, setup = gamme_ops([mill(0.1), cone()])
        rough = setup.operations[0]
        got = S.cleared_by(d, rough, setup.tool(rough.tool_id), 0.01, setup=setup)
        self.assertTrue(got.contains(Point(30, 20.6 + 0.45)), BEFORE + 'un seul tour compté')   # le 2e tour
        self.assertFalse(got.contains(Point(30, 20.6 + 0.1)))              # la surépaisseur, pas finie
        op = M.Operation(kind='poche', depth=DEPTH, tool_id=mill(2.0).id, stock=0.5, finish_skip_frame=True,
                         relief_band=True)
        got = S.cleared_by(d, op, mill(2.0), 0.01)
        self.assertFalse(got.contains(Point(30, 20.6 + 0.3)))
        self.assertTrue(got.contains(Point(30, 20.6 + 2.0)))


class AlongWithItsShape(unittest.TestCase):
    """Mineur 6 : les traits qui longent une forme près du cadre — en rampe s'il le faut, avec leur forme."""

    def test_ramp_into_the_material(self):
        tp = run(finish_skip_frame=True, relief_band=True, ramp=True)
        ends = [box(x, 0.0, x + 1.95, 1.5) for x in (18, 58)] + [box(x, 0.0, x + 1.95, 1.5) for x in (40.05, 80.05)]
        sides = ends[0].union(ends[1]).union(ends[2]).union(ends[3])       # les bouts près du cadre
        self.assertFalse(straight_entries(tp, sides), BEFORE + 'plongée droite')
        flat = run(finish_skip_frame=True, relief_band=True)
        self.assertTrue(straight_entries(flat, sides))                     # sans rampe : plongée droite

    def test_done_with_its_shape(self):
        """Du centre vers le bord, le contour en dernier : les traits loin des formes (d > 0,28, le long d'elles près
        du cadre) avant le tour du bord, et une forme finie avant la suivante."""
        logos = (box(10, 0.6, 30, 20.6), box(70, 0.6, 90, 20.6))
        tp = run(rects=(FRAME,) + tuple(b.bounds[:2] + (20, 20) for b in logos), finish_skip_frame=True,
                 relief_band=True)
        segs = cuts(tp)
        dist = [min(lg.boundary.distance(s.centroid) for lg in logos) for s in segs]
        self.assertLess(dist[-1], 0.28, BEFORE + 'les traits le long des formes faits à la fin')
        side = [s.centroid.x < 50 for s, d in zip(segs, dist) if d > 0.28]
        self.assertTrue(side)
        self.assertLessEqual(sum(a != b for a, b in zip(side, side[1:])), 1, BEFORE + 'd’une forme à l’autre')


class Form(unittest.TestCase):
    """Mineur 8 : la case dans la reprise des restes ; le nombre limité grisé seulement quand elle agit."""

    def test_case_in_the_rest_form(self):
        from vectordrive.ui import cam_panel as CP
        self.assertIn('relief_band', CP.KIND_FIELDS['reste'], BEFORE + 'pas dans la reprise')
        o = M.Operation(kind='reste', depth=0.3)
        d = CP.FieldsDialog(None, 'Opération', o)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.close)
        d.show()
        self.assertTrue(d.widgets['relief_band'].isVisible())
        d.widgets['relief_band'].setChecked(True)
        d.apply()
        self.assertTrue(S.relief_band(o))                                  # « pas de passe sur le cadre » avec elle

    def rest_dialog(self, skip: bool):
        from vectordrive.ui import cam_panel as CP
        o = M.Operation(kind='reste', depth=0.3, finish_skip_frame=skip)
        d = CP.FieldsDialog(None, 'Opération', o)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.close)
        d.show()
        return o, d

    def test_rest_unticked_puts_back_the_hidden_field(self):
        o, d = self.rest_dialog(False)
        band = d.widgets['relief_band']
        self.assertNotIn('pas de passe sur le cadre', band.toolTip(), BEFORE + 'un champ caché dans l’infobulle')
        band.setChecked(True)
        band.setChecked(False)
        d.apply()
        self.assertFalse(o.finish_skip_frame, BEFORE + 'resté coché après l’aller-retour')
        self.assertFalse(o.relief_band)
        o, d = self.rest_dialog(True)                                      # coché avant elle : il le reste
        band = d.widgets['relief_band']
        band.setChecked(True)
        band.setChecked(False)
        d.apply()
        self.assertTrue(o.finish_skip_frame)

    def test_frame_looked_for_only_when_ticked(self):
        from unittest import mock
        from vectordrive.ui import cam_panel as CP
        calls = []
        real = CP.FieldsDialog._op_has_frame
        with mock.patch.object(CP.FieldsDialog, '_op_has_frame', lambda dlg: calls.append(1) or real(dlg)), \
                mock.patch.object(S, 'region', mock.Mock(wraps=S.region)) as region:
            d = self.dialog(TWO)
            self.assertEqual(calls, [], BEFORE + 'cherché à l’ouverture du formulaire')
            d.widgets['relief_band'].setChecked(True)
            d.widgets['relief_band'].setChecked(False)
            d.widgets['relief_band'].setChecked(True)
            self.assertEqual(len(calls), 1)                                # une fois, au premier cochage
            self.assertEqual(region.call_count, 1)
            doc = scene(TWO)
            o = M.Operation(kind='contour', depth=0.3, relief_band=True, finish_skip_frame=True)
            c = CP.FieldsDialog(None, 'Opération', o, doc=doc)
            self.addCleanup(c.deleteLater)
            self.addCleanup(c.close)
            self.assertEqual(region.call_count, 1)                         # pas pour un contour

    def dialog(self, rects):
        from vectordrive.ui import cam_panel as CP
        doc = scene(rects)
        o = M.Operation(kind='vcarve', depth=0.3, vcarve_max_steps=3)
        d = CP.FieldsDialog(None, 'Opération', o, doc=doc)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.close)
        d.show()
        return d

    def test_steps_greyed_only_when_the_case_acts(self):
        d = self.dialog(((40, 20, 20, 20),))                               # pas de cadre : sans effet
        band, skip, steps = d.widgets['relief_band'], d.widgets['finish_skip_frame'], d.widgets['vcarve_max_steps']
        band.setChecked(True)
        self.assertTrue(skip.isChecked())
        self.assertTrue(steps.isEnabled(), BEFORE + 'grisé sans cadre')
        self.assertIn('pas de cadre', band.toolTip())
        d = self.dialog(TWO)                                               # un cadre : elle l'emporte
        band, skip, steps = d.widgets['relief_band'], d.widgets['finish_skip_frame'], d.widgets['vcarve_max_steps']
        self.assertNotIn('pas de cadre', band.toolTip())
        band.setChecked(True)
        self.assertFalse(steps.isEnabled())
        skip.setChecked(False)
        self.assertTrue(steps.isEnabled())


if __name__ == '__main__':
    unittest.main()
