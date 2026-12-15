"""Round « rgelfao2 » (complément de rgelfao, 15/12) : un recalcul annulé n'est toujours pas donné pour à jour ;
`test_round936` ne compte plus, parmi les appels de `progress.run`, la préparation des liaisons basses
(`strategies.faced_warm`, rgelfao), qui ne recalcule aucun parcours."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgelfao2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : test_round936 comptait la préparation des liaisons basses comme un recalcul (3 != 2)'


class Cancelled(unittest.TestCase):

    def test_a_cancelled_recompute_is_still_not_up_to_date(self):
        name = 'tests.test_round936.Panel.test_a_cancelled_recompute_is_not_up_to_date'
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        result = unittest.TestResult()
        suite.run(result)
        self.assertEqual(result.testsRun, 1)
        self.assertTrue(result.wasSuccessful(), BEFORE + '\n' + ''.join(t for _c, t in result.failures + result.errors))


if __name__ == '__main__':
    unittest.main()
