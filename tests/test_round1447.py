"""Round « dgamme » (chasse aux défauts, 23/12) : gamme de production sur une machine qui n'appelle pas de programme ;
parcours enroulés sur un cylindre ou un cône — approche en rapide sur la largeur de l'outil, copies sur la même pièce,
opérations liées sur un cône, contrôles à la hauteur de la pièce ronde, parcours d'une session d'avant refaits."""
import copy
import math
import os
import re
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model, post, production as G, rapid_check as RC, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

CYL = dict(wrap='cylindre_y', wrap_radius=25.0, wrap_origin=30.0)
CONE = dict(wrap='cone_y', wrap_radius=25.0, wrap_origin=30.0, wrap_radius2=32.0, wrap_length=50.0)


def job(*specs, shapes=None, tools=None):
    """(dessin, réglage) : une opération par (genre, outil, réglages)."""
    doc = Document()
    doc.plate = Plate(x=0, y=0, width=60, height=50, thickness=40)
    for c in shapes or [geom.rect(8, 8, 14, 12, 0.2)]:
        doc.add(Shape(path=geom.Path([c])))
    f3 = model.CamTool(name='F3', diameter=3, number=3, step_down=0.5, spindle=9000, feed=600, plunge=150)
    f1 = model.CamTool(name='F1', diameter=1, number=1, step_down=0.5, spindle=9000, feed=400, plunge=90)
    ops = [model.Operation(name=f'op{i}', kind=k, tool_id=(f3 if t == 3 else f1).id, **o)
           for i, (k, t, o) in enumerate(specs, 1)]
    return doc, model.CamSetup(tools=[f3, f1], operations=ops)


def height(op, x, y):
    """Z de la pièce ronde sous (x, y), écrit ici."""
    r = op.wrap_radius
    if op.wrap.startswith('cone'):
        r += (op.wrap_radius2 - op.wrap_radius) * y / op.wrap_length
    d = abs(x - op.wrap_origin)
    return math.sqrt(r * r - d * d) - op.wrap_radius if d < r else -99.0


def rapid_hits(op, tool, moves):
    """Les rapides (hors remontées droites) dont le bord de l'outil est sous la surface intacte de la pièce."""
    out, prev = [], None
    for m in moves:
        aside = prev is not None and math.hypot(m.x - prev.x, m.y - prev.y) > 1e-6
        if m.kind == 'rapid' and (aside or prev is None or m.z < prev.z) and (aside or m.z > height(op, m.x, m.y)):
            for f in (0.25, 0.5, 0.75, 1.0) if aside else (1.0,):
                x, y, z = (a + f * (b - a) for a, b in zip((prev.x, prev.y, prev.z) if aside else (m.x, m.y, m.z),
                                                          (m.x, m.y, m.z)))
                top = max(height(op, x + tool.diameter / 2 * math.cos(a / 8 * math.pi),
                                 y + tool.diameter / 2 * math.sin(a / 8 * math.pi)) for a in range(16))
                if z < top - 0.02:
                    out.append((x, y, z, top))
        prev = m
    return out


def program(tps, origin):
    """Un programme G-code tout simple de ces parcours."""
    out = ['G90 G21', 'T3 M6', 'S9000 M3']
    for tp in tps:
        out += [f"{'G0' if m.kind == 'rapid' else 'G1'} X{m.x - origin[0]:.3f} Y{m.y - origin[1]:.3f} Z{m.z:.3f}"
                + ('' if m.kind == 'rapid' else ' F300') for m in tp.moves]
    return '\n'.join(out + ['M30', ''])


class Wrapped(unittest.TestCase):

    def test_rapid_approach_clears_the_whole_tool(self):
        for how in (CYL, CONE):
            for kind in ('contour', 'poche', 'percage'):
                with self.subTest(kind=kind, wrap=how['wrap']):
                    shape = [geom.circle((12, 12), 1.5)] if kind == 'percage' else None
                    doc, s = job((kind, 3, dict(depth=1.0, **how)), shapes=shape)
                    tp = S.compute_all(doc, s)[0]
                    self.assertTrue(tp.moves)
                    self.assertEqual(rapid_hits(s.operations[0], s.tools[0], tp.moves), [])

    def test_cut_depth_unchanged(self):
        doc, s = job(('contour', 1, dict(depth=1.0, side='sur', **CYL)))
        op = s.operations[0]
        cuts = [m.z - height(op, m.x, m.y) for m in S.compute_all(doc, s)[0].moves if m.kind == 'feed']
        self.assertAlmostEqual(min(cuts), -1.0, places=6)

    def test_copies_follow_the_part(self):
        for how, pitch in ((CYL, dict(copies_x=2, copies_dx=16.0)), (CONE, dict(copies_y=2, copies_dy=20.0)),
                           (CONE, dict(copies_x=2, copies_dx=16.0))):
            with self.subTest(wrap=how['wrap'], **pitch):
                doc, s = job(('contour', 1, dict(depth=1.0, side='sur', **how, **pitch)))
                op = s.operations[0]
                cuts = [m.z - height(op, m.x, m.y) for m in S.compute_all(doc, s)[0].moves if m.kind == 'feed']
                self.assertAlmostEqual(min(cuts), -1.0, places=6)
                self.assertLess(max(cuts), -0.49)

    def test_copies_on_other_parts_stay_flat(self):
        doc, s = job(('contour', 1, dict(depth=1.0, side='sur', copies_x=2, copies_dx=70.0, **CYL)))
        tp = S.compute_all(doc, s)[0]
        zs = {round(m.x, 4): m.z for m in tp.moves if m.kind == 'feed'}
        self.assertGreater(max(zs), 70)
        first = [m for m in tp.moves if m.x < 55 and m.kind == 'feed']
        second = [m for m in tp.moves if m.x > 70 and m.kind == 'feed']
        self.assertEqual([round(m.z, 6) for m in first], [round(m.z, 6) for m in second])

    def test_linked_on_a_cone(self):
        doc, s = job(('poche', 3, dict(depth=1.0, **CONE)), ('poche', 1, dict(depth=1.0, link_previous=True, **CONE)),
                     shapes=[geom.rect(8, 8, 20, 18, 0.2), geom.polygon((45, 28), 9, 5)])
        s.tools[0].diameter = 2.5
        tp = S.compute_all(doc, s)[1]
        self.assertTrue(tp.moves)
        self.assertEqual(rapid_hits(s.operations[1], s.tools[1], tp.moves), [])

    def test_rapid_check_knows_the_round_part(self):
        doc, s = job(('contour', 3, dict(depth=1.0, **CONE)))
        tps = S.compute_all(doc, s)
        self.assertEqual([i.text() for i in RC.check_toolpaths(tps, s, doc)], [])
        for m in tps[0].moves:                           # un rapide trop bas reste vu
            if m.kind == 'rapid' and m.z < 8.9:
                m.z -= 1.5
        self.assertTrue(any(i.level == RC.BLOQUANT for i in RC.check_toolpaths(tps, s, doc)))


class Sessions(unittest.TestCase):

    def flagged(self, s, tp):
        S.mend_kept(s, [tp])
        return S.OLD_PATH in tp.warnings and S.old_paths(s, [tp]) == {tp.op_id}

    def test_fresh_paths_are_kept(self):
        for how in (CYL, CONE):
            for extra in ({}, dict(copies_x=2, copies_dx=16.0), dict(copies_y=2, copies_dy=20.0),
                          dict(copies_x=2, copies_dx=70.0)):
                doc, s = job(('contour', 3, dict(depth=1.0, **how, **extra)))
                self.assertFalse(self.flagged(s, S.compute_all(doc, s)[0]), (how, extra))

    def test_low_approach(self):
        doc, s = job(('contour', 3, dict(depth=1.0, **CYL)))
        op, tp = s.operations[0], S.compute_all(doc, s)[0]
        for m in tp.moves:                               # comme avant : l'approche comptée sous l'axe de l'outil
            if m.kind == 'rapid' and m.z < op.safe_z - 1e-6:
                m.z = height(op, m.x, m.y) + op.clear_z
        self.assertTrue(self.flagged(s, tp))

    def test_shifted_copies(self):
        doc, s = job(('contour', 1, dict(depth=1.0, side='sur', **CYL)))
        op, tp = s.operations[0], S.compute_all(doc, s)[0]
        op.copies_x, op.copies_dx = 2, 16.0
        S._multicopy(doc, op, tp, op.safe_z)             # comme avant : la copie à la hauteur de la première
        self.assertTrue(self.flagged(s, tp))

    def test_external_thread_turning_backwards(self):
        doc, s = job(('taraudage', 1, dict(depth=3.0, thread_external=True, **CYL)),
                     shapes=[geom.circle((20, 20), 2.0)])
        tp = S.compute_all(doc, s)[0]
        self.assertTrue(tp.moves, tp.warnings)
        self.assertFalse(self.flagged(s, tp))
        s.operations[0].thread_left = not s.operations[0].thread_left       # le même filet, tourné à l'envers
        self.assertTrue(self.flagged(s, tp))


class Posts(unittest.TestCase):

    def setUp(self):
        def write(toolpaths, setup, *, title='', machine=None, stem='', box_mm=None, surfaces=None):
            self.surfaces = surfaces
            return post.PostResult('G0 Z5\n')
        write.instructions = ('question',)
        self.write = write
        plugins.REGISTRY.posts['essai_dgamme'] = ('Essai', write)
        self.addCleanup(plugins.REGISTRY.posts.pop, 'essai_dgamme', None)

    def gamme(self, z=0.0, lots=True):
        doc, s = job(('contour', 3, dict(depth=1.0)), ('contour', 1, dict(depth=0.5)))
        g = G.empty()
        if lots:
            G.add_lot(g, 'logo')
            G.set_lot(g, [s.operations[0].id], 'logo')
        first = G.new_step('lot', lot='logo') if lots else G.new_step('operations', ops=[s.operations[0].id])
        g['steps'] = [first, G.new_step('operations', ops=[s.operations[1].id], z=z)]
        return G.generate(doc, s, g, 'essai_dgamme', S.compute_all(doc, s), tempfile.mkdtemp(),
                          box_mm=(0, 0, -40, 60, 50, 0))

    def test_lots_never_called_block(self):
        self.assertTrue(any('lots' in t for t in self.gamme().blocking()))

    def test_level_never_written_blocks(self):
        self.assertTrue(any('niveaux' in t for t in self.gamme(-0.5, lots=False).blocking()))

    def test_plain_steps_pass(self):
        self.assertEqual(self.gamme(lots=False).blocking(), [])

    def test_a_post_that_says_nothing_is_left_alone(self):
        del self.write.instructions
        self.assertEqual(self.gamme(-0.5).blocking(), [])

    def test_instruction_not_written_is_said(self):
        doc, s = job(('contour', 3, dict(depth=1.0)))
        s.operations[:0] = [model.Operation(name='Décale', kind='instruction', instruction='decalage_origine',
                                            params={'z': -1.0}),
                            model.Operation(name='Dire', kind='instruction', instruction='message',
                                            params={'message': 'x'}),
                            model.Operation(name='Suite', kind='instruction', instruction='question', params={})]
        got = post.run('essai_dgamme', S.compute_all(doc, s), s).warnings
        self.assertEqual([w.startswith('BLOQUANT') for w in got if 'instruction' in w], [True, False], got)
        self.assertFalse(any('Suite' in w for w in got))

    def test_depth_counted_from_the_real_surface(self):
        for extra in (CYL, CONE, dict(z_start=-0.3)):
            doc, s = job(('contour', 3, dict(depth=1.0, **extra)))
            tps = S.compute_all(doc, s)
            origin = (5.0, 7.0)
            self.assertFalse([w for w in post.run('essai_dgamme', tps, s, origin=origin).warnings if 'descend à' in w])
            low = copy.copy(tps[0])
            low.moves = [copy.copy(m) for m in low.moves]
            for m in low.moves:
                m.z -= 0.4
            self.assertTrue([w for w in post.run('essai_dgamme', [low], s, origin=origin).warnings if 'descend à' in w])
        self.assertIsNone(self.surfaces)

    def test_surface_given_in_the_program_frame(self):
        doc, s = job(('contour', 3, dict(depth=1.0, **CONE)))
        post.run('essai_dgamme', S.compute_all(doc, s), s, origin=(5.0, 7.0))
        op = s.operations[0]
        self.assertAlmostEqual(self.surfaces[op.id](10.0, 20.0), height(op, 15.0, 27.0), places=9)



class Window(unittest.TestCase):
    """Par la fenêtre : la vérification avant l'écriture juge avec la pièce ronde, dans le repère du programme."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self.close)
        if not w.docs:
            w.new_document()
        self.cp = w.cam_panel

    def close(self):
        for d in list(self.w.docs):
            d.modified = False
        self.w.close()
        self.app.processEvents()

    def test_program_of_a_wrapped_path(self):
        for how in (CYL, CONE):
            for origin in ((0.0, 0.0), (30.0, 25.0)):
                with self.subTest(wrap=how['wrap'], origin=origin):
                    doc, s = job(('contour', 3, dict(depth=1.0, **how)))
                    live = self.cp.doc
                    live.plate = doc.plate
                    live.extra['origine'] = list(origin)
                    self.addCleanup(live.extra.pop, 'origine', None)
                    self.cp.save(s)
                    self.assertEqual(self.cp.program_origin() or (0.0, 0.0), origin)
                    tps = S.compute_all(doc, s)
                    files = [('p.nc', program(tps, origin))]
                    self.assertEqual([i.text() for i in self.cp.rapid_issues(tps, files)], [])
                    text = files[0][1]
                    low = re.sub(r'(G0 .*Z)(-?[\d.]+)', lambda m: f'{m[1]}{float(m[2]) - 3:.3f}', text)
                    self.assertNotEqual(low, text)
                    self.assertTrue(any(i.level == RC.BLOQUANT for i in self.cp.rapid_issues(tps, [('p.nc', low)])))


if __name__ == '__main__':
    unittest.main()
