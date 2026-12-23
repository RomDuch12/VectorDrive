"""Round « dreste » (23/12) : parcours projetés sur une pièce modelée contrôlés comme les autres (garde des rapides,
sessions rouvertes) ; bibliothèques d'outils et réglages exportés écrits d'un coup ; mémoire de Défaire ; tubes,
balayages, Décomposer et longues listes de textes dans un fil, avec Annuler."""
import math
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model, post, rapid_check as RC, strategies as S, wrap as WR  # noqa: E402
from vectordrive.core import geom, solids as SO  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape, Text  # noqa: E402
from vectordrive.io.stl_write import write_stl  # noqa: E402

app = QApplication.instance() or QApplication([])
FOLDER = pathlib.Path(tempfile.mkdtemp())
GUIDE = [[8, 20], [58, 20]]


def slope(x, _y=0.0):
    """La pièce des essais : 60 × 50 mm, en pente (0,6 mm par mm)."""
    return -0.6 * x


def part():
    path = FOLDER / 'pente.stl'
    if not path.exists():
        p = [(0, 0, 40.0), (60, 0, 4.0), (60, 50, 4.0), (0, 50, 40.0)]
        write_stl(path, np.array([[p[0], p[1], p[2]], [p[0], p[2], p[3]]]))
    return str(path)


def job(**extra):
    doc = Document()
    doc.plate = Plate(x=0, y=0, width=60, height=50, thickness=40)
    doc.add(Shape(path=geom.Path([geom.rect(20, 8, 14, 12, 0.2)])))
    tool = model.CamTool(name='F3', diameter=3, number=3, step_down=0.5, spindle=9000, feed=600, plunge=150)
    how = dict(kind='contour', depth=1.0, clear_z=0.2, wrap='locale', wrap_model=part(), wrap_guide=GUIDE)
    op = model.Operation(name='op', tool_id=tool.id, **{**how, **extra})
    s = model.CamSetup(tools=[tool], operations=[op])
    return doc, s, S.compute_all(doc, s)[0]


def low(op, m):
    return m.kind == 'rapid' and m.z < op.safe_z - 1e-6


class Projected(unittest.TestCase):

    def test_height_of_the_part(self):
        _doc, s, _tp = job(z_start=2.0)
        z_at = WR.surface_of(s.operations[0], (5.0, 0.0))
        self.assertLessEqual(z_at(20, 10), slope(25) + 2.0 + 1e-6)          # jamais plus de matière qu'il n'y en a
        self.assertAlmostEqual(z_at(20, 10), slope(25) + 2.0, delta=0.12)
        self.assertEqual(z_at(80, 10), -math.inf)
        s.operations[0].wrap_model = str(FOLDER / 'absent.stl')
        self.assertIsNone(WR.surface_of(s.operations[0]))

    def test_fresh_path_passes_every_check(self):
        for extra in ({}, dict(z_start=2.0), dict(kind='poche')):
            with self.subTest(**extra):
                doc, s, tp = job(**extra)
                self.assertTrue(tp.moves, tp.warnings)
                self.assertEqual([i.text() for i in RC.check_toolpaths([tp], s, doc)], [])
                self.assertEqual(S.old_paths(s, [tp]), set())

    def test_low_rapid_is_seen(self):
        doc, s, tp = job()
        op = s.operations[0]
        self.assertTrue(any(low(op, m) for m in tp.moves))
        for m in tp.moves:                               # comme avant : l'approche comptée sous l'axe de l'outil
            if low(op, m):
                m.z = slope(m.x) + op.clear_z
        self.assertTrue(S.mend_kept(s, [tp]))
        self.assertIn(S.OLD_PATH, tp.warnings)
        for m in tp.moves:
            if low(op, m):
                m.z -= 1.5
        self.assertTrue(any(i.level == RC.BLOQUANT for i in RC.check_toolpaths([tp], s, doc)))

    def test_edge_of_the_tool_beyond_the_path(self):
        """Le bord de l'outil dépasse le parcours : la pièce est connue là aussi."""
        tris = np.array([[(0, 0, 40.0), (60, 0, 4.0), (60, 50, 4.0)], [(0, 0, 40.0), (60, 50, 4.0), (0, 50, 40.0)]])
        near, wide = WR.SurfaceMap(tris, (20, 10, 30, 20), 0.05), WR.SurfaceMap(tris, (20, 10, 30, 20), 0.05, 1.5)
        self.assertTrue(math.isnan(near.z(18.6, 15)))
        self.assertAlmostEqual(wide.z(18.6, 15), slope(18.6), places=4)
        self.assertAlmostEqual(wide.z(23.3, 15), near.z(23.3, 15), places=9)      # la coupe : au même endroit

    def test_posts_receive_the_height(self):
        got = {}

        def write(toolpaths, setup, *, title='', machine=None, stem='', box_mm=None, surfaces=None):
            got.update(surfaces or {})
            return post.PostResult('G0 Z5\n')
        with mock.patch.dict(plugins.REGISTRY.posts, {'essai_dreste': ('Essai', write)}):
            doc, s, tp = job()
            s.post = 'essai_dreste'
            res = post.run('essai_dreste', [tp], s)
        self.assertAlmostEqual(got[s.operations[0].id](25, 12), slope(25), delta=0.12)
        self.assertFalse([w for w in res.warnings if 'profondeur' in w])


class WholeFiles(unittest.TestCase):

    def test_a_full_disk_keeps_the_old_file(self):
        from vectordrive.cam import templates, toollib, ttpl, typeedit
        from vectordrive.io import batch, step_solids
        tool = model.CamTool(name='Fraise é', diameter=3, number=3)
        tp = model.Toolpath('a', tool.id, 'x')
        tp.moves = [model.Move('rapid', 0, 0, 5), model.Move('feed', 1, 2, -1)]
        row = {**{k: 'é;"x"' for k in batch.CHECK_FIELDS}, 'lu': True}
        writers = {'o.dbt': lambda p: toollib.write_dbt([tool], p), 'o.csv': lambda p: toollib.export_file([tool], p),
                   'o.neodrive.json': lambda p: toollib.export_file([tool], p), 'm.ttpl': lambda p: ttpl.write({}, p),
                   'p.ptf': lambda p: typeedit.write(tp, p), 'r.csv': lambda p: batch.write_csv([row], p),
                   'e.step': lambda p: step_solids.write(p, []), 's.stl': lambda p: write_stl(p, np.zeros((1, 3, 3)))}

        def folders(p):
            with mock.patch.object(templates, '_empty_file', lambda: p):
                templates._save_empty(['é/b', 'a'])
        writers['dossiers.json'] = folders
        for name, write in writers.items():
            with self.subTest(name):
                path = pathlib.Path(tempfile.mkdtemp()) / name
                path.write_bytes(b'avant')
                with mock.patch('os.fsync', side_effect=OSError(28, 'plus de place')), self.assertRaises(OSError):
                    write(path)
                self.assertEqual(path.read_bytes(), b'avant')
                self.assertEqual([p.name for p in path.parent.iterdir()], [name])
                write(path)
                self.assertNotEqual(path.read_bytes(), b'avant')

    def test_same_bytes_as_write_text(self):
        from vectordrive.io.registry import write_whole_text
        a, b, text = FOLDER / 'a.txt', FOLDER / 'b.txt', 'é\nœ\n\n'
        for enc in ('utf-8', 'utf-8-sig'):
            a.write_text(text, encoding=enc)
            write_whole_text(b, text, enc)
            self.assertEqual(a.read_bytes(), b.read_bytes())


def shot(doc):
    return [[repr(p.contours), p.bbox()] for p in (it.path for it in doc.iter_leaves())]


class Window(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.w.deleteLater)

    def show(self, doc):
        self.w.canvas.set_document(doc)
        self.w.canvas.select([it for L in doc.layers for it in L.items])

    def cancelled(self, fn):
        from vectordrive.ui import progress
        steps = len(self.w._undo)
        with mock.patch.object(progress, 'AUTO_CANCEL_AFTER_MS', 0):
            fn()
        self.assertEqual(len(self.w._undo), steps)

    def test_undo_keeps_no_copy_of_moved_outlines(self):
        doc = Document()
        for k in range(40):
            doc.add(Shape(path=geom.Path([geom.rect(k * 5, 0, 3, 3, 0.5)])))
        self.show(doc)
        seen = [shot(self.w.canvas.doc)]
        for k in range(8):
            self.w.canvas.transform_selection(geom.Affine.translation(1.5, 0.25) if k % 2 else geom.Affine.rotation(0.3))
            seen.append(shot(self.w.canvas.doc))
        kept = [it.path for L in self.w._undo[2][0] for it in L.items]
        self.assertTrue(all('contours' not in p.__dict__ for p in kept))
        for want in seen[-2::-1]:
            self.w.undo()
            self.assertEqual(shot(self.w.canvas.doc), want)
        for want in seen[1:]:
            self.w.redo()
            self.assertEqual(shot(self.w.canvas.doc), want)

    def test_explode_can_be_cancelled(self):
        pts = [(math.cos(a / 15000 * math.pi) * (40 + a % 2), math.sin(a / 15000 * math.pi) * 40) for a in range(30000)]
        doc = Document()
        for _k in range(1):
            doc.add(Shape(path=geom.Path([geom.polyline(pts)])))
        self.show(doc)
        self.cancelled(self.w.explode_items)
        self.assertEqual(len(list(self.w.canvas.doc.iter_leaves())), 1)
        self.w.explode_items()
        self.assertEqual(len(list(self.w.canvas.doc.iter_leaves())), 29999)

    def test_many_texts_can_be_cancelled(self):
        from vectordrive.core.text import ensure_outlines
        doc = Document()
        for k in range(220):
            doc.add(Text(text=f'ab {k} ' * 30, matrix=geom.Affine.translation(0, k * 10)))
        ensure_outlines(doc)
        self.show(doc)
        self.cancelled(lambda: self.w.change_text_case('upper'))
        texts = list(self.w.canvas.doc.iter_leaves())
        self.assertEqual((texts[0].text[:4], 'case_source' in texts[0].extra), ('ab 0', False))
        self.w.change_text_case('upper')
        self.assertEqual([t.text[:4] for t in texts][:2], ['AB 0', 'AB 1'])
        self.assertEqual(texts, list(self.w.canvas.doc.iter_leaves()))      # les mêmes objets

    def test_tangents_stop_at_three_circles(self):
        from vectordrive.core import shapes
        doc = Document()
        for k in range(30):
            doc.add(Shape(path=geom.Path([geom.circle((k * 9, 0), 3)])))
        self.show(doc)
        fit, n = shapes.fit_circle, []
        with mock.patch.object(shapes, 'fit_circle', lambda *a: n.append(1) or fit(*a)), \
                mock.patch('PySide6.QtWidgets.QMessageBox.information'):
            self.w.tangents()
        self.assertLessEqual(len(n), 3)


class Solids(unittest.TestCase):

    def jobs(self):
        c = geom.polyline([(0, 0), (30, 0), (30, 20)])
        return [('tube', c, (4.0, 1.0, 0.0), 'Tube', 1),
                ('balayage', c, (geom.Path([geom.rect(0, 0, 3, 5)]), 0.0, 20.0, 0.7), 'Barre', 2)]

    def test_shapes_as_before(self):
        jobs = self.jobs()
        a, b = SO.pipe(jobs[0][1], *jobs[0][2]), SO.sweep(jobs[1][1], *jobs[1][2])
        got = SO.swept_shapes(jobs)
        self.assertEqual([repr(s.path) for s in got], [repr(SO.make_shape(a, 1).path), repr(SO.make_shape(b, 2).path)])
        self.assertEqual([s.tool for s in got], [1, 2])

    def test_heavy_ones_in_their_own_process(self):
        here = [repr(s.path) for s in SO.swept_shapes(self.jobs())]
        with mock.patch.object(SO, 'HEAVY_SWEEP', 0):
            self.assertEqual([repr(s.path) for s in SO.swept_shapes(self.jobs())], here)


class Reading(unittest.TestCase):

    def test_outlines_ready_before_the_first_display(self):
        from vectordrive.io.registry import warm
        doc = Document()
        doc.add(Text(text='Abc'))
        warm(doc)
        self.assertIsNotNone(next(iter(doc.iter_leaves())).outline)


if __name__ == '__main__':
    unittest.main()
