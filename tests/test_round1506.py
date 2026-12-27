"""Round dtrait (26/12 : « invest debug improve ») — outils de dessin jugés par leur résultat, avec un contrôle
indépendant (distances, aires, points relus) : raccord des traits, surfaces posées, commandes sans sélection, formes
paramétrées, pointillés, guillochés, Liquéfier, propriétés de masse, Allonger."""
import math
import os
import random
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dtrait.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, Point, Polygon  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import cadtools, chain, corners, equation, forms as F, geom as G  # noqa: E402
from vectordrive.core import linetypes, liquify as LQ  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

A = G.Affine


def line(*pts, **k) -> Shape:
    return Shape(path=G.Path([G.polyline(list(pts))]), **k)


def square(x=0.0, y=0.0, s=10.0, **k) -> Shape:
    return Shape(path=G.Path([G.rect(x, y, s, s)]), **k)


def same_path(a, b) -> float:
    """Le plus grand écart entre deux tracés aux mêmes contours."""
    return max(LineString(p.flatten(1e-3)).hausdorff_distance(LineString(q.flatten(1e-3)))
               for p, q in zip(a.contours, b.contours, strict=True))


class TestRaccorder(unittest.TestCase):
    def test_each_line_keeps_its_tool(self):
        """Un raccord dans le calque ne change ni l'outil, ni le nom, ni l'identité des traits qu'il ne touche pas."""
        red = [line((0, 0), (10, 0), tool=0), line((10, 0), (10, 10), tool=0)]
        blue = line((50, 0), (60, 0), tool=3, name='bleu', extra={'note': 1})
        green = line((10, 10), (0, 10), tool=2)                              # touche les rouges, mais n'est pas d'eux
        L = Layer(items=red + [blue, green])
        joins, closings, touched = chain.chain_layers([L])
        self.assertEqual((joins, closings), (1, 0))
        self.assertTrue(any(it is blue for it in L.items))
        self.assertTrue(any(it is green for it in L.items))
        self.assertEqual([it.tool for it in touched], [0])
        self.assertEqual(sorted(it.tool for it in L.items), [0, 2, 3])
        self.assertEqual(touched[0].path.contours[0].start, (0, 0))
        self.assertEqual(touched[0].path.contours[0].end, (10, 10))

    def test_chosen_lines_join_across_tools(self):
        """Des traits choisis à la main se raccordent, même d'outils différents : l'outil du premier morceau."""
        a, b = line((0, 0), (10, 0), tool=1), line((10, 0), (10, 10), tool=2)
        L = Layer(items=[a, b])
        self.assertEqual(chain.chain_layers([L], 0.01, {id(a), id(b)})[:2], (1, 0))
        self.assertEqual([it.tool for it in L.items], [1])

    def test_several_contours_in_one_shape(self):
        """Une forme à plusieurs traits ne perd que ceux qui sont raccordés."""
        many = Shape(path=G.Path([G.polyline([(0, 0), (10, 0)]), G.polyline([(0, 50), (10, 50)]),
                                  G.circle((90, 0), 5)]))
        L = Layer(items=[many, line((10, 0), (10, 10))])
        chain.chain_layers([L])
        self.assertEqual(sorted(len(it.path.contours) for it in L.items), [1, 2])
        rest = next(it for it in L.items if len(it.path.contours) == 2)
        self.assertEqual([c.closed for c in rest.path.contours], [False, True])

    def test_hidden_and_locked_lines_stay(self):
        a, b = line((0, 0), (10, 0)), line((10, 0), (10, 10))
        hidden, locked = line((10, 10), (0, 10)), line((0, 0), (0, 10))
        hidden.visible, locked.locked = False, True
        L = Layer(items=[a, b, hidden, locked])
        self.assertEqual(chain.chain_layers([L])[:2], (1, 0))
        self.assertTrue(any(it is hidden for it in L.items) and any(it is locked for it in L.items))


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.win = MainWindow()
        self.win.resize(1200, 800)
        self.win.show()
        app.processEvents()
        self.c = self.win.canvas
        self.doc = self.c.doc

    def tearDown(self):
        self.win.modified = False
        self.win.close()

    def put(self, *items, select=()):
        self.doc.active_layer.items[:] = list(items)
        self.c.invalidate()
        self.c.select(list(select))
        app.processEvents()

    def undo_redo(self, check_before, check_after):
        check_after()
        self.win.undo()
        check_before()
        self.win.redo()
        check_after()


class TestDxf(Window):
    def test_colors_survive_the_opening(self):
        """Un DXF ouvert avec le raccord d'office : chaque entité garde sa couleur, donc son outil."""
        import ezdxf
        path = os.path.join(tempfile.mkdtemp(), 'couleurs.dxf')
        d = ezdxf.new()
        m = d.modelspace()
        for a, b in (((0, 0), (20, 0)), ((20, 0), (20, 20)), ((20, 20), (0, 20)), ((0, 20), (0, 0))):
            m.add_line(a, b, dxfattribs={'color': 1})
        m.add_line((40, 0), (60, 0), dxfattribs={'color': 5})
        m.add_line((20, 20), (30, 30), dxfattribs={'color': 3})
        d.saveas(path)
        self.win.open_path(path)
        app.processEvents()
        doc = self.win.canvas.doc
        got = {}
        for L in doc.layers:
            for it in L.items:
                got[tuple(round(v) for v in it.bbox())] = (doc.tool_color(it.tool).lower(), it.path.contours[0].closed)
        self.assertEqual(got, {(0, 0, 20, 20): ('#ff0000', True), (40, 0, 60, 0): ('#0000ff', False),
                               (20, 20, 30, 30): ('#00ff00', False)})


class TestNoSelection(Window):
    """Sans sélection, une commande agit sur ce qu'on voit et qu'on pourrait choisir, rien d'autre."""

    def scene(self, make):
        shown, hidden, locked, other = (make() for _ in range(4))
        hidden.visible, locked.locked = False, True
        self.put(hidden, locked, shown)
        first = self.doc.active_layer
        self.doc.layers.append(Layer(name='B', items=[other]))
        self.c.set_solo(first.id)
        self.c.select([])
        return shown, (hidden, locked, other)

    def kept(self, kept):
        every = {id(it) for L in self.doc.layers for it in L.items}
        return all(id(it) in every for it in kept)

    def test_liquify(self):
        from vectordrive.ui import tools as T
        shown, rest = self.scene(lambda: square(0, 0, 40))
        before = [it.path for it in (shown, *rest)]
        tool = T.LiquifyTool(self.c, LQ.Params(kind='warp', width=20, height=20))
        tool.press(None, (0, 5), None)
        for x in range(20):
            tool.move(None, (x, 5), None)
        tool.release(None, (20, 5), None)
        self.assertEqual([it.path is p for it, p in zip((shown, *rest), before)], [False, True, True, True])

    def test_liquified_hole_is_a_shape(self):
        """Un trou déformé n'est plus un trou : un double clic ne le refait pas rond."""
        from vectordrive.core import holes
        from vectordrive.ui import tools as T
        hole = holes.make((0.0, 0.0), holes.HoleSpec(diameter=20.0, depth=3.0))
        self.put(hole, select=[hole])
        tool = T.LiquifyTool(self.c, LQ.Params(kind='warp', width=20, height=20))
        tool.press(None, (10, 0), None)
        for x in range(10, 20):
            tool.move(None, (x, 0), None)
        tool.release(None, (20, 0), None)
        self.assertIsNone(holes.circle_of(hole))
        self.assertFalse(holes.is_hole(hole))

    def test_clip_to_the_plate(self):
        shown, rest = self.scene(lambda: square(95, 10))
        self.doc.plate = Plate(x=0, y=0, width=100, height=100)
        self.win.clip_items()
        self.assertTrue(self.kept(rest))
        self.assertFalse(self.kept([shown]))
        self.assertEqual([it.bbox() for it in rest], [(95, 10, 105, 20)] * 3)

    def test_the_visible_double_stays(self):
        for run in (self.win.remove_duplicates, lambda: self.win.dedupe_report(choice='delete')):
            shown, rest = self.scene(square)
            twin = square()
            self.doc.active_layer.items.append(twin)
            self.assertEqual(run(), 1)                                       # le double visible, lui, part
            self.assertTrue(self.kept((shown, *rest)))
            self.assertFalse(self.kept([twin]))
            self.c.set_solo(None)
            self.doc.layers[:] = self.doc.layers[:1]

    def test_check_fixes_the_whole_drawing(self):
        """« Vérifier le dessin » cherche partout : Corriger aussi, malgré un onglet de calque ou une sélection."""
        from vectordrive.ui.checkdlg import CheckDialog
        report = self.win.dedupe_report
        self.win.dedupe_report = lambda *a, **k: report(*a, **{'choice': 'delete', **k})
        self.addCleanup(lambda: self.win.__dict__.pop('dedupe_report', None))
        for solo in (True, False):
            self.c.set_solo(None)
            self.doc.layers[:] = [Layer(name='A', items=[square(50)]), Layer(name='B', items=[square(), square()])]
            self.c.invalidate()
            self.c.select([])
            if solo:
                self.c.set_solo(self.doc.layers[0].id)
            dlg = CheckDialog(self.win)
            self.addCleanup(dlg.close)
            dlg.list.setCurrentRow([i.code for i in dlg.issues].index('doublon'))
            if not solo:
                dlg.select()                                                 # le bouton Sélectionner, puis Corriger
            dlg.fix()
            self.assertEqual([len(L.items) for L in self.doc.layers], [1, 1])
            self.assertNotIn('doublon', [i.code for i in dlg.issues])

    def test_join(self):
        shown, rest = self.scene(lambda: line((0, 0), (10, 0)))
        end = line((10, 0), (10, 10))
        self.doc.active_layer.items.append(end)
        self.assertEqual(self.win.chain_contours(), (1, 0))
        self.assertTrue(self.kept(rest))

    def test_same_tool_and_shape(self):
        for how in ('tool', 'shape'):
            shown, _rest = self.scene(square)
            self.c.select([shown])
            self.win.select_similar(how)
            self.assertEqual([it is shown for it in self.c.selection], [True])
            self.c.set_solo(None)
            self.doc.layers[:] = self.doc.layers[:1]

    def test_open_ends_and_crossings(self):
        self.put(line((0, 0), (10, 0)))
        self.doc.layers.append(Layer(name='B', items=[line((5, -5), (5, 5))]))        # croise, sur l'autre calque
        self.assertEqual(self.win.mark_open_contours(), 2)
        self.assertIsNotNone(self.win.intersections(exec_dialog=False))
        self.c.set_solo(self.doc.layers[0].id)
        self.assertEqual(self.win.mark_open_contours(), 1)
        self.assertIsNone(self.win.intersections(exec_dialog=False))


class TestSurface(unittest.TestCase):
    def rig(self, z_start, safe_z):
        from tests.test_round596 import two_boxes_stl
        from tests.test_round653 import faces
        from vectordrive.cam import model
        from vectordrive.core import surface2d as S2
        path = two_boxes_stl()
        doc = Document()
        doc.source_path = path
        L = S2.add_layer(doc, S2.pose(doc, path, [faces(path)['top2']]))     # une face du dessus, 2 mm plus bas
        mark = square(2, 2, 2, tool=L.tool)
        L.items.append(mark)
        tool = model.CamTool(kind='fraise', diameter=1.0, name='F1')
        op = model.Operation(kind='gravure', tool_id=tool.id, items=[mark.id], depth=0.2, z_start=z_start,
                             safe_z=safe_z)
        return doc, L, mark, model.CamSetup(tools=[tool], operations=[op]), op

    def test_clearance_stays_above_the_part(self):
        """Une opération qui avait déjà sa cote : détachée de la surface, ses rapides restent au-dessus de la pièce."""
        from vectordrive.cam import strategies
        from vectordrive.core import surface2d as S2
        doc, L, mark, setup, op = self.rig(-2.0, 1.0)
        S2.sync(doc, setup)
        self.assertEqual(op.surface2d['layer'], L.id)
        self.assertEqual((op.z_start, op.safe_z), (-2.0, 1.0))
        L.items.remove(mark)
        doc.layers[0].items.append(mark)
        S2.sync(doc, setup)
        self.assertEqual((op.z_start, op.safe_z, op.surface2d), (0.0, 1.0, {}))
        path = strategies.compute(doc, setup, op)
        cross = [m.z for m in path.moves if m.kind == 'rapid']
        self.assertTrue(cross)
        self.assertGreater(min(cross), 0.0)

    def test_drawing_saved_before(self):
        """Le rattachement enregistré par la version d'avant notait un relèvement qui n'avait pas eu lieu."""
        from vectordrive.core import surface2d as S2
        for safe in (1.0, 2.0):
            doc, L, mark, setup, op = self.rig(-2.0, safe)
            op.surface2d = {'layer': L.id, 'face': None, 'body': -1, 'z': -2.0, 'safe_z': safe, 'dz': 2.0}
            L.items.remove(mark)
            doc.layers[0].items.append(mark)
            S2.sync(doc, setup)
            self.assertEqual((op.z_start, op.safe_z, op.surface2d), (0.0, safe, {}))

    def test_raised_clearance_comes_back(self):
        from vectordrive.core import surface2d as S2
        doc, L, mark, setup, op = self.rig(0.0, 1.0)
        S2.sync(doc, setup)
        self.assertEqual((op.z_start, op.safe_z), (-2.0, 3.0))
        S2.detach(op)
        self.assertEqual((op.z_start, op.safe_z), (0.0, 1.0))


class TestForms(unittest.TestCase):
    def retouched(self, spec, move):
        """La forme, un de ses points déplacé."""
        s = F.make(spec, 0)
        segs = list(s.path.contours[0].segments)
        segs[-1] = G.Line(segs[-1].p0, move)
        segs[0] = G.Line(move, segs[0].p1)
        s.path = G.Path([G.Contour(segs, True)])
        return s

    def test_a_corner_pulled_inside_is_a_retouch(self):
        """La boîte et le nombre de côtés n'ont pas changé : la forme n'est pourtant plus un rectangle."""
        s = self.retouched(F.Rect(cx=50, cy=30, width=60, height=40), (32.0, 18.0))
        self.assertEqual(s.path.bbox(), (20.0, 10.0, 80.0, 50.0))
        self.assertIsNone(F.spec_of(s))

    def test_moved_after_a_retouch_it_stays_a_curve(self):
        for move in ((32.0, 18.0), (12.0, 4.0)):
            s = self.retouched(F.Rect(cx=50, cy=30, width=60, height=40), move)
            for m in (A.translation(100, 0), A.rotation(30), A.scaling(2.0)):
                t = s.transformed(m)
                self.assertIsNone(F.spec_of(t))
                self.assertNotIn('forme', t.extra)

    def test_a_node_of_a_ring_moved_a_little(self):
        """L'intérieur d'un anneau retouché de 0,3 mm : ni la boîte ni la longueur ne le disent (nœud lisse)."""
        from vectordrive.core.chain import _with_end, _with_start
        s = F.make(F.Ring(), 0)
        inner = min(range(2), key=lambda k: s.path.contours[k].length())
        for dx, dy in ((0.3, 0.0), (0.0, 0.3), (-0.2, 0.2)):
            segs = list(s.path.contours[inner].segments)
            p = segs[1].start
            q = (p[0] + dx, p[1] + dy)
            segs[1], segs[0] = _with_start(segs[1], q), _with_end(segs[0], q)
            both = list(s.path.contours)
            both[inner] = G.Contour(segs, True)
            t = Shape(path=G.Path(both), extra=dict(s.extra))
            self.assertEqual(t.path.bbox(), s.path.bbox())
            self.assertIsNone(F.spec_of(t))
            self.assertIsNone(F.spec_of(t.transformed(A.translation(9, 9))))

    def test_corners_retouched_then_moved(self):
        base = G.Path([G.rect(0, 0, 40, 30)])
        path, kept = corners.settings(base, {'0:1': 5.0}, {})
        s = Shape(path=path, extra={corners.KEY: kept})
        self.assertEqual(corners.live_of(s.transformed(A.translation(5, 5)))[1], {'0:1': 5.0})   # intacte : réglable
        segs = list(path.contours[0].segments)
        k = next(i for i, x in enumerate(segs) if isinstance(x, G.Line) and isinstance(segs[i - 1], G.Line))
        p = segs[k].p0
        q = (p[0] + 3.0, p[1] + 2.0)
        segs[k - 1], segs[k] = G.Line(segs[k - 1].p0, q), G.Line(q, segs[k].p1)
        s.path = G.Path([G.Contour(segs, True)])
        t = s.transformed(A.translation(5, 5))
        self.assertIs(corners.live_of(t)[0], t.path)
        self.assertEqual(corners.live_of(t)[1], {})

    def test_every_form_follows(self):
        """Tournée, agrandie, retournée : la forme rouverte redonne le tracé qu'on voit."""
        rng = random.Random(4)
        specs = [cls() for cls in F.TYPES.values()] + [F.Marker(look=k) for k in range(10)] + \
            [F.Star(twist=12.0, rounding=1.0), F.Arrow(notch=0.4, double=True), F.Rect(radius=3.0, angle=12.0)]
        for spec in specs:
            s = F.make(spec, 0)
            for _ in range(8):
                m = A.translation(rng.uniform(-50, 50), rng.uniform(-50, 50)) @ A.rotation(rng.uniform(0, 360)) @ \
                    A.scaling(rng.uniform(0.5, 2.0))
                if rng.random() < 0.6:
                    m = m @ A(-1, 0, 0, 1, 0, 0)
                t = s.transformed(m)
                got = F.spec_of(t)
                self.assertIsNotNone(got, spec)
                a = shapely.MultiLineString([c.flatten(1e-3) for c in t.path.contours])
                b = shapely.MultiLineString([c.flatten(1e-3) for c in got.build().contours])
                self.assertLess(a.hausdorff_distance(b), 0.02, (spec, m))

    def test_old_drawings(self):
        """Une forme d'un dessin d'avant (sans la longueur de son tracé) reste une forme, déplacée aussi."""
        s = F.make(F.Star(), 0)
        s.extra = {F.KEY: {k: v for k, v in s.extra[F.KEY].items() if k != 'run'}}
        self.assertEqual(F.spec_of(s), F.Star())
        self.assertEqual(F.spec_of(s.transformed(A.translation(5, 0))).cx, 5.0)

    def test_arrows_never_cross(self):
        rng = random.Random(5)
        for _ in range(1500):
            a = F.Arrow(length=rng.uniform(5, 80), head_length=rng.uniform(1, 40), head_width=rng.uniform(1, 40),
                        shaft_width=rng.uniform(0.5, 40), notch=rng.uniform(0, 1), double=rng.random() < 0.5,
                        style=rng.choice(['standard', 'orthogonale']))
            pts = a.build().contours[0].flatten(0.01)
            sides = [LineString(p) for p in zip(pts, pts[1:]) if math.dist(*p) > 1e-9]
            for i, one in enumerate(sides):
                for two in sides[i + 1:]:
                    hit = one.intersection(two)
                    self.assertFalse(one.crosses(two) and min(Point(q).distance(hit) for q in one.coords) > 1e-6, a)
                    self.assertLess(hit.length, 1e-6, a)                      # ni trait repassé

    def test_plain_arrows_unchanged(self):
        pts = [tuple(p) for p in F.Arrow(notch=0.3).build().contours[0].flatten(0.01)][:3]
        self.assertEqual([(round(x, 6), round(y, 6)) for x, y in pts], [(40.0, 0.0), (28.0, 8.0), (31.6, 2.5)])


class TestHoles(Window):
    def test_a_stretched_hole_is_a_shape(self):
        """Un trou étiré n'est plus rond : ni compté comme trou de 4 mm, ni refait rond au double clic."""
        from vectordrive.core import holes
        hole = holes.make((50.0, 30.0), holes.HoleSpec(diameter=40.0, depth=3.0))
        self.assertTrue(holes.is_hole(hole.transformed(A.rotation(33) @ A.scaling(1.7))))
        flat = hole.transformed(A(2, 0, 0, 1, 0, 0))
        self.assertEqual(holes.table([hole, flat]), [(40.0, 3.0, 1)])
        self.put(flat, select=[flat])
        asked = []
        self.win._hole_dialog = lambda spec, title: asked.append(spec)
        self.win._item_double_clicked(flat)
        self.assertEqual(asked, [])
        self.assertEqual(self.c.tool, 'node')
        self.put(hole, select=[hole])
        self.win._item_double_clicked(hole)
        self.assertEqual([s.diameter for s in asked], [40.0])


class TestRetouchByMouse(Window):
    def test_the_dragged_corner_survives(self):
        s = F.make(F.Rect(cx=50, cy=30, width=60, height=40), 0)
        self.put(s, select=[s])
        self.win.set_tool('node')
        app.processEvents()

        def at(x, y):
            q = self.c.to_screen(x, y)
            return QPoint(round(q.x()), round(q.y()))
        QTest.mouseMove(self.c, at(20, 10))
        QTest.mousePress(self.c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(20, 10))
        for k in range(1, 6):
            QTest.mouseMove(self.c, at(20 + 2.4 * k, 10 + 1.6 * k))
        QTest.mouseRelease(self.c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(32, 18))
        app.processEvents()
        got = self.doc.active_layer.items[-1]
        corner = got.path.contours[0].start
        self.assertLess(math.dist(corner, (32, 18)), 1.0)
        self.assertIsNone(F.spec_of(got))
        self.assertIsNone(self.win.edit_form(got, exec_dialog=False))         # plus de fenêtre qui la referait
        self.assertEqual(got.path.contours[0].start, corner)


class TestDashes(unittest.TestCase):
    def test_no_stray_dot(self):
        """Motif ajusté à un contour fermé : autant de tirets et de points que de motifs, à leur longueur."""
        rng = random.Random(1)
        for pattern in ([5, -2], [5, -2, 0, -2], [0, -3], [12.7, -6.35], [6, -2, 1, -2]):
            for _ in range(150):
                c = G.circle((0, 0), rng.uniform(5, 80)) if rng.random() < 0.5 else \
                    G.rect(0, 0, rng.uniform(20, 200), rng.uniform(20, 200))
                dashes, dots = linetypes.dash_contour(c, pattern, 1.0, True)
                scale = linetypes.fitted_scale(c.length(), pattern)
                n = round(c.length() / (scale * sum(map(abs, pattern))))
                self.assertEqual((len(dashes), len(dots)), (n * sum(d > 0 for d in pattern), n * pattern.count(0)))
                want = n * scale * sum(d for d in pattern if d > 0)
                self.assertAlmostEqual(sum(d.length() for d in dashes), want, delta=0.05)

    def test_ranges(self):
        self.assertEqual(linetypes.ranges(10.0, [4, -2]), [(0.0, 4.0), (6.0, 10.0)])
        self.assertEqual(linetypes.ranges(9.0, [4, -2, 0, -2]), [(0.0, 4.0), (6.0, 6.0), (8.0, 9.0)])
        self.assertEqual(linetypes.ranges(6.0, [4, -2]), [(0.0, 4.0)])


class TestGuilloche(unittest.TestCase):
    def test_no_line_engraved_twice(self):
        """Spirographe : aucun trait n'en recouvre un autre, quel que soit leur nombre."""
        for big, small, lines in ((50, 17, 24), (50, 20, 10), (40, 15, 16), (50, 20, 3)):
            path = equation.guilloche(equation.GuillocheSpec(kind='spiro', big=big, small=small, lines=lines))
            self.assertEqual(len(path.contours), lines)
            flat = [np.array(c.flatten(0.02)) for c in path.contours]
            curves = [LineString(p) for p in flat]
            for i, one in enumerate(curves):
                for p in flat[:i]:
                    self.assertGreater(shapely.distance(one, shapely.points(p[::max(1, len(p) // 40)])).max(), 0.02,
                                       (big, small, lines))

    def test_pen_on_the_centre_draws_one_circle(self):
        path = equation.guilloche(equation.GuillocheSpec(kind='spiro', big=50, small=17, pen=0, lines=3))
        self.assertEqual(len(path.contours), 1)
        self.assertAlmostEqual(path.contours[0].length(), math.tau * 33, delta=0.1)


class TestLiquify(unittest.TestCase):
    def test_removing_points_keeps_the_shape(self):
        """« Retirer ensuite les points inutiles » : la forme posée est celle de l'aperçu, à deux tolérances près."""
        rng = random.Random(1)
        fewer = 0
        for _ in range(30):
            c = rng.choice([G.rect(0, 0, 100, 60), G.circle((50, 50), 40), G.rect(0, 0, 100, 80, 10)])
            p = LQ.Params(kind=rng.choice(LQ.SIMPLIFIES), width=rng.uniform(10, 50), height=rng.uniform(10, 50),
                          intensity=rng.uniform(0.3, 1.0))
            d, stroke = LQ.Dabber(p), LQ.PathStroke(G.Path([c]), p)
            x, y = c.start
            for _ in range(8):
                for q in d.push((x, y)):
                    stroke.dab(q)
                x, y = x + rng.uniform(-10, 10), y + rng.uniform(-10, 10)
            seen, final = stroke.path().contours[0], stroke.path(final=True).contours[0]
            a, b = np.array(seen.flatten(1e-3)), np.array(final.flatten(1e-3))
            off = max(shapely.distance(LineString(b), shapely.points(a)).max(),
                      shapely.distance(LineString(a), shapely.points(b)).max())
            self.assertLess(off, 2.0 * p.tolerance() + 2e-3, p)
            fewer += len(final.segments) < len(seen.segments)
        self.assertGreater(fewer, 15)                                         # des points partent bien


class TestMass(unittest.TestCase):
    def test_crossing_contours(self):
        eight = G.polyline([(0, 0), (10, 10), (10, 0), (0, 10)], closed=True)
        m = cadtools.mass_properties(G.Path([eight]))
        self.assertAlmostEqual(m['area'], 50.0, places=6)
        self.assertLess(math.dist(m['centroid'], (5, 5)), 1e-6)
        m = cadtools.mass_properties(G.Path([eight, G.rect(20, 0, 10, 10)]))
        self.assertAlmostEqual(m['area'], 150.0, places=6)
        self.assertAlmostEqual(m['centroid'][0], (50 * 5 + 100 * 25) / 150, places=6)
        five = [(40 * math.sin(4 * math.pi * k / 5), 40 * math.cos(4 * math.pi * k / 5)) for k in range(5)]
        m = cadtools.mass_properties(G.Path([G.polyline(five, closed=True)]))
        r = 40 * math.sin(math.radians(18)) / math.sin(math.radians(126))      # le pentagone du milieu, en creux
        want = 5 * 40 * r * math.sin(math.radians(36)) - 2.5 * r * r * math.sin(math.radians(72))
        self.assertAlmostEqual(m['area'], want, places=3)

    def test_plain_contours_unchanged(self):
        m = cadtools.mass_properties(G.Path([G.rect(0, 0, 40, 20), G.rect(10, 5, 10, 10)]))
        self.assertAlmostEqual(m['area'], 700.0, places=6)
        self.assertAlmostEqual(m['centroid'][0], (800 * 20 - 100 * 15) / 700, places=6)
        tri = Polygon([(0, 0), (30, 0), (0, 30)])
        m = cadtools.mass_properties(G.Path([G.polyline(list(tri.exterior.coords)[:-1], closed=True)]))
        self.assertAlmostEqual(m['Ixx'], 30 * 30 ** 3 / 36, places=3)


class TestLengthen(Window):
    def test_too_short_lines_are_left_and_told(self):
        long, short = line((0, 0), (50, 0)), line((0, 10), (5, 10))
        self.put(short, long, select=[short, long])
        got = self.win.cad_lengthen(params={'mode': 'delta', 'value': -8.0, 'end': 'fin'})
        self.assertEqual(got, 1)
        self.assertIn('trop court', self.win.statusBar().currentMessage())

        def ends():
            return [round(it.path.contours[0].length(), 6) for it in self.doc.active_layer.items]
        self.undo_redo(lambda: self.assertEqual(ends(), [5.0, 50.0]), lambda: self.assertEqual(ends(), [5.0, 42.0]))

    def test_nothing_done_no_undo_step(self):
        s = line((0, 0), (5, 0))
        self.put(s, select=[s])
        n = len(self.win._undo)
        self.assertEqual(self.win.cad_lengthen(params={'mode': 'delta', 'value': -8.0, 'end': 'fin'}), 0)
        self.assertEqual(len(self.win._undo), n)
        self.assertEqual(s.path.contours[0].end, (5, 0))


if __name__ == '__main__':
    unittest.main()
