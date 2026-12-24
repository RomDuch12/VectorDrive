"""Round « dparc » (24/12) : défauts de la FAO vus par le résultat — parcours inversé, cycles machine infidèles, découpe
sur ligne commune, dégagements d'une opération liée au-dessus d'un brut, descentes de la ligne médiane, finition d'un
détourage trochoïdal. La sûreté est relue sur les seuls mouvements : une carte de hauteurs que l'outil creuse."""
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

from vectordrive.cam import edit, model as M, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402


def job(contours, tools, ops, stock=0.0):
    """(dessin, réglage) : un objet par contour ; `tools` : [réglages d'outil] ; `ops` : [(rang d'outil, réglages)]."""
    doc = Document()
    doc.plate = Plate(x=-20, y=-20, width=100, height=80, thickness=20)
    for c in contours:
        doc.add(Shape(path=geom.Path([c])))
    ids = [it.id for it in doc.layers[0].items]
    s = M.CamSetup()
    s.tools = [M.CamTool(**{**dict(name=f'T{i}', number=i + 1, kind='fraise', diameter=4.0, cut_length=20.0, feed=900.0,
                                   plunge=200.0, spindle=12000.0, step_down=1.0, flutes=2), **t})
               for i, t in enumerate(tools)]
    s.operations = [M.Operation(**{**dict(name=f'O{i}', tool_id=s.tools[k].id, items=ids, depth=2.0), **o})
                    for i, (k, o) in enumerate(ops)]
    if stock:
        s.stock2d = {'kind': 'plaque', 'top': stock}
    return doc, s


def compute(*a, **k):
    doc, s = job(*a, **k)
    return S.compute_all(doc, s), s


def steps(moves, ds=0.1):
    """(genre, départ, arrivée) par petits bouts, arcs compris."""
    prev = moves[0]
    for m in moves[1:]:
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
        for p in pts:
            yield m.kind, a, p
            a = p
        prev = m


def rapid_depth(moves, radius, top=0.0, box=(-10, -10, 60, 40), res=0.2):
    """La plus grande épaisseur de matière traversée par un rapide (brut plat à `top`)."""
    X, Y = np.meshgrid(np.arange(box[0], box[2], res), np.arange(box[1], box[3], res))
    H, worst = np.full(X.shape, float(top)), 0.0
    for kind, _a, p in steps(moves):
        if p[2] >= top:
            continue
        near = np.hypot(X - p[0], Y - p[1]) <= radius - (res if kind == 'rapid' else 0.0)
        if kind == 'rapid' and near.any():
            worst = max(worst, float((H[near] - p[2]).max()))
        H[near] = np.minimum(H[near], p[2])
    return worst


CARRE = geom.rect(0, 0, 20, 10)


class Reversed(unittest.TestCase):
    def test_no_rapid_into_the_material(self):
        for kind in ('contour', 'poche'):
            (tp,), _s = compute([CARRE], [{}], [(0, dict(kind=kind))])
            self.assertLess(rapid_depth(tp.moves, 2.0), 0.01)
            back = edit.reversed_toolpath(tp)
            self.assertLess(rapid_depth(back.moves, 2.0), 0.01,
                            f'{kind} : avant, l’outil descendait en rapide au fond, en pleine matière')
            self.assertTrue(any(m.kind == 'plunge' and m.z < 0 for m in back.moves))
            self.assertEqual(back.moves[-1].z, tp.moves[0].z)
            self.assertAlmostEqual(back.lengths()[0], tp.lengths()[0], delta=6.0)

    def test_machine_cycle_would_ignore_it(self):
        (tp,), _s = compute([CARRE], [{}], [(0, dict(kind='contour'))])
        self.assertTrue(tp.cycles)
        self.assertEqual(edit.reversed_toolpath(tp).cycles, [], 'avant : le cycle, dans le sens d’origine, était écrit')
        self.assertTrue(tp.cycles)                                           # l'original n'est pas touché

    def test_first_pass_at_full_depth_is_said(self):
        (tp,), _s = compute([CARRE], [{}], [(0, dict(kind='contour', depth=3.0))])
        back = edit.reversed_toolpath(tp)
        self.assertIn(edit.FULL_DEPTH, back.warnings)
        self.assertNotIn(edit.FULL_DEPTH, edit.reversed_toolpath(back).warnings)      # remis à l'endroit
        (one,), _s = compute([CARRE], [{}], [(0, dict(kind='contour', depth=1.0))])
        self.assertNotIn(edit.FULL_DEPTH, edit.reversed_toolpath(one).warnings)       # une seule passe : rien à dire

    def test_holes_in_the_other_order_drilled_the_same(self):
        holes = [geom.circle((x, 5), 2.0) for x in (0, 12, 24)]
        (tp,), _s = compute(holes, [dict(kind='foret')], [(0, dict(kind='percage', depth=6.0, step_down=2.0))])
        back = edit.reversed_toolpath(tp)

        def order(t):
            return list(dict.fromkeys(round(m.x, 3) for m in t.moves))

        def one(t, x):
            return [(m.kind, m.z) for m in t.moves if abs(m.x - x) < 1e-6]
        self.assertEqual(len(order(tp)), 3)
        self.assertEqual(order(back), order(tp)[::-1])
        self.assertEqual(one(back, 12.0), one(tp, 12.0), 'avant : descente au fond en rapide')

    def test_recomputed_operation_stays_reversed(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        sh = Shape(path=geom.Path([CARRE]))
        w.canvas.doc.add(sh)
        cp = w.cam_panel
        s = cp.setup()
        s.tools = [M.CamTool(name='T', kind='fraise', diameter=4.0, number=1)]
        s.operations = [M.Operation(name='A', kind='contour', tool_id=s.tools[0].id, items=[sh.id], depth=2.0)]
        cp.save(s)
        cp.compute_op(cp.setup().operations[0])
        first = [(m.x, m.y) for m in cp.toolpaths[0].moves]
        cp.paths.setCurrentRow(0)
        cp.reverse_path()
        turned = [(m.kind, m.x, m.y, m.z) for m in cp.toolpaths[0].moves]
        got = cp.compute_op(cp.setup().operations[0])                        # ⟳, ou son formulaire validé
        self.assertTrue(getattr(cp.toolpaths[0], 'reversed', False), 'avant : remis à l’endroit sans le dire')
        self.assertIs(got, cp.toolpaths[0])
        self.assertEqual([(m.kind, m.x, m.y, m.z) for m in got.moves], turned)
        cp.paths.setCurrentRow(0)
        cp.reverse_path()                                                    # à l'endroit : il y reste
        cp.compute_op(cp.setup().operations[0])
        self.assertFalse(getattr(cp.toolpaths[0], 'reversed', False))
        self.assertEqual([(m.x, m.y) for m in cp.toolpaths[0].moves], first)

    def test_session_from_before(self):
        (tp,), s = compute([CARRE], [{}], [(0, dict(kind='contour'))])
        old = edit.reversed_toolpath(tp)
        old.moves = [M.Move('rapid', 0, 0, 2.0), M.Move('rapid', 0, 0, -2.0), M.Move('feed', 9, 0, -2.0)]
        old.reversed = True
        self.assertEqual(S.old_paths(s, [old]), {tp.op_id})                  # à refaire avant d'écrire
        new = edit.reversed_toolpath(tp)
        new.reversed = True
        self.assertEqual(S.old_paths(s, [new, tp]), set())


class MachineCycles(unittest.TestCase):
    """Un cycle ne connaît que sa forme : écrit seulement s'il usine ce que montre le parcours."""

    def cycles(self, shapes, marks=None, **o):
        doc, s = job(shapes, [{}], [(0, o)])
        if marks:
            doc.layers[0].items[0].extra['tabs_xy'] = marks
        return S.compute_all(doc, s)[0].cycles

    def test_close_parts(self):
        near, far = geom.rect(23, 0, 20, 10), geom.rect(24.5, 0, 20, 10)
        o = dict(kind='contour', side='exterieur')
        self.assertEqual(self.cycles([CARRE, near], **o), [], 'avant : chaque cycle entamait la pièce voisine')
        self.assertEqual(len(self.cycles([CARRE, far], **o)), 2)
        self.assertEqual(self.cycles([CARRE, far], common_line=True, **o), [])
        self.assertEqual(len(self.cycles([CARRE, near], kind='contour', side='interieur')), 2)

    def test_shape_smaller_than_the_tool(self):
        for small in (geom.rect(30, 0, 3, 3), geom.circle((32, 5), 1.5)):
            for o in (dict(kind='poche'), dict(kind='contour', side='interieur')):
                self.assertEqual(self.cycles([CARRE, small], **o), [],
                                 'avant : le cycle de la forme où l’outil n’entre pas était écrit')
        self.assertEqual(len(self.cycles([CARRE, geom.rect(30, 0, 6, 6)], kind='poche')), 2)

    def test_tabs_set_by_hand(self):
        o = dict(kind='contour', side='exterieur', tab_height=0.5, tab_width=2.0)
        self.assertEqual(self.cycles([CARRE], marks=[[10, 0]], **o), [], 'avant : pontets oubliés, pièce libérée')
        self.assertEqual(len(self.cycles([CARRE], **o)), 1)


class CommonLine(unittest.TestCase):
    def run_op(self, gap, **o):
        (tp,), _s = compute([CARRE, geom.rect(20 + gap, 0, 20, 10)], [{}],
                            [(0, {**dict(kind='contour', side='exterieur', common_line=True), **o})])
        return tp

    def test_neighbour_is_not_cut(self):
        tp = self.run_op(3.0)

        def inside(x0):                                                      # le centre à moins d'un rayon de la pièce
            return min(math.hypot(max(x0 - p[0], 0, p[0] - x0 - 20), max(-p[1], 0, p[1] - 10))
                       for kind, _a, p in steps(tp.moves) if kind != 'rapid' and p[2] < 0)
        self.assertGreater(min(inside(0), inside(23)), 2.0 - 0.03, 'avant : 1 mm dans la pièce voisine')
        self.assertTrue(any('non coupés entre elles' in w for w in tp.warnings))

    def test_one_diameter_apart_as_before(self):
        tp = self.run_op(4.0)
        self.assertFalse(any('non coupés' in w for w in tp.warnings))
        self.assertTrue(any(abs(p[0] - 22) < 1e-6 and 4 < p[1] < 6 for k, _a, p in steps(tp.moves) if k == 'feed'))

    def test_tabs_on_the_open_piece_too(self):
        tp = self.run_op(4.0, tabs=2, tab_height=0.5, tab_width=2.0)
        up = [p for k, _a, p in steps(tp.moves) if k == 'feed' and abs(p[2] + 1.5) < 1e-6]
        self.assertTrue(any(p[0] < 21 for p in up))
        self.assertTrue(any(p[0] > 23 for p in up), 'avant : la seconde pièce sans aucun pontet')

    def test_what_is_not_done_is_said(self):
        tp = self.run_op(4.4, stock=0.2, finish=True)
        self.assertTrue(any('pas de passe de finition' in w for w in tp.warnings),
                        'avant : surépaisseur laissée sans rien dire')
        tp = self.run_op(3.0, lead_in=1.0)
        self.assertTrue(any('sans effet' in w for w in tp.warnings))
        self.assertTrue(any('trop proche' in w for w in tp.warnings), 'avant : pièces non séparées, sans rien dire')


class LinkedAboveTheStock(unittest.TestCase):
    def test_rapids_stay_above(self):
        cone = dict(kind='conique', angle=60.0, tip=0.2, diameter=6.0)
        for tool, o in ((cone, dict(kind='vcarve', vcarve_mode='axe', depth=1.0)),
                        (cone, dict(kind='chanfrein_bord', depth=0.4)),
                        (dict(diameter=2.0), dict(kind='taraudage', depth=4.0, thread='M5'))):
            shapes = [geom.circle((10, 5), 2.1)] if o['kind'] == 'taraudage' else [CARRE]
            tps, s = compute(shapes, [dict(diameter=1.0), tool], [(0, dict(kind='gravure', depth=0.2, side='sur')),
                                                                 (1, dict(link_previous=True, **o))], stock=1.0)
            tp = tps[1]
            self.assertTrue(tp.moves, o['kind'])
            low = min(m.z for m in tp.moves if m.kind == 'rapid')
            op = s.operations[1]
            self.assertGreaterEqual(low, 1.0 + op.clear_z - 1e-9, f'{o["kind"]} : avant, rapide à {op.clear_z:g} mm '
                                                                  'dans un brut qui monte à 1 mm')


class MedianLine(unittest.TestCase):
    def test_descends_at_the_plunge_feed(self):
        star = geom.polyline([(0, 0), (12, 3), (24, 0), (20, 8), (24, 16), (12, 13), (0, 16), (4, 8)], True)
        cone = dict(kind='conique', angle=60.0, tip=0.2, diameter=6.0)
        downs = 0
        for mode in ('axe', 'axe_ar'):
            (tp,), _s = compute([star], [cone], [(0, dict(kind='vcarve', vcarve_mode=mode, vcarve_step=0.4,
                                                         depth=2.0))])
            for a, b in zip(tp.moves, tp.moves[1:]):
                if math.hypot(b.x - a.x, b.y - a.y) < 1e-3 and b.z < a.z - 1e-6 and a.z < 0:
                    downs += 1
                    self.assertEqual(b.kind, 'plunge', 'avant : à l’avance de coupe, en pleine matière')
        self.assertGreater(downs, 0)


class TrochoidalFinish(unittest.TestCase):
    def cut(self, shapes, D, **o):
        (tp,), _s = compute(shapes, [dict(diameter=D)], [(0, {**dict(
            kind='trochoidal', depth=3.0, troch_mode='manuel', troch_geom='detourage', troch_by='pct', troch_pct=20,
            troch_fin_n=1), **o})])
        return tp

    def test_never_through_what_the_loops_left(self):
        """Un étranglement plus étroit que la rainure : la finition le traversait à pleine profondeur."""
        neck = geom.polyline([(0, 0), (20, 0), (20, 7), (32, 7), (32, 0), (52, 0), (52, 14), (32, 14), (32, 9.4),
                              (20, 9.4), (20, 14), (0, 14)], True)
        tp = self.cut([neck], 2.0, side='interieur')
        self.assertTrue(any('trop étroit' in w for w in tp.warnings))
        fin, rough, at = [], [], tp.moves[0]
        for m in tp.moves[1:]:
            (fin if m.fin is True else rough).extend(p for k, _a, p in steps([at, m]) if k != 'rapid' and p[2] < 0)
            at = m
        R = np.array([p[:2] for p in rough])
        far = max(float(np.hypot(*(R - p[:2]).T).min()) for p in fin)
        self.assertLess(far, 0.3, 'avant : la finition ouvrait la matière elle-même, à plein diamètre')
        for x in (10, 42):                                                   # chaque chambre a sa finition
            self.assertTrue(any(abs(p[0] - x) < 1 and abs(p[1] - 1) < 0.01 for p in fin), x)

    def test_not_chopped_between_tabs(self):
        tp = self.cut([geom.rect(0, 0, 16, 12)], 4.0, side='exterieur', tabs=2, tab_height=1.0, tab_width=2.0)
        n = sum(1 for a, b in zip(tp.moves, tp.moves[1:]) if b.fin is True and a.fin is not True)
        self.assertLessEqual(n, 4, 'avant : 77 morceaux, une descente et une remontée à chaque crête de boucle')
        self.assertGreaterEqual(n, 2)


if __name__ == '__main__':
    unittest.main()
