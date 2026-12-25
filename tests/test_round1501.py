"""Round « rposts3 » (25/12) : matière laissée par un surfaçage, course rapide des cycles, l'en-tête d'un programme."""
import math
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: E402,F401

from vectordrive.cam import model, post, production as G, rapid_check as RC, strategies as S, travel  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

FACE = {'z_start': 3.0, 'depth': 0.5}                    # brut de 3 mm : ce surfaçage en laisse 2,5


def job(kind, top=3.0, face=None, **kw):
    """Deux trous dans un brut qui dépasse de `top` ; `face` : les réglages d'un surfaçage de toute l'emprise avant."""
    doc = Document()
    doc.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)
    for c in ((10, 10), (25, 12)):
        doc.add(Shape(path=geom.Path([geom.circle(c, 1.65)])))
    tools = [model.CamTool(name='TA', kind='filetage', diameter=2.4, number=1, cut_length=20),
             model.CamTool(name='C', kind='conique', diameter=8, tip=0.2, angle=90, number=2, cut_length=20),
             model.CamTool(name='F', kind='fraise', diameter=10, number=3, cut_length=20)]
    tool = tools[{'taraudage': 0, 'contour': 2}.get(kind, 1)]
    op = model.Operation(kind=kind, tool_id=tool.id, thread='M4', **{'depth': 2.0, **kw})
    s = model.CamSetup(tools=tools, operations=[op])
    if face is not None:
        s.operations.insert(0, model.Operation(kind='surfacage', **{'tool_id': tools[2].id, **face}))
    s.stock2d = {'kind': 'plaque', 'top': top}
    return doc, s, op


def dives(moves):
    """Les cotes des rapides là où rien n'est encore coupé."""
    out, cut = [], set()
    for m in moves:
        at = (round(m.x, 3), round(m.y, 3))
        if m.kind != 'rapid':
            cut.add(at)
        elif at not in cut:
            out.append(m.z)
    return out


class Left(unittest.TestCase):
    """Un surfaçage de toute l'emprise ne met le dessus à Z 0 que s'il y descend."""

    def test_no_cycle_in_what_is_left(self):
        for kind in ('taraudage', 'chanfrein'):
            for face in (FACE, {'tool_id': '', 'depth': 0.0}):            # fini à 2,5 mm ; sans outil : rien d'enlevé
                doc, s, op = job(kind, face=face)
                tp = S.compute(doc, s, op)
                self.assertTrue(tp.moves)
                self.assertEqual(tp.cycles, [], (kind, face))
                self.assertGreater(min(dives(tp.moves)), 2.5, (kind, face))

    def test_faced_to_zero_as_before(self):
        for face in ({'depth': 0.0}, {'z_start': 3.0, 'depth': 3.0}, {'z_start': 0.4, 'depth': 0.5}):
            doc, s, op = job('taraudage', face=face)
            tp = S.compute(doc, s, op)
            self.assertEqual(len(tp.cycles), 2, face)
            self.assertFalse([w for w in tp.warnings if w.startswith('brut du dessin')])

    def test_height_kept_with_the_path(self):
        doc, s, op = job('taraudage', face=FACE)
        tp = S.compute(doc, s, op)
        travel.stamp(tp, op, s, doc)
        self.assertAlmostEqual(tp.stock_top.floor, 2.5)
        self.assertAlmostEqual(S.stock_top(doc, s, op), 2.5)
        s.operations[0].enabled = False                                   # décoché : le brut entier
        self.assertAlmostEqual(S.stock_top(doc, s, op), 3.0)

    def test_saved_paths(self):
        """Les parcours d'un dessin enregistré avant : recalculés ; ceux d'aujourd'hui : non."""
        doc, s, op = job('taraudage', face=FACE)
        good = S.compute_all(doc, s)
        self.assertEqual(S.old_paths(s, good, doc), set())
        with mock.patch.object(S, 'stock_top', return_value=0.0):         # ce que croyait la version d'avant
            S.clear_toolpath_cache()
            old = S.compute_all(doc, s)
        S.clear_toolpath_cache()
        self.assertTrue([tp for tp in old if tp.op_id == op.id and tp.cycles])
        self.assertEqual(S.old_paths(s, old, doc), {op.id})

    def test_panel_sees_the_facing_change(self):
        from vectordrive.ui.cam_panel import CamPanel
        doc, s, op = job('taraudage', face=FACE)

        def state():
            model.store(doc, s)
            return CamPanel._inputs_state(types.SimpleNamespace(doc=doc))[2][op.id]
        was = state()
        self.assertEqual(state(), was)
        s.operations[0].depth = 1.0
        self.assertNotEqual(state(), was)


SIMPL = """program Main
    Absolute
    Tool type="F"  skipRestoring    #F
    SafeRapid X=10 Y=10 Z=%s
    DrillMilling (diameter=3.3 depth=2 strokeRapidZ=%s strokeCuttingZ=1)
endprogram
"""
ISO = """%%
(essai)
T1 M6
%s
%s
G1 Z-0.5 F100
G1 X20 F200
G53 Z0
X30 Y30
M30
%%
"""


def kinds(name, text, top):
    tool = model.CamTool(name='F', kind='fraise', diameter=3, number=1)
    s = model.CamSetup(tools=[tool], operations=[model.Operation(kind='contour', tool_id=tool.id, depth=2.0)])
    return [(i.kind, i.line) for i in RC.check_program([(name, text)], s, box=(0, 0, -10, 60, 50, 0), top=top)]


class Checked(unittest.TestCase):

    def test_rapid_stroke_of_a_cycle(self):
        self.assertIn(('descente', 5), kinds('a.simpl', SIMPL % (5, 4), 3.0))      # de Z 5 à Z 1, dans 3 mm de brut
        self.assertEqual(kinds('a.simpl', SIMPL % (5, 4), 0.0), [])
        self.assertEqual(kinds('a.simpl', SIMPL % (5, 1), 3.0), [])                # s'arrête à Z 4

    def test_header_without_z(self):
        """« X0 Y0 » en tête, « G53 Z0 » : la cote de la pièce n'y est pas dite, l'outil n'est pas à Z 0."""
        self.assertEqual(kinds('a.nc', ISO % ('G0 X0 Y0', 'G0 X10 Y10 Z9'), 0.0), [])
        self.assertEqual(kinds('a.nc', ISO % ('G53 G0 Z0', 'G0 X10 Y10 Z9'), 3.0), [])

    def test_header_in_the_stock(self):
        """« G43 Z5 » dans un brut de 7 mm : lu avant comme une remontée depuis Z 0."""
        self.assertIn(('descente', 5), kinds('a.nc', ISO % ('G0 X10 Y10', 'G43 H1 Z5'), 7.0))
        self.assertNotIn(('descente', 5), kinds('a.nc', ISO % ('G0 X10 Y10', 'G43 H1 Z9'), 7.0))


def written(toolpaths, setup, title='', machine=None, box_mm=None, **kw):
    """Post d'essai : un mouvement par ligne ; pas d'appel de programme ni de décalage."""
    return post.PostResult('\n'.join(f'{m.kind} {m.x:.3f} {m.y:.3f} {m.z:.3f}' for tp in toolpaths for m in tp.moves)
                           + '\n', [], '.nc')


class OneProgram(unittest.TestCase):

    def test_lower_level_above_the_stock(self):
        """Une étape au niveau −2 dans un brut qui dépasse de 3 mm : ses rapides restent au-dessus de lui."""
        written.instructions, written.gamme_single = ('question',), True
        doc, s, op = job('contour', side='sur', clear_z=2.0)
        s.tools[2].diameter = 2.0
        old = post._resolve
        with mock.patch.object(post, '_resolve',
                               lambda key, machine=None: (written, None) if key == 'essai' else old(key, machine)):
            g = G.empty()
            g['steps'] = [G.new_step('operations', ops=[op.id], z=-2.0)]
            plan = G.generate(doc, s, g, 'essai', S.compute_all(doc, s), tempfile.mkdtemp(),
                              box_mm=(0, 0, -10, 60, 50, 0))
        self.assertEqual(plan.blocking(), [])
        rows = [ln.split() for ln in next(f for f in plan.files if f.kind == 'main').text.splitlines()]
        moves = [(k, float(x), float(y), float(z)) for k, x, y, z in rows]
        low = [b[3] for a, b in zip(moves, moves[1:])
               if b[0] == 'rapid' and (b[3] < a[3] or math.dist(a[1:3], b[1:3]) > 1)]
        self.assertTrue(low)
        self.assertGreater(min(low), 3.0)


if __name__ == '__main__':
    unittest.main()
