"""Round relief9 : sixième relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — un lot de recalculs (formes déplacées, outils retouchés, ordre changé) ne refait
pas deux fois le cône d'une gamme ; les empreintes par cote sûres entre fils et vidées avec la mémoire ; la passe de
finition d'un cône lié dans le repère du Z de départ."""
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief9.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from tests import test_round1214 as T  # noqa: E402  (scènes, outils, coupes au fond)
from vectordrive.cam import gamme, strategies as S  # noqa: E402
from vectordrive.ui.cam_panel import CamPanel  # noqa: E402

BEFORE = 'avant (round 1225) : '
GAP22 = (T.FRAME, (40, 2.2, 20, 20))                                       # une forme à 2,2 mm du cadre
RUN = 'vectordrive.ui.progress.run'


def direct(_win, _title, fn, *a, **k):
    return fn(*a, **k)


class Cam:
    """Le panneau FAO réduit à ce que lit un lot de recalculs : `compute_op` refait l'opération puis, comme le vrai,
    celles d'après qui en dépendent (`_relink_after`, le vrai)."""
    _needs_previous = staticmethod(CamPanel._needs_previous)
    _relief_chain = staticmethod(CamPanel._relief_chain)
    chain_end = staticmethod(CamPanel.chain_end)
    _rest_after = CamPanel._rest_after
    _relink_after = CamPanel._relink_after
    _previous_paths = CamPanel._previous_paths
    _with_chain = CamPanel._with_chain
    _with_previous = CamPanel._with_previous
    _linked = CamPanel._linked
    _redone = CamPanel._redone                                             # (relief10)
    win = None

    def __init__(self, d, setup):
        self.doc, self.s = d, setup
        S.clear_toolpath_cache()
        self.toolpaths = S.compute_all(d, setup)

    def setup(self):
        return self.s

    def save(self, s):
        self.s = s

    def follow_order(self, _before):
        order = {o.id: i for i, o in enumerate(self.s.operations)}
        self.toolpaths.sort(key=lambda t: order.get(t.op_id, -1))

    def _memo(self, _key):
        return None

    def compute_op(self, op):
        s = self.s
        if op.link_previous:
            tp = self._linked(s, op)
        elif self._relief_chain(s, op):
            tp = self._with_chain(s, op)
        else:
            tp = S.compute(self.doc, s, op)
        tps = [tp if t.op_id == op.id else t for t in self.toolpaths]
        self.toolpaths = self._relink_after(s, op, tps)
        return tp


def scene():
    d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
    setup.operations[1].link_previous = False                              # reprise et cône non liés
    return d, setup


class Batch(unittest.TestCase):
    """Déplacer le logo d'une gamme F2 + F1 + V60 : le cône calculé une fois, pas trois (~8 s de plus)."""

    def count(self, job, d, setup) -> dict:
        cone = setup.operations[2]
        real = S.compute
        seen = {'cone': 0}

        def spy(doc, s, op, *a, **k):
            if op.id == cone.id:
                seen['cone'] += 1
            return real(doc, s, op, *a, **k)
        with mock.patch(RUN, direct), mock.patch.object(S, 'compute', side_effect=spy):
            seen['n'] = job()
        return seen

    def test_moved_shapes(self):
        from vectordrive.ui.fao_guard import Guard
        d, setup = scene()
        cam = Cam(d, setup)
        bar = types.SimpleNamespace(showMessage=lambda *a: None)
        guard = types.SimpleNamespace(win=types.SimpleNamespace(cam_panel=cam, statusBar=lambda: bar),
                                      _watch=lambda: set(), watched={o.id: ((), ['logo']) for o in setup.operations})
        seen = self.count(lambda: Guard.update_paths(guard, ['logo']), d, setup)
        self.assertEqual(seen['n'], 3)
        self.assertEqual(seen['cone'], 1, BEFORE + 'le cône refait avec chaque opération d’avant (3)')

    def test_changed_tools(self):
        d, setup = scene()
        cam = Cam(d, setup)
        dlg = types.SimpleNamespace(changed_tools=lambda: {t.id for t in setup.tools})
        seen = self.count(lambda: CamPanel._follow_tools(cam, setup, dlg, None), d, setup)
        self.assertEqual(seen['n'], 3)
        self.assertEqual(seen['cone'], 1, BEFORE + 'le cône refait avec chaque outil retouché (3)')

    def test_reorder(self):
        """L'assistant change l'ordre (une gravure passée entre la F2 et la reprise : la gamme coupée) : la reprise
        et le cône, non liés, sont refaits — le cône une fois (relief10 : seulement si leur gamme change)."""
        from vectordrive.agent.tools import ToolSet
        from vectordrive.cam import model as M
        d, setup = scene()
        setup.operations.append(M.Operation(name='Trait', kind='gravure', tool_id=setup.tools[0].id, depth=0.1))
        cam = Cam(d, setup)
        agent = types.SimpleNamespace(_cam=lambda: cam, _cam_step=lambda: None,
                                      _cam_op=lambda s, i: next(o for o in s.operations if o.id == i))
        last = setup.operations[3].id
        seen = self.count(lambda: ToolSet.cam_move_operation(agent, {'id': last, 'index': 1}), d, setup)
        self.assertEqual(seen['n']['recomputed'], [o.id for o in setup.operations[2:]], BEFORE + 'pas refaits')
        self.assertEqual(seen['cone'], 1)


class Levels(unittest.TestCase):
    """Les empreintes par cote des fraises droites (`gamme._LEVELS`)."""

    def test_cleared_with_the_cache(self):
        d, setup = scene()
        S.clear_toolpath_cache()
        S.compute_all(d, setup)
        self.assertTrue(gamme._LEVELS)
        S.clear_toolpath_cache()
        self.assertEqual(gamme._LEVELS, {}, BEFORE + 'gardées')

    def test_other_thread(self):
        """Un autre fil (calcul annulé qui continue) vide la mémoire juste après l'enregistrement : rien de perdu."""
        class Racy(dict):
            def __setitem__(self, key, value):
                super().__setitem__(key, value)
                self.clear()
        d, setup = scene()
        S.clear_toolpath_cache()
        ref = S.compute(d, setup, setup.operations[2])
        with mock.patch.object(gamme, '_LEVELS', Racy()):
            got = S.compute(d, setup, setup.operations[2])
        self.assertEqual([(m.x, m.y, m.z) for m in got.moves], [(m.x, m.y, m.z) for m in ref.moves])


class Linked(unittest.TestCase):
    """Un cône lié, avec passe de finition et un Z de départ : les parcours d'avant et sa gravure, même repère."""

    def test_finish_with_z_start(self):
        """Forme à 2,2 mm du cadre : F3 + V60 en relief, F2 + V60 hors relief (avant : 957 mouvements de finition
        au lieu de 1003) ; la gravure elle-même aussi (O, F3 + V60 hors relief : relief10)."""
        def run(z, first, relief, rects):
            d, setup = T.gamme_ops([T.mill(first), T.cone()], rects)
            cone = setup.operations[1]
            cone.link_previous, cone.stock, cone.vcarve_finish = True, 0.05, True
            for op in setup.operations:
                op.z_start = z
                op.relief_band = relief and op.relief_band
            S.clear_toolpath_cache()
            tp = S.compute_all(d, setup)[1]
            return [sorted((round(m.x, 4), round(m.y, 4), round(m.z - z, 4)) for m in tp.moves
                           if m.kind != 'rapid' and m.fin == fin) for fin in (True, False)]
        for first, relief, rects in ((3.0, True, GAP22), (2.0, False, GAP22), (3.0, False, T.RING)):
            ref = run(0.0, first, relief, rects)
            self.assertTrue(ref[0] and ref[1])
            got = run(0.8, first, relief, rects)
            self.assertEqual(got[0], ref[0], (first, BEFORE + 'parcours d’avant au Z réel'))
            self.assertEqual(got[1], ref[1], (first, 'la gravure'))


if __name__ == '__main__':
    unittest.main()
