"""Chasse « programmes machine », suite (22/12) : reprise d'usinage au-dessus d'une matière relevée, grand trou fraisé,
cycles d'une opération liée ou à passes choisies, reprises du fil sur une pièce libérée, parcours d'une session calculés
avant une correction."""
import copy
import math
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from vectordrive.cam import model as M, restart as RS, strategies as S
from vectordrive.core import geom as G
from vectordrive.core.document import Document, Plate, Shape

FORMES = [G.circle((15, 20), 8), G.rect(28, 12, 20, 15)]


def _doc(shapes, plate=None):
    d = Document()
    d.plate = plate
    for c in shapes:
        d.add(Shape(path=G.Path([c]), tool=0))
    return d


def _setup(*ops, diameter=2.0):
    s = M.CamSetup()
    s.tools = [M.CamTool(name='F', diameter=diameter, number=1, step_down=0.5, cut_length=10),
               M.CamTool(name='F1', diameter=1.0, number=2, step_down=0.25, cut_length=10)]
    s.operations = [M.Operation(name=k, kind=k, tool_id=s.tools[o.pop('outil', 0)].id, **{'depth': 1.0, **o})
                    for k, o in ops]
    return s


class TestReprise(unittest.TestCase):
    def _cut(self, **op):
        d, s = _doc(FORMES), _setup(('contour', {'safe_z': 2.0, **op}))
        full = S.compute_all(d, s)[0].moves
        rows = RS.rows(full)
        RS.choose(s.operations[0], full, rows[len(rows) // 3], rows[-1])
        tp = S.compute_all(d, s)[0]
        self.assertIsNotNone(tp.uncut)
        return full, tp

    def test_matiere_relevee(self):
        full, tp = self._cut(z_start=8.0)
        for m in [m for m in tp.moves if m.kind == 'rapid']:
            self.assertGreater(m.z, 8.0)                 # jamais en rapide sous le dessus de la matière
        self.assertEqual(max(m.z for m in tp.moves), max(m.z for m in full))
        self.assertIn('1 entrée(s) dans la matière sur 2', ' '.join(tp.warnings))

    def test_au_zero_comme_avant(self):
        _full, tp = self._cut()
        self.assertEqual([tp.moves[0].z, tp.moves[1].z], [2.0, M.Operation().clear_z])


class TestCycles(unittest.TestCase):
    def test_grand_trou(self):
        d, s = _doc([G.circle((20, 20), 4)]), _setup(('percage_fraise', {'keep_core': True}))
        tp = S.compute_all(d, s)[0]
        cut = [m for m in tp.moves if m.kind == 'feed']
        self.assertGreater(min(math.dist((m.x, m.y), (20, 20)) for m in cut), 2.8)      # le noyau n'est pas traversé
        self.assertEqual(len(tp.cycles), 1)              # le cycle de la machine reste
        self.assertIn('noyau de Ø 4.00', ' '.join(tp.warnings))

    def test_petit_trou_garde_son_cycle(self):
        d = _doc([G.circle((20, 20), 1.9)])
        tp = S.compute_all(d, _setup(('percage_fraise', {})))[0]
        self.assertEqual(len(tp.cycles), 1)
        self.assertAlmostEqual(math.dist((tp.moves[-2].x, tp.moves[-2].y), (20, 20)), 0.0)
        self.assertEqual(S.compute_all(d, _setup(('percage_fraise', {'climb': False})))[0].cycles, [])

    def test_surfacage(self):
        d = _doc(FORMES[1:])
        self.assertEqual(len(S.compute_all(d, _setup(('surfacage', {})))[0].cycles), 1)
        self.assertEqual(S.compute_all(d, _setup(('surfacage', {'pass_depths': '0,1 0,3'})))[0].cycles, [])

    def test_operation_liee(self):
        d = _doc(FORMES)
        first, rest = S.compute_all(d, _setup(('poche', {}), ('poche', {'outil': 1, 'link_previous': True})))
        self.assertEqual(len(first.cycles), 2)
        self.assertTrue(rest.moves)
        self.assertEqual(rest.cycles, [])                # le cycle referait la poche entière


class TestFil(unittest.TestCase):
    def _notes(self, side='exterieur', **params):
        s = M.CamSetup()
        s.operations = [M.Operation(name='fil', kind='fil_edm', side=side, params=params)]
        d = _doc([G.rect(20, 20, 20, 20)], Plate(width=60, height=60, x=0, y=0, thickness=10))
        return [w for w in S.compute_all(d, s)[0].warnings if w.startswith('BLOQUANT')]

    def test_reprise_sur_une_piece_liberee(self):
        for kw in ({'passes': 3}, {'passes': 1}, {'passes': 3, 'side': 'interieur'},
                   {'passes': 3, 'attaches': [{'x': 30, 'y': 20, 'longueur': 1.0}]}):
            self.assertEqual(self._notes(**kw), [], kw)


def _old_thread(tp, center=(20, 20)):
    """Le filet extérieur d'avant la correction : la même hélice, qui tourne à l'envers."""
    for m in tp.moves:
        m.y = 2 * center[1] - m.y
    return tp


class TestSession(unittest.TestCase):
    def test_filet_exterieur(self):
        d = _doc([G.circle((20, 20), 2)])
        for op in ({}, {'climb': False}, {'thread_left': True}, {'thread_lead': 'arc'}, {'z_start': 3.0}):
            s = _setup(('taraudage', {'thread_external': True, **op}))
            tps = S.compute_all(d, s)
            self.assertEqual(S.old_paths(s, tps), set(), op)
            self.assertEqual(S.old_paths(s, [_old_thread(copy.deepcopy(tps[0]))]), {s.operations[0].id}, op)

    def test_trou_traverse(self):
        s = _setup(('percage_fraise', {'keep_core': True}))
        tps = S.compute_all(_doc([G.circle((20, 20), 4), G.circle((40, 20), 30)]), s)
        self.assertEqual(S.old_paths(s, tps), set())
        m = next(m for m, n in zip(tps[0].moves, tps[0].moves[1:]) if m.kind == 'feed' and n.kind == 'rapid')
        m.x, m.y = 20, 20
        self.assertEqual(S.old_paths(s, tps), {s.operations[0].id})

    def test_cycles_retires(self):
        d, s = _doc(FORMES), _setup(('contour', {'offset_add': 0.5}), ('contour', {}))
        a, b = S.compute_all(d, s)
        moves = [(m.kind, m.x, m.y, m.z) for m in a.moves]
        a.cycles, keep = copy.deepcopy(b.cycles), list(b.cycles)
        self.assertTrue(S.mend_kept(s, [a, b]))
        self.assertEqual((a.cycles, b.cycles), ([], keep))
        self.assertEqual([(m.kind, m.x, m.y, m.z) for m in a.moves], moves)
        self.assertIn(S.OLD_CYCLE, a.warnings)
        self.assertFalse(S.mend_kept(s, [a, b]))         # une fois

    def test_panneau(self):
        """Session rouverte : le filet à l'envers seul est recalculé avant l'écriture, l'autre parcours reste."""
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            d = w.canvas.doc
            d.plate = None
            d.add(Shape(path=G.Path([G.circle((20, 20), 2)]), tool=0))
            s = _setup(('taraudage', {'thread_external': True}), ('contour', {}))
            M.store(d, s)
            p = w.cam_panel
            p.compute()
            self.assertFalse(p.outdated())
            memo, tps = p.memo_of(d), copy.deepcopy(p.toolpaths)
            good = [(m.x, m.y, m.z) for m in tps[0].moves]
            _old_thread(tps[0])
            p.display(tps)
            p.restore_memo(memo)
            self.assertIn(S.OLD_PATH, p.toolpaths[0].warnings)
            self.assertTrue(p.outdated())
            other = p.toolpaths[1]
            got = p.current_paths(dates=False)
            self.assertEqual([(m.x, m.y, m.z) for m in got[0].moves], good)
            self.assertIs(got[1], other)
            self.assertFalse(p.outdated())
        finally:
            for t in w.docs:
                t.modified = False
            w.modified, w.session_dir = False, None      # fermée sans rien écrire ni demander
            w.close()
            w.deleteLater()
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
