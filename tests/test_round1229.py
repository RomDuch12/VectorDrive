"""Round relief12 : neuvième relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — deux gammes en relief sur les mêmes outils : le formulaire d'une opération, celui
de son outil et le calcul demandé par l'assistant ne refont pas deux fois le cône de la seconde gamme."""
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief12.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from tests.test_round1228 import Cam, Spy, two  # noqa: E402  (panneau réduit, vrai compute_op ; deux gammes)
from vectordrive.ui.cam_panel import CamPanel  # noqa: E402

BEFORE = 'avant (round 1228) : '
FORM = 'vectordrive.ui.cam_panel.FieldsDialog'


class Form:
    """Le formulaire validé tout de suite ; `changed` : les outils retouchés depuis sa fiche."""
    changed: set = set()

    def __init__(self, *a, **k):
        self.new_tools = []

    def exec(self):
        return True

    def apply(self):
        pass

    def changed_tools(self):
        return set(self.changed)


class Panel(Cam):
    edit_op = CamPanel.edit_op
    edit_op_tool = CamPanel.edit_op_tool
    _follow_tools = CamPanel._follow_tools
    ops = None

    def __init__(self, d, setup, row):
        super().__init__(d, setup)
        self.row = row
        bar = types.SimpleNamespace(showMessage=lambda *a: None)
        self.win = types.SimpleNamespace(push_undo=lambda *a, **k: None, statusBar=lambda: bar)

    def _row(self, _widget):
        return self.row

    def _current_op(self):
        return self.s, self.row, self.s.operations[self.row]

    def pick_library(self):
        return None


class Once(unittest.TestCase):
    """G1 = P, R1 (liée), C1 ; G2 = P', R1' (liée), C2 ; R1 et R1' avec la même fraise Ø 1."""

    def test_operation_form(self):
        """Le formulaire de R1 validé, sa fraise Ø 1 retouchée dans la fiche : C2 calculé une fois."""
        d, setup = two()
        cam = Panel(d, setup, 1)
        Form.changed = {setup.tools[1].id}
        with mock.patch(FORM, Form), Spy(cam, setup.operations[5]) as spy:
            cam.edit_op(take_selection=False)
        self.assertEqual(spy.n, 1, BEFORE + 'C2 refait avec R1, puis avec R1\' (2)')

    def test_tool_form(self):
        """Le formulaire de l'outil de R1 (la fraise Ø 1) validé : C2 calculé une fois."""
        d, setup = two()
        cam = Panel(d, setup, 1)
        with mock.patch(FORM, Form), Spy(cam, setup.operations[5]) as spy:
            cam.edit_op_tool()
        self.assertEqual(spy.n, 1, BEFORE + 'C2 refait avec R1, puis avec R1\' (2)')

    def test_assistant_compute(self):
        """L'assistant calcule R1 et R1' : C2 calculé une fois, les deux comptées."""
        from vectordrive.agent.tools import ToolSet
        d, setup = two()
        cam = Cam(d, setup)
        r1, r1b, c2 = setup.operations[1], setup.operations[4], setup.operations[5]
        agent = types.SimpleNamespace(_cam=lambda: cam, _cam_summary=lambda c, o: o.id,
                                      _cam_op=lambda s, i: next(o for o in s.operations if o.id == i))
        with Spy(cam, c2) as spy:
            out = ToolSet.cam_compute(agent, {'ids': [r1.id, r1b.id]})
        self.assertEqual(spy.n, 1, BEFORE + 'C2 refait avec R1, puis avec R1\' (2)')
        self.assertEqual(out['computed'], [r1.id, r1b.id])


if __name__ == '__main__':
    unittest.main()
