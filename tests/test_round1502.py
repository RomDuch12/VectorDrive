"""Round « rposts4 » (25/12) : le brut réglé (marges, contour, pièce 3D) dans la vérification des rapides du programme
écrit ; la reprise d'un taraudage à la fraise refait des filets entiers ; les crêtes d'un surfaçage
au cône ou à la boule comptent."""
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, rapid_check as RC, restart, simulate, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402
from vectordrive.io import stl_write  # noqa: E402

app = QApplication.instance() or QApplication([])


def program(x, y, z=1.5):
    """Une descente rapide à `z` en (x, y), puis une coupe."""
    return [('p.nc', f'G90 G54\nT1 M6\nS8000 M3\nG0 X{x} Y{y}\nG0 Z20\nG0 Z{z}\nG1 Z-2 F150\nG1 X{x + 5} F600\n'
                     'G0 Z20\nM30\n')]


def tool(**k):
    return model.CamTool(**{'name': 'F', 'kind': 'fraise', 'diameter': 2.0, 'number': 1, 'cut_length': 20, **k})


class WrittenProgram(unittest.TestCase):
    """La fenêtre d'écriture : le programme relu contre le brut réglé, pas contre la seule plaque."""

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        self.addCleanup(self.close)
        self.cp = w.cam_panel
        self.doc = self.cp.doc
        self.doc.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)
        self.shape = Shape(path=geom.Path([geom.rect(-30, -10, 80, 70)]))
        self.doc.add(self.shape)

    def close(self):
        timer = getattr(self.w.program_panel, 'rapid_timer', None)
        if timer is not None:
            timer.stop()
        self.w.modified = False
        for d in list(self.w.docs):
            d.modified = False
        self.w.close()
        app.processEvents()

    def stock(self, **k):
        s = self.cp.setup()
        t = tool()
        s.tools, s.operations = [t], [model.Operation(kind='poche', tool_id=t.id, depth=2.0)]
        s.stock2d = k
        self.cp.save(s)

    def found(self, x, y):
        return [i.kind for i in self.cp.rapid_issues((), program(x, y))]

    def test_beside_the_plate_in_the_stock(self):
        for stock in ({'kind': 'plaque', 'top': 7.0, 'side': 30.0},
                      {'kind': 'contour', 'top': 7.0, 'item': self.shape.id}):
            self.stock(**stock)
            inside = self.found(10, 10)
            self.assertTrue(inside)                      # au-dessus de la plaque : déjà dit
            self.assertEqual(self.found(-20, 10), inside, stock)     # avant : rien
            self.assertEqual(self.found(-50, 10), [])

    def test_beside_a_stock_smaller_than_the_plate(self):
        small = Shape(path=geom.Path([geom.rect(5, 5, 20, 20)]))
        self.doc.add(small)
        self.stock(kind='contour', top=7.0, item=small.id)
        self.assertEqual(self.found(45, 40), [])         # avant : bloqué à tort
        self.assertTrue(self.found(10, 10))

    def test_the_stock_follows_the_program_zero(self):
        d = self.doc
        p = RC.placed_stock(d, model.CamSetup(stock2d={'kind': 'plaque', 'top': 7.0, 'side': 30.0}), (), (100.0, 20.0))
        got = p.inside(np.array([-120.0, -131.0, -11.0]), np.array([0.0, 0.0, 0.0]))
        self.assertEqual((list(got), p.top), ([True, False, True], 7.0))
        self.assertIsNone(RC.placed_stock(d, model.CamSetup()))

    def test_the_kept_check_follows_the_drawn_contour(self):
        self.stock(kind='contour', top=7.0, item=self.shape.id)
        prog = self.w.program_panel
        prog.files = program(10, 10)
        key = prog._rapid_key(fresh=True)
        self.assertEqual(prog._rapid_key(fresh=True), key)
        self.shape.path = geom.Path([geom.rect(-30, -10, 20, 70)])
        self.assertNotEqual(prog._rapid_key(fresh=True), key)


class Stock3D(unittest.TestCase):
    def test_part_file_of_an_operation(self):
        """Pièce 3D choisie dans l'opération, sans que le dessin en vienne : son brut est vu."""
        a, b, c, e = (0, 0, 0), (40, 0, 0), (0, 30, 0), (0, 0, -10)
        f = str(pathlib.Path(tempfile.mkdtemp(), 'piece.stl'))
        stl_write.write_stl(f, np.array([(a, b, c), (a, e, b), (b, e, c), (c, e, a)], dtype=float))
        t = tool()
        op = model.Operation(kind='surface3d', tool_id=t.id, model_path=f)
        s = model.CamSetup(tools=[t], operations=[op], stock3d={'kind': 'marges', 'side': 5.0, 'top': 6.0})
        tp = model.Toolpath(op.id, t.id, [model.Move('rapid', 10, 10, 20), model.Move('rapid', 10, 10, 0.5),
                                          model.Move('plunge', 10, 10, -1), model.Move('feed', 15, 10, -1)])
        d = Document()
        d.plate = None
        box = simulate.stock_of(d, s, [tp])
        self.assertIsNotNone(box)                        # avant : aucun brut, le rapide passait
        self.assertEqual((box.top, box.x1 - box.x0), (6.0, 50.0))
        self.assertIn('descente', ' '.join(i.kind for i in RC.check_output([tp], s, d)))
        op.enabled = False
        self.assertIsNone(simulate.stock_of(d, s))


class RestartThread(unittest.TestCase):
    def job(self, **k):
        d = Document()
        d.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)
        for x in (10, 30):
            d.add(Shape(path=geom.Path([geom.circle((x, 10), 1.65)])))
        t = tool(kind='filetage', diameter=2.4)
        op = model.Operation(kind='taraudage', tool_id=t.id, depth=4.0, thread='M4', **k)
        return d, model.CamSetup(tools=[t], operations=[op]), op

    def test_whole_threads(self):
        """Au milieu d'un filet, la descente et la remontée droites passaient dans la paroi du trou."""
        for k in ({}, {'climb': False}, {'thread_left': True}, {'thread_external': True}):
            d, s, op = self.job(**k)
            full = list(S.compute(d, s, op).moves)
            starts = [i for i, m in enumerate(full) if m.kind != 'rapid' and full[i - 1].kind == 'rapid']
            self.assertEqual(len(starts), 2)
            ends = [i for i, m in enumerate(full) if m.kind != 'rapid' and full[i + 1].kind == 'rapid']
            for a, b, rows in ((starts[0] + 40, starts[0] + 90, (starts[0], ends[0])),
                               (starts[1] + 40, ends[1], (starts[1], ends[1])),
                               (starts[0] + 40, starts[1] + 9, (starts[0], ends[1])),
                               (starts[0] + 40, starts[1], (starts[0], starts[1]))):      # fini à une entrée : là
                restart.choose(op, full, a, b)
                tp = S.compute(d, s, op)
                S.apply_faced_all(s, [tp])
                self.assertIsNotNone(tp.uncut)
                first, last = full[rows[0]], full[rows[1]]
                self.assertEqual((tp.moves[0].x, tp.moves[0].y, tp.moves[2].z), (first.x, first.y, first.z), (k, a, b))
                self.assertEqual((tp.moves[-1].x, tp.moves[-1].y), (last.x, last.y), (k, a, b))
                self.assertEqual(S.old_paths(s, [tp], d), set())
                self.assertEqual(op.restart_from, a)     # le choix reste celui de l'utilisateur

    def test_a_kept_path_is_computed_again(self):
        d, s, op = self.job()
        tp = S.compute(d, s, op)
        full = tp.moves
        restart.choose(op, full, 40, 90)
        tp.uncut = (full, tp.cycles, None)
        tp.moves, tp.cycles = restart.cut(full, 40, 90, 2.0, 0.5), []       # comme avant le 25/12
        self.assertEqual(S.old_paths(s, [tp], d), {op.id})

    def test_other_operations_restart_where_asked(self):
        d, s, op = self.job()
        op.kind = 'percage_fraise'
        s.tools[0].kind = 'fraise'
        full = S.compute(d, s, op).moves
        at = restart.rows(full)[5]
        restart.choose(op, full, at, len(full) - 2)
        tp = S.compute(d, s, op)
        S.apply_faced_all(s, [tp])
        self.assertEqual((tp.moves[0].x, tp.moves[0].y), (full[at].x, full[at].y))


class KeptPaths(unittest.TestCase):
    """Un dessin enregistré : les parcours en défaut recalculés une fois, les justes jamais."""

    def job(self, ops, tools):
        d = Document()
        d.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)
        zone, one, two = (Shape(path=geom.Path([geom.rect(*r)])) for r in (
            (2, 2, 56, 46), (12, 15, 12, 12), (32, 15, 12, 12)))
        for it in (zone, one, two):
            d.add(it)
        items = {'zone': [zone.id], 'inner': [one.id, two.id]}
        for o in ops:
            o.items = items.get(o.name, [])
        return d, model.CamSetup(tools=tools, operations=ops, stock2d={'kind': 'plaque', 'top': 3.0})

    def test_a_restart_over_a_faced_zone_is_not_computed_for_ever(self):
        big, t = tool(diameter=10.0), tool(kind='conique', diameter=8.0, angle=90.0, tip=0.2, number=2)
        face = model.Operation(name='zone', kind='surfacage', tool_id=big.id, depth=0.5, z_start=1.5)
        op = model.Operation(name='inner', kind='vcarve', tool_id=t.id, depth=1.0, safe_z_faced=0.2)
        d, s = self.job([face, op], [big, t])
        tps = S.compute_all(d, s)
        self.assertEqual(S.old_paths(s, tps, d), set())
        full = restart.full_moves(tps[1])
        at = restart.rows(full)
        restart.choose(op, full, at[2], at[-3])
        S.clear_toolpath_cache()
        tps = S.compute_all(d, s)
        self.assertIsNotNone(tps[1].uncut)
        self.assertIsNotNone(tps[1].uncut[2])            # liaisons baissées sur la zone
        self.assertEqual(S.old_paths(s, tps, d), set())  # avant : à recalculer à chaque écriture

    def test_a_kept_facing_too_low(self):
        big = tool(diameter=10.0)
        first = model.Operation(kind='surfacage', depth=0.0)                 # sans outil : rien n'est enlevé
        face = model.Operation(name='zone', kind='surfacage', tool_id=big.id, depth=0.0)
        d, s = self.job([first, face], [big])
        tps = S.compute_all(d, s)
        tp = next(t for t in tps if t.op_id == face.id)
        self.assertEqual(S.old_paths(s, tps, d), set())
        x, y = tp.moves[0].x, tp.moves[0].y
        tp.moves[0:0] = [model.Move('rapid', x, y, 5.0), model.Move('rapid', x, y, 1.0)]     # le dessus cru à Z 0
        self.assertEqual(S.old_paths(s, tps, d), {face.id})


class Crests(unittest.TestCase):
    """Surfaçage à la boule ou au cône : ses crêtes dépassent de Z 0."""

    def job(self, face_tool, kind='percage_fraise', at=None, **face):
        d = Document()
        d.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)
        d.add(Shape(path=geom.Path([geom.circle((20, 20), 2.0)])))
        t = tool(kind='filetage' if kind == 'taraudage' else 'fraise', number=2)
        ops = [model.Operation(kind='surfacage', tool_id=face_tool.id, depth=0.0, **face),
               model.Operation(kind=kind, tool_id=t.id, depth=2.0, thread='M4', items=[d.layers[0].items[0].id])]
        return d, model.CamSetup(tools=[face_tool, t], operations=ops, stock2d={'kind': 'plaque', 'top': 3.0})

    CONE = dict(kind='conique', diameter=8.0, angle=90.0, tip=0.2, stepover=0.4)
    BALL = dict(kind='boule', diameter=6.0, stepover=0.4)

    def test_height(self):
        from vectordrive.cam import travel
        for k, high in ((self.CONE, 1.5), (self.BALL, 3 - (9 - 1.2 ** 2) ** 0.5), ({'diameter': 10.0}, 0.0)):
            d, s = self.job(tool(**k))
            self.assertAlmostEqual(travel.faced_top(s, s.operations[1], 3.0, d), high)
            s.operations[0].depth = 0.5                  # plus bas d'autant
            self.assertAlmostEqual(travel.faced_top(s, s.operations[1], 3.0, d), max(0.0, high - 0.5))
        d, s = self.job(tool(**{**self.CONE, 'stepover': 1.5}))      # les passes ne se touchent pas
        self.assertEqual(travel.faced_top(s, s.operations[1], 3.0, d), 3.0)

    def test_no_rapid_in_them(self):
        """Avant : le cycle gardé, sa course rapide finie sous la crête."""
        for kind in ('percage_fraise', 'taraudage'):
            d, s = self.job(tool(**self.CONE), kind)
            face, tp = S.compute_all(d, s)
            self.assertEqual(tp.cycles, [])
            self.assertGreaterEqual(min(m.z for m in tp.moves[:3] if m.kind == 'rapid'), 1.5)
            self.assertEqual(S.old_paths(s, [face, tp], d), set())
            flat, s2 = self.job(tool(diameter=10.0), kind)
            kept = S.compute_all(flat, s2)[1]            # après une fraise droite : comme avant
            self.assertNotEqual(kept.cycles, [])
            kept.op_id, kept.tool_id = tp.op_id, tp.tool_id      # gardé d'une session d'avant : recalculé
            self.assertEqual(S.old_paths(s, [face, kept], d), {tp.op_id})

    def test_no_low_link_over_them(self):
        d, s = self.job(tool(**self.CONE), z_start=1.0)
        self.assertFalse(S.flat_floor(s.operations[0], s.tools[0]))
        self.assertTrue(S.flat_floor(s.operations[0], tool(diameter=10.0)))


class StockCost(unittest.TestCase):
    def test_extent_kept_with_its_triangles(self):
        from types import SimpleNamespace
        from vectordrive.core import stock3d
        s = model.CamSetup(stock3d={'kind': 'marges', 'side': 1.0, 'top': 2.0})
        m = SimpleNamespace(triangles=np.array([[(0, 0, 0), (10, 0, 0), (0, 5, -3)]], dtype=np.float32))
        self.assertEqual(stock3d.box_for(None, s, m).x1, 11.0)
        kept = m._extent
        stock3d.box_for(None, s, m)
        self.assertIs(m._extent, kept)                   # pas refaite
        m.triangles = m.triangles * 2
        self.assertEqual(stock3d.box_for(None, s, m).x1, 21.0)
        m.triangles = np.zeros((0, 3, 3), dtype=np.float32)
        self.assertIsNone(stock3d.box_for(None, s, m))


if __name__ == '__main__':
    unittest.main()
