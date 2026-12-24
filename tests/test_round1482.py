"""Round rchoix (réponse du 24/12) — l'assistant cherche un outil dans la bibliothèque, le copie tel quel dans le dessin et
dit lequel ; si rien ne convient, il en crée un, broche et avances vides : aucun programme ne s'écrit avant que
l'utilisateur ne les ait données. Bibliothèque inventée, service d'IA local, aucun réseau."""
import http.server
import json
import os
import pathlib
import shutil
import tempfile
import threading
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rchoix.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from tests import _posts  # noqa: E402
from vectordrive.agent.protocol import ToolError  # noqa: E402
from vectordrive.cam import model, preflight, toollib  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.plugins import REGISTRY  # noqa: E402

NEW = ('cam_library_search', 'cam_copy_library_tool', 'cam_create_tool')


def library() -> list:
    return [model.CamTool(name='Fraise deux', diameter=2.0, flutes=2, cut_length=6.0, number=12, ref='REF-2', vendor='Alpha',
                          spindle=31000.0, feed=870.0, plunge=210.0, step_down=0.35, folder='Atelier/Fraises',
                          geometry={'D2': 6.0}, notes='à garder'),
            model.CamTool(name='Pointe étroite', kind='conique', diameter=6.0, angle=30.0, tip=0.2, cut_length=8.0, number=3),
            model.CamTool(name='Fraise réservée', diameter=2.0, cut_length=4.0, number=5, machines=['autre'])]


class Base(unittest.TestCase):

    def setUp(self):
        from vectordrive.agent.tools import ToolSet
        from vectordrive.ui.main_window import MainWindow
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = self.dir / 'tools.json'
        toollib.save(library(), self.file)
        self.bytes = self.file.read_bytes()
        greffon = [model.CamTool(name='Foret trois', kind='foret', diameter=3.0, cut_length=20.0, number=7, id='')]
        post = _posts.registered('essai')
        post.__enter__()
        self.addCleanup(post.__exit__, None, None, None)
        for p in (mock.patch.object(toollib, 'default_path', lambda: self.file),
                  mock.patch.dict(REGISTRY.tool_libraries, {'Greffon': lambda: [model.CamTool.from_dict(
                      dict(t.to_dict(), id='')) for t in greffon]}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.w = MainWindow()
        self.addCleanup(self.close)
        self.cam = self.w.cam_panel
        self.cam._fill_posts()
        s = self.cam.setup()
        s.post = 'essai'
        self.cam.save(s)
        self.ts = ToolSet(self.w, extended=True)
        for n in NEW:
            self.assertIn(n, self.ts.names(), 'avant : l’assistant ne voyait que les outils du dessin')
        self.sh = Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0)
        self.w.canvas.doc.add(self.sh)

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def call(self, tool, **args):
        return json.loads(self.ts.call(tool, args)[0]['text'])

    def refused(self, tool, **args) -> str:
        steps, tools = len(self.w._undo), len(self.cam.setup().tools)
        with self.assertRaises(ToolError) as cm:
            self.ts.call(tool, args)
        self.assertEqual((len(self.w._undo), len(self.cam.setup().tools)), (steps, tools), 'un refus ne change rien')
        return str(cm.exception)

    def new_tool(self, **kw):
        return self.call('cam_create_tool', **{**dict(name='Fraise de 1,7', kind='fraise', diameter=1.7, cut_length=5.0,
                                                      flutes=2), **kw})

    def operation(self, tid):
        return self.call('cam_add_operation', preset='decoupe', ids=[self.sh.id], tool_id=tid)['operation']


class Search(Base):

    def test_criteria(self):
        got = self.call('cam_library_search', kind='fraise', diameter_min=1.9, diameter_max=2.1)
        self.assertEqual([t['name'] for t in got['tools']], ['Fraise deux'])
        self.assertEqual(got['reserved_for_other_machines'], 1)
        self.assertEqual((got['tools'][0]['feed'], got['tools'][0]['library']), (870.0, 'Mes outils'))
        self.assertEqual(self.call('cam_library_search', kind='fraise', all_machines=True)['found'], 2)
        self.assertEqual([t['name'] for t in self.call('cam_library_search', text='etroite pointe')['tools']],
                         ['Pointe étroite'], 'sans accents, mots dans le désordre')
        self.assertEqual([t['library'] for t in self.call('cam_library_search', kind='foret')['tools']], ['Greffon'])
        self.assertEqual(self.call('cam_library_search', angle=30, cut_length_min=9)['found'], 0)
        self.assertEqual(len(self.call('cam_library_search', limit=1)['tools']), 1)
        self.assertIn('kind', self.refused('cam_library_search', kind='perceuse'))
        self.assertEqual(self.cam.setup().tools, [])
        self.assertEqual(self.file.read_bytes(), self.bytes)

    def test_unreadable_library_is_said(self):
        self.file.write_text('{abîmé', encoding='utf-8')
        self.assertIn('could not be read', self.call('cam_library_search')['warning'])

    def test_request_keeps_the_cam_tools(self):
        from vectordrive.agent import framing
        for text in ('crée un foret de 3', 'cherche dans la bibliothèque'):
            self.assertNotIn('cam', framing.tools_without(framing.analyse(text)), text)


class Copy(Base):

    def test_copied_as_it_is(self):
        key = self.call('cam_library_search', text='REF-2')['tools'][0]['key']
        steps = len(self.w._undo)
        got = self.call('cam_copy_library_tool', key=key)
        self.assertEqual(len(self.w._undo), steps + 1)
        t, = self.cam.setup().tools
        want = library()[0].to_dict()
        self.assertEqual({k: v for k, v in t.to_dict().items() if k not in ('id', 'folder')},
                         {k: v for k, v in want.items() if k not in ('id', 'folder')})
        self.assertEqual((got['tool_id'], got['name'], got['library'], got['folder']),
                         (t.id, 'Fraise deux', 'Mes outils', 'Atelier/Fraises'))
        self.assertEqual(self.file.read_bytes(), self.bytes, 'la bibliothèque n’est pas touchée')
        again = self.call('cam_copy_library_tool', key=key)              # déjà là : pas deux fois, pas de pas
        self.assertEqual((again['copied'], again['tool_id'], len(self.cam.setup().tools)), (False, t.id, 1))
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.assertEqual(self.cam.setup().tools, [], 'un seul Ctrl+Z')

    def test_number_taken_and_plugin_tool(self):
        s = self.cam.setup()
        s.tools.append(model.CamTool(name='Déjà', number=7))
        self.cam.save(s)
        key = self.call('cam_library_search', kind='foret')['tools'][0]['key']     # (sans identifiant stable)
        got = self.call('cam_copy_library_tool', key=key)
        self.assertEqual((got['number'], got['library']), (8, 'Greffon'))
        self.assertIn('T7', got['note'])
        self.assertIn('no library tool', self.refused('cam_copy_library_tool', key='rien'))

    def test_changed_since_the_search(self):
        key = self.call('cam_library_search', text='REF-2')['tools'][0]['key']
        mine = library()
        mine[0].feed = 5.0
        toollib.save(mine, self.file)
        self.assertIn('search again', self.refused('cam_copy_library_tool', key=key))

    def test_values_missing_in_the_library_are_said(self):
        mine = library()
        mine[0].plunge = 0.0
        toollib.save(mine, self.file)
        key = self.call('cam_library_search', text='REF-2')['tools'][0]['key']
        self.assertEqual(self.call('cam_copy_library_tool', key=key)['empty_in_the_library'], ['plunge'])
        self.assertEqual(self.cam.setup().tools[0].plunge, 0.0)


class Create(Base):

    def fill(self, **kw):
        s = self.cam.setup()
        for k, v in (kw or dict(spindle=20000.0, feed=500.0, plunge=150.0)).items():
            setattr(s.tools[0], k, v)
        self.cam.save(s)

    def test_created_empty_in_one_step(self):
        steps = len(self.w._undo)
        got = self.new_tool()
        t, = self.cam.setup().tools
        self.assertEqual((t.spindle, t.feed, t.plunge, t.diameter, t.cut_length, t.flutes), (0, 0, 0, 1.7, 5.0, 2))
        self.assertEqual(got['to_fill_by_the_user'], ['spindle', 'feed', 'plunge'])
        self.assertIn('step_down', got['defaults_to_check'])
        self.assertEqual(self.call('cam_tools')['tools'][0]['to_fill_by_the_user'], ['spindle', 'feed', 'plunge'])
        self.assertEqual(self.file.read_bytes(), self.bytes)
        self.assertEqual(len(self.w._undo), steps + 1)
        self.w.undo()
        self.assertEqual(self.cam.setup().tools, [])

    def test_refusals(self):
        self.assertIn('unknown argument', self.refused('cam_create_tool', name='A', kind='fraise', diameter=1,
                                                       cut_length=2, feed=500))
        for kw, said in ((dict(kind='conique'), 'angle'), (dict(kind='conique', angle=30, tip=2), 'tip'),
                         (dict(kind='laser'), 'kind'), (dict(diameter=0), 'diameter'), (dict(diameter=9999), 'at most'),
                         (dict(tip=0.1), 'no meaning'), (dict(corner_radius=1.0), 'half'), (dict(name=' '), 'name')):
            args = {**dict(name='A', kind='fraise', diameter=1.0, cut_length=2.0), **kw}
            self.assertIn(said, self.refused('cam_create_tool', **args), kw)
        self.new_tool()
        self.assertIn('already has', self.refused('cam_create_tool', name='fraise de 1.7', kind='fraise', diameter=1.7,
                                                  cut_length=5))

    def test_similar_library_tool_is_said(self):
        got = self.new_tool(name='Autre', diameter=2.0)
        self.assertIn('Fraise deux', [t['name'] for t in got['similar_in_the_library']])

    def test_assistant_cannot_give_the_speeds(self):
        tid = self.new_tool()['tool_id']
        self.assertIn('filled by the user', self.refused('cam_add_operation', preset='decoupe', ids=[self.sh.id],
                                                         tool_id=tid, settings={'feed': 900.0}))
        op = self.operation(tid)
        self.assertIn('filled by the user', self.refused('cam_edit_operation', id=op['id'], settings={'spindle': 9000.0}))
        self.assertEqual(self.call('cam_edit_operation', id=op['id'], settings={'depth': 1.5})['operation']['depth'], 1.5)
        got = self.call('cam_add_operation', preset='decoupe', ids=[self.sh.id], settings={'feed': 900.0, 'depth': 2.0})
        o = next(x for x in self.cam.setup().operations if x.id == got['operation']['id'])    # l'outil pris d'office
        self.assertEqual((o.tool_id, o.feed, o.depth, len(got['not_applied'])), (tid, 0.0, 2.0, 1))

    def test_nothing_is_written_until_filled(self):
        from vectordrive.cam import post
        op = self.operation(self.new_tool()['tool_id'])
        self.assertTrue(op['computed'], 'le parcours se calcule et se voit')
        s = self.cam.setup()
        tps = self.cam.toolpaths
        for by_op in (0.0, 700.0):                       # une avance donnée dans l'opération n'y change rien
            s.operations[0].feed = by_op
            res = post.run('essai', tps, s)
            self.assertEqual((res.files, res.text), ([], ''))
            self.assertIn('broche, avance, plongée', res.warnings[0])
            self.assertTrue(any('fiche de l’outil' in t for t in preflight.safety(self.w.canvas.doc, s, tps)))
            self.assertTrue(any('fiche de l’outil' in t for t in preflight.inspect(self.w.canvas.doc, s, tps).blocking()))
        got = self.call('cam_program', check=True)
        self.assertFalse(got['would_be_written'])
        self.assertIn('broche, avance, plongée', got['blocking'][0])
        self.assertEqual(self.call('cam_program')['files'], [])
        self.assertIn('NOT written', self.refused('cam_write_program', name='essai'))
        self.fill(spindle=20000.0, feed=500.0)           # à moitié rempli : toujours non
        self.assertIn('(plongée)', self.call('cam_program', check=True, recompute=True)['blocking'][0])
        self.fill()
        self.assertTrue(self.cam.outdated(), 'le parcours d’avant est à refaire')
        got = self.call('cam_program', check=True, recompute=True)
        self.assertFalse(any('fiche de l’outil' in t for t in got['blocking']))
        self.assertTrue(self.call('cam_program')['files'])

    def test_panel_writes_nothing(self):
        self.operation(self.new_tool()['tool_id'])
        said = []
        ask = types.SimpleNamespace(warn=lambda t, x: said.append(x), inform=lambda t, x: said.append(x),
                                    nothing=lambda: said.append(''), retouch=None, work=lambda _t, fn: fn())
        for checked in (True, False):                    # la vérification coupée n'y change rien
            self.w.settings.setValue('fao/verifier', checked)
            self.addCleanup(self.w.settings.remove, 'fao/verifier')
            self.assertIsNone(self.cam._post_prepare(ask))
            self.assertIn('broche, avance, plongée', said.pop())

    def test_shown_to_fill(self):
        from vectordrive.ui.cam_panel import FieldsDialog
        from vectordrive.ui.tool_sheet import DOC, ToolSheet
        self.operation(self.new_tool()['tool_id'])
        self.assertEqual(self.cam.tools.item(0, 4).text(), 'à remplir')
        self.assertTrue(self.cam.ops.item(0, 0).text().startswith('⚠'))
        self.assertIn('broche, avance, plongée', self.cam.ops.item(0, 0).toolTip())
        s = self.cam.setup()
        dlg = FieldsDialog(self.cam, 'Outil', s.tools[0])
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.widgets['feed'].text(), 'à remplir')
        dlg.apply()                                      # validé sans rien remplir : toujours vide
        self.assertEqual(model.to_fill(s.tools[0]), ['spindle', 'feed', 'plunge'])
        sheet = ToolSheet()
        self.addCleanup(sheet.deleteLater)
        sheet.show_tool(s.tools[0], DOC)
        self.assertEqual(sheet.w['spindle'].text(), 'à remplir')
        dlg.widgets['feed'].setValue(400.0)
        dlg.apply()
        self.assertEqual(model.to_fill(s.tools[0]), ['spindle', 'plunge'])
        self.cam.save(s)
        self.assertEqual(self.cam.tools.item(0, 4).text(), '400')
        sheet.show_tool(s.tools[0], DOC)
        self.assertNotEqual(sheet.w['feed'].text(), 'à remplir')

    def test_kept_with_the_drawing(self):
        self.call('cam_create_tool', name='Lame', kind='couteau', diameter=1.0, cut_length=2.0, tip=0.25)
        t = model.CamTool.from_dict(json.loads(json.dumps(self.cam.setup().tools[0].to_dict())))
        self.assertEqual(model.to_fill(t), ['feed', 'plunge'], 'un couteau ne tourne pas')
        self.assertEqual(model.to_fill(model.CamTool(feed=0.0)), [], 'un outil d’avant n’est pas touché')


class Service(http.server.BaseHTTPRequestHandler):
    """Le faux service « chat completions » : cherche, copie ce qu'il a trouvé, puis dit lequel."""
    seen: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.seen.append(body)
        got = [m['content'] for m in body['messages'] if m['role'] == 'tool']
        if not got:
            call = ('cam_library_search', {'kind': 'fraise', 'diameter_max': 2})
        elif len(got) == 1:
            call = ('cam_copy_library_tool', {'key': json.loads(got[0])['tools'][0]['key']})
        else:
            call = None
        msg = {'content': 'Outil choisi : ' + json.loads(got[1])['name']} if call is None else {
            'content': '', 'tool_calls': [{'id': f'a{len(got)}', 'type': 'function', 'function': {
                'name': call[0], 'arguments': json.dumps(call[1])}}]}
        raw = json.dumps({'choices': [{'message': msg, 'finish_reason': 'stop'}]}).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class Conversation(Base):

    def test_whole_request_with_the_local_service(self):
        from vectordrive.agent import chat
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Service)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        conv = chat.Conversation('mistral', 'm', 'k', self.ts,
                                 url=f'http://127.0.0.1:{srv.server_port}/v1/chat/completions')
        self.assertEqual(conv.send('mets une fraise de 2 de la bibliothèque').strip(), 'Outil choisi : Fraise deux')
        self.assertEqual([t.name for t in self.cam.setup().tools], ['Fraise deux'])
        names = [t['function']['name'] for t in Service.seen[0]['tools']]
        self.assertTrue(set(NEW) <= set(names))
        self.w.undo()
        self.assertEqual(self.cam.setup().tools, [])


if __name__ == '__main__':
    unittest.main()
