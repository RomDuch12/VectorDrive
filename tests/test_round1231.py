"""Round rpath (demande du 01/12 : « export fonctionne mais sa lecture sur le poste non ») : un post-processeur qui
a l'attribut `full_paths` reçoit toujours, à l'écriture, le dossier en chemin complet (`machine_dir`) — la
correspondance de F10 › FAO › chemins des programmes, sinon le chemin absolu du dossier écrit — ; les autres comme
avant (rien si la machine voit le dossier sous le même nom). Correspondances injectées, jamais les vrais réglages."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpath.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model, post  # noqa: E402
from vectordrive.cam.model import Move, Toolpath  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : sans correspondance, le post recevait des noms seuls (ClTerm ne trouvait pas les .ISO)'


def plain(toolpaths, setup, *, title='', machine=None, stem='p', box_mm=None, machine_dir=''):
    return post.PostResult(f'DIR={machine_dir}', [], '.txt')


def full(toolpaths, setup, *, title='', machine=None, stem='p', box_mm=None, machine_dir=''):
    return post.PostResult(f'DIR={machine_dir}', [], '.txt')


full.full_paths = True


def full_kw(toolpaths, setup, **kw):                  # **kwargs : reçoit aussi `machine_dir`
    return post.PostResult(f'DIR={kw.get("machine_dir", "")}', [], '.txt')


full_kw.full_paths = True


def full_without(toolpaths, setup, *, title='', machine=None, stem='p', box_mm=None):
    return post.PostResult('SANS', [], '.txt')        # pas de `machine_dir` : jamais donné


full_without.full_paths = True


class Provider:                                        # une fiche machine qui désigne le post à chemins complets
    def posts(self, d):
        return {}

    def resolve(self, key):
        return ('essai_plein', {'fiche': key}) if key.startswith('fiche:') else None


def rules(*pairs):
    """Correspondances (machine, poste) injectées à la place du réglage F10."""
    return mock.patch('vectordrive.cam.ncpaths.mappings', lambda text=None: list(pairs))


class Fixture(unittest.TestCase):
    def setUp(self):
        r = plugins.REGISTRY
        self.saved = (dict(r.posts), list(r.post_providers))
        api = plugins.Api(r, plugins.PluginInfo('essai', 'essai'))
        api.add_post('essai_noms', 'Noms seuls', plain)
        api.add_post('essai_plein', 'Chemins complets', full)
        api.add_post('essai_kw', 'Chemins complets (**kw)', full_kw)
        api.add_post('essai_sans', 'Sans dossier', full_without)
        api.add_post_provider(Provider())
        self.setup_ = model.CamSetup()
        tp = Toolpath(op_id='', tool_id='', name='x')
        tp.moves = [Move('feed', 0, 0, 0)]
        self.tps = [tp]

    def tearDown(self):
        r = plugins.REGISTRY
        r.posts, r.post_providers = self.saved

    def dir_of(self, key, out_dir=''):
        return post.run(key, self.tps, self.setup_, out_dir=out_dir).text


class TestWithoutMapping(Fixture):
    def test_absolute_folder(self):
        with rules():
            self.assertEqual(self.dir_of('essai_plein', 'C:\\Travaux\\Lot 12'), 'DIR=C:\\Travaux\\Lot 12', BEFORE)
            self.assertEqual(self.dir_of('essai_plein', 'D:/Ailleurs/Lot/'), 'DIR=D:\\Ailleurs\\Lot')  # \, sans fin
            self.assertEqual(self.dir_of('essai_plein', '\\\\srv\\partage\\Lot\\'), 'DIR=\\\\srv\\partage\\Lot')
            self.assertEqual(self.dir_of('essai_kw', 'C:\\Travaux'), 'DIR=C:\\Travaux')
            self.assertEqual(self.dir_of('fiche:Tau.MAH', 'C:\\Travaux'), 'DIR=C:\\Travaux')   # par une fiche
            # les autres : comme avant, noms seuls
            self.assertEqual(self.dir_of('essai_noms', 'C:\\Travaux\\Lot 12'), 'DIR=')

    def test_relative_folder_made_absolute(self):
        with rules():
            got = self.dir_of('essai_plein', 'sortie')
        want = os.path.abspath('sortie').replace('/', '\\').rstrip('\\')
        self.assertEqual(got, 'DIR=' + want, BEFORE)
        self.assertTrue(os.path.isabs(got[4:]))


class TestWithMapping(Fixture):
    def test_mapping_first_then_absolute(self):
        with rules(('C:\\Taudrive', '\\\\poste\\Taudrive')):
            self.assertEqual(self.dir_of('essai_plein', '\\\\poste\\Taudrive\\Lot'), 'DIR=C:\\Taudrive\\Lot')
            self.assertEqual(self.dir_of('essai_plein', '\\\\POSTE\\Taudrive'), 'DIR=C:\\Taudrive')   # casse
            # hors de la correspondance : le chemin absolu (avant : noms seuls)
            self.assertEqual(self.dir_of('essai_plein', 'D:\\Ailleurs'), 'DIR=D:\\Ailleurs', BEFORE)
            # les autres : la correspondance, sinon rien (inchangé)
            self.assertEqual(self.dir_of('essai_noms', '\\\\poste\\Taudrive\\Lot'), 'DIR=C:\\Taudrive\\Lot')
            self.assertEqual(self.dir_of('essai_noms', 'D:\\Ailleurs'), 'DIR=')

    def test_same_name_still_given(self):
        with rules(('C:\\Travaux', 'C:\\Travaux')):    # la machine voit le dossier sous le même nom
            self.assertEqual(self.dir_of('essai_plein', 'C:\\Travaux\\Lot'), 'DIR=C:\\Travaux\\Lot', BEFORE)
            self.assertEqual(self.dir_of('essai_noms', 'C:\\Travaux\\Lot'), 'DIR=')


class TestUnchanged(Fixture):
    def test_preview_and_no_param(self):
        with rules(('Z:', 'C:\\Travaux')):
            self.assertEqual(self.dir_of('essai_plein'), 'DIR=')            # aperçu, sans dossier : rien
            self.assertEqual(self.dir_of('essai_sans', 'C:\\Travaux'), 'SANS')   # pas de paramètre : rien donné
            self.assertEqual(self.dir_of('essai_plein', 'C:\\Travaux\\x'), 'DIR=Z:\\x')
            self.assertEqual(self.dir_of('essai_plein', 'E:\\Lot'), 'DIR=E:\\Lot', BEFORE)


class TestDocumented(unittest.TestCase):
    def test_api_and_doc(self):
        self.assertIn('full_paths', plugins.Api.add_post.__doc__)
        self.assertIn('full_paths', post.__doc__)
        self.assertIn('full_paths', post.run.__doc__)
        self.assertIn('full_paths', (ROOT / 'docs' / 'ARCHITECTURE.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
