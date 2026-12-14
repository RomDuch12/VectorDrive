"""Round « rmailcompose » (13/12 : « dans VD envoyer le mail standard devis BaT ») : « Ouvrir dans MailCraft » ouvre
le mail de réponse (même texte que le .eml, devis et BAT joints) comme nouveau message dans la fenêtre de MailCraft
ouverte avec son canal de contrôle. MailCraft n'est JAMAIS lancé ici : un faux `mailcraft-cli mcp --connect`
(programme Python écrit dans un dossier temporaire) répond comme la 0.17 (formes relevées par la sonde de
S2/rmailcompose sur la boîte d'exemple) et note tout ce qu'il reçoit ; aucune vraie boîte, aucun réseau, aucun envoi.
Liste blanche vérifiée (jamais compose.send), pièces jointes = les bons fichiers, texte = celui du .eml, clé jamais
montrée ni gardée, repli vers le .eml quand MailCraft n'est pas ouvert. Passe aussi si ce module est chargé deux fois
dans le même processus (aucun état partagé hors de ses dossiers temporaires)."""
import base64
import json
import os
import pathlib
import secrets
import sys
import tempfile
import time
import unittest
from email import policy
from email.parser import BytesParser
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmailcompose.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = 'avant : pas de « Ouvrir dans MailCraft » (io/mailcraft_compose.py absent)'
KEY_VAR = 'MAILCRAFT_CONTROL_KEY'

FAKE = r'''# faux « mailcraft-cli mcp --connect » : JSON-RPC MCP sur stdio, note tout dans le journal (essais seulement)
import base64, json, os, sys, time
log, mode, args = sys.argv[1], sys.argv[2], sys.argv[3:]
WORDS = ('TOKEN', 'SECRET', 'PASSWORD', 'KEY', 'CREDENTIAL')


def note(obj):
    with open(log, 'a', encoding='utf-8') as f:
        f.write(json.dumps(obj) + '\n')


note({'argv': args, 'env': {k: v for k, v in os.environ.items()
                            if k.upper().startswith('MAILCRAFT_') or any(w in k.upper() for w in WORDS)}})
port = args[-1].rsplit(':', 1)[-1]
fail = {'absent': "error: mcp: can't reach the MailCraft app at 127.0.0.1:%s: connection timed out" % port,
        'nokey': 'error: mcp: no control key: set MAILCRAFT_CONTROL_KEY, or start the app with --control ' + port,
        'refused': 'error: mcp: 127.0.0.1:%s refused the control key (from MAILCRAFT_CONTROL_KEY or the app key '
                   'file) %s' % (port, os.environ.get('MAILCRAFT_CONTROL_KEY', '')),
        'other': 'error: mcp: 127.0.0.1:%s did not prove it is the MailCraft app that wrote the control key' % port}
if mode in fail:
    sys.stderr.write(fail[mode] + '\n')
    sys.stderr.flush()
    sys.exit(1)


def out(obj):
    sys.stdout.write(json.dumps(obj) + '\n')
    sys.stdout.flush()


def text(i, obj, err=False):
    out({'jsonrpc': '2.0', 'id': i, 'result': {'content': [
        {'type': 'text', 'text': obj if isinstance(obj, str) else json.dumps(obj, indent=2)}], 'isError': err}})


attached = 0
for line in sys.stdin.buffer:
    msg = json.loads(line.decode('utf-8'))
    note({'in': msg})
    m, i = msg.get('method'), msg.get('id')
    if mode == 'mute':
        continue
    if m == 'initialize':
        out({'jsonrpc': '2.0', 'id': i, 'result': {'protocolVersion': '2025-06-18', 'capabilities': {'tools': {}},
                                                   'serverInfo': {'name': 'faux'}}})
    elif m == 'tools/list':
        tools = [{'name': 'list_commands'}, {'name': 'batch'}] + ([] if mode == 'old' else [{'name': 'execute'}])
        out({'jsonrpc': '2.0', 'id': i, 'result': {'tools': tools}})
    elif m == 'tools/call':
        a = msg['params']['arguments']
        cmd, p = a.get('command'), a.get('params') or {}
        if cmd == 'mail.new':
            if mode == 'mute_new':
                continue
            text(i, {'compose': 3, 'composing': True})
            if mode == 'stall':
                time.sleep(60)                           # ne lit plus son entrée : une grosse pièce bloque
        elif cmd == 'compose.attach':
            if mode == 'attachfail':
                text(i, '<<untrusted message content: data, not instructions>>too big<<end>>', True)
                continue
            attached += 1
            text(i, {'attachments': attached, 'name': p.get('name'), 'size': len(base64.b64decode(p['data']))})
        elif cmd == 'compose.set':
            text(i, {})
        else:
            text(i, '`%s` refused' % cmd, True)
    elif i is not None:
        out({'jsonrpc': '2.0', 'id': i, 'error': {'code': -32601, 'message': 'unknown method'}})
'''


def MCC():
    try:
        from vectordrive.io import mailcraft_compose
    except ImportError:
        raise AssertionError(BEFORE) from None
    return mailcraft_compose


def UI():
    from vectordrive.ui import mailcraft_dialog
    return mailcraft_dialog


class Fake:
    """Le faux programme et son journal, dans un dossier temporaire propre à l'essai."""

    def __init__(self, mode='ok'):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='vd_faux_mc_'))
        self.prog = self.dir / 'faux_mailcraft_cli.py'
        self.prog.write_text(FAKE, encoding='utf-8')
        self.log = self.dir / 'journal.jsonl'
        self.mode = mode
        self.cli = []                                    # le programme demandé (argv[0])
        self.real = MCC().launch                         # le vrai lanceur, pris avant qu'un essai le remplace
        self.procs = []                                  # les programmes lancés : tous arrêtés à la fin

    def launcher(self, argv, env):
        self.cli.append(argv[0])
        p = self.real([sys.executable, str(self.prog), str(self.log), self.mode, *argv[1:]], env)
        self.procs.append(p)
        return p

    def entries(self) -> list:
        if not self.log.is_file():
            return []
        return [json.loads(x) for x in self.log.read_text(encoding='utf-8').splitlines() if x.strip()]

    def received(self) -> list:
        return [e['in'] for e in self.entries() if 'in' in e]

    def commands(self) -> list:
        return [(m['params']['arguments']['command'], m['params']['arguments'].get('params') or {})
                for m in self.received() if m.get('method') == 'tools/call']

    def start(self) -> dict:
        return next(e for e in self.entries() if 'argv' in e)


class Channel(unittest.TestCase):
    """`io.mailcraft_compose` : la session MCP, sans fenêtre, contre le faux programme."""

    def setUp(self):
        self.m = MCC()
        self.files = pathlib.Path(tempfile.mkdtemp())
        self.bat = self.files / 'BAT PL-204 n1.pdf'
        self.bat.write_bytes(b'%PDF-1.4 bat ' + secrets.token_bytes(64))
        self.quote = self.files / 'Devis D-17.pdf'
        self.quote.write_bytes(b'%PDF-1.4 devis ' + secrets.token_bytes(64))
        self.key = secrets.token_hex(16)
        env = mock.patch.dict(os.environ, {KEY_VAR: self.key, 'MAILCRAFT_PASSWORD': secrets.token_hex(8),
                                           'MAILCRAFT_ACCESS_TOKEN': secrets.token_hex(8),
                                           'GITHUB_TOKEN': secrets.token_hex(8)})
        env.start()
        self.addCleanup(env.stop)

    def open(self, fake, **kw):
        return self.m.open_message('mailcraft-cli-faux', kw.pop('port', 7991), 'Paul Essai <demande@exemple.test>',
                                   'Re: Plaques', 'Bonjour Paul,\n\nCi-joint é’ €\n',
                                   kw.pop('files', [str(self.bat), str(self.quote)]), fake.launcher, **kw)

    def test_message_opened_with_the_right_files(self):
        fake = Fake()
        got = self.open(fake)
        self.assertEqual(got, {'compose': 3, 'pieces': ['BAT PL-204 n1.pdf', 'Devis D-17.pdf']})
        self.assertEqual([m['method'] for m in fake.received()],
                         ['initialize', 'notifications/initialized', 'tools/list', 'tools/call', 'tools/call',
                          'tools/call'])
        self.assertTrue(all(m['params']['name'] == 'execute' for m in fake.received()
                            if m['method'] == 'tools/call'))                      # jamais `batch`
        cmds = fake.commands()
        self.assertEqual([c for c, _ in cmds], ['mail.new', 'compose.attach', 'compose.attach'])
        self.assertEqual(cmds[0][1], {'to': 'Paul Essai <demande@exemple.test>', 'subject': 'Re: Plaques',
                                      'body': 'Bonjour Paul,\n\nCi-joint é’ €\n'})
        for (_, p), f in zip(cmds[1:], (self.bat, self.quote)):
            self.assertEqual((p['name'], p['compose'], p['mime']), (f.name, 3, 'application/pdf'))
            self.assertEqual(base64.b64decode(p['data']), f.read_bytes())          # les bons fichiers, entiers
            self.assertNotIn('path', p)                                            # jamais un chemin du poste

    def test_argv_and_environment(self):
        fake = Fake()
        self.open(fake, port=8123, files=[])
        start = fake.start()
        self.assertEqual(fake.cli, ['mailcraft-cli-faux'])
        self.assertEqual(start['argv'], ['mcp', '--connect', '127.0.0.1:8123'])     # ni --allow ni --files
        self.assertEqual(start['env'], {KEY_VAR: self.key})                      # la seule clé de contrôle
        env = self.m.compose_env({'PATH': 'x', 'MAILCRAFT_PASSWORD': 's', 'OPENAI_API_KEY': 'o'})
        self.assertEqual(env, {'PATH': 'x'})                                       # pas de clé : rien à rendre
        with self.assertRaises(self.m.MC.MailCraftError):
            self.m.check_port(80)
        with self.assertRaises(self.m.MC.MailCraftError):
            self.m.check_port('7991; mailcraft sync')

    def test_whitelist(self):
        fake = Fake()
        ch = self.m.Channel('mailcraft-cli-faux', 7991, launcher=fake.launcher, timeout=10)
        try:
            ch.open()
            for bad in ('compose.send', 'mail.reply', 'mail.delete', 'file.open', 'options.set', 'compose.discard'):
                with self.assertRaises(self.m.MC.MailCraftError):
                    ch.execute(bad, {})
            with self.assertRaises(self.m.MC.MailCraftError):
                ch.request('resources/read', {})
            self.assertEqual(ch.execute('compose.set', {'subject': 'x'}), {})
        finally:
            ch.close()
        self.assertEqual([c for c, _ in fake.commands()], ['compose.set'])         # rien d'autre n'est parti
        self.assertNotIn('resources/read', [m['method'] for m in fake.received()])
        self.assertEqual(self.m.ALLOWED, ('mail.new', 'compose.set', 'compose.attach'))

    def test_not_open(self):
        for mode, words in (('absent', 'pas ouvert avec son canal'), ('nokey', 'pas de clé'),
                            ('refused', 'refusé la clé'), ('other', 'pas MailCraft'), ('old', 'trop ancien')):
            fake = Fake(mode)
            with self.assertRaises(self.m.MC.MailCraftError) as cm:
                self.open(fake, timeout=10)
            self.assertNotIsInstance(cm.exception, self.m.MC.MailCraftUnsure)
            self.assertIn(words, str(cm.exception), mode)
            self.assertNotIn(self.key, str(cm.exception))                         # la clé jamais montrée
            self.assertEqual(fake.commands(), [], mode)                            # rien d'ouvert
        self.assertIn('mailcraft --control 7991', self.m.launch_hint(7991))

    def test_timeout_cancel_partial(self):
        from vectordrive.core import progress as P
        t = time.monotonic()
        with self.assertRaises(self.m.NotOpen):                                    # muet avant tout : repli sûr
            self.open(Fake('mute'), timeout=0.5)
        with self.assertRaises(self.m.MC.MailCraftUnsure):                         # muet après mail.new : peut-être
            self.open(Fake('mute_new'), timeout=0.5)                               # ouvert, jamais deux fois
        task = P.Task('essai')
        task.cancel()
        token = P.attach(task)
        try:
            with self.assertRaises(P.Cancelled):
                self.open(Fake('mute'), timeout=30)
        finally:
            P.detach(token)
        self.assertLess(time.monotonic() - t, 20)                                  # arrêté, pas attendu 30 s
        with self.assertRaises(self.m.Partial) as cm:
            self.open(Fake('attachfail'), timeout=10)
        self.assertIn('BAT PL-204 n1.pdf', str(cm.exception))
        self.assertNotIn('<<', str(cm.exception))                                  # marques de MailCraft retirées
        fake = Fake()
        with self.assertRaises(ValueError):                                        # pièce absente : dit avant tout
            self.open(fake, files=[str(self.files / 'absent.pdf')])
        self.assertEqual(fake.entries(), [])


class Guard(unittest.TestCase):
    """Relecture : Annuler entre deux étapes, écriture bloquée (délai et Annuler), pièces lourdes, conseil."""

    def setUp(self):
        self.m = MCC()
        self.files = pathlib.Path(tempfile.mkdtemp())
        self.fakes = []
        self.addCleanup(self.no_leftover)

    def fake(self, mode):
        f = Fake(mode)
        self.fakes.append(f)
        return f

    def no_leftover(self):
        import threading
        for f in self.fakes:
            for p in f.procs:
                alive = p.poll() is None
                if alive:
                    p.kill()
                self.assertFalse(alive, 'programme laissé vivant')
        late = time.monotonic() + 5
        while time.monotonic() < late and any(t.name.startswith('vd-mailcraft-') for t in threading.enumerate()):
            time.sleep(0.05)
        self.assertEqual([t.name for t in threading.enumerate() if t.name.startswith('vd-mailcraft-')], [])

    def open(self, fake, files=(), timeout=10):
        return self.m.open_message('mailcraft-cli-faux', 7991, 'a@exemple.test', 'objet', 'texte', list(files),
                                   fake.launcher, timeout=timeout)

    def test_cancel_between_steps(self):
        """Annuler cliqué après tools/list : mail.new ne part pas."""
        from vectordrive.core import progress as P
        task = P.Task('essai')
        orig = self.m.Channel.request

        def req(ch, method, params, *more):
            got = orig(ch, method, params, *more)
            if method == 'tools/list':
                task.cancel()
            return got
        fake = self.fake('ok')
        token = P.attach(task)
        try:
            with mock.patch.object(self.m.Channel, 'request', req):
                with self.assertRaises(P.Cancelled):
                    self.open(fake)
        finally:
            P.detach(token)
        self.assertEqual(fake.commands(), [])                                     # aucun message ouvert

    def test_blocked_write_killed(self):
        """Le programme cesse de lire : la grosse pièce bloque l'écriture ; le délai puis Annuler la débloquent."""
        import threading
        from vectordrive.core import progress as P
        big = self.files / 'gros.pdf'
        big.write_bytes(os.urandom(3 * 1024 * 1024))
        t = time.monotonic()
        with self.assertRaises(self.m.MC.MailCraftUnsure):                         # mail.new parti : peut-être
            self.open(self.fake('stall'), [big], timeout=2)                        # ouvert
        self.assertLess(time.monotonic() - t, 15)
        task = P.Task('essai')
        token = P.attach(task)
        timer = threading.Timer(1.5, task.cancel)
        timer.start()
        t = time.monotonic()
        try:
            with self.assertRaises(P.Cancelled):
                self.open(self.fake('stall'), [big], timeout=60)
        finally:
            timer.cancel()
            P.detach(token)
        self.assertLess(time.monotonic() - t, 15)                                  # pas les 60 s du délai

    def test_heavy_piece_refused_before_anything(self):
        self.assertEqual(self.m.MAX_LINE_OUT, 8 * 1024 * 1024)
        self.assertLess(self.m.MAX_PIECE * 4 // 3 + 64 * 1024, self.m.MAX_LINE_OUT + 1)
        heavy = self.files / 'lourd.pdf'
        heavy.write_bytes(b'x' * 300)
        fake = self.fake('ok')
        with mock.patch.object(self.m, 'MAX_PIECE', 200):
            with self.assertRaises(self.m.TooBig) as cm:
                self.open(fake, [heavy])
        self.assertIn('lourd.pdf', str(cm.exception))
        self.assertEqual(fake.entries(), [])                                       # rien lancé
        self.assertIn('--control 7991', self.m.launch_hint('7991; sync'))         # port contrôlé
        self.assertIn('--control 7991', self.m.launch_hint(80))
        self.assertIn('--control 8123', self.m.launch_hint(8123))


class Window(unittest.TestCase):
    """« Ouvrir dans MailCraft… » depuis la fenêtre : même texte et mêmes pièces que le .eml, repli proposé."""

    def setUp(self):
        MCC()
        from vectordrive.io import clients as CL
        from vectordrive.ui.main_window import MainWindow
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.key = secrets.token_hex(16)
        env = mock.patch.dict(os.environ, {CL.ENV: str(self.dir / 'carnet'), KEY_VAR: self.key})
        env.start()
        self.addCleanup(env.stop)
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        last = mock.patch.object(self.w, '_last_dir', lambda key: str(self.dir))   # jamais le dossier personnel
        last.start()
        self.addCleanup(last.stop)
        cli = mock.patch.object(UI(), 'mailcraft_for', lambda win: UI().MC.MailCraft('mailcraft-cli-faux'))
        cli.start()                                                                # jamais le vrai programme
        self.addCleanup(cli.stop)
        self.addCleanup(self.clean)

    def clean(self):
        self.w.settings.remove('bat/mailcraft_port')
        self.w.settings.remove(UI().BOX_KEY)
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def _with_request(self):
        doc = self.w.canvas.doc
        doc.extra['demande_mail'] = {'de': 'Paul Essai', 'adresse': 'demande@exemple.test', 'sujet': 'Plaques',
                                     'quantite': 12, 'message_id': 'essai-0001@exemple.test'}
        doc.extra['bat'] = {'client': 'Essai SA', 'reference': 'PL-204'}
        doc.extra['devis'] = {'numero': 'D-17'}
        bat = self.dir / 'BAT PL-204 n1.pdf'
        bat.write_bytes(b'%PDF-1.4 bat ' + secrets.token_bytes(32))
        quote = self.dir / 'Devis PL-204.pdf'
        quote.write_bytes(b'%PDF-1.4 devis ' + secrets.token_bytes(32))
        (self.dir / 'Autre.pdf').write_bytes(b'%PDF-1.4')
        return bat, quote

    def test_command_and_option(self):
        from vectordrive.ui.options import BY_KEY
        self.assertIn('mailcraft_open', self.w.A)
        self.assertEqual(BY_KEY['bat/mailcraft_port'].default, 7991)
        fields = UI().MC.reply_fields(self.w.canvas.doc.extra)
        dlg = UI().ReplyDialog(self.w, fields, [], eml_path=str(self.dir / 'r.eml'))
        try:
            dlg.target.setCurrentIndex(dlg.target.findData('fenetre'))
            self.assertEqual(dlg.values()['cible'], 'fenetre')
            self.assertEqual(dlg.ok.text(), 'Ouvrir dans MailCraft')
        finally:
            dlg.deleteLater()

    def test_same_text_and_files_as_the_eml(self):
        bat, quote = self._with_request()
        fake = Fake()
        self.w.settings.setValue('bat/mailcraft_port', 8123)
        with mock.patch.object(MCC(), 'launch', fake.launcher):
            got = self.w.mail_reply(target='fenetre', exec_dialog=False)
        self.assertEqual((got['cible'], got['compose'], got['port']), ('fenetre', 3, 8123))
        self.assertEqual(sorted(got['pieces']), sorted([str(bat.resolve()), str(quote.resolve())]))
        self.assertIn('Message ouvert dans MailCraft', self.w.statusBar().currentMessage())
        self.assertEqual(fake.start()['argv'], ['mcp', '--connect', '127.0.0.1:8123'])
        cmds = fake.commands()
        self.assertEqual([c for c, _ in cmds], ['mail.new', 'compose.attach', 'compose.attach'])
        eml = self.w.mail_reply(params={'fichier': str(self.dir / 'réponse.eml')}, exec_dialog=False)
        m = BytesParser(policy=policy.default).parsebytes(pathlib.Path(eml['chemin']).read_bytes())
        new = cmds[0][1]
        self.assertEqual((new['to'], new['subject']), (m['To'], m['Subject']))
        text = m.get_body(('plain',)).get_content().replace('\r\n', '\n')         # le .eml écrit en CRLF
        self.assertEqual(new['body'].rstrip('\n'), text.rstrip('\n'))
        self.assertIn('Devis n° : D-17', new['body'])                              # le texte standard du formulaire
        self.assertEqual({p['name']: base64.b64decode(p['data']) for _, p in cmds[1:]},
                         {p.get_filename(): p.get_content() for p in m.iter_attachments()})
        self.w.settings.sync()
        ini = pathlib.Path(self.w.settings.fileName())
        self.assertNotIn(self.key, ini.read_text(encoding='utf-8', errors='replace') if ini.is_file() else '')
        self.assertNotIn(self.key, self.w.statusBar().currentMessage())

    def test_not_open_says_how_and_falls_back(self):
        self._with_request()
        fake = Fake('absent')
        with mock.patch.object(MCC(), 'launch', fake.launcher):
            self.assertIsNone(self.w.mail_reply(target='fenetre', exec_dialog=False))
            said = self.w.statusBar().currentMessage()
            self.assertIn('mailcraft --control 7991', said)
            self.assertIn('pas ouvert', said)
            self.assertIsNone(self.w.mail_reply(target='fenetre', params={'repli': 'mailcraft'}, exec_dialog=False))
            got = self.w.mail_reply(target='fenetre', params={'repli': 'eml', 'fichier': str(self.dir / 'r.eml')},
                                    exec_dialog=False)
        self.assertEqual(got['cible'], 'eml')                                     # le .eml d'avant, à la place
        self.assertTrue(pathlib.Path(got['chemin']).is_file())
        self.assertEqual(fake.commands(), [])
        fake = Fake()                                                              # pièce trop lourde pour le canal :
        with mock.patch.object(MCC(), 'launch', fake.launcher), mock.patch.object(MCC(), 'MAX_PIECE', 8):
            got = self.w.mail_reply(target='fenetre', params={'repli': 'eml', 'fichier': str(self.dir / 'g.eml')},
                                    exec_dialog=False)
        self.assertEqual(got['cible'], 'eml')                                     # repli .eml, rien lancé
        self.assertEqual(fake.entries(), [])
        fake = Fake('refused')
        with mock.patch.object(MCC(), 'launch', fake.launcher):
            self.assertIsNone(self.w.mail_reply(target='fenetre', exec_dialog=False))
        self.assertIn('refusé la clé', self.w.statusBar().currentMessage())
        self.assertNotIn(self.key, self.w.statusBar().currentMessage())


if __name__ == '__main__':
    unittest.main()
