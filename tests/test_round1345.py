"""Round ragentpost (demande du 20/11, 15 h 59 : « Assistant IA peut générer des programmes FAO, sélectionner la
machine, et retoucher le programme à la demande ») — l'outil `cam_write_program` : le programme machine écrit par le
post-processeur de la machine choisie, dans le dossier des copies de l'assistant seulement, jamais par-dessus un
fichier, après la vérification d'avant l'écriture (`preflight.inspect` et `preflight.safety`) ; un avis bloquant
(ensemble lié à moitié actif…) : rien d'écrit. Aucun modèle ni réseau : l'outil est appelé directement."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'ragentpost.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _posts  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

app = QApplication.instance() or QApplication([])

BEFORE = 'avant : l’assistant n’écrivait jamais le programme (« le post-traitement reste à vous »)'
HALF = 'Ensemble lié à moitié actif'


class WriteProgram(unittest.TestCase):

    def setUp(self):
        from vectordrive.agent import tools as T
        from vectordrive.ui.main_window import MainWindow
        self.T = T
        self.base = pathlib.Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_ASSISTANT_DIR': str(self.base / 'assistant')})
        env.start()
        self.addCleanup(env.stop)
        posts = _posts.registered('essai1')
        posts.__enter__()
        self.addCleanup(posts.__exit__, None, None, None)
        self.w = MainWindow()
        self.addCleanup(self.clean)
        self.cam = self.w.cam_panel
        self.cam._fill_posts()
        self.tools = T.ToolSet(self.w, extended=True)
        self.assertIn('cam_write_program', self.tools.names(), BEFORE)
        self.sh = Shape(path=geom.Path([geom.rect(10, 10, 20, 10)]), tool=0)
        self.w.canvas.doc.add(self.sh)
        self.folder = self.base / 'assistant' / 'copies'

    def clean(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def call(self, tool, **args):
        return json.loads(self.tools.call(tool, args)[0]['text'])

    def refused(self, tool, **args):
        from vectordrive.agent.protocol import ToolError
        steps = len(self.w._undo)
        with self.assertRaises(ToolError) as cm:
            self.tools.call(tool, args)
        self.assertEqual(len(self.w._undo), steps, 'un refus ne laisse pas de pas d’annulation')
        return str(cm.exception)

    def add(self, **kw):
        return self.call('cam_add_operation', preset='decoupe', ids=[self.sh.id], **kw)['operation']

    def programs(self) -> list:
        return sorted(p.name for p in self.folder.iterdir() if p.suffix == '.nc') if self.folder.exists() else []

    def test_written_in_the_copies_folder_as_the_panel_writes_it(self):
        self.add()
        steps = len(self.w._undo)
        got = self.call('cam_write_program', name='Essai programme')
        self.assertEqual(len(self.w._undo), steps, 'le dessin n’est pas touché')
        self.assertEqual(got['machine'], 'essai1')
        self.assertEqual([pathlib.Path(p) for p in got['written']], [self.folder / 'Essai programme.nc'])
        self.assertFalse(got['renamed'])
        mine = (self.folder / 'Essai programme.nc').read_bytes()
        self.assertIn(b'G1', mine)
        self.assertIn(b'\r\n', mine, 'fins de ligne du post-traitement')
        # le même programme par le bouton Post-traitement du panneau (fenêtre d'enregistrement remplacée)
        from PySide6.QtWidgets import QFileDialog
        other = self.base / 'panneau'
        other.mkdir()
        self.addCleanup(self.w.settings.remove, 'dossier/programmes')
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(other / 'Essai programme.nc'), '')), \
                mock.patch.object(self.cam, 'preflight', return_value=True):
            self.cam.post_process()
        self.assertEqual((other / 'Essai programme.nc').read_bytes(), mine, 'contenu égal à celui du panneau')
        listed = self.call('list_copies')['copies']
        self.assertEqual([(c['name'], c['yours']) for c in listed], [('Essai programme.nc', True)])
        self.assertEqual([p.name for p in self.folder.iterdir()], ['Essai programme.nc'], 'rien d’autre écrit')
        self.assertTrue(got['checks'] is not None and 'zero' in got)

    def test_default_name_and_never_over_a_file(self):
        self.add()
        self.folder.mkdir(parents=True)
        user = self.folder / 'VectorDrive.nc'
        user.write_bytes(b'le fichier de l utilisateur')
        got = self.call('cam_write_program')
        self.assertEqual([pathlib.Path(p).name for p in got['written']], ['VectorDrive (2).nc'])
        self.assertTrue(got['renamed'])
        self.assertEqual(user.read_bytes(), b'le fichier de l utilisateur', 'jamais écrasé')
        first = (self.folder / 'VectorDrive (2).nc').read_bytes()
        got = self.call('cam_write_program')                         # le sien non plus : un nom neuf encore
        self.assertEqual([pathlib.Path(p).name for p in got['written']], ['VectorDrive (3).nc'])
        self.assertEqual((self.folder / 'VectorDrive (2).nc').read_bytes(), first)
        self.assertEqual(self.programs(), ['VectorDrive (2).nc', 'VectorDrive (3).nc', 'VectorDrive.nc'])

    def test_half_active_linked_set_refused_with_the_notice(self):
        a, b = self.add(), self.add()
        self.call('cam_edit_operation', id=b['id'], settings={'link_previous': True})
        s = self.cam.setup()                                        # la finition désactivée seule (dessin d'avant)
        next(o for o in s.operations if o.id == b['id']).enabled = False
        self.cam.save(s)
        self.cam.remove_op_paths(next(o for o in self.cam.setup().operations if o.id == b['id']))
        why = self.refused('cam_write_program', name='Moitié')
        self.assertIn('NOT written', why)
        self.assertIn(HALF, why, 'l’avis est rendu au modèle')
        self.assertEqual(self.programs(), [], 'rien d’écrit')
        self.call('cam_edit_operation', id=b['id'], enabled=True)    # tout l'ensemble : écrit
        got = self.call('cam_write_program', name='Moitié')
        self.assertEqual([pathlib.Path(p).name for p in got['written']], ['Moitié.nc'])

    def test_both_checks_run_and_a_blocking_notice_refuses(self):
        from vectordrive.cam import preflight as PF
        self.add()
        real = PF.inspect

        def inspect(*a, **k):
            rep = real(*a, **k)
            rep.notes = [(PF.BLOQUANT, 'Espace de travail : essai bloquant')] + rep.notes + [(PF.INFO, 'essai info')]
            return rep
        with mock.patch.object(PF, 'inspect', side_effect=inspect) as ins, \
                mock.patch.object(PF, 'safety', wraps=PF.safety) as saf:
            why = self.refused('cam_write_program')
        self.assertTrue(ins.called and saf.called)
        self.assertIn('essai bloquant', why)
        self.assertEqual(self.programs(), [])
        with mock.patch.object(PF, 'safety', return_value=['BLOQUANT : essai sûreté']):
            self.assertIn('essai sûreté', self.refused('cam_write_program'))
        self.assertEqual(self.programs(), [])
        def informed(*a, **k):
            rep = real(*a, **k)
            rep.notes.append((PF.INFO, 'essai info'))
            return rep
        with mock.patch.object(PF, 'inspect', side_effect=informed):
            got = self.call('cam_write_program')
        self.assertIn('info: essai info', got['checks'], 'les autres avis rendus au modèle')

    def test_a_name_outside_the_folder_is_refused(self):
        self.add()
        for name in ('../dehors', '..\\dehors', 'C:/dehors', 'C:dehors', 'sous/dossier', str(self.base / 'x'), '..',
                     'p.nc', 'CON', '', ' ' * 3, 'a' * 61):
            why = self.refused('cam_write_program', name=name)
            self.assertTrue('copies folder' in why or '"name"' in why, (name, why))
        self.assertIn('copies folder', self.refused('cam_write_program', name='../dehors'))
        self.assertEqual(self.programs(), [])
        self.assertFalse((self.base / 'dehors.nc').exists() or (self.base / 'assistant' / 'dehors.nc').exists())
        self.assertIn('"recompute"', self.refused('cam_write_program', recompute='oui'))

    def test_nothing_computed_or_outdated(self):
        self.assertIn('nothing to write', self.refused('cam_write_program'))
        op = self.add()
        self.call('move_objects', ids=[self.sh.id], dx=5, dy=0)
        self.assertTrue(self.cam.outdated())                         # le dessin changé depuis le calcul
        self.assertIn('recompute', self.refused('cam_write_program'))
        got = self.call('cam_write_program', recompute=True)
        self.assertEqual(len(got['written']), 1)
        self.call('cam_edit_operation', id=op['id'], enabled=False)
        self.assertIn('nothing to write', self.refused('cam_write_program'))

    def test_group_server_and_instructions(self):
        self.assertNotIn('cam_write_program', self.T.ToolSet(self.w, extended=True, without=('cam',)).names())
        self.assertNotIn('cam_write_program', self.T.ToolSet(self.w).names(), 'pas le serveur MCP')
        self.assertEqual(self.T.TOOL_GROUPS['cam_write_program'], 'cam')
        from vectordrive.agent import chat, framing
        self.assertIn('cam_write_program', chat.SYSTEM)
        self.assertIn('cam_write_program', dict(framing.EXPECTED)['cam'])
        spec = next(x for x in self.tools.specs() if x['name'] == 'cam_write_program')
        self.assertFalse(spec['annotations']['readOnlyHint'], 'il écrit : le client demande')
        self.assertEqual(sorted(spec['inputSchema']['properties']), ['name', 'recompute'])

    def test_offered_for_a_cam_request_without_the_word_copy(self):
        from vectordrive.agent import framing as FR
        from vectordrive.ui import assistant_options as AO
        self.add()
        for text in ('écris le programme de fraisage pour la machine', 'génère le programme gcode de cette plaque',
                     'write the CAM program to a file'):
            analysis = FR.analyse(text)
            cut = FR.tools_without(analysis, AO.without(self.w.settings))
            self.assertNotIn('cam', cut, text)
            self.assertNotIn('copies', cut, 'une demande de FAO garde les copies : ' + text)
            self.assertIn('step', cut, 'les autres groupes sans rapport restent retirés')
            tools = self.T.ToolSet(self.w, extended=True, without=cut)
            self.assertIn('cam_write_program', tools.names(), 'réglage F10 des copies actif : outil offert')
        self.assertIn('copies', FR.tools_without(FR.analyse('Agrandis le logo de 10 %')), 'pas une demande de FAO')
        got = json.loads(tools.call('cam_write_program', {'name': 'Cadrage'})[0]['text'])
        self.assertEqual([pathlib.Path(p).name for p in got['written']], ['Cadrage.nc'])

    def test_ai_button_without_copies_never_offers_it(self):
        from vectordrive.agent import ai_buttons as AB
        from vectordrive.agent.protocol import ToolError
        from vectordrive.ui import assistant_options as AO
        self.add()
        b = next(AB.template(i) for i in range(len(AB.TEMPLATES)) if AB.template(i).label == 'Préparer la FAO')
        self.assertEqual(sorted(b.tools), ['cam', 'memory'])
        without = tuple(sorted(set(AO.without(self.w.settings)) | (set(AB.GROUPS) - set(b.tools))))   # le panneau
        t = self.T.ToolSet(self.w, extended=True, without=without)
        self.assertIn('cam_program', t.names())
        self.assertNotIn('cam_write_program', t.names(), 'le bouton exclut les copies : jamais offert')
        with self.assertRaises(ToolError) as cm:                   # appel direct : refusé net
            t.cam_write_program({'name': 'Bouton'})
        self.assertIn('turned off', str(cm.exception))
        self.assertEqual(self.programs(), [])

    def test_copies_setting_off_no_program_written(self):
        from vectordrive.agent.protocol import ToolError
        self.add()
        tools = self.tools                                          # outils pris avant que le réglage change
        self.w.settings.setValue('assistant/outils_copies', False)
        self.addCleanup(self.w.settings.remove, 'assistant/outils_copies')
        from vectordrive.ui import assistant_options as AO
        cut = self.T.ToolSet(self.w, extended=True, without=AO.without(self.w.settings))
        self.assertNotIn('cam_write_program', cut.names(), 'copies coupées dans F10 : outil absent de la liste')
        self.assertIn('cam_program', cut.names(), 'la FAO reste')
        with self.assertRaises(KeyError):
            cut.call('cam_write_program', {})
        with self.assertRaises(ToolError) as cm:                   # appel direct : refusé net
            tools.call('cam_write_program', {})
        self.assertIn('turned off', str(cm.exception))
        self.assertEqual(self.programs(), [], 'rien d’écrit')

    def test_dated_texts_as_the_post_process_button(self):
        from vectordrive.core.document import Text
        from vectordrive.core.geom import Affine
        self.add()
        t = Text(text='01/01/2000', font='Police essai', size=5.0, matrix=Affine.translation(40, 40))
        t.extra['template'] = '|Date|'
        self.w.canvas.doc.add(t)
        with mock.patch.object(self.cam, 'outdated', return_value=False):
            why = self.refused('cam_write_program')
        self.assertIn('today', why, 'date périmée : refus, pas un programme à la date d’avant')
        self.assertEqual(self.programs(), [])
        got = self.call('cam_write_program', recompute=True)      # comme le bouton : la date du jour posée
        self.assertEqual(len(got['written']), 1)
        self.assertNotEqual(t.text, '01/01/2000')

    def test_default_name_follows_the_name_rule(self):
        self.add()
        self.w.path = None
        self.w.canvas.doc.source_path = 'piece:flux.dxf'
        got = self.call('cam_write_program')
        self.assertEqual([pathlib.Path(p).name for p in got['written']], ['piece_flux.nc'])
        self.assertEqual(self.programs(), ['piece_flux.nc'])
        self.w.canvas.doc.source_path = 'CON.dxf'
        got = self.call('cam_write_program')
        self.assertEqual([pathlib.Path(p).name for p in got['written']], ['VectorDrive.nc'], 'repli')

    def test_program_groups_all_or_nothing(self):
        from vectordrive.cam import post
        self.add()
        mode = {'b': 'bloquant'}

        def write(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None):
            if stem.endswith('_b') and mode['b'] == 'vide':
                return post.PostResult('', ['export refusé : essai'], '.nc')
            res = _posts.write(toolpaths, setup, title=title, machine=machine, stem=stem, box_mm=box_mm)
            if stem.endswith('_b'):
                res.warnings = ['BLOQUANT : groupe b essai']
            return res
        with _posts.registered('essai1', fn=write), \
                mock.patch.object(post, 'program_groups', side_effect=lambda tps, *a, **k: [('a', tps), ('b', tps)]):
            self.assertIn('groupe b essai', self.refused('cam_write_program', name='Groupes'))
            self.assertEqual(self.programs(), [], 'aucun groupe écrit')
            mode['b'] = 'vide'
            self.assertIn('no file for b', self.refused('cam_write_program', name='Groupes'))
            self.assertEqual(self.programs(), [], 'pas de programme partiel')

    def test_names_that_do_not_follow_the_stem(self):
        from vectordrive.cam import post
        self.add()
        calls = []

        def write(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None):
            calls.append(stem)
            res = _posts.write(toolpaths, setup, title=title, machine=machine, stem=stem, box_mm=box_mm)
            return post.PostResult(res.text, [], '.nc', files=[('fixe.nc', res.text)])
        with _posts.registered('essai1', fn=write):
            self.call('cam_write_program')
            calls.clear()
            why = self.refused('cam_write_program')
        self.assertIn('names its files itself', why)
        self.assertLessEqual(len(calls), 3, 'deux essais de nom, pas 50')
        self.assertEqual(self.programs(), ['fixe.nc'])

    def test_cancelled_check_is_said(self):
        from vectordrive.ui import progress
        self.add()
        real = progress.run

        def run(parent, title, fn, *a, **k):
            if title == 'Contrôle du programme écrit':
                raise progress.Cancelled()
            return real(parent, title, fn, *a, **k)
        with mock.patch.object(progress, 'run', side_effect=run):
            got = self.call('cam_write_program', name='Annulé')
        self.assertTrue(any('cancelled' in w for w in got['warnings']), got['warnings'])
        self.assertEqual(self.programs(), ['Annulé.nc'])

    def test_tests_never_write_in_the_user_data(self):
        self.assertTrue(os.environ.get('VECTORDRIVE_ASSISTANT_DIR'))
        from vectordrive.portable import data_dir
        self.assertNotEqual(self.T.copies_dir(self.w.settings), data_dir() / 'assistant' / 'copies')


if __name__ == '__main__':
    unittest.main()
