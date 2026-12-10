"""Round rlie3d2 (suite du signalement du 09/12 : « les calculs liés (gravure3D lié au précédent) sont beaucoup plus
long et toujours imprécis ») — même géométrie fabriquée que le round 1313 (un ® dessiné et des filets, trois cônes 30°
de pointe 0,6, 0,2 ↳ et 0,1 ↳) :
- l'axe médian d'une gravure 2,5D lit les arêtes de Voronoï dans le dual de la triangulation de Delaunay
  (`advanced._voronoi_edges`) : les mêmes arêtes que GEOS dans la région, bien plus vite ;
- une plongée du parcours entier est rejointe par le fond quand la liaison n'enlève rien (`_join(…, retract=False)`),
  sans remonter à l'approche : même matière, usinage plus court, aucun rapide sous l'approche (règle du round 987) ;
- sans le moteur natif, la fenêtre d'avancement le dit (`linkprev.SLOW_TEXT`)."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rlie3d2.ini'))

import numpy as np  # noqa: E402

#: les trois cônes de la gamme (pointe, profondeur), angle au sommet 30°
CONES = ((0.6, 1.5), (0.2, 1.5), (0.1, 0.5))
#: pas de la carte de contrôle (mm) et sa fenêtre (le ® et les filets)
MEASURE = 0.01
BOX = (-3.2, -3.4, 13.0, 4.8)


def registered(cx=0.0, cy=0.0):
    """Un ® fabriqué : deux cercles (l'anneau), un R dessiné avec son contre-poinçon (pair-impair)."""
    from shapely.geometry import LineString, box
    from shapely.ops import unary_union

    from vectordrive.core import geom
    stem = box(-1.3, -1.7, -0.6, 1.7)
    arc = [(0.2 + 0.7 * math.cos(math.radians(a)), 0.75 + 0.7 * math.sin(math.radians(a))) for a in range(90, -91, -10)]
    bowl = LineString([(-0.9, 1.45)] + arc + [(-0.9, 0.05)]).buffer(0.25, cap_style='flat', join_style='mitre')
    leg = LineString([(-0.1, 0.05), (0.9, -1.8)]).buffer(0.25, cap_style='flat', join_style='mitre')
    R = unary_union([stem, bowl, leg]).intersection(box(-2, -1.7, 2, 2)).simplify(1e-4)
    cs = [geom.circle((cx, cy), 3.0), geom.circle((cx, cy), 2.2)]
    for ring in [R.exterior] + list(R.interiors):
        cs.append(geom.polyline([(cx + x, cy + y) for x, y in list(ring.coords)[:-1]], closed=True))
    return cs


def fine_lines(x0=4.0, y0=-3.0, w=0.234):
    """Des filets de logo : traits de 0,234 mm, debout (bouts biais) et couchés bout à bout."""
    from vectordrive.core import geom
    out = []
    for i in range(6):
        x, sk = x0 + i * 1.6, 0.15 * (i % 3)
        out.append(geom.polyline([(x, y0), (x + w, y0 + sk), (x + w, y0 + 3.0 + sk), (x, y0 + 3.0 + 2 * sk)], True))
    for i in range(4):
        y = y0 + 4.5 + i * 0.9
        out.append(geom.polyline([(x0, y), (x0 + 3.5, y), (x0 + 3.6, y + w), (x0 + 0.1, y + w)], True))
        out.append(geom.polyline([(x0 + 5.2, y), (x0 + 8.7, y + 0.1), (x0 + 8.7, y + 0.1 + w), (x0 + 5.2, y + w)],
                                 True))
    return out


def drawing():
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape
    d = Document()
    d.plate = None
    sh = d.add(Shape(path=geom.Path(registered() + fine_lines()), tool=1))
    return d, sh


def setup_of(items):
    """Les trois gravures 2,5D (pas du fond : la moitié de la pointe, sans passes sur les flancs), la 2e et la 3e
    liées au parcours précédent."""
    from vectordrive.cam import model
    s = model.CamSetup()
    s.tools = [model.CamTool(name=f'Con 30 {tip}', kind='conique', diameter=6.0, tip=tip, angle=30.0, number=100 + k)
               for k, (tip, _d) in enumerate(CONES)]
    for k, (t, (_tip, depth)) in enumerate(zip(s.tools, CONES)):
        o = model.Operation(name=f'Gravure 3D {k + 1}', kind='vcarve', tool_id=t.id, depth=depth, items=list(items))
        o.stepover_mm = round(t.tip / 2, 3)
        o.vcarve_walls = False
        o.link_previous = k > 0
        s.operations.append(o)
    return s


def chain(doc, s):
    """Les trois parcours enchaînés (sans mémoire des parcours)."""
    from vectordrive.cam import strategies as S
    out = []
    for op in s.operations:
        out.append(S.compute_linked(doc, s, op, list(out)) if op.link_previous else S.compute(doc, s, op))
    return out


def region():
    """La forme à graver (pair-impair), en shapely."""
    from functools import reduce

    from shapely.geometry import Polygon
    doc, _sh = drawing()
    polys = []
    for it in doc.layers[0].items:
        for c in it.path.contours:
            polys.append(Polygon([p for sg in c.segments for p in sg.flatten(0.0005)]).buffer(0))
    return reduce(lambda u, v: u.symmetric_difference(v), polys)


def border(reg, step):
    """Les points du bord, comme `advanced._medial_axis` les prend."""
    import shapely
    pts = []
    for poly in getattr(reg, 'geoms', [reg]):
        for ring in [poly.exterior] + list(poly.interiors):
            pts.append(shapely.get_coordinates(shapely.segmentize(ring, step))[:-1])
    return np.unique(np.round(np.concatenate(pts), 9), axis=0)


def geos_edges(pts):
    """Les arêtes de Voronoï de GEOS (le calcul d'avant)."""
    import shapely
    edges = shapely.get_parts(shapely.voronoi_polygons(shapely.multipoints(pts), only_edges=True))
    edges = edges[shapely.get_num_points(edges) >= 2]
    return shapely.get_coordinates(shapely.get_point(edges, 0)), shapely.get_coordinates(shapely.get_point(edges, -1))


def inside(reg, a, b):
    """Les arêtes (bouts arrondis au millionième, sans sens) dont les deux bouts sont dans la région."""
    import shapely
    ok = shapely.contains_xy(reg, a[:, 0], a[:, 1]) & shapely.contains_xy(reg, b[:, 0], b[:, 1])
    out = set()
    for p, q in zip(np.round(a[ok], 6).tolist(), np.round(b[ok], 6).tolist()):
        p, q = tuple(p), tuple(q)
        if p != q:
            out.add((min(p, q), max(p, q)))
    return out


class Axis(unittest.TestCase):

    def shapes(self):
        from shapely.geometry import Point, box
        yield 'le ® et les filets', region()
        yield 'rectangle', box(0, 0, 30, 2)              # points alignés, quatre par quatre sur un cercle
        yield 'carré', box(0, 0, 10, 10)
        yield 'anneau', Point(0, 0).buffer(5, quad_segs=64).difference(Point(0, 0).buffer(4.4, quad_segs=64))

    def test_same_edges_as_geos_inside_the_region(self):
        from vectordrive.cam import advanced
        for name, reg in self.shapes():
            for step in (0.1, 0.05):
                pts = border(reg, step)
                want = inside(reg, *geos_edges(pts))
                got = inside(reg, *advanced._voronoi_edges(pts))
                self.assertTrue(want, name)
                self.assertEqual(got, want, f'{name}, pas {step} : {len(got ^ want)} arête(s) d’écart')

    def test_axis_no_longer_asks_geos_for_the_diagram(self):
        """L'axe d'un rectangle de 30 × 2 : sa ligne du milieu, sans le diagramme de GEOS (plus de la moitié du
        calcul d'une gravure 2,5D fine)."""
        import shapely
        from shapely.geometry import box
        from vectordrive.cam import advanced
        with mock.patch.object(shapely, 'voronoi_polygons', side_effect=AssertionError('diagramme de GEOS demandé')):
            chains = advanced._medial_axis(box(0, 0, 30, 2), 0.1)
        mid = [p for c in chains for p in c if 2.0 < p[0] < 28.0]
        self.assertGreater(len(mid), 100)
        self.assertTrue(all(abs(p[1] - 1.0) < 1e-6 for p in mid))

    def test_aligned_points_give_no_edge(self):
        from vectordrive.cam import advanced
        a, b = advanced._voronoi_edges(np.array([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.5, 0.0]]))
        self.assertEqual((len(a), len(b)), (0, 0))


def heights(paths, s):
    """La matière après les parcours, au pas `MEASURE` sur la fenêtre `BOX` (impression de la simulation, segments
    redécoupés tous les 4 µm de montée)."""
    from vectordrive.cam import simulate as SIM
    from vectordrive.cam.model import arc_points
    x0, y0, x1, y1 = BOX
    res = MEASURE
    H = np.zeros((int(math.ceil((y1 - y0) / res)) + 1, int(math.ceil((x1 - x0) / res)) + 1))
    for tp in paths:
        tool = SIM.sim_tool(s, tp, res)
        reach = SIM.cut_radius_of(tool, max(tool.body_diameter() / 2, res / 2), res)
        prev = None
        for m in tp.moves:
            here = (m.x, m.y, m.z)
            if prev is not None and m.kind != 'rapid' and min(prev[2], m.z) < 0:
                pts = [prev] + (list(arc_points(prev, m, res / 2)) if m.is_arc else [here])
                for a, b in zip(pts, pts[1:]):
                    n = max(1, int(math.ceil(abs(b[2] - a[2]) / 0.004)))
                    for j in range(n):
                        p = tuple(a[c] + (b[c] - a[c]) * j / n for c in range(3))
                        q = tuple(a[c] + (b[c] - a[c]) * (j + 1) / n for c in range(3))
                        SIM._stamp_segment(H, p, q, tool, reach(-min(p[2], q[2])), x0, y0, res)
            prev = here
    return H


def lifts(tp, clear):
    """Liaisons en avance à la hauteur d'approche ou plus haut (mouvements à plat non rapides, hors de la pièce) :
    leur nombre."""
    n, prev = 0, None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid' and m.z >= clear - 1e-9 and prev.z >= clear - 1e-9 \
                and math.hypot(m.x - prev.x, m.y - prev.y) > 1e-9:
            n += 1
        prev = m
    return n


class Bottom(unittest.TestCase):
    """Les trois cônes enchaînés, et le même calcul sans la liaison au point bas d'une plongée (comme avant)."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.cam import linkprev
        cls.doc, sh = drawing()
        cls.s = setup_of([sh.id])
        cls.paths = chain(cls.doc, cls.s)
        real = linkprev._join

        def before(*a, retract=True, **k):               # la liaison au point bas refusée : le calcul d'avant
            return real(*a, **k) if retract else False
        with mock.patch.object(linkprev, '_join', before):
            cls.old = chain(cls.doc, cls.s)

    def test_fewer_links_up_at_the_approach_and_a_shorter_run(self):
        """Avant : pour reprendre à une plongée du parcours entier, l'outil remontait en avance à son départ, à
        l'approche au-dessus de la pièce, la rejoignait à cette hauteur puis replongeait. Maintenant il la rejoint par
        le fond quand cette liaison n'enlève rien : moins de liaisons à l'approche, usinage estimé plus court."""
        from vectordrive.cam import timing
        clear = self.s.operations[1].clear_z
        up_new = sum(lifts(tp, clear) for tp in self.paths[1:])
        up_old = sum(lifts(tp, clear) for tp in self.old[1:])
        self.assertLess(up_new, up_old, f'{up_new} liaison(s) à l’approche contre {up_old}')
        t_new = sum(timing.path_seconds(tp, self.s) for tp in self.paths[1:])
        t_old = sum(timing.path_seconds(tp, self.s) for tp in self.old[1:])
        self.assertLess(t_new, t_old, f'{t_new:.1f} s contre {t_old:.1f} s')

    def test_same_material_and_no_rapid_below_the_approach(self):
        """La plongée rejointe par le fond enlève ce qu'elle enlevait (l'outil à son point bas) : la même matière
        qu'avec le calcul d'avant, à ce qu'une liaison au fond peut enlever près (`TOL_Z`) ; aucun rapide ne descend
        sous l'approche au-dessus de la pièce (règle du round 987, gardée)."""
        from vectordrive.cam import linkprev
        clear = self.s.operations[1].clear_z
        for tp in self.paths[1:]:
            self.assertGreaterEqual(min(m.z for m in tp.moves if m.kind == 'rapid'), clear - 1e-9)
        diff = heights(self.paths, self.s) - heights(self.old, self.s)
        self.assertLessEqual(float(np.abs(diff).max()), linkprev.TOL_Z + 1e-6,
                             f'écart de matière de {np.abs(diff).max():.4f} mm')
        key = [[(m.kind, m.x, m.y, m.z) for m in tp.moves] for tp in self.paths[1:]]
        self.assertNotEqual(key, [[(m.kind, m.x, m.y, m.z) for m in tp.moves] for tp in self.old[1:]],
                            'aucune plongée rejointe par le fond : rien de comparé')


class Join(unittest.TestCase):

    def cavity(self):
        """Une carte de 6 × 2 mm (X −1..5, Y −1..1) : une rainure de 1 mm de large creusée à 1 mm de X 0 à X 4."""
        from vectordrive.cam import model, simulate
        res = 0.02
        H = np.zeros((101, 301))
        mill = model.CamTool(kind='fraise', diameter=1.0)
        simulate._stamp_segment(H, (0.0, 0.0, -1.0), (4.0, 0.0, -1.0), mill, 0.5, -1.0, -1.0, res)
        cone = model.CamTool(kind='conique', diameter=6.0, tip=0.2, angle=30.0)
        return H, res, cone, simulate.cut_radius_of(cone, 3.0, res), model.Operation(safe_z=2.0, clear_z=0.5)

    def test_retract_is_unchanged_and_says_so(self):
        """Par le dégagement : faux, et les mêmes mouvements qu'avant — la descente en rapide s'arrête à l'approche
        au-dessus de la pièce (règle du round 987), même au-dessus d'une rainure déjà creusée."""
        from vectordrive.cam import linkprev
        H, res, cone, reach, op = self.cavity()
        moves = []
        self.assertIs(linkprev._join(moves, None, (2.0, 0.0, -1.0), op, cone, H, -1.0, -1.0, res, reach), False)
        self.assertEqual([(m.kind, m.z) for m in moves], [('rapid', 2.0), ('rapid', 0.5), ('plunge', -1.0)])

    def test_bottom_link_or_nothing(self):
        """`retract=False` : la liaison au fond (vrai) ou aucun mouvement (faux), pour rejoindre une plongée par son
        point bas."""
        from vectordrive.cam import linkprev
        H, res, cone, reach, op = self.cavity()
        moves = []
        ok = linkprev._join(moves, (0.5, 0.0, -1.0), (3.5, 0.0, -1.0), op, cone, H, -1.0, -1.0, res, reach,
                            retract=False)
        self.assertTrue(ok)
        self.assertEqual([m.kind for m in moves], ['feed'])
        moves = []
        ok = linkprev._join(moves, (0.5, 0.0, -1.0), (0.5, 0.9, -0.3), op, cone, H, -1.0, -1.0, res, reach,
                            retract=False)
        self.assertFalse(ok)                             # à travers le bord de la rainure : rien d'ajouté
        self.assertEqual(moves, [])


class Slow(unittest.TestCase):

    def test_progress_says_the_native_engine_is_missing(self):
        """Sans le moteur natif, le tri est une douzaine de fois plus long : la fenêtre d'avancement le dit."""
        from vectordrive.cam import stamp_native as NS, strategies as S
        from vectordrive.core import progress
        doc, sh = drawing()
        s = setup_of([sh.id])
        first = S.compute(doc, s, s.operations[0])
        texts = []

        class Task(progress.Task):
            def report(self, fraction, text=None):
                texts.append(text or '')
                super().report(fraction, text)

        def linked():
            token = progress.attach(Task('essai'))
            try:
                S.compute_linked(doc, s, s.operations[1], [first])
            finally:
                progress.detach(token)
        linked()
        if NS.NATIVE is not None:
            self.assertFalse(any('sans moteur natif' in t for t in texts))
        del texts[:]
        with mock.patch.object(NS, 'NATIVE', None):
            linked()
        self.assertTrue(any('sans moteur natif' in t for t in texts), sorted(set(texts))[:5])


if __name__ == '__main__':
    unittest.main()
