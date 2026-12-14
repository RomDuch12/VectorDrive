"""Round {N} : l'essai 1351 qui rejoue 1180 rend les drapeaux de la reprise portable (avant : `WAITED` restait vrai
et l'essai 889 lancé ensuite échouait) ; le menu d'une opération attendu par 427 a « Ensemble lié »."""
import os
import pathlib
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive import portable as P  # noqa: E402

TESTS = pathlib.Path(__file__).resolve().parent


class Flags(unittest.TestCase):

    def test_1351_replay_leaves_the_adoption_flags_as_they_were(self):
        before = (P.WAITED, P.BUSY, P.FORCED)
        res = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromName(
            'tests.test_round1351.Flaky.test_1180_wait_survives_a_slow_start').run(res)
        self.assertEqual(res.testsRun, 1)
        self.assertTrue(res.wasSuccessful(), res.failures + res.errors)
        self.assertEqual((P.WAITED, P.BUSY, P.FORCED), before)

    def test_889_after_1351_still_offers_the_previous_version(self):
        res = unittest.TestResult()
        suite = unittest.TestSuite()
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName(
            'tests.test_round1351.Flaky.test_1180_wait_survives_a_slow_start'))
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName('tests.test_round889.TestAdopt'))
        suite.run(res)
        self.assertTrue(res.wasSuccessful(), res.failures + res.errors)

    def test_427_expects_the_linked_set_menu(self):
        text = (TESTS / 'test_round427.py').read_text(encoding='utf-8')
        self.assertIn("'Lier au parcours précédent', 'Ensemble lié', 'Informations…'", text)


if __name__ == '__main__':
    unittest.main()
