"""Round rverif3 (suite du round 1262, relecture de la demande du 02/12 : « Module de vérification post pro :
surveiller tous les déplacements rapides; ») — suite plate sous le brut vérifiée ; lecteur de plugin appelé
directement ; sortie de coupe vers une paroi intacte ; Annuler avec « bloquer » ; fenêtre Programme sans calcul dans
`refresh`, `force`, dates des programmes appelés ; sortie tournée ; avancement."""
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rverif3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import rapid_check as RC  # noqa: E402

app = QApplication.instance() or QApplication([])
M = model.Move


def tool_op():
    tool = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=1, ref='REF2')
    op = model.Operation(name='Poche', kind='poche', tool_id=tool.id, safe_z=2.0, safe_z_faced=0.2, clear_z=0.5)
    return tool, op


def pocket_moves():
    """Une poche vidée à -1 (X 4 à 36, Y 9 à 15 avec la fraise de 2 mm), l'outil remonté à 2."""
    out = [M('rapid', 5, 10, 2.0), M('rapid', 5, 10, 0.5), M('plunge', 5, 10, -1.0)]
    for k, y in enumerate((10, 11, 12, 13, 14)):
        a, b = (5, 35) if k % 2 == 0 else (35, 5)
        out += [M('feed', a, y, -1.0), M('feed', b, y, -1.0)]
    out.append(M('rapid', 35, 14, 2.0))
    return out


def kinds(issues):
    return [i.kind for i in issues]


def line_of(text, what):
    return text.splitlines().index(what) + 1


FLAT_ISO = """%
G21 G90
T1 M6 (Fraise 2)
G0 X0 Y0 Z-0.3
G1 X10 F100
G0 X30
M30
"""

ENSEMBLE = """module CamGeneratedModule
usermodule UM_bas="bas.simpl"
export program Main
    Absolute
    UM_bas
    Rapid X=50 Y=10
endprogram
"""

BAS = """module CamGeneratedModule
export program Main
    Absolute
    Tool name="Fraise 2"
    PrePositioning X=10 Y=10 Z=5
    Rapid Z=0.5
    Line Z=-0.5
    Line X=20
endprogram
"""

FIRST_LINE = """module CamGeneratedModule
export program Main
    Absolute
    Tool name="Fraise 2"
    Line X=0 Y=0 Z=-0.3
    Rapid X=30
endprogram
"""


class FlatBelowTheStock(unittest.TestCase):
    """Une suite plate n'est sautée que si son Z n'est pas sous le haut du brut."""

    def setup_(self):
        tool, op = tool_op()
        return model.CamSetup(tools=[tool], operations=[op])

    def test_2d_milling_at_negative_z(self):
        got = RC.check_program([('plat.nc', FLAT_ISO)], self.setup_())
        self.assertEqual([(i.kind, i.line) for i in got], [('matiere', line_of(FLAT_ISO, 'G0 X30'))])
        tool, op = tool_op()
        tp = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, -0.3), M('feed', 10, 0, -0.3), M('rapid', 30, 0, -0.3)])
        self.assertEqual(kinds(RC.check_toolpaths([tp], self.setup_(), None)), ['matiere'])
        high = [M('rapid', 0, 0, 0.0), M('feed', 10, 0, 0.0), M('rapid', 30, 0, 0.0)]       # au haut du brut : sauté
        self.assertEqual(RC.check_toolpaths([model.Toolpath(op.id, tool.id, high)], self.setup_(), None), [])

    def test_simpl_run_after_a_module_left_low(self):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / 'ensemble.simpl').write_text(ENSEMBLE, encoding='utf-8')
        (d / 'bas.simpl').write_text(BAS, encoding='utf-8')
        got = RC.check_file(d / 'ensemble.simpl', self.setup_(), heights=RC.Heights(raw=2.0, cut=0.2), rules=[])
        mine = [i for i in got if i.name == 'ensemble.simpl']
        self.assertEqual([(i.kind, i.line) for i in mine], [('matiere', line_of(ENSEMBLE, '    Rapid X=50 Y=10'))])

    def test_first_line_after_a_tool_change(self):
        rd = RC._SimplReader(self.setup_(), RC.Heights(), rules=[])
        rd.read(FIRST_LINE, 'premier.simpl')
        self.assertEqual([s[0] for r in rd.runs for s in r.steps], ['feed', 'rapid'])
        got = RC.check_program([('premier.simpl', FIRST_LINE)], self.setup_())
        self.assertEqual([(i.kind, i.line) for i in got], [('matiere', line_of(FIRST_LINE, '    Rapid X=30'))])


class Reader(unittest.TestCase):
    def test_plugin_reader_called_directly(self):
        from vectordrive.cam import ncread
        from vectordrive.plugins import REGISTRY
        calls = []

        def read(text, name):
            calls.append((text, name))
            tp = model.Toolpath('', '', [M('rapid', 0, 0, 2), M('plunge', 0, 0, -1), M('feed', 10, 0, -1),
                                         M('rapid', 30, 0, -0.5)], name=name)
            tp.lines = [1, 2, 3, 4]
            return tp

        tool, op = tool_op()
        s = model.CamSetup(tools=[tool], operations=[op])
        readers = [('essai', ['.ess'], read, None)] + list(REGISTRY.nc_readers)
        with mock.patch.object(REGISTRY, 'nc_readers', readers), \
                mock.patch.object(ncread, 'libraries', side_effect=AssertionError('bibliothèques chargées')), \
                mock.patch.object(ncread, 'load_aliases', side_effect=AssertionError('alias chargés')), \
                mock.patch.object(ncread, 'read', side_effect=AssertionError('ncread.read appelé')):
            got = RC.check_program([('piece.ess', 'texte du plugin')], s)
        self.assertEqual(calls, [('texte du plugin', 'piece.ess')])
        self.assertEqual([(i.kind, i.line) for i in got], [('matiere', 4)])


class Engine(unittest.TestCase):
    def setup_(self):
        tool, op = tool_op()
        return tool, op, model.CamSetup(tools=[tool], operations=[op])

    def test_cut_exit_into_an_intact_wall(self):
        tool, op, s = self.setup_()
        moves = pocket_moves()[:-1] + [M('rapid', 45, 14, 0.5)]          # monte en entrant dans la paroi
        self.assertEqual(kinds(RC.check_toolpaths([model.Toolpath(op.id, tool.id, moves)], s, None)), ['matiere'])
        moves = pocket_moves()[:-1] + [M('rapid', 30, 12, 2.0)]          # s'éloigne dans la poche : rien
        self.assertEqual(RC.check_toolpaths([model.Toolpath(op.id, tool.id, moves)], s, None), [])
        # départ dans la matière (bord de la carte), écart négatif qui croît : jugé dès un rayon d'outil parcouru
        P = [(0.0, 0, -0.5), (0.5, 0, -0.4), (1.0, 0, -0.3), (1.5, 0, -0.2)]
        self.assertEqual(RC._leaving([-0.5, -0.4, -0.3, -0.2], P, 1.0), 2)
        P = [(0.0, 0, -1.0), (0.5, 0, -0.5), (1.0, 0, 0.0), (1.5, 0, 0.5)]
        self.assertEqual(RC._leaving([0.0, 0.5, 1.0, 1.5], P, 1.0), 4)    # hors de la matière : il s'éloigne
        rising = FIRST_LINE.replace('    Rapid X=30\n', '    Line X=10\n    Rapid X=20 Z=0.2\n')
        got = RC.check_program([('sortie.simpl', rising)], self.setup_()[2])
        self.assertEqual([(i.kind, i.line) for i in got], [('matiere', line_of(rising, '    Rapid X=20 Z=0.2'))])

    def test_progress_says_moves_done(self):
        from vectordrive.core import progress as P
        tool, op, s = self.setup_()
        moves = [M('rapid', 0, 0, 5.0)]
        for k in range(300):
            moves += [M('feed', k * 0.1, 0, -0.1), M('rapid', k * 0.1, 0, 5.0)]
        seen = []
        with mock.patch.object(P, 'step', side_effect=lambda i, n, text='': seen.append((i, n))):
            RC.check_toolpaths([model.Toolpath(op.id, tool.id, moves)], s, None)
        self.assertEqual(seen[0], (RC.PROGRESS_EVERY - 1, len(moves)))   # affiché : i + 1 = mouvements faits

    def test_rotated_output_keeps_the_stock_top(self):
        tool, op, s = self.setup_()
        tp = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, 5.0), M('rapid', 0, 0, 2.5), M('rapid', 30, 0, 2.5)])
        self.assertEqual(RC.check_toolpaths([tp], s, None), [])                     # brut à 0 : assez haut
        self.assertEqual(kinds(RC.check_toolpaths([tp], s, None, top=1.0)), ['bas_brut'])
        self.assertEqual(kinds(RC.check_output([tp], s, None, top=1.0)), ['bas_brut'])


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        self.addCleanup(self.close)
        self.cp = cp = w.cam_panel
        doc = cp.doc
        doc.plate.x, doc.plate.y, doc.plate.width, doc.plate.height = 0.0, 0.0, 100.0, 50.0
        s = cp.setup()
        self.tool, self.op = tool_op()
        s.tools = [self.tool]
        s.operations = [self.op]
        cp.save(s)
        for k in ('fao/rapides_bloquer', 'fao/verifier'):
            self.addCleanup(w.settings.remove, k)
        p = mock.patch.object(cp, 'rapid_box', return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def close(self):
        timer = getattr(self.w.program_panel, 'rapid_timer', None)
        if timer is not None:
            timer.stop()
        self.w.modified = False
        for d in list(self.w.docs):
            d.modified = False
        self.w.close()
        app.processEvents()

    def tps(self):
        return [model.Toolpath(self.op.id, self.tool.id, pocket_moves() + [M('rapid', 20, 12, -0.3),
                                                                           M('rapid', 50, 12, -0.3)], name='Poche')]

    def test_cancel_with_blocking_setting_abandons_output(self):
        from vectordrive.core.progress import Cancelled
        cp = self.cp
        from vectordrive.ui import progress as UP
        real = UP.run

        def rapids_cancelled(parent, title, fn, *a, **k):                          # celle des rapides seulement
            if fn is RC.check_output:
                raise Cancelled()
            return real(parent, title, fn, *a, **k)
        with mock.patch('vectordrive.ui.progress.run', side_effect=rapids_cancelled):
            self.assertTrue(cp.preflight(self.tps(), exec_dialog=False))            # « non » : avertir seulement
            self.assertEqual(kinds(cp.last_preflight.report.rapids), ['annule'])
            self.w.settings.setValue('fao/rapides_bloquer', 'matiere')
            self.assertFalse(cp.preflight(self.tps(), exec_dialog=False))           # rien d'écrit sans contrôle
            self.assertIn('annulée', cp.last_preflight.report.locked[0])
            self.w.settings.setValue('fao/verifier', False)
            self.assertFalse(cp.preflight(self.tps(), exec_dialog=False))
            self.assertIn('annulée', cp.last_guard.text())

    def test_rotated_output_uses_the_stock_top(self):
        s = self.cp.setup()
        s.output_orient = 'r180'
        self.cp.save(s)
        tp = model.Toolpath(self.op.id, self.tool.id, [M('rapid', 0, 0, 5.0), M('rapid', 0, 0, 2.5),
                                                       M('rapid', 30, 0, 2.5)])
        with mock.patch.object(RC, 'material_of', return_value=(None, 1.0)):
            self.assertEqual(kinds(self.cp.rapid_issues([tp])), ['bas_brut'])

    def program(self, files):
        prog = self.w.program_panel
        prog._loading = True
        prog.file.clear()
        for n, _t in files:
            prog.file.addItem(n)
        prog._loading = False
        prog.files = list(files)
        return prog

    def test_program_window_no_check_inside_refresh(self):
        files = [('plat.nc', FLAT_ISO)]
        prog = self.program(files)
        preview = mock.patch.object(self.cp, 'program_preview', return_value={'files': files, 'warnings': []})
        preview.start()                                                 # un rafraîchissement garde ce programme
        self.addCleanup(preview.stop)
        with mock.patch.object(self.cp, 'rapid_issues', wraps=self.cp.rapid_issues) as calls, \
                mock.patch.object(prog, 'isVisible', return_value=True):
            prog._rapid_auto()                                                      # ce que fait `refresh`
            self.assertEqual(calls.call_count, 0)
            self.assertFalse(prog.rapids_done)
            self.assertTrue(prog.rapid_timer.isActive())                           # plus tard, texte stable
            prog.rapid_timer.stop()
            prog._rapid_due()
            self.assertEqual(calls.call_count, 1)
            self.assertEqual(kinds(prog.rapid_issues), ['matiere'])
            prog._rapid_auto()                                                      # même texte : le résultat gardé
            self.assertEqual(calls.call_count, 1)
            self.assertTrue(prog.rapids_done)
            self.assertFalse(prog.rapid_timer.isActive())
            prog.check_rapids(force=True)                                           # « Rapides » : refait
            self.assertEqual(calls.call_count, 2)

    def test_key_follows_called_programs(self):
        d = pathlib.Path(tempfile.mkdtemp())
        mod = d / 'bas.simpl'
        mod.write_text(BAS, encoding='utf-8')
        text = ENSEMBLE.replace('"bas.simpl"', '"' + str(mod) + '"')               # chemin complet
        prog = self.program([('ensemble.simpl', text)])
        k1 = prog._rapid_key()
        self.assertEqual(prog._rapid_key(), k1)
        t = time.time() + 60
        os.utime(mod, (t, t))
        self.assertNotEqual(prog._rapid_key(fresh=True), k1)                      # dans la période : `fresh`


if __name__ == '__main__':
    unittest.main()
