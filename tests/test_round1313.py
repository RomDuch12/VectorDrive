"""Round rlie3d (signalement du 09/12 : « les calculs liés (gravure3D lié au précédent) sont beaucoup plus long et
toujours imprécis ») — un ® fabriqué (anneau entre deux cercles, lettre R dessinée avec son contre-poinçon, règle
pair-impair) et des filets de logo (traits de 0,234 mm), trois gravures 2,5D enchaînées aux cônes 30° de pointe 0,6,
0,2 ↳ et 0,1 ↳ (`cam.linkprev`) :
- aucune liaison au fond ne passe hors de la forme à graver (la matière gardée n'est jamais touchée : carte « but ») ;
- le parcours lié, ajouté aux parcours d'avant, enlève ce que le parcours entier du même outil enlèverait (à `TOL_Z`
  et au pas de la mesure près : la carte suit la matière plus finement) ;
- une opération liée refaite en cascade ne refait pas son axe médian (`advanced._AXIS_MEMO`), même parcours ; le
  calcul lié reste borné par rapport au calcul sans lien."""
import math
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rlie3d.ini'))

import numpy as np  # noqa: E402

#: les trois cônes de la gamme (pointe, profondeur), angle au sommet 30°
CONES = ((0.6, 1.5), (0.2, 1.5), (0.1, 0.5))
#: débord toléré hors de la forme (mm) : l'arrondi des cercles et du calcul (un débord fautif valait de 0,1 à 1,3 mm)
OVER_TOL = 0.005
#: pas de la mesure des restes (mm)
MEASURE = 0.005
#: reste toléré (mm) : `TOL_Z` (un morceau qui enlève moins est retiré, voulu) plus le pas de la mesure sur le flanc
REST_TOL = 0.02


def registered(cx=0.0, cy=0.0):
    """Un ® fabriqué : deux cercles (Ø 6 et 4,4 : l'anneau), un R dessiné (fût de 0,7, panse et jambe de 0,5, le
    contre-poinçon dans la panse) — contours d'un seul objet, gravé en pair-impair."""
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
    """Des filets de logo : traits de 0,234 mm (trop fins pour la pointe de 0,6, gravés à 0,06 mm par celle de 0,2),
    debout à 1,6 mm d'écart (bouts biais) et couchés bout à bout. Là, avant : des liaisons à quelques millièmes de
    profondeur d'un bout de trait au suivant, à travers la matière gardée entre eux."""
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


#: la fenêtre de la mesure : le ® et les filets
BOX = (-3.2, -3.4, 13.0, 4.8)


def drawing():
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape
    d = Document()
    d.plate = None
    sh = d.add(Shape(path=geom.Path(registered() + fine_lines()), tool=1))
    return d, sh


def setup_of(items, linked=True, tools=None):
    """Les trois gravures 2,5D (pas du fond : la moitié de la pointe, sans passes sur les flancs, comme les options
    d'office), la 2e et la 3e liées au parcours précédent si `linked`."""
    from vectordrive.cam import model
    s = model.CamSetup()
    s.tools = tools if tools is not None else [
        model.CamTool(name=f'Con 30 {tip}', kind='conique', diameter=6.0, tip=tip, angle=30.0, number=100 + k)
        for k, (tip, _d) in enumerate(CONES)]
    for k, (t, (_tip, depth)) in enumerate(zip(s.tools, CONES)):
        o = model.Operation(name=f'Gravure 3D {k + 1}', kind='vcarve', tool_id=t.id, depth=depth, items=list(items))
        o.stepover_mm = round(t.tip / 2, 3)
        o.vcarve_walls = False
        o.link_previous = bool(linked and k > 0)
        s.operations.append(o)
    return s


def chain(doc, s):
    """Les trois parcours enchaînés (sans mémoire des parcours) et le temps de chacun."""
    from vectordrive.cam import strategies as S
    out, times = [], []
    for op in s.operations:
        t0 = time.perf_counter()
        tp = S.compute_linked(doc, s, op, list(out)) if op.link_previous else S.compute(doc, s, op)
        times.append(time.perf_counter() - t0)
        out.append(tp)
    return out, times


def fill_of(doc):
    """La forme à graver (pair-impair), en shapely."""
    from functools import reduce

    from shapely.geometry import Polygon
    polys = []
    for it in doc.layers[0].items:
        for c in it.path.contours:
            pts = [p for sg in c.segments for p in sg.flatten(0.0005)]
            polys.append(Polygon(pts).buffer(0))
    return reduce(lambda u, v: u.symmetric_difference(v), polys)


def segments(tp, tol=0.002, dz=None):
    """Les mouvements de coupe, arcs en cordes ; `dz` : redécoupés tous les `dz` mm de montée (l'impression d'un
    segment met la pointe à la cote du point le plus proche de chaque nœud : sur un flanc raide, sans redécoupe, un
    parcours entier paraîtrait moins creuser que ses propres morceaux)."""
    from vectordrive.cam.model import arc_points
    prev = None
    for m in tp.moves:
        here = (m.x, m.y, m.z)
        if prev is not None and m.kind != 'rapid':
            pts = [prev] + (list(arc_points(prev, m, tol)) if m.is_arc else [here])
            for a, b in zip(pts, pts[1:]):
                n = 1 if dz is None else max(1, int(math.ceil(abs(b[2] - a[2]) / dz)))
                for i in range(n):
                    yield (tuple(a[c] + (b[c] - a[c]) * i / n for c in range(3)),
                           tuple(a[c] + (b[c] - a[c]) * (i + 1) / n for c in range(3)))
        prev = here


def overcuts(tp, tool, fill, step=0.01) -> list:
    """Les mouvements de coupe dont l'empreinte du cône en surface (son rayon à la profondeur) sort de la forme à graver
    de plus de `OVER_TOL` : [(débord, a, b)]. Un cône qui grave en V touche le bord sans le passer."""
    import shapely
    bnd = fill.boundary
    bad = []
    for a, b in segments(tp):
        if a[2] >= -1e-9 and b[2] >= -1e-9:
            continue
        n = max(1, int(math.ceil(math.dist(a[:2], b[:2]) / step)))
        t = np.linspace(0.0, 1.0, n + 1)
        xs, ys, zs = (a[i] + (b[i] - a[i]) * t for i in range(3))
        rs = np.array([tool.radius_at(-z) if z < 0 else 0.0 for z in zs])
        d = shapely.distance(bnd, shapely.points(xs, ys))
        over = np.where(shapely.contains_xy(fill, xs, ys), rs - d, rs + d)
        over[zs >= -1e-9] = 0.0
        if float(over.max()) > OVER_TOL:
            bad.append((float(over.max()), a, b))
    return bad


def heights(paths, s, box=BOX, res=MEASURE):
    """La matière après les parcours, au pas `res` sur la fenêtre `box` (impression de la simulation, segments
    redécoupés tous les 4 µm de montée : l'écart d'un segment raide reste sous 4 µm)."""
    from vectordrive.cam import simulate as SIM
    x0, y0, x1, y1 = box
    H = np.zeros((int(math.ceil((y1 - y0) / res)) + 1, int(math.ceil((x1 - x0) / res)) + 1))
    for tp in paths:
        tool = SIM.sim_tool(s, tp, res)
        reach = SIM.cut_radius_of(tool, max(tool.body_diameter() / 2, res / 2), res)
        for a, b in segments(tp, res / 2, dz=0.004):
            if a[2] < 0 or b[2] < 0:
                SIM._stamp_segment(H, a, b, tool, reach(-min(a[2], b[2])), x0, y0, res)
    return H


def forget():
    """Vide la mémoire des axes médians (calculs comparables)."""
    from vectordrive.cam import advanced
    getattr(advanced, '_AXIS_MEMO', {}).clear()


class Gamme(unittest.TestCase):
    """Les trois cônes enchaînés, calculés une fois pour la classe (liés, et sans lien avec les mêmes outils)."""

    @classmethod
    def setUpClass(cls):
        cls.doc, sh = drawing()
        cls.s = setup_of([sh.id])
        cls.full_s = setup_of([sh.id], linked=False, tools=cls.s.tools)
        from vectordrive.cam import stamp_native as NS
        cls.times = cls.full_times = [math.inf] * len(CONES)
        for _ in range(1 if NS.NATIVE is None else 3):   # tour à tour, le meilleur de 3 : ni le premier (à froid)
            forget()                                     # ni un pic de charge du poste ne comptent
            cls.paths, t = chain(cls.doc, cls.s)
            cls.times = [min(p) for p in zip(cls.times, t)]
            forget()                                     # sans lien, sans la mémoire du lié : temps comparables
            cls.full, t = chain(cls.doc, cls.full_s)
            cls.full_times = [min(p) for p in zip(cls.full_times, t)]
        cls.fill = fill_of(cls.doc)

    def test_the_chain_really_links(self):
        self.assertTrue(all(tp.moves for tp in self.paths))
        for tp in self.paths[1:]:
            kept = [w for w in tp.warnings if 'du parcours gardé' in w]
            self.assertTrue(kept, tp.warnings)          # trié : des morceaux retirés, d'autres gardés
            self.assertLess(len(tp.moves), len(self.full[self.paths.index(tp)].moves) * 1.5)

    def test_no_bottom_link_outside_the_engraving(self):
        """Avant : des liaisons au fond à moins d'un millième de profondeur (un morceau fini où l'axe du cône remonte
        vers le bout biais d'un filet) allaient au filet suivant à travers la matière gardée (la carte du moment, à
        `TOL_Z` près, les laissait passer) : 2 mouvements de la 3e opération, jusqu'à 0,73 mm hors de la forme."""
        for k in (1, 2):
            tool = self.s.tools[k]
            self.assertEqual(overcuts(self.full[k], tool, self.fill), [], 'le parcours entier ne déborde pas')
            bad = overcuts(self.paths[k], tool, self.fill)
            self.assertEqual(bad, [], f'op {k + 1} : {len(bad)} mouvement(s) hors de la forme, '
                                      f'jusqu’à {max((b[0] for b in bad), default=0):.3f} mm')

    def test_nothing_left_that_the_full_path_removes(self):
        """Parcours d'avant + parcours lié contre parcours d'avant + parcours entier : pas de reste au-delà de `TOL_Z`
        et du pas de la mesure (avant : 0,034 mm au bout d'un filet, la remontée de l'axe vers l'angle jugée sur un
        seul point par nœud de la carte, le morceau retiré)."""
        from vectordrive.cam import advanced
        for k in (1, 2):
            ref = heights(self.paths[:k] + [self.full[k]], self.s)
            got = heights(self.paths[:k + 1], self.s)
            left = got - ref
            self.assertLessEqual(float(left.max()), REST_TOL, f'op {k + 1} : reste de {left.max():.3f} mm')
            # en plus : au plus les crêtes du fond plat (repris seulement là où il reste de la matière, ses passes ne
            # tombent pas aux mêmes places) ; hors de la forme, rien (essai d'au-dessus)
            self.assertLessEqual(float(-left.min()), advanced.FLAT_RIDGE,
                                 f'op {k + 1} : {-left.min():.4f} mm enlevés en plus')

    def test_linked_time_bounded(self):
        """Le tri lié reste du même ordre que le calcul de la gravure elle-même : opérations 2 et 3 ensemble, lié
        ≤ 4 × sans lien (mesuré : 2 × sur un poste libre, 3,1 × au plus très chargé ; un tri fait 4 fois : 4,7 ×). Un
        rapport, sans marge en secondes : elle cachait un tri plus lent sur une machine libre et ne suffisait plus sur
        une machine chargée. Avec le moteur natif seulement (en numpy, le tri est plus lent)."""
        from vectordrive.cam import stamp_native as NS
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent : temps non borné')
        linked, full = sum(self.times[1:]), sum(self.full_times[1:])
        self.assertLessEqual(linked, 4 * full, f'{linked:.2f} s lié, {full:.2f} s sans lien')


class Join(unittest.TestCase):

    def test_goal_forbids_a_link_through_kept_material(self):
        """Une liaison à 5 µm de profondeur sur une carte « vide » à `TOL_Z` près passait ; la carte « but » dit que
        rien n'y est enlevé par le parcours entier : remontée."""
        from vectordrive.cam import linkprev, model, simulate
        op = model.Operation(safe_z=2.0, clear_z=0.5)
        cone = model.CamTool(kind='conique', diameter=6.0, tip=0.2, angle=30.0)
        res = 0.02
        H = np.zeros((101, 301))                         # X -1..5, Y -1..1 : rien de creusé (matière gardée)
        reach = simulate.cut_radius_of(cone, 3.0, res)
        moves = []
        linkprev._join(moves, (0.0, 0.0, -0.005), (4.0, 0.0, -0.005), op, cone, H, -1.0, -1.0, res, reach)
        self.assertEqual([m.kind for m in moves], ['feed'], 'sans carte « but » : comme avant')
        from vectordrive.cam import stamp_native as NS
        line = [((-0.5, 0.0, -0.005), (4.5, 0.0, -0.005), 'feed')]
        goal = linkprev._Tiles(line, cone, res)          # carte « but » sans rien de creusé : la matière gardée
        moves = []
        linkprev._join(moves, (0.0, 0.0, -0.005), (4.0, 0.0, -0.005), op, cone, H, -1.0, -1.0, res, reach, goal)
        self.assertEqual([m.kind for m in moves], ['rapid', 'rapid', 'rapid', 'plunge'])
        nt = NS.tool_of(cone) if goal.native() is not None else None
        goal2 = linkprev._goal(goal, line, cone, reach, nt)   # le parcours entier passe là : la liaison reste au fond
        self.assertEqual(float(goal.block.min()), 0.0, 'la copie ne touche pas la carte d’origine')
        moves = []
        linkprev._join(moves, (0.0, 0.0, -0.005), (4.0, 0.0, -0.005), op, cone, H, -1.0, -1.0, res, reach, goal2)
        self.assertEqual([m.kind for m in moves], ['feed'])


def native_off():
    """Le moteur natif écarté (repli numpy de `linkprev` et de la simulation), comme le round 1293."""
    from vectordrive.cam import stamp_native as NS
    return mock.patch.object(NS, 'NATIVE', None)


class GammeNumpy(Gamme):
    """La même gamme, triée et mesurée sans le moteur natif (sans la borne de temps)."""

    @classmethod
    def setUpClass(cls):
        cls._off = native_off()
        cls._off.start()
        try:
            super().setUpClass()
        except BaseException:
            cls._off.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls._off.stop()
        super().tearDownClass()

    def test_engine_is_off(self):
        from vectordrive.cam import stamp_native as NS
        self.assertIsNone(NS.NATIVE)


class JoinNumpy(Join):
    """`_join` et `_goal` sans le moteur natif."""

    def setUp(self):
        off = native_off()
        off.start()
        self.addCleanup(off.stop)


class Cascade(unittest.TestCase):

    def test_relinked_operation_keeps_its_axis(self):
        """L'opération d'avant change (pointe 0,6 → 0,5) : la 3e, refaite en cascade, garde son axe médian (même
        région, même outil) — même parcours qu'un calcul sans mémoire."""
        from vectordrive.cam import advanced, strategies as S
        doc, sh = drawing()
        s = setup_of([sh.id])
        advanced._AXIS_MEMO.clear()
        paths, _t = chain(doc, s)
        s.tools[0].tip = 0.5                             # l'ébauche change : la suite est refaite
        calls = []
        real = advanced._medial_axis

        def spy(*a, **k):
            calls.append(1)
            return real(*a, **k)
        with mock.patch.object(advanced, '_medial_axis', spy):
            p1 = S.compute(doc, s, s.operations[0])
            n1 = len(calls)
            p2 = S.compute_linked(doc, s, s.operations[1], [p1])
            p3 = S.compute_linked(doc, s, s.operations[2], [p1, p2])
        self.assertEqual(len(calls), n1, 'les opérations liées refaites n’ont pas recalculé leur axe')
        advanced._AXIS_MEMO.clear()
        q3 = S.compute_linked(doc, s, s.operations[2], [p1, p2])
        self.assertEqual([(m.kind, m.x, m.y, m.z) for m in p3.moves], [(m.kind, m.x, m.y, m.z) for m in q3.moves])

    def test_memo_bounded_and_fresh_lists(self):
        from shapely.geometry import box
        from vectordrive.cam import advanced
        advanced._AXIS_MEMO.clear()
        reg = box(0, 0, 10, 1)
        a = advanced.medial_axis(reg, 0.1)
        a[0].append('x')                                 # une liste rendue retouchée : la mémoire n'en sait rien
        b = advanced.medial_axis(reg, 0.1)
        self.assertNotIn('x', b[0])
        for k in range(advanced.AXIS_MEMO_MAX + 4):
            advanced.medial_axis(box(0, 0, 10 + k, 1), 0.1)
        self.assertLessEqual(len(advanced._AXIS_MEMO), advanced.AXIS_MEMO_MAX)
        self.assertLessEqual(advanced.AXIS_MEMO_POINTS, 400_000)

    def test_memo_keeps_no_axis_over_the_bound(self):
        """Un axe plus grand que la borne à lui seul est rendu sans être gardé ; les autres restent sous la borne."""
        from shapely.geometry import box
        from vectordrive.cam import advanced
        advanced._AXIS_MEMO.clear()
        small = advanced.medial_axis(box(0, 0, 2, 1), 0.1)
        n = sum(len(c) for c in small)
        with mock.patch.object(advanced, 'AXIS_MEMO_POINTS', n + 5):
            big = advanced.medial_axis(box(0, 0, 40, 1), 0.1)
            self.assertGreater(sum(len(c) for c in big), n + 5)
            self.assertEqual(len(advanced._AXIS_MEMO), 1, 'le grand axe n’est pas gardé, le petit reste')
            advanced.medial_axis(box(0, 0, 2.5, 1), 0.1)
            self.assertLessEqual(sum(len(c) for v in advanced._AXIS_MEMO.values() for c in v), n + 5)


if __name__ == '__main__':
    unittest.main()
