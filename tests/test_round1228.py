"""Round relief11 : huitième relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — deux gammes en relief : la reprise liée de la seconde, refaite par le recalcul
d'une opération de la première, refait aussi le cône de la seconde (sinon calculé avec l'ancienne reprise : risque
de surcharge de l'outil conique) ; annulé, il est marqué à refaire."""
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief11.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from tests import test_round1214 as T  # noqa: E402  (scènes, outils, coupes au fond)
from tests.test_round1227 import Cam, GAP22, RUN  # noqa: E402  (le panneau réduit, vrai compute_op)
from vectordrive.cam import gamme, model as M, strategies as S  # noqa: E402
from vectordrive.ui.cam_panel import CamPanel  # noqa: E402
from vectordrive.ui.progress import Cancelled  # noqa: E402

BEFORE = 'avant (round 1227) : '


def two():
    """G1 = P, R1 (liée), C1 ; G2 = P', R1' (liée), C2 — les mêmes outils (la fraise Ø 1 partagée)."""
    d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
    steps = [gamme.Step(t.id, 'contournage' if i else 'balayage') for i, t in enumerate(setup.tools)]
    setup.operations += gamme.build(setup, steps, T.DEPTH, skip_frame=True, relief_band=True)
    assert setup.operations[1].link_previous and setup.operations[4].link_previous
    return d, setup


class Spy:
    """Compte les calculs de C2 ; annule, si demandé, celui que lance le recalcul de `cancel_in`."""

    def __init__(self, cam, c2, cancel_in=None):
        self.cam, self.c2, self.cancel_in, self.n = cam, c2, cancel_in, 0
        self.current = None

    def __enter__(self):
        real_compute, real_op = S.compute, Cam.compute_op
        spy = self

        def compute(doc, s, op, *a, **k):
            if op.id == spy.c2.id:
                spy.n += 1
            return real_compute(doc, s, op, *a, **k)

        def compute_op(cam, op):
            spy.current = op.id
            return real_op(cam, op)

        def run(win, title, fn, *a, **k):
            if spy.cancel_in and len(a) > 1 and getattr(a[1], 'id', None) == spy.c2.id \
                    and spy.current == spy.cancel_in:
                raise Cancelled()
            return fn(*a, **k)
        self.patches = [mock.patch.object(S, 'compute', side_effect=compute),
                        mock.patch.object(Cam, 'compute_op', compute_op), mock.patch(RUN, run)]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()
        return False


def marked(cam, op_id) -> bool:
    """Le parcours de `op_id` est à refaire pour le panneau (empreinte « ? »)."""
    st = cam.memo.get('_inputs_states')
    return not (isinstance(st, tuple) and len(st) == 3) or st[2].get(op_id) == '?'


class Alone(unittest.TestCase):

    def test_compute_r1(self):
        """Le formulaire de R1 validé : R1' (liée) refaite, et C2 d'après elle."""
        d, setup = two()
        cam = Cam(d, setup)
        r1, c2 = setup.operations[1], setup.operations[5]
        with Spy(cam, c2) as spy:
            cam.compute_op(r1)
        self.assertEqual(spy.n, 1, BEFORE + 'C2 gardé, calculé avec l’ancienne R1\'')
        self.assertIn(c2.id, cam._relinked)


class Batch(unittest.TestCase):

    def reorder(self, d, setup, cam, spy):
        from vectordrive.agent.tools import ToolSet
        agent = types.SimpleNamespace(_cam=lambda: cam, _cam_step=lambda: None,
                                      _cam_op=lambda s, i: next(o for o in s.operations if o.id == i))
        return ToolSet.cam_move_operation(agent, {'id': setup.operations[-1].id, 'index': 0})

    def scene_with_y(self):
        d, setup = two()
        setup.operations.append(M.Operation(name='Y', kind='gravure', tool_id=setup.tools[0].id, depth=0.1))
        return d, setup

    def test_reorder(self):
        """Scénario 1 : une gravure Y passée en tête — R1 et R1' (liées) refaites, C2 aussi, une fois."""
        d, setup = self.scene_with_y()
        cam = Cam(d, setup)
        r1, r1b, c2 = setup.operations[1], setup.operations[4], setup.operations[5]
        with Spy(cam, c2) as spy:
            out = self.reorder(d, setup, cam, spy)
        self.assertEqual(spy.n, 1, BEFORE + 'C2 jamais refait')
        self.assertEqual(out['recomputed'], [r1.id, r1b.id])                # (relief12)
        self.assertTrue({r1b.id, c2.id} <= cam._relinked)                  # R1' refaite avec R1

    def test_changed_tool(self):
        """Scénario 2 : la fraise Ø 1 de R1 et R1' retouchée — C2 refait, une fois."""
        d, setup = two()
        cam = Cam(d, setup)
        c2 = setup.operations[5]
        dlg = types.SimpleNamespace(changed_tools=lambda: {setup.tools[1].id})
        with Spy(cam, c2) as spy:
            CamPanel._follow_tools(cam, setup, dlg, None)
        self.assertEqual(spy.n, 1, BEFORE + 'C2 jamais refait')

    def test_reorder_cancelled(self):
        """Le calcul de C2 lancé par R1 annulé : C2 marqué à refaire."""
        d, setup = self.scene_with_y()
        cam = Cam(d, setup)
        r1, c2 = setup.operations[1], setup.operations[5]
        with Spy(cam, c2, cancel_in=r1.id):
            self.reorder(d, setup, cam, None)
        self.assertIn(c2.id, cam._relink_stale)
        self.assertTrue(marked(cam, c2.id), BEFORE + 'C2 gardé sans marque')

    def test_changed_tool_cancelled(self):
        d, setup = two()
        cam = Cam(d, setup)
        r1, c2 = setup.operations[1], setup.operations[5]
        dlg = types.SimpleNamespace(changed_tools=lambda: {setup.tools[1].id})
        with Spy(cam, c2, cancel_in=r1.id):
            CamPanel._follow_tools(cam, setup, dlg, None)
        self.assertTrue(marked(cam, c2.id), BEFORE + 'C2 gardé sans marque')


if __name__ == '__main__':
    unittest.main()
