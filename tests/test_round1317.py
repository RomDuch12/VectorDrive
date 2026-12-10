"""Round rgouge (campagne du 09/12 : « invest debug improve until 4.30am then : green => pub dist commit push; ») —
justesse des parcours et des programmes, mesurée par un calcul indépendant du code vérifié (les pontets réellement
laissés le long du trajet de l'outil, l'étendue des mouvements tournés) :
- détourage à pontets : le pontet à cheval sur le départ du contour n'est plus enlevé (entrée ou sortie tangente,
  finition, pontet posé à la main sur le départ) ;
- orientation de sortie d'un quart de tour : les cycles de rectangle suivent (largeur et hauteur échangées), l'angle
  des passes d'un surfaçage est inversé par un retournement."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgouge.ini'))

import numpy as np  # noqa: E402
from shapely.geometry import Point, Polygon  # noqa: E402

from vectordrive.cam import model, post  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.cam.model import Move, Toolpath, arc_points  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

A_OUT = [(0, 0), (4, 12), (7, 12), (11, 0), (8.4, 0), (7.6, 3), (3.4, 3), (2.6, 0)]
A_IN = [(4.1, 5), (6.9, 5), (5.5, 10)]
BOX = [(0, 0), (20, 0), (20, 10), (0, 10)]
ROUND = [(10 + 6 * math.cos(math.radians(5 * k)), 10 + 6 * math.sin(math.radians(5 * k))) for k in range(72)]


def cuts(tp, step=0.05):
    """Points des mouvements de coupe sous la surface, tous les `step` mm."""
    prev = None
    for m in tp.moves:
        here = (m.x, m.y, m.z)
        if prev is not None and m.kind != 'rapid':
            pts = [prev] + (list(arc_points(prev, m, 0.002)) if m.is_arc else [here])
            for a, b in zip(pts, pts[1:]):
                n = max(1, int(math.ceil(math.dist(a, b) / step)))
                for k in range(n + 1):
                    p = tuple(a[c] + (b[c] - a[c]) * k / n for c in range(3))
                    if p[2] < -1e-9:
                        yield p
        prev = here


def contour(rings, tool, marks=None, **kw):
    """Parcours d'un détourage extérieur des contours `rings` ; `marks` : pontets posés à la main."""
    d = Document()
    d.plate = None
    sh = d.add(Shape(path=geom.Path([geom.polyline(list(r), closed=True) for r in rings]), tool=1))
    if marks:
        sh.extra['tabs_xy'] = [list(m) for m in marks]
    kw = dict(dict(depth=1.0, tab_height=0.3, tab_width=1.5, side='exterieur'), **kw)
    op = model.Operation(name='c', kind='contour', tool_id=tool.id, items=[sh.id], **kw)
    s = model.CamSetup()
    s.tools = [tool]
    s.operations = [op]
    S.clear_toolpath_cache()
    return S.compute(d, s, op)


def bridges(tp, tool, shape, depth=1.0) -> int:
    """Pontets réellement laissés autour de `shape` : le long du trajet du centre de l'outil à la cote finie, les
    tronçons que rien n'a coupés jusqu'au fond (aucun point de coupe à moins d'un rayon n'y est descendu)."""
    R = tool.diameter / 2
    ring = shape.buffer(R, 64).exterior
    pts = np.array(list(cuts(tp, 0.05)))
    n = int(ring.length / 0.1)
    up = []
    for k in range(n):
        x, y = ring.interpolate(ring.length * k / n).coords[0]
        near = pts[(pts[:, 0] - x) ** 2 + (pts[:, 1] - y) ** 2 <= (R - 0.02) ** 2]
        up.append(len(near) == 0 or float(near[:, 2].min()) > -depth + 0.05)
    return sum(1 for k in range(n) if up[k] and not up[k - 1])


def bridges_of(rings, **kw) -> int:
    tool = model.CamTool(name='Fraise 3', kind='fraise', diameter=3.0)
    return bridges(contour(rings, tool, **kw), tool, Polygon(rings[0]))


def manual_case(**kw) -> int:
    """Un pontet posé à la main là où le contour commence : combien en reste-t-il (1 attendu) ?"""
    tool = model.CamTool(name='Fraise 3', kind='fraise', diameter=3.0)
    start = next(cuts(contour([BOX], tool, **kw)))                     # le départ du contour, sans pontet
    edge = Polygon(BOX).exterior
    mark = edge.interpolate(edge.project(Point(start[0], start[1]))).coords[0]
    return bridges(contour([BOX], tool, marks=[mark], **kw), tool, Polygon(BOX))


ELL = [(0, 0), (30, 0), (30, 8), (12, 8), (12, 25), (0, 25)]
FINISH = dict(stock=0.15, finish=True)


class TestTabs(unittest.TestCase):
    """Pontets : ceux demandés tiennent la pièce jusqu'au bout — autant de pontets laissés que de pontets demandés.
    Avant, celui qui se trouvait à cheval sur le départ du contour était enlevé à la fin du tour."""

    def all_left(self, cases):
        for name, rings, kw in cases:
            self.assertEqual(bridges_of(rings, **kw), kw['tabs'], name)

    def test_with_a_tangent_entry(self):
        # l'entrée déplace le départ au milieu du plus long côté : les pontets se comptaient depuis l'ancien
        self.all_left([('lettre, entrée', [A_OUT], dict(tabs=3, lead_in=1.0)),
                       ('lettre, entrée et sortie', [A_OUT], dict(tabs=3, lead_in=1.0, lead_out=1.0)),
                       ('équerre, entrée', [ELL], dict(tabs=4, lead_in=1.0))])

    def test_with_a_finish_pass(self):
        # la finition partait d'où l'ébauche en rampe s'était arrêtée : dans un de ses pontets
        self.all_left([('rond', [ROUND], dict(tabs=2, ramp=True, **FINISH)),
                       ('rectangle', [BOX], dict(tabs=3, ramp=True, **FINISH))])

    def test_with_an_entry_and_a_finish_pass(self):
        self.all_left([('lettre trouée, un pontet', [A_OUT, A_IN], dict(tabs=1, lead_in=1.0, **FINISH)),   # avant : 0
                       ('lettre trouée', [A_OUT, A_IN], dict(tabs=4, lead_in=1.0, **FINISH)),
                       ('équerre', [ELL], dict(tabs=4, lead_in=1.0, **FINISH))])
        # les réglages qui les gardaient déjà les gardent
        self.all_left([('rectangle', [BOX], dict(tabs=3)),
                       ('rond, entrée', [ROUND], dict(tabs=2, lead_in=1.0)),
                       ('lettre, finition', [A_OUT], dict(tabs=2, **FINISH)),
                       ('rectangle, passes liées', [BOX], dict(tabs=3, ramp=True, link_passes=True, **FINISH))])

    def test_a_hand_placed_tab_on_the_start(self):
        self.assertEqual(manual_case(), 1)                             # avant : 0, la pièce n'était plus tenue
        self.assertEqual(manual_case(lead_in=1.0), 1)
        self.assertEqual(manual_case(ramp=True, **FINISH), 1)


def cycle_path(cycle, moves):
    tp = Toolpath('op', 'outil', name='p')
    tp.moves = list(moves)
    tp.cycles = [dict(cycle)]
    return tp


class TestOrientation(unittest.TestCase):
    """Orientation de sortie : les cycles de rectangle décrivent le rectangle que les mouvements usinent."""
    RECT = (0.0, 0.0, 100.0, 50.0)
    #: un rectangle de 20 × 10 centré en (20, 10) : ses quatre coins
    CORNERS = [Move('feed', 10.0, 5.0, -1.0), Move('feed', 30.0, 5.0, -1.0), Move('feed', 30.0, 15.0, -1.0),
               Move('feed', 10.0, 15.0, -1.0)]

    def test_quarter_turns_swap_width_and_height(self):
        for kind in ('poche_rectangle', 'decoupe_rectangle', 'surfacage_rectangle'):
            tp = cycle_path({'kind': kind, 'x': 20.0, 'y': 10.0, 'width': 20.0, 'height': 10.0, 'angle': 0.0},
                            self.CORNERS)
            for how in post.ORIENTATIONS:
                out = post.oriented([tp], how, self.RECT)[0][0]
                xs, ys = [m.x for m in out.moves], [m.y for m in out.moves]
                c = out.cycles[0]
                self.assertAlmostEqual(c['width'], max(xs) - min(xs), 6, f'{kind} {how}')
                self.assertAlmostEqual(c['height'], max(ys) - min(ys), 6, f'{kind} {how}')
                self.assertAlmostEqual(c['x'], (max(xs) + min(xs)) / 2, 6, f'{kind} {how}')
                self.assertAlmostEqual(c['y'], (max(ys) + min(ys)) / 2, 6, f'{kind} {how}')
            self.assertEqual((tp.cycles[0]['width'], tp.cycles[0]['height']), (20.0, 10.0))     # la source intacte

    def test_a_computed_pocket(self):
        d = Document()
        d.plate = None
        sh = d.add(Shape(path=geom.Path([geom.polyline([(10, 5), (30, 5), (30, 15), (10, 15)], closed=True)]),
                         tool=1))
        tool = model.CamTool(name='Fraise 1', kind='fraise', diameter=1.0)
        op = model.Operation(name='poche', kind='poche', tool_id=tool.id, items=[sh.id], depth=0.5)
        s = model.CamSetup()
        s.tools, s.operations = [tool], [op]
        S.clear_toolpath_cache()
        tp = S.compute(d, s, op)
        self.assertEqual(tp.cycles[0]['kind'], 'poche_rectangle')
        out = post.oriented([tp], 'r90h', self.RECT)[0][0]
        low = [m for m in out.moves if m.z < 0]
        wide = max(m.x for m in low) - min(m.x for m in low)
        high = max(m.y for m in low) - min(m.y for m in low)
        self.assertLess(wide, high)                                    # couchée dans le dessin, debout une fois tournée
        self.assertEqual((out.cycles[0]['width'], out.cycles[0]['height']), (10, 20))

    def test_a_flipped_plate_reverses_the_facing_angle(self):
        tp = cycle_path({'kind': 'surfacage_rectangle', 'x': 20.0, 'y': 10.0, 'width': 20.0, 'height': 10.0,
                         'angle': 30.0}, self.CORNERS)
        for how in post.ORIENTATIONS:
            c = post.oriented([tp], how, self.RECT)[0][0].cycles[0]
            self.assertEqual(c['angle'], -30.0 if how in post.MIRRORS else 30.0, how)
        self.assertEqual(tp.cycles[0]['angle'], 30.0)


if __name__ == '__main__':
    unittest.main()
