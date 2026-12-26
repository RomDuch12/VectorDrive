"""Round « rposts5 » (26/12) : la vérification des rapides du programme écrit reconnaît l'outil appelé par son nom, ou
celui d'un programme qui n'en nomme aucun, et garde le haut du brut réglé quand la sortie est tournée."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, rapid_check as RC  # noqa: E402
from vectordrive.core.document import Plate  # noqa: E402

app = QApplication.instance() or QApplication([])
Z = 0.5                                                  # hauteur d'approche de la seconde opération


def cam_tool(tid, name, diameter, number, **k):
    return model.CamTool(**{'id': tid, 'name': name, 'kind': 'fraise', 'diameter': diameter, 'number': number,
                            'cut_length': 20, **k})


def tools(**k):
    return [cam_tool('e', 'Surfaceuse Ø10 à plat', 10.0, 1, **k), cam_tool('f', 'Fraise 2', 2.0, 2, **k)]


def facing():
    """Les passes d'un surfaçage à Z 0 de la plaque 60 × 50, à l'outil de 10."""
    out = [('rapid', -5, -5, 20), ('rapid', -5, -5, 3.5), ('feed', -5, -5, 0)]
    for k in range(11):
        xs = (-5, 65) if k % 2 == 0 else (65, -5)
        out += [('feed', xs[0], -5 + 6 * k, 0), ('feed', xs[1], -5 + 6 * k, 0)]
    return out + [('rapid', out[-1][1], out[-1][2], 20)]


def drill(x=20, y=20):
    return [('rapid', x, y, 20), ('rapid', x, y, Z), ('feed', x, y, -2), ('rapid', x, y, 20)]


def simpl(*parts, top=0):
    """Un programme SimPL (reconnu à son texte) : [(ligne d'outil, mouvements)], l'en-tête donnant la plaque."""
    out = ['module CamGeneratedModule', '@ MeasuringSystem = "Metric" @',
           f'@ WorkpieceGeometry : "MinEdge":{{"X":0,"Y":0,"Z":-10}}, "MaxEdge":{{"X":60,"Y":50,"Z":{top}}} @',
           'export program Main']
    for call, moves in parts:
        out.append(call)
        out += [f'{"Rapid" if k == "rapid" else "Line"} X={x} Y={y} Z={z}' for k, x, y, z in moves]
    return '\n'.join(out + ['endprogram', ''])


def iso(moves):
    """Un programme ISO sans appel d'outil (machine sans changeur)."""
    return '\n'.join(['G90 G17', 'S8000 M3'] + [f'G{0 if k == "rapid" else 1} X{x} Y{y} Z{z}' for k, x, y, z in moves]
                     + ['M5', 'M30', ''])


def path(op, tool, moves, name=''):
    return model.Toolpath(op, tool, [model.Move('rapid' if k == 'rapid' else 'feed', x, y, z) for k, x, y, z in moves],
                          name=name)


def job(**k):
    ops = [model.Operation(id='o1', kind='surfacage', tool_id='e'), model.Operation(id='o2', kind='poche', tool_id='f')]
    return model.CamSetup(tools=tools(**k), operations=ops, stock2d={'kind': 'plaque', 'top': 3.0})


def blocking(files, setup, **k):
    got = RC.check_output((), setup, None, files, **{'box': (0, 0, -10, 60, 50, 0), 'top': 3.0, **k})
    return [i.kind for i in got if i.level == RC.BLOQUANT]


class NamedTool(unittest.TestCase):
    """Outil sans référence : « Tool name="1_Surfaceuse_10_a_plat" »."""

    def test_the_facing_tool_is_recognised(self):
        """Avant : pris pour un fil de 0,2 mm, le surfaçage ne comptait pas et la suite était bloquée à tort."""
        for one, two in (('1_Surfaceuse__10___plat', '2_Fraise_2'), ('T1_Surfaceuse_10_a_plat', 'T2_Fraise_2')):
            text = simpl((f'Tool name="{one}" newRpm=8000', facing()), (f'Tool name="{two}" newRpm=8000', drill()))
            self.assertEqual(blocking([('p.nc', text)], job()), [], one)

    def test_without_the_facing_it_is_still_said(self):
        text = simpl(('Tool name="2_Fraise_2" newRpm=8000', drill()))
        self.assertIn('descente', blocking([('p.nc', text)], job()))

    def test_the_flank_of_the_tool_counts(self):
        """À 3 mm du brut, une fraise de 10 qui descend le touche ; avant, rien n'était dit."""
        moves = [('rapid', -3, 20, 20), ('rapid', -3, 20, 1), ('feed', -3, 20, -1), ('rapid', -3, 20, 20)]
        text = simpl(('Tool name="1_Surfaceuse_10_a_plat" newRpm=8000', moves))
        self.assertIn('descente', blocking([('p.nc', text)], job()))

    def test_two_tools_of_one_name(self):
        s = job()
        s.tools[1].name, s.tools[1].number = s.tools[0].name, 1
        self.assertIsNone(RC._written_tool(s, '1_Surfaceuse_10_a_plat'))         # lequel ? pas deviné
        s.tools[1].diameter = 10.0
        self.assertIs(RC._written_tool(s, '1_Surfaceuse_10_a_plat_2'), s.tools[0])
        self.assertIsNone(RC._written_tool(s, 'Autre'))
        self.assertIsNone(RC._written_tool(s, ''))


class ProgramWithoutTool(unittest.TestCase):
    def test_tools_of_the_files(self):
        s = job()
        a, b = path('o1', 'e', facing()), path('o2', 'f', drill())
        groups = [('01_plat', [a]), ('02_trou', [b])]
        names = ['d_01_plat_1.nc', 'd_02_TROUb.nc', 'autre.nc']
        self.assertEqual({n: t.id for n, t in RC.file_tools([(n, '') for n in names], groups, s).items()},
                         {names[0]: 'e', names[1]: 'f'})
        self.assertEqual(RC.file_tools([('d.nc', '')], [('', [a, b])], s), {})   # deux outils : pas deviné
        self.assertEqual(RC.file_tools([('d.nc', '')], [('', [b])], s)['d.nc'].id, 'f')

    def test_one_program_per_path_in_the_window(self):
        """Une machine sans changeur, un programme par parcours : surfacer puis percer était bloqué à tort."""
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(self.close, w)
        if not w.docs:
            w.new_document()
        cp = w.cam_panel
        cp.doc.plate = Plate(x=0, y=0, width=60, height=50, thickness=10)
        s = job()
        s.program_group = 'parcours'
        cp.save(s)
        cp.toolpaths = [path('o1', 'e', facing(), 'plat'), path('o2', 'f', drill(), 'trou')]
        files = [('d_01_plat_1.nc', iso(facing())), ('d_02_trou_1.nc', iso(drill()))]
        for tps in (cp.toolpaths, ()):                   # l'écriture, la fenêtre Programme
            self.assertEqual([i.text() for i in cp.rapid_issues(tps, files) if i.level == RC.BLOQUANT], [])
        only = [i.kind for i in cp.rapid_issues((), files[1:]) if i.level == RC.BLOQUANT]
        self.assertIn('descente', only)                  # sans le surfaçage : dans la matière, dit

    @staticmethod
    def close(w):
        timer = getattr(w.program_panel, 'rapid_timer', None)
        if timer is not None:
            timer.stop()
        for d in list(w.docs):
            d.modified = False
        w.modified = False
        w.close()
        app.processEvents()


class TurnedOutput(unittest.TestCase):
    def test_the_header_plate_does_not_lower_the_stock(self):
        """Sortie tournée : pas de brut donné, l'en-tête dit la plaque (Z 0) ; le brut réglé la dépasse de 3 mm. Avant,
        un rapide à Z 0,5 dedans passait sans un mot."""
        s = job(ref='R')
        s.tools[1].ref = 'R2'
        text = simpl(('Tool type="R2"  skipRestoring    #2_Fraise_2', drill()))
        self.assertIn('descente', blocking([('p.nc', text)], s, box=None))
        self.assertEqual(blocking([('p.nc', text)], s, box=None, top=0.0), [])
        text = simpl(('Tool type="R2"  skipRestoring    #2_Fraise_2', drill()), top=3)
        self.assertIn('descente', blocking([('p.nc', text)], s, box=None, top=0.0))   # celui de l'en-tête


if __name__ == '__main__':
    unittest.main()
