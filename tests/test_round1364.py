"""Round rreste (demande du 14/12 : « Si con 3006 suivi de 3002 avec "ne passe pas où est passé la précédente",
attention aux petites poches qui ont besoin du contour en plus des tirés d'angle ») — cône 30° de pointe 0,6 en gravure
2,5D, puis cône 30° de pointe 0,2 lié au parcours précédent, en « Finition 3D uniquement » (tirés d'angle et parties
étroites, sans le contour) et en Finition, sur des formes fabriquées : petites poches où le 0,6 n'entre pas (carré de
0,7, rainure de 0,6 × 3), angles vifs (triangle de 1,5, étoile à branches de 36°), lettres (le ® du round 1313), et un
carré de 4 mm où le 0,6 passe partout.
- rien d'oublié : après les deux outils, la matière laissée ne dépasse pas de plus de `REST_TOL` celle que laisse le 0,6
  suivi de la gravure 2,5D entière du 0,2 (avant : 0,3 à 0,5 mm, tout le fond des petites poches) ;
- rien d'usiné deux fois : la coupe du parcours lié qui n'enlève rien (hors retour des tirés d'angle, voulu) reste sous
  `AIR_MAX` de sa longueur ; le contour n'est pas refait le long des bords où le 0,6 est passé ;
- jamais hors de la forme (empreinte du cône en surface, `OVER_TOL`).
Après relecture : lettres fabriquées (E, 4, M) après le 0,6 ou une fraise de 1 — fond trait par trait, coupe à vide
bornée ; contrôle de l'anneau une fois par cote et sa part du calcul bornée ; marge bornée."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rreste.ini'))

from tests.test_round1313 import fill_of, heights, overcuts, registered, segments  # noqa: E402

#: profondeur des deux gravures (mm)
DEPTH = 0.5
#: reste toléré au-delà de la gravure entière du 0,2 (mm) : le seuil de tri `TOL_Z`, le pas de la mesure sur le flanc
REST_TOL = 0.03
#: pas de la mesure (mm)
RES = 0.01
#: part de la coupe du parcours lié qui peut ne rien enlever (liaisons au fond entre deux morceaux gardés)
AIR_MAX = 0.06

#: les fenêtres mesurées : (nom, x0, y0, x1, y1) ; chaque forme à sa place dans le dessin
WINDOWS = (('petit carré 0,7', -0.3, -0.3, 1.0, 1.0), ('rainure 0,6 × 3', 1.7, -0.3, 5.3, 0.9),
           ('triangle 1,5', 6.7, -0.3, 8.8, 1.6), ('étoile', 9.2, -2.4, 14.8, 2.8), ('®', 16.7, -3.2, 23.3, 3.2),
           ('carré 4', 24.7, -0.3, 29.3, 4.3))


def drawing():
    """Le dessin fabriqué : un seul objet (pair-impair), ses formes côte à côte."""
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape

    def poly(pts, dx, dy=0.0):
        return geom.polyline([(x + dx, y + dy) for x, y in pts], True)
    h = 1.5 * math.sqrt(3) / 2
    star = [(2.5 * (1 if k % 2 == 0 else 0.45) * math.cos(math.radians(90 + 36 * k)),
             2.5 * (1 if k % 2 == 0 else 0.45) * math.sin(math.radians(90 + 36 * k))) for k in range(10)]
    cs = [poly([(0, 0), (0.7, 0), (0.7, 0.7), (0, 0.7)], 0.0),
          poly([(0, 0), (3, 0), (3, 0.6), (0, 0.6)], 2.0),
          poly([(0, 0), (1.5, 0), (0.75, h)], 7.0),
          poly(star, 12.0),
          poly([(0, 0), (4, 0), (4, 4), (0, 4)], 25.0)] + registered(20.0, 0.0)
    d = Document()
    d.plate = None
    sh = d.add(Shape(path=geom.Path(cs), tool=1))
    return d, sh


def setup_of(items, mode: str):
    """Le 0,6 en gravure 2,5D (sans passes sur les flancs, comme d'office) puis le 0,2 lié : `mode` 'fin3d' (Finition 3D
    uniquement), 'finition' ou 'gravure' (la gravure 2,5D entière, non liée : la référence)."""
    from vectordrive.cam import model
    s = model.CamSetup()
    s.tools = [model.CamTool(name=f'Con 30 {t}', kind='conique', diameter=6.0, tip=t, angle=30.0, number=100 + k)
               for k, t in enumerate((0.6, 0.2))]
    ops = []
    for k, (t, m) in enumerate(zip(s.tools, ('gravure', mode))):
        o = model.Operation(name=f'Con 30 {t.tip}', kind='vcarve', tool_id=t.id, depth=DEPTH, items=list(items))
        o.stepover_mm = round(t.tip / 2, 3)
        o.vcarve_walls = False
        o.vcarve_edges_only = m in ('fin3d', 'finition')
        o.finish_3d_only = m == 'fin3d'
        o.link_previous = k > 0 and m != 'gravure'
        ops.append(o)
    s.operations = ops
    return s


def air_of(tp, before, s, box) -> tuple:
    """(longueur de coupe de `tp` dans `box` qui n'enlève pas plus de 2 µm, longueur de coupe), rejouée segment par
    segment sur la matière que laissent les parcours `before` ; le retour d'un tiré d'angle (le même segment à l'envers)
    n'est pas compté (relevé dans TE13 : l'outil redescend par où il est monté)."""
    from vectordrive.cam import simulate as SIM
    H = heights(before, s, box=box, res=RES)
    tool = SIM.sim_tool(s, tp, RES)
    reach = SIM.cut_radius_of(tool, max(tool.body_diameter() / 2, RES / 2), RES)
    air = cut = 0.0
    seen = set()
    for a, b in segments(tp, RES / 2):
        if (a[2] >= 0 and b[2] >= 0) or not (box[0] < a[0] < box[2] and box[1] < a[1] < box[3]):
            continue
        old = H.copy()
        n = max(1, int(math.ceil(abs(b[2] - a[2]) / 0.004)))
        for i in range(n):
            p = tuple(a[c] + (b[c] - a[c]) * i / n for c in range(3))
            q = tuple(a[c] + (b[c] - a[c]) * (i + 1) / n for c in range(3))
            if p[2] < 0 or q[2] < 0:
                SIM._stamp_segment(H, p, q, tool, reach(-min(p[2], q[2])), box[0], box[1], RES)
        key = (tuple(round(v, 4) for v in a), tuple(round(v, 4) for v in b))
        back = (key[1], key[0]) in seen
        seen.add(key)
        L = math.dist(a[:2], b[:2])
        cut += L
        if not back and float((old - H).max()) <= 0.002:
            air += L
    return air, cut


class Fin3dLiee(unittest.TestCase):
    """0,6 puis 0,2 lié en « Finition 3D uniquement », calculés une fois pour la classe."""
    MODE = 'fin3d'

    @classmethod
    def setUpClass(cls):
        from vectordrive.cam import strategies as S
        cls.doc, sh = drawing()
        cls.s = setup_of([sh.id], cls.MODE)
        cls.p0 = S.compute(cls.doc, cls.s, cls.s.operations[0])
        cls.p1 = S.compute_linked(cls.doc, cls.s, cls.s.operations[1], [cls.p0])
        ref = setup_of([sh.id], 'gravure')
        ref.tools = cls.s.tools
        for o in ref.operations:
            o.tool_id = cls.s.tools[ref.operations.index(o)].id
        cls.full = S.compute(cls.doc, ref, ref.operations[1])       # la gravure 2,5D entière du 0,2
        cls.rest = {}
        for name, *box in WINDOWS:
            got = heights([cls.p0, cls.p1], cls.s, box=tuple(box), res=RES)
            want = heights([cls.p0, cls.full], cls.s, box=tuple(box), res=RES)
            cls.rest[name] = float((got - want).max())

    def check_rest(self, names):
        bad = {n: round(self.rest[n], 3) for n in names if self.rest[n] > REST_TOL}
        self.assertEqual(bad, {}, f'{self.MODE} : restes au-delà de {REST_TOL} mm (tous : '
                                  f'{ {n: round(v, 3) for n, v in self.rest.items()} })')

    def test_small_pockets_get_their_contour(self):
        """Petites poches où le 0,6 n'entre pas : avant, seulement les tirés d'angle (en Finition 3D uniquement), le
        bord et le fond restaient pleins (0,5 mm de reste)."""
        self.check_rest(('petit carré 0,7', 'rainure 0,6 × 3'))

    def test_sharp_angles_and_letters(self):
        """Angles vifs et lettres : la pointe des angles aigus, le pied des branches de l'étoile, les traits du ®
        (le 0,6 n'y descend pas jusqu'au fond)."""
        self.check_rest(('triangle 1,5', 'étoile', '®', 'carré 4'))

    def test_nothing_machined_twice_nor_outside(self):
        """Dit dans les avertissements ; jamais hors de la forme ; presque rien à vide ; le contour n'est pas refait le
        long des côtés du carré de 4 (loin des coins), où le 0,6 a fait le bord."""
        self.assertIn('ne l\'ont pas creusé', ' '.join(self.p1.warnings))
        self.assertEqual(overcuts(self.p1, self.s.tools[1], fill_of(self.doc)), [])
        for name, *box in WINDOWS:
            air, cut = air_of(self.p1, [self.p0], self.s, tuple(box))
            self.assertLessEqual(air, AIR_MAX * cut + 1e-9, f'{name} : {air:.2f} mm à vide sur {cut:.2f} mm')
        mid = 0.0
        for a, b in segments(self.p1):
            if max(a[2], b[2]) > -DEPTH + 0.01:
                continue                                 # pas au fond
            x, y = (a[0] + b[0]) / 2 - 25.0, (a[1] + b[1]) / 2
            along = (min(x, 4 - x) < 0.4 and 1.0 < y < 3.0) or (min(y, 4 - y) < 0.4 and 1.0 < x < 3.0)
            if 0 < x < 4 and 0 < y < 4 and along:        # le long d'un côté, à la distance de l'anneau, loin des coins
                mid += math.dist(a[:2], b[:2])
        self.assertLess(mid, 1e-6, f'{mid:.2f} mm de contour refait le long des côtés')


class FinitionLiee(Fin3dLiee):
    """Même chose en Finition (bords et tirés d'angle) liée : le fond des petites poches où les outils d'avant ne sont
    pas descendus est vidé (avant : 0,06 mm au milieu du carré de 0,7, 0,157 dans les traits du ®)."""
    MODE = 'finition'

    def test_nothing_machined_twice_nor_outside(self):
        """La Finition fait le contour (elle le doit) : ses liaisons au fond le long des côtés déjà faits, d'avant ce
        round, ne sont pas comptées ici ; le fond ajouté est dit, jamais hors de la forme."""
        self.assertIn('ne sont pas entrés', ' '.join(self.p1.warnings))
        self.assertEqual(overcuts(self.p1, self.s.tools[1], fill_of(self.doc)), [])
        for name, *box in WINDOWS[:-1]:
            air, cut = air_of(self.p1, [self.p0], self.s, tuple(box))
            self.assertLessEqual(air, AIR_MAX * cut + 1e-9, f'{name} : {air:.2f} mm à vide sur {cut:.2f} mm')


class Fin3dLieeNumpy(Fin3dLiee):
    """Sans le moteur natif (repli numpy de `linkprev` et de la simulation)."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.cam import stamp_native as NS
        cls._off = mock.patch.object(NS, 'NATIVE', None)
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


class Excursions(unittest.TestCase):

    def graph(self):
        from shapely.geometry import box
        from vectordrive.cam import finish, model
        op = model.Operation(kind='vcarve', depth=0.3)
        reg = box(0, 0, 3, 2)
        tan_h = math.tan(math.radians(15))
        g, _short = finish._level_graph(reg, -0.3, 0.1, tan_h, op, 0.05, 8, False)
        return g, g.faces()

    def test_without_bare_parts_the_same_excursions(self):
        """`bare` ne rend rien : les sorties de toujours (tirés d'angle), mêmes points."""
        from vectordrive.cam import finish
        g, cycles = self.graph()
        for c in cycles:
            self.assertEqual(finish._excursions(g, c, None, lambda path: []), finish._excursions(g, c, None))

    def test_all_bare_one_closed_tour(self):
        """Tout l'anneau à faire : un seul chemin, le tour entier (contour et tirés d'angle), fermé."""
        from vectordrive.cam import finish
        g, cycles = self.graph()
        for c in cycles:
            out = finish._excursions(g, c, None, lambda path: [list(path)])
            self.assertEqual(len(out), 1)
            self.assertLess(math.dist(out[0][0], out[0][-1]), 1e-9)
            self.assertEqual(sorted(set(out[0])), sorted(set(g.flat(c))))

    def test_bare_follows_what_the_previous_cut(self):
        """`_Bare` : sans rien d'avant, tout l'anneau ; après un cône plus gros passé au même flanc le long d'un côté,
        ce côté n'est plus à faire (loin des coins), les autres le restent."""
        from vectordrive.cam import finish, model
        from vectordrive.cam.model import Move
        s = model.CamSetup()
        big = model.CamTool(name='Con 30 0.6', kind='conique', diameter=6.0, tip=0.6, angle=30.0, number=1)
        s.tools = [big]
        tan_h = math.tan(math.radians(15))
        d6 = 0.3 + 0.3 * tan_h                           # le 0,6 à 0,3 mm : son axe à d6 du bord y = 0
        moves = [Move('rapid', 0.5, d6, 1.0), Move('plunge', 0.5, d6, -0.3), Move('feed', 2.5, d6, -0.3)]
        tp = model.Toolpath(op_id='x', tool_id=big.id, moves=moves)
        d2 = 0.1 + 0.3 * tan_h                           # l'anneau du 0,2
        side = [(0.8, d2, -0.3), (2.2, d2, -0.3)]
        other = [(0.8, 2 - d2, -0.3), (2.2, 2 - d2, -0.3)]
        empty = finish._Bare([], s, -0.3, 0.1, tan_h, 0.01)
        self.assertEqual(empty(side), [[side[0], side[1]]])
        bare = finish._Bare([tp], s, -0.3, 0.1, tan_h, 0.01)
        bare.prepare([side, other])
        self.assertEqual(bare(side), [])
        self.assertEqual(bare(other), [[other[0], other[1]]])
        self.assertAlmostEqual(bare.length, 1.4, places=6)
        # un chemin à moitié fait : le morceau à faire seul, coupé au pas du contrôle
        half = [(1.5, d2, -0.3), (3.5, d2, -0.3)]
        runs = bare(half)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0][-1], half[1])
        r = 0.3 - 0.1 + finish.BARE_MARGIN * 0.1         # ce que le 0,6 a creusé autour de son axe, moins le disque
        self.assertAlmostEqual(runs[0][0][0], 2.5 + math.sqrt(r * r - (d6 - d2) ** 2), delta=finish.BARE_STEP + 0.01)

    def test_margin_is_bounded(self):
        """Marge bornée à la moitié de la pointe : une tolérance de l'ordre de la demi-pointe ne réduit plus le disque
        contrôlé à un point (pointe de 0,05, tolérance de 0,02 : un côté où le même cône est passé à 0,015 mm de
        l'anneau, laissant 0,015 mm au fond, reste à faire ; avant : marge de 0,02, jugé fait)."""
        from vectordrive.cam import finish, model
        from vectordrive.cam.model import Move
        s = model.CamSetup()
        big = model.CamTool(name='Con 30 0.05', kind='conique', diameter=6.0, tip=0.05, angle=30.0, number=1)
        s.tools = [big]
        tan_h = math.tan(math.radians(15))
        d2 = 0.025 + 0.3 * tan_h
        moves = [Move('rapid', 0.5, d2 - 0.015, 1.0), Move('plunge', 0.5, d2 - 0.015, -0.3),
                 Move('feed', 2.5, d2 - 0.015, -0.3)]
        tp = model.Toolpath(op_id='x', tool_id=big.id, moves=moves)
        side = [(0.8, d2, -0.3), (2.2, d2, -0.3)]
        bare = finish._Bare([tp], s, -0.3, 0.025, tan_h, 0.02)
        self.assertEqual(bare(side), [[side[0], side[1]]])


def letters(dx=0.0):
    """Lettres fabriquées de 5 mm, traits de 0,6 épaissis (pas de police) : E, 4, M côte à côte — jonctions, angles
    vifs, traits où le cône de 0,6 et la fraise de 1 n'entrent pas. [(nom, polygone)]"""
    from shapely import affinity
    from shapely.geometry import LineString
    from shapely.ops import unary_union

    def st(*pts):
        return LineString(pts).buffer(0.3, cap_style='flat', join_style='mitre')
    E = unary_union([st((0.3, 0), (0.3, 5)), st((0.3, 4.7), (2.5, 4.7)), st((0.3, 2.5), (2.0, 2.5)),
                     st((0.3, 0.3), (2.5, 0.3))])
    F = unary_union([st((2.25, 0), (2.25, 5)), st((2.25, 5), (0, 1.5)), st((0, 1.5), (3, 1.5))])
    M = unary_union([st((0.3, 0), (0.3, 5)), st((0.3, 5), (1.75, 1)), st((1.75, 1), (3.2, 5)), st((3.2, 5), (3.2, 0))])
    return [(n, affinity.translate(g.simplify(1e-4), dx + x, 0.0)) for n, g, x in (('E', E, 0.0), ('4', F, 4.0),
                                                                                    ('M', M, 9.0))]


def letters_doc(polys):
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape
    cs = []
    for _n, g in polys:
        for p in getattr(g, 'geoms', [g]):
            for ring in [p.exterior] + list(p.interiors):
                cs.append(geom.polyline([tuple(c) for c in list(ring.coords)[:-1]], closed=True))
    d = Document()
    d.plate = None
    sh = d.add(Shape(path=geom.Path(cs), tool=1))
    return d, sh


def letters_setup(items, first: str, depth: float, depth0: float, mode: str = 'fin3d'):
    """L'outil d'avant (`first` : 'c06' cône 30° 0,6 en gravure 2,5D à `depth0`, 'f1' fraise de 1 en poche), puis le
    cône 30° 0,2 lié à `depth` (`mode` : 'fin3d', 'finition' ; 'gravure' : non liée, la référence)."""
    from vectordrive.cam import model
    s = model.CamSetup()
    t0 = model.CamTool(name='Fr 1', kind='fraise', diameter=1.0, number=101) if first == 'f1' else \
        model.CamTool(name='Con 30 0.6', kind='conique', diameter=6.0, tip=0.6, angle=30.0, number=101)
    t1 = model.CamTool(name='Con 30 0.2', kind='conique', diameter=6.0, tip=0.2, angle=30.0, number=102)
    s.tools = [t0, t1]
    o0 = model.Operation(name='avant', kind='poche' if first == 'f1' else 'vcarve', tool_id=t0.id, depth=depth0,
                         items=list(items))
    if first != 'f1':
        o0.stepover_mm = 0.3
        o0.vcarve_walls = False
    o1 = model.Operation(name='0,2', kind='vcarve', tool_id=t1.id, depth=depth, items=list(items))
    o1.stepover_mm = 0.1
    o1.vcarve_walls = False
    o1.vcarve_edges_only = mode in ('fin3d', 'finition')
    o1.finish_3d_only = mode == 'fin3d'
    o1.link_previous = mode != 'gravure'
    s.operations = [o0, o1]
    return s


#: coupe à vide tolérée (part de la coupe dans les fenêtres des trois lettres) — mesuré : 0,6 %, 7,2 %, 4,4 % ; avec
#: le patch relu (fond par lettre entière, tous ses paliers et anneaux) : 4,3 % (E : 3,37 mm sur 26,8), 13,8 % (le
#: « 4 » : 15,5 mm sur 73,1), 0 % (aucun fond : 0,173 mm de reste au milieu des traits)
LETTER_AIR = {'c06@0.5': 0.02, 'f1@0.3': 0.10, 'c06@0.2': 0.07}


class LettresLiees(unittest.TestCase):
    """Lettres (E, 4, M) : le cône de 0,6 à 0,5 mm, la fraise de 1 à 0,3, le 0,6 à 0,2 (traits plus étroits que lui
    jusqu'au fond, touchés à la cote aux jonctions seulement), puis le 0,2 lié en « Finition 3D uniquement » :
    - rien d'oublié : reste ≤ `REST_TOL` face au même outil d'avant suivi de la gravure 2,5D entière du 0,2 (relecture :
      0,17 mm au milieu des traits, le fond d'une lettre touchée en un point laissé en entier) ;
    - coupe à vide bornée (`LETTER_AIR`) : le fond ajouté ne repasse ni sur le contour ni aux paliers sans matière ;
    - jamais hors de la forme."""
    CASES = (('c06@0.5', 'c06', 0.5, 0.5), ('f1@0.3', 'f1', 0.3, 0.3), ('c06@0.2', 'c06', 0.2, 0.2))

    @classmethod
    def setUpClass(cls):
        from vectordrive.cam import strategies as S
        cls.polys = letters()
        cls.doc, sh = letters_doc(cls.polys)
        cls.fill = fill_of(cls.doc)
        cls.got = {}
        for name, first, depth, depth0 in cls.CASES:
            s = letters_setup([sh.id], first, depth, depth0)
            p0 = S.compute(cls.doc, s, s.operations[0])
            p1 = S.compute_linked(cls.doc, s, s.operations[1], [p0])
            ref = letters_setup([sh.id], first, depth, depth0, 'gravure')
            ref.tools = s.tools
            for o, t in zip(ref.operations, s.tools):
                o.tool_id = t.id
            full = S.compute(cls.doc, ref, ref.operations[1])
            per = {}
            for n, g in cls.polys:
                b = g.bounds
                box = (b[0] - 0.3, b[1] - 0.3, b[2] + 0.3, b[3] + 0.3)
                got = heights([p0, p1], s, box=box, res=RES)
                want = heights([p0, full], s, box=box, res=RES)
                left = got - want
                i, j = divmod(int(left.argmax()), left.shape[1])
                per[n] = (float(left.max()), air_of(p1, [p0], s, box), (round(box[0] + j * RES, 2),
                                                                        round(box[1] + i * RES, 2)))
            cls.got[name] = (s, p1, per)

    def test_nothing_forgotten(self):
        bad = {(c, n): (round(r, 3), xy) for c, (_s, _p, per) in self.got.items() for n, (r, _a, xy) in per.items()
               if r > REST_TOL}
        self.assertEqual(bad, {})

    def test_air_bounded(self):
        for c, (_s, _p, per) in self.got.items():
            air = sum(a for _r, (a, _c), _xy in per.values())
            cut = sum(c_ for _r, (_a, c_), _xy in per.values())
            self.assertLessEqual(air, LETTER_AIR[c] * cut, f'{c} : {air:.2f} mm à vide sur {cut:.2f} mm')

    def test_never_outside(self):
        for c, (s, p1, _per) in self.got.items():
            self.assertEqual(overcuts(p1, s.tools[1], self.fill), [], c)


class ControleDunCoup(unittest.TestCase):
    """Relecture : le contrôle de l'anneau (`finish._Bare`) faisait un `linspace` et quatre `contains_xy` par segment
    (24 870 appels pour 90 lettres : 0,97 → 4,65 s). Un contrôle par cote, et sa part du calcul lié bornée (mesurée
    dans le même calcul : indépendante de la charge du poste)."""

    def test_one_check_per_level_and_small_share(self):
        import time
        from vectordrive.cam import finish, strategies as S
        polys = [p for k in range(4) for p in letters(16.0 * k)]
        doc, sh = letters_doc(polys)
        s = letters_setup([sh.id], 'c06', 0.3, 0.3)
        p0 = S.compute(doc, s, s.operations[0])
        spent = [0.0]
        made, prepared = [], []

        def timed(fn, log=None):
            def run(self, *a, **k):
                t = time.perf_counter()
                try:
                    return fn(self, *a, **k)
                finally:
                    spent[0] += time.perf_counter() - t
                    if log is not None:
                        log.append(self)
            return run
        with mock.patch.object(finish._Bare, '__init__', timed(finish._Bare.__init__, made)), \
                mock.patch.object(finish._Bare, 'prepare', timed(finish._Bare.prepare, prepared)), \
                mock.patch.object(finish._Bare, '__call__', timed(finish._Bare.__call__)):
            t = time.perf_counter()
            p1 = S.compute_linked(doc, s, s.operations[1], [p0])
            total = time.perf_counter() - t
        self.assertTrue(p1.moves)
        self.assertTrue(made)
        self.assertEqual(len(prepared), len(made))       # une fois par cote, jamais chemin par chemin
        self.assertLess(spent[0], 0.15 * total, f'contrôle de l\'anneau : {spent[0]:.2f} s sur {total:.2f} s')


if __name__ == '__main__':
    unittest.main()
