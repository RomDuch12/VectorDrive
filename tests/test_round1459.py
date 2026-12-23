"""Round « dtroch » (demande du 23/12) : l'opération « Usinage trochoïdal » — mode automatique (fraise et profondeur
données, le reste calculé), curseur d'agressivité, mode manuel, tutoriel. La sûreté est relue par un contrôle qui ne
connaît que les mouvements : la matière est tout ce qu'aucune position d'avant n'a balayé."""
import copy
import hashlib
import json
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model as M, strategies as S, timing  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402
from vectordrive.ui import session  # noqa: E402

BEFORE = 'avant : pas d’usinage trochoïdal'


def fraise(D=4.0, **k):
    return M.CamTool(**{**dict(name='F', kind='fraise', diameter=D, cut_length=12.0, number=1, feed=1000.0,
                               plunge=200.0, spindle=12000.0, step_down=1.0, flutes=3), **k})


def job(shapes, tool=None, **k):
    """(dessin, réglage, opération) ; `shapes` : une liste de contours par objet."""
    doc = Document()
    doc.plate = Plate(x=-30, y=-30, width=120, height=120, thickness=20)
    for cs in shapes:
        doc.add(Shape(path=geom.Path(cs)))
    s = M.CamSetup()
    s.tools = [tool or fraise()]
    s.operations = [M.Operation(name='T', kind='trochoidal', tool_id=s.tools[0].id, depth=k.pop('depth', 4.0),
                                items=[sh.id for sh in doc.layers[0].items], **k)]
    return doc, s, s.operations[0]


def poche(**k):
    """Deux chambres jointes par un bras étroit, un îlot dans la grande."""
    pts = [(0, 0), (16, 0), (16, 5), (27, 5), (27, 0), (37, 0), (37, 14), (27, 14), (27, 10.5), (16, 10.5), (16, 16),
           (0, 16)]
    return job([[geom.polyline(pts, True), geom.circle((7.5, 8), 1.6)]], troch_geom='poche', **k)


def positions(tp, ds):
    """[(x, y, z, genre, avance)] tous les `ds` mm ; genre : le `kind` du mouvement, 'fin' pour la finition."""
    out, prev = [], None
    for m in tp.moves:
        if prev is not None:
            a = (prev.x, prev.y, prev.z)
            if m.is_arc:
                r = math.hypot(a[0] - m.cx, a[1] - m.cy)
                t0, t1 = math.atan2(a[1] - m.cy, a[0] - m.cx), math.atan2(m.y - m.cy, m.x - m.cx)
                sw = (t1 - t0) % (2 * math.pi) if m.kind == 'arc_ccw' else -((t0 - t1) % (2 * math.pi))
                n = max(1, math.ceil(abs(sw) * r / ds))
                pts = [(m.cx + r * math.cos(t0 + sw * i / n), m.cy + r * math.sin(t0 + sw * i / n),
                        a[2] + (m.z - a[2]) * i / n) for i in range(1, n + 1)]
            else:
                n = max(1, math.ceil(math.dist(a, (m.x, m.y, m.z)) / ds))
                pts = [tuple(p + (q - p) * i / n for p, q in zip(a, (m.x, m.y, m.z))) for i in range(1, n + 1)]
            rate = float(m.fin) if isinstance(m.fin, M.Rate) else None
            out += [(p, 'fin' if m.fin is True else m.kind, rate) for p in pts]
        prev = m
    return out


def relu(tp, D, floor, enter, back, h=0.05):
    """La matière sur une grille de `h` mm, à la cote `floor` : l'arc d'outil engagé (°) au plus, par genre, et la grille
    de ce qui a été coupé. Les pellicules plus minces que `h` échappent à la mesure."""
    where = positions(tp, 0.1)
    xs, ys = [p[0][0] for p in where], [p[0][1] for p in where]
    x0, y0 = min(xs) - D, min(ys) - D
    cut = np.zeros((int((max(ys) + D - y0) / h) + 2, int((max(xs) + D - x0) / h) + 2), bool)
    n = int(D / 2 / h) + 1
    gy, gx = np.mgrid[-n:n + 1, -n:n + 1]
    ring = np.linspace(0, 2 * math.pi, 361)[:-1]
    rx, ry = (D / 2 - h) * np.cos(ring), (D / 2 - h) * np.sin(ring)
    top = {}
    for (x, y, z), kind, rate in where:
        if z >= -1e-9:
            continue
        g = 'rapide' if kind == 'rapid' else 'fin' if kind == 'fin' else 'entrée' if kind == 'plunge' or \
            rate is not None and abs(rate - enter) < 1e-6 else 'retour' if rate is not None and \
            abs(rate - back) < 1e-6 else 'coupe'
        if g != 'entrée' and abs(z - floor) < 1e-6 or g == 'rapide':
            i, j = np.rint((y + ry - y0) / h).astype(int), np.rint((x + rx - x0) / h).astype(int)
            top[g] = max(top.get(g, 0), int((~cut[i, j]).sum()))
        if abs(z - floor) < 1e-6:
            i, j = int(round((y - y0) / h)), int(round((x - x0) / h))
            cut[i - n:i + n + 1, j - n:j + n + 1] |= np.hypot(gx * h + j * h + x0 - x, gy * h + i * h + y0 - y) <= D / 2
    return top, cut, x0, y0


class Model(unittest.TestCase):

    def test_operation(self):
        self.assertIn('trochoidal', M.OP_KINDS, BEFORE)
        op = M.Operation(kind='trochoidal')
        self.assertEqual((op.troch_mode, op.troch_push, op.troch_geom), ('auto', 50, 'rainure'))

    def test_ancienne_case_a_l_octet(self):
        """La case « Trochoïdal » du détourage : le même parcours qu'avant ce round, au bit près."""
        doc = Document()
        doc.plate = Plate(x=0, y=0, width=60, height=60, thickness=10)
        doc.add(Shape(path=geom.Path([geom.rect(5, 5, 30, 20, 3)])))
        s = M.CamSetup()
        s.tools = [fraise()]
        s.operations = [M.Operation(kind='contour', tool_id=s.tools[0].id, depth=3.0, trochoidal=True, side='exterieur',
                                    troch_width=6.5, items=[doc.layers[0].items[0].id])]
        moves = S.compute(doc, s, s.operations[0]).moves
        text = ';'.join(f'{m.kind},{m.x!r},{m.y!r},{m.z!r},{m.cx!r},{m.cy!r},{m.fin!r}' for m in moves)
        self.assertEqual((len(moves), hashlib.sha256(text.encode()).hexdigest()[:16]), ANCIEN)

    def test_session(self):
        doc, s, op = poche(troch_push=80)
        op.troch_down = 2.0
        tp = S.compute(doc, s, op)
        self.assertTrue(any(isinstance(m.fin, M.Rate) for m in tp.moves), BEFORE)
        o2 = M.CamSetup.from_dict(json.loads(json.dumps(s.to_dict()))).operations[0]
        paths = session.paths_from_bytes(session.paths_bytes([tp]))
        self.assertEqual((o2.troch_mode, o2.troch_push, o2.troch_down), ('auto', 80, 2.0))
        self.assertEqual([(m.kind, m.x, m.y, m.fin, type(m.fin)) for m in paths[0].moves],
                         [(m.kind, m.x, m.y, m.fin, type(m.fin)) for m in tp.moves])


class Automatic(unittest.TestCase):

    def setUp(self):
        self.assertIn('trochoidal', M.OP_KINDS, BEFORE)

    def controle(self, doc, s, op, zone, ds=0.05):
        """Parcours relu : engagement, retours et rapides hors matière, rien hors de `zone` (centres permis)."""
        import shapely
        from vectordrive.cam import trochoidal as T
        tp = S.compute(doc, s, op)
        self.assertTrue(tp.moves, tp.warnings)
        t = s.tools[0]
        q = T.settings(op, t)
        top, cut, x0, y0 = relu(tp, t.diameter, -q.ap, q.enter, q.back)
        self.assertLessEqual(top.get('coupe', 0), q.angle + 4, top)
        self.assertGreater(top['coupe'], q.angle * 0.4, 'le contrôle ne voit rien')
        self.assertLessEqual(top.get('fin', 0), q.angle + 4, top)
        self.assertLessEqual(top.get('retour', 0), 4, top)
        self.assertEqual(top.get('rapide', 0), 0, top)
        low = [p[0] for p in positions(tp, ds) if p[0][2] < -1e-6]
        xs, ys = [p[0] for p in low], [p[1] for p in low]
        self.assertTrue(shapely.contains_xy(zone.buffer(s.tolerance + 1e-3), xs, ys).all())
        return tp, q, cut, x0, y0

    def reste(self, cut, x0, y0, want, h=0.05):
        """Surface (mm²) de `want` jamais coupée, bords rognés d'une maille."""
        import shapely
        j, i = np.meshgrid(np.arange(cut.shape[1]), np.arange(cut.shape[0]))
        inside = shapely.contains_xy(want.buffer(-1.5 * h), x0 + j * h, y0 + i * h)
        return float((inside & ~cut).sum()) * h * h

    def test_poche(self):
        """Fraise et profondeur : la poche entière vidée, à l'angle dit, aux trois crans du curseur."""
        from shapely.geometry import Point, Polygon
        P = Polygon([(0, 0), (16, 0), (16, 5), (27, 5), (27, 0), (37, 0), (37, 14), (27, 14), (27, 10.5), (16, 10.5),
                     (16, 16), (0, 16)]).difference(Point(7.5, 8).buffer(1.6, quad_segs=64))
        for push in (0, 50, 100):
            with self.subTest(push=push):
                tp, q, cut, x0, y0 = self.controle(*poche(troch_push=push), P.buffer(-2, quad_segs=64))
                self.assertEqual(q.ap, 4.0)
                self.assertTrue(any(m.is_arc for m in tp.moves))
                self.assertLess(self.reste(cut, x0, y0, P.buffer(-2).buffer(2)), 0.03)
                self.assertFalse(tp.warnings)

    def test_angle_arrondi_a_peine_plus_gros_que_l_outil(self):
        """Coins de 60° arrondis à 2,65 mm, fraise de 2,5 : les boucles vont au fond avant la finition, qui prenait
        sinon toute la surépaisseur sur un grand arc (66° au lieu de 52°)."""
        from shapely.geometry import Polygon
        from vectordrive.cam import trochoidal as T
        far, up = 28 * math.cos(math.pi / 6), 14.0
        tool = fraise(5.0)
        for more in (0.1, 0.15, 0.2, 0.25, 0.3):
            P = Polygon([(0, 0), (far, up), (far, -up)]).buffer(-2.5 - more, quad_segs=48)
            P = P.buffer(2.5 + more, quad_segs=48)
            zone = P.buffer(-2.5, quad_segs=64)
            q = T.settings(job([[geom.polyline(list(P.exterior.coords)[:-1], True)]], tool, troch_geom='poche',
                               troch_push=50)[2], tool)
            got = T.pocket(zone, q, True)
            tips = [min(zone.exterior.coords, key=lambda p: math.dist(p, c)) for c in ((0, 0), (far, up), (far, -up))]
            self.assertLess(float(got.gap(np.array(tips)).max()), 0.3 * q.skin, more)

    def test_trop_etroit(self):
        """Un bras où l'outil n'entre pas : laissé, et dit."""
        pts = [(0, 0), (12, 0), (12, 5), (22, 5), (22, 8), (12, 8), (12, 12), (0, 12)]
        doc, s, op = job([[geom.polyline(pts, True)]], troch_geom='poche')
        tp = S.compute(doc, s, op)
        self.assertTrue(tp.moves)
        self.assertTrue([w for w in tp.warnings if 'étroit' in w], tp.warnings)
        self.assertLess(max(m.x for m in tp.moves if m.z < 0), 12.0)
        self.assertEqual(len(tp.skipped_pockets), 1)                 # montré sur le dessin
        self.assertAlmostEqual(tp.skipped_pockets[0]['area'], 30, delta=3)
        self.assertEqual(S.compute_all(doc, s)[0].warnings, S.compute_all(doc, s)[0].warnings)

    def test_rainure_et_detourage(self):
        from shapely.geometry import LineString, Polygon
        L = [(0, 0), (18, 0), (18, 12), (30, 18)]
        sq = [(0, 0), (20, 0), (20, 14), (0, 14)]
        P = Polygon(sq)
        ring = P.buffer(4 + .001, quad_segs=64).difference(P.buffer(2 - .001, quad_segs=64))
        cases = (([geom.polyline(L, False)], {}, LineString(L).buffer(1.0, quad_segs=64)),
                 ([geom.polyline(sq, True)], {}, LineString(sq + sq[:1]).buffer(1.0, quad_segs=64)),
                 ([geom.polyline(L, False)], {'troch_side': 'gauche'},
                  LineString(L).buffer(4.0, quad_segs=64).difference(LineString(L).buffer(1.99, cap_style='flat'))),
                 ([geom.polyline(sq, True)], {'troch_geom': 'detourage', 'side': 'exterieur'}, ring),
                 ([geom.polyline(sq, True)], {'troch_geom': 'detourage', 'side': 'interieur'},
                  P.buffer(-2).difference(P.buffer(-4.001))))
        for cs, k, zone in cases:
            with self.subTest(k):
                tp, *_ = self.controle(*job([cs], **k), zone)
                self.assertFalse(tp.warnings)

    def test_pontets(self):
        """Sous la hauteur des pontets, la matière reste ; au-dessus, tout passe."""
        sq = [(0, 0), (30, 0), (30, 20), (0, 20)]
        doc, s, op = job([[geom.polyline(sq, True)]], troch_geom='detourage', side='exterieur', tabs=2, tab_width=3.0,
                         tab_height=1.5)
        tp = S.compute(doc, s, op)
        t = s.tools[0]
        h = 0.05                                                     # l'axe de la rainure passe à 3 mm de la pièce
        _top, low, x0, y0 = relu(tp, t.diameter, -4.0, 200.0, 0.0)
        i = [int(round((v - y0) / h)) for v in (-3.0, 23.0)]
        j = [int(round((v - x0) / h)) for v in (-3.0, 33.0)]
        around = np.concatenate([low[i[0], j[0]:j[1]], low[i[1], j[0]:j[1]], low[i[0]:i[1], j[0]], low[i[0]:i[1], j[1]]])
        left = (~around).sum() * h
        self.assertGreater(left, 2 * 3.0 - 0.3)                      # deux pontets de 3 mm, entiers
        self.assertLess(left, 2 * 3.0 + 4.0)                         # … et pas bien plus : glissés hors des angles
        self.assertTrue(any(m.z < -4 + 1.5 - 1e-6 for m in tp.moves))

    def test_finition_prise_pres_d_un_angle(self):
        """Une finition prise juste après un angle, entre deux pontets : son arc d'entrée n'entame pas l'autre côté."""
        from types import SimpleNamespace
        from vectordrive.cam import trochoidal as T
        for far in (0.02, 0.1, 0.3):
            ends = []
            w = SimpleNamespace(em=SimpleNamespace(travel=lambda x, y: ends.append((x, y)), plunge=lambda z: None,
                                                   retract=lambda: None), s=SimpleNamespace(D=3.0),
                                arc=lambda x, y, z, cx, cy, left, fin: ends.append((x, y, cx, cy)),
                                line=lambda *p: None)
            wall = [(-5, 2), (0, 0), (10, 0), (10, 9), (-5, 9), (-5, 2)]
            T.finish_ring(w, [(far, 0), (5, 0)], False, -1.0, True, 1.2, lambda points: True, wall)
            if len(ends[0]) == 2 and len(ends) > 1 and ends[1][0] == far:
                (cx, cy), e = ends[1][2:], ends[0]
                rho = math.dist((cx, cy), e)
                self.assertGreaterEqual((2 * cx + 5 * cy) / math.sqrt(29), rho - 0.002)   # l'autre côté : 2x + 5y = 0

    def test_curseur(self):
        """Débit croissant, temps décroissant ; jamais plus que la longueur utile ni que le copeau de la fiche."""
        from vectordrive.cam import trochoidal as T
        for t in (fraise(), fraise(6.0, cut_length=20.0), fraise(3.0, cut_length=8.0)):
            last = None
            for push in range(0, 101, 5):
                op = M.Operation(kind='trochoidal', troch_geom='poche', depth=4.0, troch_push=push, tool_id=t.id)
                q = T.settings(op, t)
                self.assertFalse(q.error)
                self.assertLessEqual(q.down, t.cut_length + 1e-9)
                self.assertLessEqual(q.thick, t.feed / t.flutes / t.spindle + 1e-9)
                self.assertLessEqual(q.feed, T.THIN_MAX * t.feed + 1e-9)
                self.assertLessEqual(q.angle, T.ANGLE_MAX)
                if last is not None:
                    self.assertGreaterEqual(T.removal(q), last * (1 - 1e-3), push)
                last = T.removal(q)
        times = []
        for push in (0, 50, 100):
            doc, s, op = poche(troch_push=push)
            times.append(timing.path_seconds(S.compute(doc, s, op), s))
        self.assertEqual(times, sorted(times, reverse=True))

    def test_ae_ap_a_la_main(self):
        from vectordrive.cam import trochoidal as T
        t = fraise()
        op = M.Operation(kind='trochoidal', troch_geom='poche', depth=5.0, troch_by='mm', troch_pitch=0.3,
                         troch_down=2.0, troch_push=100)
        q = T.settings(op, t)
        self.assertEqual((q.step, q.own_step, q.own_down, q.passes_z), (0.3, True, True, 3))
        self.assertAlmostEqual(q.ap, 5 / 3)                          # passes égales
        self.assertLess(q.angle, T.settings(M.Operation(kind='trochoidal', troch_geom='poche', depth=5.0,
                                                        troch_push=100), t).angle)
        op.troch_slot, op.troch_lift = 30.0, 1.0                     # réglages du mode manuel : ne comptent pas
        self.assertEqual(vars(T.settings(op, t))['lift'], 0.0)

    def test_outil(self):
        """Longueur utile inconnue : à remplir, et c'est dit ; fraise longue ou fine : le haut du curseur tenu."""
        from vectordrive.cam import trochoidal as T
        doc, s, op = poche(tool=fraise(cut_length=0.0))
        tp = S.compute(doc, s, op)
        self.assertFalse(tp.moves)
        self.assertTrue([w for w in tp.warnings if 'longueur utile' in w], tp.warnings)
        op.troch_down = 1.0
        self.assertTrue(S.compute(doc, s, op).moves)
        self.assertEqual(T.push_most(fraise()), (100, ''))
        for tool, why in ((fraise(3.0, cut_length=20.0), 'longue'), (fraise(1.0, cut_length=3.0), 'fine')):
            most, got = T.push_most(tool)
            self.assertEqual(got, why)
            self.assertLess(most, 100)
            self.assertEqual(T.pushed(M.Operation(kind='trochoidal', troch_push=100), tool).at, most)

    def test_avances(self):
        """Coupe, retour et entrée : chacun son avance, celle que lisent les post-processeurs et le temps."""
        from vectordrive.cam import trochoidal as T
        doc, s, op = poche()
        t = s.tools[0]
        q = T.settings(op, t)
        got = {round(M.move_feed(m, op, t)) for m in S.compute(doc, s, op).moves if m.kind not in ('rapid', 'plunge')}
        self.assertLessEqual({round(q.feed), round(q.back), round(q.enter)}, got)
        self.assertGreater(q.back, q.feed)
        self.assertLessEqual(max(got), round(q.back))

    def test_liee_au_parcours_d_avant(self):
        """« Lier au parcours précédent » recoupe le parcours : l'entrée garde son avance, plus lente (les retours
        dans le vide ne sont pas gardés : l'outil y est rejoint à l'avance de coupe)."""
        from vectordrive.cam import trochoidal as T
        doc, s, op = job([[geom.polyline([(0, 0), (30, 0)], False)]], troch_push=100)
        first = copy.deepcopy(op)
        first.id, first.items, first.depth = 'avant', list(op.items), 1.0
        op.link_previous = True
        s.operations = [first, op]
        q = T.settings(op, s.tools[0])
        tp = S.compute_all(doc, s)[1]
        got = {round(M.move_feed(m, op, s.tools[0])) for m in tp.moves if m.kind not in ('rapid', 'plunge')}
        self.assertLessEqual({round(q.feed), round(q.enter)}, got)


class Manual(unittest.TestCase):

    def setUp(self):
        self.assertIn('trochoidal', M.OP_KINDS, BEFORE)

    def test_reglages(self):
        """Forme, relevage, retour, finition, entrée : chacun change le parcours comme il le dit."""
        L = [[geom.polyline([(0, 0), (24, 0)], False)]]
        K = dict(troch_mode='manuel', troch_slot=8.0, troch_pct=10.0)
        doc, s, op = job(L, **K)
        base = S.compute(doc, s, op)
        self.assertFalse(any(m.fin is True for m in base.moves))
        for k, ok in (({'troch_lift': 0.3}, lambda tp: any(abs(m.z + 3.7) < 1e-6 for m in tp.moves)),
                      ({'troch_return': 1700.0}, lambda tp: any(m.fin == M.Rate(1700.0) for m in tp.moves)),
                      ({'troch_fin_n': 2}, lambda tp: any(m.fin is True for m in tp.moves)),
                      ({'troch_slot': 10.0}, lambda tp: max(m.y for m in tp.moves if m.z < 0) > 2.9),
                      ({'troch_down': 2.0}, lambda tp: any(abs(m.z + 2) < 1e-6 for m in tp.moves)),
                      ({'troch_loop': 'cercle'}, lambda tp: len(tp.moves) != len(base.moves))):
            with self.subTest(k):
                o = copy.copy(op)
                for a, b in k.items():
                    setattr(o, a, b)
                self.assertFalse(ok(base))
                self.assertTrue(ok(S.compute(doc, s, o)))

    def test_trop_etroite(self):
        doc, s, op = job([[geom.polyline([(0, 0), (24, 0)], False)]], troch_mode='manuel', troch_slot=4.05)
        tp = S.compute(doc, s, op)
        self.assertFalse(tp.moves)
        self.assertTrue([w for w in tp.warnings if 'trop étroite' in w], tp.warnings)


class Window(unittest.TestCase):

    def setUp(self):
        self.assertIn('trochoidal', M.OP_KINDS, BEFORE)
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.clean)

    def clean(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def form(self, op, tools, doc):
        from vectordrive.ui import cam_panel
        d = cam_panel.FieldsDialog(self.w, None, op, doc=doc, tools=tools, preset='trochoidal')
        self.addCleanup(d.deleteLater)
        d.show()
        app.processEvents()
        return d

    def test_formulaire(self):
        from vectordrive.ui import trochoidal_form as F
        doc, s, op = poche()
        d = self.form(op, s.tools, doc)
        W, ui = d.widgets, d.troch
        for n in ('troch_geom', 'troch_push', 'troch_pct', 'troch_down'):
            self.assertTrue(W[n].isVisible(), n)
        for n in ('troch_slot', 'troch_side', 'troch_loop', 'troch_fin_n', 'troch_pitch'):
            self.assertFalse(W[n].isVisible(), n)
        self.assertFalse(ui.recipe_box.isVisible())
        self.assertEqual(d.board.default[0][:3], ['Outil', 'Profondeurs', 'Trochoïdal'])
        seen = []                                                    # le curseur : les résultats suivent
        for v in (0, 50, 100):
            ui.slider.setValue(v)
            app.processEvents()
            self.assertEqual(W['troch_push'].value(), v)
            seen.append(ui.info.text())
        self.assertEqual(len(set(seen)), 3)
        ui.notches['prudent'].click()
        self.assertEqual(ui.slider.value(), 0)
        self.assertFalse(ui.auto['troch_by'].isEnabled())
        W['troch_pct'].setValue(7.0)                                 # ae à la main : reste, et c'est dit
        ui.slider.setValue(80)
        app.processEvents()
        self.assertEqual(W['troch_pct'].value(), 7.0)
        self.assertIn('ae', F.results(d)[0][0])
        ui.auto['troch_by'].click()
        self.assertEqual(W['troch_pct'].value(), 0.0)
        W['troch_mode'].setCurrentIndex(W['troch_mode'].findData('manuel'))
        app.processEvents()
        self.assertFalse(W['troch_push'].isVisible())
        self.assertTrue(W['troch_slot'].isVisible() or not d.isVisible() or W['troch_geom'].currentData() == 'poche')
        self.assertTrue(ui.recipe_box.isVisible())
        self.assertTrue(F.use_recipe(d, 'pousse'))
        self.assertAlmostEqual(W['troch_pct'].value(), 15.0, 1)

    def test_molette(self):
        """Sans le clavier, la molette sur le curseur fait défiler le formulaire."""
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from vectordrive.ui.trochoidal_form import PushSlider
        w = PushSlider()
        self.addCleanup(w.deleteLater)
        w.setValue(50)
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        w.wheelEvent(ev)
        self.assertEqual(w.value(), 50)
        self.assertFalse(ev.isAccepted())

    def test_autres_operations(self):
        from vectordrive.ui import cam_panel
        self.assertIn('trochoidal', cam_panel.PRESETS)
        doc, s, op = poche()
        op.kind = 'contour'
        d = cam_panel.FieldsDialog(self.w, None, op, doc=doc, tools=s.tools, preset='decoupe')
        self.addCleanup(d.deleteLater)
        d.show()
        app.processEvents()
        self.assertFalse(any(w.isVisible() for n, w in d.widgets.items() if n in ('troch_mode', 'troch_push',
                                                                                 'troch_geom', 'troch_fin_n')))
        self.assertFalse(d.troch.info.isVisible())
        self.assertNotEqual(d.board.default[0][1], 'Profondeurs')

    def test_tutoriel(self):
        """Dans F1, dessins compris ; l'exemple s'ouvre et se calcule sans reproche."""
        from vectordrive.ui import guide, trochoidal_guide as G
        part = next(p for p in guide.parts(self.w) if p.title == G.title())
        self.assertTrue(part.lesson)
        self.assertIn('automatique', part.groups[2][0] + part.groups[1][0] + part.groups[3][0])
        for _title, rows in G.chapters():
            for name, text, pic, link in rows:
                self.assertTrue(name and text)
                self.assertTrue(not pic or pic in G.NAMES)
                self.assertIn(link, ('', 'exemple'))
        for name in ('curseur', 'finition'):
            self.assertFalse(G.picture(name).isNull())
        self.assertTrue(G.open_example(self.w))
        s = self.w.cam_panel.setup()
        self.assertEqual([o.troch_mode for o in s.operations], ['auto', 'manuel', 'manuel'])
        tp = S.compute(self.w.canvas.doc, s, s.operations[0])
        self.assertTrue(tp.moves)
        self.assertFalse(tp.warnings)

    def test_assistant(self):
        """L'assistant crée l'opération ; un réglage du mode manuel suffit à demander ce mode."""
        from vectordrive.agent.protocol import ToolError
        from vectordrive.agent.tools import ToolSet
        tools = ToolSet(self.w, extended=True)
        self.w.cam_panel.setup().tools = [fraise()]
        sh = Shape(path=geom.Path([geom.rect(0, 0, 30, 20)]), tool=0)
        self.w.canvas.doc.add(sh)
        tools.call('cam_add_operation', {'preset': 'trochoidal', 'ids': [sh.id],
                                         'settings': {'depth': 3.0, 'troch_push': 80}})
        op = self.w.cam_panel.setup().operations[-1]
        self.assertEqual((op.kind, op.troch_mode, op.troch_push), ('trochoidal', 'auto', 80))
        with self.assertRaises(ToolError):
            tools.call('cam_edit_operation', {'id': op.id, 'settings': {'troch_push': 101}})
        tools.call('cam_edit_operation', {'id': op.id, 'settings': {'troch_lift': 0.2}})
        op = self.w.cam_panel.setup().operations[-1]
        self.assertEqual((op.troch_mode, op.troch_lift), ('manuel', 0.2))


#: (nombre de mouvements, empreinte) du parcours de l'ancienne case, relevés avant ce round
ANCIEN = (21681, '0936e1f5b6872441')

if __name__ == '__main__':
    unittest.main()
