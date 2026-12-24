"""Round « dparc2 » (24/12) : relecture des corrections de « dparc ». Le programme écrit va dans le sens montré
(parcours inversé à liaisons basses ou repris en partie), une session rend le parcours entier d'une reprise d'usinage,
un surfaçage éteint sous un brut surélevé fait recalculer les opérations d'après, la ligne commune sépare des pièces à
quelques centièmes du diamètre et garde ses micro-attaches, un bras trop étroit n'est plus traversé en pleine matière
par la finition trochoïdale."""
import json
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: F401,E402

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model as M, post, restart, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402
from vectordrive.plugins import REGISTRY  # noqa: E402

CARRE = geom.rect(0, 0, 20, 10)
BRAS = [(0, 0), (11.32, 0), (11.32, 6.37), (5.66, 6.37), (5.66, 15.93), (0, 15.93)]


def fill(doc, s, contours, tools, ops, stock=0.0):
    """Le dessin et le réglage remplis : un objet par contour, les opérations sur tous. Rend les identifiants."""
    doc.plate = Plate(x=-20, y=-20, width=120, height=80, thickness=20)
    ids = []
    for c in contours:
        sh = Shape(path=geom.Path([c]))
        doc.add(sh)
        ids.append(sh.id)
    s.tools = [M.CamTool(**{**dict(name=f'T{i}', number=i + 1, kind='fraise', diameter=4.0, cut_length=20.0, feed=900.0,
                                   plunge=200.0, spindle=12000.0, step_down=1.0, flutes=2), **t})
               for i, t in enumerate(tools)]
    s.operations = [M.Operation(**{**dict(name=f'O{i}', tool_id=s.tools[k].id, items=list(ids), depth=2.0), **o})
                    for i, (k, o) in enumerate(ops)]
    if stock:
        s.stock2d = {'kind': 'plaque', 'top': stock}
    return ids


def compute(contours, tools, ops, stock=0.0):
    doc, s = Document(), M.CamSetup()
    fill(doc, s, contours, tools, ops, stock)
    return S.compute_all(doc, s)


def turn(moves) -> float:
    """Aire signée balayée par les coupes : son signe dit le sens du parcours."""
    return sum(a.x * b.y - b.x * a.y for a, b in zip(moves, moves[1:]) if b.kind != 'rapid') / 2


class Written(unittest.TestCase):
    """Ce que reçoit le post-traitement, contre ce que montre le panneau FAO."""

    def window(self, contours, tools, ops, stock=0.0):
        from vectordrive.ui.main_window import MainWindow
        self.got = []

        def essai(toolpaths, setup, **_k):
            self.got.append([(tp.op_id, list(tp.moves), list(tp.warnings)) for tp in toolpaths])
            return post.PostResult('ESSAI', [], '.nc')
        REGISTRY.posts['essai'] = ('Essai', essai)
        self.addCleanup(REGISTRY.posts.pop, 'essai', None)
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        cp = w.cam_panel
        s = cp.setup()
        self.ids = fill(w.canvas.doc, s, contours, tools, ops, stock)
        s.post = 'essai'
        cp.save(s)
        self.cp = cp
        return cp

    def program(self, recompute=True):
        self.got.clear()
        self.cp.program_preview(recompute=recompute)
        self.assertTrue(self.got, 'aucun programme')
        return self.got[-1]

    def low_links(self):
        """Une poche, puis deux triangles dedans, à liaisons basses ; le second parcours est choisi."""
        tri = [geom.polyline([(x, 8), (x + 7, 8), (x, 15)], True) for x in (8, 24)]
        cp = self.window([geom.rect(0, 0, 40, 40), *tri], [{}, dict(diameter=2.0)],
                         [(0, dict(kind='poche')), (1, dict(kind='contour', side='interieur', depth=3.0,
                                                            safe_z_faced=0.3, clear_z=0.3))])
        s = cp.setup()
        s.operations[0].items, s.operations[1].items = self.ids[:1], self.ids[1:]
        cp.save(s)
        cp.compute()
        self.assertIsNotNone(cp.toolpaths[1].unfaced)
        cp.paths.setCurrentRow(1)
        return cp

    def partial(self, first=60):
        """Un contour en trois passes, repris au mouvement `first`. Rend le nombre de mouvements du parcours entier."""
        cp = self.window([CARRE], [{}], [(0, dict(kind='contour', depth=3.0))])
        cp.compute()
        moves = cp.toolpaths[0].moves
        s = cp.setup()
        restart.choose(s.operations[0], moves, first, len(moves) - 20)
        cp.save(s)
        self.assertLess(len(self.program()[0][1]), len(moves))
        return len(moves)

    def reopened(self):
        """Les parcours écrits dans la session puis relus, comme à la réouverture."""
        from vectordrive.ui import session
        cp = self.cp
        memo = json.loads(json.dumps(cp.memo_of(cp.doc)))
        cp.toolpaths = session.paths_from_bytes(session.paths_bytes(cp.toolpaths))
        for n in cp.MEMOS:
            (getattr(cp, n, None) or {}).pop(id(cp.doc), None)
        cp.restore_memo(memo)

    def test_reversed_path_with_low_links(self):
        cp = self.low_links()
        before = turn(cp.toolpaths[1].moves)
        cp.reverse_path()
        shown = turn(cp.toolpaths[1].moves)
        self.assertLess(before * shown, 0)
        self.assertGreater(turn(self.program(recompute=False)[1][1]) * shown, 0,
                           'avant : montré inversé, écrit dans le sens d’origine')
        self.assertGreater(turn(self.program()[1][1]) * shown, 0)

    def test_reversed_again_from_the_path_memory(self):
        cp = self.low_links()
        cp.reverse_path()
        shown = turn(cp.toolpaths[1].moves)
        s = cp.setup()
        for depth in (3.4, 3.0):                                             # la seconde fois : repris de la mémoire
            s.operations[1].depth = depth
            cp.save(s)
            _op, moves, _w = self.program()[1]
            self.assertGreater(S.LAST_RUN['reused'], 0)
            self.assertAlmostEqual(min(m.z for m in moves), -depth)
            self.assertGreater(turn(moves) * shown, 0, depth)
        cp.compute_op(s.operations[1])                                       # ⟳, ou le formulaire validé
        self.assertGreater(turn(self.program(recompute=False)[1][1]) * shown, 0)

    def test_reversed_path_taken_up_part_way(self):
        whole = self.partial()
        cp = self.cp
        before = turn(cp.toolpaths[0].moves)
        cp.paths.setCurrentRow(0)
        cp.reverse_path()
        _op, moves, said = self.program()[0]
        self.assertLess(before * turn(moves), 0, 'avant : montré inversé, écrit dans le sens d’origine')
        self.assertGreaterEqual(len(moves), whole)
        self.assertTrue(any('usiné en entier' in w for w in said), said)

    def test_session_keeps_the_whole_path(self):
        whole = self.partial()
        part = self.program()[0]
        self.reopened()
        again = self.program()[0]
        self.assertEqual(len(again[1]), len(part[1]))
        self.assertEqual(again[2], part[2], 'avant : « ignorée, usiné en entier » alors qu’un morceau est écrit')
        s = self.cp.setup()
        restart.forget(s.operations[0])
        self.cp.save(s)
        self.assertEqual(len(self.program()[0][1]), whole, 'avant : la fin de la pièce jamais usinée')

    def test_old_session_with_a_part_is_computed_again(self):
        whole = self.partial()
        cp = self.cp
        cp.toolpaths[0].uncut = None                                         # ce que gardait une session d'avant
        cp.toolpaths[0].warnings = [restart.NOTE + ' : du mouvement 61 au mouvement 191 sur 210']
        S.mend_kept(cp.setup(), cp.toolpaths)                                # (à la réouverture)
        self.assertEqual(S.old_paths(cp.setup(), cp.toolpaths), {cp.toolpaths[0].op_id})
        s = cp.setup()
        restart.forget(s.operations[0])
        cp.save(s)
        self.assertEqual(len(self.program()[0][1]), whole)

    def test_low_links_reopened(self):
        self.low_links()
        self.reopened()
        s = self.cp.setup()
        s.operations[0].enabled = False                                      # plus rien de vidé avant : dégagement haut
        self.cp.save(s)
        _op, moves, _w = self.program()[0]
        self.assertGreaterEqual(min(m.z for m in moves if m.kind == 'rapid' and m is not moves[0]), 0.3 - 1e-9)
        again = [(m.kind, m.x, m.y, m.z) for m in moves]
        S.clear_toolpath_cache()
        self.cp.compute()
        self.assertEqual(again, [(m.kind, m.x, m.y, m.z) for m in self.program()[0][1]],
                         'avant : liaisons restées basses au-dessus d’une matière pleine')

    def test_linked_operation_when_the_one_before_is_switched_off(self):
        cp = self.window([geom.rect(0, 0, 40, 30)], [{}, dict(diameter=2.0)],
                         [(0, dict(kind='poche')), (1, dict(kind='contour', side='interieur', link_previous=True))])
        cp.compute()
        self.assertLess(abs(turn(self.program()[1][1])), 1000)               # les angles seulement
        s = cp.setup()
        s.operations[0].enabled = False
        cp.save(s)
        (_op, moves, _w), = self.program()
        self.assertGreater(abs(turn(moves)), 2000, 'avant : les angles seuls, le reste du contour jamais usiné')

    def test_facing_switched_off_under_a_high_stock(self):
        cp = self.window([CARRE], [{}, dict(diameter=2.0)],
                         [(0, dict(kind='surfacage', depth=0.4, items=[])), (0, dict(kind='contour')),
                          (1, dict(kind='gravure', side='sur', depth=0.3))], stock=1.0)
        cp.compute()
        s = cp.setup()
        s.operations[0].enabled = False
        cp.save(s)
        for _op, moves, _w in self.program():
            self.assertGreater(min(m.z for m in moves if m.kind == 'rapid'), 1.0,
                               'avant : déplacements rapides à 0,5 mm dans un brut de 1 mm')


class CommonLine(unittest.TestCase):
    def between(self, gap, width=20.0, **o):
        """(coupes à pleine profondeur entre deux pièces écartées de `gap`, avertissements)"""
        tool = o.pop('tool', {})
        (tp,) = compute([geom.rect(0, 0, 20, 10), geom.rect(20 + gap, 0, 20, 10)], [tool],
                        [(0, {**dict(kind='contour', side='exterieur', common_line=True), **o})])
        cut = sum(max(0.0, min(9, max(a.y, b.y)) - max(1, min(a.y, b.y))) for a, b in zip(tp.moves, tp.moves[1:])
                  if b.kind == 'feed' and 20 < b.x < 20 + gap and abs(a.x - b.x) < 1e-6 and b.z <= -tp_depth(tp) + 1e-6)
        return cut, tp.warnings

    def test_a_few_hundredths_short(self):
        for gap in (3.98, 3.96):
            cut, said = self.between(gap, step_down=2.0)
            self.assertGreater(cut, 7.9, 'avant : deux pièces à 3,98 mm pour un Ø 4 plus séparées du tout')
            self.assertFalse(any('non coupés' in w for w in said))
        self.assertLess(self.between(3.5, step_down=2.0)[0], 0.1)            # la voisine jamais entamée

    def test_dashes_and_laser_joints(self):
        full = self.between(4.0, step_down=2.0)[0]
        for o in (dict(tab_mode='pointille'), dict(tab_mode='nettoyer')):
            (tp,) = compute([geom.rect(0, 0, 20, 10), geom.rect(24, 0, 20, 10)], [{}],
                            [(0, dict(kind='contour', side='exterieur', common_line=True, tabs=2, tab_width=1.0,
                                      tab_height=0.5, **o))])
            self.assertFalse(any(abs(b.z + 1.5) < 1e-6 and b.kind == 'feed' for b in tp.moves),
                             'avant : des ponts de hauteur à la place')
        self.assertGreater(full, 7.9)
        got = []
        for tabs in (0, 2):
            (tp,) = compute([geom.rect(0, 0, 20, 10), geom.rect(20.1, 0, 20, 10)], [dict(kind='laser', diameter=0.1)],
                            [(0, dict(kind='laser_decoupe', side='exterieur', depth=1.0, common_line=True, tabs=tabs,
                                      tab_width=1.0, tab_height=0.4))])
            got.append(sum(math.hypot(b.x - a.x, b.y - a.y) for a, b in zip(tp.moves, tp.moves[1:])
                           if b.kind != 'rapid'))
        self.assertLess(got[1], got[0] - 3.0, 'avant : micro-attaches oubliées, pièces libérées')


def tp_depth(tp) -> float:
    return -min(m.z for m in tp.moves)


class Tools(unittest.TestCase):
    def test_thread_mill_bigger_than_its_hole(self):
        def said(d):
            (tp,) = compute([geom.circle((10, 5), 2.5)], [dict(diameter=d)], [(0, dict(kind='taraudage', depth=4.0,
                                                                                       thread='M6'))])
            return any('plus grosse que' in w for w in tp.warnings)
        self.assertTrue(said(5.5), 'avant : rien')
        self.assertFalse(said(4.0))

    def test_narrow_arm_is_left_to_a_smaller_tool(self):
        (tp,) = compute([geom.polyline(BRAS, True)], [{}],
                        [(0, dict(kind='trochoidal', side='interieur', troch_geom='detourage'))])
        self.assertTrue(any(m.fin is True for m in tp.moves))
        rough = [(m.x, m.y) for m in tp.moves if m.kind != 'rapid' and m.fin is not True and m.z < 0]
        far = max(min(math.hypot(m.x - x, m.y - y) for x, y in rough) for m in tp.moves if m.fin is True)
        self.assertLess(far, 2.0, 'avant : 6 mm de rainure pleine, à pleine profondeur, en finition')
        self.assertTrue(any('trop étroit' in w for w in tp.warnings))


class KeptCycles(unittest.TestCase):
    def test_cycles_too_close_dropped_from_a_session(self):
        for gap, left in ((3.0, 0), (4.0, 2)):
            doc, s = Document(), M.CamSetup()
            fill(doc, s, [CARRE, geom.rect(20 + gap, 0, 20, 10)], [{}], [(0, dict(kind='contour', side='exterieur'))])
            tp = S.compute_all(doc, s)[0]
            tp.cycles = [{'kind': 'decoupe_rectangle', 'x': x, 'y': 5.0, 'width': 20.0, 'height': 10.0, 'corner': 0.0,
                          'depth': 2.0, 'infeed': 1.0, 'side': 'Outside'} for x in (10.0, 30.0 + gap)]
            S.mend_kept(s, [tp])
            self.assertEqual(len(tp.cycles), left, 'avant : chaque cycle entamait l’autre pièce')


if __name__ == '__main__':
    unittest.main()
