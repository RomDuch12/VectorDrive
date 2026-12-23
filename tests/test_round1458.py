"""Round 1458 (questions 20 et 21, 23/12) : l'assistant lit le contrôle d'avant l'écriture sans rien écrire
(`cam_program`, "check") ; les modèles Claude 5.6 sont proposés, avec leur prix."""
import json
import unittest
from unittest import mock

from tests import test_round1345 as T1345


class CheckOnly(T1345.WriteProgram):
    """Même installation que 1345 ; ses essais y restent."""

    def test_the_check_is_given_and_nothing_is_written(self):
        self.add()
        steps = len(self.w._undo)
        got = self.call('cam_program', check=True)
        self.assertTrue(got['would_be_written'], got)
        self.assertEqual(got['blocking'], [])
        self.assertNotIn('files', got)
        self.assertEqual(self.programs(), [])
        self.assertFalse(self.folder.exists() and any(self.folder.iterdir()))
        self.assertEqual(len(self.w._undo), steps)
        wrote = self.call('cam_write_program', name='Après')
        self.assertEqual(got['checks'], wrote['checks'], 'les avis de l’écriture')
        self.assertEqual(got['machine'], wrote['machine'])

    def test_a_blocking_notice_is_told_not_raised(self):
        from vectordrive.cam import preflight as PF
        self.add()
        with mock.patch.object(PF, 'safety', return_value=['BLOQUANT : essai sûreté']):
            got = self.call('cam_program', check=True)
            why = self.refused('cam_write_program')
        self.assertFalse(got['would_be_written'])
        self.assertIn('BLOQUANT : essai sûreté', got['blocking'])
        self.assertIn('essai sûreté', why, 'l’écriture, elle, refuse toujours')

    def test_the_program_is_read_back(self):
        from vectordrive.cam import postcheck
        self.add()
        with mock.patch.object(postcheck, 'verify', return_value=['essai relecture']) as ver:
            got = self.call('cam_program', check=True)
        self.assertTrue(ver.called)
        self.assertIn('essai relecture', got['warnings'])

    def test_offered_without_the_copies(self):
        """Copies coupées : pas d'écriture, mais le contrôle reste."""
        self.add()
        tools = self.T.ToolSet(self.w, extended=True, without=('copies',))
        got = json.loads(tools.call('cam_program', {'check': True})[0]['text'])
        self.assertTrue(got['would_be_written'])

    def test_nothing_to_check_and_the_program_as_before(self):
        self.assertIn('nothing to write', self.refused('cam_program', check=True))
        self.add()
        self.assertEqual(set(self.call('cam_program')), {'machine', 'files', 'warnings', 'note'})


for _n in [n for n in dir(CheckOnly) if n.startswith('test_') and n not in vars(CheckOnly)]:
    setattr(CheckOnly, _n, None)                         # ceux de 1345 : une seule fois, chez eux


class Models(unittest.TestCase):

    def test_the_new_models_have_a_price(self):
        from vectordrive.agent import chat, credits as CR
        _label, first, models, _env = chat.PROVIDERS['anthropic']
        self.assertEqual(first, 'claude-opus-5-5', 'le modèle d’office ne change pas')
        for m in ('claude-opus-5-6', 'claude-sonnet-5-6'):
            self.assertIn(m, models)
        for m in models:
            self.assertIn(CR.model_key('anthropic', m), CR.PRICES)
        self.assertAlmostEqual(CR.cost('anthropic', 'claude-opus-5-6', {'in': 1_000_000, 'out': 100_000}, CR.PRICES), 6.0)


if __name__ == '__main__':
    unittest.main()
