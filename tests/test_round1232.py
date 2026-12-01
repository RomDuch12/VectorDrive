"""Round rpath2 (suite du round 1231) : en aperçu (fenêtre Programme, outil `cam_program` de l'assistant), un post
`full_paths` ne reçoit pas le chemin absolu de repli du dossier des programmes (un chemin du profil, envoyé au
fournisseur IA) : comme les autres posts, la correspondance F10 si elle diffère, sinon rien. À l'écriture, toujours le
chemin complet. Correspondances injectées, jamais les vrais réglages."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpath2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model, post  # noqa: E402
from vectordrive.cam.model import Move, Toolpath  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : l’aperçu montrait le chemin absolu du dossier des programmes (profil) au lieu de noms seuls'
PROFILE = 'C:\\Users\\quelquun\\Documents'


def full(toolpaths, setup, *, title='', machine=None, stem='p', box_mm=None, machine_dir='', preview=False):
    return post.PostResult(f'DIR={machine_dir}', [], '.txt')


full.full_paths = True


def full_kw(toolpaths, setup, **kw):                  # **kwargs : reçoit `machine_dir` et `preview`
    return post.PostResult(f'DIR={kw.get("machine_dir", "")}', [], '.txt')


full_kw.full_paths = True


def rules(*pairs):
    """Correspondances (machine, poste) injectées à la place du réglage F10."""
    return mock.patch('vectordrive.cam.ncpaths.mappings', lambda text=None: list(pairs))


class Fixture(unittest.TestCase):
    def setUp(self):
        r = plugins.REGISTRY
        self.saved = dict(r.posts)
        api = plugins.Api(r, plugins.PluginInfo('essai', 'essai'))
        api.add_post('essai_plein', 'Chemins complets', full)
        api.add_post('essai_kw', 'Chemins complets (**kw)', full_kw)
        self.setup_ = model.CamSetup()
        tp = Toolpath(op_id='', tool_id='', name='x')
        tp.moves = [Move('feed', 0, 0, 0)]
        self.tps = [tp]

    def tearDown(self):
        plugins.REGISTRY.posts = self.saved

    def dir_of(self, key, out_dir, preview):
        return post.run(key, self.tps, self.setup_, out_dir=out_dir, preview=preview).text


class TestPreview(Fixture):
    def test_preview_no_absolute_fallback(self):
        with rules():
            for key in ('essai_plein', 'essai_kw'):
                self.assertEqual(self.dir_of(key, PROFILE, True), 'DIR=', BEFORE)            # aperçu : noms seuls
                self.assertEqual(self.dir_of(key, PROFILE, False), 'DIR=' + PROFILE)       # écriture : complet
            self.assertNotIn('Users', self.dir_of('essai_plein', PROFILE + '\\', True), BEFORE)

    def test_preview_like_other_posts(self):
        with rules(('C:\\Taudrive', '\\\\poste\\Taudrive'), ('C:\\Travaux', 'C:\\Travaux')):
            # correspondance F10 explicite qui diffère : gardée en aperçu, comme pour les autres posts
            self.assertEqual(self.dir_of('essai_plein', '\\\\poste\\Taudrive\\Lot', True), 'DIR=C:\\Taudrive\\Lot')
            # même nom vu par la machine : rien en aperçu, le chemin complet à l'écriture
            self.assertEqual(self.dir_of('essai_plein', 'C:\\Travaux\\Lot', True), 'DIR=', BEFORE)
            self.assertEqual(self.dir_of('essai_plein', 'C:\\Travaux\\Lot', False), 'DIR=C:\\Travaux\\Lot')
            # hors des correspondances : rien en aperçu
            self.assertEqual(self.dir_of('essai_plein', 'D:\\Ailleurs', True), 'DIR=', BEFORE)
            self.assertEqual(self.dir_of('essai_plein', 'D:\\Ailleurs', False), 'DIR=D:\\Ailleurs')


class TestDocumented(unittest.TestCase):
    def test_doc(self):
        doc = plugins.Api.add_post.__doc__
        self.assertIn('functools.partial', doc)
        self.assertIn('aperçu', doc)
        self.assertIn('aperçu', post.__doc__)
        self.assertIn('sauf en aperçu', post.run.__doc__)
        arch = (ROOT / 'docs' / 'ARCHITECTURE.md').read_text(encoding='utf-8')
        self.assertIn('functools.partial', arch)


if __name__ == '__main__':
    unittest.main()
