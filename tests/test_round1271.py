"""Round rverif7 (suite du round 1270, relecture de la demande du 02/12 : « Module de vérification post pro :
surveiller tous les déplacements rapides; ») — parcours en défaut après un programme écarté faute de Z ou à module
introuvable : « erreur » (rien de vérifié) ; après un programme relu sans rapide à vérifier : un avis « parcours »,
qui ne parle pas de relecture ; programme illisible ; réglage mixte laser et fraisage Heidenhain."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rverif7.ini'))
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


def kinds(issues):
    return [i.kind for i in issues]


HIGH_ISO = """%
G21 G90
T1 M6 (Fraise 2)
G0 X0 Y0 Z5
G0 X30
G0 X60 Y20
M30
"""

NO_Z_ISO = """%
G90 G17
G00 X5 Y10
G01 X30 Y10
G00 X60 Y20
M02
"""

MISSING = """module CamGeneratedModule
usermodule UM_x="absent_vd.simpl"
export program Main
    Absolute
    UM_x
endprogram
"""

#: fraisage Heidenhain : un perçage par CYCL DEF 200 seulement, aucun mot Z
CYCLE_H = """BEGIN PGM PERCAGE MM
TOOL CALL 1 Z S3000
CYCL DEF 200 PERCAGE
  Q200=2 ;DISTANCE D'APPROCHE
  Q201=-5 ;PROFONDEUR
  Q203=+0 ;COORD. SURFACE
L X+10 Y+10 R0 FMAX M99
END PGM PERCAGE MM
"""


class ToolpathFailure(unittest.TestCase):
    def setUp(self):
        tool, op, self.s = mill_setup()
        self.tp = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, 5.0), M('rapid', 30, 0, 5.0)])
        p = mock.patch.object(RC, 'check_toolpaths', side_effect=RuntimeError('panne'))
        p.start()
        self.addCleanup(p.stop)

    def test_nothing_checked_gives_an_error(self):
        got = RC.check_output([self.tp], self.s, None, [('fraise.nc', NO_Z_ISO)])
        self.assertEqual(kinds(got), ['sans_z', 'erreur'])                    # fraisage sans Z : rien de vérifié
        self.assertEqual(len(RC.locking(got, 'matiere')), 1)
        with mock.patch('vectordrive.cam.postcheck.is_program', return_value=True):   # .simpl : extension du plugin
            got = RC.check_output([self.tp], self.s, None, [('ensemble.simpl', MISSING)], rules=[])
        self.assertEqual(kinds(got), ['module', 'erreur'])                    # module introuvable : rien non plus
        self.assertEqual(len(RC.locking(got, 'matiere')), 1)

    def test_program_read_with_nothing_to_check_gives_a_note(self):
        got = RC.check_output([self.tp], self.s, None, [('haut.nc', HIGH_ISO)])
        self.assertEqual(kinds(got), ['parcours'])
        self.assertEqual(RC.locking(got, 'tous'), [])
        self.assertNotIn('relecture du programme', RC.summary(got))           # ce sont les parcours qui ont échoué
        self.assertIn('parcours', RC.summary(got))
        self.assertIn('panne', got[0].text())

    def test_unreadable_program_then_toolpath_failure(self):
        with mock.patch.object(RC, '_program_runs', side_effect=RuntimeError('illisible')):
            got = RC.check_output([self.tp], self.s, None, [('haut.nc', HIGH_ISO)])
        self.assertEqual(kinds(got), ['relecture', 'erreur'])
        self.assertEqual(len(RC.locking(got, 'matiere')), 1)


class Mixed(unittest.TestCase):
    """Réglage mixte : une opération laser et un fraisage Heidenhain qui ne perce que par CYCL DEF 200. La sortie
    est réputée sans Z (`known_no_z` : une opération laser suffit) : le cycle seul ne fait pas un Z, le programme
    est écarté sans avis ; ses rapides sont alors vérifiés sur les parcours, s'il y en a."""

    def test_laser_and_heidenhain_cycle_only(self):
        tool, op, _s = mill_setup()
        laser = model.CamTool(name='Laser', kind='laser')
        cut = model.Operation(name='Découpe', kind='laser_decoupe', tool_id=laser.id)
        s = model.CamSetup(tools=[tool, laser], operations=[op, cut])
        self.assertTrue(RC.known_no_z(s))
        self.assertEqual(RC.check_program([('percage.h', CYCLE_H)], s), [])             # écarté, sans avis
        self.assertIsNotNone(RC._read_nc(CYCLE_H, 'percage.h'))                         # fraisage seul : relu
        low = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, 2.0), M('rapid', 0, 0, -0.5),
                                              M('rapid', 30, 0, -0.5)], name='Perçage')
        got = RC.check_output([low], s, None, [('percage.h', CYCLE_H)])
        self.assertIn('matiere', kinds(got))                                             # vu sur les parcours


if __name__ == '__main__':
    unittest.main()
