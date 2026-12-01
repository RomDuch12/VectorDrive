"""Round relief8 : cinquième relecture du round 1212 (demande du 01/12, gravure en relief : « on ne passe uniquement
entre fraise précédente et logo ») — ce que la gamme a coupé lu dans le bon repère (Z de départ, brut 2D relevé), la
mémoire des parcours et le panneau à jour quand une opération d'avant change, la passe de finition et les gammes hors
relief inchangées."""
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'relief8.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from tests import test_round1214 as T  # noqa: E402  (scènes, outils, coupes au fond)
from vectordrive.cam import gamme, model as M, strategies as S  # noqa: E402

BEFORE = 'avant (round 1224) : '
GAP22 = (T.FRAME, (40, 2.2, 20, 20))                                       # une forme à 2,2 mm du cadre


def ball(d):
    return M.CamTool(name=f'B{d:g}', kind='boule', diameter=d)


def flat(tp, at=None) -> list:
    """Les points (x, y) des mouvements de coupe, arrondis ; `at` : seulement à cette cote."""
    return sorted({(round(m.x, 4), round(m.y, 4)) for m in tp.moves
                   if m.kind != 'rapid' and (at is None or abs(m.z - at) < 1e-6)})


def moves(tp) -> list:
    return [(m.kind, round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in tp.moves]


class Frame(unittest.TestCase):
    """Les parcours d'avant sont déjà décalés du Z de départ (et du relevé du brut 2D) : la reprise et le cône les
    lisent dans leur repère."""

    def test_z_start(self):
        tools = [T.mill(2.0), T.mill(1.5), T.cone()]
        d0, s0 = T.gamme_ops(tools, GAP22)
        ref = [S.compute(d0, s0, op) for op in s0.operations]
        d, setup = T.gamme_ops(tools, GAP22)
        for op in setup.operations:
            op.z_start = 0.8
        for k, op in enumerate(setup.operations[1:], 1):
            tp = S.compute(d, setup, op)
            self.assertEqual(flat(tp), flat(ref[k]), (op.kind, BEFORE + 'rien de vidé trouvé : passes dans le vide'))
            self.assertAlmostEqual(min(m.z for m in tp.moves), min(m.z for m in ref[k].moves) + 0.8, 6)

    def test_z_start_all_and_chain(self):
        """Z de départ 0,8 : par compute_all et par le panneau (`_with_chain`), comme calculé seul (relief9)."""
        from vectordrive.ui.cam_panel import CamPanel
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.5), T.cone()], GAP22)
        setup.operations[1].link_previous = False
        for op in setup.operations:
            op.z_start = 0.8
        S.clear_toolpath_cache()
        alone = [S.compute(d, setup, op) for op in setup.operations]
        S.clear_toolpath_cache()
        with mock.patch.object(S, 'apply_faced_all'):                  # (liaisons basses : à part)
            out = S.compute_all(d, setup)
        fake = types.SimpleNamespace(toolpaths=out, doc=d)
        fake._previous_paths = lambda s, op, paths=None: CamPanel._previous_paths(fake, s, op, paths)
        for k in (1, 2):                                               # (compute_all : départ de la fin d'avant)
            self.assertEqual(flat(out[k]), flat(alone[k]))
            self.assertEqual(min(m.z for m in out[k].moves), min(m.z for m in alone[k].moves))
            self.assertEqual(moves(CamPanel._with_chain(fake, setup, setup.operations[k])), moves(alone[k]))

    def test_raised_stock(self):
        from vectordrive.core import stock2d
        from vectordrive.core.document import Plate
        tools = [T.mill(2.0), T.mill(1.0)]
        d0, s0 = T.gamme_ops(tools, T.RING)
        ref = S.compute(d0, s0, s0.operations[1])
        d, setup = T.gamme_ops(tools, T.RING)
        d.plate = Plate(width=100.0, height=60.0, thickness=5.0)
        setup.stock2d = stock2d.to_dict(stock2d.Stock2D(kind='plaque', top=0.3, side=2.0))
        rest = setup.operations[1]
        self.assertGreater(S.stock_rise(d, setup, rest), 0.0)
        tp = S.compute(d, setup, rest)
        self.assertEqual(flat(tp, -T.DEPTH), flat(ref, -T.DEPTH), BEFORE + 'la reprise dans le repère du brut')


class Memory(unittest.TestCase):
    """La mémoire des parcours : une reprise ou un cône de gamme en relief dépend des opérations d'avant de sa gamme."""

    def test_unlinked_rest_redone(self):
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
        setup.operations[1].link_previous = False                          # « Lier au parcours précédent » décoché
        S.clear_toolpath_cache()
        S.compute_all(d, setup)
        setup.operations[0].tab_width += 1.0               # la F2 retouchée (sa fin, d'où part la suivante, gardée)
        S.compute_all(d, setup)
        self.assertEqual(S.LAST_RUN['computed'], 3, BEFORE + 'la reprise gardée, périmée')
        S.compute_all(d, setup)
        self.assertEqual(S.LAST_RUN['computed'], 0)

    def test_disabled_operation(self):
        """Une opération désactivée de la gamme n'a rien coupé : rien à recalculer pour elle ; la clé en tient
        compte."""
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
        S.clear_toolpath_cache()
        setup.operations[1].enabled = False
        with mock.patch.object(S, 'compute', wraps=S.compute) as f:
            out = S.compute_all(d, setup)
        self.assertEqual(f.call_count, 2, BEFORE + 'la gamme recalculée, la désactivée comprise')
        self.assertTrue(out[1].moves)
        setup.operations[1].enabled = True
        S.compute_all(d, setup)
        self.assertEqual(S.LAST_RUN['computed'], 2)                        # la F1 et le cône d'après elle

    def test_inactive_mark(self):
        """La marque « inactive » seule (le point de départ du cône tenu fixe) : réactiver la F1 refait le cône, la
        désactiver de nouveau reprend le cône mémorisé sans elle (relief9)."""
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
        key = S._op_key
        with mock.patch.object(S, '_op_key', lambda dk, sk, op, here, only: key(dk, sk, op, (0.0, 0.0), only)):
            S.clear_toolpath_cache()
            setup.operations[1].enabled = False
            S.compute_all(d, setup)
            setup.operations[1].enabled = True
            S.compute_all(d, setup)
            self.assertEqual(S.LAST_RUN['computed'], 2)
            setup.operations[1].enabled = False
            S.compute_all(d, setup)
            self.assertEqual(S.LAST_RUN['computed'], 0)

    def test_finish_pass_alone_or_all(self):
        """La passe de finition d'un cône de gamme en relief : la même calculée seule ou avec toutes (ses parcours
        d'avant restent les siens, `_PREVIOUS` n'est pas touché)."""
        d, setup = T.gamme_ops([T.mill(2.0), T.cone()], T.RING)
        cone = setup.operations[1]
        cone.stock, cone.vcarve_finish = 0.05, True
        S.clear_toolpath_cache()
        alone = S.compute(d, setup, cone)
        seen, real = [], S.compute

        def spy(doc, s, op, *a, **k):
            if op is cone:
                seen.append(len(S.previous_toolpaths()))                   # ce que lit la passe de finition
            return real(doc, s, op, *a, **k)
        with mock.patch.object(S, 'compute', side_effect=spy):
            out = S.compute_all(d, setup)
        self.assertEqual(seen, [0], BEFORE + 'la passe de finition reçoit aussi la F2')
        self.assertEqual(moves(out[1]), moves(alone))


class Outside(unittest.TestCase):
    """Hors relief, une gamme garde le demi-diamètre de l'outil d'avant (boule comprise)."""

    def test_ball_not_relief(self):
        def cone_of(first):
            d = T.scene(T.RING)
            setup = M.setup_of(d)
            setup.tools = [first, T.cone()]
            steps = [gamme.Step(setup.tools[0].id, 'balayage'), gamme.Step(setup.tools[1].id, 'contournage')]
            setup.operations = gamme.build(setup, steps, T.DEPTH, skip_frame=True, relief_band=False)
            return S.compute(d, setup, setup.operations[1])
        self.assertEqual(flat(cone_of(ball(2.0))), flat(cone_of(T.mill(2.0))), BEFORE + 'boule : cut_radius')


class Panel(unittest.TestCase):
    """Le panneau FAO : recalculer la F2 refait la reprise et le cône en relief d'après elle ; le cône calculé seul
    reçoit les parcours d'avant (sans recalculer sa gamme)."""

    def test_after_and_alone(self):
        from vectordrive.ui.cam_panel import CamPanel
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
        setup.operations[1].link_previous = False
        S.clear_toolpath_cache()
        with mock.patch.object(S, 'apply_faced_all'):                  # (liaisons basses : à part, relief9)
            tps = S.compute_all(d, setup)
        fake = types.SimpleNamespace(toolpaths=tps, doc=d, _needs_previous=CamPanel._needs_previous)
        fake._relief_chain = getattr(CamPanel, '_relief_chain', lambda s, op: False)
        fake._previous_paths = lambda s, op, paths=None: CamPanel._previous_paths(fake, s, op, paths)
        first, rest, cone = setup.operations
        self.assertEqual(CamPanel._rest_after(fake, setup, first), {rest.id, cone.id}, BEFORE)
        self.assertTrue(hasattr(CamPanel, '_with_chain'), BEFORE)
        with mock.patch.object(S, 'compute', wraps=S.compute) as f:
            tp = CamPanel._with_chain(fake, setup, cone)
        self.assertEqual(f.call_count, 1)
        self.assertEqual(moves(tp), moves(tps[2]))

    def test_alone_with_low_links(self):
        """Avec les liaisons basses réelles (O, F3 + F1 non liée : la reprise descend dans la poche de la F3) : la
        reprise calculée seule au panneau, puis la liste mise à jour comme par `compute_op` (`apply_faced_all`), est
        celle de compute_all (relief10)."""
        from vectordrive.ui.cam_panel import CamPanel
        d, setup = T.gamme_ops([T.mill(3.0), T.mill(1.0)], T.RING)
        setup.operations[1].link_previous = False
        S.clear_toolpath_cache()
        tps = S.compute_all(d, setup)
        fake = types.SimpleNamespace(toolpaths=tps, doc=d)
        fake._previous_paths = lambda s, op, paths=None: CamPanel._previous_paths(fake, s, op, paths)
        mine = list(tps)
        mine[1] = CamPanel._with_chain(fake, setup, setup.operations[1])
        self.assertNotEqual(moves(mine[1]), moves(tps[1]))                 # (sans elles, autre chose)
        S.apply_faced_all(setup, mine)                                 # (le panneau part de (0, 0) : l'ordre et les
        safe = setup.operations[1].safe_z                              # plongées changent, pas les coupes)

        def cuts(tp):
            return {(round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in tp.moves if m.kind == 'feed'}

        def low(tp):
            return [m for m in tp.moves if m.kind == 'rapid' and m.z < safe - 1e-6]
        self.assertEqual(cuts(mine[1]), cuts(tps[1]))
        self.assertTrue(low(tps[1]) and low(mine[1]), 'liaisons basses')

    def test_inputs_state(self):
        """Le cône non lié d'une gamme en relief : à refaire quand la F2 est retouchée (relief9)."""
        from vectordrive.ui.cam_panel import CamPanel
        d, setup = T.gamme_ops([T.mill(2.0), T.mill(1.0), T.cone()], GAP22)
        first, _rest, cone = setup.operations
        self.assertFalse(cone.link_previous)
        fake = types.SimpleNamespace(doc=d)
        M.store(d, setup)
        was = CamPanel._inputs_state(fake)
        first.tab_width += 1.0
        M.store(d, setup)
        now = CamPanel._inputs_state(fake)
        self.assertNotEqual(was[2][cone.id], now[2][cone.id])
        self.assertTrue(CamPanel._inputs_changed(was, now, skip={first.id}))


if __name__ == '__main__':
    unittest.main()
