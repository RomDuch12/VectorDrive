"""Round ddevis (24/12 : « invest debug improve ») — devis, BAT, variables et assistant menés jusqu'au bout : adresse d'un
autre client, cartouche corrigé après un mail, noms de fichiers, options du PDF, fermeture pendant une écriture,
demande arrêtée et réponse vide (service local, sans réseau)."""
import http.server
import json
import os
import pathlib
import re
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'ddevis.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.agent import chat as C  # noqa: E402
from vectordrive.core import geom as G, variables as V  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import proof, quote_page as QP  # noqa: E402
from vectordrive.plugins import REGISTRY  # noqa: E402

QUOTE = {'client': 'Client A', 'client_info': '1 rue A', 'client_logo': 'a.png',
         'lignes': [{'designation': 'Plaque', 'quantite': 1, 'total': 10}]}


def square() -> Shape:
    return Shape(path=G.Path([G.rect(0, 0, 40, 20)]))


def drawing(**fields) -> Document:
    doc = Document()
    doc.active_layer.items.append(square())
    if fields:
        doc.extra[QP.DOC_KEY] = {k: fields.get(k, '') for k in QP.DOC_FIELDS}
    return doc


class WithQuote(unittest.TestCase):
    """Un module qui donne `quote`, le seul le temps d'un essai."""
    quote = QUOTE

    def setUp(self):
        self.calls = []
        fn = lambda d, e, i: (self.calls.append(1), json.loads(json.dumps(self.quote)))[1]  # noqa: E731
        p = mock.patch.object(REGISTRY, 'quotes', [fn])
        p.start()
        self.addCleanup(p.stop)


class ClientAddress(WithQuote):
    def test_address_of_another_client_is_not_written(self):
        for doc, info in ((drawing(), proof.ProofInfo(client='Client B')), (drawing(client='Client B'), None)):
            d = QP.quote_for(doc, info)
            self.assertEqual((d['client'], d['client_info'], d['client_logo']), ('Client B', '', ''))

    def test_same_client_keeps_its_address(self):
        for name in ('', 'Client A', 'client  a'):
            self.assertEqual(QP.quote_for(drawing(), proof.ProofInfo(client=name))['client_info'], '1 rue A')

    def test_window_follows_the_client(self):
        from vectordrive.ui.quote_page_dialog import open_quote_page
        dlg = open_quote_page(None, QUOTE, exec_dialog=False, doc=drawing(client='Client B'))
        self.assertEqual((dlg.data()['client_info'], dlg.data()['client_logo']), ('', ''))
        dlg = open_quote_page(None, QUOTE, exec_dialog=False, doc=drawing())
        dlg.client.setEditText('Client Z')
        self.assertEqual(dlg.data()['client_info'], '')
        dlg.client.setEditText('Client A')                                  # son nom de nouveau : son adresse aussi
        self.assertEqual(dlg.data()['client_info'], '1 rue A')
        dlg.client_info.setPlainText('2 rue tapée')                         # tapée : elle reste
        dlg.client.setEditText('Client Y')
        self.assertEqual(dlg.data()['client_info'], '2 rue tapée')


class TitleBlock(WithQuote):
    """Un brouillon fait d'après un mail écrit le client dans le BAT et dans le devis."""

    def draft(self) -> Document:
        doc = drawing(client='Dupond', reference='R1')
        doc.extra[proof.DOC_KEY] = {'client': 'Dupond', 'reference': 'R1'}
        return doc

    def test_corrected_title_block_wins(self):
        doc, info = self.draft(), proof.ProofInfo(client='Dupont', reference='R2')
        d = QP.quote_for(doc, info)
        self.assertEqual((d['client'], d['reference']), ('Dupont', 'R2'))
        self.assertTrue(QP.follow_bat(doc, info))                           # le BAT validé
        proof.keep_doc_fields(doc, info)
        self.assertEqual(QP.quote_for(doc, info)['client'], 'Dupont')

    def test_value_typed_for_the_quote_stays(self):
        doc = self.draft()
        doc.extra[QP.DOC_KEY]['client'] = 'Siège'                           # autre que le BAT : voulu
        info = proof.ProofInfo(client='Dupont')
        self.assertEqual(QP.quote_for(doc, info)['client'], 'Siège')
        self.assertFalse(QP.follow_bat(doc, info) and QP.doc_fields(doc)['client'] != 'Siège')

    def test_quote_window_reopened_follows(self):
        from vectordrive.ui.batdialog import BatDialog
        dlg = BatDialog(None, drawing(), proof.ProofInfo(client='Client A', reference='R1', quote_page=True))
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.quote_layout(exec_dialog=False).data()['client'], 'Client A')
        n = len(self.calls)
        dlg.edits['client'].setText('Client B')
        dlg.edits['reference'].setText('R2')
        d = dlg.quote_layout(exec_dialog=False).data()
        self.assertEqual((d['client'], d['reference'], d['client_info']), ('Client B', 'R2', ''))
        self.assertEqual(len(self.calls), n)                                # sans refaire le devis


class PageContent(unittest.TestCase):
    def test_same_option_twice_has_two_fields(self):
        line = {'designation': 'x', 'quantite': 1, 'total': 1, 'option': {'cle': 'pol', 'libelle': 'Polissage',
                                                                          'total': 5}}
        for n in (2, 60):                                                   # une page, puis des pages de suite
            out = pathlib.Path(tempfile.mkdtemp()) / 'd.pdf'
            page = QP.write(out, {'lignes': [json.loads(json.dumps(line)) for _ in range(n)]})
            names = [f['nom'] for pg in [page, *page.suite] for f in pg.fields]
            self.assertEqual(len(names), n)
            self.assertEqual(len(set(names)), n)
            self.assertEqual(names[0], 'option_pol')
            found = re.findall(rb'/T\s*\((option_[^)]*)\)', out.read_bytes())
            self.assertEqual(sorted(x.decode() for x in found), sorted(names))

    def test_no_break_spaces_in_numbers(self):
        for blank in (' ', '\u00a0', '\u202f', '\u2009'):
            self.assertEqual(QP.line_total({'total': f'1{blank}234,50'}), 1234.5)

    def test_file_word(self):
        self.assertEqual(QP.file_word('26/123'), '26-123')
        self.assertEqual(QP.file_word('a\\b:c?'), 'a-b c')
        self.assertEqual(QP.file_word('R 12.5 é'), 'R 12.5 é')


class Columns(unittest.TestCase):
    def test_columns_of_the_same_name_are_all_kept(self):
        t = V.parse_data('Nom;Nom;Nom 2\na;b;c\n')
        self.assertEqual(len(set(t.names)), 3)
        self.assertEqual(t.names[0], 'Nom')
        self.assertEqual(t.names[2], 'Nom 2')
        self.assertEqual(list(t.row(0).values()), ['a', 'b', 'c'])


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.canvas.doc.active_layer.items.append(square())
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(self.end)
        for name in ('critical', 'question'):
            p = mock.patch.object(QMessageBox, name, lambda *a, **k: QMessageBox.StandardButton.Yes)
            p.start()
            self.addCleanup(p.stop)

    def end(self):
        self.w.modified = False
        self.w.close()

    def test_reference_with_a_slash(self):
        from vectordrive.ui.mailcraft_dialog import bat_file
        info = proof.ProofInfo(reference='26/123', after_pdf='rien')
        self.w._remember_dir('bat', str(self.dir / 'x.pdf'))
        got = bat_file(self.w, info)
        self.assertEqual(pathlib.Path(got), self.dir / 'BAT 26-123 n1.pdf')
        self.assertTrue(pathlib.Path(got).is_file())
        asked = []
        with mock.patch.object(QFileDialog, 'getSaveFileName', lambda *a, **k: (asked.append(a[2]), ('', ''))[1]):
            self.w._proof_ready(info)
        self.assertEqual(pathlib.Path(asked[0]), self.dir / 'BAT 26-123 n1 (2).pdf')      # celui d'avant est vu

    def test_closing_waits_for_the_file(self):
        self.w.show()
        real, closed = proof.pdf_bytes, []
        out = self.dir / 'long.pdf'

        def slow(*a, **k):
            time.sleep(0.8)
            return real(*a, **k)
        QTimer.singleShot(150, lambda: closed.append(self.w.close()))
        with mock.patch.object(proof, 'pdf_bytes', slow):
            self.w.write_proof(str(out), proof.ProofInfo(after_pdf='rien'))
        self.assertTrue(out.is_file())
        self.assertEqual(closed, [False])
        end = time.monotonic() + 10
        while self.w.isVisible() and time.monotonic() < end:                # puis la fenêtre se ferme d'elle-même
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
            time.sleep(0.01)
        self.assertFalse(self.w.isVisible())


class Service(http.server.BaseHTTPRequestHandler):
    """Un service du format « chat completions » sur ce poste, aussi strict que le vrai."""
    script: list = []
    seen: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.seen.append(body)
        bad = any(m['role'] == 'assistant' and not m.get('content') and not m.get('tool_calls') for m in body['messages'])
        text = self.script.pop(0) if self.script else 'fin'
        raw = json.dumps({'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}]}).encode()
        self.send_response(400 if bad else 200)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class NoTools:
    def specs(self):
        return []


class Assistant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Service)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        Service.script[:], Service.seen[:] = [], []
        self.conv = C.Conversation('mistral', 'm', 'k', NoTools(),
                                   url=f'http://127.0.0.1:{self.srv.server_port}/v1/chat/completions')

    def stopped(self, text):
        turn = self.conv.before_turn
        self.conv.before_turn = lambda m: (self.conv.stop(), self.conv.check())
        with self.assertRaises(C.Stopped):
            self.conv.send(text)
        self.conv.before_turn = turn

    def said(self) -> list:
        return [m['content'] for m in Service.seen[-1]['messages'] if m['role'] == 'user']

    def test_stopped_request_is_not_done_with_the_next(self):
        self.stopped('efface tout')
        self.conv.send('quelle heure ?')
        self.assertEqual(self.said(), ['quelle heure ?'])
        self.stopped('efface tout')                                         # dans une discussion commencée
        self.conv.send('et demain ?')
        self.assertEqual(self.said(), ['quelle heure ?', 'et demain ?'])

    def test_empty_answer_does_not_block(self):
        Service.script[:] = ['']
        self.assertEqual(self.conv.send('bonjour'), '')
        self.assertEqual(self.conv.send('encore'), 'fin')

    def test_claude_stopped_after_a_failure(self):
        conv = C.Conversation('anthropic', 'm', 'k', NoTools(), client=object())
        b = conv._backend
        b.messages = [{'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'a', 'content': []}]}]
        with mock.patch.object(b, '_turn', side_effect=C.Stopped), self.assertRaises(C.Stopped):
            b.send('efface tout')
        self.assertEqual([p['type'] for p in b.messages[0]['content']], ['tool_result'])

    def test_claude_empty_answer(self):
        conv = C.Conversation('anthropic', 'm', 'k', NoTools(), client=object())
        msg = mock.Mock(content=[], stop_reason='end_turn')
        with mock.patch.object(conv._backend, '_turn', return_value=msg):
            conv.send('bonjour')
        self.assertTrue(conv._backend.messages[-1]['content'])


if __name__ == '__main__':
    unittest.main()
