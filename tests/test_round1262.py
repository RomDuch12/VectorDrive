"""Round rverif2 (suite du round 1254, relecture de la demande du 02/12 : « Module de vérification post pro :
surveiller tous les déplacements rapides; ») — fil, laser et programmes sans Z réel non vérifiés ; seuls les rapides
bloquent ; un même rapide compté une fois ; avancement, lecture ISO sans bibliothèques, résultat gardé dans la
fenêtre Programme ; jamais d'exception ; départ d'une coupe, module hors du surfaçage, lecteur absent, changement
de repère, « Arc radius= », liens du plan ; textes publics."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rverif2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import rapid_check as RC  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
M = model.Move


def tool_op(kind='poche', tool_kind='fraise'):
    tool = model.CamTool(name='Fraise 2', kind=tool_kind, diameter=2.0, number=1, ref='REF2')
    op = model.Operation(name='Poche', kind=kind, tool_id=tool.id, safe_z=2.0, safe_z_faced=0.2, clear_z=0.5)
    return tool, op


def pocket_moves():
    """Une poche vidée à -1 (X 4 à 36, Y 9 à 15 avec la fraise de 2 mm), l'outil remonté à 2."""
    out = [M('rapid', 5, 10, 2.0), M('rapid', 5, 10, 0.5), M('plunge', 5, 10, -1.0)]
    for k, y in enumerate((10, 11, 12, 13, 14)):
        a, b = (5, 35) if k % 2 == 0 else (35, 5)
        out += [M('feed', a, y, -1.0), M('feed', b, y, -1.0)]
    out.append(M('rapid', 35, 14, 2.0))
    return out


#: le même usinage, écrit : la poche, puis un rapide dans la matière (ligne de « G0 X50 »)
POCKET_ISO = """%
G21 G90
T1 M6 (Fraise 2)
G0 X5 Y10 Z2
G0 Z0.5
G1 Z-1 F100
G1 X35
G1 Y11
G1 X5
G1 Y12
G1 X35
G1 Y13
G1 X5
G1 Y14
G1 X35
G0 Z2
G0 X20 Y12 Z-0.3
G0 X50
M30
"""

#: découpe laser relue : aucun Z
LASER_ISO = """%
G21 G90
G0 X0 Y0
G1 X10 F2000
G1 Y10
G0 X30 Y5
G1 X40
G0 X60 Y20
M30
"""


def kinds(issues):
    return [i.kind for i in issues]


def line_of(text, what):
    return text.splitlines().index(what) + 1


class NoZ(unittest.TestCase):
    """Électroérosion à fil, laser, programmes 2D : rien à vérifier (chaque rapide y était dit « frôle »)."""

    def flat_moves(self):
        return [M('rapid', 0, 0, 0.0), M('feed', 5, 0, 0.0), M('feed', 5, 5, 0.0), M('rapid', 20, 0, 0.0),
                M('feed', 25, 0, 0.0), M('rapid', 40, 10, 0.0)]

    def test_wire_edm_toolpath_skipped(self):
        tool, op = tool_op(kind='fil_edm')
        s = model.CamSetup(tools=[tool], operations=[op])
        tp = model.Toolpath(op.id, tool.id, self.flat_moves(), name='Fil')
        tp.cycles = [{'kind': 'fil_edm'}]
        self.assertEqual(RC.check_toolpaths([tp], s, None), [])
        tool2, op2 = tool_op()                                            # fraisage à Z 0 : sans Z réel lui aussi
        s2 = model.CamSetup(tools=[tool2], operations=[op2])
        self.assertEqual(RC.check_toolpaths([model.Toolpath(op2.id, tool2.id, self.flat_moves())], s2, None), [])

    def test_laser_toolpath_skipped(self):
        tool, op = tool_op(kind='laser_decoupe', tool_kind='laser')
        s = model.CamSetup(tools=[tool], operations=[op])
        moves = [M('rapid', 0, 0, 5.0), M('rapid', 0, 0, 1.0), M('feed', 10, 0, 1.0), M('rapid', 30, 0, 1.0),
                 M('feed', 40, 0, 1.0)]
        self.assertEqual(RC.check_toolpaths([model.Toolpath(op.id, tool.id, moves)], s, None), [])

    def test_wire_and_laser_programs_skipped(self):
        s = model.CamSetup(tools=[model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=1)])
        self.assertEqual(kinds(RC.check_program([('decoupe.nc', LASER_ISO)], s)), ['sans_z'])   # un avis
        self.assertEqual(RC.check_program([('piece.u01', POCKET_ISO)], s), [])
        self.assertEqual(kinds(RC.check_program([('piece.nc', POCKET_ISO)], s)), ['matiere'])   # le fraisage : vu


class Locking(unittest.TestCase):
    def test_only_rapids_block_in_mode_all(self):
        issues = [RC.Issue('relecture', detail='x'), RC.Issue('module', detail='y'),
                  RC.Issue('decalage', detail='z'), RC.Issue('repere', detail='w'),
                  RC.Issue('bas_brut', name='p', index=1, x=0, y=0, z=0.5, under=0.0, gap=0.5, need=2.0)]
        self.assertEqual(len(RC.locking(issues, 'tous')), 1)
        self.assertEqual(RC.locking(issues, 'matiere'), [])


class Engine(unittest.TestCase):
    def setup_(self):
        tool, op = tool_op()
        return tool, op, model.CamSetup(tools=[tool], operations=[op])

    def test_rapid_leaving_the_cut_point(self):
        tool, op, s = self.setup_()
        moves = pocket_moves()[:-1] + [M('rapid', 30, 12, 2.0)]          # part du bout de la coupe, en oblique
        self.assertEqual(RC.check_toolpaths([model.Toolpath(op.id, tool.id, moves)], s, None), [])
        moves = pocket_moves()[:-1] + [M('rapid', 10, 14, -1.0)]         # au fond, le long de la coupe : frôle
        self.assertEqual(kinds(RC.check_toolpaths([model.Toolpath(op.id, tool.id, moves)], s, None)), ['frole'])

    def test_iso_read_without_tool_libraries(self):
        from vectordrive.cam import ncread
        tool, op, s = self.setup_()
        with mock.patch.object(ncread, 'libraries', side_effect=AssertionError('bibliothèques chargées')), \
                mock.patch.object(ncread, 'load_aliases', side_effect=AssertionError('alias chargés')):
            got = RC.check_program([('piece.nc', POCKET_ISO)], s)
        self.assertEqual([(i.kind, i.line, i.tool) for i in got], [('matiere', line_of(POCKET_ISO, 'G0 X50'),
                                                                     'Fraise 2')])

    def test_progress_and_cancel(self):
        from vectordrive.core import progress as P
        tool, op, s = self.setup_()
        moves = [M('rapid', 0, 0, 5.0)]
        for k in range(700):
            moves += [M('feed', k * 0.1, 0, -0.1), M('rapid', k * 0.1, 0, 5.0)]
        tp = model.Toolpath(op.id, tool.id, moves)
        task = P.Task('essai')
        token = P.attach(task)
        try:
            RC.check_toolpaths([tp], s, None)
            self.assertGreater(task.fraction, 0.0)
            self.assertIn('Vérification des rapides', task.text)
            task.cancel()
            with self.assertRaises(P.Cancelled):                           # Annuler n'est pas une « relecture »
                RC.check_output([tp], s, None)
        finally:
            P.detach(token)

    def test_errors_never_raise(self):
        from vectordrive.cam import preflight as PF
        from vectordrive.core.document import Document
        tool, op, s = self.setup_()
        tp = model.Toolpath(op.id, tool.id, pocket_moves(), name='Poche')
        with mock.patch.object(RC, 'check_runs', side_effect=RuntimeError('panne')):
            rep = PF.inspect(Document(), s, [tp])
            got = RC.check_output([tp], s, None, [('piece.nc', POCKET_ISO)])
        self.assertEqual(kinds(rep.rapids), ['erreur'])                   # rien de vérifié
        self.assertIn('panne', rep.rapids[0].text())
        self.assertEqual(kinds(got), ['relecture', 'erreur'])             # programme, puis parcours en défaut


SIMPL_MAIN = """module CamGeneratedModule
@ MeasuringSystem = "Metric" @
@ ToolDescription : "Name":"Cyl 14", "ArticleNr":"REF14", "Vendor":"DATRON", "Diameter":14, "TipAngle":0 @
@ WorkpieceGeometry : "MinEdge":{"X":0,"Y":0,"Z":-10}, "MaxEdge":{"X":100,"Y":60,"Z":0} @
usermodule UM_far="loin.simpl"

export program Main
    Absolute
    ShiftWcsInc Z=0.04
    Surfacage
    ShiftWcsInc Z=-0.06
    UM_far
endprogram

program Surfacage
    SafeZHeightForWorkpiece=0.2
    Tool type="REF14"  skipRestoring    #Cyl 14
    SafeRapid X=25 Y=30 Z=5
    RectangleFace (widthX=50.0 widthY=60.0 BothWays depth=0.1 infeedZ=0.1 strokeRapidZ=4 strokeCuttingZ=1)
endprogram
"""

SIMPL_FAR = """module CamGeneratedModule
@ ToolDescription:  "Name":"Fraise 1", "ArticleNr":"REF1", "Vendor":"DATRON" @
export program Main
    Absolute
    Tool type="REF1"  skipRestoring    #Fraise 1
    PrePositioning X=70 Y=30 Z=100
    Rapid Z=2
    Line Z=-0.5
    Line X=80
    Rapid Z=2
endprogram
"""

SIMPL_ARC = """module CamGeneratedModule
export program Main
    Absolute
    Tool name="Fraise 1"
    PrePositioning X=0 Y=0 Z=5
    Line Z=-0.5
    Arc CW X=6 Y=0 radius=5
    ShiftWcsAbs Z=0
    Rapid Z=5
endprogram
"""


class Simpl(unittest.TestCase):
    def setup_(self):
        return model.CamSetup(tools=[model.CamTool(name='Fraise 1', kind='fraise', diameter=1.0, ref='REF1')])

    def test_module_outside_the_facing_not_compared(self):
        d = pathlib.Path(tempfile.mkdtemp())
        (d / 'ensemble.simpl').write_text(SIMPL_MAIN, encoding='utf-8')
        (d / 'loin.simpl').write_text(SIMPL_FAR, encoding='utf-8')
        got = RC.check_file(d / 'ensemble.simpl', self.setup_(), heights=RC.Heights(raw=2.0, cut=0.2), rules=[])
        self.assertNotIn('module', kinds(got))                             # le module est bien suivi
        self.assertNotIn('decalage', kinds(got))                           # hors du surfaçage : rien à comparer

    def test_arc_radius_and_untracked_wcs(self):
        rd = RC._SimplReader(self.setup_(), RC.Heights(), rules=[])
        rd.read(SIMPL_ARC, 'arc.simpl')
        arcs = [s for r in rd.runs for s in r.steps if s[0] == 'arc_cw']
        self.assertEqual(len(arcs), 1)
        self.assertAlmostEqual(arcs[0][4], 3.0)
        self.assertAlmostEqual(arcs[0][5], -4.0)                           # le plus court des deux arcs
        self.assertEqual([(i.kind, i.line) for i in rd.issues], [('repere', line_of(SIMPL_ARC, '    ShiftWcsAbs Z=0'))])
        self.assertIn('ShiftWcsAbs', rd.issues[0].text())
        self.assertEqual(RC._arc_center((0, 0), (6, 0), -5.0, True), (3.0, 4.0))

    def test_absent_drive_letter_remembered(self):
        from vectordrive.cam import ncpaths
        seen = []

        def isfile(p):
            seen.append(p)
            return False

        with mock.patch.dict(ncpaths._DOWN, clear=True), mock.patch('os.path.isfile', side_effect=isfile), \
                mock.patch('os.path.isdir', return_value=False):
            self.assertIsNone(ncpaths.resolve('Q:\\Atelier\\x.simpl', None, rules=[]))
            self.assertIn('q:', ncpaths._DOWN)
            seen.clear()
            self.assertIsNone(ncpaths.resolve('Q:\\Atelier\\y.simpl', None, rules=[]))
        self.assertEqual(seen, [])                                         # le lecteur absent : plus interrogé


class Texts(unittest.TestCase):
    def test_public_texts_without_the_case_file(self):
        self.assertIn("'ensemble.simpl'", (ROOT / 'tests/test_round1254.py').read_text(encoding='utf-8'))
        self.assertIn("comme un programme d'ensemble qui appelle des modules",
                      (ROOT / 'vectordrive/cam/rapid_check.py').read_text(encoding='utf-8'))
        self.assertIn('comme un programme d’ensemble qui appelle des modules',
                      (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'))
        jo = (ROOT / 'JOURNAL.md').read_text(encoding='utf-8')
        entry = jo[jo.index('## Round 1254 '):]
        entry = entry[:entry.find('\n## Round ', 1)] if entry.find('\n## Round ', 1) > 0 else entry
        self.assertIn('Cas d’origine : des rapides ont rayé une pièce', entry)

    def test_public_texts_without_case_numbers_or_names(self):
        """Contrôle négatif, sans écrire ce qu'il cherche : aucun nombre de six chiffres en forme de date (AAMMJJ :
        un numéro de dossier), aucun mot dont l'empreinte est celle d'un nom de fichier du cas d'origine — même
        découpé en morceaux de texte collés."""
        import hashlib
        import re
        date = re.compile(r'(?<![\d.])\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)')
        self.assertTrue(date.search('%02d%02d%02d.' % (99, 12, 31)) and not date.search('200000'))   # le motif
        names = {'05a5501d05a8', '416416cac168', '69415e0f98ec', '7149119709c1', 'd748c65738e0', 'eab05ae0b557'}
        jo = (ROOT / 'JOURNAL.md').read_text(encoding='utf-8')
        texts = {rel: (ROOT / rel).read_text(encoding='utf-8')
                 for rel in ('vectordrive/cam/rapid_check.py', 'tests/test_round1254.py', 'tests/test_round1262.py')}
        for n in ('1254', '1262'):
            e = jo[jo.index(f'## Round {n} '):]
            texts['JOURNAL ' + n] = e[:e.find('\n## Round ', 1)] if e.find('\n## Round ', 1) > 0 else e
        for where, text in texts.items():
            self.assertEqual(date.findall(text), [], where)
            joined = re.sub(r'[\'"]\s*\+\s*[\'"]', '', text)
            words = {w.lower().strip('.') for w in re.findall(r'[\w.]+', joined)}
            self.assertFalse({hashlib.sha1(w.encode('utf-8')).hexdigest()[:12] for w in words} & names, where)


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
        self.w.modified = False
        for d in list(self.w.docs):
            d.modified = False
        self.w.close()
        app.processEvents()

    def tps(self):
        return [model.Toolpath(self.op.id, self.tool.id, pocket_moves() + [M('rapid', 20, 12, -0.3),
                                                                           M('rapid', 50, 12, -0.3)], name='Poche')]

    def test_same_rapid_counted_once(self):
        cp, tps = self.cp, self.tps()
        files = [('programme.nc', POCKET_ISO)]
        got = cp.rapid_issues(tps, files)
        self.assertEqual([(i.kind, i.line) for i in got], [('matiere', line_of(POCKET_ISO, 'G0 X50'))])
        self.w.settings.setValue('fao/rapides_bloquer', 'tous')
        self.assertFalse(cp.preflight(tps, exec_dialog=False, files=files))
        self.assertEqual(len(cp.last_preflight.report.locked), 1)
        self.assertEqual(len(cp.last_preflight.report.rapids), 1)
        got = cp.rapid_issues(tps, [('decoupe.nc', LASER_ISO)])
        self.assertEqual(kinds(got), ['sans_z', 'matiere'])                 # avis, puis les parcours

    def test_panel_never_raises(self):
        with mock.patch.object(RC, 'check_output', side_effect=RuntimeError('panne')):
            got = self.cp.rapid_issues(self.tps(), [('programme.nc', POCKET_ISO)])
        self.assertEqual(kinds(got), ['erreur'])                          # rien de vérifié : bloque si F10 bloque
        self.assertTrue(self.cp.preflight(self.tps(), exec_dialog=False))

    def program(self, files):
        prog = self.w.program_panel
        prog._loading = True
        prog.file.clear()
        for n, _t in files:
            prog.file.addItem(n)
        prog._loading = False
        prog.files = list(files)
        return prog

    def test_program_window_cache_and_links(self):
        other = POCKET_ISO.replace('G0 X20 Y12 Z-0.3\nG0 X50\n', 'G0 X20 Y12 Z-0.3\nG0 Y30\nG0 X50\n')
        prog = self.program([('a.nc', POCKET_ISO), ('b.nc', other)])
        prog.file.setCurrentIndex(0)
        prog._show_file(0)
        with mock.patch.object(self.cp, 'rapid_issues', wraps=self.cp.rapid_issues) as calls:
            got = prog.check_rapids(force=True, show=True)
            self.assertEqual(sorted({i.name for i in got}), ['a.nc', 'b.nc'])
            prog.check_rapids(show=True)
            self.assertEqual(calls.call_count, 1)                          # même texte : rien de recalculé
            prog.files = [('a.nc', POCKET_ISO), ('b.nc', other + '\n')]
            prog.check_rapids(force=True)
            self.assertEqual(calls.call_count, 2)

        def links():
            head = next(prog.outline.topLevelItem(k) for k in range(prog.outline.topLevelItemCount())
                        if prog.outline.topLevelItem(k).text(0).startswith('⚠'))
            out = {}
            for k in range(head.childCount()):
                it = head.child(k)
                out.setdefault(it.text(0).split('(', 1)[1].split(' l.', 1)[0], it.data(0, Qt.ItemDataRole.UserRole))
            return out

        self.assertIsNotNone(links()['a.nc'])
        self.assertIsNone(links()['b.nc'])
        prog.file.setCurrentIndex(1)
        prog._show_file(1)
        self.assertIsNone(links()['a.nc'])                                 # liens : le fichier montré
        self.assertEqual(links()['b.nc'][0], line_of(other, 'G0 Y30') - 1)


if __name__ == '__main__':
    unittest.main()
