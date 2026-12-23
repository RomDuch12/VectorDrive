"""Round « rgeom2 » (23/12) : défaire ou refaire un pas d'opération relit le réglage FAO une seule fois ; ce qui est rendu
aux lecteurs est à eux (rien ne fuit dans le dessin ni dans l'historique) ; mêmes parcours, mêmes listes, mêmes pas."""
import copy
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.ui import eye  # noqa: E402
from vectordrive.ui.cam_panel import CamPanel  # noqa: E402

app = QApplication.instance() or QApplication([])


def spoil(o, seen=None):
    """Change tout ce qui se change sur place dans `o` : listes et dictionnaires, à toute profondeur."""
    if isinstance(o, dict):
        for v in list(o.values()):
            spoil(v)
        o['abîmé'] = 1
    elif isinstance(o, list):
        for v in list(o):
            spoil(v)
        o.append('abîmé')
    elif hasattr(o, '__dict__'):
        for k, v in list(vars(o).items()):
            spoil(v)
            if isinstance(v, (str, float)):
                setattr(o, k, None)


def raw_setup():
    t = model.CamTool(name='F2', diameter=2.0, number=1)
    ops = [model.Operation(kind=k, tool_id=t.id, items=['a', 'b'], params={'x': [1, {'y': 2}]}, name=k)
           for k in ('gravure', 'poche', 'contour', 'percage')]
    s = model.CamSetup(tools=[t], operations=ops, post_options={'gcode': {'a': [1, 2]}}, stock3d={'marges': [1, 2]})
    return s.to_dict()


class Reading(unittest.TestCase):
    def test_same_as_from_dict(self):
        old = raw_setup()                                # un dessin d'avant : règles et réglages absents
        old['operations'][1] = {'kind': 'poche', 'id': 'p', 'ramp': True, 'trace_mode': 'aller_retour', 'inconnu': 3}
        old['operations'][2] = {'kind': 'fer_dorer', 'id': 'f', 'items': ('a',)}
        old['tools'][0] = {'id': 't', 'kind': 'Boule', 'pulse': '60', 'extra': 5}
        for raw in (raw_setup(), old, {'operations': []}, {'post': 'gcode'}):
            keep = copy.deepcopy(raw)
            r = model.Reading(raw)
            want = model.CamSetup.from_dict(raw)
            for _ in range(2):
                got = r.setup()
                self.assertEqual(got, want)
                self.assertEqual([list(vars(o).items()) for o in got.operations + got.tools],
                                 [list(vars(o).items()) for o in want.operations + want.tools])
                self.assertEqual([type(o) for o in got.operations], [type(o) for o in want.operations])
            self.assertEqual(raw, keep)

    def test_nothing_leaks(self):
        raw = raw_setup()
        keep, want = copy.deepcopy(raw), model.CamSetup.from_dict(copy.deepcopy(raw))
        r = model.Reading(raw)
        for _ in range(3):
            got = r.setup()
            self.assertEqual(got, want)
            spoil(got)
            self.assertNotEqual(got, want)
            self.assertEqual(raw, keep)

    def test_copy_of_a_written_setting(self):
        v = {'a': [1, 2.5, None, True, {'b': ('c', [1])}], 'd': {1, 2}, 'e': raw_setup()}
        got = model.copy_raw(v)
        self.assertEqual(got, copy.deepcopy(v))
        spoil(got)
        self.assertEqual(v, {'a': [1, 2.5, None, True, {'b': ('c', [1])}], 'd': {1, 2}, 'e': v['e']})
        self.assertNotIn('abîmé', v['e'])
        self.assertEqual(v['a'][4]['b'][1], [1])

    def test_common_order(self):
        def slow(a, b):
            n, m = len(a), len(b)
            L = [[0] * (m + 1) for _ in range(n + 1)]
            for i in range(n - 1, -1, -1):
                for j in range(m - 1, -1, -1):
                    L[i][j] = L[i + 1][j + 1] + 1 if a[i] == b[j] else max(L[i + 1][j], L[i][j + 1])
            out, i, j = set(), 0, 0
            while i < n and j < m:
                if a[i] == b[j]:
                    out.add(a[i])
                    i, j = i + 1, j + 1
                elif L[i + 1][j] >= L[i][j + 1]:
                    i += 1
                else:
                    j += 1
            return out
        r = random.Random(3)
        for _ in range(400):
            a = r.sample(range(9), r.randint(0, 9))
            b = a[:r.randint(0, len(a))] + r.sample(range(9), r.randint(0, 9))
            self.assertEqual(CamPanel._lcs(a, b), slow(a, b), (a, b))

    def test_icons(self):
        for _ in range(2):
            for on in (True, False, None):
                self.assertEqual(eye.power_icon(on).pixmap(18).toImage(), eye.power_pixmap(on).toImage())
            for on, color in ((True, ''), (True, '#ff0000'), (False, '#ff0000')):
                self.assertEqual(eye.eye_icon(on, color).pixmap(18).toImage(), eye.eye_pixmap(on, color).toImage())
        with mock.patch.object(eye, 'power_pixmap', side_effect=AssertionError('repeinte')):
            eye.power_icon(True)


class Undo(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self.close)
        self.cp = w.cam_panel
        self.shapes = [Shape(path=G.Path([G.rect(40.0 * k, 0, 30, 20)])) for k in range(3)]
        w.canvas.doc.active_layer.items.extend(self.shapes)
        s = self.cp.setup()
        s.tools = [model.CamTool(name='F2', diameter=2.0, number=1), model.CamTool(name='F4', diameter=4.0, number=2)]
        model.store(w.canvas.doc, s)
        self.cp.refresh()
        for k, key in enumerate(('gravure', 'trace', 'decoupe')):
            w.canvas.select([self.shapes[k]])
            self.cp.new_operation(key, exec_dialog=False)
        w.canvas.select([])

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def shown(self):
        """Ce que l'on voit et ce qui est gardé : réglage, parcours, listes, bulles, historique."""
        cp, w = self.cp, self.w
        t = cp.ops
        cells = [[(c.text(), c.toolTip(), c.checkState()) if (c := t.item(i, j)) else None
                  for j in range(t.columnCount())] for i in range(t.rowCount())]
        paths = [(cp.paths.item(i).text(), cp.paths.item(i).toolTip(), cp.paths.item(i).checkState())
                 for i in range(cp.paths.count())]
        return (copy.deepcopy(w.canvas.doc.extra.get('fao')), [(tp.op_id, tp.name, list(tp.moves)) for tp in cp.toolpaths],
                cells, paths, w.undo_labels(), w.redo_labels(), cp.outdated())

    def history(self):
        return [copy.deepcopy(s[7].get('fao')) if len(s) > 7 else None for s in self.w._undo + self.w._redo]

    def steps(self):
        """Des pas mêlés : profondeur, nom, ordre, marche/arrêt, dessin."""
        w, cp = self.w, self.cp
        for k in range(8):
            if k == 3:
                w.canvas.select([self.shapes[2]])
                w.canvas.transform_selection(G.Affine.translation(1.0, 0.0))
                w.canvas.select([])
                continue
            cp._select_row(cp.ops, k % 3)
            if k % 2:
                cp.rename_op(f'nom {k}')
            else:
                s = cp.setup()
                if k == 4:
                    s.operations.reverse()
                s.operations[0].depth = 0.5 + k / 10
                exec(compile('cp.save(s)', 'commande', 'exec'), {'cp': cp, 's': s})
            app.processEvents()

    def test_read_once(self):
        self.steps()
        w = self.w
        with mock.patch.object(model.CamSetup, 'from_dict', wraps=model.CamSetup.from_dict) as whole, \
                mock.patch.object(model.Operation, 'from_dict', wraps=model.Operation.from_dict) as each:
            w.undo()
        self.assertGreater(whole.call_count, 3)          # (les lecteurs sont toujours là)
        self.assertLessEqual(each.call_count, 2 * 3)     # le réglage d'avant, celui remis : 3 opérations chacun
        self.assertIsNone(self.cp._reading)

    def test_same_as_reading_each_time(self):
        self.steps()
        walk = [self.w.undo] * 7 + [self.w.redo] * 7 + [self.w.undo] * 3 + [self.w.redo] * 3
        seen = []
        guard = mock.patch.object(type(self.w.fao_guard), 'update_paths', lambda *_a, **_k: None)   # (sa minuterie)
        guard.start()
        self.addCleanup(guard.stop)
        for f in walk * 2:                               # le même départ pour les deux marches
            f()
            app.processEvents()
        for once in (False, True):
            with mock.patch.object(CamPanel, 'read_once', CamPanel.read_once if once else lambda *_a: None), \
                    mock.patch.object(strategies, 'compute', side_effect=AssertionError('recalcul')):
                out = []
                for f in walk:
                    f()
                    app.processEvents()
                    out.append((self.shown(), self.history()))
                seen.append(out)
        for k, (a, b) in enumerate(zip(*seen)):
            self.assertEqual(a, b, k)

    def test_a_reader_cannot_spoil(self):
        """Un lecteur qui abîme sa copie pendant Défaire : ni le dessin, ni l'historique, ni les autres n'en voient rien."""
        self.steps()
        w, cp = self.w, self.cp
        real = CamPanel.setup

        def reader(panel):
            if panel._reading is not None:
                spoil(real(panel))
            return real(panel)
        self.w.undo()
        self.w.redo()
        for f in (w.undo, w.redo):
            f()
            app.processEvents()
        want = self.shown(), self.history()
        with mock.patch.object(CamPanel, 'setup', reader):
            for f in (w.undo, w.redo):
                f()
                app.processEvents()
        self.assertEqual((self.shown(), self.history()), want)
        self.assertEqual(cp.setup(), model.setup_of(w.canvas.doc))

    def test_saved_meanwhile_and_error(self):
        w, cp = self.w, self.cp
        cp.read_once(True)
        s = cp.setup()
        s.operations[0].name = 'autre'
        model.store(w.canvas.doc, s)
        self.assertEqual(cp.setup().operations[0].name, 'autre')      # enregistré entre-temps : relu
        cp.read_once(False)
        self.steps()
        with mock.patch.object(CamPanel, 'refresh', side_effect=RuntimeError('panne')):
            with self.assertRaises(RuntimeError):
                w.undo()
        self.assertIsNone(cp._reading)
        cp.refresh()


if __name__ == '__main__':
    unittest.main()
