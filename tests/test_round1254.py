"""Round rverif (demande du 02/12) : « Module de vérification post pro : surveiller tous les déplacements rapides; »
— chaque rapide comparé à la matière (brut, zones déjà usinées, profil de l'outil), dans les parcours et dans le
programme écrit relu (ISO, SimPL avec ses programmes appelés et ses ShiftWcsInc) ; avant l'écriture et dans la
fenêtre Programme."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rverif.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox  # noqa: E402

from vectordrive.cam import model  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : aucun contrôle des déplacements rapides'


def RC():
    from vectordrive.cam import rapid_check
    return rapid_check


def tool_op():
    tool = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=1, ref='REF2')
    op = model.Operation(name='Poche', kind='poche', tool_id=tool.id, safe_z=2.0, safe_z_faced=0.2, clear_z=0.5)
    return tool, op


def pocket_moves(dx=0.0, dy=0.0):
    """Une poche vidée à -1 (X 4 à 36, Y 9 à 15 avec la fraise de 2 mm), l'outil remonté à 2."""
    M = model.Move
    out = [M('rapid', 5 + dx, 10 + dy, 2.0), M('rapid', 5 + dx, 10 + dy, 0.5), M('plunge', 5 + dx, 10 + dy, -1.0)]
    for k, y in enumerate((10, 11, 12, 13, 14)):
        a, b = (5, 35) if k % 2 == 0 else (35, 5)
        out += [M('feed', a + dx, y + dy, -1.0), M('feed', b + dx, y + dy, -1.0)]
    out.append(M('rapid', 35 + dx, 14 + dy, 2.0))                         # remontée verticale : sûre
    return out


def kinds(issues):
    return [i.kind for i in issues]


class Moves(unittest.TestCase):
    """Entrée 1 : les mouvements de VectorDrive (`tp.moves`) avec le Z de sécurité de leur opération."""

    def check(self, extra):
        tool, op = tool_op()
        s = model.CamSetup(tools=[tool], operations=[op])
        tp = model.Toolpath(op.id, tool.id, pocket_moves() + extra, name='Poche')
        return RC().check_toolpaths([tp], s, None)

    def test_correct_rapids_over_the_pocket(self):
        M = model.Move
        got = self.check([M('rapid', 20, 12, 2.0), M('rapid', 20, 12, -0.5), M('rapid', 10, 12, -0.5),
                          M('rapid', 30, 12, -0.5), M('rapid', 30, 12, 0.3), M('rapid', 10, 12, 0.3),
                          M('rapid', 10, 12, 2.0), M('rapid', 80, 40, 2.0)])
        self.assertEqual(got, [], BEFORE)                 # dans la poche vidée, au-dessus de l'usiné : correct

    def test_rapid_into_the_material(self):
        M = model.Move
        got = self.check([M('rapid', 20, 12, -0.3), M('rapid', 50, 12, -0.3)])
        self.assertEqual(kinds(got), ['matiere'])
        i = got[0]
        self.assertEqual(i.level, RC().BLOQUANT)
        self.assertEqual((i.index, i.tool, i.name), (len(pocket_moves()) + 2, 'Fraise 2', 'Poche'))
        self.assertAlmostEqual(i.under, 0.0)
        self.assertAlmostEqual(i.gap, -0.3, places=2)
        self.assertGreater(i.x, 35.0)                     # le premier point dans la matière : le bord de la poche
        self.assertIn('Rapide dans la matière', i.text())
        self.assertIn('outil « Fraise 2 »', i.text())

    def test_rapid_too_low_over_the_raw_stock(self):
        M = model.Move
        got = self.check([M('rapid', 30, 12, 0.5), M('rapid', 60, 12, 0.5)])
        self.assertEqual(kinds(got), ['bas_brut'])
        self.assertEqual(got[0].level, RC().ATTENTION)
        self.assertAlmostEqual(got[0].gap, 0.5, places=3)
        self.assertAlmostEqual(got[0].need, 2.0)
        self.assertIn('Z de sécurité 2,000 mm', got[0].text())

    def test_low_rapid_over_machined_zone_and_floor_setting(self):
        M = model.Move
        moves = [M('rapid', 10, 12, 2.0), M('rapid', 10, 12, -0.9),         # descente : 0,1 au-dessus du fond
                 M('rapid', 30, 12, -0.9)]                                  # 0,1 au-dessus du fond : sous 0,2
        got = self.check(moves)
        self.assertEqual(kinds(got), ['bas_usine'])
        tool, op = tool_op()
        s = model.CamSetup(tools=[tool], operations=[op])
        tp = model.Toolpath(op.id, tool.id, pocket_moves() + [M('rapid', 10, 12, 2.0), M('rapid', 10, 12, -0.5),
                                                              M('rapid', 30, 12, -0.5)])
        self.assertEqual(RC().check_toolpaths([tp], s, None), [])
        h = RC().Heights(raw=2.0, cut=0.2, floor=0.8)                    # seuil F10 : 0,8 partout
        self.assertEqual(kinds(RC().check_toolpaths([tp], s, None, heights=h)), ['bas_usine'])

    def test_oblique_descent_and_vertical_retract(self):
        M = model.Move
        got = self.check([M('rapid', 50, 30, 2.0), M('rapid', 60, 30, -0.4),       # oblique qui plonge
                          M('rapid', 60, 30, 2.0),                                  # remontée : sûre
                          M('rapid', 70, 30, 2.0), M('rapid', 70, 30, 0.01),        # descente contre la matière
                          M('rapid', 70, 30, 2.0), M('rapid', 80, 30, 0.6), M('plunge', 80, 30, -0.5)])
        self.assertEqual(kinds(got), ['oblique', 'descente', 'bas_brut'])
        self.assertIn('à 0,010 mm d’elle', got[1].text())

    def test_cone_profile_counts(self):
        M = model.Move
        cone = model.CamTool(name='Cône', kind='conique', diameter=6.0, tip=0.2, angle=30.0)
        op = model.Operation(kind='gravure', tool_id=cone.id, safe_z=2.0, safe_z_faced=0.2)
        s = model.CamSetup(tools=[cone], operations=[op])
        # la pointe passe 0,3 au-dessus du fond d'une rainure, à 0,2 de son bord : le flanc du cône touche le bord
        flat = model.CamTool(name='Fraise 10', kind='fraise', diameter=10.0)
        thin = model.CamTool(name='Fraise 0,2', kind='fraise', diameter=0.2)
        s.tools += [flat, thin]
        step = model.Toolpath(op.id, flat.id, [M('rapid', 0, 0, 2), M('plunge', 0, 0, -1), M('feed', 20, 0, -1),
                                               M('rapid', 20, 0, 2)])
        moves = [M('rapid', 10, 0, 2), M('rapid', 10, 0, -0.7), M('rapid', 10, 4.8, -0.7)]
        got = RC().check_toolpaths([step, model.Toolpath(op.id, cone.id, moves)], s, None)
        self.assertEqual(kinds(got), ['matiere'])
        self.assertEqual(got[0].tool, 'Cône')
        self.assertEqual(RC().check_toolpaths([step, model.Toolpath(op.id, thin.id, moves)], s, None), [])

    def test_plate_limits_the_material(self):
        from vectordrive.core.document import Document, Plate
        M = model.Move
        doc = Document()
        doc.plate = Plate(width=40.0, height=20.0)
        tool, op = tool_op()
        s = model.CamSetup(tools=[tool], operations=[op])
        tp = model.Toolpath(op.id, tool.id, [M('rapid', 60, 10, 2), M('rapid', 60, 10, 0.1), M('rapid', 90, 10, 0.1)])
        self.assertEqual(RC().check_toolpaths([tp], s, doc), [])           # hors de la plaque : rien dessous
        tp.moves[0] = M('rapid', 10, 10, 2)
        tp.moves[1] = M('rapid', 10, 10, 0.1)
        self.assertEqual(kinds(RC().check_toolpaths([tp], s, doc)), ['bas_brut'])


class Heights(unittest.TestCase):
    def settings(self):
        from PySide6.QtCore import QSettings
        st = QSettings(os.path.join(tempfile.mkdtemp(), 'h.ini'), QSettings.Format.IniFormat)
        return st

    def test_safe_heights_read_in_one_place(self):
        tool, op = tool_op()
        st = self.settings()
        h = RC().safe_heights(op, st)
        self.assertEqual((h.raw, h.cut, h.approach, h.floor), (2.0, 0.2, 0.5, 0.0))
        op.safe_z_faced = 0.0                                              # 0 : sans, le dégagement partout
        self.assertEqual(RC().safe_heights(op, st).cut, 2.0)
        st.setValue('fao/z_degagement', 3.0)
        st.setValue('fao/z_surface', 0.4)
        st.setValue('fao/rapides_seuil', 1.0)
        h = RC().safe_heights(None, st)
        self.assertEqual((h.raw, h.cut, h.floor), (3.0, 0.4, 1.0))
        o2 = model.Operation(safe_z=1.5, safe_z_faced=0.3, clear_z=0.4)
        h = RC().safe_heights(None, st, ops=[op, o2])
        self.assertEqual((h.raw, h.cut, h.approach), (1.5, 0.3, 0.4))
        self.assertEqual(RC().block_mode(st), 'non')
        st.setValue('fao/rapides_bloquer', 'matiere')
        self.assertEqual(RC().block_mode(st), 'matiere')

    def test_locking_and_notes(self):
        R = RC()
        issues = [R.Issue('matiere', name='p', index=3, x=1, y=2, z=-0.1, under=0.0, gap=-0.1)] + \
            [R.Issue('bas_brut', name='p', index=k, x=1, y=2, z=0.5, under=0.0, gap=0.5, need=2.0) for k in range(9)]
        self.assertEqual(R.locking(issues, 'non'), [])
        self.assertEqual(len(R.locking(issues, 'matiere')), 1)
        self.assertEqual(len(R.locking(issues, 'tous')), 10)
        notes = R.notes(issues)
        self.assertEqual(notes[0][0], R.BLOQUANT)
        self.assertEqual(len(notes), 1 + 6 + 1)
        self.assertIn('… et 3 autre(s)', notes[-1][1])


ISO = """%
G21 G90
T1 M6 (Fraise 2)
G0 X10 Y12 Z5
G0 Z0.5
G1 Z-1 F100
G1 X30
G0 Z5
G0 X40 Z-0.5
M30
"""


class Iso(unittest.TestCase):
    """Entrée 2 : le texte du programme relu, avec la ligne de chaque mouvement."""

    def test_lines_kept_by_the_iso_reader(self):
        from vectordrive.cam import ncread
        tp = ncread.read_iso(ISO)
        self.assertEqual(tp.lines, [4, 5, 6, 7, 8, 9])

    def test_program_line_of_each_case(self):
        tool, op = tool_op()
        s = model.CamSetup(tools=[tool], operations=[op])
        got = RC().check_program([('essai.nc', ISO)], s)
        self.assertEqual(kinds(got), ['oblique'])
        self.assertEqual((got[0].line, got[0].name, got[0].tool), (9, 'essai.nc', 'Fraise 2'))
        self.assertIn('essai.nc l. 9', got[0].text())


MAIN = """# essai
module CamGeneratedModule
@ MeasuringSystem = "Metric" @
@ ToolDescription : "Name":"Cyl 14", "ArticleNr":"REF14", "Vendor":"DATRON", \
"Diameter":14, "TipAngle":0, "TipDiameter":14 @
@ WorkpieceGeometry : "MinEdge":{"X":0.00000,"Y":0.00000,"Z":-10.00000}, \
"MaxEdge":{"X":100.00000,"Y":60.00000,"Z":+0.00000} @
using Base
usermodule UM_logo="network:T:\\Atelier\\essai\\logo.simpl"

export program Main
    Absolute
    ShiftWcsInc Z=0.04
    Surfacage
    ShiftWcsInc Z={shift}
    UM_logo
    Spindle Off
endprogram

program Surfacage
    SafeZHeightForWorkpiece=0.2
    Tool type="REF14"  skipRestoring    #Cyl 14
    SafeRapid X=25 Y=30 Z=5
    RectangleFace (widthX=50.0 widthY=60.0 BothWays depth=0.1 infeedZ=0.1 strokeRapidZ=4 strokeCuttingZ=1)
endprogram
"""

LOGO = """# File generated by VectorDrive
module CamGeneratedModule
@ ToolDescription:  "Name":"Fraise 1", "ArticleNr":"REF1", "Vendor":"DATRON" @
@ EmbeddedSequences = true @
sequence SEQUENCE_1
using Base
export program Main
\tAbsolute
\tOperation_1
endprogram
program Operation_1
\tTool type="REF1"  skipRestoring    #Fraise 1
\tSEQUENCE_1
endprogram
end
$$$ SEQUENCE_1
PrePositioning X=10 Y=10 Z=100
Rapid Z=0.5
Feed Plunge
Line Z=-0.5
Line X=20
Rapid Z=0.5
Rapid X=30 Y=10
Rapid X=80 Y=10
Rapid Z=0.03
Rapid Z=2
"""


class Simpl(unittest.TestCase):
    """Un SimPL qui appelle un module (usermodule) après un surfaçage, avec des ShiftWcsInc."""

    def setUp(self):                                     # le lecteur T:\ du poste jamais interrogé
        from vectordrive.cam import ncpaths
        p = mock.patch.dict(ncpaths._DOWN, {'t:': float('inf')})
        p.start()
        self.addCleanup(p.stop)

    def files(self, shift='-0.06', module=True):
        d = pathlib.Path(tempfile.mkdtemp())
        main = d / 'ensemble.simpl'
        main.write_text(MAIN.replace('{shift}', shift), encoding='utf-8')
        if module:
            (d / 'logo.simpl').write_text(LOGO, encoding='utf-8')
        return main

    def run_check(self, main):
        s = model.CamSetup(tools=[model.CamTool(name='Fraise 1', kind='fraise', diameter=1.0, ref='REF1')])
        return RC().check_file(main, s, heights=RC().Heights(raw=2.0, cut=0.2), rules=[])

    def line(self, text, what):
        return text.splitlines().index(what) + 1

    def test_module_followed_with_its_shift(self):
        got = self.run_check(self.files())
        self.assertEqual(kinds(got), ['decalage', 'bas_brut', 'descente'], BEFORE)
        dec, low, down = got
        self.assertEqual((dec.name, dec.line), ('ensemble.simpl', self.line(MAIN, '    UM_logo')))
        self.assertIn('Z -0,020', dec.text())
        self.assertIn('surface à Z -0,060', dec.text())
        self.assertIn('0,040 mm au-dessus de la surface', dec.text())
        self.assertEqual((low.name, low.line, low.tool), ('logo.simpl', self.line(LOGO, 'Rapid X=80 Y=10'), 'Fraise 1'))
        self.assertAlmostEqual(low.z, 0.48)                                # Z 0,5 écrit, décalage -0,02
        self.assertGreaterEqual(low.x, 49.0)                               # là où le brut n'est pas surfacé
        self.assertEqual(down.line, self.line(LOGO, 'Rapid Z=0.03'))
        self.assertAlmostEqual(down.gap, 0.01, places=3)

    def test_consistent_shift_has_no_note(self):
        got = self.run_check(self.files(shift='-0.1'))                    # cumul -0,06 : la surface
        self.assertNotIn('decalage', kinds(got))
        self.assertEqual(kinds(got), ['bas_brut', 'descente'])
        self.assertLess(got[1].gap, -RC().TOL)                             # Z 0,03 - 0,06 : dans le brut

    def test_missing_module_said(self):
        got = self.run_check(self.files(module=False))
        self.assertEqual(kinds(got), ['module'])
        self.assertIn('logo.simpl', got[0].text())

    def test_reader_lines_and_facing(self):
        R = RC()
        rd = R._SimplReader(None, R.Heights(), rules=[])
        main = self.files()
        rd.read(main.read_text(encoding='utf-8'), 'ensemble.simpl', str(main))
        self.assertEqual(rd.stock, (0.0, 0.0, -10.0, 100.0, 60.0, 0.0))
        self.assertEqual(len(rd.faced), 1)
        self.assertAlmostEqual(rd.faced[0].floor, -0.06)
        self.assertEqual([r.name for r in rd.runs if r.steps], ['ensemble.simpl', 'logo.simpl'])


class Window(unittest.TestCase):
    """Le contrôle avant l'écriture (réglage F10 pour bloquer) et la fenêtre Programme."""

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
        for k in ('fao/rapides_bloquer', 'fao/verifier', 'fao/rapides_seuil'):
            self.addCleanup(w.settings.remove, k)

    def close(self):
        self.w.modified = False
        for d in list(self.w.docs):
            d.modified = False
        self.w.close()
        app.processEvents()

    def tps(self):
        M = model.Move
        return [model.Toolpath(self.op.id, self.tool.id, pocket_moves() + [M('rapid', 20, 12, -0.3),
                                                                           M('rapid', 50, 12, -0.3)], name='Poche')]

    def test_preflight_shows_and_blocks(self):
        cp, tps = self.cp, self.tps()
        self.assertTrue(cp.preflight(tps, exec_dialog=False))              # d'office : avertir seulement
        rep = cp.last_preflight.report
        self.assertTrue(any(t.startswith('Rapides : Rapide dans la matière') for t in rep.blocking()), BEFORE)
        self.assertEqual(rep.locked, [])
        self.w.settings.setValue('fao/rapides_bloquer', 'matiere')
        self.assertFalse(cp.preflight(tps, exec_dialog=False))
        dlg = cp.last_preflight
        self.assertEqual(len(dlg.report.locked), 1)
        self.assertFalse(dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.w.settings.setValue('fao/verifier', False)                     # vérification coupée : bloque aussi
        self.assertFalse(cp.preflight(tps, exec_dialog=False))
        self.assertIn('Rapide dans la matière', cp.last_guard.text())

    def test_written_program_checked_too(self):
        cp = self.cp
        files = [('essai.nc', ISO), ('lisez-moi.txt', 'G0 X0 Y0 Z-5')]
        with mock.patch.object(cp, 'rapid_box', return_value=None):
            got = cp.rapid_issues([], files)
        self.assertEqual([(i.kind, i.line) for i in got], [('oblique', 9)])

    def test_program_window_lists_the_cases(self):
        from vectordrive.ui import program_window as PW
        prog = self.w.program_panel
        prog._loading = True
        prog.file.clear()
        prog.file.addItem('essai.nc')
        prog._loading = False
        prog.files = [('essai.nc', ISO)]
        prog._show_file(0)
        with mock.patch.object(self.cp, 'rapid_box', return_value=None):
            got = prog.check_rapids(force=True, show=True)
        self.assertEqual(kinds(got), ['oblique'])
        head = prog.outline.topLevelItem(0)
        self.assertTrue(head.text(0).startswith('⚠ '))
        self.assertEqual(head.childCount(), 1)
        child = head.child(0)
        self.assertEqual(child.data(0, Qt.ItemDataRole.UserRole), (8, 8, ''))
        prog.goto_section(child)
        self.assertEqual(prog.text.textCursor().blockNumber(), 8)
        self.assertIn('1', prog.status.text())
        with mock.patch.object(PW, 'RAPID_AUTO_LINES', 3):                 # long : au bouton « Rapides »
            self.assertEqual(prog.check_rapids(), [])
        self.assertFalse(prog.rapids_done)
        tops = [prog.outline.topLevelItem(k).text(0) for k in range(prog.outline.topLevelItemCount())]
        self.assertFalse([t for t in tops if t.startswith('⚠')])         # la branche retirée
        prog._show_file(0)
        self.assertIn('« Rapides »', prog.status.text())
        with mock.patch.object(self.cp, 'rapid_box', return_value=None):
            prog.buttons['rapids'].click()
        self.assertTrue(prog.rapids_done)
        self.assertEqual(len(prog.rapid_issues), 1)


if __name__ == '__main__':
    unittest.main()
