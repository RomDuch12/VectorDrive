import tests  # noqa: F401  (dossiers du poste redirigés)

"""Round rgamme5 (relecture de la gamme de production, round 1281) : une opération d'étape disparue de la liste FAO
(supprimée du dessin, sa ligne retirée par la resynchronisation) n'est plus sautée en silence — le contrôle la dit en
attention ; s'il ne reste rien à l'étape, le blocage d'avant reste. Une ligne désactivée reste une attention.

Dessin, post-processeur et étapes de la machine d'essai : ceux du round 1281 (dessin FABRIQUÉ)."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgamme5.ini'))

from tests import test_round1281 as R  # noqa: E402

from vectordrive.cam import external, model  # noqa: E402
from vectordrive.cam import production as G  # noqa: E402

BEFORE = 'avant : la référence disparue était sautée sans rien dire'


class Orphans(unittest.TestCase):

    def setUp(self):
        self.ctx = R.Declared().__enter__()
        self.addCleanup(self.ctx.__exit__)
        self.doc, self.s, self.a, self.b = R.drawing()
        self.g = R.full_gamme(self.doc, self.s, self.a, self.b)
        self.dir = tempfile.mkdtemp()

    def plan(self):
        return G.generate(self.doc, self.s, self.g, R.KEY, R.paths_for(self.a, self.b), self.dir, title='essai',
                          box_mm=R.BOX)

    def drop(self, *refs):
        """Les opérations `refs` supprimées du dessin, la liste FAO resynchronisée (leurs lignes retirées)."""
        self.doc.extra['essai_ops'] = [r for r in self.doc.extra['essai_ops'] if r['ref'] not in refs]
        external.sync(self.s, self.doc, R.KEY)

    def said(self, plan):
        return [(lv, t) for lv, t in plan.issues if 'introuvable, ignorée' in t]

    def test_orphan_machine_reference_is_said(self):
        self.assertEqual(self.plan().blocking(), [])
        self.drop('bruts-0')
        self.assertEqual(G.step_missing(self.s, self.g['steps'][0]), ['bruts-0'])
        self.assertEqual(len(G.step_ops(self.s, self.g['steps'][0])), 1)
        plan = self.plan()
        self.assertEqual(self.said(plan),
                         [('attention', 'Étape « Surfaçage des bruts » : opération « bruts-0 » introuvable, ignorée')],
                         BEFORE)
        self.assertEqual(plan.blocking(), [])                                    # l'autre brut est usiné
        self.assertEqual(plan.files[-1].text.count('EXT bruts-'), 1)

    def test_last_reference_gone_still_blocks(self):
        self.drop('bruts-0', 'bruts-1')
        plan = self.plan()
        self.assertEqual(len(self.said(plan)), 2)
        self.assertTrue(any('rien à usiner' in t for t in plan.blocking()), plan.issues)

    def test_disabled_line_stays_a_warning(self):
        line = next(o for o in self.s.operations if external.is_external(o) and external.ref_of(o) == 'bruts-0')
        line.enabled = False                                                     # le choix de l'utilisateur
        plan = self.plan()
        self.assertEqual(self.said(plan), [])
        self.assertTrue(any(lv == 'attention' and 'désactivée, pas écrite' in t for lv, t in plan.issues))
        self.assertEqual(plan.blocking(), [])

    def test_operations_step_and_label(self):
        probe = model.Operation(name='Message', kind='instruction', instruction='message', params={'message': 'x'})
        self.s.operations.append(probe)
        step = G.new_step('operations', ops=[probe.id, 'disparue'], label='Contrôle', z=0.04)
        self.g['steps'].insert(0, step)
        self.assertEqual(G.step_missing(self.s, step), ['disparue'])
        plan = self.plan()
        self.assertIn(('attention', 'Étape « Contrôle » : opération « disparue » introuvable, ignorée'),
                      self.said(plan))
        step['label'] = ''
        self.assertTrue(any('Étape « 1 »' in t for _lv, t in self.said(self.plan())))   # sans libellé : son rang
        self.g['steps'][1]['label'] = ''
        self.drop('bruts-1')
        self.assertTrue(any('« Surfaçage des bruts »' in t and 'bruts-1' in t for _lv, t in self.said(self.plan())))
        self.assertEqual(G.step_missing(self.s, G.new_step('pause')), [])


if __name__ == '__main__':
    unittest.main()
