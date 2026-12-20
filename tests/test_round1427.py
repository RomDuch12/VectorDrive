"""Round rreunis : dans une étape liée, les morceaux gardés qui se suivent sur un même segment rendent un seul
mouvement (19/12, « réunis »). Même trajet, mêmes rapides, même temps ; rien de réuni par-dessus un morceau sauté, ni
d'un segment à l'autre. Les calculs qui regardaient chaque morceau (opération liée suivante, porte-outil, mors, boucles
intérieures) le relisent en morceaux (`model.split_moves`) et donnent la même chose qu'un mouvement par morceau."""
import contextlib
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rreunis.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np  # noqa: E402

from vectordrive.cam import linkprev as L  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import restart as RS  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import stamp_native as NS  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.cam import timing  # noqa: E402
from vectordrive.core import geom, workspace  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402


@contextlib.contextmanager
def apart():
    """Un mouvement par morceau gardé, comme avant ce round."""
    part = L._Cuts.part

    def alone(self, *a, **k):
        got = part(self, *a, **k)
        got.more = None
        return got
    with mock.patch.object(L._Cuts, 'part', alone):
        yield


def rows(moves) -> list:
    return [(m.kind, m.x, m.y, m.z, m.cx, m.cy, m.fin) for m in moves]


def tools():
    return (M.CamTool(name='f2', kind='fraise', diameter=2.0, step_down=0.3, feed=900, plunge=200),
            M.CamTool(name='k', kind='conique', diameter=6.0, tip=0.2, angle=30.0, step_down=0.5, feed=700, plunge=150))


def link(moves, before=(), tool=0, **kw):
    """L'étape liée seule sur un parcours fabriqué."""
    ts = tools()
    setup = M.CamSetup(tools=list(ts))
    op = M.Operation(kind='poche', name='P', tool_id=ts[tool].id, depth=0.4, safe_z=2.0, clear_z=0.5, **kw)
    tp = M.Toolpath(op_id=op.id, tool_id=op.tool_id, moves=[M.Move('rapid', 0, 0, 2.0), *moves])
    prev = M.Toolpath(op_id='avant', tool_id=ts[0].id, moves=[
        M.Move('rapid', 50, 50, 2.0), M.Move('plunge', 50, 50, -0.1), M.Move('feed', 51, 50, -0.1), *before])
    return L.remaining_only(tp, [prev], setup, op)


def cuts(tp) -> list:
    return [m for m in tp.moves if m.kind == 'feed']


def joined(tp) -> bool:
    return any(getattr(m, 'cut', None) is not None for m in tp.moves)


def drawing():
    """Filets et triangles longs, une lettre en équerre."""
    paths = [[(0, 0), (60, 0), (60, 5), (0, 5)], [(0, 8), (60, 8), (60, 9.4), (0, 9.4)],
             [(5, 12), (25, 12), (25, 16), (9, 16), (9, 31), (5, 31)], [(30, 12), (58, 12), (36, 31)]]
    doc = Document(layers=[Layer(name='G')])
    doc.layers[0].items = [Shape(path=geom.Path([geom.polyline(p, closed=True)]), filled=True) for p in paths]
    return doc


def chain(**kw):
    """Poche, puis trois opérations liées à la suite."""
    f1 = M.CamTool(name='f1', kind='fraise', diameter=1.0, step_down=0.3, feed=900, plunge=200, **kw)
    f2, k = tools()
    setup = M.CamSetup(tools=[f2, f1, k])
    setup.operations = [
        M.Operation(kind='poche', name='P', tool_id=f2.id, depth=0.5, stock=0.1),
        M.Operation(kind='poche', name='P1', tool_id=f1.id, depth=0.5, link_previous=True, finish=True),
        M.Operation(kind='vcarve', name='V', tool_id=k.id, depth=0.5, link_previous=True, vcarve_mode='axe'),
        M.Operation(kind='poche', name='P2', tool_id=f1.id, depth=0.6, link_previous=True)]
    return setup


class Reunion(unittest.TestCase):

    def test_un_long_trait_un_mouvement(self):
        line = [M.Move('plunge', 0, 0, -0.3), M.Move('feed', 600, 0, -0.3), M.Move('feed', 600, 40, -0.3)]
        tp = link(line)
        self.assertEqual([(m.x, m.y, m.z) for m in cuts(tp)], [(600, 0, -0.3), (600, 40, -0.3)])
        with apart():
            ref = link(line)
        self.assertEqual(len(cuts(ref)), 1200 + 80)
        self.assertEqual(rows(M.split_moves(tp.moves)), rows(ref.moves), 'mêmes morceaux au bit près')
        self.assertEqual(tp.warnings, ref.warnings)

    def test_jamais_par_dessus_un_morceau_saute(self):
        """Une bande déjà usinée au milieu du trait : deux mouvements, et le rapide entre eux, comme avant."""
        band = [M.Move('rapid', 40, -5, 2.0), M.Move('plunge', 40, -5, -0.3)]
        for i in range(13):
            band += [M.Move('feed', 40 + 1.5 * i, (-5, 5)[i % 2 == 0], -0.3),
                     M.Move('feed', 41.5 + 1.5 * i, (-5, 5)[i % 2 == 0], -0.3)]
        line = [M.Move('plunge', 0, 0, -0.3), M.Move('feed', 100, 0, -0.3)]
        tp = link(line, band)
        with apart():
            ref = link(line, band)
        self.assertEqual(rows(M.split_moves(tp.moves)), rows(ref.moves))
        self.assertGreater(sum(m.kind == 'rapid' for m in tp.moves), 2)
        self.assertEqual(len(cuts(tp)), 2)
        left, right = cuts(tp)
        self.assertLess(left.x, 42)
        self.assertEqual(right.x, 100)

    def test_jamais_d_un_segment_a_l_autre(self):
        """Deux segments alignés qui se suivent (dont un de finition) : chacun le sien, avec sa marque."""
        tp = link([M.Move('plunge', 0, 0, -0.3), M.Move('feed', 10, 0, -0.3), M.Move('feed', 20, 0, -0.3),
                   M.Move('feed', 30, 0, -0.3, fin=True)])
        self.assertEqual([(m.x, m.fin) for m in cuts(tp)], [(10, False), (20, False), (30, True)])

    def test_en_pente(self):
        """Z linéaire sur un segment : réuni ; une suite de points à des Z quelconques garde tous ses points."""
        tp = link([M.Move('plunge', 0, 0, -0.1), M.Move('feed', 30, 0, -0.4)], tool=1)
        self.assertEqual([(m.x, m.z) for m in cuts(tp)], [(30, -0.4)])
        curve = [M.Move('feed', 0.4 * i, 0, -0.1 - 0.3 * math.sin(i / 8) ** 2) for i in range(1, 40)]
        tp = link([M.Move('plunge', 0, 0, -0.1), *curve], tool=1)
        self.assertEqual([(m.x, m.y, m.z) for m in cuts(tp)], [(m.x, m.y, m.z) for m in curve])

    def test_arcs(self):
        """Un arc lié reste la même suite de cordes : mêmes extrémités, rien d'approché."""
        arc = [M.Move('plunge', 0, 0, -0.3), M.Move('arc_ccw', 80, 0, -0.3, 40, 0), M.Move('feed', 90, 0, -0.3)]
        tp = link(arc)
        pts = list(M.arc_points((0, 0, -0.3), arc[1], max(1e-3, M.CamSetup().tolerance / 2)))
        self.assertEqual([(m.x, m.y, m.z) for m in cuts(tp)], [tuple(p) for p in pts] + [(90, 0, -0.3)])

    def test_z_de_depart(self):
        line = [M.Move('plunge', 0, 0, 1.2), M.Move('feed', 60, 7, 1.2), M.Move('feed', 90, 7, 1.1)]
        prev = [M.Move('rapid', 50, 50, 3.0)]
        tp = link(line, prev, z_start=1.5)
        with apart():
            ref = link(line, prev, z_start=1.5)
        self.assertEqual(len(cuts(tp)), 2)
        self.assertEqual(rows(M.split_moves(tp.moves)), rows(ref.moves))

    def test_sans_moteur_natif(self):
        line = [M.Move('plunge', 0, 0, -0.3), M.Move('feed', 30, 4, -0.3), M.Move('feed', 40, 4, -0.1)]
        tp = link(line)
        with mock.patch.object(NS, 'NATIVE', None):
            self.assertEqual(rows(link(line).moves), rows(tp.moves))
        self.assertEqual(len(cuts(tp)), 2)


class Relu(unittest.TestCase):
    """`split_moves` : les morceaux d'origine, ou le mouvement entier s'il a été déplacé."""

    def one(self):
        return [m for m in link([M.Move('plunge', 0, 0, -0.1), M.Move('feed', 30, 7, -0.4)], tool=1).moves
                if getattr(m, 'cut', None) is not None][0]

    START = (0, 0, -0.1)

    def test_mouvement_deplace(self):
        m = self.one()
        self.assertEqual(len(list(M.split_moves([m], prev=self.START))), 62)
        for name, d in (('x', 1.0), ('y', -2.0), ('z', 0.5)):
            m = self.one()
            setattr(m, name, getattr(m, name) + d)
            self.assertEqual(list(M.split_moves([m], prev=self.START)), [m], name)

    def test_depart_deplace(self):
        """Le bout n'a pas bougé, mais le mouvement ne part plus de là : entier, jamais un trajet d'ailleurs."""
        m = self.one()
        for x, y, z in ((-10, 0, -0.1), (0, 0.01, -0.1), (0, 0, -0.2)):
            before = M.Move('plunge', x, y, z)
            self.assertEqual(list(M.split_moves([before, m])), [before, m])
        before = M.Move('plunge', 1e-8, 0, -0.1)
        self.assertEqual(len(list(M.split_moves([before, m]))), 63)
        self.assertEqual(list(M.split_moves([m])), [m], 'départ inconnu')

    def test_pente_seulement(self):
        flat = [m for m in link([M.Move('plunge', 0, 0, -0.3), M.Move('feed', 30, 7, -0.3)]).moves
                if getattr(m, 'cut', None) is not None]
        self.assertEqual(list(M.split_moves(flat, steep=True)), flat)
        self.assertEqual(len(list(M.split_moves([self.one()], steep=True, prev=self.START))), 62)

    def test_session(self):
        """Gardée dans le .vdz : une opération liée recalculée seule après l'ouverture donne le même parcours."""
        from vectordrive.ui import session
        tp = link([M.Move('plunge', 0, 0, -0.1), M.Move('feed', 30, 7, -0.4), M.Move('feed', 60, 7, -0.4)], tool=1)
        back = session.paths_from_bytes(session.paths_bytes([tp]))[0]
        self.assertEqual(rows(back.moves), rows(tp.moves))
        self.assertEqual(rows(M.split_moves(back.moves)), rows(M.split_moves(tp.moves)))
        self.assertGreater(len(list(M.split_moves(back.moves))), 100)


class Suite(unittest.TestCase):
    """Les opérations liées à la suite et ce qui lit les parcours : comme avec un mouvement par morceau."""

    def both(self, **kw):
        setup = chain(**kw)
        S._TP_CACHE.clear()
        new = S.compute_all(drawing(), setup)
        S._TP_CACHE.clear()
        with apart():
            ref = S.compute_all(drawing(), setup)
        S._TP_CACHE.clear()
        return new, ref, setup

    def test_memes_operations_suivantes(self):
        new, ref, setup = self.both()
        self.assertLess(sum(len(t.moves) for t in new[1:]), 0.5 * sum(len(t.moves) for t in ref[1:]))
        for a, b in zip(new, ref):
            self.assertEqual(rows(M.split_moves(a.moves)), rows(b.moves), a.name)
            self.assertEqual(a.warnings, b.warnings)
            self.assertAlmostEqual(timing.path_seconds(a, setup), timing.path_seconds(b, setup), delta=1e-6)
            for x, y in zip(a.lengths(), b.lengths()):
                self.assertAlmostEqual(x, y, delta=1e-6)
            fast_a, fast_b = ([r for r in rows(t.moves) if r[0] == 'rapid'] for t in (a, b))
            self.assertEqual(fast_a, fast_b)

    def test_simulation_et_porte_outil(self):
        """Le porte-outil est contrôlé au bout de chaque morceau : mêmes collisions, même matière."""
        new, ref, setup = self.both(stickout=0.3, holder_diameter=8.0)
        a, b = (SIM.simulate(t, setup, max_cells=60_000) for t in (new, ref))
        self.assertTrue(b.collisions)
        self.assertEqual(a.collisions, b.collisions)
        self.assertEqual(a.rapid_hits, b.rapid_hits)
        self.assertLess(float(np.abs(a.H - b.H).max()), 1e-9)
        new, ref, setup = self.both()
        a, b = (SIM.simulate(t, setup, max_cells=60_000) for t in (new, ref))
        self.assertLess(float(np.abs(a.H - b.H).max()), 1e-9)

    def test_pas_a_pas(self):
        """La simulation pas à pas, d'un bloc : la même matière que la simulation complète."""
        new, _ref, setup = self.both()
        full = SIM.simulate(new, setup, max_cells=60_000)
        start = SIM.SimResult(np.zeros_like(full.H), full.x0, full.y0, full.res)
        n = sum(len(t.moves) for t in new)
        cur = SIM.simulate_range(new, setup, start, 0, n // 2)
        cur = SIM.simulate_range(new, setup, cur, n // 2, n)
        self.assertLess(float(np.abs(cur.H - full.H).max()), 1e-9)

    def test_pas_a_pas_depuis_un_trait_en_pente(self):
        """Un bloc qui commence au trait réuni connaît son départ : même matière que d'un seul bloc."""
        tp = link([M.Move('plunge', 0, 0, -0.1), M.Move('feed', 30, 7, -0.4)], tool=1)
        setup = M.CamSetup(tools=list(tools()))
        tp.tool_id = setup.tools[1].id
        at = next(i for i, m in enumerate(tp.moves) if getattr(m, 'cut', None) is not None)
        full = SIM.simulate([tp], setup, max_cells=60_000)
        cur = SIM.SimResult(np.zeros_like(full.H), full.x0, full.y0, full.res)
        for a, b in ((0, at), (at, at + 1), (at + 1, len(tp.moves))):
            cur = SIM.simulate_range([tp], setup, cur, a, b)
        self.assertLess(float(np.abs(cur.H - full.H).max()), 1e-12)

    def test_mors(self):
        """Un long trait qui passe entre les mors sans y finir : vu, comme ses morceaux."""
        tp = link([M.Move('rapid', -300, 0, 2.0), M.Move('plunge', -300, 0, -0.3), M.Move('feed', 300, 0, -0.3)])
        self.assertEqual(len(cuts(tp)), 1)
        ws = workspace.Element(kind='etau')
        setup = M.CamSetup(tools=list(tools()))
        tp.tool_id = setup.tools[0].id
        ws.params = {**getattr(ws, 'params', {}), 'opening': 1.0, 'jaw_w': 100.0}
        self.assertAlmostEqual(workspace.deepest_near_jaws(ws, [tp], setup), -0.3)

    def test_boite_traversee(self):
        """Le contrôle des boucles intérieures garde les morceaux d'un long trait qui traverse la boîte regardée."""
        tp = link([M.Move('plunge', 0, 0, -0.3), M.Move('feed', 100, 0, -0.3)])
        self.assertEqual(len(cuts(tp)), 1)
        near = S._moves_near([tp], (40, -2, 60, 2))
        self.assertTrue(near)
        with apart():
            ref = S._moves_near([link([M.Move('plunge', 0, 0, -0.3), M.Move('feed', 100, 0, -0.3)])], (40, -2, 60, 2))
        self.assertEqual([rows(t.moves if hasattr(t, 'moves') else t) for t in near],
                         [rows(t.moves if hasattr(t, 'moves') else t) for t in ref])


class Reprise(unittest.TestCase):
    """Une reprise d'usinage notée avant ce round reste valable : mêmes numéros, même trajet."""

    def test_deja_notee(self):
        setup = chain()
        S._TP_CACHE.clear()
        new = S.compute_all(drawing(), setup)
        S._TP_CACHE.clear()
        with apart():                                    # un mouvement par morceau : la version d'avant
            old = S.compute_all(drawing(), setup)
        S._TP_CACHE.clear()
        for k, (a, b) in enumerate(zip(old, new)):
            if not joined(b):
                continue
            op, keep = setup.operations[k], RS.rows(a.moves)
            RS.choose(op, a.moves, keep[len(keep) // 3], keep[-4])
            S.apply_faced_all(setup, old)
            S.apply_faced_all(setup, new)
            self.assertIsNotNone(a.uncut)
            self.assertIsNotNone(b.uncut, 'reprise ignorée : tout serait usiné')
            self.assertEqual(rows(b.moves), rows(a.moves))
            self.assertEqual(b.warnings, a.warnings)
            self.assertFalse(RS.ignored(b))
            self.assertEqual(RS.current(op, RS.full_moves(b)), (op.restart_from, op.restart_to))
            RS.forget(op)
            S.apply_faced_all(setup, new)
            self.assertTrue(joined(b), 'le parcours complet est rendu réuni')
            return
        self.fail('aucun parcours réuni')


class RepriseFenetre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from vectordrive.ui.main_window import MainWindow
        cls.app = QApplication.instance() or QApplication([])
        cls.win = MainWindow()
        cls.panel = cls.win.cam_panel

    @classmethod
    def tearDownClass(cls):
        cls.win.settings.setValue('fao/verifier', True)
        cls.win.modified = False
        cls.win.close()
        cls.win.deleteLater()

    def setUp(self):
        self.doc = self.win.canvas.doc
        self.doc.plate = None
        self.doc.extra.pop('fao', None)
        self.op = M.Operation(name='Liée', kind='contour', restart_from=1, restart_to=2, restart_sig='9:00000000')
        s = M.CamSetup(tools=list(tools()))
        self.op.tool_id = s.tools[1].id
        s.operations = [self.op]
        self.panel.save(s)
        self.panel.refresh()
        self.panel._select_row(self.panel.ops, 0)
        self.tp = link([M.Move('plunge', 0, 0, -0.1), M.Move('feed', 30, 7, -0.4), M.Move('feed', 60, 7, -0.4)], tool=1)
        self.tp.op_id, self.tp.tool_id, self.tp.name = self.op.id, self.op.tool_id, 'Liée'

    def tearDown(self):
        self.panel.display([])

    def name(self) -> str:
        return self.panel.ops.item(0, 0).text()

    def test_la_fenetre_liste_les_morceaux(self):
        seen = {}

        class Dialog:
            def __init__(self, _parent, _title, moves, op=None):
                seen.update(n=len(moves))
                self.start, self.end = 40, len(moves) - 1

            def exec(self):
                return 1
        self.panel.display([self.tp])
        pieces = list(M.split_moves(self.tp.moves))
        self.assertGreater(len(pieces), 100)
        with mock.patch('vectordrive.ui.restart_dialog.RestartDialog', Dialog):
            got = self.panel.restart_op()
        self.assertEqual(seen['n'], len(pieces))
        self.assertIsNotNone(got.uncut)
        self.assertEqual(rows(got.moves)[3:], rows(pieces[41:])[:len(got.moves) - 4] + rows(got.moves[-1:]))
        self.assertIn('(reprise)', self.name())

    def test_ignoree_dite_partout(self):
        """Le nom ne dit plus « (reprise) » ; la sortie le dit, vérification coupée."""
        from vectordrive.cam import preflight as PF
        self.panel.refresh()
        self.assertIn('(reprise)', self.name(), 'pas encore calculée : notée')
        s = self.panel.setup()
        S.apply_faced_all(s, [self.tp])
        self.assertTrue(RS.ignored(self.tp))
        self.panel.display([self.tp])
        self.assertEqual(self.name(), 'Liée')
        self.panel.refresh()
        self.assertEqual(self.name(), 'Liée')
        self.assertTrue(any('ignorée' in t for t in PF.safety(self.doc, s, [self.tp])))
        self.win.settings.setValue('fao/verifier', False)
        self.panel.last_guard = None
        self.panel.preflight([self.tp], exec_dialog=False)
        self.assertIsNotNone(self.panel.last_guard, 'rien de dit')
        self.assertIn('reprise d\'usinage ignorée', self.panel.last_guard.text())
        self.panel.display([])
        self.assertIn('(reprise)', self.name())

    def test_suivie_rien_a_dire(self):
        from vectordrive.cam import preflight as PF
        pieces = list(M.split_moves(self.tp.moves))
        s = self.panel.setup()
        RS.choose(s.operations[0], pieces, 30, len(pieces) - 2)
        S.apply_faced_all(s, [self.tp])
        self.assertFalse([t for t in PF.safety(self.doc, s, [self.tp]) if 'reprise' in t])


if __name__ == '__main__':
    unittest.main()
