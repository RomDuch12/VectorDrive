"""Round « dmach3 » (réponses de l'utilisateur, 23/12) : perçage à la fraise d'un grand trou vidé d'office, « Garder le
noyau » pour l'inverse ; fil, plusieurs passes sans attache : un arrêt machine avant la 2e passe de la pièce libérée ;
gamme de production avec des lots dans un seul programme, quand le post de la machine le veut."""
import copy
import importlib
import math
import os
import re
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

from vectordrive.cam import model, post, production as G, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402


def drawing(*contours, thickness=10):
    doc = Document()
    doc.plate = Plate(x=0, y=0, width=60, height=60, thickness=thickness)
    for c in contours:
        doc.add(Shape(path=geom.Path([c])))
    return doc


def tool(d, n=1):
    return model.CamTool(name=f'F{d}', diameter=d, number=n, step_down=0.5, spindle=9000, feed=600, plunge=150)


class Bore(unittest.TestCase):

    def bore(self, d, **o):
        t = tool(2.0)
        s = model.CamSetup(tools=[t], operations=[
            model.Operation(name='trou', kind='percage_fraise', tool_id=t.id, depth=1.3, **o)])
        return S.compute_all(drawing(geom.circle((30, 30), d / 2)), s)[0]

    def left(self, tp):
        """Points du trou (au centre 30, 30) que le fond des coupes, l'outil de 2 mm, ne couvre pas."""
        cuts = [(a, b) for a, b in zip(tp.moves, tp.moves[1:]) if b.kind in ('feed', 'plunge')
                and max(a.z, b.z) < -1.3 + 1e-6]

        def near(x, y):
            for a, b in cuts:
                dx, dy = b.x - a.x, b.y - a.y
                n = dx * dx + dy * dy
                f = max(0.0, min(1.0, ((x - a.x) * dx + (y - a.y) * dy) / n)) if n else 0.0
                if math.hypot(x - a.x - f * dx, y - a.y - f * dy) < 1.0 + 1e-3:
                    return True
            return False
        return [(r, k) for r in (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 3.9) for k in range(24)
                if not near(30 + r * math.cos(k / 12 * math.pi), 30 + r * math.sin(k / 12 * math.pi))]

    def test_emptied_by_default(self):
        tp = self.bore(8)
        self.assertEqual(self.left(tp), [])
        self.assertFalse([w for w in tp.warnings if 'noyau' in w], tp.warnings)
        edge = max(math.hypot(m.x - 30, m.y - 30) for m in tp.moves)
        self.assertAlmostEqual(edge, 3.0, places=3)      # le trou à sa cote, rien au-delà

    def test_keep_core(self):
        tp = self.bore(8, keep_core=True)
        self.assertIn((0.0, 0), self.left(tp))
        self.assertTrue([w for w in tp.warnings if 'noyau' in w], tp.warnings)

    def test_small_hole_same_either_way(self):
        a, b = ([(m.kind, m.x, m.y, m.z) for m in self.bore(3.6, keep_core=k).moves] for k in (False, True))
        self.assertEqual(a, b)

    def test_saved_with_the_operation(self):
        op = model.Operation(kind='percage_fraise', keep_core=True)
        s = model.CamSetup.from_dict(copy.deepcopy(model.CamSetup(tools=[], operations=[op]).to_dict()))
        self.assertTrue(s.operations[0].keep_core)
        from vectordrive.ui import cam_panel
        self.assertIn('keep_core', cam_panel.KIND_FIELDS['percage_fraise'])
        self.assertNotIn('keep_core', cam_panel.KIND_FIELDS['contour'])


class Wire(unittest.TestCase):

    def cut(self, key='robocut', side='exterieur', settings=None, **params):
        s = model.CamSetup()
        s.operations = [model.Operation(name='fil', kind='fil_edm', side=side, params=params)]
        s.post_settings = settings or {}
        tps = S.compute_all(drawing(geom.rect(20, 20, 20, 20, 0)), s)
        module = importlib.import_module(f'vectordrive.cam.post.{key}')     # (ces posts sont branchés par un plugin)
        old = post._resolve
        with mock.patch.object(post, '_resolve',
                               lambda k, machine=None: (module.write, None) if k == key else old(k, machine)):
            return s, tps, post.run(key, tps, s, title='E', stem='E')

    @staticmethod
    def stops(res):
        return re.findall(r'^(?:N\d+ )?(M0?[01])\b', res.files[0][1], re.M) if res.files else None

    def test_stop_before_the_second_pass(self):
        for key in ('robocut', 'robocut_u01'):
            for n in (2, 3):
                with self.subTest(key=key, passes=n):
                    _s, _tps, res = self.cut(key, passes=n)
                    self.assertEqual(self.stops(res), ['M00'])
                    said = [w for w in res.warnings if 'libère la pièce' in w]
                    self.assertEqual(len(said), 1, res.warnings)
                    self.assertFalse([w for w in res.warnings if 'BLOQUANT' in w])
                    before, after = re.split(r'^(?:N\d+ )?M00.*$', res.files[0][1], maxsplit=1, flags=re.M)
                    self.assertIn('D1', before)          # la 1re passe avant l'arrêt, les autres après
                    self.assertNotIn('D2', re.sub(r'\(.*?\)', '', before))
                    self.assertIn('D2', after)

    def test_never_optional(self):
        _s, _tps, res = self.cut(settings={'robocut': {'arret': 'M01'}}, passes=2)
        self.assertEqual(self.stops(res), ['M00'])

    def test_no_stop_when_nothing_is_freed(self):
        for kw in ({'passes': 1}, {'passes': 3, 'attaches': [{'x': 30, 'y': 20, 'longueur': 1.0}]},
                   {'passes': 3, 'side': 'interieur'}):
            with self.subTest(**kw):
                _s, _tps, res = self.cut(**kw)
                self.assertFalse([w for w in res.warnings if 'libère la pièce' in w])

    def test_session_from_before(self):
        """Un parcours refusé par la version d'avant est refait à l'ouverture."""
        s, tps, _res = self.cut(passes=2)
        self.assertFalse(S.old_paths(s, tps))
        tps[0].warnings = ['BLOQUANT : contour 1 : la pièce est libérée par la première passe, les 1 reprise(s) '
                           'couperaient une pièce qui n\'est plus tenue — poser une attache, ou couper en une passe']
        for c in tps[0].cycles:
            c.pop('reprise', None)
        self.assertEqual(len(S.old_paths(s, tps)), 1)


def written(toolpaths, setup, *, title='', machine=None, stem='', box_mm=None):
    """Un post d'essai : une ligne par mouvement, T au changement d'outil."""
    lines, last = [], None
    for tp in toolpaths:
        t = setup.tool(tp.tool_id)
        if tp.moves and t.number != last:
            last = t.number
            lines.append(f'T{last}')
        lines += [f'{m.kind} {m.x:.3f} {m.y:.3f} {m.z:.3f}' for m in tp.moves]
    return post.PostResult('\n'.join(lines) + '\n', [], '.nc')


class Sequence(unittest.TestCase):

    def setUp(self):
        written.instructions = ('question',)
        written.gamme_single = True
        old = post._resolve
        p = mock.patch.object(post, '_resolve',
                              lambda key, machine=None: (written, None) if key == 'essai' else old(key, machine))
        p.start()
        self.addCleanup(p.stop)

    def plan(self, *steps, clear=2.0):
        doc = drawing(geom.rect(8, 8, 12, 12, 0), geom.rect(35, 8, 12, 12, 0))
        ids = [it.id for it in doc.layers[0].items]
        tools = [tool(2.0, 3), tool(1.0, 4)]
        self.ops = [model.Operation(name=f'op{i}', kind='contour', side='sur', tool_id=tools[t].id, depth=0.5,
                                    clear_z=clear, items=[ids[i]]) for i, t in ((0, 0), (1, 1))]
        s = model.CamSetup(tools=tools, operations=self.ops)
        self.tps = S.compute_all(doc, s)
        g = G.empty()
        G.add_lot(g, 'logo')
        G.set_lot(g, [self.ops[0].id], 'logo')
        g['steps'] = [G.new_step('lot', lot='logo', z=z) if k == 'lot' else
                      G.new_step('operations', ops=[self.ops[1].id], z=z) for k, z in steps]
        return G.generate(doc, s, g, 'essai', self.tps, tempfile.mkdtemp(), box_mm=(0, 0, -10, 60, 60, 0))

    @staticmethod
    def moves(plan):
        return [(p[0], *map(float, p[1:])) for p in (ln.split() for ln in plan.files[0].text.splitlines())
                if len(p) == 4]

    def test_one_program_with_the_levels(self):
        plan = self.plan(('lot', 0.0), ('operations', -0.4), ('lot', -0.25))
        self.assertEqual(plan.blocking(), [])
        self.assertEqual([f.kind for f in plan.files], ['main'])
        text = plan.files[0].text
        self.assertEqual(re.findall(r'^T(\d+)', text, re.M), ['3', '4', '3'])
        lows = [min(float(ln.split()[3]) for ln in part.splitlines() if ln.count(' ') == 3)
                for part in re.split(r'^T\d+\n', text, flags=re.M)[1:]]
        self.assertEqual(lows, [-0.5, -0.9, -0.75])      # profondeur 0,5 au niveau de chaque étape
        self.assertTrue(any('essai à vide' in t for _lv, t in plan.issues), plan.issues)
        self.assertLessEqual({tp.op_id for tp in plan.files[0].paths}, {o.id for o in self.ops})
        self.assertAlmostEqual(min(m.z for tp in self.tps for m in tp.moves), -0.5)      # ceux de la liste : intacts

    def test_low_level_never_dives_in_rapid(self):
        plan = self.plan(('lot', -3.0), ('operations', 0.0), ('lot', -3.5))
        moves = self.moves(plan)
        self.assertLess(min(m[3] for m in moves), -3.9)  # les lots sont bien à leur niveau
        dives = [b for a, b in zip(moves, moves[1:]) if b[0] == 'rapid' and (b[3] < a[3] or b[1:3] != a[1:3])]
        self.assertGreaterEqual(min(b[3] for b in dives), 2.0 - 1e-6)

    def test_between_operations_at_the_highest_clearance(self):
        moves = self.moves(self.plan(('lot', 0.0), ('operations', 1.5)))
        aside = [min(a[3], b[3]) for a, b in zip(moves, moves[1:]) if math.dist(a[1:3], b[1:3]) > 15]
        self.assertTrue(aside)
        self.assertGreaterEqual(min(aside), 3.5 - 1e-6)

    def test_refused_when_the_post_does_not_want_it(self):
        for value in (False, lambda machine: False):
            written.gamme_single = value
            plan = self.plan(('lot', 0.0), ('operations', -0.4))
            self.assertTrue(any('lots' in t for t in plan.blocking()), plan.issues)
            self.assertTrue(any('niveaux' in t for t in plan.blocking()), plan.issues)
        written.gamme_single = lambda machine: True
        self.assertEqual(self.plan(('lot', 0.0), ('operations', -0.4)).blocking(), [])


if __name__ == '__main__':
    unittest.main()
