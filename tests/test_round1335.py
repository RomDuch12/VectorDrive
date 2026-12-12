"""Round « rmailcraft » (demande du 12/12) : « Full compatibilité Mailcraft via plugin import depuis mail, form
prerempli que user peut completer/corriger, export mail avec devis/BaT en pj et texte prérempli depuis form ».
MailCraft n'est JAMAIS exigé ici : `io.mailcraft.MailCraft` reçoit un faux programme (`FakeCli`) qui répond comme
mailcraft-cli 0.17 (formes relevées sur une boîte fabriquée, sonde de S2/rmailcraft) ; aucune vraie boîte, aucun
réseau, aucun envoi. Messages fabriqués, dossiers temporaires."""
import json
import mailbox
import os
import pathlib
import tempfile
import unittest
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmailcraft.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = 'avant : aucun pont avec MailCraft (io/mailcraft.py et ui/mailcraft_dialog.py absents)'
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm" viewBox="0 0 40 20">'
       b'<rect x="0" y="0" width="40" height="20" fill="none" stroke="black"/></svg>')
BODY = ('Bonjour,\n\nMerci de nous chiffrer 12 plaques en laiton 100 x 50 mm, épaisseur 1,5 mm.\n'
        'Réf. PL-204. Délai souhaité : 2 semaines.\n\nCordialement\n')


def MC():
    try:
        from vectordrive.io import mailcraft
    except ImportError:
        raise AssertionError(BEFORE) from None
    return mailcraft


def UI():
    try:
        from vectordrive.ui import mailcraft_dialog
    except ImportError:
        raise AssertionError(BEFORE) from None
    return mailcraft_dialog


def eml(subject='Demande de prix plaque laiton', msgid='essai-0001@exemple.test',
        date='Fri, 11 Dec 2026 09:30:00 +0100') -> bytes:
    m = EmailMessage()
    m['From'] = 'Paul Essai <demande@exemple.test>'
    m['To'] = 'atelier@exemple.test'
    m['Subject'] = subject
    m['Date'] = date
    m['Message-ID'] = f'<{msgid}>'
    m.set_content(BODY)
    m.add_attachment(SVG, maintype='image', subtype='svg+xml', filename='plaque.svg')
    return bytes(m)


FOLDERS = {'accounts': [{'email': '', 'id': 1, 'kind': 'local', 'name': 'Mailbox', 'folders': [
    {'id': 2, 'kind': 'inbox', 'name': 'Inbox', 'messages': 1, 'folders': [
        {'id': 9, 'kind': 'custom', 'name': 'Devis', 'messages': 0, 'folders': []}]},
    {'id': 3, 'kind': 'drafts', 'name': 'Drafts', 'messages': 0, 'folders': []}]}], 'current': 2}
LIST = {'folder': 2, 'messages': [{'attachments': ['plaque.svg'], 'date': '2026-12-11T08:30:00Z', 'from':
                                   'Paul Essai <demande@exemple.test>', 'id': 10, 'read': False,
                                   'received': '2026-12-11T08:30:00Z', 'snippet': 'Bonjour, Merci de nous chiffrer',
                                   'subject': 'Demande de prix plaque laiton', 'to': 'atelier@exemple.test'}],
        'rows': 1, 'total': 1}
SHOW = {'attachments': [{'index': 0, 'inline': False, 'mime': 'image/svg+xml', 'name': 'plaque.svg', 'size': 120}],
        'body': BODY, 'from': 'Paul Essai <demande@exemple.test>', 'html': False, 'id': 10,
        'messageId': 'essai-0001@exemple.test', 'received': '2026-12-11T08:30:00Z',
        'subject': 'Demande de prix plaque laiton'}


class FakeCli:
    """Faux mailcraft-cli : répond comme la version 0.17, note chaque appel ; rien n'est lancé."""

    def __init__(self, lock=False):
        self.calls = []
        self.drafts = []
        self.threads = []
        self.lock = lock                                                      # laisse « boîte.lock » comme la 0.17

    def __call__(self, cli, args, timeout):
        import threading
        self.calls.append(list(args))
        self.threads.append(threading.current_thread() is threading.main_thread())
        if self.lock:
            pathlib.Path(args[1] + '.lock').write_bytes(b'')
        cmd = args[0]
        if cmd == 'folders':
            return 0, json.dumps(FOLDERS), ''
        if cmd == 'list':
            return 0, json.dumps(LIST), ''
        if cmd == 'show':
            if args[2] != '10':
                return 1, '', 'error: no message with id ' + args[2]
            return 0, json.dumps(SHOW), ''
        if cmd == 'export':
            if args[-1] != '10':
                return 1, '', 'error: no message with id ' + args[-1]
            pathlib.Path(args[2]).write_bytes(eml())
            self.exported = args[2]
            return 0, f'wrote {args[2]}\n', ''
        if cmd == 'import':
            data = pathlib.Path(args[2]).read_bytes()
            again = data in self.drafts                                       # même message : non repris
            self.drafts.append(data)
            got = {'account': 'local', 'already': int(again), 'drafts': args[-1] == 'drafts', 'folder': 3,
                   'ids': [] if again else [11], 'messages': 0 if again else 1}
            return 0, '', f'{pathlib.Path(args[2]).name}: {json.dumps(got)}\nwrote {args[1]}\n'   # comme la 0.17
        return 2, '', 'error: unexpected'


class Bridge(unittest.TestCase):
    """`io.mailcraft` : commandes permises, réponses lues, message tiré, brouillon déposé — sans MailCraft."""

    def setUp(self):
        self.mc_mod = MC()
        self.cli = FakeCli()
        self.mc = self.mc_mod.MailCraft('mailcraft-cli', runner=self.cli)

    def test_only_allowed_commands(self):
        for bad in ('sync', 'run', 'mcp', 'detect', 'import-pst', 'convert'):
            with self.assertRaises(self.mc_mod.MailCraftError):
                self.mc.call(bad, 'boite.mailcraft')
        self.assertEqual(self.cli.calls, [])                                  # jamais passé au programme

    def test_secrets_removed_from_environment(self):
        env = self.mc_mod.clean_env({'PATH': 'x', 'MAILCRAFT_PASSWORD': 's', 'mailcraft_access_token': 't',
                                     'MAILCRAFT_CLIENT_SECRET': 'u', 'GITHUB_TOKEN': 'g', 'AWS_SECRET_ACCESS_KEY': 'a',
                                     'OPENAI_API_KEY': 'o', 'SMTP_PASSWORD': 'p', 'GOOGLE_CREDENTIALS': 'c',
                                     'SystemRoot': 'C:\\Windows'})
        self.assertEqual(env, {'PATH': 'x', 'SystemRoot': 'C:\\Windows'})   # relecture : pas seulement MAILCRAFT_*

    def test_run_cli_cancel_and_timeout(self):
        """Relecture : mailcraft-cli tourne dans le fil de calcul ; Annuler et le délai l'arrêtent (un programme
        d'essai qui dort, jamais MailCraft)."""
        import sys
        import time
        from vectordrive.core import progress as P
        slow = pathlib.Path(tempfile.mkdtemp()) / 'dort.py'
        slow.write_text('import time\ntime.sleep(30)\n', encoding='utf-8')
        task = P.Task('essai')
        task.cancel()
        token = P.attach(task)
        t = time.monotonic()
        try:
            with self.assertRaises(P.Cancelled):
                self.mc_mod.run_cli(sys.executable, [str(slow)])
        finally:
            P.detach(token)
        with self.assertRaises(self.mc_mod.MailCraftError):
            self.mc_mod.run_cli(sys.executable, [str(slow)], timeout=0.3)
        self.assertLess(time.monotonic() - t, 10)                           # arrêté, pas attendu 30 s

    def test_import_only_drafts_into_existing_box(self):
        """Relecture : une boîte absente (faute de frappe) n'est jamais créée ; `import` sert aux brouillons seuls."""
        p = pathlib.Path(tempfile.mkdtemp()) / 'r.eml'
        p.write_bytes(eml())
        for args in (('import', str(p.with_name('absente.mailcraft')), str(p), '--folder', 'drafts'),
                     ('import', str(p), str(p), '--folder', 'drafts'),
                     ('import', 'b.mailcraft', str(p)), ('import', 'b.mailcraft', str(p), '--folder', 'inbox')):
            with self.assertRaises(self.mc_mod.MailCraftError):
                self.mc.call(*args)
        self.assertEqual(self.cli.calls, [])

    def test_lock_left_by_the_call_removed(self):
        d = pathlib.Path(tempfile.mkdtemp())
        mc = self.mc_mod.MailCraft('mailcraft-cli', runner=FakeCli(lock=True))
        mc.folders(d / 'a.mailcraft')
        self.assertFalse((d / 'a.mailcraft.lock').exists())                 # laissé par l'appel : retiré
        (d / 'b.mailcraft.lock').write_bytes(b'')                            # d'un MailCraft ouvert : gardé
        mc.folders(d / 'b.mailcraft')
        self.assertTrue((d / 'b.mailcraft.lock').exists())

    def test_missing_program(self):
        mc = self.mc_mod.MailCraft('')
        self.assertFalse(mc.ready)
        with self.assertRaises(self.mc_mod.MailCraftError):
            mc.folders('boite.mailcraft')
        self.assertEqual(self.mc_mod.find_cli('', look=lambda: [pathlib.Path(tempfile.mkdtemp()) / 'absent.exe']), '')
        prog = pathlib.Path(tempfile.mkdtemp()) / 'mailcraft-cli.exe'
        prog.write_bytes(b'')
        self.assertEqual(self.mc_mod.find_cli('', look=lambda: [prog]), str(prog))
        self.assertEqual(self.mc_mod.find_cli(str(prog), look=lambda: []), str(prog))   # le réglage d'abord

    def test_folders_messages_show(self):
        self.assertEqual(self.mc.folders('b.mailcraft'),
                         [(2, 'Inbox', 'inbox', 1, 0), (9, 'Devis', 'custom', 0, 1), (3, 'Drafts', 'drafts', 0, 0)])
        msgs = self.mc.messages('b.mailcraft', 2, 'laiton', limit=10_000)
        self.assertEqual(self.cli.calls[-1], ['list', 'b.mailcraft', '--folder', '2', '--limit',
                                              str(self.mc_mod.MAX_LIST), '--query', 'laiton'])
        self.assertEqual((msgs[0]['id'], msgs[0]['objet'], msgs[0]['pieces']),
                         (10, 'Demande de prix plaque laiton', ['plaque.svg']))
        self.assertRegex(msgs[0]['date'], r'^11/12/2026 \d\d:30$')
        self.assertEqual(self.mc.show('b.mailcraft', 10)['messageId'], 'essai-0001@exemple.test')
        with self.assertRaises(self.mc_mod.MailCraftError) as cm:
            self.mc.show('b.mailcraft', 999)
        self.assertIn('no message with id 999', str(cm.exception))

    def test_export_eml_temp_removed(self):
        raw = self.mc.export_eml('b.mailcraft', 10)
        self.assertIn(b'plaque.svg', raw)
        self.assertEqual(self.cli.calls[-1][:2], ['export', 'b.mailcraft'])
        self.assertEqual(self.cli.calls[-1][3:], ['--id', '10'])
        self.assertFalse(pathlib.Path(self.cli.exported).parent.exists())   # dossier temporaire effacé
        self.assertEqual(self.mc_mod.message_id(raw), 'essai-0001@exemple.test')

    def test_add_draft(self):
        p = pathlib.Path(tempfile.mkdtemp()) / 'r.eml'
        p.write_bytes(eml())
        box = p.with_name('b.mailcraft')
        box.write_bytes(b'boite')
        self.assertEqual(self.mc.add_draft(box, p), 11)
        self.assertEqual(self.cli.calls[-1], ['import', str(box), str(p), '--folder', 'drafts'])
        with self.assertRaises(self.mc_mod.MailCraftError):                   # déjà là : dit, pas un id 0 muet
            self.mc.add_draft(box, p)

    def test_mbox_read_without_mailcraft(self):
        path = pathlib.Path(tempfile.mkdtemp()) / 'boite.mbox'
        box = mailbox.mbox(str(path))
        box.add(eml('Ancienne demande', 'a@x', 'Mon, 07 Dec 2026 10:00:00 +0100'))
        box.add(eml('Nouvelle demande', 'b@x', 'Thu, 10 Dec 2026 10:00:00 +0100'))
        box.flush()
        box.close()
        size = path.stat().st_size
        msgs = self.mc_mod.mbox_messages(path)
        self.assertEqual([m['objet'] for m in msgs], ['Nouvelle demande', 'Ancienne demande'])   # récents d'abord
        raw = self.mc_mod.mbox_bytes(path, msgs[0]['id'])
        self.assertEqual(self.mc_mod.message_id(raw), 'b@x')
        self.assertEqual(path.stat().st_size, size)                          # rien écrit dans la boîte
        with self.assertRaises(FileNotFoundError):
            self.mc_mod.mbox_messages(path.with_name('absente.mbox'))

    def test_mbox_indexed_once_and_raw_cases(self):
        """Relecture : la boîte est relevée une fois (positions), un message lu seul ; « >From » rendu ; en-têtes
        8 bits en UTF-8 sinon Latin-1 ; fin de lignes CRLF ; boîte sans extension (Thunderbird)."""
        d = pathlib.Path(tempfile.mkdtemp())
        path = d / 'Inbox'                                                    # sans extension
        box = mailbox.mbox(str(path))
        box.add(eml('Première', 'p@x', 'Mon, 07 Dec 2026 10:00:00 +0100'))
        m = EmailMessage()
        m['From'] = 'a@x'
        m['Subject'] = 'Corps'
        m['Message-ID'] = '<c@x>'
        m['References'] = '<r1@x> <r2@x>'
        m.set_content('Ligne 1\nFrom here on, 3 plaques.\n')
        box.add(bytes(m))
        box.flush()
        box.close()
        with open(path, 'ab') as f:
            f.write(b'From MAILER-DAEMON Fri Dec 11 10:00:00 2026\r\nFrom: k@x\r\nSubject: Ent\xeate brut\r\n'
                    b'Date: Sat, 12 Dec 2026 08:00:00 +0100\r\n\r\nCorps CRLF\r\n\r\n'
                    b'From MAILER-DAEMON Fri Dec 11 10:00:00 2026\nFrom: k@x\nSubject: \xc3\xa9t\xc3\xa9 utf8\n\nx\n')
        self.assertTrue(self.mc_mod.is_mbox(path))
        self.assertFalse(self.mc_mod.is_mbox(d / 'b.mailcraft'))
        idx = self.mc_mod.mbox_index(path)
        self.assertIs(self.mc_mod.mbox_index(path), idx)                     # pas relevée à chaque clic
        self.assertEqual(len(idx), 4)
        subjects = {msg['objet'] for msg in self.mc_mod.mbox_messages(path)}
        self.assertEqual(subjects, {'Première', 'Corps', 'Entête brut', 'été utf8'})
        raw = self.mc_mod.mbox_bytes(path, 1)
        self.assertIn(b'\nFrom here on, 3 plaques.', raw)                    # « >From » rendu à « From »
        self.assertNotIn(b'>From', raw)
        self.assertEqual(self.mc_mod.message_refs(raw), ('c@x', '<r1@x> <r2@x>'))
        self.assertTrue(self.mc_mod.mbox_bytes(path, 2).startswith(b'From: k@x\r\n'))
        with open(path, 'ab') as f:                                          # la boîte change : relevée à nouveau
            f.write(b'From x\nSubject: neuf\n\nx\n')
        self.assertEqual(len(self.mc_mod.mbox_index(path)), 5)
        junk = d / 'faux.mbox'
        junk.write_bytes(b'\x00pas une boite\n')
        with self.assertRaises(ValueError):
            self.mc_mod.mbox_messages(junk)
        (d / 'vide.mbox').write_bytes(b'')
        self.assertEqual(self.mc_mod.mbox_messages(d / 'vide.mbox'), [])

    def test_reply_built_from_form(self):
        extra = {'demande_mail': {'de': 'Paul Essai', 'adresse': 'demande@exemple.test', 'sujet': 'RE: Plaques',
                                  'quantite': 12, 'delai': '2 semaines', 'message_id': 'essai-0001@exemple.test'},
                 'bat': {'client': 'Essai SA', 'reference': 'PL-204', 'designation': 'Plaque porte',
                         'material': 'Laiton'},
                 'devis': {'numero': 'D-7', 'reference': '', 'client': ''}}
        f = self.mc_mod.reply_fields(extra)
        self.assertEqual((f['a'], f['client'], f['reference'], f['quantite'], f['devis']),
                         ('Paul Essai <demande@exemple.test>', 'Essai SA', 'PL-204', 12, 'D-7'))
        self.assertEqual(self.mc_mod.reply_subject(f), 'Re: Plaques')
        d = pathlib.Path(tempfile.mkdtemp())
        bat, quote = d / 'BAT PL-204 n1.pdf', d / 'Devis PL-204.pdf'
        bat.write_bytes(b'%PDF-1.4 bat')
        quote.write_bytes(b'%PDF-1.4 devis')
        text = self.mc_mod.reply_text(f, [bat, quote], 'Atelier')
        for want in ('Bonjour Paul Essai,', '« Plaques »', '- BAT PL-204 n1.pdf', '- Devis PL-204.pdf',
                     'Référence : PL-204', 'Quantité : 12', 'Devis n° : D-7', 'Délai demandé : 2 semaines',
                     'Atelier'):
            self.assertIn(want, text)
        raw = self.mc_mod.build_eml(f['a'], 'Re: Plaques', text, [bat, quote], in_reply_to=f['message_id'])
        m = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual((m['To'], m['Subject'], m['In-Reply-To'], m['X-Unsent']),
                         ('Paul Essai <demande@exemple.test>', 'Re: Plaques', '<essai-0001@exemple.test>', '1'))
        parts = {p.get_filename(): p.get_content() for p in m.iter_attachments()}
        self.assertEqual(parts, {'BAT PL-204 n1.pdf': b'%PDF-1.4 bat', 'Devis PL-204.pdf': b'%PDF-1.4 devis'})
        self.assertIn('Quantité : 12', m.get_body(('plain',)).get_content())
        self.assertEqual(m['References'], '<essai-0001@exemple.test>')
        with mock.patch.object(self.mc_mod, 'MAX_ATTACH', 5), self.assertRaises(ValueError):
            self.mc_mod.build_eml('', 's', 't', [bat])
        with self.assertRaises(ValueError):
            self.mc_mod.build_eml('', 's', 't', [d / 'absent.pdf'])

    def test_readable_address_and_reference_chain(self):
        """Relecture : « À » montre l'adresse lisible (jamais =?utf-8?b?…?=), encodée seulement dans le .eml ;
        `References` reprend la chaîne d'origine puis son Message-ID."""
        f = self.mc_mod.reply_fields({'demande_mail': {'de': 'Hélène Côté', 'adresse': 'h@exemple.test',
                                                       'message_id': 'm3@x', 'references': '<m1@x> <m2@x>'}})
        self.assertEqual(f['a'], 'Hélène Côté <h@exemple.test>')
        self.assertEqual(self.mc_mod.readable_address('Côté, Hélène', 'h@x'), '"Côté, Hélène" <h@x>')
        raw = self.mc_mod.build_eml(f['a'], 'Re: é', 'texte', in_reply_to=f['message_id'],
                                    references=f['references'])
        self.assertIn(b'=?utf-8?', raw.split(b'\r\n\r\n')[0])                # encodée à l'écriture seulement
        m = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(m['To'], 'Hélène Côté <h@exemple.test>')
        self.assertEqual(m['References'], '<m1@x> <m2@x> <m3@x>')


class Window(unittest.TestCase):
    def setUp(self):
        MC()
        UI()
        from vectordrive.io import clients as CL
        from vectordrive.ui.main_window import MainWindow
        self.dir = pathlib.Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {CL.ENV: str(self.dir / 'carnet')})   # carnet d'essai, jamais le vrai
        env.start()
        self.addCleanup(env.stop)
        CL.add(self.dir / 'carnet', 'Essai SA', '', courriel='demande@exemple.test')
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        last = mock.patch.object(self.w, '_last_dir', lambda key: str(self.dir))   # jamais le dossier personnel
        last.start()
        self.addCleanup(last.stop)
        self.addCleanup(self.clean)

    def clean(self):
        self.w.settings.remove(UI().BOX_KEY)
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def test_commands_and_option(self):
        from vectordrive.ui.options import BY_KEY
        self.assertIn('mailcraft_import', self.w.A)
        self.assertIn('mail_reply', self.w.A)
        self.assertEqual(BY_KEY['bat/mailcraft_cli'].kind, 'file')

    def test_import_from_mailcraft(self):
        cli = FakeCli()
        mc = MC().MailCraft('mailcraft-cli', runner=cli)
        box = str(self.dir / 'essai.mailcraft')
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        self.w.canvas.doc.add(Shape(path=geom.Path([geom.rect(0, 0, 10, 10)]), tool=1))   # onglet non vide
        n = len(self.w.docs)
        with mock.patch.object(UI(), 'mailcraft_for', lambda win: mc):
            got = self.w.mailcraft_import(params={'boite': box, 'message': 10, 'dossier': str(self.dir / 'pj'),
                                                  'ouvrir_bat': False}, exec_dialog=False)
        self.assertIsNotNone(got)
        self.assertEqual(len(self.w.docs), n + 1)
        self.assertEqual(sorted(got['ecrits']), ['plaque.svg'])
        self.assertTrue(got['importes'])
        rec = self.w.canvas.doc.extra['demande_mail']
        self.assertEqual((rec['quantite'], rec['boite'], rec['id_boite'], rec['message_id']),
                         (12, box, 10, 'essai-0001@exemple.test'))
        self.assertEqual(self.w.settings.value(UI().BOX_KEY), box)
        self.assertEqual([c[0] for c in cli.calls], ['export'])
        self.assertEqual(cli.threads, [False])                                # hors du fil de l'interface

    def test_import_through_shared_mail_import(self):
        """Avec la fonction d'import commune des mails (`ui.mail_import.import_mail`, round « reml ») : elle reçoit le
        message en mémoire et son origine (journal partagé des demandes)."""
        import sys
        import types
        seen = []
        fake = types.ModuleType('vectordrive.ui.mail_import')
        fake.import_mail = lambda win, path=None, **kw: seen.append(kw) or {'ecrits': {}, 'importes': []}
        mc = MC().MailCraft('mailcraft-cli', runner=FakeCli())
        with mock.patch.dict(sys.modules, {'vectordrive.ui.mail_import': fake}), \
                mock.patch.object(UI(), 'mailcraft_for', lambda win: mc):
            got = self.w.mailcraft_import(params={'boite': str(self.dir / 'Atelier.mailcraft'), 'message': 10,
                                                  'ouvrir_bat': False}, exec_dialog=False)
        self.assertEqual(got, {'ecrits': {}, 'importes': []})
        kw = seen[0]
        self.assertEqual(kw['data'][0], 'Atelier 10.eml')
        self.assertIn(b'plaque.svg', kw['data'][1])
        self.assertEqual(kw['origin'], 'MailCraft : boîte « Atelier.mailcraft », message 10')
        self.assertEqual((kw['params'], kw['exec_dialog']), ({'ouvrir_bat': False}, False))

    def test_import_error_said(self):
        mc = MC().MailCraft('mailcraft-cli', runner=FakeCli())
        with mock.patch.object(UI(), 'mailcraft_for', lambda win: mc):
            got = self.w.mailcraft_import(params={'boite': 'b.mailcraft', 'message': 999}, exec_dialog=False)
        self.assertIsNone(got)                                                # dit, jamais une exception
        self.assertIn('no message with id 999', self.w.statusBar().currentMessage())

    def test_mbox_opened_by_bat_from_mail(self):
        path = self.dir / 'boite.mbox'
        box = mailbox.mbox(str(path))
        box.add(eml())
        box.flush()
        box.close()
        got = self.w.bat_from_mail(str(path), params={'message': 0, 'dossier': str(self.dir / 'pj'),
                                                      'ouvrir_bat': False}, exec_dialog=False)
        self.assertIsNotNone(got)
        self.assertEqual(sorted(got['ecrits']), ['plaque.svg'])
        self.assertEqual(self.w.canvas.doc.extra['demande_mail']['message_id'], 'essai-0001@exemple.test')

    def test_inbox_dialog(self):
        ui = UI()
        cli = FakeCli()
        dlg = ui.InboxDialog(self.w, MC().MailCraft('mailcraft-cli', runner=cli), 'b.mailcraft')
        try:
            self.assertEqual(dlg.folder.count(), 3)
            self.assertEqual(dlg.folder.currentData(), 2)                     # la boîte de réception
            self.assertEqual(dlg.list.topLevelItemCount(), 1)
            self.assertTrue(dlg.ok.isEnabled())
            self.assertIn('Réf. PL-204', dlg.preview.toPlainText())
            self.assertIn('plaque.svg', dlg.preview.toPlainText())
            self.assertEqual(dlg.values(), {'boite': 'b.mailcraft', 'message': 10, 'dossier_boite': 2})
            self.assertEqual([c[0] for c in cli.calls], ['folders', 'list', 'show'])
            self.assertEqual(cli.threads, [False] * 3)                        # relecture : jamais l'interface figée
        finally:
            dlg.deleteLater()

    def _with_request(self):
        doc = self.w.canvas.doc
        doc.extra['demande_mail'] = {'de': 'Paul Essai', 'adresse': 'demande@exemple.test', 'sujet': 'Plaques',
                                     'quantite': 12, 'message_id': 'essai-0001@exemple.test'}
        doc.extra['bat'] = {'client': 'Essai SA', 'reference': 'PL-204'}
        bat = self.dir / 'BAT PL-204 n1.pdf'
        bat.write_bytes(b'%PDF-1.4 bat')
        other = self.dir / 'Autre.pdf'
        other.write_bytes(b'%PDF-1.4')
        return bat

    def test_reply_eml(self):
        bat = self._with_request()
        self.assertEqual(UI().proposed_files(self.w, {'reference': 'PL-204'}), [(str(bat.resolve()), True)])
        got = self.w.mail_reply(params={'fichier': str(self.dir / 'réponse.eml')}, exec_dialog=False)
        self.assertEqual(got['cible'], 'eml')
        self.assertEqual(got['pieces'], [str(bat.resolve())])                  # le BAT proposé et coché
        m = BytesParser(policy=policy.default).parsebytes(pathlib.Path(got['chemin']).read_bytes())
        self.assertEqual((m['To'], m['Subject'], m['In-Reply-To']),
                         ('Paul Essai <demande@exemple.test>', 'Re: Plaques', '<essai-0001@exemple.test>'))
        self.assertEqual([p.get_filename() for p in m.iter_attachments()], ['BAT PL-204 n1.pdf'])
        again = self.w.mail_reply(params={'fichier': str(self.dir / 'réponse.eml')}, exec_dialog=False)
        self.assertEqual(pathlib.Path(again['chemin']).name, 'réponse (2).eml')   # jamais écrasé

    def test_reference_matched_on_whole_words(self):
        """Relecture (grave) : la référence « PL-2 » ne prend pas « BAT PL-204 n1.pdf » (le BAT d'un autre client) ;
        dans le doute, proposé sans être coché ni joint."""
        self._with_request()                                                  # écrit « BAT PL-204 n1.pdf »
        self.w.canvas.doc.extra['bat'] = {'client': 'Essai SA', 'reference': 'PL-2'}
        other = str((self.dir / 'BAT PL-204 n1.pdf').resolve())
        self.assertEqual(UI().proposed_files(self.w, {'reference': 'PL-2'}), [(other, False)])
        got = self.w.mail_reply(params={'fichier': str(self.dir / 'r.eml')}, exec_dialog=False)
        self.assertEqual(got['pieces'], [])                                   # rien joint
        mine = self.dir / 'BAT PL-2 n1.pdf'
        mine.write_bytes(b'%PDF-1.4 le bon')
        os.utime(mine, (1, 1))                                                # même plus ancien, c'est lui
        got = self.w.mail_reply(params={'fichier': str(self.dir / 'r.eml')}, exec_dialog=False)
        self.assertEqual(got['pieces'], [str(mine.resolve())])

    def test_reply_address_from_book(self):
        self.w.canvas.doc.extra['bat'] = {'client': 'Essai SA', 'reference': 'PL-9'}
        got = self.w.mail_reply(params={'fichier': str(self.dir / 'r.eml')}, exec_dialog=False)
        m = BytesParser(policy=policy.default).parsebytes(pathlib.Path(got['chemin']).read_bytes())
        self.assertEqual(m['To'], 'demande@exemple.test')

    def test_reply_mailcraft_draft(self):
        self._with_request()
        cli = FakeCli()
        mc = MC().MailCraft('mailcraft-cli', runner=cli)
        box = str(self.dir / 'essai.mailcraft')
        typo = str(self.dir / 'esai.mailcraft')
        with mock.patch.object(UI(), 'mailcraft_for', lambda win: mc):
            self.assertIsNone(self.w.mail_reply(params={'cible': 'mailcraft', 'boite': typo}, exec_dialog=False))
            self.assertIn('introuvable', self.w.statusBar().currentMessage())  # relecture : pas « déposé »
            self.assertFalse(pathlib.Path(typo).exists())                      # aucune boîte neuve
            self.assertEqual(cli.calls, [])
            pathlib.Path(box).write_bytes(b'boite')
            got = self.w.mail_reply(params={'cible': 'mailcraft', 'boite': box}, exec_dialog=False)
        self.assertEqual((got['cible'], got['boite'], got['id']), ('mailcraft', box, 11))
        self.assertEqual(cli.threads, [False])
        call = cli.calls[-1]
        self.assertEqual((call[0], call[1], call[3:]), ('import', box, ['--folder', 'drafts']))
        self.assertFalse(pathlib.Path(call[2]).parent.exists())               # le .eml de passage effacé
        m = BytesParser(policy=policy.default).parsebytes(cli.drafts[0])
        self.assertEqual(m['X-Unsent'], '1')
        bad = self.w.mail_reply(params={'cible': 'mailcraft', 'boite': str(self.dir / 'b.mbox')}, exec_dialog=False)
        self.assertIsNone(bad)                                                # une .mbox ne reçoit pas de brouillon

    def test_reply_dialog_text(self):
        bat = self._with_request()
        ui = UI()
        f = MC().reply_fields(self.w.canvas.doc.extra)
        dlg = ui.ReplyDialog(self.w, f, [str(bat), str(self.dir / 'Autre.pdf')], eml_path=str(self.dir / 'r.eml'))
        try:
            self.assertEqual(dlg.checked(), [str(bat)])                       # le BAT coché, pas l'autre
            self.assertIn('Référence : PL-204', dlg.text.toPlainText())
            self.assertIn('- BAT PL-204 n1.pdf', dlg.text.toPlainText())
            self.assertEqual(dlg.values()['cible'], 'eml')
        finally:
            dlg.deleteLater()


if __name__ == '__main__':
    unittest.main()
