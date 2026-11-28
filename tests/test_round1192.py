"""Round rfanuc (demande du 28/11 : « Fanuc Gcode manque les angles et arcs; ») : électroérosion à fil, programme
Fanuc Robocut — arcs G02 / G03 (I J, G17) au lieu de segments, cercles en deux arcs au moins, courbes de Bézier
approchées par des arcs à la tolérance des arcs de la FAO, coins gardés, I J depuis la position écrite, arcs concaves
trop serrés pour le fil en droites ; angle de dépouille sous T (G51 / G52 T…), un angle resté avec l'inclinaison
« Aucune (fil droit) » bloque ; relecture (arcs, dépouille, contrôle du programme écrit)."""
import math
import os
import re
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfanuc.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.cam.post import robocut  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

ARC = re.compile(r'^(G0[23]) (?:.* )?X(-?[\d.]+) Y(-?[\d.]+)(?: U-?[\d.]+ V-?[\d.]+)? I(-?[\d.]+) J(-?[\d.]+)$')
MOVE = re.compile(r'^G0[0-3]\b.*X(-?[\d.]+) Y(-?[\d.]+)')


def drawing(*contours, thickness=10.0):
    """Un dessin : plaque 100 × 50 de `thickness`, un objet par contour (geom.Contour)."""
    d = Document()
    d.plate = Plate(width=100.0, height=50.0, thickness=thickness)
    for c in contours:
        d.layers[0].items.append(Shape(path=geom.Path([c])))
    return d


def run(doc, side='interieur', arc_fit=None, **params):
    op = model.Operation(name='Fil', kind='fil_edm', side=side, params=params)
    s = model.CamSetup(operations=[op])
    if arc_fit is not None:
        s.arc_fit = arc_fit
    return strategies.compute(doc, s, op), s


def arcs(text):
    """[(code, départ (x, y), arrivée, centre)] des arcs du programme (G90)."""
    out, pos = [], None
    for ln in text.splitlines():
        m = ARC.match(ln)
        if m:
            end = (float(m[2]), float(m[3]))
            out.append((m[1], pos, end, (pos[0] + float(m[4]), pos[1] + float(m[5]))))
        mv = MOVE.match(ln) or re.match(r'^G92 X(-?[\d.]+) Y(-?[\d.]+)', ln)
        if mv:
            pos = (float(mv[1]), float(mv[2]))
    return out


def lines(text, code):
    return [ln for ln in text.splitlines() if ln.startswith(code)]


def blob():
    """Un contour fermé de deux courbes de Bézier et d'une droite."""
    C = geom.Cubic
    return geom.Contour([C((20, 10), (40, 0), (60, 30), (80, 15)), C((80, 15), (90, 40), (40, 45), (20, 40)),
                         geom.Line((20, 40), (20, 10))], True)


class Arcs(unittest.TestCase):

    def test_circle_in_arcs_never_a_whole_turn(self):
        tp, s = run(drawing(geom.circle((50, 25), 5)))
        text = robocut.write([tp], s).text
        a = arcs(text)
        self.assertGreaterEqual(len(a), 2, text)                                  # au moins deux arcs
        self.assertEqual({c for c, *_r in a}, {'G03'}, text)                     # trou en sens trigo : G03
        for _c, p0, p1, c in a:
            self.assertGreater(math.dist(p0, p1), 0.01)                           # jamais un tour entier
            self.assertAlmostEqual(math.dist(c, (50, 25)), 0.0, delta=0.005)     # centre : celui du cercle
            self.assertAlmostEqual(math.dist(p1, c), 5.0, delta=0.005)
        self.assertLessEqual(len(lines(text, 'G01')), 4, text)                    # approche, sortie (et un bout)
        self.assertIn('G90 G17', text)                                           # plan XY dit
        tp, s = run(drawing(geom.circle((50, 25), 5)), sens='horaire')
        self.assertEqual({c for c, *_r in arcs(robocut.write([tp], s).text)}, {'G02'})

    def test_skim_pass_changes_its_register_on_a_line_and_upper_lower_stay_lines(self):
        tp, s = run(drawing(geom.circle((50, 25), 5)), passes=2)
        text = robocut.write([tp], s).text
        self.assertTrue(arcs(text))
        self.assertFalse(any(re.match(r'G0[23] G4[12]', ln) for ln in text.splitlines()), text)
        self.assertEqual(len([ln for ln in text.splitlines() if 'G41 D2' in ln]), 1, text)
        self.assertTrue(any(ln.startswith('G01 G41 D2') for ln in text.splitlines()), text)
        d = drawing(geom.circle((50, 25), 6), geom.circle((50, 25), 5))           # U V qui changent : droites
        bas, haut = d.layers[0].items
        tp, s = run(d, inclinaison='haut_bas', bas=bas.id, haut=haut.id, guides=30)
        text = robocut.write([tp], s).text
        self.assertFalse(lines(text, 'G02') + lines(text, 'G03'), text)
        self.assertNotIn('G17', text)

    def test_rounded_rectangle_arcs_and_exact_corners(self):
        tp, s = run(drawing(geom.rect(30, 10, 40, 30, 5)))                       # compensation par la commande
        text = robocut.write([tp], s).text
        for ln in ('G01 X65.000 Y10.000', 'G03 X70.000 Y15.000 I0.000 J5.000', 'G01 X70.000 Y35.000',
                   'G03 X65.000 Y40.000 I-5.000 J0.000', 'G01 X35.000 Y40.000', 'G03 X30.000 Y35.000 I0.000 J-5.000'):
            self.assertIn(ln, text.splitlines())
        tp, s = run(drawing(geom.rect(30, 10, 40, 30, 5)), side='exterieur', compensation='calcul')
        text = robocut.write([tp], s).text                                       # parcours décalé ici : R 5,145
        a = arcs(text)
        self.assertGreaterEqual(len(a), 4, text)
        for _c, _p0, p1, c in a:
            self.assertAlmostEqual(math.dist(p1, c), 5.145, delta=0.006)
        self.assertNotIn('G41', text)

    def test_sharp_corners_kept_among_arcs(self):
        c = geom.Contour([geom.Line((20, 10), (60, 10))] + geom.arc_conics((60, 25), 15, 15, -90, 180) +
                         [geom.Line((60, 40), (20, 40)), geom.Line((20, 40), (20, 10))], True)   # un « D »
        tp, s = run(drawing(c), side='exterieur')
        text = robocut.write([tp], s).text
        a = arcs(text)
        self.assertTrue(a, text)
        ends = [MOVE.match(ln) for ln in text.splitlines() if MOVE.match(ln)]
        ends = {(float(m[1]), float(m[2])) for m in ends}
        self.assertTrue({(20.0, 10.0), (20.0, 40.0), (60.0, 40.0)} <= ends, text)   # les coins, tels quels
        self.assertTrue(any(p0 == (60.0, 10.0) or p1 == (60.0, 10.0) for _c, p0, p1, _k in a), text)
        self.assertIn('G03 X60.000 Y40.000 I', '\n'.join(lines(text, 'G03')))     # la jonction droite-arc aussi

    def test_bezier_approached_by_arcs_within_the_tolerance(self):
        d = drawing(blob())
        tp, s = run(d, side='exterieur')
        text = robocut.write([tp], s).text
        n01, a = len(lines(text, 'G01')), arcs(text)
        self.assertGreater(len(a), 5, text)
        self.assertLess(n01 + len(a), len(tp.moves) / 3, text)                   # bien moins de mouvements
        from shapely.geometry import LineString, Point
        fine = LineString([q for pts, _cl in strategies.polylines([d.layers[0].items[0].path], 0.001) for q in pts])
        for _code, p0, p1, c in a:                                               # chaque arc près de la courbe
            r = math.dist(p1, c)
            a0, a1 = math.atan2(p0[1] - c[1], p0[0] - c[0]), math.atan2(p1[1] - c[1], p1[0] - c[0])
            sweep = (a1 - a0) % (2 * math.pi) if _code == 'G03' else -((a0 - a1) % (2 * math.pi))
            for k in range(1, 8):
                t = a0 + sweep * k / 8
                q = (c[0] + r * math.cos(t), c[1] + r * math.sin(t))
                self.assertLess(fine.distance(Point(q)), 0.025, (_code, p0, p1, c))
        tp2, s2 = run(d, side='exterieur', arc_fit=0.05)                          # tolérance réglable : moins
        text2 = robocut.write([tp2], s2).text
        self.assertLess(len(text2.splitlines()), len(text.splitlines()))
        tp3, s3 = run(d, side='exterieur', arc_fit=0.0)                           # 0 : des droites seules
        text3 = robocut.write([tp3], s3).text
        self.assertFalse(lines(text3, 'G02') + lines(text3, 'G03'))
        s.post_options = {'robocut': {'arcs': False}}                             # ou le réglage du post
        self.assertFalse(lines(robocut.write([tp], s).text, 'G03'))

    def test_arc_centres_from_the_written_position(self):
        tp, s = run(drawing(blob()), side='exterieur')
        text = robocut.write([tp], s).text
        a = arcs(text)
        self.assertTrue(a)
        for _c, p0, p1, c in a:                                                  # la commande compare ces rayons
            self.assertLess(abs(math.dist(p0, c) - math.dist(p1, c)), 0.0011, (p0, p1, c))
        s.post_options = {'robocut': {'decimales': 2}}                            # trop arrondi : pas d'arcs
        self.assertFalse(lines(robocut.write([tp], s).text, 'G03'))

    def test_concave_arc_tighter_than_the_wire_offset_stays_in_lines(self):
        tp, s = run(drawing(geom.rect(40, 15, 20, 20, 0.14)))                     # trou, coins R 0,14 < 0,145
        res = robocut.write([tp], s)
        self.assertTrue(res.text)
        self.assertFalse(lines(res.text, 'G03'), res.text)
        self.assertTrue(any('concave' in w and 'D1' in w for w in res.warnings), res.warnings)
        tp, s = run(drawing(geom.rect(40, 15, 20, 20, 0.14)), side='exterieur')   # convexes pour le fil : arcs
        res = robocut.write([tp], s)
        self.assertTrue(lines(res.text, 'G03'), res.text)
        self.assertFalse(any('concave' in w for w in res.warnings), res.warnings)

    def test_unchanged_u_v_not_written_on_arcs(self):
        d = drawing(geom.rect(5, 5, 10, 10), geom.rect(6, 6, 8, 8), geom.circle((70, 25), 5))
        bas, haut, rond = d.layers[0].items
        s = model.CamSetup(operations=[
            model.Operation(name='HB', kind='fil_edm', side='interieur',
                            params=dict(inclinaison='haut_bas', bas=bas.id, haut=haut.id, guides=30)),
            model.Operation(name='Rond', kind='fil_edm', side='interieur', items=[rond.id])])
        tps = [strategies.compute(d, s, op) for op in s.operations]
        text = robocut.write(tps, s).text
        self.assertTrue(any(' U3.000 V3.000' in ln for ln in text.splitlines()), text)   # 4 axes
        self.assertTrue(lines(text, 'G03'), text)
        self.assertFalse([ln for ln in lines(text, 'G03') + lines(text, 'G02') if ' U' in ln], text)

    def test_relative_program_arcs(self):
        tp, s = run(drawing(geom.circle((50, 25), 5)))
        s.post_options = {'robocut': {'absolu': False}}
        text = robocut.write([tp], s).text
        self.assertIn('G91 G17', text)
        first = next(ln for ln in text.splitlines() if ln.startswith('G03'))
        m = ARC.match(first)
        self.assertAlmostEqual(math.hypot(float(m[4]), float(m[5])), 5.0, delta=0.005)   # I J : vers le centre


class Taper(unittest.TestCase):

    def test_taper_angle_under_t(self):
        tp, s = run(drawing(geom.rect(40, 15, 20, 20)), inclinaison='constante', angle=-1.5)
        text = robocut.write([tp], s).text
        self.assertIn('G01 G41 D1 G52 T1.500 X40.000 Y15.000', text)
        self.assertNotIn(' A1.5', text)
        s.post_options = {'robocut': {'mot_angle': 'A'}}                          # une autre commande : réglable
        self.assertIn('G52 A1.500', robocut.write([tp], s).text)

    def test_angle_left_with_a_straight_wire_blocks(self):
        from vectordrive.cam import preflight
        tp, s = run(drawing(geom.circle((50, 25), 5)), angle=2.0)                 # inclinaison restée « Aucune »
        res = robocut.write([tp], s)
        self.assertEqual((res.text, res.files), ('', []))                         # ni fil droit ni dépouille
        self.assertTrue(any(w.startswith('BLOQUANT') and 'Aucune (fil droit)' in w for w in res.warnings),
                        res.warnings)
        self.assertTrue(any('Aucune (fil droit)' in w for w in preflight.safety(Document(), s, [], res.warnings)))
        tp, s = run(drawing(geom.circle((50, 25), 5)), inclinaison='constante', angle=2.0)
        text = robocut.write([tp], s).text
        self.assertIn('G51 T2.000', text)
        self.assertTrue(arcs(text))                                              # arcs coniques : la commande
        self.assertLess(text.index('G51 T2.000'), text.index('G03'))


class Reread(unittest.TestCase):

    def test_program_read_back_arcs_taper_and_check(self):
        from vectordrive.cam import ncread, postcheck
        tp, s = run(drawing(geom.circle((50, 25), 5)), inclinaison='constante', angle=1.5)
        res = robocut.write([tp], s, stem='fil')
        back = ncread.read(res.text, 'fil.nc')
        self.assertTrue(any(m.is_arc for m in back.moves))
        self.assertEqual(back.tool_changes, [])                                  # T : l'angle, pas un outil
        self.assertEqual([(side, a) for _i, side, a in back.tapers if side], [('gauche', 1.5)])
        self.assertTrue(any('dépouille 1.5° à gauche' in w for w in back.warnings), back.warnings)
        prev, length = None, 0.0                                                 # longueur relue : le cercle
        for m in back.moves:
            if prev is not None and m.kind != 'rapid':
                length += model.arc_length(prev, m) if m.is_arc else math.dist(prev, (m.x, m.y, m.z))
            prev = (m.x, m.y, m.z)
        self.assertAlmostEqual(length, 2 * math.pi * 5 + 2 * 3.0, delta=0.1)     # et l'approche, la sortie
        self.assertEqual(postcheck.verify(res.files, [tp], s), [])               # contrôlé, pas sauté
        s.post_options = {'robocut': {'mot_angle': 'A', 'absolu': False}}
        res = robocut.write([tp], s, stem='fil')
        self.assertEqual(postcheck.verify(res.files, [tp], s), [])
        self.assertTrue(postcheck.skip_reason([tp], s, ['G01 X1 A90.']))          # un vrai axe A : sauté
        tool = ncread.read_iso('G51 T2 M06\nG01 X1 Y1\n')                         # M06 : un outil, jamais une
        self.assertEqual((tool.tapers, [lab for _i, lab in tool.tool_changes]), ([], ['T2']))   # dépouille


if __name__ == '__main__':
    unittest.main()
