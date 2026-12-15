"""Round « rfc » (contrôle final du 15/12) : carte des modules à jour (core/netguard.py, ui/freeze_probe.py) et
icônes refaites après la bascule du thème vérifiées une fois le minuteur passé."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfc15.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


def run(name):
    suite = unittest.defaultTestLoader.loadTestsFromName(name)
    result = unittest.TestResult()
    suite.run(result)
    return result


class FinalCheck(unittest.TestCase):

    def test_map_lists_new_modules(self):
        r = run('tests.test_round1366.Reel.test_map_up_to_date')
        self.assertEqual(r.testsRun, 1)
        self.assertTrue(r.wasSuccessful(), 'avant : core/netguard.py et ui/freeze_probe.py absents de la carte\n'
                        + ''.join(t for _c, t in r.failures + r.errors))

    def test_dark_mode_icons_after_timer(self):
        r = run('tests.test_round90.TestWindow.test_dark_mode_live')
        self.assertEqual(r.testsRun, 1)
        self.assertTrue(r.wasSuccessful(), 'avant : icônes comparées avant le minuteur qui les refait\n'
                        + ''.join(t for _c, t in r.failures + r.errors))


if __name__ == '__main__':
    unittest.main()
