"""Round « vrapide » (27/12, « invest debug rust improve ») : les commandes qui ne répondaient plus sur un gros dessin,
sans rien changer aux résultats. Retirer les boucles sans tout recroiser à chaque tour (`trim.LoopHunt`), la longueur
d'une courbe et le contrôle des côtés droits par le moteur natif, Diviser (Pathfinder) par un index, les tirets au bon
segment du premier coup ; et une vingtaine de commandes calculées hors du fil de l'interface, avec Annuler.
Les essais comparent aux calculs d'avant, gardés dans les replis Python ou recopiés ici."""
import copy
import math
import os
import pathlib
import random
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vrapide.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402
from shapely.geometry import GeometryCollection, MultiPolygon, box  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import (dims, equation, fitcurve, forms, geom, intersect, linetypes, parallel,  # noqa: E402
                              pathfinder, purge, texte_native, trim)
from vectordrive.core.document import Document, Group, Shape  # noqa: E402
from vectordrive.core.geom import Conic, Contour, Cubic, Line, Path  # noqa: E402
from vectordrive.ui import progress as UP  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]


# --- retirer les boucles ------------------------------------------------------------------------------------
def old_remove_loops(contour, max_len=math.inf, by='longueur', removed=None) -> Contour:
    """`parallel.remove_loops` d'avant : tous les croisements refaits, toutes les boucles mesurées, à chaque tour."""
    piece, size_of = trim.piece, parallel._loop_size
    c = contour.close() if contour.closed else contour
    for _ in range(2000):
        pairs = trim.self_crossings(c)
        if not pairs:
            break
        best = None
        for ga, gb in pairs:
            size = size_of(piece(c, ga, gb), by)
            if c.closed:
                other = size_of(piece(c, gb, ga), by)
                if other < size:
                    size, ga, gb = other, gb, ga
            if best is None or size < best[0]:
                best = (size, ga, gb)
        size, ga, gb = best
        if size > max_len:
            break
        loop = piece(c, ga, gb)
        if removed is not None and loop.segments:
            removed.append(Contour(loop.segments, True))
        if c.closed:
            c = Contour(piece(c, gb, ga).segments, True)
        else:
            n = float(len(c.segments))
            a = piece(c, 0.0, ga).segments if ga > 1e-12 else []
            b = piece(c, gb, n).segments if gb < n - 1e-12 else []
            if a and b:
                b[0] = parallel._with_start(b[0], a[-1].end)
            c = Contour(a + b, False)
    return c


def scrawl(rnd) -> Contour:
    """Un tracé qui se recoupe : droites, cubiques et coniques mêlées, sur une grille ou non."""
    n, side, grid = rnd.randint(4, 14), rnd.choice((5, 20, 60)), rnd.random() < .3
    pts = [(float(rnd.randint(0, 6)), float(rnd.randint(0, 6))) if grid
           else (rnd.uniform(0, side), rnd.uniform(0, side)) for _ in range(n)]
    closed = rnd.random() < .5
    segs = []
    for a, b in list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if closed else []):
        if a == b:
            continue
        d, q = math.dist(a, b), rnd.random()

        def side_point():
            return (a[0] + b[0]) / 2 + rnd.gauss(0, d), (a[1] + b[1]) / 2 + rnd.gauss(0, d)
        if grid or q < .3:
            segs.append(Line(a, b))
        elif q < .7:
            segs.append(Cubic(a, side_point(), side_point(), b))
        else:
            segs.append(Conic(a, side_point(), b, rnd.uniform(.2, .99)))
    return Contour(segs, closed)


def spiro(lines: int = 1) -> Path:
    return equation.guilloche(equation.GuillocheSpec(kind='spiro', lines=lines, big=50.0, small=17.0, pen=30.0))


class Boucles(unittest.TestCase):
    def test_same_curve_same_loops(self):
        """Contours tirés au sort : le même tracé et les mêmes boucles, au bit près."""
        count = 0
        for seed in range(70):
            rnd = random.Random(seed)
            c, by, limit = scrawl(rnd), rnd.choice(('longueur', 'encombrement')), rnd.choice((math.inf, math.inf, 20.0))
            got, want = [], []
            self.assertEqual(repr(parallel.remove_loops(c, limit, by, got)),
                             repr(old_remove_loops(c, limit, by, want)), seed)
            self.assertEqual(repr(got), repr(want), seed)
            count += len(want)
        self.assertGreater(count, 100)

    def test_same_crossings_each_turn(self):
        """Les croisements gardés d'un tour à l'autre : ceux de `self_crossings`."""
        for seed in range(40):
            c, hunt = scrawl(random.Random(seed)), trim.LoopHunt()
            for _ in range(6):
                pairs = trim.self_crossings(c)
                self.assertEqual(hunt.crossings(c), pairs, seed)
                if not pairs:
                    break
                n = float(len(c.segments))
                c = Contour(trim.piece(c, 0.0, pairs[0][0]).segments + trim.piece(c, pairs[0][1], n).segments, c.closed)

    def test_a_spirograph_is_not_crossed_again_each_turn(self):
        """Un spirographe : une boucle par croisement. Le travail ne se refait pas à chaque tour."""
        c = spiro().contours[0]
        crossings = len(trim.self_crossings(c))
        self.assertGreater(crossings, 30)
        for remove in (parallel.remove_loops, intersect.remove_loops):
            with mock.patch.object(trim, '_refined', side_effect=trim._refined) as refined, \
                    mock.patch.object(trim, 'self_crossings', side_effect=trim.self_crossings) as whole:
                remove(c)
            self.assertLess(refined.call_count, 12 * crossings, remove.__module__)       # avant : croisements × tours
            self.assertLess(whole.call_count, 5, remove.__module__)


# --- moteur natif -------------------------------------------------------------------------------------------
class Natif(unittest.TestCase):
    def setUp(self):
        if texte_native.NATIVE is None:
            self.skipTest('moteur natif absent')

    def test_length_of_one_curve_to_the_last_bit(self):
        rnd = random.Random(5)
        segs = []
        for _ in range(500):
            e = 10 ** rnd.uniform(-4, 4)
            p = [(rnd.uniform(-1, 1) * e, rnd.uniform(-1, 1) * e) for _ in range(4)]
            if rnd.random() < .1:
                p[1] = p[0]
            segs.append(Cubic(*p) if rnd.random() < .6 else Conic(*p[:3], rnd.choice((rnd.uniform(.05, 5), 1.0, .5))))
        segs += geom.ellipse((3.0, 4.0), 20.0, 7.0).segments + geom.circle((3.0, 4.0), 20.0).segments
        segs.append(Cubic(*[(1.0, 2.0)] * 4))
        got = [s.length() for s in segs]
        self.assertIsNotNone(texte_native.length(0.0, 0.0, 1.0, 2.0, 3.0, 2.0, 4.0, 0.0))
        with mock.patch.object(texte_native, 'NATIVE', None):
            self.assertIsNone(texte_native.length(0.0, 0.0, 1.0, 2.0, 3.0, 2.0, 4.0, 0.0))
            want = [s.length() for s in segs]
        self.assertEqual([v.hex() for v in got], [v.hex() for v in want])

    def test_out_of_the_ordinary_numbers_stay_in_python(self):
        self.assertIsNone(texte_native.length(0.0, 0.0, 1.0, 2.0, 3.0, math.inf, 4.0, 0.0))
        self.assertIsNone(texte_native.length(0.0, 0.0, 1.0))
        self.assertIsNone(texte_native.length('a', 0.0, 1.0, 2.0, 3.0, 2.0, 4.0, 0.0))

    def fitted(self, rnd) -> tuple:
        """Une ligne (courbe, zigzag, ou courbe et long côté droit) et les Bézier ajustées dessus."""
        m, r = rnd.choice((5, 12, 40, 200)), 10 ** rnd.uniform(-1, 2.2)
        t = np.linspace(0, rnd.uniform(1, 9), m)
        P = np.column_stack([r * np.cos(t) + r * .2 * np.cos(rnd.uniform(2, 9) * t), r * np.sin(t)])
        q = rnd.random()
        if q < .3:
            P = np.cumsum([[rnd.gauss(0, r / 20), rnd.gauss(0, r / 20)] for _ in range(m)], axis=0)
        elif q < .7:
            P[rnd.randrange(1, m):] += [rnd.uniform(-3, 3) * r, rnd.uniform(0, 3) * r]
        P = np.array(fitcurve._clean([tuple(map(float, x)) for x in P]))
        tol = rnd.choice((.3, .05, .01, .002))
        return P, tol, fitcurve.fit_segments(P, fitcurve._unit(P[1] - P[0]), fitcurve._unit(P[-2] - P[-1]), tol)

    def test_straight_sides_same_answer(self):
        seen = {True: 0, False: 0}
        for seed in range(150):
            P, tol, segs = self.fitted(random.Random(seed))
            limit = max(2 * tol, fitcurve.BULGE)
            native = texte_native.holds(P, segs, fitcurve._CHECKED_BY, limit)
            got = fitcurve._held(P, segs, tol)
            with mock.patch.object(texte_native, 'holds', return_value=False):
                want = fitcurve._held(P, segs, tol)
            self.assertEqual(repr(got), repr(want), seed)
            self.assertEqual(native, want == segs, seed)
            seen[native] += 1
        self.assertGreater(min(seen.values()), 20, seen)

    def test_nothing_to_straighten_nothing_in_python(self):
        t = np.linspace(0, 6, 400)
        P = np.column_stack([20 * np.cos(t), 20 * np.sin(t)])
        segs = fitcurve.fit_segments(P, fitcurve._unit(P[1] - P[0]), fitcurve._unit(P[-2] - P[-1]), .3)
        with mock.patch.object(fitcurve, '_bulging', side_effect=AssertionError('en Python')):
            self.assertIs(fitcurve._held(P, segs, .3), segs)


# --- calculs repris -----------------------------------------------------------------------------------------
class Calculs(unittest.TestCase):
    def test_divide_same_pieces_same_tools(self):
        """Pathfinder › Diviser : la plus haute des formes qui couvrent la pièce, sans les essayer toutes."""
        from shapely.geometry.base import BaseGeometry

        from vectordrive.core.pathops import _to_shapely
        for seed in range(12):
            rnd = random.Random(seed)
            items = []
            for k in range(rnd.randint(2, 14)):
                x, y, s = rnd.uniform(0, 30), rnd.uniform(0, 30), rnd.uniform(1, 25)
                c = [geom.circle((x, y), s / 2), geom.rect(x, y, s, s / 2), geom.rect(round(x), round(y), 5, 5)][k % 3]
                holes = [geom.circle((x, y), s / 5)] if k % 3 == 0 else []
                items.append((Path([c, *holes]), k % 5))
            regs = [(_to_shapely(p), t) for p, t in items]
            with mock.patch.object(BaseGeometry, 'contains', side_effect=AssertionError('une à une')):
                got = pathfinder._faces(items)
            self.assertGreater(len(got), 1)
            for f, tool in got:                          # la règle d'avant, pièce par pièce
                pt = f.representative_point()
                self.assertEqual(tool, next(t for g, t in reversed(regs) if g.contains(pt)), seed)
            whole = sum(f.area for f, _t in got)
            import shapely
            self.assertAlmostEqual(whole, shapely.union_all([g for g, _t in regs]).area, 6)

    def test_dashes_cut_at_the_right_segment(self):
        """Un tiret ne regarde que les segments qu'il touche ; mêmes tirets qu'en les parcourant tous."""
        rnd = random.Random(4)
        for n in (2, 9, 60):
            pts = [(rnd.uniform(0, 40), rnd.uniform(0, 40)) for _ in range(n)]
            pts.insert(1, pts[0])                        # un segment nul
            c = Contour([Line(a, b) for a, b in zip(pts, pts[1:])] + geom.circle((90.0, 0.0), 6.0).segments, False)
            w = linetypes._Walker(list(c.segments))
            for _ in range(200):
                s0 = rnd.choice((rnd.uniform(0, w.total), rnd.choice(w.starts)))
                s1 = min(w.total, s0 + rnd.uniform(0, w.total / 3))
                i = 0
                while i + 1 < len(w.segs) and w.starts[i + 1] <= s0:
                    i += 1
                self.assertEqual(w._index(s0), i)
                want = []
                for k, seg in enumerate(w.segs):
                    a, length = w.starts[k], w.lengths[k]
                    lo, hi = max(s0, a), min(s1, a + length)
                    if hi - lo <= 1e-9 or length <= 1e-15:
                        continue
                    t0, t1 = w.t_at(k, lo - a), w.t_at(k, hi - a)
                    if t1 - t0 > 1e-12:
                        want.append(trim.sub_segment(seg, t0, t1))
                got = w.piece(s0, s1)
                self.assertEqual(got.segments if got else [], want)

    def test_purge_counted_without_copying_the_drawing(self):
        doc = Document()
        empty = Shape(path=Path([]))
        doc.layers[0].items = [Shape(path=Path([geom.circle((0, 0), 5.0)])), copy.deepcopy(empty),
                               Group(children=[copy.deepcopy(empty), Group(children=[])]),
                               Group(children=[Shape(path=Path([geom.rect(0, 0, 5, 5)])), copy.deepcopy(empty)])]
        for items in ([], [copy.deepcopy(empty)], [Shape(path=Path([geom.rect(0, 0, 5, 5)]))]):
            layer = copy.deepcopy(doc.layers[0])
            layer.items = items
            doc.layers.append(layer)
        was = repr(doc.layers)
        with mock.patch.object(copy, 'deepcopy', side_effect=AssertionError('copié')):
            counts = purge.count(doc)
        self.assertEqual(repr(doc.layers), was)
        self.assertEqual(counts, purge.purge(copy.deepcopy(doc)))
        self.assertEqual(counts['calques'], 2)
        self.assertGreater(counts['objets'], 2)
        self.assertEqual(counts['groupes'], 2)
        alone = Document()                               # le dernier calque reste, même vide
        self.assertEqual(purge.count(alone), purge.purge(copy.deepcopy(alone)))

    def test_quick_dimensions_same_points(self):
        rnd = random.Random(8)
        pts = [(rnd.choice((rnd.uniform(0, 50), float(rnd.randint(0, 9)))), rnd.uniform(0, 50) + k * 1e-7)
               for k in range(120)]
        got = [(d.kind, [tuple(p) for p in d.points]) for d in dims.quick(pts, (0, 0, 50, 50))]
        want = []
        for axis, kind in ((0, 'horizontale'), (1, 'verticale')):
            vals = sorted({round(p[axis], 6) for p in pts})
            ref = [min(pts, key=lambda p, v=v: abs(p[axis] - v)) for v in vals]
            want += [(kind, [a, b]) for a, b in zip(ref, ref[1:])]
        self.assertEqual(got, want)


# --- commandes hors du fil de l'interface -------------------------------------------------------------------
def disc(x=0.0, y=0.0, r=8.0) -> Shape:
    return Shape(path=Path([geom.circle((x, y), r)]))


def wave(y=0.0) -> Shape:
    return Shape(path=Path([Contour([Cubic((0.0, y), (15.0, y + 20.0), (30.0, y - 20.0), (45.0, y))], False)]))


class Volumes(unittest.TestCase):
    """Des dizaines de trous : une soustraction, pas une par trou (chacune relisait tout le volume)."""

    def setUp(self):
        from vectordrive.core import solids
        try:
            self.plate = solids.box(0, 0, 0, 90, 40, 12.3)
        except solids.SolidError as ex:
            self.skipTest(str(ex))
        self.S = solids

    def same(self, a, b):
        """Le même volume : ce qui dépasse de l'un ou de l'autre fait moins de 0,02 µm d'épaisseur en moyenne."""
        A, B = a.manifold(), b.manifold()
        self.assertLess(abs((A - B).volume()) + abs((B - A).volume()), 2e-5 * a.area())
        for p, q in zip(a.bounds(), b.bounds()):
            self.assertAlmostEqual(p, q, 4)

    def test_same_volume_in_one_cut(self):
        S = self.S
        spots = [(12.0 + 9 * (i % 7), 10.0 + 9 * (i // 7)) for i in range(14)] + [(14.0, 11.0)]      # (deux se coupent)
        for one, many, args in ((S.tapped_hole, S.tapped_holes, ('M5', 8.0, False, True)),
                                (S.hole, S.holes, (5.0, None, 'fraise')), (S.hole, S.holes, (4.0, 7.0, 'lame', True))):
            s = self.plate
            for x, y in spots:
                s = one(s, x, y, *args[:3], left=True) if one is S.tapped_hole else one(s, x, y, *args)
            with mock.patch.object(S.Solid, 'from_manifold', wraps=S.Solid.from_manifold) as read:
                got = many(self.plate, [(x, y, *args) for x, y in spots])
            self.same(s, got)
            self.assertEqual((got.name, got.color), (self.plate.name, self.plate.color))
            if one is S.hole:
                self.assertEqual(read.call_count, 1)

    def test_a_cut_that_lowers_the_top(self):
        """Le premier perçage emporte tout le dessus : le suivant part du dessus qui reste, comme un par un."""
        S = self.S
        step = S.boolean('union', [self.plate, S.cylinder(20.0, 20.0, 5.0, 6.0, 20.0)])
        jobs = [(20.0, 20.0, 20.0, 10.0), (60.0, 20.0, 5.0, 4.0)]
        one = S.hole(S.hole(step, *jobs[0]), *jobs[1])
        self.assertLess(one.bounds()[5], step.bounds()[5] - 1)
        got = S.holes(step, jobs)
        self.assertEqual((got.verts.tobytes(), got.tris.tobytes()), (one.verts.tobytes(), one.tris.tobytes()))

    def test_nothing_left_is_refused(self):
        with self.assertRaises(self.S.SolidError):
            self.S.holes(self.plate, [(20.0, 20.0, 120.0), (70.0, 20.0, 120.0)])


class Fenetre(unittest.TestCase):
    """Chaque commande : son calcul dans le fil de calcul (la fenêtre répond) ; annulé, le dessin n'a pas changé."""

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close)
        self.folder = pathlib.Path(tempfile.mkdtemp())
        box = mock.patch.object(QMessageBox, 'information')
        self.said = box.start()
        self.addCleanup(box.stop)

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()

    def new(self, *items) -> list:
        doc = Document()
        self.w.canvas.set_document(doc)
        self.w._undo.clear()
        self.w._redo.clear()
        doc.layers[0].items = list(items)
        self.w.canvas.select(list(items))
        return list(items)

    def state(self) -> str:
        return repr([[it.id for it in L.items] for L in self.w.canvas.doc.layers])

    def check(self, items, module, name, call, empty=None) -> object:
        """`call()` lance `module.name` hors du fil de l'interface ; annulée, elle rend `empty` et rien ne change."""
        true, where = getattr(module, name), []

        def spy(*args, **kw):
            where.append(threading.current_thread() is threading.main_thread())
            return true(*args, **kw)
        self.new(*items())
        with mock.patch.object(module, name, side_effect=spy):
            got = call()
        self.assertTrue(where, name)
        self.assertFalse(any(where), f'{name} dans le fil de l’interface')

        def wait(*_a, **_k):
            from vectordrive.core import progress
            task = progress.current()
            self.assertIsNotNone(task)
            task.cancelled.wait(30)
            progress.check()
        self.new(*items())
        was = self.state()
        with mock.patch.object(module, name, side_effect=wait), mock.patch.object(UP, 'AUTO_CANCEL_AFTER_MS', 1):
            self.assertEqual(call(), empty, name)
        self.assertEqual(self.state(), was, name)
        return got

    def test_drawing_commands(self):
        from vectordrive.core import cadtools, distort, leds, scribble
        w = self.w
        out = self.check(lambda: [wave(), disc()], linetypes, 'dash_path',
                         lambda: w.dash_selection([2.0, -1.0]), [])
        self.assertEqual(repr([s.path for s in out]),
                         repr([linetypes.dash_path(s.path, [2.0, -1.0], 1.0, True, 0.0) for s in (wave(), disc())]))
        spec = leds.LedSpec()
        out = self.check(lambda: [disc(r=60.0)], leds, 'layout', lambda: w.leds(spec), [])
        self.assertEqual(len(out[0].children[0].path.contours), len(leds.layout(disc(r=60.0).path, spec)))
        for kind, fn in (('zigzag', 'zigzag'), ('roughen', 'roughen'), ('pucker', 'pucker_bloat'), ('twist', 'twist'),
                         ('scallop', 'scallop')):
            out = self.check(lambda: [disc(), disc(30.0)], distort, fn, lambda k=kind: w.distort(k, {}), [])
            self.assertEqual(len(out), 2)
        out = self.check(lambda: [disc(), disc(30.0)], scribble, 'scribble', lambda: w.scribble({}))
        self.assertEqual(len(out.children), 2)
        self.check(lambda: [disc(), wave()], cadtools, 'divide', lambda: w.cad_points('divide', {'count': 4}))
        self.check(lambda: [disc(), wave()], cadtools, 'measure', lambda: w.cad_points('measure', {'step': 3.0}))
        m = self.check(lambda: [disc()], cadtools, 'mass_properties', lambda: w.cad_massprop(show=False))
        self.assertAlmostEqual(m['area'], math.pi * 64, delta=.2)

    def test_area(self):
        from vectordrive.core import pathops
        self.check(lambda: [disc(), disc(30.0)], pathops, 'area', self.w.show_area)
        self.assertIn('2', self.said.call_args_list[0].args[2])
        self.assertEqual(self.said.call_count, 1)        # annulée : aucun chiffre

    def test_stamp(self):
        from vectordrive.core import stamp
        with mock.patch.object(self.w, '_stamp_dialog', side_effect=lambda spec: spec), \
                mock.patch.object(self.w.settings, 'setValue'):                  # (réglages laissés tels quels)
            self.check(lambda: [disc()], stamp, 'build', self.w.new_stamp)
            g = stamp.build([disc()], stamp.StampSpec(), 0)
            self.check(lambda: [copy.deepcopy(g)], stamp, 'rebuild',
                       lambda: self.w.edit_stamp(self.w.canvas.doc.layers[0].items[0]))

    def test_files_and_plates(self):
        from vectordrive.core import marquetry
        from vectordrive.io import stl_write
        from vectordrive.ui import nest_report
        w, stl, pdf = self.w, self.folder / 'a.stl', self.folder / 'a.pdf'
        n = self.check(lambda: [disc()], stl_write, 'extrude_mesh', lambda: w.export_stl(str(stl), {}), 0)
        self.assertGreater(n, 10)
        stl.unlink()
        self.check(lambda: [disc()], marquetry, 'forms',
                   lambda: w.apply_marquetry(list(w.canvas.selection), marquetry.MarquetrySpec(nest=False)))
        self.check(lambda: [disc()], nest_report, 'plane_rows',
                   lambda: w.nest_report(str(pdf), {'comment': '', 'with_image': False}, open_it=False))
        self.assertTrue(pdf.read_bytes().startswith(b'%PDF'))

    def test_cancelled_nothing_written(self):
        from vectordrive.core import progress
        from vectordrive.ui import nest_report
        self.new(disc())
        pdf = self.folder / 'b.pdf'
        with mock.patch.object(nest_report, 'plane_rows', side_effect=progress.Cancelled()):
            self.assertIsNone(self.w.nest_report(str(pdf), {'comment': '', 'with_image': False}, open_it=False))
        self.assertFalse(pdf.exists())

    def test_solids(self):
        from vectordrive.core import solids
        if not self.w._solids_ready():
            self.skipTest('volumes : bibliothèque absente')
        self.check(lambda: [disc(r=10.0), disc(r=6.0)], solids, 'loft', lambda: self.w.solid_loft({}), [])
        out = self.check(lambda: [wave(), wave(30.0)], solids, 'polysolid', lambda: self.w.solid_polysolid({}), [])
        self.assertEqual(len(out), 2)
        self.new(disc(r=10.0), disc(r=6.0))
        with mock.patch.object(solids, 'loft', side_effect=solids.SolidError('refus')):
            self.assertEqual(self.w.solid_loft({}), [])  # le refus du calcul est dit, comme avant
        self.assertIn('refus', self.w.statusBar().currentMessage())

    def test_solids_at_the_marks(self):
        """Tiges, taraudages, perçages, bossages, ressorts : un par marque choisie, hors du fil de l'interface."""
        from vectordrive.core import solids
        if not self.w._solids_ready():
            self.skipTest('volumes : bibliothèque absente')
        marks = lambda: [forms.make(forms.Marker(cx=12.0 + 15 * i, cy=15.0)) for i in range(3)]       # noqa: E731
        plate = lambda: marks() + [solids.make_shape(solids.box(0, 0, 0, 60, 30, 12))]                # noqa: E731
        self.assertEqual(len(self.check(marks, solids, 'threaded_rod', lambda: self.w.solid_thread({}), [])), 3)
        self.assertEqual(len(self.check(marks, solids, 'coil', lambda: self.w.solid_coil({}), [])), 3)
        for name, call in (('_tap_tools', lambda: self.w.solid_thread({'mode': 'taraudage', 'designation': 'M4'})),
                           ('_hole_tool', lambda: self.w.solid_hole({})),
                           ('boss', lambda: self.w.solid_boss({}))):
            before = solids.box(0, 0, 0, 60, 30, 12).volume()
            made = self.check(plate, solids, name, call, [])
            self.assertEqual(len(made), 1)
            self.assertNotAlmostEqual(solids.of_item(made[0]).volume(), before, delta=1.0)
        self.new(*plate())
        self.assertEqual(self.w.solid_hole({'diameter': 0.0}), [])
        self.assertIn('nul', self.w.statusBar().currentMessage())

    def test_text_in_a_shape(self):
        from vectordrive.core import textflow
        room = lambda: [Shape(path=Path([geom.rect(0, 0, 80, 60)])), disc(40.0, 30.0)]           # noqa: E731
        g = self.check(room, textflow, 'build', lambda: self.w.text_in_shape({'text': 'un deux trois', 'size': 5.0}))
        self.assertIsInstance(g, Group)
        self.new(*room())
        with mock.patch.object(textflow, 'build', side_effect=ValueError('forme')), \
                mock.patch.object(self.w, '_flow_refused') as refused:
            self.assertIsNone(self.w.text_in_shape({'text': 'un', 'size': 5.0}))
        refused.assert_called_once()

    def test_rest_preview(self):
        """L'aperçu du reste, refait à chaque réglage ; annulé, rien de l'outil d'avant ne peut être posé."""
        from vectordrive.cam import strategies
        from vectordrive.core import progress
        from vectordrive.ui import rest_preview_dialog as R
        squares = [Shape(path=Path([geom.rect(25 * (i % 15), 25 * (i // 15), 20, 20)])) for i in range(R.BIG_PARTS + 5)]
        self.new(*squares)
        true, where = strategies.rest_zones, []

        def spy(*args):
            where.append(threading.current_thread() is threading.main_thread())
            return true(*args)
        with mock.patch.object(strategies, 'rest_zones', side_effect=spy):
            dlg = self.w.rest_dialog(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(where, [False])
        self.assertGreater(dlg.rest.area, 0)
        self.assertTrue(dlg.lay_button.isEnabled())
        with mock.patch.object(strategies, 'rest_zones', side_effect=progress.Cancelled()):
            dlg.stock.setValue(.5)
            dlg.flush()
        self.assertIsNone(dlg.rest)
        self.assertFalse(dlg.lay_button.isEnabled())
        self.assertIsNone(dlg.lay())
        before = dlg.stock.value()
        dlg.stock.setValue(.25)
        self.assertNotEqual(before, .25)
        dlg.on_lay = lambda tool, rest, radius: (rest.area, radius)      # posé avant la fin de l'attente : à jour
        with mock.patch.object(dlg, 'accept'):
            area, radius = dlg.lay()
        self.assertGreater(area, 0)
        self.assertAlmostEqual(radius, dlg.tool().diameter / 2 + .25)

    def test_typing_in_the_rest_preview(self):
        """Un calcul suivi ne laisse passer ni touche ni souris ; refait à chaque chiffre, il en mangeait : « 0,25 »
        donnait 0,2, et le reste posé était celui de 0,2."""
        from PySide6.QtCore import QCoreApplication, QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from vectordrive.cam import model as M
        from vectordrive.ui import rest_preview_dialog as R
        tools = [M.CamTool(name='F3', kind='droite', diameter=3.0)]
        for n in (1, R.BIG_PARTS + 5):
            region = MultiPolygon([box(12 * i, 0, 12 * i + 10, 10) for i in range(n)])
            dlg = R.RestPreviewDialog(None, region, tools)
            self.addCleanup(dlg.deleteLater)
            dlg.show()
            box_ = dlg.stock
            box_.setFocus()
            box_.selectAll()
            app.processEvents()
            text = box_.locale().toString(.25, 'f', 2)
            for ch in text:                              # toutes les touches attendent, comme sur un poste chargé
                for what in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                    QCoreApplication.postEvent(box_, QKeyEvent(what, ord(ch), Qt.KeyboardModifier.NoModifier, ch))
            app.processEvents()
            self.assertEqual(box_.value(), .25, n)
            dlg.flush()
            self.assertAlmostEqual(dlg.radius, 1.5 + .25)

    def test_mouse_does_not_redraw_the_preview(self):
        """La souris redessinait des milliers de surfaces à chaque pas (0,6 s) : l'image reste, l'outil par-dessus."""
        from vectordrive.ui import rest_preview_dialog as R
        v = R.RestView()
        self.addCleanup(v.deleteLater)
        v.resize(300, 200)
        v.region, v.radius = R.painter_path(box(0, 0, 30, 20)), 2.0
        v.grab()
        with mock.patch.object(v, 'draw', side_effect=v.draw) as draw:
            v.at = (5.0, 5.0)
            first = v.grab().toImage()
            v.at = (20.0, 10.0)
            self.assertNotEqual(first, v.grab().toImage())
            draw.assert_not_called()
            v.rest = R.painter_path(box(3, 3, 9, 9))     # le reste a changé : redessiné
            v.zoom_by(2.0)
            v.grab()
            draw.assert_called_once()

    def test_preview_paths(self):
        """Un chemin par surface, lu d'un bloc : les mêmes points que contour par contour."""
        from vectordrive.ui import rest_preview_dialog as R
        ring = box(0, 0, 9, 9).difference(box(2, 2, 3, 3))
        region = MultiPolygon([ring, box(20, 0, 22, 4)])
        paths = R.polygon_paths(region)
        self.assertEqual(len(paths), 2)
        self.assertEqual([p.elementCount() for p in paths], [10, 5])
        self.assertTrue(all(a == R.painter_path(g) for a, g in zip(paths, region.geoms)))
        whole = R.painter_path(region)
        with mock.patch.object(R, '_read_path', return_value=None):
            self.assertEqual(R.painter_path(region), whole)
        self.assertTrue(R.painter_path(GeometryCollection()).isEmpty())

    def test_curve_windows(self):
        """Guilloché et courbe par équation : le tracé définitif hors du fil de l'interface ; annulé, elle reste."""
        from vectordrive.core import progress
        from vectordrive.ui.curves_dialog import EquationDialog, GuillocheDialog
        for cls, name in ((GuillocheDialog, 'guilloche'), (EquationDialog, 'equation_path')):
            true, where = getattr(equation, name), []

            def spy(*args, true=true, where=where):
                where.append(threading.current_thread() is threading.main_thread())
                return true(*args)
            dlg = cls(self.w)
            self.addCleanup(dlg.deleteLater)
            preview = dlg.result
            with mock.patch.object(equation, name, side_effect=progress.Cancelled()):
                dlg.accept()
            self.assertEqual(QDialog.result(dlg), 0)     # pas validée
            self.assertIs(dlg.result, preview)
            with mock.patch.object(equation, name, side_effect=spy):
                dlg._timer.stop()
                dlg.accept()
            self.assertEqual(QDialog.result(dlg), 1)
            self.assertEqual(where, [False], name)       # l'aperçu, à jour, n'est pas refait
            self.assertEqual(repr(dlg.result), repr(dlg.compute(True)))

    def test_repeated_relief_does_not_compare_the_drawing(self):
        """Multicopie d'un relief : les formes de la sélection ne sont pas comparées deux à deux (le carré)."""
        from vectordrive.core import galbe
        H = np.zeros((40, 40))
        H[10:20, 10:20] = 1.0
        relief = galbe.encode(H, 0.0, 20.0, .5, galbe.GalbeSpec(), 0, 'Relief')
        others = [Shape(path=Path([geom.rect(5 + .01 * k, 10, 5, 5)])) for k in range(12)]
        self.new(relief, *others)
        true, seen = Shape.__eq__, []

        def eq(a, b):
            seen.append(1)
            return true(a, b)
        with mock.patch.object(Shape, '__eq__', eq):
            self.assertIsNotNone(self.w.relief_copy('linear', {'nx': 2, 'ny': 1, 'dx': 6.0, 'dy': 6.0}))
        self.assertLess(len(seen), 5 * len(others))


if __name__ == '__main__':
    unittest.main()
