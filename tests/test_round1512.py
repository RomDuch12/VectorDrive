"""Round nsinge (26/12 : « autonomie : invest debug rust improve ») — des gestes tirés au sort dans toute l'application,
jugés après chaque suite (Défaire, Refaire, calques verrouillés, parcours refaits à neuf). Ce qu'ils ont trouvé : le
cône d'une gamme prenait l'outil d'avant d'une autre gamme et laissait de la matière ; les commandes sans sélection
changeaient les calques verrouillés et masqués ; Défaire ne rendait pas le point zéro d'une plaque ; des volumes
disparaissaient ; perforer beaucoup de pièces, une texture fine : la fenêtre ne répondait plus."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'nsinge.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import gamme, linkprev, model, strategies as S  # noqa: E402
from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape, Text  # noqa: E402


def star(x, y, r=12.0) -> Shape:
    """Une étoile à cinq branches : des pointes que la fraise n'atteint pas."""
    pts = []
    for k in range(10):
        a, q = math.pi * k / 5 + math.pi / 2, r if k % 2 == 0 else r / 2
        pts.append((x + q * math.cos(a), y + q * math.sin(a)))
    return Shape(path=G.Path([G.polyline(pts, True)]))


def rect(x=10.0, y=10.0, w=20.0, h=10.0) -> Shape:
    return Shape(path=G.Path([G.rect(x, y, w, h)]))


class GammeCone(unittest.TestCase):
    """Une gamme fraise Ø 2 puis cône 30° sur un logo ; à côté, le même outil sert autrement sur un autre."""

    def setUp(self):
        S.clear_toolpath_cache()
        self.doc = Document()
        self.a, self.b = star(20, 20), star(60, 20)
        self.doc.add(self.a)
        self.doc.add(self.b)
        self.s = model.CamSetup()
        self.mill = model.CamTool(name='Fraise', kind='fraise', diameter=2.0, step_down=1.0)
        self.cone = model.CamTool(name='Cône', kind='conique', angle=30.0, tip=0.1, diameter=3.0)
        self.s.tools += [self.mill, self.cone]

    def gamme(self, item, depth, **kw) -> list:
        return gamme.build(self.s, [gamme.Step(self.mill.id), gamme.Step(self.cone.id)], depth, items=[item.id], **kw)

    def paths(self, ops) -> list:
        self.s.operations = list(ops)
        S.clear_toolpath_cache()
        return S.compute_all(self.doc, self.s)

    def left(self, tps, depth) -> float:
        """Ce qui reste au fond du logo A après la fraise et le cône (mm²), les parcours posés sur sa vraie forme."""
        reg = S.region_from_lines(S.polylines([S.item_geometry(self.a)], self.s.tolerance), self.s.tolerance)
        floor = reg.buffer(-(depth * math.tan(math.radians(15)) + 0.01))
        return floor.difference(linkprev.cleared(tps[:2], self.s, -depth + 0.002, 0.005)).area

    @staticmethod
    def moves(tp) -> list:
        return [(m.kind, round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in tp.moves]

    def test_another_gamme_with_the_same_cutter_changes_nothing(self):
        first = self.gamme(self.a, 0.5)
        alone = self.paths(first)
        self.assertLess(self.left(alone, 0.5), 0.02, 'référence : le fond est vidé')
        for depth in (0.15, 2.0):                        # moins profonde : matière laissée ; plus : passes à vide
            both = self.paths(first + self.gamme(self.b, depth))
            self.assertLess(self.left(both, 0.5), 0.02, depth)
            self.assertEqual(self.moves(both[1]), self.moves(alone[1]), depth)

    def test_another_operation_with_the_same_cutter_changes_nothing(self):
        first = self.gamme(self.a, 0.5)
        alone = self.paths(first)
        cut = model.Operation(kind='contour', tool_id=self.mill.id, depth=1.5, side='exterieur', items=[self.b.id])
        both = self.paths(first + [cut])                 # après elle : le cône l'a déjà précédée
        self.assertLess(self.left(both, 0.5), 0.02)
        self.assertEqual(self.moves(both[1]), self.moves(alone[1]))

    def test_a_contour_with_the_same_cutter_is_not_its_mill(self):
        """Le détourage des mêmes formes avec la même fraise, entre la poche et le cône : il n'a rien vidé."""
        first = self.gamme(self.a, 0.5)
        alone = self.paths(first)
        for depth in (0.2, 1.5):
            cut = model.Operation(kind='contour', tool_id=self.mill.id, depth=depth, items=[self.a.id])
            both = self.paths([first[0], cut, first[1]])
            self.assertLess(self.left([both[0], both[2]], 0.5), 0.02, depth)
            self.assertEqual(self.moves(both[2]), self.moves(alone[1]), depth)

    def test_grouped_by_tool_each_cone_has_its_own_mill(self):
        """« Regrouper par outil » : la gamme de tout le dessin et celle d'un seul logo, leurs fraises à la suite."""
        every = gamme.build(self.s, [gamme.Step(self.mill.id), gamme.Step(self.cone.id)], 0.5)
        alone = self.paths(every)
        ops = model.group_by_tool(every + self.gamme(self.b, 0.15), None)
        self.assertEqual([o.kind for o in ops], ['poche', 'poche', 'vcarve', 'vcarve'])
        both = self.paths(ops)
        self.assertLess(self.left([both[0], both[2]], 0.5), 0.02)
        self.assertEqual(self.moves(both[2]), self.moves(alone[1]))

    def test_the_row_before_it_still_counts(self):
        """Sa propre fraise, elle, compte toujours : une surépaisseur plus grande, plus de matière à reprendre."""
        ops = self.gamme(self.a, 0.5)
        less = self.paths(ops)[1].lengths()[0]
        ops[0].stock += 0.4
        tps = self.paths(ops)
        self.assertGreater(tps[1].lengths()[0], less * 1.3)
        self.assertLess(self.left(tps, 0.5), 0.02)

    def test_moved_away_from_its_row_it_finds_it_by_its_objects(self):
        a, b = self.gamme(self.a, 0.5), self.gamme(self.b, 0.15)
        alone = self.paths(a)
        apart = self.paths([a[0], b[0], a[1], b[1]])     # les deux fraises, puis les deux cônes
        self.assertAlmostEqual(apart[2].lengths()[0], alone[1].lengths()[0], delta=1.0)
        self.assertLess(self.left([apart[0], apart[2]], 0.5), 0.02)


class Win(unittest.TestCase):
    """Une vraie fenêtre, un document neuf ; `self.said` : les informations montrées."""

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.w.deleteLater)
        self.w.new_document()
        self.doc = self.w.canvas.doc
        self.said = []
        p = mock.patch.object(QMessageBox, 'information',
                              staticmethod(lambda _p, _t, text, *a, **k: self.said.append(text)))
        p.start()
        self.addCleanup(p.stop)

    def layer(self, *items, **flags) -> Layer:
        L = Layer(name='Calque', items=list(items))
        for k, v in flags.items():
            setattr(L, k, v)
        self.doc.layers.append(L)
        return L

    def ready(self):
        self.w.canvas.invalidate()
        self.w._on_doc_changed()
        self.w._undo.clear()
        self.w._redo.clear()

    def text(self, s='Bonjour', y=0.0) -> Text:
        from vectordrive.core import text as TX
        t = Text(text=s, font='Arial', size=5.0, matrix=G.Affine.translation(10, 10 + y))
        t.outline = TX.outline_for(t)
        return t

    def raw(self) -> dict:
        from vectordrive.io import native
        return native.to_dict(self.doc)


class NoSelection(Win):
    """Rien de choisi : la commande prend le dessin, sauf ce qui est verrouillé ou masqué."""

    def around(self, make):
        """Un objet libre, un dans un calque verrouillé, un masqué, un verrouillé lui-même, un masqué lui-même."""
        out = [make(k) for k in range(5)]
        self.layer(out[0])
        self.layer(out[1], locked=True)
        self.layer(out[2], visible=False)
        self.layer(out[3], out[4])
        out[3].locked, out[4].visible = True, False
        self.ready()
        self.w.canvas.select([])
        return out

    def test_case_and_typography(self):
        ts = self.around(lambda k: self.text('bonjour...', 10.0 * k))
        self.assertEqual(self.w.change_text_case('upper'), 1)
        self.assertEqual([t.text for t in ts], ['BONJOUR...'] + ['bonjour...'] * 4)
        self.w.text_typographic()
        self.assertEqual([t.text for t in ts[1:]], ['bonjour...'] * 4)

    def test_font_of_every_text(self):
        ts = self.around(lambda k: self.text('A', 10.0 * k))
        with mock.patch('PySide6.QtWidgets.QDialog.exec', lambda dlg: self.pick(dlg, 'Verdana')):
            self.w.replace_font_dialog()
        self.assertEqual([t.font for t in ts], ['Verdana'] + ['Arial'] * 4)

    @staticmethod
    def pick(dlg, font) -> int:
        from vectordrive.ui.dialogs import FontBox
        dlg.findChild(FontBox).setEditText(font)
        return 1

    def test_an_emptied_font_field_changes_nothing(self):
        ts = self.around(lambda k: self.text('A', 10.0 * k))
        with mock.patch('PySide6.QtWidgets.QDialog.exec', lambda dlg: self.pick(dlg, '')):
            self.w.replace_font_dialog()
        self.assertEqual([t.font for t in ts], ['Arial'] * 5)

    def test_replace_everywhere_spares_the_locked_ones(self):
        ts = self.around(lambda k: self.text('ab', 10.0 * k))
        self.w.replace_in_texts({'scope': 'all', 'text': True, 'find': 'ab', 'repl': 'cd'})
        self.assertEqual([t.text for t in ts], ['cd', 'ab', 'cd', 'ab', 'cd'], '« Tous les plans » : les masqués aussi')

    def test_shapes_to_circles(self):
        k = 4 / 3 * (math.sqrt(2) - 1) * 5

        def disc(n):                                     # un cercle en quatre courbes de Bézier
            c = [((5, 0), (5, k), (k, 5), (0, 5)), ((0, 5), (-k, 5), (-5, k), (-5, 0)),
                 ((-5, 0), (-5, -k), (-k, -5), (0, -5)), ((0, -5), (k, -5), (5, -k), (5, 0))]
            return Shape(path=G.Path([G.Contour([G.Cubic(*[(x + 20 * n, y) for x, y in q]) for q in c], True)]))
        ds = self.around(disc)
        ids, before = [d.id for d in ds], self.raw()
        self.w.A['to_circles'].trigger()
        after = {it['id']: it for L in self.raw()['layers'] for it in L['items']}
        same = [after.get(i) == it for i in ids for L in before['layers'] for it in L['items'] if it['id'] == i]
        self.assertEqual(same, [False, True, True, True, True])

    def test_intersections_spare_the_locked_ones(self):
        a, b, c, d = rect(0, 0), rect(10, 5), rect(100, 0), rect(110, 5)
        self.layer(a, b, locked=True)
        self.layer(c, d)
        self.ready()
        self.w.canvas.select([])
        was = self.raw()['layers'][-2]['items']
        dlg = self.w.intersections(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        self.w.apply_intersections(dlg.report if hasattr(dlg, 'report') else dlg.rep, 'union', 0.0)
        self.assertEqual(self.raw()['layers'][-2]['items'], was)
        self.assertEqual(len(self.raw()['layers'][-1]['items']), 1, 'les deux autres : réunies')

    def test_locked_crossings_are_said_only_when_there_are(self):
        self.layer(rect(0, 0), locked=True)
        self.layer(rect(100, 0), rect(110, 5))
        self.ready()
        for locked, method, said in ((False, 'loops', False), (True, 'loops', False), (True, 'union', True)):
            self.doc.layers[-1].locked = locked
            self.w.canvas.select([])
            dlg = self.w.intersections(exec_dialog=False)
            self.addCleanup(dlg.deleteLater)
            self.w.statusBar().clearMessage()
            self.w.apply_intersections(dlg.report if hasattr(dlg, 'report') else dlg.rep, method, 0.0)
            self.assertEqual('verrouillés' in self.w.statusBar().currentMessage(), said, (locked, method))


class Undo(Win):
    """Ce que Défaire rend, et ce qu'une commande sans effet ne doit pas lui ajouter."""

    def test_the_first_case_goes_with_it(self):
        t = self.text('Bonjour')
        self.layer(t)
        self.ready()
        was = self.raw()['layers']
        self.w.canvas.select([t])
        self.w.change_text_case('upper')
        self.assertEqual(t.extra.get('case_source'), 'Bonjour')
        self.w.undo()
        self.assertEqual(self.raw()['layers'], was)
        self.w.redo()
        t = next(self.doc.iter_leaves())
        self.assertEqual((t.text, t.extra.get('case_source')), ('BONJOUR', 'Bonjour'))
        self.w.canvas.select([t])
        self.w.restore_text_case()
        self.assertEqual(next(self.doc.iter_leaves()).text, 'Bonjour')

    def plate_dialog(self, fill):
        def run(dlg):
            fill(dlg)
            return 1
        with mock.patch('PySide6.QtWidgets.QDialog.exec', run):
            self.w.edit_plate()

    def test_the_zero_of_an_undone_plate(self):
        """Le point zéro est celui des programmes : resté au coin de la plaque défaite, la gravure partait décalée."""
        self.doc.plate = Plate(100.0, 50.0)
        self.layer(rect())
        self.ready()

        def fill(dlg):
            dlg.w.setValue(300.0)
            dlg.zero.setCurrentIndex(dlg.zero.findData('hd'))
        self.plate_dialog(fill)
        self.assertEqual(tuple(self.w.canvas.origin), (300.0, 50.0))
        self.assertEqual(self.w.cam_panel.program_origin(), (300.0, 50.0))
        self.w.undo()
        self.assertEqual((self.doc.plate.width, tuple(self.w.canvas.origin)), (100.0, (0.0, 0.0)))
        self.assertIsNone(self.w.cam_panel.program_origin())
        self.w.redo()
        self.assertEqual((self.doc.plate.width, tuple(self.w.canvas.origin)), (300.0, (300.0, 50.0)))

    def test_a_plate_side_at_zero_does_not_crush_the_drawing(self):
        self.doc.plate = Plate(100.0, 50.0)
        self.layer(rect())
        self.ready()
        was = self.raw()['layers']

        def fill(dlg):
            dlg.w.setValue(0.0)
            dlg.adjust.setChecked(True)
        self.plate_dialog(fill)
        self.assertEqual(self.raw()['layers'], was)

    def test_the_nesting_report_goes_with_it(self):
        from vectordrive.core import nesting as N
        self.doc.plate = Plate(100.0, 50.0)
        items = [rect(5 + 30 * k, 5) for k in range(2)]
        self.layer(*items)
        self.ready()
        self.w.canvas.select(items)
        self.assertTrue(self.w.apply_nesting(items, N.NestSpec(gap=2.0)).placed)
        self.assertIn('imbrication', self.doc.extra)
        self.w.undo()
        self.assertNotIn('imbrication', self.doc.extra)
        self.w.redo()
        self.assertEqual(self.doc.extra['imbrication']['gap'], 2.0)

    def test_a_command_without_effect_keeps_redo(self):
        a, b, t = rect(), rect(50), self.text('A', 30.0)
        self.layer(a, b, t)
        self.doc.plate = Plate(100.0, 50.0)
        self.ready()

        def last():
            return [it for it in self.doc.layers[-1].items]
        todo = {'devant': (lambda: self.w.reorder('front'), 2), 'avancer': (lambda: self.w.reorder('forward'), 2),
                'derrière': (lambda: self.w.reorder('back'), 0), 'reculer': (lambda: self.w.reorder('backward'), 0),
                'points doubles': (self.w.remove_duplicate_points, 0), 'fermer': (self.w.close_contours, 0),
                'police': (lambda: self.w.replace_font([last()[2]], 'Arial'), 2),
                'plaque': (lambda: self.plate_dialog(lambda _dlg: None), 0)}
        for name, (fn, k) in todo.items():
            self.w._undo.clear()
            self.w.canvas.select([last()[1]])
            self.w.A['delete'].trigger()
            self.w.undo()                                # la suppression : à refaire
            self.assertEqual(len(self.w._redo), 1, name)
            self.w.canvas.select([last()[k]])
            fn()
            self.assertEqual((len(self.w._undo), len(self.w._redo)), (0, 1), name)

    def test_the_same_commands_still_work(self):
        a, b = rect(), rect(50)
        self.layer(a, b)
        self.ready()
        for kind, ids in (('front', [b.id, a.id]), ('back', [a.id, b.id]), ('forward', [b.id, a.id]),
                          ('backward', [a.id, b.id])):
            self.w._undo.clear()
            self.w.canvas.select([next(it for it in self.doc.layers[-1].items if it.id == a.id)])
            self.w.reorder(kind)
            self.assertEqual([it.id for it in self.doc.layers[-1].items], ids, kind)
            self.assertEqual(len(self.w._undo), 1, kind)
        self.w.open_contours()
        self.assertFalse(next(self.doc.iter_leaves()).path.contours[0].closed)
        self.w.close_contours()
        self.assertTrue(next(self.doc.iter_leaves()).path.contours[0].closed)


class Volumes(Win):
    def test_a_flat_common_part_keeps_the_volumes(self):
        """Deux extrusions qui se touchent par un côté : leur partie commune, plate, les remplaçait"""
        from vectordrive.core import solids as SO
        if not SO.available():
            self.skipTest('volumes indisponibles')
        made = [SO.make_shape(SO.extrude_between(r.path, 0.0, 10.0, 0.0, 0.0), 0)
                for r in (rect(11.6, 67.9, 61.3, 21.2), rect(11.6, 89.1, 30.0, 5.0), rect(20.0, 70.0, 5.0, 5.0))]
        self.layer(*made)
        self.ready()
        was = self.raw()['layers']
        self.w.canvas.select(made[:2])
        self.assertEqual(self.w.solid_boolean('intersect'), [])
        self.assertEqual(self.raw()['layers'], was, 'les deux restent')
        self.assertEqual(len(self.w._undo), 0)
        self.w.canvas.select([made[0], made[2]])
        got = self.w.solid_boolean('intersect')
        self.assertAlmostEqual(SO.of_item(got[0]).volume(), 250.0, delta=0.01)

    def test_turned_volumes_that_touch_too(self):
        """Tournés, les arrondis laissent un volume commun qui n'est pas nul : 0,02 µm d'épaisseur, rien à voir."""
        from vectordrive.core import solids as SO
        if not SO.available():
            self.skipTest('volumes indisponibles')
        for angle in (7.0, 61.3, 123.0):
            turn = G.Affine.rotation(math.radians(angle))
            made = (rect(11.6, 67.9, 61.3, 21.2), rect(11.6, 89.1, 30.0, 5.0), rect(11.6, 89.099, 30.0, 5.0))
            a, b, c = (SO.extrude_between(r.path.transformed(turn), 0.0, 10.0, 0.0, 0.0) for r in made)
            with self.assertRaises(SO.SolidError, msg=angle):
                SO.boolean('intersect', [a, b])
            self.assertAlmostEqual(SO.boolean('intersect', [a, c]).volume(), 0.3, delta=0.01)     # 1 µm : un volume
            self.assertAlmostEqual(SO.boolean('union', [a, b]).volume(), 14495.6, delta=0.1)


class Multicopy(Win):
    def test_the_first_alone_is_said(self):
        """« Ignorer le premier objet » et un seul objet choisi : une erreur, que rien ne montrait, et un pas vide."""
        from vectordrive.core import multicopy as MC
        self.doc.plate = Plate(100.0, 50.0)
        a = rect()
        self.layer(a)
        self.ready()
        self.w.canvas.select([a])
        was = self.raw()['layers']
        self.assertIsNone(self.w.fill_plate(MC.MultiSpec(ignore_first=True, keep_original=True)))
        self.assertEqual(len(self.said), 1)
        self.assertEqual((self.raw()['layers'], len(self.w._undo)), (was, 0))


class Freeze(Win):
    """Une fenêtre qui ne répond plus : perforer beaucoup de pièces, une texture à case fine."""

    def test_perforating_many_pieces(self):
        import sys

        import numpy as np

        from vectordrive.core import perforate as PF
        cs, plate = [], 0.0
        for i in range(10):
            for j in range(4):
                cs += [G.rect(25 * i, 20 * j, 23, 18), G.circle((25 * i + 9, 20 * j + 9), 4)]
                plate += 23 * 18 - math.pi * 16
        calls = [0]

        def count(_frame, event, _arg):
            calls[0] += event == 'call'
        sys.setprofile(count)
        try:
            centers = PF.holes(G.Path(cs), 2.0, 3.0, square=True)
            area = PF.region_area(G.Path(cs))
        finally:
            sys.setprofile(None)
        self.assertAlmostEqual(area, plate, delta=2e-3 * plate)
        x0, y0 = centers.min(axis=0)                     # la grille au pas de 3, jugée par le calcul sur chaque pièce
        grid = np.array([(x0 + 3 * i, y0 + 3 * k) for i in range(-3, 90) for k in range(-3, 30)])
        cell = grid - np.floor(grid / [25.0, 20.0]) * [25.0, 20.0]
        room = np.minimum.reduce([cell[:, 0] - 3, 20 - cell[:, 0], cell[:, 1] - 3, 15 - cell[:, 1],
                                  np.hypot(*(cell - [9.0, 9.0]).T) - 7])
        room[(grid < 0).any(axis=1) | (grid[:, 0] > 250) | (grid[:, 1] > 80)] = -1
        good = {tuple(q) for q in np.round(grid[room > 0.03], 6)}
        near = {tuple(q) for q in np.round(grid[room > -0.03], 6)}
        got = {tuple(q) for q in np.round(centers, 6)}
        self.assertGreater(len(good), 200)
        self.assertTrue(good <= got <= near, (len(good - got), len(got - near)))
        self.assertLess(calls[0], 40000)                 # (n contours, pas n × n : 80 ici, 111 000 appels avant)

    def test_a_fine_texture_leaves_the_window_alive(self):
        import threading

        from vectordrive.core import patterns as PT
        a = rect(0, 0, 12, 8)
        self.layer(a)
        self.ready()
        self.w.canvas.select([a])
        seen, tile = [], PT.tile

        def spy(*a, **k):
            seen.append(threading.current_thread() is threading.main_thread())
            return tile(*a, **k)
        with mock.patch.object(PT, 'tile', spy):
            new = self.w.texture_create('chevrons', 2.0)
        self.assertEqual((seen, len(new)), ([False], 1))
        self.assertGreater(len(new[0].path.contours), 20)


class Columns(Win):
    """Un texte mis en colonnes, usiné : toutes les colonnes, ou celle qu'on choisit une fois le groupe défait."""

    def setUp(self):
        super().setUp()
        self.t = self.text('AAA\nBBB\nCCC', y=20.0)
        self.layer(self.t)
        cam = self.w.cam_panel
        s = cam.setup()
        self.tool = model.CamTool(name='Pointe', kind='fraise', diameter=0.5, number=71)
        s.tools.append(self.tool)
        cam.save(s)
        self.ready()
        p = mock.patch.object(type(self.w), '_columns_dialog', lambda *a: (3, 4.0))
        p.start()
        self.addCleanup(p.stop)

    def engrave(self, item):
        s = self.w.cam_panel.setup()
        s.operations = [model.Operation(kind='gravure', tool_id=self.tool.id, items=[item.id], depth=0.2)]
        self.w.cam_panel.save(s)

    def columns(self):
        self.w.canvas.select([self.t])
        self.w.text_columns()
        return self.w.canvas.selection[0]

    def span(self) -> tuple:
        """L'étendue en X de ce qui est gravé."""
        S.clear_toolpath_cache()
        xs = [m.x for tp in S.compute_all(self.doc, self.w.cam_panel.setup()) for m in tp.moves if m.kind != 'rapid']
        return min(xs), max(xs)

    def wide(self, g):
        b = [c.outline.bbox() for c in g.children]
        self.assertEqual(len(b), 3)
        x0, x1 = self.span()
        self.assertAlmostEqual(x0, b[0][0], delta=0.2)
        self.assertAlmostEqual(x1, b[-1][2], delta=0.2)

    def test_one_column_alone(self):
        g = self.columns()
        self.assertEqual(len({c.id for c in g.children}), 3)
        first = g.children[0]
        self.w.ungroup()
        self.engrave(next(c for L in self.doc.layers for c in L.items if c.id == first.id))
        box = first.outline.bbox()
        x0, x1 = self.span()
        self.assertGreater(x0, box[0] - 0.2)
        self.assertLess(x1, box[2] + 0.2)                # (elle gravait les trois)

    def test_the_operation_of_the_text_takes_every_column(self):
        self.engrave(self.t)
        g = self.columns()
        self.wide(g)
        self.w.edit_columns(g)
        self.wide(self.w.canvas.selection[0])


class Panel(Win):
    """Dans le panneau : la fraise d'une gamme retouchée, le cône d'après est refait avec elle."""

    def test_the_cone_follows_its_mill(self):
        a = star(20, 20)
        self.layer(a)
        self.ready()
        cam, w = self.w.cam_panel, self.w
        s = cam.setup()
        mill = model.CamTool(name='Fraise', kind='fraise', diameter=2.0, step_down=1.0, number=61)
        cone = model.CamTool(name='Cône', kind='conique', angle=30.0, tip=0.1, diameter=3.0, number=62)
        s.tools += [mill, cone]
        s.operations = gamme.build(s, [gamme.Step(mill.id), gamme.Step(cone.id)], 0.5, items=[a.id])
        cam.save(s)
        w.canvas.select([])
        cam.compute()
        self.assertTrue(cam.inputs_current())
        s = cam.setup()
        s.operations[0].stock += 0.4
        cam.save(s)
        cam.compute_op(cam.setup().operations[0])
        kept = {t.op_id: t.lengths()[0] for t in cam.toolpaths}
        S.clear_toolpath_cache()
        fresh = {t.op_id: t.lengths()[0] for t in S.compute_all(self.doc, cam.setup())}
        for k, v in fresh.items():
            self.assertAlmostEqual(kept[k], v, delta=0.02 * v + 0.05)
        self.assertTrue(cam.inputs_current())


if __name__ == '__main__':
    unittest.main()
