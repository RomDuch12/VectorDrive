"""Round {N} : un mot interdit fait de chiffres n'est vu par l'export public que seul, jamais dans un nombre plus long
ni dans les décimales d'un nombre ; les autres mots interdits sont cherchés comme avant."""
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'outils'))

import exporter_public as E  # noqa: E402

WORDS = ['123456', 'clientx']


def hits(text: str, name: str = 'a.txt') -> list[str]:
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / name).write_text(text, encoding='utf-8')
    with mock.patch.object(E, 'ROOT', tmp):
        return E.scan([name], WORDS)


class Digits(unittest.TestCase):

    def test_inside_decimals_or_longer_numbers_not_seen(self):
        for text in ('(36.2,-5.792809925123456,-1.5)', 'x = 0.123456', 'x = 3,123456', 'id 91234567',
                     'n = 1234560', 'v = 12.1234569'):
            self.assertEqual(hits(text), [], text)

    def test_alone_seen(self):
        for text in ('dossier 123456', '123456.vdz', 'fichier_123456_bat', '123456-2', 'ref:123456.',
                     'x=123456', '(123456)'):
            self.assertEqual(hits(text), ['a.txt:1 : 123456'], text)

    def test_file_names_too(self):
        self.assertEqual(hits('rien', 'bat_123456.txt'), ['bat_123456.txt : nom (123456)'])
        self.assertEqual(hits('rien', 'v1.1234567.txt'), [])

    def test_other_words_as_before(self):
        self.assertEqual(hits('Nom = ClientX2'), ['a.txt:1 : clientx'])
        self.assertEqual(hits('la ligne 3\nCLIENTX'), ['a.txt:2 : clientx'])

    def test_step_of_the_tests_is_exported_as_it_is(self):
        raw = (ROOT / 'tests' / 'sc3d' / 'arbre.step').read_bytes()
        self.assertIn(b'-5.792809925' + b'2610' + b'16,', raw)
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / 'arbre.step').write_bytes(raw)
        with mock.patch.object(E, 'ROOT', tmp):
            self.assertEqual(E.scan(['arbre.step'], ['2610' + '16']), [])   # numéro coupé : ce fichier est exporté aussi


if __name__ == '__main__':
    unittest.main()
