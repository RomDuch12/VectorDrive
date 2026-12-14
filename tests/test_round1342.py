"""Round « rmail3 » (12/12 soir : « invest deep last open requests … mailcraft compatibity/similarity ») : les trois
mineurs du pont MailCraft (fenêtre fermée pendant la lecture, dépôt arrêté en cours sans doublon, en-tête 8 bits
« Entête » lu), puis la ressemblance avec MailCraft : filtres, catégories (`Keywords`), conversations, tri, touches,
réponse qui garde les catégories. MailCraft n'est JAMAIS exigé ici : faux programme (`FakeCli`) qui répond comme
mailcraft-cli 0.17.1 (formes relevées par la sonde de S2/rmail3 sur une boîte fabriquée) ; aucune vraie boîte, aucun
réseau, aucun envoi. Messages fabriqués, dossiers temporaires."""
import json
import mailbox
import os
import pathlib
import tempfile
import time
import unittest
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmail3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtGui import QShortcut  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.io import mail_request as MR  # noqa: E402
from vectordrive.io import mailcraft as MC  # noqa: E402
from vectordrive.ui import mailcraft_dialog as UI  # noqa: E402

BODY = 'Bonjour,\n\nMerci de nous chiffrer 12 plaques en laiton, réf. PL-204.\n\nCordialement\n'


def eml(subject='Demande de prix plaque laiton', msgid='essai-0001@exemple.test', keywords='',
        date='Fri, 11 Dec 2026 09:30:00 +0100', reply_to='', moz='', sender='Paul Essai <demande@exemple.test>',
        attach=True) -> bytes:
    m = EmailMessage()
    m['From'] = sender
    m['To'] = 'atelier@exemple.test'
    m['Subject'] = subject
    m['Date'] = date
    m['Message-ID'] = f'<{msgid}>'
    if reply_to:
        m['In-Reply-To'] = f'<{reply_to}>'
        m['References'] = f'<{reply_to}>'
    if keywords:
        m['Keywords'] = keywords
    if moz:
        m['X-Mozilla-Status'] = moz
    m.set_content(BODY)
    if attach:
        m.add_attachment(b'<svg xmlns="http://www.w3.org/2000/svg"/>', maintype='image', subtype='svg+xml',
                         filename='plaque.svg')
    return bytes(m)


FOLDERS = {'accounts': [{'email': '', 'id': 1, 'kind': 'local', 'name': 'Mailbox', 'folders': [
    {'id': 2, 'kind': 'inbox', 'name': 'Inbox', 'messages': 3, 'unread': 1, 'folders': []},
    {'id': 3, 'kind': 'drafts', 'name': 'Drafts', 'messages': 0, 'unread': 0, 'folders': []}]}]}
# dans le désordre (le tri de la fenêtre range par date), comme `list` de la 0.17.1 : catégories, indicateur, lu
LIST = [{'id': 12, 'subject': 'Lettres en acier', 'from': 'Autre Client <autre@exemple.test>',
         'received': '2026-12-10T07:00:00Z', 'read': True, 'flag': 'flagged', 'categories': ['Bon pour accord'],
         'attachments': [], 'snippet': 'Bonjour, des lettres'},
        {'id': 10, 'subject': 'Demande de prix plaque laiton', 'from': 'Paul Essai <demande@exemple.test>',
         'received': '2026-12-11T08:30:00Z', 'read': True, 'flag': 'none', 'categories': [],
         'attachments': ['plaque.svg'], 'snippet': 'Bonjour, Merci'},
        {'id': 11, 'subject': 'Re: Demande de prix plaque laiton', 'from': 'Paul Essai <demande@exemple.test>',
         'received': '2026-12-12T09:00:00Z', 'read': False, 'flag': 'none', 'categories': ['Devis'],
         'attachments': [], 'snippet': 'Finalement 20 plaques'}]


class FakeCli:
    """Faux mailcraft-cli 0.17.1 : boîte de réception `LIST`, brouillons gardés (`drafts`), `show` avec la
    conversation et la taille des pièces ; `stop` fait arrêter le dépôt en cours (`MailCraftUnsure`, comme Annuler
    ou le délai), après l'enregistrement (« saved ») ou avant (« before ») ; `slow` : secondes de `folders`."""

    def __init__(self, stop='', slow=0.0, broken_list=False, draft_subject='', broken_show=False):
        self.calls, self.drafts, self.stop, self.slow, self.broken_list = [], [], stop, slow, broken_list
        self.draft_subject, self.broken_show = draft_subject, broken_show   # objet rendu autrement ; show en échec

    def __call__(self, cli, args, timeout):
        self.calls.append(list(args))
        cmd = args[0]
        if cmd == 'folders':
            time.sleep(self.slow)
            return 0, json.dumps(FOLDERS), ''
        if cmd == 'list':
            if self.broken_list:
                return 1, '', 'error: the mailbox is being saved'
            folder = args[args.index('--folder') + 1]
            rows = LIST if folder in ('2', 'inbox') else [
                {'id': 20 + i, 'subject': self.draft_subject or str(m['subject']), 'from': '',
                 'received': '2026-12-12T10:00:00Z',
                 'read': True, 'categories': [], 'attachments': []} for i, m in enumerate(self.drafts)][::-1]
            return 0, json.dumps({'messages': rows, 'total': len(rows)}), ''
        if cmd == 'show':
            n = int(args[2])
            if n >= 20:
                if self.broken_show:
                    return 1, '', 'error: the mailbox is being saved'
                m = self.drafts[n - 20]
                return 0, json.dumps({'id': n, 'subject': str(m['subject']), 'body': '',
                                      'messageId': str(m['message-id']).strip('<>')}), ''
            row = next(r for r in LIST if r['id'] == n)
            return 0, json.dumps({**row, 'body': BODY, 'html': False, 'messageId': f'essai-{n}@exemple.test',
                                  'conversation': [10, 11] if n in (10, 11) else [n],
                                  'attachments': [{'index': 0, 'name': a, 'mime': 'image/svg+xml', 'size': 2048}
                                                  for a in row['attachments']]}), ''
        if cmd == 'export':
            pathlib.Path(args[2]).write_bytes(eml(keywords='Devis, Urgent'))
            return 0, f'wrote {args[2]}\n', ''
        if cmd == 'import':
            if self.stop == 'before':
                raise MC.MailCraftUnsure('Annulé.')
            self.drafts.append(BytesParser(policy=policy.default).parsebytes(pathlib.Path(args[2]).read_bytes()))
            if self.stop == 'saved':                                          # enregistré, puis arrêté
                raise MC.MailCraftUnsure('Annulé.')
            got = {'already': 0, 'ids': [20 + len(self.drafts) - 1], 'drafts': True, 'messages': 1}
            return 0, '', f'r.eml: {json.dumps(got)}\nwrote {args[1]}\n'
        return 2, '', 'error: unexpected'


def mc_with(cli):
    return MC.MailCraft('mailcraft-cli', runner=cli)


def ids_shown(dlg):
    out = []
    for i in range(dlg.list.topLevelItemCount()):
        it = dlg.list.topLevelItem(i)
        if not it.isHidden():
            out.append(it.data(0, 0x0100))
    return out


class Minors(unittest.TestCase):
    """Les trois mineurs laissés par le round « rmailcraft »."""

    def test_header_8bit_read(self):
        """Avant : « Ent�te » dans l'aperçu d'une .mbox (en-tête Latin-1 brut, `mail_request`) alors que la liste
        lisait « Entête »."""
        req = MR.read_data('m.eml', b'From: K\xe9vin <k@x>\r\nSubject: Ent\xeate brut\r\n\r\nCorps\r\n')
        self.assertEqual((req.subject, req.sender_name, req.sender), ('Entête brut', 'Kévin', 'k@x'))
        req = MR.read_data('m.eml', b'From: k@x\nSubject: =?utf-8?q?=C3=A9t=C3=A9?= encod\xe9\n\nx\n')
        self.assertEqual(req.subject, 'été encodé')                           # mots encodés mêlés aux octets bruts
        self.assertEqual(MR.read_data('m.eml', b'Subject: \xc3\xa9t\xc3\xa9\n\nx\n').subject, 'été')   # UTF-8 gardé
        # relecture : UTF-8, puis CP1252, puis Latin-1 (comme la liste) ; mots encodés accolés (RFC 2047 § 6.2) ;
        # jeu de caractères qui échoue : ses octets en Latin-1, jamais le mot brut ; en-tête plié
        for raw, want in ((b'Subject: l\x92ann\xe9e 10 \x80\n\nx\n', 'l’année 10 €'),
                          (b'Subject: =?utf-8?q?Ent?= =?utf-8?q?=C3=AAte?= \xe9\n\nx\n', 'Entête é'),
                          (b'Subject: =?x-inconnu?q?Ent=EAte?= \xe9\n\nx\n', 'Entête é'),
                          (b'Subject: =?utf-8?q?Ent=EAte?= \xe9\n\nx\n', 'Entête é'),
                          (b'Subject: =?utf-8?b?w6l0w6k=?= \xe9\n\nx\n', 'été é'),
                          (b'Subject: Ent\xeate\n  suite pli\xe9e\n\nx\n', 'Entête suite pliée'),
                          (b'Subject: premier \xe9\nSubject: second\n\nx\n', 'premier é')):
            self.assertEqual(MR.read_data('m.eml', raw).subject, want, raw)
        self.assertEqual(MC._head(b'Subject: l\x92ann\xe9e 10 \x80\n\nx\n')['subject'], 'l’année 10 €')   # la liste
        req = MR.read_data('m.eml', b'From: "Dupont, K\xe9vin" <k@x>\nSubject: a\n\nx\n')
        self.assertEqual((req.sender_name, req.sender), ('Dupont, Kévin', 'k@x'))
        # sans octet 8 bits : le décodage d'avant, tel quel (même un mot mal étiqueté)
        for raw in (b'Subject: =?utf-8?q?Ent=C3=AAte?=\n\nx\n', b'Subject: =?utf-8?q?Ent?= =?utf-8?q?=C3=AAte?=\n\nx\n',
                    b'Subject: =?utf-8?q?Ent=EAte?=\n\nx\n', b'Subject: =?x-inconnu?q?Ent=EAte?=\n\nx\n',
                    b'From: =?iso-8859-1?q?Dupont=2C_K=E9vin?= <k@x>\nSubject: a\n\nx\n'):
            msg = BytesParser(policy=policy.default).parsebytes(raw)
            req = MR.read_data('m.eml', raw)
            self.assertEqual(req.subject, ' '.join(str(msg['subject'] or '').split()))
            self.assertEqual(req.sender_name, parseaddr(str(msg['from'] or ''))[0])
        path =pathlib.Path(tempfile.mkdtemp()) / 'Inbox'
        path.write_bytes(b'From MAILER-DAEMON Fri Dec 11 10:00:00 2026\r\nFrom: k@x\r\nSubject: Ent\xeate brut\r\n'
                         b'Date: Sat, 12 Dec 2026 08:00:00 +0100\r\n\r\nCorps\r\n')
        head, _body, _pieces = UI.preview_of(None, str(path), 0)
        self.assertEqual(head[2], 'Entête brut')
        self.assertEqual(MC.mbox_messages(path)[0]['objet'], head[2])         # liste et aperçu d'accord

    def test_closed_during_read_makes_no_more_calls(self):
        """Avant : fermée pendant `folders`, la fenêtre lisait encore la liste puis l'aperçu (appels en trop)."""
        cli = FakeCli(slow=0.4)
        dlg = UI.InboxDialog(None, mc_with(cli), '')
        try:
            dlg.box.setText('b.mailcraft')
            QTimer.singleShot(60, dlg.reject)                                 # croix, Échap pendant la lecture
            dlg.load()
            self.assertEqual([c[0] for c in cli.calls], ['folders'])
            self.assertEqual(dlg.result(), QDialog.DialogCode.Rejected)
            dlg.refresh()
            dlg.show_current()
            QTest.qWait(600)                                                  # plus tard non plus : rien
            self.assertEqual(len(cli.calls), 1)
        finally:
            dlg.deleteLater()

    def test_find_draft_says_unsure(self):
        """Contre-relecture : 5 brouillons lus sans lui (il peut être plus loin) ou un programme arrêté qui tourne
        encore : None (« peut-être »), jamais 0 ; 0 seulement si moins de 5 brouillons, tous lus sans lui."""
        def with_drafts(n):
            cli = FakeCli()
            cli.drafts = [BytesParser(policy=policy.default).parsebytes(eml(msgid=f'autre-{i}@x')) for i in range(n)]
            return cli
        cli = with_drafts(5)
        self.assertIsNone(mc_with(cli).find_draft('b.mailcraft', 'le-mien@x'))
        self.assertEqual([c[0] for c in cli.calls], ['list'] + ['show'] * 5)
        self.assertEqual(mc_with(with_drafts(4)).find_draft('b.mailcraft', 'le-mien@x'), 0)
        self.assertEqual(mc_with(with_drafts(0)).find_draft('b.mailcraft', 'le-mien@x'), 0)
        self.assertEqual(mc_with(with_drafts(5)).find_draft('b.mailcraft', 'autre-2@x'), 22)
        cli = with_drafts(1)
        with mock.patch.object(MC, 'wait_idle', lambda limit=5.0: False):    # le programme tué tourne encore
            self.assertIsNone(mc_with(cli).find_draft('b.mailcraft', 'autre-0@x'))
        self.assertEqual(cli.calls, [])                                       # rien relu pendant ce temps

    def test_unsure_when_stopped(self):
        """Annuler ou le délai : `MailCraftUnsure` (une MailCraftError), le travail arrêté a pu être fait."""
        import sys
        from vectordrive.ui import progress
        d = pathlib.Path(tempfile.mkdtemp())
        slow, ticks = d / 'compte.py', d / 'tops.txt'                         # programme d'essai : un top par 0,05 s
        slow.write_text('import sys, time\nfor _ in range(600):\n    with open(sys.argv[1], "a") as f:\n'
                        '        f.write("x")\n    time.sleep(0.05)\n', encoding='utf-8')
        with self.assertRaises(MC.MailCraftUnsure):
            MC.run_cli(sys.executable, [str(slow), str(ticks)], timeout=0.5)
        self.assertEqual(MC._LIVE, set())                                     # plus suivi : arrêté et attendu
        before = ticks.read_text() if ticks.exists() else ''
        time.sleep(0.5)
        self.assertEqual(ticks.read_text() if ticks.exists() else '', before)   # preuve : il ne compte plus
        self.assertTrue(issubclass(MC.MailCraftUnsure, MC.MailCraftError))
        with mock.patch.object(progress, 'AUTO_CANCEL_AFTER_MS', 50), self.assertRaises(MC.MailCraftUnsure):
            UI.background(None, 'essai', time.sleep, 0.5)


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.io import clients as CL
        from vectordrive.ui.main_window import MainWindow
        self.dir = pathlib.Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {CL.ENV: str(self.dir / 'carnet')})   # carnet d'essai, jamais le vrai
        env.start()
        self.addCleanup(env.stop)
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        last = mock.patch.object(self.w, '_last_dir', lambda key: str(self.dir))   # jamais le dossier personnel
        last.start()
        self.addCleanup(last.stop)
        self.addCleanup(self.clean)

    def clean(self):
        self.w.settings.remove(UI.BOX_KEY)
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def _request(self):
        self.w.canvas.doc.extra['demande_mail'] = {'de': 'Paul Essai', 'adresse': 'demande@exemple.test',
                                                   'sujet': 'Plaques', 'message_id': 'essai-0001@exemple.test'}
        box = self.dir / 'essai.mailcraft'
        box.write_bytes(b'boite')
        return str(box)

    def test_stopped_deposit_checked_no_duplicate(self):
        """Avant : Annuler pendant le dépôt disait « Annulé. » même si MailCraft avait enregistré le brouillon ; un
        nouvel essai (nouveau Message-ID) en déposait un second. Désormais la boîte est relue : déjà là, c'est dit."""
        box = self._request()
        cli = FakeCli(stop='saved')
        with mock.patch.object(UI, 'mailcraft_for', lambda win: mc_with(cli)):
            got = self.w.mail_reply(params={'cible': 'mailcraft', 'boite': box}, exec_dialog=False)
        self.assertIsNotNone(got)
        self.assertEqual((got['id'], got.get('deja')), (20, True))
        self.assertIn('déjà déposé', self.w.statusBar().currentMessage())
        self.assertEqual([c[0] for c in cli.calls], ['import', 'list', 'show'])
        self.assertEqual(cli.calls[1][2:4], ['--folder', 'drafts'])
        self.assertEqual(len(cli.drafts), 1)
        cli = FakeCli(stop='saved', draft_subject='Re : Plaques (brouillon)')   # relecture : objet rendu autrement
        with mock.patch.object(UI, 'mailcraft_for', lambda win: mc_with(cli)):
            got = self.w.mail_reply(params={'cible': 'mailcraft', 'boite': box}, exec_dialog=False)
        self.assertEqual((got['id'], got.get('deja')), (20, True))           # retrouvé par son Message-ID
        self.assertNotIn('aucun brouillon', self.w.statusBar().currentMessage())
        cli = FakeCli(stop='saved', broken_show=True)                         # aucun brouillon lisible : jamais
        with mock.patch.object(UI, 'mailcraft_for', lambda win: mc_with(cli)):   # « aucun brouillon déposé »
            self.assertIsNone(self.w.mail_reply(params={'cible': 'mailcraft', 'boite': box}, exec_dialog=False))
        self.assertIn('peut-être été déposé', self.w.statusBar().currentMessage())
        cli = FakeCli(stop='before')                                          # arrêté avant : rien n'est là
        with mock.patch.object(UI, 'mailcraft_for', lambda win: mc_with(cli)):
            self.assertIsNone(self.w.mail_reply(params={'cible': 'mailcraft', 'boite': box}, exec_dialog=False))
        self.assertIn('aucun brouillon déposé', self.w.statusBar().currentMessage())
        cli = FakeCli(stop='before', broken_list=True)                        # on ne peut pas le savoir : dit
        with mock.patch.object(UI, 'mailcraft_for', lambda win: mc_with(cli)):
            self.assertIsNone(self.w.mail_reply(params={'cible': 'mailcraft', 'boite': box}, exec_dialog=False))
        self.assertIn('peut-être été déposé', self.w.statusBar().currentMessage())

    def test_reply_keeps_categories(self):
        """Les catégories de la demande (en-tête `Keywords`, celles de MailCraft) gardées à l'import et reprises par
        la réponse, modifiables ; MailCraft les relit sur le brouillon."""
        cli = FakeCli()
        box = str(self.dir / 'Atelier.mailcraft')
        with mock.patch.object(UI, 'mailcraft_for', lambda win: mc_with(cli)):
            got = self.w.mailcraft_import(params={'boite': box, 'message': 10, 'dossier': str(self.dir / 'pj'),
                                                  'ouvrir_bat': False}, exec_dialog=False)
        self.assertIsNotNone(got)
        rec = self.w.canvas.doc.extra['demande_mail']
        self.assertEqual(rec['categories'], ['Devis', 'Urgent'])
        f = MC.reply_fields(self.w.canvas.doc.extra)
        self.assertEqual(f['categories'], ['Devis', 'Urgent'])
        dlg = UI.ReplyDialog(self.w, f, [], eml_path=str(self.dir / 'r.eml'))
        try:
            self.assertEqual(dlg.categories.text(), 'Devis, Urgent')
            dlg.categories.setText('Devis, BAT, Devis')
            self.assertEqual(dlg.values()['categories'], ['Devis', 'BAT'])
        finally:
            dlg.deleteLater()
        got = self.w.mail_reply(params={'fichier': str(self.dir / 'r.eml')}, exec_dialog=False)
        m = BytesParser(policy=policy.default).parsebytes(pathlib.Path(got['chemin']).read_bytes())
        self.assertEqual(m['Keywords'], 'Devis, Urgent')
        raw = MC.build_eml('a@x', 's', 't', categories=['A, B', ' C '])
        self.assertEqual(BytesParser(policy=policy.default).parsebytes(raw)['Keywords'], 'A B, C')


class Likeness(unittest.TestCase):
    """Ressemblance avec MailCraft : recherche, filtres, catégories, conversations, tri, touches."""

    def test_search_query(self):
        self.assertEqual(MC.search_query(), '')
        self.assertEqual(MC.search_query(' PL-204 ', 'pieces'), 'hasattachments:yes PL-204')   # filtres en tête
        self.assertEqual(MC.search_query('', 'non_lus', 'Devis'), 'is:unread category:Devis')
        self.assertEqual(MC.search_query('', 'suivis', 'Bon  pour "accord"'), 'is:flagged category:"Bon pour accord"')
        q = MC.search_query('"bon pour', 'non_lus')                          # guillemet ouvert : le filtre reste
        self.assertEqual(q, 'is:unread "bon pour')
        m = {'de': 'a@x', 'objet': 'bon pour accord', 'categories': []}
        self.assertFalse(MC.local_match({**m, 'lu': True}, q))
        self.assertTrue(MC.local_match({**m, 'lu': False}, q))
        cli = FakeCli()
        mc_with(cli).messages('b.mailcraft', 2, '-devis')
        self.assertEqual(cli.calls[-1][-1], '--query=-devis')                # jamais lu comme une option
        mc_with(cli).messages('b.mailcraft', 2, MC.search_query('-devis', 'pieces'))
        self.assertEqual(cli.calls[-1][-2:], ['--query', 'hasattachments:yes -devis'])
        msgs = mc_with(FakeCli()).messages('b.mailcraft', 2, MC.search_query('laiton', 'pieces'))
        self.assertEqual(msgs[0]['categories'], ['Bon pour accord'])
        self.assertEqual([(m['id'], m['suivi'], m['joint'], m['lu']) for m in msgs],
                         [(12, True, False, True), (10, False, True, True), (11, False, False, False)])
        self.assertEqual(msgs[2]['quand'], '2026-12-12T09:00:00Z')

    def test_local_match(self):
        m = {'de': 'Paul Essai <demande@exemple.test>', 'objet': 'Re: Plaque laiton', 'categories': ['Bon pour accord'],
             'lu': False, 'suivi': False, 'joint': True, 'pieces': []}
        for q, want in (('', True), ('plaque LAITON', True), ('plaque acier', False),
                        ('from:demande@exemple.test', True), ('from:autre', False), ('subject:laiton', True),
                        ('category:"bon pour accord"', True),
                        ('category:Devis', False), ('hasattachments:yes', True), ('hasattachments:no', False),
                        ('is:unread', True), ('is:read', False), ('is:flagged', False), ('Re:', True),
                        ('10:30', False)):
            self.assertEqual(MC.local_match(m, q), want, q)

    def test_inbox_filters_sort_conversation(self):
        cli = FakeCli()
        dlg = UI.InboxDialog(None, mc_with(cli), 'b.mailcraft')
        try:
            self.assertEqual([c[0] for c in cli.calls], ['folders', 'list', 'show'])   # rien de plus au chargement
            self.assertEqual(ids_shown(dlg), [11, 10, 12])                    # les plus récents d'abord, triés
            self.assertEqual(dlg.list.columnCount(), 5)
            first = dlg.list.topLevelItem(0)
            self.assertEqual(first.text(4), 'Devis')
            self.assertTrue(first.font(2).bold())                             # non lu : en gras
            self.assertFalse(dlg.list.topLevelItem(1).font(2).bold())
            self.assertEqual([dlg.category.itemData(i) for i in range(dlg.category.count())],
                             ['', 'Bon pour accord', 'Devis'])
            text = dlg.preview.toPlainText()
            self.assertIn('Catégories : Devis', text)
            self.assertIn('Conversation : 2 messages', text)
            dlg.show_conversation()                                           # Messages associés
            self.assertEqual(ids_shown(dlg), [11, 10])
            self.assertIn('2 dans ce dossier', dlg.state.text())
            dlg.list.setCurrentItem(dlg.list.topLevelItem(1))
            self.assertIn('plaque.svg (2 ko)', dlg.preview.toPlainText())    # taille dite par MailCraft
            dlg.category.setCurrentIndex(2)                                   # Filtrer › Devis
            self.assertEqual(cli.calls[-2][-2:], ['--query', 'category:Devis'])
            dlg.filter.setCurrentIndex(3)                                     # Avec pièces jointes
            self.assertEqual(cli.calls[-2][-1], 'hasattachments:yes category:Devis')
            dlg.filter.setCurrentIndex(0)
            dlg.category.setCurrentIndex(0)
            dlg.list.setCurrentItem(dlg.list.topLevelItem(2))                 # 12, de l'autre client
            dlg.from_sender()                                                 # Messages de l'expéditeur
            self.assertEqual(dlg.query.text(), 'from:autre@exemple.test')
            self.assertEqual(cli.calls[-2][-1], 'from:autre@exemple.test')
            dlg.list.sortByColumn(2, Qt.SortOrder.AscendingOrder)            # un clic sur l'en-tête « Objet »
            self.assertEqual(dlg.list.topLevelItem(0).text(2)[:7], 'Demande')
            keys = {s.key().toString() for s in dlg.findChildren(QShortcut)}
            self.assertTrue({'Ctrl+E', 'F3', 'F5', 'F9', 'Ctrl+Y'} <= keys, keys)
            dlg.show()
            dlg.activateWindow()
            for edit in (dlg.query, dlg.box):                                 # relecture : Ctrl+Y y valait Rétablir
                edit.setFocus()
                app.processEvents()
                self.assertIs(dlg.focusWidget(), edit)
                QTest.keyClick(edit, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
                app.processEvents()
                self.assertIs(dlg.focusWidget(), dlg.folder)
            dlg.hide()
        finally:
            dlg.deleteLater()

    def test_mbox_conversation_categories_status(self):
        path = pathlib.Path(tempfile.mkdtemp()) / 'boite.mbox'
        box = mailbox.mbox(str(path))
        box.add(eml(moz='0001'))                                              # lu
        box.add(eml('Lettres', 'b@x', 'Devis, Urgent', 'Thu, 10 Dec 2026 10:00:00 +0100', moz='0005',
                    sender='autre@exemple.test', attach=False))               # lu, suivi
        box.add(eml('Re: Demande de prix plaque laiton', 'c@x', date='Sat, 12 Dec 2026 10:00:00 +0100',
                    reply_to='essai-0001@exemple.test', moz='0000', attach=False))   # non lu
        box.flush()
        box.close()
        msgs = {m['id']: m for m in MC.mbox_messages(path)}
        self.assertEqual([(msgs[k]['lu'], msgs[k]['suivi'], msgs[k]['joint']) for k in (0, 1, 2)],
                         [(True, False, True), (True, True, False), (False, False, False)])
        self.assertEqual(msgs[1]['categories'], ['Devis', 'Urgent'])
        self.assertEqual(MC.mbox_conversation(path, 2), [0, 2])
        self.assertEqual(MC.mbox_conversation(path, 1), [1])
        dlg = UI.InboxDialog(None, mc_with(FakeCli()), str(path))
        try:
            self.assertEqual(ids_shown(dlg), [2, 0, 1])
            self.assertEqual([dlg.category.itemData(i) for i in range(dlg.category.count())], ['', 'Devis', 'Urgent'])
            dlg.show_conversation()
            self.assertEqual(ids_shown(dlg), [2, 0])
            dlg.filter.setCurrentIndex(1)                                     # Non lus
            self.assertEqual(ids_shown(dlg), [2])
            dlg.filter.setCurrentIndex(2)                                     # Avec indicateur
            self.assertEqual(ids_shown(dlg), [1])
            dlg.filter.setCurrentIndex(0)
            dlg.category.setCurrentIndex(1)
            self.assertEqual(ids_shown(dlg), [1])
            self.assertIn('Catégories : Devis, Urgent', dlg.preview.toPlainText())
        finally:
            dlg.deleteLater()


if __name__ == '__main__':
    unittest.main()
