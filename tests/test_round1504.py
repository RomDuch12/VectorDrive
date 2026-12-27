"""Round « dsolide » (26/12) : la modélisation 3D. Congés et chanfreins sur une pièce en dépouille, faces en contact
d'un assemblage STEP, fichier d'origine écrasé par un de ses corps, esquisse après Ctrl+Z, contour fermé par un coin
partagé, moule en deux moitiés, vis d'un trou fraisé ou taraudé dessous. Les volumes attendus viennent d'une formule ou
d'une construction qui ne se sert pas du code jugé."""
import hashlib
import math
import os
import pathlib
import re
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402  (réglages et dossiers isolés)

import manifold3d as M  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from vectordrive.core import brep as B  # noqa: E402
from vectordrive.core import edge_blend as EB  # noqa: E402
from vectordrive.core import holes3d, screwfit  # noqa: E402
from vectordrive.core import mechanics as ME  # noqa: E402
from vectordrive.core import sketch as SK  # noqa: E402
from vectordrive.core import solids as SO  # noqa: E402
from vectordrive.core import stepgen as G  # noqa: E402
from vectordrive.io import model3d  # noqa: E402
from vectordrive.io import step_extract as X  # noqa: E402
from vectordrive.ui.sketch_editor import SketchEditor  # noqa: E402
from vectordrive.ui.step_edit_dialog import StepBodiesDialog  # noqa: E402

app = QApplication.instance() or QApplication([])


def solid(man):
    return SO._solid(man, 'v')


def trunk(deg, length=60.0, width=40.0, height=20.0):
    """Un bloc en dépouille de `deg` degrés : l'enveloppe de ses huit sommets."""
    t = math.tan(math.radians(deg)) * height
    return M.Manifold.hull_points(np.array(
        [[0, 0, 0], [length, 0, 0], [length, width, 0], [0, width, 0], [t, t, height], [length - t, t, height],
         [length - t, width - t, height], [t, width - t, height]], np.float32))


def tilted_cylinder(n1, n2, q, r, half=60.0):
    """Le cylindre plein de rayon `r` tangent, du dedans, aux deux plans de normales `n1`, `n2` (vers la matière) qui
    passent par `q` : son axe est à `r` de chacun."""
    ax = np.cross(n1, n2)
    ax = ax / np.linalg.norm(ax)
    c = np.linalg.solve(np.array([n1, n2, ax]), [n1 @ q + r, n2 @ q + r, ax @ q])
    v = np.cross(ax, n1)
    return M.Manifold.hull_points(np.array(
        [c + ax * k + r * (math.cos(g) * n1 + math.sin(g) * v) for k in (-half, half)
         for g in np.linspace(0, 2 * math.pi, 256, endpoint=False)], np.float32))


class TestEdges(unittest.TestCase):
    """Le bout d'une arête qu'une face penchée arrête."""

    def test_fillet_on_a_drafted_block(self):
        for deg in (1.0, 3.0, 10.0):
            for r in (2.0, 5.0):
                a = math.radians(deg)
                f = solid(trunk(deg))
                t = math.tan(a) * 20.0
                out = EB.apply(f, {'kind': 'fillet', 'radius': r, 'picks': [[t / 2, t / 2, 10.0]]}).manifold()
                # attendu : le bloc moins ce qui sépare l'arête (à l'origine) du cylindre tangent aux deux parois
                n1 = np.array([math.cos(a), 0.0, -math.sin(a)])
                n2 = np.array([0.0, math.cos(a), -math.sin(a)])
                axis = np.cross(n1, n2) / np.linalg.norm(np.cross(n1, n2))
                heart = np.linalg.solve(np.array([n1, n2, axis]), [r, r, 0.0])
                corner = M.Manifold.hull_points(np.array(
                    [axis * k + d for k in (-60.0, 60.0) for d in (-heart, heart - n1 * r, heart - n2 * r)],
                    np.float32))
                want = f.manifold() - (corner - tilted_cylinder(n1, n2, np.zeros(3), r))
                self.assertLess((out - want).volume(), 0.002 * r * r * 20, (deg, r))      # aucun coin laissé
                facets = EB.CHORD_TOL * math.pi / 2 * r * 20.5                            # l'arc est en cordes
                self.assertLess((want - out).volume(), facets, (deg, r))                  # rien de trop retiré

    def test_every_edge_of_a_drafted_block(self):
        for deg, r in ((3.0, 1.0), (8.0, 3.0)):
            f = solid(trunk(deg))
            chains = EB.sharp_chains(f)
            self.assertEqual(len(chains), 12)
            out = EB.apply(f, {'kind': 'fillet', 'radius': r, 'picks': [c.middle() for c in chains]}).manifold()
            a = math.radians(deg)                        # attendu : l'enveloppe de huit sphères
            n = np.array([[-math.cos(a), 0, math.sin(a)], [math.cos(a), 0, math.sin(a)], [0, -math.cos(a), math.sin(a)],
                          [0, math.cos(a), math.sin(a)], [0, 0, 1], [0, 0, -1]])
            p = np.array([[0, 0, 0], [60, 0, 0], [0, 0, 0], [0, 40, 0], [0, 0, 20], [0, 0, 0]], float)
            balls = []
            for x in (0, 1):
                for y in (2, 3):
                    for z in (4, 5):
                        N = n[[x, y, z]]
                        c = np.linalg.solve(N, (N * p[[x, y, z]]).sum(axis=1) - r)
                        balls.append(M.Manifold.sphere(r, 128).translate(tuple(c)))
            want = M.Manifold.batch_hull(balls)
            self.assertLess((out - want).volume() + (want - out).volume(), 5e-4 * want.volume(), (deg, r))

    def test_inner_edge_between_slanted_ends(self):
        """Un coin rentrant entre un dessous et un dessus penchés : la matière ajoutée les rejoint, ni plus ni moins."""
        pts = [(0, 0), (40, 0), (40, 20), (20, 20), (20, 40), (0, 40)]
        bar = M.CrossSection([pts]).extrude(60).translate((0, 0, -20))
        slab = M.Manifold.cube((200, 200, 60)).translate((-100, -100, 0))
        for top, low in (((-10, 2), (-5, 4)), ((16, -1), (2, -12)), ((1, -4), (-11, -7))):
            cut = slab.rotate((*top, 0)).translate((20, 20, 18)) + \
                slab.translate((0, 0, -60)).rotate((*low, 0)).translate((20, 20, 0))
            s = solid(bar - cut)
            edge = [c for c in EB.sharp_chains(s) if not c.convex]
            self.assertEqual(len(edge), 1)
            out = EB.apply(s, {'kind': 'chamfer', 'radius': 5.0, 'picks': [edge[0].middle()]}).manifold()
            tri = M.CrossSection([[(20, 20), (25, 20), (20, 25)]]).extrude(60).translate((0, 0, -20))
            want = (bar + tri) - cut
            self.assertLess((out - want).volume() + (want - out).volume(), 0.05, (top, low))

    def test_edges_stopped_by_a_round_notch(self):
        """Une encoche ronde coupe l'arête du dessus : chaque moitié est chanfreinée, sans entamer autre chose, et le
        volume relu pour l'opération suivante est celui qu'on voit (58 mm³ du chanfrein revenaient)."""
        for radius, off in ((10.0, 3.0), (10.0, 0.0), (4.0, 1.2)):
            notch = M.Manifold.cylinder(40, radius, radius, 96).translate((40, off, -10))
            s = solid(M.Manifold.cube((80, 40, 15)) - notch)
            edges = [c.middle() for c in EB.sharp_chains(s) if c.convex and np.abs(c.points[:, 1]).max() < 1e-4
                     and np.abs(c.points[:, 2] - 15).max() < 1e-4]
            self.assertEqual(len(edges), 2)
            out = EB.apply(s, {'kind': 'chamfer', 'radius': 3.0, 'picks': edges})
            again = out.manifold()
            self.assertAlmostEqual(again.volume(), out.volume(), delta=0.05)
            tool = M.Manifold.hull_points(np.array(
                [(x, y, z) for x in (-5, 85) for y, z in ((-1, 11), (4, 16), (-1, 16))], np.float32))
            want = s.manifold() - tool
            self.assertLess((want - again).volume(), 0.01, (radius, off))            # rien de trop retiré
            self.assertLess((again - want).volume(), 0.012 * tool.volume(), (radius, off))

    def test_a_notch_smaller_than_the_chamfer(self):
        """Une encoche ronde qui s'élargit sous l'arête : sa petite facette n'arrête pas tout le chanfrein (il restait
        jusqu'à 5,4 mm³ de matière sur l'arête choisie)."""
        for radius, off in ((10.0, 3.0), (4.0, 2.8), (3.0, 2.0), (2.0, 1.5)):
            notch = M.Manifold.cylinder(40, radius, radius, 96).translate((40, off, -10))
            s = solid(M.Manifold.cube((80, 40, 15)) - notch)
            edges = [c.middle() for c in EB.sharp_chains(s) if c.convex and np.abs(c.points[:, 1]).max() < 1e-4
                     and np.abs(c.points[:, 2] - 15).max() < 1e-4]
            out = EB.apply(s, {'kind': 'chamfer', 'radius': 3.0, 'picks': edges})
            tool = M.Manifold.hull_points(np.array(
                [(x, y, z) for x in (-5, 85) for y, z in ((-1, 11), (4, 16), (-1, 16))], np.float32))
            self.assertAlmostEqual(s.volume() - out.volume(), (tool ^ s.manifold()).volume(), delta=0.05,
                                   msg=(radius, off))

    def test_the_real_limit_still_holds(self):
        """Un rayon plus large que la face reste refusé, dépouille ou pas."""
        for deg in (0.0, 3.0):
            with self.assertRaises(EB.EdgeBlendError):
                EB.apply(solid(trunk(deg)), {'kind': 'fillet', 'radius': 45.0, 'picks': [[0.5, 0.5, 10.0]]})


def rect(x0, y0, x1, y1):
    return B.rounded_rect(x0, y0, x1, y1, 0)


class _Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def model(self, bodies, name='x.step', turn=None):
        for b in bodies:
            b.matrix = turn
        B.write(self.path(name), bodies)
        return model3d.from_step(self.path(name))


class TestTouchingBodies(_Files):
    """Dans un assemblage, la matière d'une face est celle de son corps, pas celle du voisin qui la touche."""

    PLATES = staticmethod(lambda: [B.Body('bas', [B.Slab(0, 20, [rect(-40, -30, 40, 30), B.Circle(10, 5, 5)])]),
                                   B.Body('haut', [B.Slab(20, 35, [rect(-35, -25, 35, 25), B.Circle(10, 5, 5)])]),
                                   B.Body('pion', [B.Slab(0, 40, [B.Circle(10, 5, 5)])])])

    def test_normals_and_hollows(self):
        for axis in ((0, 0, 1), (1, 0, 0), (0, 1, 0)):       # posé, puis couché (redressé à la lecture)
            m = self.model(self.PLATES(), turn=B.compose(B.translation(3, 5, 7), B.placement((0, 0, 0), axis)))
            tris, owner, body = np.asarray(m.triangles, float), m.face_ids(), m.body_ids()
            planes = holes = 0
            for f, k in enumerate(m.face_kinds):
                own = np.flatnonzero(owner == f)
                t = tris[own]
                n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]).sum(axis=0)
                if k['genre'] == 'plan':
                    # dehors : à l'opposé du reste du corps (chaque corps d'ici est convexe, trous mis à part)
                    mine = tris[body == body[own[0]]].reshape(-1, 3)
                    out = np.asarray(k['normale'], float)
                    self.assertLess(float((mine @ out).max()), float((t[0] @ out).mean()) + 1e-3, (axis, f))
                    self.assertGreater(float(n @ out), 0.0)
                    planes += 1
                elif k['genre'] == 'cylindre':
                    self.assertEqual(bool(k['creux']), m.body_name(int(body[own[0]])) != 'pion', (axis, f))
                    holes += bool(k['creux'])
            self.assertEqual((planes, holes > 0), (14, True))

    def test_a_surface_model_keeps_its_pin(self):
        """Le même assemblage écrit en surfaces, sans solide : coques fermées, la goupille est pleine ; coques
        ouvertes, on ne sait pas, mais elle reste tenue par les alésages."""
        self.model(self.PLATES())
        path = pathlib.Path(self.path('x.step'))
        text = re.sub(r"MANIFOLD_SOLID_BREP\(('[^']*'),(#\d+)\)", r'SHELL_BASED_SURFACE_MODEL(\1,(\2))',
                      path.read_text(encoding='latin-1')).replace('ADVANCED_BREP_SHAPE', 'MANIFOLD_SURFACE_SHAPE')
        for shell in ('CLOSED_SHELL', 'OPEN_SHELL'):
            path.write_text(text.replace('CLOSED_SHELL', shell), encoding='latin-1')
            m = model3d.from_step(str(path))
            self.assertEqual(m.body_count(), 3)
            self.assertEqual({(j.a, j.b): j.kind for j in ME.joints(m)},
                             {(0, 1): 'appui', (0, 2): 'pivot_glissant', (1, 2): 'pivot_glissant'}, shell)
            if shell == 'CLOSED_SHELL':
                self.assertEqual(holes3d.find(m), [])

    def test_a_dowel_pin_is_not_a_hole_to_drill(self):
        plate, _top, pin = self.PLATES()
        self.assertEqual(len(holes3d.find(self.model([plate]))), 1)              # seule : son trou
        self.assertEqual(holes3d.find(self.model([plate, pin])), [])             # la goupille est dedans

    def test_the_upper_plate_lifts_off(self):
        plate, top, _pin = self.PLATES()
        plate.slabs[0].loops, top.slabs[0].loops = plate.slabs[0].loops[:1], top.slabs[0].loops[:1]
        m = self.model([plate, top])
        moves = ME.motions(m)
        self.assertEqual([(x.body, x.kind) for x in moves], [(1, 'translation')])
        np.testing.assert_allclose(moves[0].axis, (0, 0, 1), atol=1e-6)          # vers le haut, pas dans la plaque
        self.assertEqual(ME.collisions(ME.body_manifolds(m)[0], moves), [])

    def test_a_mould_in_two_halves_opens(self):
        """Une empreinte ronde coupée en deux au plan de joint : les moitiés s'écartent, elles ne coulissent pas."""
        up = B.Body('haut', [B.Slab(0, 50, [B.Poly([(-30, 0), (-10, 0), (10, 0), (30, 0), (30, 25), (-30, 25)],
                                                   [0, -1.0, 0, 0, 0, 0])])])
        low = B.Body('bas', [B.Slab(0, 50, [B.Poly([(-30, 0), (-30, -25), (30, -25), (30, 0), (10, 0), (-10, 0)],
                                                   [0, 0, 0, 0, -1.0, 0])])])
        self.assertAlmostEqual(B.volume(up), 60 * 25 * 50 - math.pi * 50 * 50, places=6)
        m = self.model([up, low])
        self.assertEqual([j.kind for j in ME.joints(m)], ['appui'])
        moves = ME.motions(m)
        axis = np.asarray(moves[0].axis)
        self.assertAlmostEqual(abs(float(axis[1])), 1.0, places=6)               # d'équerre au plan de joint
        self.assertEqual(ME.collisions(ME.body_manifolds(m)[0], moves), [])
        core = B.Body('noyau', [B.Slab(0, 50, [B.Circle(0, 0, 10)])])            # le noyau, lui, coulisse
        kinds = {(j.a, j.b): j.kind for j in ME.joints(self.model([up, low, core]))}
        self.assertEqual(kinds, {(0, 1): 'appui', (0, 2): 'pivot_glissant', (1, 2): 'pivot_glissant'})


def fingerprint(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


class TestSourceFile(_Files):
    """Séparer les corps d'un STEP n'écrase pas ce STEP."""

    def setUp(self):
        super().setUp()
        self.src = self.path('MOULE.step')
        B.write(self.src, [B.Body('moule', [B.Slab(0, 10, [B.Circle(0, 0, 5)])]),
                           B.Body('fond', [B.Slab(0, 10, [B.Circle(30, 0, 5)])]),
                           B.Body('moule 2', [B.Slab(0, 10, [B.Circle(60, 0, 5)])])])
        self.before = fingerprint(self.src)

    def test_split_beside_the_source(self):
        d = StepBodiesDialog(None, self.src)
        self.addCleanup(d.deleteLater)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as ask:
            files = d.split(self.dir.name)
        self.assertEqual(fingerprint(self.src), self.before)
        self.assertEqual([os.path.basename(f) for f in files], ['moule_3.step', 'fond.step', 'moule_2.step'])
        self.assertEqual([[b.name for b in X.bodies(f)] for f in files], [['moule'], ['fond'], ['moule 2']])
        ask.assert_not_called()

    def test_split_function(self):
        X.split(self.src, self.dir.name)
        self.assertEqual(fingerprint(self.src), self.before)
        other = self.path('ailleurs')
        self.assertEqual([os.path.basename(f) for f in X.split(self.src, other)],
                         ['moule.step', 'fond.step', 'moule_2.step'])            # ailleurs : les noms des corps

    def test_extract_over_the_source_is_refused(self):
        d = StepBodiesDialog(None, self.src)
        self.addCleanup(d.deleteLater)
        d.check_all(False)
        d.list.item(1).setCheckState(Qt.CheckState.Checked)
        self.assertIsNone(d.extract(self.path('moule.STEP') if os.name == 'nt' else self.src))
        self.assertEqual(fingerprint(self.src), self.before)
        self.assertIn('source', d.info.text())
        self.assertIsNotNone(d.extract(self.path('fond seul.step')))


class TestSketch(unittest.TestCase):
    def editor(self):
        e = SketchEditor(None)
        e.resize(900, 700)
        self.addCleanup(e.deleteLater)
        return e

    @staticmethod
    def click(e, x, y):
        e.view.press_draw(e.view.to_screen(x, y))

    def test_undo_while_drawing_lines(self):
        e = self.editor()
        e.set_tool('line')
        for x, y in ((0, 0), (20, 13), (40, 30)):
            self.click(e, x, y)
        e.undo()
        e.undo()
        self.click(e, 40, 25)
        self.click(e, 60, 5)
        lines = e.sketch.lines
        self.assertEqual(len(lines), 1)
        for v in lines.values():
            self.assertNotEqual(v['p'], v['q'])
            self.assertTrue({v['p'], v['q']} <= set(e.sketch.points))
        path = e.sketch.to_path()                        # ce que fait OK
        self.assertEqual([len(c.segments) for c in path.contours], [1])
        with mock.patch.object(e, 'accept') as accept:
            e.finish()
        accept.assert_called_once()

    def test_redo_and_deleted_point(self):
        e = self.editor()
        e.set_tool('line')
        self.click(e, 0, 0)
        self.click(e, 20, 13)
        e.undo()
        self.click(e, 5, 5)                              # un tracé commencé, puis « Rétablir »
        e.redo()
        self.assertEqual(e.view.clicks, [])
        self.assertEqual(len(e.sketch.lines), 1)
        self.click(e, 20, 13)
        point = e.view.clicks[0][0]
        self.assertIsNotNone(point)
        e.sketch.remove(point)                           # le point accroché disparaît avant le second clic
        self.click(e, 50, 40)
        self.assertTrue(all({v['p'], v['q']} <= set(e.sketch.points) for v in e.sketch.lines.values()))

    def test_construction_rectangle(self):
        e = self.editor()
        e.construction_box.setChecked(True)
        e.set_tool('rect')
        self.click(e, 0, 0)
        self.click(e, 20, 10)
        self.assertEqual([v['construction'] for v in e.sketch.lines.values()], [True] * 4)
        self.assertEqual(e.sketch.to_path().contours, [])
        e.construction_box.setChecked(False)
        e.set_tool('rect')
        self.click(e, 30, 0)
        self.click(e, 50, 10)
        self.assertEqual([c.closed for c in e.sketch.to_path().contours], [True])

    def test_a_shared_corner_keeps_shapes_closed(self):
        s = SK.Sketch()
        lines = s.add_rect(0, 0, 20, 10)
        s.add_line(s.lines[lines[0]]['p'], s.add_point(-10, -10))
        got = s.to_path().contours
        self.assertEqual(sorted((c.closed, len(c.segments)) for c in got), [(False, 1), (True, 4)])
        s = SK.Sketch()                                  # deux triangles par la pointe : deux contours
        o = s.add_point(0, 0)
        for a, b in (((10, 0), (10, 10)), ((-10, 0), (-10, -10))):
            p, q = s.add_point(*a), s.add_point(*b)
            for u, v in ((o, p), (p, q), (q, o)):
                s.add_line(u, v)
        self.assertEqual([(c.closed, len(c.segments)) for c in s.to_path().contours], [(True, 3)] * 2)


class TestScrews(_Files):
    def fit(self, bodies, radius):
        m = self.model(bodies)
        faces, body = m.face_ids(), m.body_ids()
        f = next(i for i, k in enumerate(m.face_kinds) if k['genre'] == 'cylindre' and abs(k['rayon'] - radius) < 1e-6
                 and body[np.flatnonzero(faces == i)[0]] == 0)
        return screwfit.analyse(m.triangles, faces, m.face_kinds, f)

    @staticmethod
    def stack(rows):
        return [B.Body(f'c{i}', [B.Slab(z0, z1, [rect(-60, -60, 60, 60)] + ([c] if c else [])) for z0, z1, c in one])
                for i, one in enumerate(rows)]

    def test_countersunk_holes_of_every_size(self):
        for size in ('M4', 'M8', 'M10', 'M12', 'M16', 'M20'):
            head = G.ISO10642[size][0] + 0.5
            r = G.CLEARANCE[size] / 2
            deep = head / 2 - r
            hole = [(0, 25 - deep, B.Circle(0, 0, r)), (25 - deep, 25, B.Circle(0, 0, r, head / 2))]
            fit = self.fit(self.stack([hole]), r)
            got = screwfit.propose(fit)
            self.assertEqual((fit.kind, got['family'], got['size']), ('fraisure', 'fhc', size))
            top = max(float(np.asarray(B.mesh(b)).reshape(-1, 3)[:, 2].max())
                      for b in screwfit.screw(fit, got['family'], got['size'], got['length']))
            self.assertLess(top, 25.0 + 0.02, size)      # la tête ne dépasse pas

    def test_clearance_over_a_tapped_hole_of_its_size(self):
        """Ø17,5 : le perçage d'un M20, mais au-dessus d'un taraudage M16 c'est le passage du M16."""
        r, tap = G.CLEARANCE['M16'] / 2, (16 - 2.0) / 2
        fit = self.fit(self.stack([[(0, 25, B.Circle(0, 0, r))], [(-40, 0, B.Circle(0, 0, tap))]]), r)
        got = screwfit.propose(fit)
        self.assertEqual((fit.kind, got['size']), ('passage', 'M16'))
        self.assertGreaterEqual(got['length'], 25 + 1.5 * 16)
        alone = self.fit(self.stack([[(0, 25, B.Circle(0, 0, r))]]), r)
        self.assertEqual(alone.kind, 'taraude')          # seul : rien ne départage, comme avant

    def test_a_screw_that_does_not_fit_is_said(self):
        def note(size, clear, tapped, blind):
            r, t = G.CLEARANCE[size] / 2, screwfit._tap_drill(size) / 2
            low = [(-tapped, 0, B.Circle(0, 0, t))]
            if blind:
                low.insert(0, (-tapped - 10, -tapped, None))
            got = screwfit.propose(self.fit(self.stack([[(0, clear, B.Circle(0, 0, r))], low]), r))
            return got['length'], got['note']
        for size, clear, tapped in (('M6', 2, 6), ('M8', 3, 8)):
            length, text = note(size, clear, tapped, True)
            self.assertGreater(length, clear + tapped)   # la plus courte de la norme touche le fond
            self.assertIn('trou trop court', text)
        for blind in (True, False):
            length, text = note('M3', 40, 30, blind)
            self.assertLess(length, 40)                  # la plus longue n'atteint pas le filet
            self.assertIn('plus long que la plus longue', text)
        for blind in (True, False):
            length, text = note('M6', 10, 14, blind)     # une vis qui va : rien à redire
            self.assertTrue(10 + 6 <= length <= 24)
            self.assertNotIn('norme', text)


if __name__ == '__main__':
    unittest.main()
