"""Round rverif4 (suite du round 1266, relecture de la demande du 02/12 : « Module de vérification post pro :
surveiller tous les déplacements rapides; ») — pas de vérification imbriquée dans un autre calcul suivi, résultat
périmé non montré, haut du brut unifié (surépaisseur) et fil .nc sans Z écarté, texte seul au centre, dates des
programmes appelés relues par période, vérification en défaut qui bloque comme Annuler, Annuler retenu."""
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rverif4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import rapid_check as RC  # noqa: E402

app = QApplication.instance() or QApplication([])
M = model.Move
BOX = (0.0, 0.0, -5.0, 100.0, 50.0, 0.0)          # la plaque : sa face à Z 0


def tool_op():
    tool = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=1, ref='REF2')
    op = model.Operation(name='Poche', kind='poche', tool_id=tool.id, safe_z=2.0, safe_z_faced=0.2, clear_z=0.5)
    return tool, op


def kinds(issues):
    return [i.kind for i in issues]


def line_of(text, what):
    return text.splitlines().index(what) + 1


#: des rapides à Z 0,2 : au-dessus de la face de la plaque, mais dans une surépaisseur de 0,5
SURFACE_ISO = """%
G21 G90
T1 M6 (Fraise 2)
G0 X5 Y10 Z0.2
G0 X30
G0 X60 Y20
M30
"""

#: électroérosion à fil écrite en .nc : aucun Z (relue à Z 0)
WIRE_NC = """%
(FIL - PIECE 1)
G90 G17
G92 X0 Y0
G00 X5 Y10
G41 D1
G01 X30 Y10 (Z NON ECRIT)
G01 X30 Y30
G00 X60 Y20 ; DEPLACEMENT
M02
"""

#: fraisage à Z négatif : un rapide dans la matière (ligne de « G0 X30 »)
LOW_ISO = """%
G21 G90
T1 M6 (Fraise 2)
G0 X0 Y0 Z-0.3
G1 X10 F100
G0 X30
M30
"""

ENSEMBLE = """module CamGeneratedModule
usermodule UM_bas="{0}"
export program Main
    Absolute
    UM_bas
    Rapid X=50 Y=10
endprogram
"""


class StockTop(unittest.TestCase):
    def setup_(self):
        tool, op = tool_op()
        return model.CamSetup(tools=[tool], operations=[op])

    def test_same_stock_top_before_and_in_the_map(self):
        self.assertEqual(RC._top_of(BOX, 0.5), 0.5)                    # pas la face de la plaque (z1 = 0)
        got = RC.check_program([('surface.nc', SURFACE_ISO)], self.setup_(), box=BOX, top=0.5)
        self.assertIn(('matiere', line_of(SURFACE_ISO, 'G0 X30')), [(i.kind, i.line) for i in got])
        self.assertEqual(RC.check_program([('surface.nc', SURFACE_ISO)], self.setup_(), box=BOX, top=0.0), [])

    def test_wire_nc_without_z_always_skipped(self):
        self.assertFalse(RC.has_z(WIRE_NC))
        self.assertTrue(RC.has_z(SURFACE_ISO))
        self.assertFalse(RC.has_z('TOOL CALL 1 Z S3000\nL X+10 Y+5 R0 FMAX\n'))         # Heidenhain : l'axe seul
        self.assertTrue(RC.has_z('TOOL CALL 1 Z S3000\nL Z+2 R0 FMAX\n'))
        for box in (BOX, None):
            got = RC.check_program([('fil.nc', WIRE_NC)], self.setup_(), box=box, top=0.5)
            self.assertEqual(kinds(got), ['sans_z'])
        got = RC.check_output([], self.setup_(), None, [('fil.nc', WIRE_NC)], box=BOX, top=0.5)
        self.assertEqual(kinds(got), ['sans_z'])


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

    def close(self):
        timer = getattr(self.w.program_panel, 'rapid_timer', None)
        if timer is not None:
            timer.stop()
        self.w.program_panel.timer.stop()
        self.w.modified = False
        for d in list(self.w.docs):
            d.modified = False
        self.w.close()
        app.processEvents()

    def program(self, files):
        prog = self.w.program_panel
        prog._loading = True
        prog.file.clear()
        for n, _t in files:
            prog.file.addItem(n)
        prog._loading = False
        prog.files = list(files)
        return prog

    def preview(self, files):
        p = mock.patch.object(self.cp, 'program_preview', return_value={'files': files, 'warnings': []})
        p.start()
        self.addCleanup(p.stop)
        return p

    def test_no_nested_check_during_another_computation(self):
        from vectordrive.ui import progress
        files = [('bas.nc', LOW_ISO)]
        prog = self.program(files)
        self.preview(files)
        with mock.patch.object(self.cp, 'rapid_issues', wraps=self.cp.rapid_issues) as calls, \
                mock.patch.object(prog, 'isVisible', return_value=True):
            prog._rapid_auto()
            self.assertTrue(prog.rapid_timer.isActive())
            prog.rapid_timer.setInterval(5)
            prog.rapid_timer.start()
            progress.run(self.w, 'Calcul des parcours', time.sleep, 0.25)   # sa boucle laisse passer le minuteur
            self.assertEqual(calls.call_count, 0)                           # pas de vérification imbriquée
            self.assertTrue(prog.rapid_timer.isActive())                    # réarmé : après ce calcul
            self.assertFalse(progress.busy())
            prog.rapid_timer.stop()
            prog._rapid_due()
            self.assertEqual(calls.call_count, 1)
            self.assertEqual(kinds(prog.rapid_issues), ['matiere'])

    def test_stale_result_not_shown(self):
        files = [('bas.nc', LOW_ISO)]
        other = [('bas.nc', LOW_ISO.replace('G0 X30', 'G0 X40'))]
        prog = self.program(files)

        def rewritten(_tps, _files):                                    # réécrit pendant le calcul
            prog.files = list(other)
            return [RC.Issue('matiere', name='bas.nc', line=6, x=30, y=0, z=-0.3, under=0.0, gap=-0.3)]

        with mock.patch.object(self.cp, 'rapid_issues', side_effect=rewritten):
            got = prog.check_rapids(show=True)
        self.assertEqual(got, [])
        self.assertEqual(prog.rapid_issues, [])
        self.assertFalse(prog.rapids_done)
        self.assertTrue(prog.rapid_timer.isActive())                       # le nouveau texte, vérifié plus tard
        tops = [prog.outline.topLevelItem(k).text(0) for k in range(prog.outline.topLevelItemCount())]
        self.assertFalse([t for t in tops if t.startswith('⚠')])
        prog.rapid_timer.stop()
        prog._rapid_busy = True                                            # la mise à jour en direct attend
        try:
            with mock.patch.object(prog, 'refresh') as refresh:
                prog._live_refresh()
            self.assertEqual(refresh.call_count, 0)
            self.assertTrue(prog.timer.isActive())
        finally:
            prog._rapid_busy = False
            prog.timer.stop()

    def test_stock_top_from_the_program_window(self):
        s = self.cp.setup()
        s.stock2d = {'kind': 'plaque', 'top': 0.5}
        self.cp.save(s)
        prog = self.program([('surface.nc', SURFACE_ISO)])
        got = prog.check_rapids(force=True)                                # tps=() : le programme seul
        self.assertIn(('matiere', line_of(SURFACE_ISO, 'G0 X30')), [(i.kind, i.line) for i in got])
        prog = self.program([('fil.nc', WIRE_NC)])
        self.assertEqual(kinds(prog.check_rapids(force=True)), ['sans_z'])

    def test_text_shown_only_in_the_centre(self):
        prog = self.program([('bas.nc', LOW_ISO)])
        with mock.patch.object(self.cp, 'rapid_issues', wraps=self.cp.rapid_issues) as calls, \
                mock.patch.object(prog, 'isVisible', return_value=False), \
                mock.patch.object(prog.viewer, 'isVisible', return_value=True):
            prog._rapid_due()
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(kinds(prog.rapid_issues), ['matiere'])

    def test_called_dates_read_once_per_period(self):
        from vectordrive.ui import program_window as PW
        d = tempfile.mkdtemp()
        mod = os.path.join(d, 'bas.simpl')
        with open(mod, 'w', encoding='utf-8') as f:
            f.write('module CamGeneratedModule\nexport program Main\n    Absolute\nendprogram\n')
        prog = self.program([('ensemble.simpl', ENSEMBLE.format(mod))])
        with mock.patch.object(RC, 'called_programs', wraps=RC.called_programs) as reads:
            k1 = prog._rapid_key()
            self.assertEqual(prog._rapid_key(), k1)
            self.assertEqual(reads.call_count, 1)                         # dans la période : pas relues
            with mock.patch.object(PW, 'RAPID_DATES_S', 0.0):
                prog._rapid_key()
            self.assertEqual(reads.call_count, 2)
            prog._rapid_key(fresh=True)
            self.assertEqual(reads.call_count, 3)
            with mock.patch.object(PW, 'RAPID_AUTO_LINES', 3), mock.patch.object(PW, 'RAPID_DATES_S', 0.0):
                self.assertIsNotNone(prog._rapid_key())
            self.assertEqual(reads.call_count, 3)                         # long programme : rien de relu

    def test_check_error_blocks_like_cancel(self):
        tps = [model.Toolpath(self.op.id, self.tool.id, [M('rapid', 0, 0, 5.0), M('rapid', 30, 0, 5.0)])]
        self.assertEqual(len(RC.locking([RC.Issue('erreur', detail='x')], 'matiere')), 1)
        self.assertEqual(RC.locking([RC.Issue('erreur', detail='x')], 'non'), [])
        with mock.patch.object(RC, 'check_output', side_effect=RuntimeError('panne')):
            self.assertTrue(self.cp.preflight(tps, exec_dialog=False))           # « non » : avertir seulement
            self.w.settings.setValue('fao/rapides_bloquer', 'matiere')
            self.assertFalse(self.cp.preflight(tps, exec_dialog=False))
            self.assertIn('impossible', self.cp.last_preflight.report.locked[0])
            self.w.settings.setValue('fao/verifier', False)
            self.assertFalse(self.cp.preflight(tps, exec_dialog=False))
            self.assertIn('impossible', self.cp.last_guard.text())

    def test_refresh_never_checks_and_cancel_is_kept(self):
        files = [('bas.nc', LOW_ISO)]
        prog = self.program(files)
        p = self.preview(files)
        cancelled = [RC.Issue('annule', detail='Vérification des rapides annulée : les rapides ne sont pas vérifiés.')]
        with mock.patch.object(self.cp, 'rapid_issues', return_value=cancelled) as calls, \
                mock.patch.object(prog, 'isVisible', return_value=True):
            prog.refresh()                                                  # le vrai rafraîchissement
            self.assertEqual(calls.call_count, 0)
            self.assertTrue(prog.rapid_timer.isActive())
            prog.rapid_timer.stop()
            prog._rapid_due()
            self.assertEqual(calls.call_count, 1)
            self.assertEqual(kinds(prog.rapid_issues), ['annule'])
            prog.refresh()                                                  # même texte : Annuler retenu
            self.assertEqual(calls.call_count, 1)
            self.assertFalse(prog.rapid_timer.isActive())
            self.assertEqual(kinds(prog.rapid_issues), ['annule'])
            prog._rapid_due()
            self.assertEqual(calls.call_count, 1)
            p.stop()
            self.preview([('bas.nc', LOW_ISO + '\n')])                     # texte changé : vérifié de nouveau
            prog.refresh()
            self.assertEqual(calls.call_count, 1)
            self.assertTrue(prog.rapid_timer.isActive())
            self.assertEqual(prog.rapid_issues, [])
            prog.rapid_timer.stop()
            prog.check_rapids(force=True)                                   # « Rapides » : refait, même retenu
            self.assertEqual(calls.call_count, 2)


if __name__ == '__main__':
    unittest.main()
