"""Round rverif6 (suite du round 1269, relecture de la demande du 02/12 : « Module de vérification post pro :
surveiller tous les déplacements rapides; ») — sortie fil ou laser : un cycle seul ne fait pas un Z ; CYCL DEF 200 à
205 seulement ; programme relu sans rien à vérifier, parcours en défaut : « parcours » (avis)."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rverif6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import rapid_check as RC  # noqa: E402

M = model.Move


def mill_setup():
    tool = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=1, ref='REF2')
    op = model.Operation(name='Poche', kind='poche', tool_id=tool.id, safe_z=2.0, safe_z_faced=0.2, clear_z=0.5)
    return tool, op, model.CamSetup(tools=[tool], operations=[op])


def laser_setup():
    laser = model.CamTool(name='Laser', kind='laser')
    cut = model.Operation(name='Découpe', kind='laser_decoupe', tool_id=laser.id)
    return model.CamSetup(tools=[laser], operations=[cut])


def kinds(issues):
    return [i.kind for i in issues]


#: fil avec recherche de bord par cycles (G81, G82), aucun Z
WIRE_PROBE = """%
(FIL - RECHERCHE DE BORD)
G90 G17
G81 X0 Y0
G82 X40 Y0
G80
G00 X5 Y10
G01 X30 Y10
G00 X60 Y20
M02
"""

#: relu, rien à vérifier : tout au même Z, au-dessus du brut
HIGH_ISO = """%
G21 G90
T1 M6 (Fraise 2)
G0 X0 Y0 Z5
G0 X30
G0 X60 Y20
M30
"""


class Cycles(unittest.TestCase):
    def test_cycle_alone_is_not_a_z_for_wire_or_laser(self):
        self.assertTrue(RC.has_z(WIRE_PROBE))                                   # nature inconnue : compté
        self.assertFalse(RC.has_z(WIRE_PROBE, cycles=False))
        self.assertIsNone(RC._read_nc(WIRE_PROBE, 'fil.nc', cycles=False))
        self.assertEqual(RC.check_program([('fil.nc', WIRE_PROBE)], laser_setup(), top=0.5), [])
        tool, op, s = mill_setup()
        wire = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, 0.0), M('feed', 10, 0, 0.0)])
        wire.cycles = [{'kind': 'fil_edm'}]
        self.assertEqual(RC.check_output([wire], s, None, [('fil.nc', WIRE_PROBE)], top=0.5), [])   # cycle fil
        self.assertIsNotNone(RC._read_nc(WIRE_PROBE, 'p.nc'))                   # fraisage : relu

    def test_only_heidenhain_cycles_200_to_205(self):
        head = 'BEGIN PGM P MM\nTOOL CALL 1 Z S3000\n'
        tail = 'L X+10 Y+10 R0 FMAX M99\nEND PGM P MM\n'
        for num in ('200', '203', '205'):
            self.assertTrue(RC.has_z(head + f'CYCL DEF {num} PERCAGE\n' + tail), num)
        for num in ('1.0', '17', '206', '2000', '200.1'):
            self.assertFalse(RC.has_z(head + f'CYCL DEF {num} TARAUDAGE\n' + tail), num)


class Errors(unittest.TestCase):
    def test_toolpath_failure_after_a_program_with_nothing_to_check(self):
        tool, op, s = mill_setup()
        tp = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, 5.0), M('rapid', 30, 0, 5.0)])
        with mock.patch.object(RC, 'check_toolpaths', side_effect=RuntimeError('panne')):
            got = RC.check_output([tp], s, None, [('haut.nc', HIGH_ISO)])
            self.assertEqual(kinds(got), ['parcours'])                          # le programme écrit, relu : rien
            self.assertIn('panne', got[0].text())
            self.assertEqual(RC.locking(got, 'tous'), [])
            self.assertEqual(kinds(RC.check_output([tp], s, None, [('fil.nc', WIRE_PROBE.replace('G81', 'G00')
                                                                           .replace('G82', 'G00'))])),
                             ['sans_z', 'erreur'])                           # sans Z : rien vérifié
            self.assertEqual(kinds(RC.check_output([tp], s, None)), ['erreur'])   # sans programme : rien de vérifié


if __name__ == '__main__':
    unittest.main()
