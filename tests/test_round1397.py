"""Round rcarte : chaque module du paquet figure dans la carte de docs/maintenance.md."""
import unittest

from tests.test_round1366 import Reel


class Carte(unittest.TestCase):
    def test_map_up_to_date(self):
        r = unittest.TestResult()
        Reel('test_map_up_to_date').run(r)
        self.assertEqual([str(e[1])[-300:] for e in r.failures + r.errors], [])


if __name__ == '__main__':
    unittest.main()
