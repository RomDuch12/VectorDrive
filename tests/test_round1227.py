"""Round relief10 : septième relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — un lot de recalculs refait une opération dont le recalcul a été annulé, ne
saute rien hors relief, garde « calculée sur tous ses objets » ; l'assistant ne refait une gamme que si elle change ;
le reste des lettres prismatiques à Z de départ."""
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief10.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from shapely.geometry import Point  # noqa: E402

from tests import test_round1214 as T  # noqa: E402  (scènes, outils, coupes au fond)
from vectordrive.cam import linkprev, model as M, strategies as S  # noqa: E402
from vectordrive.ui.cam_panel import CamPanel  # noqa: E402
from vectordrive.ui.progress import Cancelled  # noqa: E402

BEFORE = 'avant (round 1226) : '
GAP22 = (T.FRAME, (40, 2.2, 20, 20))                                       # une forme à 2,2 mm du cadre
RUN = 'vectordrive.ui.progress.run'


class Cam:
    """Le panneau FAO réduit à ce que lit un lot de recalculs, le vrai `compute_op` compris."""
    compute_op = CamPanel.compute_op
    _needs_previous = staticmethod(CamPanel._needs_previous)
    _relief_chain = staticmethod(CamPanel._relief_chain)
    _inputs_changed = staticmethod(CamPanel._inputs_changed)
    chain_end = staticmethod(CamPanel.chain_end)
    _rest_after = CamPanel._rest_after
    _relink_after = CamPanel._relink_after
    _previous_paths = CamPanel._previous_paths
    _with_chain = CamPanel._with_chain
    _with_previous = CamPanel._with_previous
    _linked = CamPanel._linked
    _inputs_state = CamPanel._inputs_state
    _redone = getattr(CamPanel, '_redone', None)
    win = None
    info = types.SimpleNamespace(setText=lambda *a: None)

    def __init__(self, d, setup):
        self.doc, self.s, self.memo, self.calls = d, setup, {}, []
        M.store(d, setup)
        S.clear_toolpath_cache()
        self.toolpaths = S.compute_all(d, setup)

    def setup(self):
        return self.s

    def save(self, s):
        self.s = s
        M.store(self.doc, s)

    def follow_order(self, _before):
        order = {o.id: i for i, o in enumerate(self.s.operations)}
        self.toolpaths.sort(key=lambda t: order.get(t.op_id, -1))

    def refresh_dates(self):
        return False

    def _surfaces(self, _s):
        return False

    def _memo(self, key):
        return self.memo.get(key)

    def _remember(self, key, value):
        self.memo[key] = value

    def _placement_state(self):
        return ''

    def display(self, tps):
        self.toolpaths = list(tps)

    def announce_zones(self):
        return []

    def announce_chutes(self):
        return None


def counted(cam):
    real = Cam.compute_op

    def spy(self, op):
        cam.calls.append(op.id)
        return real(self, op)
    return mock.patch.object(Cam, 'compute_op', spy)


def direct(_win, _title, fn, *a, **k):
    return fn(*a, **k)


def scene(relief=True, link=False):
    d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
    setup.operations[1].link_previous = link
    for op in setup.operations:
        op.relief_band = relief and op.relief_band
    return d, setup


def guard_of(cam, setup):
    bar = types.SimpleNamespace(showMessage=lambda *a: None)
    return types.SimpleNamespace(win=types.SimpleNamespace(cam_panel=cam, statusBar=lambda: bar),
                                 _watch=lambda: set(), watched={o.id: ((), ['logo']) for o in setup.operations})


class Batch(unittest.TestCase):

    def test_cancelled_is_redone(self):
        """Un trait, puis la gamme F2 + F1 + V60 (F1 et cône liés) : le trait refait F1 et le cône ; la F2 doit
        refaire le cône, c'est annulé — le cône est refait à son tour, pas sauté avec un parcours de l'ancienne F2."""
        from vectordrive.ui.fao_guard import Guard
        d, setup = scene(link=True)
        first, rest, cone = setup.operations
        cone.link_previous = True
        setup.operations.insert(0, M.Operation(name='Trait', kind='gravure', tool_id=setup.tools[0].id, depth=0.1))
        cam = Cam(d, setup)

        def run(win, title, fn, *a, **k):
            if fn.__name__ == '_linked' and a[1].id == cone.id and cam.calls[-1] == first.id:
                raise Cancelled()                                          # l'utilisateur annule
            return fn(*a, **k)
        with mock.patch(RUN, run), counted(cam):
            Guard.update_paths(guard_of(cam, setup), ['logo'])
        self.assertEqual(cam.calls, [setup.operations[0].id, first.id, cone.id],
                         BEFORE + 'le cône sauté, parcours de l’ancienne F2')

    def test_not_relief_unchanged(self):
        """Hors relief, rien de sauté (comme avant le round 1226)."""
        from vectordrive.ui.fao_guard import Guard
        d, setup = scene(relief=False, link=True)
        setup.operations[2].link_previous = True
        cam = Cam(d, setup)
        with mock.patch(RUN, direct), counted(cam):
            Guard.update_paths(guard_of(cam, setup), ['logo'])
        self.assertEqual(cam.calls, [o.id for o in setup.operations], BEFORE + 'sautées hors relief')

    def test_whole(self):
        """La reprise et le cône refaits avec la F2 : calculés sur tous leurs objets (mode sélection)."""
        d, setup = scene()
        cam = Cam(d, setup)
        with mock.patch(RUN, direct):
            cam.compute_op(setup.operations[0])
        self.assertEqual(cam.memo['_whole'], {o.id for o in setup.operations}, BEFORE + 'la F2 seule')


class Reorder(unittest.TestCase):
    """L'assistant change l'ordre : la gamme en relief refaite seulement si ses opérations d'avant changent."""

    def move(self, index):
        from vectordrive.agent.tools import ToolSet
        d, setup = scene()
        setup.operations.append(M.Operation(name='Trait', kind='gravure', tool_id=setup.tools[0].id, depth=0.1))
        cam = Cam(d, setup)
        agent = types.SimpleNamespace(_cam=lambda: cam, _cam_step=lambda: None,
                                      _cam_op=lambda s, i: next(o for o in s.operations if o.id == i))
        with mock.patch(RUN, direct):
            out = ToolSet.cam_move_operation(agent, {'id': setup.operations[3].id, 'index': index})
        return out['recomputed'], setup

    def test_gamme_kept(self):
        got, _setup = self.move(0)                                         # le trait devant la gamme
        self.assertEqual(got, [], BEFORE + 'reprise et cône refaits pour rien')

    def test_gamme_cut(self):
        got, setup = self.move(2)                                          # le trait entre la F1 et le cône
        self.assertEqual(got, [setup.operations[3].id], BEFORE + 'le cône hors de sa gamme pas refait')


class Prism(unittest.TestCase):
    """Lettres prismatiques, « reste jusqu'à l'outil d'avant », Z de départ 0,8 : comme à 0, décalé."""

    def test_z_start(self):
        from tests import test_round1092 as P

        def run(z):
            d = P.drawing()
            setup = M.setup_of(d)
            cone = M.CamTool(name='c', kind='conique', diameter=8.0, tip=0.2, angle=30.0)
            setup.tools.append(cone)
            op = M.Operation(kind='prismatique', tool_id=cone.id, depth=P.H, step_down=1.0, prism_rest=True,
                             prism_rule=882, z_start=z)
            setup.operations.append(op)
            M.store(d, setup)
            prev = P.previous_path(setup)
            token = S._PREVIOUS.set([linkprev._shifted(prev, z)])          # (au Z réel, comme dans compute_all)
            try:
                tp = S.compute(d, setup, op)
            finally:
                S._PREVIOUS.reset(token)
            return sorted((round(m.x, 4), round(m.y, 4), round(m.z - z, 4)) for m in tp.moves   # (hors des lettres :
                          if m.kind != 'rapid' and m.z - z < 0 and P.LETTERS.distance(Point(m.x, m.y)) > 1e-3), \
                tp.warnings                                                                     # le reste)
        ref, _w = run(0.0)
        self.assertTrue(ref)
        got, warnings = run(0.8)
        self.assertEqual(got, ref, (BEFORE + 'rien à reprendre', warnings))


if __name__ == '__main__':
    unittest.main()
