"""Round « dfao3 » (26/12), FAO : sortie tournée jugée contre le vrai brut, bruts de plusieurs pièces 3D, filets
entiers dans les panneaux, passes qui ne se touchent pas, endroits étroits et même numéro T dits, débord d'un détourage
enroulé."""
import math
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, panels, post, preflight, rapid_check as RC, simulate, strategies as S  # noqa: E402
from vectordrive.cam import wrap as WR  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402
from vectordrive.io import stl_write  # noqa: E402

app = QApplication.instance() or QApplication([])


def drawing(*contours, w=100, h=80):
    d = Document()
    d.plate = Plate(x=0, y=0, width=w, height=h, thickness=10)
    ids = []
    for c in contours:
        it = Shape(path=geom.Path(c if isinstance(c, list) else [c]))
        d.add(it)
        ids.append(it.id)
    return d, ids


def polygon(*pts):
    return geom.Contour([geom.Line(a, b) for a, b in zip(pts, pts[1:] + pts[:1])], True)


def tool(tid='f', diameter=2.0, **k):
    return model.CamTool(**{'id': tid, 'name': tid, 'kind': 'fraise', 'diameter': diameter, 'number': 1, 'feed': 600,
                            'plunge': 100, 'spindle': 8000, 'step_down': 1.0, 'cut_length': 20, **k})


def job(ops, tools, **k):
    return model.CamSetup(tools=list(tools), operations=list(ops), **k)


def blocking(issues):
    return [i.kind for i in issues if i.level == RC.BLOQUANT]


def iso(moves):
    return '\n'.join(['G90 G54', 'T1 M6', 'S8000 M3'] + [
        f'G{0 if m.kind == "rapid" else 1} X{m.x:.4f} Y{m.y:.4f} Z{m.z:.4f}' + ('' if m.kind == 'rapid' else ' F150')
        for m in moves] + ['M30', ''])


class Window(unittest.TestCase):
    """La vérification des rapides d'une sortie tournée."""

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        self.addCleanup(self.close)
        self.cp = w.cam_panel
        self.doc = self.cp.doc
        self.doc.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)

    def close(self):
        timer = getattr(self.w.program_panel, 'rapid_timer', None)
        if timer is not None:
            timer.stop()
        self.w.modified = False
        for d in list(self.w.docs):
            d.modified = False
        self.w.close()
        app.processEvents()

    def turned(self, tps, how):
        """Ce que dit la vérification du programme écrit et de ses parcours, tournés comme à l'écriture."""
        s = self.cp.setup()
        s.output_orient = how
        self.cp.save(s)
        self.cp.toolpaths = tps
        out, origin, _box = post.oriented(tps, how, (0, 0, 60, 50), self.cp.program_origin(), self.cp._stock_box(), s)
        ox, oy = origin or (0.0, 0.0)
        moves = [model.Move(m.kind, m.x - ox, m.y - oy, m.z) for tp in out for m in tp.moves]
        got = blocking(self.cp.rapid_issues(out, [('p.nc', iso(moves))]))
        self.assertEqual(bool(blocking(self.cp.rapid_issues(out))), bool(got))
        return got

    def test_beside_a_stock_smaller_than_the_plate(self):
        """Un trou plus bas que le dessus du brut, à côté de lui : bloqué à tort quand la sortie était tournée."""
        small = Shape(path=geom.Path([geom.rect(5, 5, 20, 20)]))
        self.doc.add(small)
        t = tool()
        op = model.Operation(id='o', kind='poche', tool_id='f', depth=2.0)
        self.cp.save(job([op], [t], stock2d={'kind': 'contour', 'top': 7.0, 'item': small.id}))

        def at(x, y):
            return [model.Toolpath('o', 'f', [model.Move(k, x, y, z) for k, z in (
                ('rapid', 20), ('rapid', 1.5), ('plunge', -2), ('rapid', 20))])]
        for how in ('r90a', 'r90h', 'r180', 'miroir_x', 'miroir_y'):
            if how in post.ORIENTATIONS:
                self.assertEqual(self.turned(at(50, 12), how), [], how)
                self.assertTrue(self.turned(at(10, 12), how), how)       # dans le brut : toujours dit

    def test_a_round_part(self):
        """Un tracé enroulé descend le long du cylindre : bloqué à tort, la matière était prise partout à Z 0."""
        line = Shape(path=geom.Path([geom.rect(48, 20, 6, 6)]))
        self.doc.add(line)
        op = model.Operation(id='o', kind='gravure', tool_id='f', depth=0.3, items=[line.id], safe_z=2.0,
                             wrap='cylindre_y', wrap_radius=31.0, wrap_origin=30.0)
        self.cp.save(job([op], [tool()]))
        tps = S.compute_all(self.doc, self.cp.setup())
        self.assertLess(min(m.z for m in tps[0].moves if m.kind == 'rapid'), 0.0)
        for how in ('normal', 'r90a', 'r180'):
            self.assertEqual(self.turned(tps, how), [], how)
        low = [model.Toolpath('o', 'f', [model.Move(k, x, 30, z) for k, x, z in (
            ('rapid', 30, 5), ('rapid', 30, -2), ('plunge', 30, -3), ('rapid', 30, 5))])]
        self.assertTrue(self.turned(low, 'r90a'))        # dans le cylindre : dit

    def test_the_panels_know_the_threads(self):
        ops = [model.Operation(id=k, kind=k, tool_id='f') for k in ('taraudage', 'contour')]
        self.cp.save(job(ops, [tool()]))
        with mock.patch.object(panels, 'split', return_value={}) as split, \
                mock.patch('vectordrive.ui.cam_panel.QMessageBox'):
            self.cp.write_panels('', [], [], {}, 'p.nc', None)
        self.assertEqual({'taraudage'}, split.call_args.args[-1])

    def test_a_cylinder_that_was_a_cone(self):
        """Le second rayon d'un cône reste dans l'opération : deux tracés du même cylindre, deux pièces rondes."""
        ops = [model.Operation(kind='gravure', tool_id='f', wrap='cylindre_y', wrap_radius=31.0, wrap_origin=30.0,
                               wrap_radius2=r) for r in (0.0, 25.0)]
        self.assertIsNotNone(WR.round_stock(ops))
        for o in ops:
            o.wrap, o.wrap_length = 'cone_y', 50.0
        self.assertIsNone(WR.round_stock(ops))           # deux vrais cônes différents


class Warnings(unittest.TestCase):
    def cut(self, contours, side, diameter=3.0):
        d, ids = drawing(*contours)
        op = model.Operation(kind='contour', tool_id='f', side=side, depth=1.0, items=ids)
        return S.compute(d, job([op], [tool(diameter=diameter)]), op).warnings

    def test_narrow_slot_next_to_pieces_too_close(self):
        """Une fente où l'outil n'entre pas : tue dès que deux autres pièces étaient trop proches."""
        slot = polygon((10, 10), (30, 10), (30, 30), (21, 30), (21, 15), (19, 15), (19, 30), (10, 30))
        near = [geom.rect(50, 10, 10, 10, 0), geom.rect(61, 10, 10, 10, 0)]
        alone = [w for w in self.cut([slot], 'exterieur') if 'n\'entre pas' in w]
        both = self.cut([slot, *near], 'exterieur')
        self.assertEqual(len(alone), 1)
        self.assertTrue([w for w in both if 'trop proche' in w])
        self.assertEqual([w for w in both if 'n\'entre pas' in w], alone)
        self.assertFalse([w for w in self.cut(near, 'exterieur') if 'n\'entre pas' in w])    # déjà dit

    def test_narrow_arm_next_to_a_contour_too_small(self):
        arm = polygon((10, 10), (30, 10), (30, 19), (50, 19), (50, 21), (30, 21), (30, 30), (10, 30))
        small = geom.rect(80, 10, 2, 20, 0)
        alone = [w for w in self.cut([arm], 'interieur') if 'n\'entre pas' in w]
        both = self.cut([arm, small], 'interieur')
        self.assertEqual(len(alone), 1)
        self.assertTrue([w for w in both if 'plus étroit' in w])
        self.assertEqual([w for w in both if 'n\'entre pas' in w], alone)

    def test_same_number_for_two_cones(self):
        """Une pointe à 30° et une à 60°, toutes deux T7 : une seule est dans le magasin."""
        def said(**k):
            d, ids = drawing(geom.rect(5, 5, 10, 10, 0))
            tools = [tool(i, 6.0, kind='conique', number=7, **{'tip': 0.1, 'angle': 30.0, **m}) for i, m in
                     (('a', {}), ('b', k))]
            s = job([model.Operation(kind='gravure', tool_id=i, depth=0.3, items=ids) for i in 'ab'], tools)
            return [t for _lv, t in preflight.inspect(d, s, S.compute_all(d, s)).notes if t.startswith('T7 ')]
        self.assertEqual(said(), [])                     # la même fiche deux fois
        self.assertEqual(len(said(angle=60.0)), 1)
        self.assertEqual(len(said(tip=0.5)), 1)

    def bite(self, contour, dia, depth, **k):
        """Le débord dit (mm), 0 : aucun avis."""
        d, ids = drawing(contour)
        op = model.Operation(**{'kind': 'contour', 'tool_id': 'f', 'depth': depth, 'items': ids, 'wrap': 'cylindre_y',
                                'wrap_radius': 30.0, 'wrap_origin': 50.0, **k})
        said = [w for w in S.compute_all(d, job([op], [tool(diameter=dia)]))[0].warnings if 'au-delà du trait' in w]
        self.assertLess(len(said), 2)
        return float(said[0].split('jusqu\'à ')[1].split(' mm')[0]) if said else 0.0

    def test_no_bite_where_there_is_none(self):
        """Ni sur le dessus de la pièce, ni avec une surépaisseur, ni du côté où le bout passe au-dessus de la pièce."""
        top, side = geom.circle((50, 30), 5.0), geom.rect(62, 10, 10, 10, 0)
        self.assertLess(self.bite(top, 6.0, 0.5), 0.1)           # à cheval sur la génératrice du dessus
        self.assertEqual(0.0, self.bite(top, 6.0, 0.5, wrap_radius=300.0))
        full = self.bite(side, 6.0, 0.5)
        self.assertAlmostEqual(full, 0.88, delta=0.03)
        self.assertAlmostEqual(self.bite(side, 6.0, 0.5, lead_in=5.0, lead_out=5.0), full, delta=0.03)
        self.assertAlmostEqual(self.bite(side, 6.0, 0.5, stock=1.0, finish=True), full, delta=0.03)
        self.assertLess(self.bite(side, 6.0, 0.5, stock=1.0), 0.3)
        self.assertEqual(0.0, self.bite(side, 2.0, 0.2, kind='poche'))
        cone = {'wrap': 'cone_y', 'wrap_radius2': 15.0, 'wrap_length': 80.0}     # deux fois plus mince à Y 80
        self.assertAlmostEqual(self.bite(geom.rect(45, 60, 10, 10, 0), 6.0, 0.5, **cone), 1.32, delta=0.06)

    def test_wrapped_contour_cuts_beyond_the_line(self):
        """Fraise verticale tenue à son rayon du trait à plat : enroulée, elle mord la pièce de côté. Mesuré vu de
        dessus : ce que l'outil balaie dans la pièce posée sur le cylindre (assez profond pour y toucher partout)."""
        R = 30.0
        for kind, side, dia, depth in (('contour', 'exterieur', 6.0, 0.5), ('contour', 'interieur', 4.0, 3.0),
                                       ('poche', 'exterieur', 4.0, 3.0)):
            d, ids = drawing(geom.rect(62, 10, 10, 10, 0))
            op = model.Operation(kind=kind, tool_id='f', depth=depth, side=side, items=ids, wrap='cylindre_y',
                                 wrap_radius=R, wrap_origin=50.0)
            tp = S.compute_all(d, job([op], [tool(diameter=dia)]))[0]
            edge = shapely.get_coordinates(shapely.segmentize(shapely.box(62, 10, 72, 20).exterior, 0.02))
            part = shapely.Polygon([(50 + R * math.sin((x - 50) / R), y) for x, y in edge])
            swept = shapely.LineString([(m.x, m.y) for m in tp.moves if m.kind == 'feed']).buffer(dia / 2, quad_segs=32)
            beyond = swept.intersection(part) if (kind, side) == ('contour', 'exterieur') else swept.difference(part)
            pts = shapely.points(shapely.get_coordinates(shapely.segmentize(beyond, 0.2)))
            bite = float(shapely.distance(part.boundary, pts).max())
            self.assertGreater(bite, 0.4)
            said = [w for w in tp.warnings if 'au-delà du trait' in w]
            self.assertEqual(len(said), 1, (kind, side))
            self.assertAlmostEqual(float(said[0].split('jusqu\'à ')[1].split(' mm')[0]), bite, delta=0.03)
        op.wrap_radius, op.wrap_origin = 300.0, 67.0     # presque plat : rien
        self.assertFalse([w for w in S.compute(d, job([op], [tool()]), op).warnings if 'au-delà du trait' in w])


class Passes(unittest.TestCase):
    """Des passes plus écartées que l'outil n'est large laissent des bandes de brut."""

    def facing(self, stepover, kind='fraise', **k):
        d, ids = drawing(*[geom.circle((x, 5 + x * 0.3), 1.5) for x in range(10, 90, 4)], h=40)
        ops = [model.Operation(kind='surfacage', tool_id='s', depth=0.0),
               model.Operation(kind='percage', tool_id='p', depth=3.0, items=ids)]
        s = job(ops, [tool('s', 10.0, stepover=stepover, kind=kind, **k), tool('p', 3.0, kind='foret', number=2)],
                stock2d={'kind': 'plaque', 'top': 3.0})
        tps = S.compute_all(d, s)
        said = [w for w in tps[0].warnings if 'restent pleins' in w]
        return said, blocking(RC.check_toolpaths(tps, s, d))

    def test_facing(self):
        """Les perçages d'après descendaient en rapide dans les bandes, à 0,5 mm de la plaque : brut de 3 mm."""
        for stepover, wide in ((0.4, False), (1.0, False), (1.3, True), (2.5, True)):
            said, bad = self.facing(stepover)
            self.assertEqual(len(said), int(wide), stepover)
            self.assertEqual(bad, [], stepover)

    def test_facing_with_a_drill(self):
        """Un foret perdait son recouvrement : les crêtes étaient comptées à 0,4 fois son diamètre."""
        self.assertEqual(self.facing(0.9, 'foret', angle=118.0)[1], [])

    def test_roughing_a_solid(self):
        f = str(pathlib.Path(tempfile.mkdtemp(), 'piece.stl'))
        stl_write.write_stl(f, block(0))
        for kind, start in (('ebauche3d', 'ébauche 3D'), ('surface3d', 'surface 3D')):
            for stepover in (0.4, 1.3):
                op = model.Operation(kind=kind, tool_id='f', model_path=f, step_down=2.0, resolution=0.3)
                s = job([op], [tool(diameter=3.0, stepover=stepover)],
                        stock3d={'kind': 'marges', 'side': 4.0, 'top': 1.5})
                got = S.compute(drawing()[0], s, op).warnings
                said = [w for w in got if w.startswith(start + ' : passes écartées')]
                self.assertEqual(len(said), int(stepover > 1), (kind, stepover))


def block(x, w=30, h=24, t=4, m=4):
    """Un tronc de pyramide (triangles)."""
    a = [(x, 0, 0), (x + w, 0, 0), (x + w, h, 0), (x, h, 0)]
    b = [(x + m, m, t), (x + w - m, m, t), (x + w - m, h - m, t), (x + m, h - m, t)]
    out = [(b[0], b[1], b[2]), (b[0], b[2], b[3]), (a[0], a[2], a[1]), (a[0], a[3], a[2])]
    for i in range(4):
        j = (i + 1) % 4
        out += [(a[i], a[j], b[j]), (a[i], b[j], b[i])]
    return np.array(out, dtype=float)


class SeveralParts(unittest.TestCase):
    def test_the_stock_of_every_part(self):
        """Deux pièces 3D de deux fichiers : un rapide à travers le brut de la seconde passait sans un mot."""
        folder = tempfile.mkdtemp()
        files = [str(pathlib.Path(folder, n)) for n in ('a.stl', 'b.stl')]
        for f, x in zip(files, (0, 60)):
            stl_write.write_stl(f, block(x))
        for kind, side in (('marges', 0.0), ('bloc', 0.0), ('rond', 0.0)):
            d, _ids = drawing(w=120, h=50)
            ops = [model.Operation(id=k, kind='ebauche3d', tool_id='f', model_path=f, step_down=2.0)
                   for k, f in zip('ab', files)]
            s = job(ops, [tool(diameter=3.0)], stock3d={'kind': kind, 'side': side, 'top': 1.5, 'sx': 32.0, 'sy': 26.0,
                                                        'sz': 10.0, 'diameter': 40.0})
            tps = [model.Toolpath(k, 'f', [model.Move('rapid', x - 12, 12, 20), model.Move('rapid', x - 12, 12, 1),
                                           model.Move('rapid', x + 42, 12, 1), model.Move('rapid', x + 42, 12, 20)])
                   for k, x in zip('ab', (0, 60))]
            self.assertEqual([len(blocking(RC.check_toolpaths([tp], s, d))) for tp in tps], [1, 1], kind)
            self.assertEqual(len(blocking(RC.check_toolpaths(tps, s, d))), 2, kind)   # avant : le premier seulement
            box = simulate.stock_of(d, s, tps)
            self.assertEqual(box.inside(np.array([15.0, 45.0, 75.0]), np.full(3, 12.0)).tolist(), [True, False, True])

    def test_two_parts_in_one_block(self):
        """Deux pièces taillées dans le même bloc : un seul bloc, celui d'avant."""
        folder = tempfile.mkdtemp()
        files = [str(pathlib.Path(folder, n)) for n in ('a.stl', 'b.stl')]
        for f, x in zip(files, (0, 34)):
            stl_write.write_stl(f, block(x))
        ops = [model.Operation(kind='ebauche3d', tool_id='f', model_path=f) for f in files]
        s = job(ops, [tool()], stock3d={'kind': 'bloc', 'top': 1.0, 'sx': 140.0, 'sy': 60.0, 'sz': 10.0})
        box = simulate.stock_of(drawing()[0], s)
        self.assertEqual((box.x0, box.x1, box.top), (-55.0, 85.0, 1.0))


class Panels(unittest.TestCase):
    def test_threads_stay_whole(self):
        """Un trou taraudé à la fraise sur le bord de deux panneaux : chaque moitié du filet était dans un programme, et
        la fraise descendait droit dans la paroi à chaque demi-tour."""
        d, ids = drawing(*[geom.circle(c, 2.5) for c in ((50, 20), (49, 40), (20, 40), (51, 60))])
        op = model.Operation(id='o', kind='taraudage', tool_id='t', thread='M5', depth=5.0, items=ids)
        tp = S.compute(d, job([op], [tool('t', 3.5, kind='filetage')]), op)
        self.assertEqual(sum(m.kind == 'plunge' and m.z < 0 for m in tp.moves), 4)
        grid = panels.plan((0, 0, 100, 80), 50, 80)

        def cuts(moves):
            return sorted((m.kind, m.x, m.y, m.z) for m in moves if m.kind != 'rapid')
        got = panels.split([tp], grid, threads={'o'})
        self.assertEqual([len(p[0].cycles) for p in got.values()], [2, 2])
        self.assertEqual(cuts(m for p in got.values() for m in p[0].moves), cuts(tp.moves))
        for p in got.values():
            moves = p[0].moves
            self.assertFalse([b for a, b in zip(moves, moves[1:]) if (a.x, a.y, a.z) == (b.x, b.y, b.z)])
            self.assertEqual((moves[0].kind, moves[-1].kind, moves[0].z, moves[-1].z), ('rapid', 'rapid', 2.0, 2.0))
            for a, b in zip(moves, moves[1:]):           # d'un trou à l'autre : au dégagement
                if b.kind == 'rapid' and (a.x, a.y) != (b.x, b.y):
                    self.assertEqual((a.z, b.z), (2.0, 2.0))
        other = panels.split([tp], grid)                 # une poche, un contour : coupés au bord, comme avant
        self.assertNotEqual(cuts(m for p in other.values() for m in p[0].moves), cuts(tp.moves))


if __name__ == '__main__':
    unittest.main()
