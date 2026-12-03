"""Round rverif5 (suite du round 1268, relecture de la demande du 02/12 : « Module de vérification post pro :
surveiller tous les déplacements rapides; ») — Z reconnu (IZ, paramètres Q / R, cycles de profondeur), programme sans
Z écarté avec un avis (sauf sortie fil ou laser), parcours en défaut = cas « erreur », compteur des calculs suivis
remis à zéro."""
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rverif5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import rapid_check as RC  # noqa: E402

app = QApplication.instance() or QApplication([])
M = model.Move


def setup_():
    tool = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=1, ref='REF2')
    op = model.Operation(name='Poche', kind='poche', tool_id=tool.id, safe_z=2.0, safe_z_faced=0.2, clear_z=0.5)
    return tool, op, model.CamSetup(tools=[tool], operations=[op])


def kinds(issues):
    return [i.kind for i in issues]


#: perçage Heidenhain : les profondeurs dans le cycle (Q201), aucun mot Z
CYCLE_H = """BEGIN PGM PERCAGE MM
TOOL CALL 1 Z S3000
CYCL DEF 200 PERCAGE
  Q200=2 ;DISTANCE D'APPROCHE
  Q201=-5 ;PROFONDEUR
  Q203=+0 ;COORD. SURFACE
L X+10 Y+10 R0 FMAX M99
END PGM PERCAGE MM
"""

#: électroérosion à fil écrite en .nc : aucun Z
WIRE_NC = """%
(FIL - PIECE 1)
G90 G17
G00 X5 Y10
G01 X30 Y10 (Z NON ECRIT)
G00 X60 Y20 ; DEPLACEMENT
M02
"""


class HasZ(unittest.TestCase):
    def test_incremental_and_parameter_z(self):
        head = 'BEGIN PGM P MM\nTOOL CALL 1 Z S3000\n'
        self.assertTrue(RC.has_z(head + 'L IZ-5 FMAX\n'))
        self.assertTrue(RC.has_z(head + 'L Z+Q1 R0 FMAX\n'))
        self.assertTrue(RC.has_z(head + 'L Z-Q12 R0 FMAX\n'))
        self.assertTrue(RC.has_z('G0 X0 Y0 Z=R1\n'))
        self.assertFalse(RC.has_z(head + 'L X+10 Y+5 R0 FMAX\n'))           # l'axe seul de TOOL CALL
        self.assertFalse(RC.has_z(head + 'L X+10 Y+5 RL F200\nL X+20 R0\n'))

    def test_depth_cycles_count_as_z(self):
        self.assertTrue(RC.has_z(CYCLE_H))
        self.assertIsNotNone(RC._read_nc(CYCLE_H, 'percage.h'))             # relu, pas écarté
        self.assertTrue(RC.has_z('G90\nG83 X10 Y10 R2 Q1 F100\nG80\n'))
        self.assertFalse(RC.has_z('G90\nG00 X10 Y10 (G81)\n'))               # dans un commentaire : rien

    def test_program_without_z_skipped_with_a_note(self):
        _tool, _op, s = setup_()
        got = RC.check_program([('fil.nc', WIRE_NC)], s, top=0.5)
        self.assertEqual(kinds(got), ['sans_z'])
        self.assertIn('fil.nc', got[0].text())
        self.assertEqual(RC.locking(got, 'tous'), [])                        # un avis : ne bloque rien
        got = RC.check_output([], s, None, [('fil.nc', WIRE_NC)], top=0.5)
        self.assertEqual(kinds(got), ['sans_z'])


class KnownNoZ(unittest.TestCase):
    """Sortie dont on sait qu'elle n'a pas de Z (fil, laser) : aucun avis — l'atelier exporte du laser tous les
    jours ; l'avis reste pour un fraisage ou une sortie de nature inconnue."""

    def test_laser_output_has_no_note(self):
        from vectordrive.cam import machines
        from vectordrive.plugins import REGISTRY
        tool, op, s = setup_()
        self.assertEqual(kinds(RC.check_program([('decoupe.nc', WIRE_NC)], s)), ['sans_z'])   # fraisage : l'avis
        laser = model.CamTool(name='Laser', kind='laser')
        cut = model.Operation(name='Découpe', kind='laser_decoupe', tool_id=laser.id)
        ls = model.CamSetup(tools=[laser], operations=[cut])
        self.assertEqual(RC.check_program([('decoupe.nc', WIRE_NC)], ls), [])                  # opération laser
        tp = model.Toolpath(cut.id, laser.id, [M('rapid', 0, 0, 0.0), M('feed', 10, 0, 0.0)])
        self.assertEqual(RC.check_output([tp], ls, None, [('decoupe.nc', WIRE_NC)]), [])
        ws = model.CamSetup(tools=[tool], operations=[op])
        wire = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, 0.0), M('feed', 10, 0, 0.0)])
        wire.cycles = [{'kind': 'fil_edm'}]
        self.assertEqual(RC.check_output([wire], ws, None, [('fil.nc', WIRE_NC)]), [])         # cycle fil
        s.post = 'laser_essai'
        with mock.patch.object(machines, 'kind_of', side_effect=lambda k: 'laser' if k == 'laser_essai' else ''):
            self.assertEqual(RC.check_program([('decoupe.nc', WIRE_NC)], s), [])               # post laser

        def write(*_a, **_k):
            return None

        write.wire_edm = True
        s.post = 'fil_essai'
        with mock.patch.dict(REGISTRY.posts, {'fil_essai': ('Fil', write)}):
            self.assertEqual(RC.check_program([('fil.nc', WIRE_NC)], s), [])                   # post fil
        s.post = 'inconnu'
        self.assertEqual(kinds(RC.check_program([('fil.nc', WIRE_NC)], s)), ['sans_z'])        # nature inconnue
        self.assertEqual(RC.check_program([('fil.u01', WIRE_NC)], setup_()[2]), [])            # .uNN : sauté


class Errors(unittest.TestCase):
    def test_toolpath_failure_is_an_error(self):
        tool, op, s = setup_()
        tp = model.Toolpath(op.id, tool.id, [M('rapid', 0, 0, 5.0), M('rapid', 30, 0, 5.0)])
        with mock.patch.object(RC, 'check_toolpaths', side_effect=RuntimeError('panne')):
            got = RC.check_output([tp], s, None)
        self.assertEqual(kinds(got), ['erreur'])
        self.assertIn('panne', got[0].text())
        self.assertEqual(len(RC.locking(got, 'matiere')), 1)                 # rien de vérifié : bloque si F10 bloque

    def test_running_counter_back_to_zero(self):
        from vectordrive.core.progress import Cancelled
        from vectordrive.ui import progress
        seen = []

        def fail(ex):
            time.sleep(0.1)                                                   # la boucle d'attente lancée
            seen.append(progress.RUNNING)
            raise ex

        self.assertEqual(progress.RUNNING, 0)
        with self.assertRaises(Cancelled):
            progress.run(None, 'Essai', fail, Cancelled())
        self.assertEqual(progress.RUNNING, 0)
        with self.assertRaises(RuntimeError):
            progress.run(None, 'Essai', fail, RuntimeError('panne'))
        self.assertEqual(progress.RUNNING, 0)
        self.assertFalse(progress.busy())
        self.assertEqual(seen, [1, 1])                                        # compté pendant le calcul


if __name__ == '__main__':
    unittest.main()
