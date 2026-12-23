"""Round dgel (22/12) : les commandes qui laissaient la fenêtre sans réponse sur un gros dessin ou des centaines
d'opérations — même résultat qu'avant, en une fois ou dans le fil de calcul."""
import math
import os
import random
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dgel.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core import progress as P  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])


def square(x, y, w=4.0, tool=1):
    return Shape(path=geom.Path([geom.rect(x, y, w, 3.0)]), tool=tool)


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close)

    def close(self):
        self.w.modified = False
        self.w.session_dir = None
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def put(self, items, layers=1):
        d = Document()
        while len(d.layers) < layers:
            d.layers.append(Layer(name=f'C{len(d.layers)}'))
        for k, it in enumerate(items):
            d.add(it, d.layers[k % layers])
        self.w.canvas.set_document(d)
        self.items = [it for L in d.layers for it in L.items]
        return d


class Align(Window):
    def test_all_at_once(self):
        rnd = random.Random(4)
        self.put([square(rnd.uniform(0, 90), k * 5.0, rnd.uniform(1, 9)) for k in range(120)], 2)
        w, c = self.w, self.w.canvas
        c.select(list(self.items))
        boxes = {it.id: it.bbox() for it in self.items}
        ref = self.items[0]
        n = []
        c.documentChanged.connect(lambda: n.append(1))
        w.align('left')
        self.assertEqual(len(n), 1, 'le dessin entier reparcouru à chaque objet')
        for it in (x for L in c.doc.layers for x in L.items):
            b, now = boxes[it.id], it.bbox()
            self.assertAlmostEqual(now[0], ref.bbox()[0], places=9)
            self.assertAlmostEqual(now[2] - now[0], b[2] - b[0], places=9)
            self.assertAlmostEqual(now[1], b[1], places=9)
        self.assertEqual([x.id for x in c.selection], [x.id for x in self.items[1:]])       # ordre gardé
        w.user_undo()
        self.assertEqual({it.id: it.bbox() for L in c.doc.layers for it in L.items}, boxes)

    def test_groups_too(self):
        self.put([square(0, 0), Group(children=[square(30, 10), square(40, 10)]), square(17, 20)])
        self.w.canvas.select(list(self.items))
        self.w.align('right')
        self.assertEqual({round(it.bbox()[2], 9) for it in self.w.canvas.doc.layers[0].items}, {4.0})

    def test_cancelled_nothing_moves(self):
        from vectordrive.ui import progress as UP
        self.put([square(k * 7.0, k * 5.0) for k in range(9)])
        w, c = self.w, self.w.canvas
        c.TRANSFORM_THREAD_SEGMENTS = 3
        c.select(list(self.items))
        boxes = {it.id: it.bbox() for it in self.items}
        with mock.patch.object(UP, 'run', side_effect=P.Cancelled()):
            w.align('left')
        self.assertEqual({it.id: it.bbox() for L in c.doc.layers for it in L.items}, boxes)
        self.assertEqual([x.id for x in c.selection], [x.id for x in self.items])
        w.align('left')                                  # dans le fil de calcul : le même résultat
        self.assertEqual({round(it.bbox()[0], 9) for L in c.doc.layers for it in L.items}, {0.0})


class Eyes(Window):
    def test_settings_read_once(self):
        d = self.put([square(k * 6.0, 0) for k in range(40)])
        cp = self.w.cam_panel
        s = cp.setup()
        s.operations = [M.Operation(name=f'O{k}', kind='gravure', items=[it.id]) for k, it in enumerate(self.items)]
        cp.save(s)
        cp.display([M.Toolpath(o.id, o.tool_id, [M.Move('rapid', 0, 0, 5), M.Move('feed', 0, 0, -1)], name=o.name)
                    for o in s.operations])
        cp.ops.selectAll()
        reads, real = [], M.setup_of
        with mock.patch.object(M, 'setup_of', side_effect=lambda doc: (reads.append(1), real(doc))[1]):
            cp.eye_chosen(False)
        self.assertLess(len(reads), 20, 'le réglage FAO relu pour chaque ligne')
        self.assertEqual({getattr(tp, 'shown', True) for tp in cp.toolpaths}, {False})
        cp.eye_chosen(True)
        self.assertEqual({getattr(tp, 'shown', True) for tp in cp.toolpaths}, {True})
        self.assertIs(self.w.canvas.doc, d)


class LowLinks(unittest.TestCase):
    def job(self, far: bool):
        """Vingt poches, puis une gravure de deux traits : au fond de la première poche, ou à l'écart de toutes."""
        d, s = Document(), M.CamSetup()
        s.tools = [M.CamTool(name='F1', diameter=1.0, number=1, cut_length=6)]
        t = s.tools[0].id
        s.operations = []
        for k in range(20):
            it = Shape(path=geom.Path([geom.rect(k * 40.0, 0, 30, 20)]))
            d.add(it)
            s.operations.append(M.Operation(name=f'P{k}', kind='poche', tool_id=t, items=[it.id], depth=1.0))
        y = 100.0 if far else 5.0
        g = Shape(path=geom.Path([geom.polyline([(5, y), (12, y)]), geom.polyline([(5, y + 8), (12, y + 8)])]))
        d.add(g)
        s.operations.append(M.Operation(name='G', kind='gravure', tool_id=t, items=[g.id], depth=1.2))
        S.faced_clear()
        made = dict(S.FACED_MADE)
        tps = S.compute_all(d, s)
        return tps[-1], {k: S.FACED_MADE[k] - made[k] for k in made}

    def test_far_nothing_built(self):
        tp, made = self.job(True)
        self.assertIsNone(tp.unfaced)
        self.assertLessEqual(made['union'] + made['inner'], 0, 'l’union des 20 poches faite pour rien')

    def test_over_a_pocket_still_low(self):
        tp, made = self.job(False)
        self.assertIsNotNone(tp.unfaced)                 # la liaison entre les deux traits passe bas
        self.assertEqual(made['union'], 0)               # une seule poche sous le parcours : rien à réunir

    def test_same_as_all_zones(self):
        """Contre la référence (toutes les zones de la prise) sur des poches qui se chevauchent."""
        rnd = random.Random(11)
        low = 0
        for _ in range(6):
            d, s = Document(), M.CamSetup()
            s.tools = [M.CamTool(name=f'F{k}', diameter=x, number=k + 1, cut_length=6)
                       for k, x in enumerate((1.0, 3.0))]
            s.operations = []
            for k in range(9):
                its = [Shape(path=geom.Path([geom.rect(rnd.randint(0, 30), rnd.randint(0, 30), rnd.choice((8, 14)),
                                                       rnd.choice((6, 12)))])) for _i in range(3)]
                for it in its:
                    d.add(it)
                s.operations.append(M.Operation(name=f'o{k}', kind=rnd.choice(('poche', 'gravure')), depth=0.5,
                                                tool_id=rnd.choice(s.tools).id, items=[it.id for it in its]))
            got = S.compute_all(d, s)
            now = [[(m.kind, m.x, m.y, m.z) for m in tp.moves] for tp in got]
            with mock.patch.object(S, '_zones_under', side_effect=lambda zones, *_a: zones):
                S.apply_faced_all(s, got)
            self.assertEqual(now, [[(m.kind, m.x, m.y, m.z) for m in tp.moves] for tp in got])
            low += sum(tp.unfaced is not None for tp in got)
        self.assertGreater(low, 2)


class Worker(Window):
    """Les calculs longs hors du fil de l'interface, et annulables."""
    def threads_of(self, owner, name, call):
        seen, real = [], getattr(owner, name)

        def spy(*a, **k):
            seen.append(threading.current_thread() is threading.main_thread())
            return real(*a, **k)
        with mock.patch.object(owner, name, spy):
            call()
        self.assertTrue(seen, name)
        self.assertFalse(any(seen), f'{name} : dans le fil de l’interface')

    def test_strokes(self):
        from vectordrive.core import strokehull, varstroke
        w = self.w
        for owner, name, call in (
                (varstroke, 'nib_stroke', lambda: w.nib_stroke({'width': 2.0, 'angle': 30.0, 'ratio': 0.1})),
                (varstroke, 'var_stroke', lambda: w.var_stroke({'profile': 'lineaire', 'w_start': 0.5, 'w_end': 1.0,
                                                                'waves': 2})),
                (strokehull, 'stroke', lambda: w.stroke_dialog({
                    'radius': 0.5, 'corner': 'arrondi', 'end': 'arrondi', 'keep': False, 'envelope': 'aucune',
                    'margin': 1.0}))):
            self.put([square(0, 0), square(20, 0)])
            w.canvas.select(list(self.items))
            self.threads_of(owner, name, call)
            self.assertEqual(len(w.canvas.doc.layers[0].items), 2)

    def test_effects(self):
        from vectordrive.core import envelope, pathbend, shadow
        w = self.w
        curve = Shape(path=geom.Path([geom.polyline([(0, 0), (30, 5), (60, 0)])]))
        self.put([square(0, 0), curve])
        w.canvas.select(list(self.items))
        self.threads_of(pathbend, 'build', lambda: w.bend_along_path(pathbend.BendSpec()))
        self.put([square(0, 0)])
        w.canvas.select(list(self.items))
        w._envelope_dialog = w._shadow_dialog = lambda spec: spec
        self.threads_of(envelope, 'build', w.new_envelope)
        self.put([square(0, 0)])
        w.canvas.select(list(self.items))
        self.threads_of(shadow, 'build', w.new_shadow)

    def test_shapes_op_and_perforate(self):
        from vectordrive.core import perforate, shapes
        w = self.w
        self.put([Shape(path=geom.Path([geom.polygon((0, 0), 10, 720)])), square(40, 0)])
        self.threads_of(shapes, 'to_circles', w.convert_to_circles)
        self.assertEqual(w.canvas.doc.layers[0].items[0].path.segment_count(), 4)
        self.put([square(0, 0, 60)])
        self.items[0].path = geom.Path([geom.rect(0, 0, 60, 40)])
        w.canvas.select(list(self.items))
        self.threads_of(perforate, 'perforate', lambda: w.perforate_dialog({
            'diameter': 3.0, 'pitch': 5.0, 'margin': 0.0, 'pattern': 'quinconce', 'align': 'centre'}))

    def test_copy(self):
        from vectordrive.io import te_clip
        w = self.w
        self.put([square(k * 6.0, 0) for k in range(8)])
        w.canvas.select(list(self.items))
        w.CLIP_THREAD_SEGMENTS = 10
        self.threads_of(te_clip, 'build', w.copy)
        md = QApplication.clipboard().mimeData()
        self.assertTrue(md.hasFormat(te_clip.MIME) and md.hasFormat('image/svg+xml'))
        self.assertEqual(len(te_clip.read(bytes(md.data(te_clip.MIME)))[0]), 8)

    def test_dims(self):
        from vectordrive.core import dims
        w = self.w
        for call in (lambda: w.frame_dims({'circles': True, 'each': True}),
                     lambda: w.quick_dims({'mode': 'chaine', 'gap': 8.0})):
            self.put([Shape(path=geom.Path([geom.circle((k * 12.0, 0), 4)])) for k in range(5)])
            w.canvas.select(list(self.items))
            self.threads_of(dims, 'build', call)
            self.assertGreater(len(w.canvas.doc.layers[0].items), 6)

    def test_nest_and_texture(self):
        from vectordrive.core import combine, texture
        w = self.w
        self.put([square(0, 0, 20), Shape(path=geom.Path([geom.circle((5, 1.5), 1)])), square(30, 0)])
        w.canvas.select(list(self.items))
        self.threads_of(combine, 'nested', w.combine_nested_items)
        self.assertEqual([len(x.path.contours) for x in w.canvas.doc.layers[0].items], [2, 1])
        self.threads_of(texture, 'texture', w.texture_shapes)

    def test_layers_of(self):
        d = self.put([square(k * 6.0, 0) for k in range(9)], 3)
        away = square(0, 50)
        got = d.layers_of(self.items + [away])
        self.assertTrue(all(a is d.layer_of(it) for a, it in zip(got, self.items)))
        self.assertIsNone(got[-1])

    def test_cancelled(self):
        from vectordrive.ui import progress as UP
        w = self.w
        self.put([square(0, 0), square(20, 0)])
        w.canvas.select(list(self.items))
        before = list(w.canvas.doc.layers[0].items)
        with mock.patch.object(UP, 'run', side_effect=P.Cancelled()):
            w.nib_stroke({'width': 2.0, 'angle': 30.0, 'ratio': 0.1})
            w.convert_to_circles()
            w.CLIP_THREAD_SEGMENTS = 1
            w.copy()
        self.assertTrue(all(a is b for a, b in zip(before, w.canvas.doc.layers[0].items)))
        self.assertEqual(len(w._clipboard), 2)           # la copie reste bonne ici
        w.paste()
        self.assertEqual(len(w.canvas.doc.layers[0].items), 4)

    def test_match_properties(self):
        from vectordrive.ui.options import value
        w = self.w
        d = self.put([square(k * 6.0, 0, tool=1 + k % 3) for k in range(31)], 3)
        first = d.layers[1].items[0]
        rest = [it for it in self.items if it is not first]
        was = w.settings.value('proprietes/calque')
        self.addCleanup(lambda: w.settings.remove('proprietes/calque') if was is None
                        else w.settings.setValue('proprietes/calque', was))
        w.settings.setValue('proprietes/calque', True)
        self.assertTrue(value(w.settings, 'proprietes/calque'))
        order = [it.id for it in d.layers[1].items] + [it.id for it in rest if it not in d.layers[1].items]
        w.canvas.select([first] + rest)
        calls, real = [], type(w)._layer_of
        with mock.patch.object(type(w), '_layer_of', lambda s, it: (calls.append(1), real(s, it))[1]):
            w.match_properties()
        self.assertLess(len(calls), 5, 'le dessin parcouru pour chaque objet')
        self.assertEqual([len(L.items) for L in d.layers], [0, 31, 0])
        self.assertEqual([it.id for it in d.layers[1].items], order)
        self.assertEqual({it.tool for it in d.layers[1].items}, {first.tool})


class Core(unittest.TestCase):
    def test_sketch_points(self):
        from vectordrive.core import sketch as SK
        rnd = random.Random(2)
        pts = [(rnd.randint(0, 40) + rnd.choice((0, 6e-5, -6e-5, 2e-4)), rnd.randint(0, 40) + rnd.choice((0, 6e-5)))
               for _ in range(900)]
        sk, _n = SK.from_path(geom.Path([geom.polyline(pts)]))
        ref = []                                         # l'ancienne règle : le premier point déjà posé assez près
        for q in [p for a, b in zip(pts, pts[1:]) if math.dist(a, b) > 1e-4 for p in (a, b)]:
            if not any(abs(r[0] - q[0]) < 1e-4 and abs(r[1] - q[1]) < 1e-4 for r in ref):
                ref.append(q)
        self.assertEqual(len(sk.points), len(ref))
        circle = geom.polygon((0, 0), 500, 12000)
        t = time.process_time()
        SK.from_path(geom.Path([circle]))
        self.assertLess(time.process_time() - t, 2.0, 'chaque point comparé à tous les autres')

    def test_nest_areas_once(self):
        cs = [geom.circle((k * 6.0, 0), 2) for k in range(30)]
        n, real = [], geom.Contour.signed_area
        with mock.patch.object(geom.Contour, 'signed_area', lambda c: (n.append(1), real(c))[1]):
            from vectordrive.core import combine
            self.assertEqual(len(combine.nest(cs)), 30)
        self.assertEqual(len(n), 30)

    def test_cancel_is_heard(self):
        """Annuler arrête vraiment le calcul (et n'est pas pris pour un calcul exact raté)."""
        from vectordrive.core import envelope, parallel, pathbend, shadow, varstroke
        path = geom.Path([geom.polygon((0, 0), 20, 300)])
        shape, guide = Shape(path=path), Shape(path=geom.Path([geom.polyline([(0, 0), (90, 9), (200, 0)])]))
        for name, fn in (('contour du trait', lambda: parallel.stroke_checked(path, 1.0)),
                         ('plume', lambda: varstroke.nib_stroke(path, 1.0)),
                         ('largeur variable', lambda: varstroke.var_stroke(path, varstroke.VarStrokeSpec())),
                         ('ombrage', lambda: shadow.build([shape], shadow.ShadowSpec())),
                         ('enveloppe', lambda: envelope.build([shape], envelope.EnvelopeSpec())),
                         ('courber', lambda: pathbend.build([shape], guide, pathbend.BendSpec()))):
            task = P.Task(name)
            task.cancel()
            token = P.attach(task)
            try:
                with self.assertRaises(P.Cancelled, msg=name):
                    fn()
            finally:
                P.detach(token)


if __name__ == '__main__':
    unittest.main()
