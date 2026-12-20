"""Round rpochesvue : les poches trop petites pour l'outil sont dites (avis, ligne de l'opération, contrôle avant
l'écriture) et montrées sur le dessin ; celles qu'une opération active grave ne sont pas un problème. Poches fabriquées
au format de `Toolpath.skipped_pockets`."""
import os
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpochesvue.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from vectordrive.cam import model as M
from vectordrive.cam import preflight as PF
from vectordrive.core import geom
from vectordrive.core.document import Document, Group, Layer, Shape
from vectordrive.ui import skipped_pockets as SP

WARNING = 'gravure 2,5D : 2 poche(s) pas gravée(s), la pointe de 0.3 mm n\'y entre pas — un outil plus fin'


def square(x, y, a):
    return [[x, y], [x + a, y], [x + a, y + a], [x, y + a], [x, y]]


def pocket(x, y, a=0.1, reason='trop petite'):
    return {'pts': square(x, y, a), 'area': a * a, 'reason': reason, 'left': None if reason == 'goulet' else 1.0}


def band(x0, y0, x1, y1, *holes):
    """Une poche rectangulaire et ses îles (x0, y0, x1, y1)."""
    def ring(x0, y0, x1, y1):
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    area = (x1 - x0) * (y1 - y0) - sum((c - a) * (d - b) for a, b, c, d in holes)
    return {'pts': ring(x0, y0, x1, y1), 'trous': [ring(*h) for h in holes], 'area': area, 'reason': 'trop petite',
            'left': 1.0}


def line(op, *pts, z=-0.5):
    """Un parcours qui coupe le long de ces points."""
    tp = M.Toolpath(op.id, op.tool_id, name=op.name)
    tp.moves = [M.Move('rapid', *pts[0], 2.0), M.Move('plunge', *pts[0], z)] + [M.Move('feed', *p, z) for p in pts[1:]]
    return tp


def path(op, pockets=(), at=(), z=-0.3, warn=True):
    tp = M.Toolpath(op.id, op.tool_id, name=op.name)
    tp.skipped_pockets = list(pockets)
    if pockets and warn:
        tp.warnings.append(WARNING)
    for x, y in at:
        tp.moves += [M.Move('rapid', x, y, 2.0), M.Move('feed', x, y, z), M.Move('feed', x + 0.02, y, z)]
    return tp


class Status(unittest.TestCase):
    """Sans fenêtre : qui grave quoi. A saute des poches, B passe avec une fraise de 0,3."""

    def setUp(self):
        self.s = M.CamSetup(tools=[M.CamTool(kind='conique', tip=0.5, angle=30.0, diameter=3.0),
                                   M.CamTool(kind='fraise', diameter=0.3)])
        self.a, self.b = (M.Operation(name=n, tool_id=t.id, depth=0.5) for n, t in zip('AB', self.s.tools))
        self.s.operations = [self.a, self.b]

    def of_a(self, *tps, **kw) -> list:
        """(non gravées, en partie, reprises) de A."""
        self.st = SP.status(list(tps), setup=self.s, **kw)
        return [len(v) for v in self.st.of(self.a.id)]

    def test_nobody_engraves_them(self):
        self.assertEqual(self.of_a(path(self.a, [pocket(0, 0), pocket(5, 5)], at=[(20, 20)])), [2, 0, 0])
        self.assertEqual(len(self.st.open), 2)

    def test_engraved_by_another_path(self):
        a = path(self.a, [pocket(0, 0), pocket(5, 5)])
        b = path(self.b, at=[(0.05, 0.05)])
        for order in ([a, b], [b, a]):
            self.assertEqual(self.of_a(*order), [1, 0, 1])
            self.assertEqual(self.st.of(self.a.id)[2][0].by, (b.uid,))
            self.assertEqual(self.st.open[0].box()[0], 5.0)
        self.assertEqual(len(SP.status([a, b]).open), 2)                    # outils inconnus : rien de sûr

    def test_a_rapid_or_a_pass_above_does_not_count(self):
        b = path(self.b, at=[(0.05, 0.05)], z=0.2)
        b.moves.append(M.Move('feed', 30, 30, -0.3))
        self.assertEqual(self.of_a(path(self.a, [pocket(0, 0)]), b), [1, 0, 0])

    def test_the_surface_swept_is_measured(self):
        """Un trait qui traverse une bande, un trou dedans : pas gravée ; un trait tout du long : reprise."""
        a = path(self.a, [band(0, 0, 100, 0.3)])
        for pts in ([(50, -5), (50, 5)], [(50, 0.15), (50, 0.15)]):
            self.assertEqual(self.of_a(a, line(self.b, *pts)), [1, 0, 0])
        self.assertEqual(self.of_a(a, line(self.b, (-1, 0.15), (101, 0.15))), [0, 0, 1])    # (aucun bout dedans)
        self.assertEqual(self.of_a(a, line(self.b, (-1, 0.15), (40, 0.15))), [0, 1, 0])
        self.assertAlmostEqual(self.st.open[0].part[3], 0.4, delta=0.03)
        self.assertRegex(SP.part_text(self.st.open[0]), '^(3[89]|4[0-2]) % de la surface$')
        halves = [line(self.b, (-1, 0.15), (50, 0.15)), line(self.b, (50, 0.15), (101, 0.15))]
        self.assertEqual(self.of_a(a, *halves), [0, 0, 1])                  # à deux, toute la bande
        self.assertEqual(len(self.st.pockets[0].by), 2)

    def test_the_islands_are_not_the_pocket(self):
        """Un cadre fin autour d'un motif : le motif gravé ne grave pas le cadre."""
        frame = band(0, 0, 10, 10, (0.3, 0.3, 9.7, 9.7))
        inside = line(self.b, *[(x, y) for k in range(20) for x, y in ((1, 1 + 0.4 * k), (9, 1 + 0.4 * k))])
        around = line(self.b, (0.15, 0.15), (9.85, 0.15), (9.85, 9.85), (0.15, 9.85), (0.15, 0.15))
        self.assertEqual(self.of_a(path(self.a, [frame]), inside), [1, 0, 0])
        self.assertEqual(self.of_a(path(self.a, [frame]), around), [0, 0, 1])
        del frame['trous']                                                  # parcours d'avant : forme inconnue, doute
        self.assertEqual(self.of_a(path(self.a, [frame]), around), [1, 0, 0])

    def test_an_arc_sweeps_its_round(self):
        b = line(self.b, (0.15, -5))
        b.moves.append(M.Move('arc_ccw', 0.15, 5, -0.5, cx=0.15, cy=0.0))   # un demi-tour de 5, loin de la bande
        self.assertEqual(self.of_a(path(self.a, [band(0, -5, 0.3, 5)]), b), [1, 0, 0])
        self.assertEqual(self.of_a(path(self.a, [band(5.0, -0.5, 5.3, 0.5)]), b), [0, 0, 1])

    def test_barely_scratched_is_not_engraved(self):
        a = path(self.a, [pocket(0, 0)])
        self.assertEqual(self.of_a(a, path(self.b, at=[(0.05, 0.05)], z=-0.015)), [1, 0, 0])
        self.a.z_start = -1.0                                               # au fond d'une poche de 1 mm, que B a faite
        self.assertEqual(self.of_a(a, path(self.b, at=[(0.05, 0.05)], z=-1.0)), [1, 0, 0])

    def test_a_facing_engraves_nothing(self):
        self.b.kind = 'surfacage'
        self.assertEqual(self.of_a(path(self.a, [pocket(0, 0)]), path(self.b, at=[(0.05, 0.05)])), [1, 0, 0])

    def test_another_hold_does_not_count(self):
        a, b = path(self.a, [pocket(0, 0)]), path(self.b, at=[(0.05, 0.05)])
        for k, v in (('setup_face', '-z'), ('body3d', 1)):
            was = getattr(self.b, k)
            setattr(self.b, k, v)
            self.assertEqual(self.of_a(a, b), [1, 0, 0])
            setattr(self.b, k, was)
        self.assertEqual(self.of_a(a, b), [0, 0, 1])

    def test_copies_are_followed_one_by_one(self):
        self.a.copies_x, self.a.copies_dx, self.a.copies_dy = 3, 20.0, 20.0
        a, b = path(self.a, [pocket(0, 0)]), path(self.b, at=[(0.05, 0.05)])
        self.assertEqual(self.of_a(a, b, doc=Document()), [2, 0, 1])        # B ne fait que l'original
        self.assertEqual([p.box()[0] for p in self.st.open], [20.0, 40.0])
        b = path(self.b, at=[(0.05 + 20 * k, 0.05) for k in range(3)])
        self.assertEqual(self.of_a(a, b, doc=Document()), [0, 0, 3])
        self.assertEqual(self.of_a(a, b), [1, 0, 0])                        # pas inconnu : pas dit

    def test_wrapped_paths_are_not_compared(self):
        a, b = path(self.a, [pocket(0, 0)]), path(self.b, at=[(0.05, 0.05)])
        for op in (self.a, self.b):
            op.wrap = 'cylindre'
            self.assertEqual(self.of_a(a, b), [1, 0, 0])
            op.wrap = 'none'

    def test_a_laser_marks_at_zero(self):
        self.s.tools[1].kind = 'laser'
        self.assertEqual(self.of_a(path(self.a, [pocket(0, 0)]), path(self.b, at=[(0.05, 0.05)], z=0.0)), [0, 0, 1])

    def test_a_laser_above_the_matter_marks_nothing(self):
        self.s.tools[1].kind = 'laser'
        self.b.z_start = 0.5
        self.assertEqual(self.of_a(path(self.a, [pocket(0, 0)]), path(self.b, at=[(0.05, 0.05)], z=0.5)), [1, 0, 0])

    def test_the_depth_is_judged_under_the_flank(self):
        """Un cône de 120° ou une boule en lignes espacées : assez bas à l'axe, presque rien entre les lignes."""
        a = path(self.a, [band(0, 0, 6, 6)])
        for tool, step in ((M.CamTool(kind='conique', tip=0.0, angle=120.0, diameter=12.0), 0.8),
                           (M.CamTool(kind='boule', diameter=1.0), 1.2)):
            self.s.tools[1], self.b.tool_id = tool, tool.id
            for k, z, state in ((1, -0.26, [0, 1, 0]), (8, -0.45, [0, 0, 1])):    # 0,5 demandé, la moitié à l'axe
                ys = [n * step / k for n in range(int(6 * k / step) + 1)]
                b = line(self.b, *[(x, y) for y in ys for x in (0, 6)], z=z)
                self.assertEqual(self.of_a(a, b), state)

    def test_same_pocket_for_two_tools_counted_once(self):
        a, b = path(self.a, [pocket(0, 0), pocket(5, 5)]), path(self.b, [pocket(0, 0), pocket(9, 9)])
        self.assertEqual(self.of_a(a, b), [1, 0, 0])                        # dite par la dernière
        self.assertEqual((len(self.st.open), len(self.st.of(self.b.id)[0])), (3, 2))
        around = path(self.b, [band(-1, -1, 9, 9)])                         # une autre, qui l'entoure : pas la même
        self.assertEqual(self.of_a(a, around), [2, 0, 0])

    def deep(self, z, kind='fraise', a=0.2, **kw):
        """Une poche de 0,2 mm sautée à 1,5 de profondeur, toute balayée par un autre outil à `z` : (état, poche)."""
        self.s.tools[1] = M.CamTool(kind=kind, tip=0.2, angle=30.0, diameter=0.3 if kind != 'conique' else 3.0)
        self.b.tool_id, self.a.depth = self.s.tools[1].id, 1.5
        p = dict(pocket(0, 0, a), **kw)
        state = self.of_a(path(self.a, [p]), path(self.b, at=[(0.09, 0.1)], z=z))
        return state.index(1), self.st.pockets[0]

    def test_the_depth_reached_is_compared(self):
        at, p = self.deep(-0.3)
        self.assertEqual((at, p.part[1:]), (1, (0.3, 1.5, None)))
        self.assertEqual(SP.part_text(p), '0,3 mm sur 1,5')
        self.assertEqual(self.deep(-0.75)[0], 2)                            # la moitié : reprise
        at, p = self.deep(-0.1, 'conique')                                  # un cône : ce que la forme lui permet
        self.assertEqual((at, round(p.part[2], 2)), (1, 0.37))
        self.assertEqual(self.deep(-0.2, 'conique')[0], 2)
        self.assertEqual(self.deep(0.0, 'laser')[0], 2)                     # un laser : pas de profondeur
        self.a.z_start = self.b.z_start = -1.0                              # comptée depuis le dessus de l'opération
        part = self.deep(-1.3)[1].part
        self.assertEqual((round(part[1], 6), part[2]), (0.3, 1.5))

    def test_a_sharp_cone_down_a_wedge(self):
        """La descente d'un cône dans un coin qui s'élargit : sa largeur suit la profondeur."""
        tool = self.s.tools[1] = M.CamTool(kind='conique', tip=0.0, angle=30.0, diameter=3.0)
        self.b.tool_id, self.a.depth = tool.id, 3.0
        wedge = {'pts': [[0, 0], [2, -0.15], [2, 0.15], [0, 0]], 'area': 0.3, 'reason': 'trop petite', 'left': 1.0}
        b = line(self.b, (0, 0), z=0.0)
        b.moves.append(M.Move('feed', 1.86, 0, -0.48))
        self.assertEqual(self.of_a(path(self.a, [wedge]), b), [0, 0, 1])

    def test_an_operation_to_compute_again_does_not_count(self):
        a, b = path(self.a, [pocket(0, 0)]), path(self.b, at=[(0.05, 0.05)])
        self.assertEqual(self.of_a(a, b, stale={self.b.id}), [1, 0, 0])
        self.assertEqual(self.st.open[0].maybe, (b.uid,))

    def test_numbers_as_everywhere(self):
        self.assertEqual([SP.num(v, d) for v, d in ((0.43, 2), (0.5, 2), (0.0961, 3), (0.0001, 3), (0.0, 2))],
                         ['0,43', '0,5', '0,096', '< 0,001', '0'])

    def test_a_path_from_before_or_a_broken_outline(self):
        tp = path(self.a, [{'pts': []}, {'pts': [[0, 0], [1, 1]]}, {'pts': [[0, 0], [1, 0], [1, float('nan')]]}])
        self.assertEqual(SP.status([tp]).pockets, [])
        del tp.skipped_pockets
        self.assertEqual(SP.status([tp]).pockets, [])
        flat = dict(pocket(0, 0), pts=[[0, 0], [1, 0], [2, 0], [0, 0]])     # sans surface : montrée, pas mesurée
        bow = dict(pocket(0, 0), pts=[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]], area=0.5)
        self.assertEqual(sum(self.of_a(path(self.a, [flat, bow]), path(self.b, at=[(0.05, 0.05)]))), 2)

    def test_three_thousand_pockets_are_quick(self):
        many = [pocket(i % 60 * 0.5, i // 60 * 0.5) for i in range(3000)]
        b = path(self.b, at=[(i % 400 * 0.1, i // 400 * 0.1) for i in range(60000)])
        a = path(self.a, many)
        t = time.perf_counter()
        state = self.of_a(a, b)
        self.assertLess(time.perf_counter() - t, 4.0)
        self.assertEqual(sum(state), 3000)
        self.assertTrue(state[2])


class Window(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        cls.w.resize(1200, 800)
        cls.w.show()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def setUp(self):
        self.cp = cp = self.w.cam_panel
        self.shapes = [Shape(path=geom.Path([geom.polyline([tuple(p) for p in square(*s)[:-1]], closed=True)]))
                       for s in ((0, 0, 40), (10, 10, 0.1), (20, 10, 0.1))]
        doc = Document()
        doc.layers[:] = [Layer(name='Plan 1', items=[self.shapes[0], Group(children=[self.shapes[1]]),
                                                     self.shapes[2]])]
        doc.active = doc.layers[0].id
        self.w.doc = doc
        self.w.canvas.set_document(doc)
        s = M.CamSetup()
        big, fine = M.CamTool(name='3006', number=1, kind='conique', tip=0.3), M.CamTool(name='3001', number=2, tip=0.1)
        s.tools = [big, fine]
        ids = [x.id for x in self.shapes]
        self.a = M.Operation(name='Gravure', kind='vcarve', tool_id=big.id, items=list(ids))
        self.b = M.Operation(name='Finesse', kind='vcarve', tool_id=fine.id, items=list(ids))
        s.operations = [self.a, self.b]
        cp.save(s)
        cp.display([])
        cp.refresh()
        self.two = [pocket(10, 10), pocket(20, 10, reason='goulet')]
        self.addCleanup(cp.display, [])

    def shown(self, *tps):
        self.cp.display(list(tps))
        self.app.processEvents()
        return self.cp.announce_pockets()

    def name_cell(self, r=0):
        return self.cp.ops.item(r, 0)

    def test_notice_once_per_calculation_and_not_modal(self):
        tp = path(self.a, self.two)
        lines = self.shown(tp)
        self.assertEqual(lines, ['« Gravure » : 2 poches trop petites pour cet outil (3006) : non gravées'])
        box = self.cp.pockets_box
        self.assertTrue(box.isVisible())
        self.assertFalse(box.isModal())
        self.assertEqual(self.cp.announce_pockets(), [])
        button = next(b for b in box.findChildren(QPushButton) if b.text() == 'Montrer')
        button.click()
        self.assertIsNone(self.cp.pockets_box)
        self.assertEqual(len(self.cp.pockets_window.pockets), 2)
        self.assertIn(SP.OVERLAY_KEY, self.w.canvas.overlays)
        self.shown(path(self.a, self.two[:1]))            # un nouveau calcul : éteint, un nouvel avis au singulier
        self.assertIsNone(self.cp.pockets_window)
        self.assertNotIn(SP.OVERLAY_KEY, self.w.canvas.overlays)
        self.assertIn('1 poche trop petite pour cet outil (3006) : non gravée', self.cp.pockets_box.text())

    def test_a_real_calculation(self):
        """Du calcul à l'avis : la Finition au cône laisse deux poches, une pointe fine les reprend."""
        s = self.cp.setup()
        for t, tip in zip(s.tools, (0.5, 0.02)):
            t.kind, t.tip, t.angle, t.diameter = 'conique', tip, 30.0, 3.0
        for o in s.operations:
            o.depth, o.vcarve_edges_only = 0.2, True
            o.items = [x.id for x in self.shapes[1:]]    # sans le cadre (elles y seraient des îles)
        self.cp.save(s)
        self.cp.refresh()
        self.cp.compute_op(self.cp.setup().operations[0])
        self.assertIn('« Gravure » : 2 poches trop petites', self.cp.pockets_box.text())
        self.cp.compute()
        self.assertIsNone(self.cp.pockets_box)
        taken = SP.lines_of(self.cp, SP.status_of(self.cp), self.a.id)
        self.assertEqual([bad for bad, _t in taken], [SP.INFO])

    def test_a_real_linked_chain(self):
        """La suivante liée : la liste de la première est pleine, dite reprise, sans avis ni avertissement."""
        s = self.cp.setup()
        for t, tip in zip(s.tools, (0.5, 0.02)):
            t.kind, t.tip, t.angle, t.diameter = 'conique', tip, 30.0, 3.0
        for o in s.operations:
            o.depth, o.vcarve_edges_only, o.items = 0.2, True, [x.id for x in self.shapes[1:]]
        s.operations[1].link_previous = True
        self.cp.save(s)
        self.cp.refresh()
        self.cp.compute()
        self.assertEqual(len(self.cp.toolpaths[0].skipped_pockets), 2)
        self.assertIsNone(self.cp.pockets_box)
        self.assertEqual([[b for b, t in SP.warnings(self.cp, tp) if 'poche' in t] for tp in self.cp.toolpaths],
                         [[SP.INFO], []])
        self.assertIn('reprises par l’opération suivante (« Finesse »)', self.cp.info.text())
        s = self.cp.setup()                               # la fine retouchée : à recalculer, elle ne compte plus
        s.operations[1].depth = 0.1
        self.cp.save(s)
        self.cp.refresh()
        self.assertTrue(self.name_cell().text().startswith('⚠ 2 · '))
        self.assertIn('non gravées ; opération à calculer : « Finesse »', self.name_cell().toolTip())
        self.cp.compute_op(self.cp.setup().operations[1])
        self.assertNotIn('⚠', self.name_cell().text())

    def test_taken_in_part_is_a_quieter_alert(self):
        self.a.depth = 1.5
        s = self.cp.setup()
        s.operations[0].depth = 1.5
        self.cp.save(s)
        self.cp.refresh()
        plain = self.name_cell().data(Qt.ItemDataRole.ForegroundRole)
        tps = [path(self.a, self.two), path(self.b, at=[(10.05, 10.05), (20.05, 10.05)])]
        self.assertEqual(self.shown(*tps), [])
        self.assertIsNone(self.cp.pockets_box)            # pas de fenêtre : la barre d'état, la ligne sans orange
        text = '2 poches trop petites pour cet outil (3006) : reprises en partie (0,3 mm sur 1,5) par « Finesse »'
        self.assertEqual(self.w.statusBar().currentMessage(), '⚠ ' + text)
        self.assertTrue(self.name_cell().text().startswith('⚠ 2 · '))
        self.assertEqual(self.name_cell().data(Qt.ItemDataRole.ForegroundRole), plain)
        self.assertEqual(self.check(*tps), [(PF.ATTENTION, '« Gravure » : ' + text)])
        win = SP.show(self.cp)
        self.assertEqual(win.head.text(), '2 reprises en partie')
        self.assertEqual(win.model.index(0, 2).data(), 'reprise en partie (0,3 mm sur 1,5)')
        win.show_all()
        self.assertEqual((len(win.light.rings(self.w.canvas)), len(win.light.rings(self.w.canvas, True))), (0, 2))
        self.assertFalse(self.w.canvas.grab().isNull())

    def test_taken_by_the_next_operation_without_alarm(self):
        lines = self.shown(path(self.a, self.two), path(self.b, at=[(10.05, 10.05), (20.05, 10.05)]))
        self.assertEqual(lines, [])
        self.assertIsNone(self.cp.pockets_box)
        self.assertIn('reprises par l’opération suivante (« Finesse »)', self.w.statusBar().currentMessage())
        self.assertNotIn('⚠', self.name_cell().text())
        self.assertIn('reprises par l’opération suivante', self.name_cell().toolTip())
        self.assertIn('reprises par l’opération suivante', self.cp.info.text())
        self.assertNotIn('⚠', self.cp.info.text())
        self.assertIsNone(SP.show(self.cp))
        self.cp.set_path_on(1, False)                     # la reprise mise à l'arrêt : elles ne sont plus gravées
        self.assertTrue(self.name_cell().text().startswith('⚠ 2 · '))
        self.cp.set_path_on(1, True)
        self.assertNotIn('⚠', self.name_cell().text())

    def test_the_line_of_the_operation(self):
        before = (self.name_cell().text(), self.name_cell().data(Qt.ItemDataRole.ForegroundRole))
        self.shown(path(self.a, self.two))
        self.cp._sync_eyes()
        self.assertEqual(self.name_cell().text(), '⚠ 2 · ' + before[0])
        self.assertEqual(self.name_cell().toolTip().count('non gravées'), 1)
        self.assertEqual(self.cp.op_name_shown(0), 'Gravure')               # renommer : le nom seul
        self.cp._select_row(self.cp.ops, 0)
        texts = [a.text() for a in self.cp.op_menu(exec_menu=False).actions()]
        self.assertIn('Montrer les poches non gravées (2)', texts)
        self.cp.display([path(self.a)])
        self.assertEqual((self.name_cell().text(), self.name_cell().data(Qt.ItemDataRole.ForegroundRole)), before)
        self.assertNotIn('Montrer les poches', ' '.join(a.text() for a in self.cp.op_menu(exec_menu=False).actions()))

    def test_the_warning_of_the_calculation_is_said_once(self):
        tp = path(self.a, self.two)
        tp.warnings.append('autre chose')
        self.cp.display([tp])
        self.assertEqual(SP.warnings(self.cp, tp), [
            (SP.ALARM, 'autre chose'), (SP.ALARM, '2 poches trop petites pour cet outil (3006) : non gravées')])

    def check(self, *tps):
        self.cp.display(list(tps))
        self.cp.preflight(list(tps), exec_dialog=False)
        return [n for n in self.cp.last_preflight.report.notes if 'poche' in n[1]]

    def test_check_before_writing(self):
        self.w.settings.setValue('fao/verifier', True)
        self.addCleanup(self.w.settings.remove, 'fao/verifier')
        notes = self.check(path(self.a, self.two))
        self.assertEqual(notes, [(PF.ATTENTION,
                                  '« Gravure » : 2 poches trop petites pour cet outil (3006) : non gravées')])
        notes = self.check(path(self.a, self.two), path(self.b, at=[(10.05, 10.05), (20.05, 10.05)]))
        self.assertEqual([n[0] for n in notes], [PF.INFO])
        notes = self.check(path(self.a, self.two), path(self.b, self.two))
        self.assertEqual([n[0] for n in notes], [PF.ATTENTION])              # sautées par les deux : dites une fois
        self.assertIn('« Finesse »', notes[0][1])

    def test_go_from_one_to_the_next_then_escape(self):
        self.shown(path(self.a, [pocket(10, 10), pocket(20, 10, 0.2), pocket(30, 30, 0.3)]))
        win = SP.show(self.cp)
        canvas = self.w.canvas
        self.assertFalse(win.isModal())
        self.assertFalse(canvas.grab().isNull())
        undo, modified = len(self.w._undo), self.w.modified
        seen = []
        for _ in range(4):
            win.b_next.click()
            at = canvas.to_screen(*win.light.mid[win.light.current].tolist())
            self.assertTrue(canvas.rect().contains(at.toPoint()))
            self.assertFalse(win.frameGeometry().contains(canvas.mapToGlobal(at.toPoint())))   # pas sous la fenêtre
            seen.append(tuple(int(v) for v in win.light.mid[win.light.current]))
            self.assertGreater(canvas.scale, 50)
        self.assertEqual(seen, [(30, 30), (20, 10), (10, 10), (30, 30)])    # la plus grande d'abord, en boucle
        win.b_prev.click()
        self.assertEqual(win.light.current, 2)
        win.show_all()
        self.assertEqual(len(win.light.rings(canvas)), 3)                   # minuscules en vue d'ensemble : un anneau
        self.assertEqual((len(self.w._undo), self.w.modified), (undo, modified))
        canvas.select([self.shapes[0]])
        canvas.setFocus()
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        self.assertNotIn(SP.OVERLAY_KEY, canvas.overlays)
        self.assertIsNone(self.cp.pockets_window)
        self.assertEqual(canvas.selection, [self.shapes[0]])
        QTest.keyClick(canvas, Qt.Key.Key_Escape)                           # l'Échap d'après : comme d'habitude
        self.assertEqual(canvas.selection, [])

    def test_escape_in_the_window_and_the_cross(self):
        self.shown(path(self.a, self.two))
        for leave in (lambda w: QTest.keyClick(w, Qt.Key.Key_Escape), lambda w: w.close()):
            leave(SP.show(self.cp, self.a.id))
            self.assertNotIn(SP.OVERLAY_KEY, self.w.canvas.overlays)
            self.assertIsNone(self.cp.pockets_window)

    def test_the_texts_of_a_row(self):
        self.shown(path(self.a, self.two + [dict(pocket(30, 30, 0.5), left=0.4)]))
        win = SP.show(self.cp)
        rows = [[win.model.index(r, c).data() for c in range(4)] for r in range(3)]
        self.assertEqual(rows[0], ['0,5 × 0,5', '0,25', 'trop petite pour la pointe (reste 40 %)', 'Gravure'])
        self.assertEqual([r[2] for r in rows[1:]], ['trop petite pour la pointe', 'derrière un passage trop étroit'])

    def test_a_cut_path_is_measured_again(self):
        """Une reprise d'usinage coupe le parcours : même nom, moins de mouvements."""
        b = path(self.b, at=[(10.05, 10.05), (20.05, 10.05)])
        self.shown(path(self.a, self.two), b)
        self.assertEqual(len(SP.status_of(self.cp).open), 0)
        b.moves = b.moves[:3]
        self.cp._sync_eyes()
        self.assertEqual([p.box()[0] for p in SP.status_of(self.cp).open], [20.0])
        self.assertTrue(self.name_cell().text().startswith('⚠ 1 · '))

    def test_the_window_follows_the_operations(self):
        b = path(self.b, at=[(10.05, 10.05)])
        self.shown(path(self.a, self.two), b)
        win = SP.show(self.cp)
        self.assertEqual(win.model.rowCount(), 1)
        self.cp.set_path_on(1, False)                     # la reprise à l'arrêt : une poche de plus
        self.assertIs(self.cp.pockets_window, win)
        self.assertEqual((win.model.rowCount(), win.head.text(), len(win.light.mid)), (2, '2 poches non gravées', 2))
        self.assertIs(self.w.canvas.overlays[SP.OVERLAY_KEY], win.light)
        win.b_next.click()
        self.assertEqual(win.light.current, 0)
        self.cp.set_path_on(0, False)                     # l'opération qui les saute à l'arrêt : éteinte
        self.assertEqual((self.cp.pockets_window, self.cp.pockets_box), (None, None))
        self.assertNotIn(SP.OVERLAY_KEY, self.w.canvas.overlays)
        self.cp.set_path_on(0, True)
        SP.show(self.cp)
        s = self.cp.setup()                               # … ou retirée
        s.operations[:] = s.operations[1:]
        self.cp.save(s)
        self.cp.refresh()
        self.assertIsNone(self.cp.pockets_window)

    def test_moved_shapes_switch_the_highlight_off(self):
        self.shown(path(self.a, self.two))
        doc = self.w.doc
        win = SP.show(self.cp)
        doc.layers[0].items.append(Shape(path=geom.Path([geom.rect(200, 200, 1, 1)])))
        self.w.canvas.documentChanged.emit()              # un autre objet : rien à voir avec elles
        QTest.qWait(250)
        self.assertIs(self.cp.pockets_window, win)
        self.w.push_undo('Déplacer')
        self.shapes[2].path = geom.Path([geom.rect(25, 10, 0.1, 0.1)])
        self.w.canvas.documentChanged.emit()
        QTest.qWait(250)
        self.assertIsNone(self.cp.pockets_window)
        win = SP.show(self.cp)                            # montrée quand même, puis Annuler
        self.w.undo()
        QTest.qWait(250)
        self.assertIsNone(self.cp.pockets_window)
        self.assertNotIn(SP.OVERLAY_KEY, self.w.canvas.overlays)

    def test_the_assistant_in_another_tab_leaves_the_window(self):
        self.shown(path(self.a, self.two))
        win = SP.show(self.cp)
        mine = self.w.docs[self.w.doc_index]
        self.w._open_in_tab(Document(), None)
        other = self.w.docs[self.w.doc_index]
        self.addCleanup(lambda: self.w.close_tab(self.w.docs.index(other)))
        self.w._load_tab(self.w.docs.index(mine))
        win = SP.show(self.cp)
        with self.w.agent_visit(other):
            self.assertIs(self.cp.pockets_window, win)
        self.app.processEvents()
        self.assertIs(self.cp.pockets_window, win)
        self.assertIn(SP.OVERLAY_KEY, self.w.canvas.overlays)
        with self.w.agent_visit(mine):                    # il calcule dans l'onglet de l'utilisateur : pas de fenêtre
            self.cp.display([path(self.a, self.two)])
            self.assertEqual(len(self.cp.announce_pockets()), 1)
            self.assertIsNone(self.cp.pockets_box)
        self.assertEqual(len(self.cp.announce_pockets()), 1)                # … et l'avis reste à dire
        self.assertIsNotNone(self.cp.pockets_box)

    def test_a_ring_is_hollow_and_has_two_edges(self):
        ring = [Shape(path=geom.Path([geom.rect(a, a, 10 - 2 * a, 10 - 2 * a)])) for a in (0, 0.2)]
        self.w.doc.layers[0].items[:] = ring
        s = self.cp.setup()
        s.operations[0].items = [x.id for x in ring]
        self.cp.save(s)
        self.cp.refresh()
        self.shown(path(self.a, [band(0, 0, 10, 10, (0.2, 0.2, 9.8, 9.8))]))
        win = SP.show(self.cp)
        self.assertFalse(win.light.paths[0].contains(QPointF(5, 5)))
        self.assertTrue(win.light.paths[0].contains(QPointF(0.1, 5)))
        win.b_select.click()
        self.assertEqual(self.w.canvas.selection, ring)

    def test_a_frame_left_aside_is_no_alert(self):
        """« Pas de passe sur le cadre » : le cadre n'est pas une poche oubliée."""
        ring = [Shape(path=geom.Path([geom.rect(a, a, 10 - 2 * a, 10 - 2 * a)])) for a in (0, 0.2)]
        self.w.doc.layers[0].items[:] = ring
        s = self.cp.setup()
        s.tools[0].tip, s.tools[0].angle, s.tools[0].diameter = 0.5, 30.0, 3.0
        op = s.operations[0]
        op.items, op.depth, op.vcarve_edges_only, op.finish_rule = [x.id for x in ring], 0.2, True, 877
        for skip, n in ((False, 1), (True, 0)):
            op.finish_skip_frame = skip
            self.cp.save(s)
            self.cp.refresh()
            self.cp.compute_op(self.cp.setup().operations[0])
            self.assertEqual(len(SP.status_of(self.cp).open), n)
            self.assertEqual(self.cp.pockets_box is not None, bool(n))

    def test_select_the_outlines(self):
        self.shown(path(self.a, self.two))
        SP.show(self.cp).b_select.click()
        self.assertEqual(self.w.canvas.selection, self.w.doc.layers[0].items[1:])   # le groupe entier, la forme

    def test_three_thousand_are_shown_quickly(self):
        self.cp.display([path(self.a, [pocket(i % 60 * 0.6, i // 60 * 0.6) for i in range(3000)])])
        t = time.perf_counter()
        win = SP.show(self.cp)
        win.show_all()
        self.w.canvas.grab()
        for _ in range(5):
            win.step(1)
            self.w.canvas.grab()
        self.assertLess(time.perf_counter() - t, 5.0)
        self.assertEqual(win.model.rowCount(), 3000)

    def test_nothing_more_in_the_drawing_or_the_session(self):
        from vectordrive.ui import session
        tp = path(self.a, self.two)
        self.shown(tp)
        SP.show(self.cp)
        self.assertEqual(len(self.w.doc.layers), 1)
        self.assertEqual(len(self.w.doc.layers[0].items), 3)
        back = session.paths_from_bytes(session.paths_bytes([tp]))[0]
        self.assertEqual(back.skipped_pockets, tp.skipped_pockets)


if __name__ == '__main__':
    unittest.main()
