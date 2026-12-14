"""Round « rmailtb » (14/12 : « compatibilité thunderbird outlook idem mailcraft ») : Thunderbird et Outlook comme
MailCraft. Détection en lecture seule (réglage, registre remplacé par un faux, dossiers d'installation fabriqués) ;
le mail de réponse (même texte et mêmes pièces que le .eml) ouvert par `thunderbird -compose`, `OUTLOOK.EXE /eml`
ou `/m` + `/a` ; « Demande depuis Thunderbird… » sur un profil fabriqué (rien n'y est écrit) ; journal ; boîte
d'Outlook glissée. Aucune vraie messagerie lancée : un faux programme Python (écrit dans un dossier temporaire)
reçoit les mêmes arguments que la vraie, relit les fichiers qu'on lui donne et note tout ; jamais d'envoi, jamais
de réseau, jamais le vrai registre ni le vrai profil."""
import json
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
from email import policy
from email.parser import BytesParser
from unittest import mock
from urllib.parse import unquote

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmailtb.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = 'avant : pas de Thunderbird ni d’Outlook comme MailCraft (io/mail_clients.py absent)'

FAKE = r'''# faux Thunderbird / Outlook (essais seulement) : note ce qu'il reçoit, relit les fichiers qu'on lui donne
import json, pathlib, re, sys
from urllib.parse import unquote
log, args = sys.argv[1], sys.argv[2:]
out = {'argv': args}


def split(s):                                    # comme Thunderbird : virgules hors des apostrophes
    parts, cur, q = [], '', False
    for ch in s:
        if ch == "'":
            q = not q
        if ch == ',' and not q:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    parts.append(cur)
    return parts


def path_of(u):                                  # comme Thunderbird : lecteur, partage réseau, chemin absolu
    if u.startswith('file:///'):
        p = unquote(u[len('file:///'):])
        return p if re.match(r'^[A-Za-z]:', p) else '/' + p
    assert u.startswith('file://'), u
    return '\\\\' + unquote(u[len('file://'):]).replace('/', '\\')


if args[:1] == ['-compose']:
    kv = {}
    for p in split(args[1]):
        k, _, v = p.partition('=')
        kv[k] = v[1:-1] if v.startswith("'") and v.endswith("'") else v
    out['champs'] = kv
    out['texte'] = pathlib.Path(kv['message']).read_text(encoding='utf-8')
    out['pieces'] = {}
    for u in (kv['attachment'].split(',') if kv.get('attachment') else []):
        p = path_of(u)
        out['pieces'][p] = pathlib.Path(p).read_bytes().hex()
elif '/eml' in args:
    out['eml'] = pathlib.Path(args[args.index('/eml') + 1]).read_bytes().hex()
elif '/m' in args:
    out['mailto'] = args[args.index('/m') + 1]
    if '/a' in args:
        p = args[args.index('/a') + 1]
        out['piece'] = [p, pathlib.Path(p).read_bytes().hex()]
with open(log, 'w', encoding='utf-8') as f:
    json.dump(out, f)
'''


def MCL():
    try:
        from vectordrive.io import mail_clients
    except ImportError:
        raise AssertionError(BEFORE) from None
    return mail_clients


def UI():
    from vectordrive.ui import mailcraft_dialog
    return mailcraft_dialog


class Fake:
    """Le faux programme : lancé avec les arguments que la vraie messagerie recevrait (après son nom)."""

    def __init__(self, folder: pathlib.Path):
        self.script = folder / 'faux_client.py'
        self.script.write_text(FAKE, encoding='utf-8')
        self.log = folder / 'faux_client.json'
        self.calls = []

    def launch(self, argv):
        self.calls.append(list(argv))
        subprocess.run([sys.executable, str(self.script), str(self.log), *argv[1:]], timeout=60, check=True,
                       stdin=subprocess.DEVNULL)

    def got(self) -> dict:
        return json.loads(self.log.read_text(encoding='utf-8'))


def eml_of(hexdata: str):
    return BytesParser(policy=policy.default).parsebytes(bytes.fromhex(hexdata))


class Base(unittest.TestCase):

    def setUp(self):
        MCL()
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.fake = Fake(self.dir)
        self.exe = {}
        for kind in ('thunderbird', 'outlook'):
            p = self.dir / 'programmes' / kind / MCL().EXE[kind]
            p.parent.mkdir(parents=True)
            p.write_bytes(b'MZ faux')                    # jamais lancé : seul son nom compte
            self.exe[kind] = str(p)
        launch = mock.patch.object(MCL(), 'LAUNCH', self.fake.launch)
        launch.start()
        self.addCleanup(launch.stop)
        reg = mock.patch.object(MCL(), 'REGISTRY', lambda kind: '')
        reg.start()
        self.addCleanup(reg.stop)

    def pieces(self):
        a = self.dir / 'pièces' / 'BAT PL-204, n°1 l’essai.pdf'
        a.parent.mkdir(exist_ok=True)
        a.write_bytes(b'%PDF-1.4 bat ' + secrets.token_bytes(40))
        b = self.dir / 'pièces' / "Devis D-17 'b'.pdf"
        b.write_bytes(b'%PDF-1.4 devis ' + secrets.token_bytes(40))
        return [str(a), str(b)]


class Detect(Base):
    """Détection en lecture seule : réglage, registre (faux), dossiers d'installation (fabriqués), PATH."""

    def test_tests_never_read_registry_nor_launch(self):
        self.assertEqual(os.environ.get('VECTORDRIVE_MAIL_CLIENTS'), '0')       # posé par tests/__init__.py

    def test_found_in_order(self):
        M = MCL()
        pf = self.dir / 'pf'
        tb = pf / 'Mozilla Thunderbird' / 'thunderbird.exe'
        ol = pf / 'Microsoft Office' / 'root' / 'Office16' / 'OUTLOOK.EXE'
        for p in (tb, ol):
            p.parent.mkdir(parents=True)
            p.write_bytes(b'MZ')
        env = {'ProgramFiles': str(pf), 'ProgramW6432': str(pf), 'ProgramFiles(x86)': str(self.dir / 'x86')}
        with mock.patch.object(M.shutil, 'which', lambda name: None):
            look = lambda kind: M.candidates(kind, env)                          # noqa: E731
            self.assertEqual(M.detect(look=look, reg=lambda k: ''), {'thunderbird': str(tb), 'outlook': str(ol)})
            # le réglage F10 › BAT d'abord, puis le registre, puis les dossiers
            self.assertEqual(M.find('thunderbird', self.exe['thunderbird'], look=look, reg=lambda k: str(ol)),
                             self.exe['thunderbird'])
            self.assertEqual(M.find('outlook', '', look=look, reg=lambda k: self.exe['outlook']), self.exe['outlook'])
            self.assertEqual(M.find('outlook', str(self.dir / 'absent.exe'), look=lambda k: [], reg=lambda k: ''), '')
            self.assertEqual(M.find('outlook', '', look=look, reg=lambda k: str(self.dir / 'disparu.exe')), str(ol))

    def test_registry_and_real_launch_closed_in_tests(self):
        M = MCL()
        calls = []
        fake_winreg = mock.MagicMock()
        fake_winreg.OpenKey.side_effect = lambda *a, **k: calls.append(a)
        with mock.patch.dict(sys.modules, {'winreg': fake_winreg}):
            self.assertEqual(M.registry_path('thunderbird'), '')
        self.assertEqual(calls, [])                      # VECTORDRIVE_MAIL_CLIENTS=0 : jamais ouvert
        with self.assertRaises(M.ClientError):
            M._popen([self.exe['thunderbird'], '-compose', "to='x@exemple.test'"])


class Thunderbird(Base):
    """thunderbird -compose : texte par fichier, pièces en file:///, valeurs qui ne coupent jamais la ligne."""

    def test_compose_with_attachments(self):
        files = self.pieces()
        text = 'Bonjour Élise,\n\nVeuillez trouver ci-joint : le BAT, le devis (« 12 € »), l\'essai.\n\nCordialement,'
        got = MCL().compose('thunderbird', self.exe['thunderbird'], 'demande@exemple.test',
                            "Re: Plaques, l'essai", text, files, base=self.dir / 'travail')
        self.assertEqual((got['cible'], got['voie']), ('thunderbird', 'compose'))
        self.assertEqual(self.fake.calls[0][:2], [self.exe['thunderbird'], '-compose'])
        f = self.fake.got()
        self.assertEqual(f['argv'][0], '-compose')
        self.assertEqual(len(f['argv']), 2)
        kv = f['champs']
        self.assertEqual(set(kv), {'to', 'subject', 'message', 'format', 'attachment'})   # jamais rien d'autre
        self.assertEqual(kv['to'], 'demande@exemple.test')
        self.assertEqual(kv['subject'], 'Re: Plaques, l’essai')                    # l'apostrophe ne coupe rien
        self.assertEqual(kv['format'], '2')
        self.assertEqual(f['texte'], text)
        self.assertEqual({os.path.normcase(os.path.abspath(p)): v for p, v in f['pieces'].items()},
                         {os.path.normcase(os.path.abspath(p)): pathlib.Path(p).read_bytes().hex() for p in files})
        self.assertTrue(pathlib.Path(got['dossier']).is_relative_to(self.dir / 'travail'))

    def test_without_recipient_and_refusals(self):
        M = MCL()
        M.compose('thunderbird', self.exe['thunderbird'], '', 'Objet', 'Texte', [], base=self.dir / 't')
        self.assertNotIn('to', self.fake.got()['champs'])
        self.assertNotIn('attachment', self.fake.got()['champs'])
        n = len(self.fake.calls)
        with self.assertRaises(M.ClientError):           # l'apostrophe dans l'adresse : refusée (repli .eml)
            M.compose('thunderbird', self.exe['thunderbird'], "o'brien@exemple.test", 'O', 'T', [], base=self.dir / 't')
        with self.assertRaises(ValueError):              # pièce absente : dite avant tout lancement
            M.compose('thunderbird', self.exe['thunderbird'], 'a@exemple.test', 'O', 'T', [str(self.dir / 'non.pdf')],
                      base=self.dir / 't')
        with self.assertRaises(M.ClientError):           # programme introuvable
            M.compose('thunderbird', str(self.dir / 'absent.exe'), 'a@exemple.test', 'O', 'T', [], base=self.dir / 't')
        with mock.patch.object(M.MC, 'MAX_ATTACH', 10), self.assertRaises(ValueError):   # trop lourdes
            M.compose('thunderbird', self.exe['thunderbird'], 'a@exemple.test', 'O', 'T', self.pieces(),
                      base=self.dir / 't')
        self.assertEqual(len(self.fake.calls), n)
        folders = list((self.dir / 't').iterdir())
        self.assertEqual(len(folders), 1)                # seul celui du message ouvert : aucun dossier vide laissé
        self.assertTrue((folders[0] / 'message.txt').is_file())

    def test_network_paths_kept(self):
        """Pièces sur un lecteur réseau monté (P:\\) ou un partage (\\\\serveur\\…) : le chemin gardé tel quel (jamais
        `resolve`, qui ferait d'un lecteur monté un chemin \\\\serveur\\…), adresse que Thunderbird retrouve."""
        M = MCL()
        unc = '\\\\serveur\\Partage\\BAT 1, n°1 l’essai \'b\'.pdf'
        drive = 'P:\\Clients\\D\'Amico\\BAT PL-204, n1.pdf'
        with mock.patch('os.path.realpath', side_effect=AssertionError('realpath')), \
                mock.patch.object(pathlib.Path, 'resolve', side_effect=AssertionError('resolve')):
            u1, u2 = M.file_uri(unc), M.file_uri(drive)
        self.assertEqual(u1, 'file://serveur/Partage/BAT%201%2C%20n%C2%B01%20l%E2%80%99essai%20%27b%27.pdf')
        self.assertEqual(u2, 'file:///P:/Clients/D%27Amico/BAT%20PL-204%2C%20n1.pdf')
        ns = {}
        exec(FAKE.split('if args[:1]')[0].replace('log, args = sys.argv[1], sys.argv[2:]', 'args = []'), ns)
        self.assertEqual(ns['path_of'](u1), unc)        # relue comme le fait Thunderbird : le même fichier
        self.assertEqual(ns['path_of'](u2).replace('/', '\\'), drive)
        for u in (u1, u2):
            self.assertNotIn(',', u)
            self.assertNotIn("'", u)
        files = self.pieces()                            # et le lanceur reçoit ce chemin, pas un autre
        with mock.patch('os.path.realpath', side_effect=AssertionError('realpath')):
            M.compose('thunderbird', self.exe['thunderbird'], 'a@exemple.test', 'O', 'T', files, base=self.dir / 'w')
        self.assertEqual(sorted(os.path.normcase(p) for p in self.fake.got()['pieces']),
                         sorted(os.path.normcase(os.path.abspath(p)) for p in files))

    def test_apostrophe_folder_control_chars_and_cleanup(self):
        M = MCL()
        base = self.dir / "D'Amico" / 'travail'
        with self.assertRaises(M.ClientError):           # compte « D'Amico » : repli .eml proposé (ClientError)
            M.compose('thunderbird', self.exe['thunderbird'], 'a@exemple.test', 'O', 'T', [], base=base)
        self.assertEqual(list(base.iterdir()), [])
        M.compose('thunderbird', self.exe['thunderbird'], 'a@\x00exemple.test', 'Re:\x00 Plaques\x07', 'T', [],
                  base=self.dir / 'w')
        kv = self.fake.got()['champs']
        self.assertEqual((kv['to'], kv['subject']), ('a@ exemple.test', 'Re: Plaques'))

        def refused(argv):
            raise ValueError('embedded null character')
        for kind in ('thunderbird', 'outlook'):
            with mock.patch.object(M, 'LAUNCH', refused), self.assertRaises(M.ClientError):
                M.compose(kind, self.exe[kind], 'a@exemple.test', 'O', 'T', [], base=self.dir / 'v')
        self.assertEqual(list((self.dir / 'v').iterdir()), [])

    def test_launch_error_cleans_and_says(self):
        M = MCL()

        def broken(argv):
            raise OSError(2, 'introuvable')
        with mock.patch.object(M, 'LAUNCH', broken):
            with self.assertRaises(M.ClientError) as cm:
                M.compose('thunderbird', self.exe['thunderbird'], 'a@exemple.test', 'O', 'T', [], base=self.dir / 'w')
        self.assertIn('Thunderbird ne se lance pas', str(cm.exception))
        self.assertEqual(list((self.dir / 'w').iterdir()), [])

    def test_old_work_folders_removed(self):
        M = MCL()
        base = self.dir / 'w'
        old = base / 'mail_vieux'
        old.mkdir(parents=True)
        (old / 'message.txt').write_text('x', encoding='utf-8')
        mine = base / 'autre_fichier.txt'
        mine.write_text('gardé', encoding='utf-8')
        past = time.time() - (M.KEEP_DAYS + 1) * 86400
        os.utime(old, (past, past))
        recent = base / 'mail_recent'
        recent.mkdir()
        new = M.work_dir(base)
        self.assertFalse(old.exists())
        self.assertTrue(recent.is_dir() and mine.is_file() and new.is_dir())


class Outlook(Base):
    """Outlook classique : le .eml X-Unsent ouvert par /eml (d'office), ou /c ipm.note /m … /a … (une pièce)."""

    def test_eml_way_all_pieces_and_thread(self):
        files = self.pieces()
        text = 'Bonjour,\n\nCi-joint le BAT et le devis : 12 € HT.\n'
        got = MCL().compose('outlook', self.exe['outlook'], 'demande@exemple.test', 'Re: Plaques', text, files,
                            in_reply_to='essai-1@exemple.test', categories=['Devis', 'BAT'], base=self.dir / 'w')
        self.assertEqual(got['voie'], 'eml')
        f = self.fake.got()
        self.assertEqual(f['argv'][0], '/eml')
        m = eml_of(f['eml'])
        self.assertEqual(m['X-Unsent'], '1')                 # Outlook l'ouvre en nouveau message à envoyer
        self.assertEqual((m['To'], m['Subject'], m['In-Reply-To']),
                         ('demande@exemple.test', 'Re: Plaques', '<essai-1@exemple.test>'))
        self.assertIn('Devis', m['Keywords'])
        self.assertEqual(m.get_body(('plain',)).get_content().replace('\r\n', '\n'), text)
        self.assertEqual({p.get_filename(): p.get_content() for p in m.iter_attachments()},
                         {pathlib.Path(p).name: pathlib.Path(p).read_bytes() for p in files})

    def test_eml_name_always_eml(self):
        M = MCL()
        self.assertEqual(M.eml_name('Re: Devis 12/2024'), 'Re_ Devis 12-2024.eml')
        for subject in ('Devis 12/', 'a/..', '', '..', '\\\\x\\y', 'CON', 'Re:\x00 a'):
            name = M.eml_name(subject)
            self.assertTrue(name.endswith('.eml') and len(name) > 4 and '/' not in name and '\\' not in name, name)
        got = M.compose('outlook', self.exe['outlook'], 'a@exemple.test', 'Devis 12/', 'T', [], base=self.dir / 'w')
        self.assertTrue(got['argv'][-1].endswith('.eml'))

    def test_command_line_way(self):
        M = MCL()
        files = self.pieces()[:1]
        text = 'Bonjour,\nle BAT & le devis : 12 € « HT ».'
        got = M.compose('outlook', self.exe['outlook'], 'demande@exemple.test', 'Re: Plaques & co', text, files,
                        mode='ligne', base=self.dir / 'w')
        self.assertEqual(got['voie'], 'ligne')
        f = self.fake.got()
        self.assertEqual(f['argv'][:3], ['/c', 'ipm.note', '/m'])
        to, _, query = f['mailto'].partition('?')
        self.assertNotIn(' ', f['mailto'])
        self.assertNotIn('"', f['mailto'])
        fields = dict(part.split('=', 1) for part in query.split('&'))
        self.assertEqual(unquote(to), 'demande@exemple.test')
        self.assertEqual(unquote(fields['subject']), 'Re: Plaques & co')
        self.assertEqual(unquote(fields['body']), text.replace('\n', '\r\n'))
        self.assertEqual(f['piece'], [files[0], pathlib.Path(files[0]).read_bytes().hex()])
        # deux pièces, ou un texte trop long : le .eml
        self.assertEqual(M.compose('outlook', self.exe['outlook'], 'a@exemple.test', 'O', 'T', self.pieces(),
                                   mode='ligne', base=self.dir / 'w')['voie'], 'eml')
        self.assertEqual(M.compose('outlook', self.exe['outlook'], 'a@exemple.test', 'O', 'x' * 3000, [],
                                   mode='ligne', base=self.dir / 'w')['voie'], 'eml')


def make_profile(appdata: pathlib.Path) -> dict:
    """Un profil de Thunderbird fabriqué : Dossiers locaux (Inbox et un sous-dossier), un compte IMAP, des fichiers
    qui ne sont pas des dossiers de courrier, et un second profil (non par défaut, chemin absolu)."""
    tb = appdata / 'Thunderbird'
    prof = tb / 'Profiles' / 'abcd.default-release'
    other = appdata / 'ailleurs' / 'second'
    local = prof / 'Mail' / 'Local Folders'
    imap = prof / 'ImapMail' / 'imap.exemple.test'
    for d in (local / 'Inbox.sbd', imap, other / 'Mail' / 'Local Folders'):
        d.mkdir(parents=True, exist_ok=True)
    (tb / 'profiles.ini').write_text(
        '[General]\nStartWithLastProfile=1\n\n[Profile1]\nName=second\nIsRelative=0\nPath=' + str(other) +
        '\n\n[Profile0]\nName=default-release\nIsRelative=1\nPath=Profiles/abcd.default-release\nDefault=1\n\n'
        '[Install308046B0AF4A39CB]\nDefault=Profiles/abcd.default-release\nLocked=1\n', encoding='utf-8')
    msgs = [('Paul Essai <demande@exemple.test>', 'Plaques laiton', 'Mon, 01 Dec 2025 10:00:00 +0100', 'm1'),
            ('Lise Test <lise@exemple.test>', "Devis d'un logo", 'Tue, 02 Dec 2025 11:00:00 +0100', 'm2')]
    mbox = ''.join(f'From - Mon Dec  1 10:00:00 2025\nFrom: {fr}\nTo: atelier@exemple.test\nSubject: {su}\n'
                   f'Date: {da}\nMessage-ID: <{mid}@exemple.test>\nX-Mozilla-Status: 0001\n\nBonjour,\n'
                   f'>From the start: 12 plaques.\n\n' for fr, su, da, mid in msgs)
    boxes = {'inbox': local / 'Inbox', 'trash': local / 'Trash', 'sub': local / 'Inbox.sbd' / 'Clients.2024',
             'imap': imap / 'INBOX', 'second': other / 'Mail' / 'Local Folders' / 'Inbox'}
    for p in boxes.values():
        p.write_text(mbox if p == boxes['inbox'] else '', encoding='utf-8', newline='\n')
        p.with_name(p.name + '.msf').write_text('// index', encoding='utf-8')
    for decoy in (local / 'msgFilterRules.dat', local / 'Sent', prof / 'prefs.js', imap / 'filterlog.html'):
        decoy.write_text('x', encoding='utf-8')          # « Sent » sans .msf : pas un dossier connu de Thunderbird
    return boxes


def snapshot(folder: pathlib.Path) -> dict:
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b'')
            for p in sorted(folder.rglob('*'))}


class Boxes(Base):
    """Les dossiers de courrier des profils de Thunderbird : listés par leurs noms, lus sans rien y écrire."""

    def test_listed_in_order_and_never_written(self):
        M = MCL()
        appdata = self.dir / 'AppData'
        boxes = make_profile(appdata)
        before = snapshot(appdata)
        got = M.thunderbird_boxes(appdata)
        labels = [label for label, _p in got]
        self.assertEqual(labels, [
            'default-release › Dossiers locaux › Inbox', 'default-release › Dossiers locaux › Inbox › Clients.2024',
            'default-release › Dossiers locaux › Trash', 'default-release › imap.exemple.test › INBOX',
            'second › Dossiers locaux › Inbox'])
        self.assertEqual(got[0][1], str(boxes['inbox']))
        self.assertEqual(M.box_kind(boxes['sub']), 'thunderbird')
        self.assertEqual(M.box_kind(self.dir / 'b.mailcraft'), 'mailcraft')
        self.assertEqual(M.box_kind(self.dir / 'export.mbox'), 'mbox')
        self.assertEqual(M.origin(boxes['inbox'], 1), 'Thunderbird : dossier « Inbox », message 1')
        self.assertEqual(M.origin(self.dir / 'b.mailcraft', 7), 'MailCraft : boîte « b.mailcraft », message 7')
        from vectordrive.io import mailcraft as MC
        msgs = MC.mbox_messages(str(boxes['inbox']))
        self.assertEqual([m['objet'] for m in msgs], ["Devis d'un logo", 'Plaques laiton'])
        self.assertIn(b'From the start', MC.mbox_bytes(str(boxes['inbox']), 0))
        self.assertEqual(snapshot(appdata), before)      # rien d'écrit, rien d'ajouté dans le profil
        self.assertEqual(M.thunderbird_boxes(self.dir / 'vide'), [])
        self.assertEqual(M.thunderbird_boxes(appdata, limit=2), got[:2])

    def test_real_profiles_never_read_in_tests(self):
        M = MCL()
        if sys.platform == 'win32':                      # %APPDATA% du poste remplacé par tests/__init__.py
            self.assertTrue(pathlib.Path(os.environ['APPDATA']).is_relative_to(tempfile.gettempdir()))
        make_profile(pathlib.Path(os.environ.get('APPDATA') or self.dir))
        with mock.patch.object(M.os.path, 'expanduser', side_effect=AssertionError('profil')):
            self.assertIsNone(M.profiles_dir())          # VECTORDRIVE_MAIL_CLIENTS=0 : seul un appdata donné
            self.assertEqual(M.thunderbird_boxes(), [])


class Window(Base):
    """Depuis la fenêtre : commandes, cibles de la réponse, même mail que le .eml, repli, import, boîte d'Outlook."""

    def setUp(self):
        super().setUp()
        from vectordrive.io import clients as CL
        from vectordrive.ui.main_window import MainWindow
        env = mock.patch.dict(os.environ, {CL.ENV: str(self.dir / 'carnet')})
        env.start()
        self.addCleanup(env.stop)
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        last = mock.patch.object(self.w, '_last_dir', lambda key: str(self.dir))   # jamais le dossier personnel
        last.start()
        self.addCleanup(last.stop)
        none = mock.patch.object(MCL(), 'candidates', lambda kind, env=None: [])  # jamais la messagerie du poste
        none.start()
        self.addCleanup(none.stop)
        self.addCleanup(self.clean)

    def clean(self):
        for k in ('bat/thunderbird', 'bat/outlook', 'bat/outlook_mode', UI().BOX_KEY, UI().TB_BOX_KEY):
            self.w.settings.remove(k)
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
        return bat, quote

    def _eml(self):
        eml = self.w.mail_reply(params={'fichier': str(self.dir / f'réponse {secrets.token_hex(3)}.eml')},
                                exec_dialog=False)
        return BytesParser(policy=policy.default).parsebytes(pathlib.Path(eml['chemin']).read_bytes())

    def test_commands_options_targets(self):
        from vectordrive.ui.options import BY_KEY
        for k in ('thunderbird_import', 'thunderbird_open', 'outlook_open'):
            self.assertIn(k, self.w.A)
        self.assertEqual(self.w.A['outlook_open'].text(), 'Ouvrir dans Outlook…')
        self.assertEqual(BY_KEY['bat/outlook_mode'].default, 'eml')
        for k in ('bat/thunderbird', 'bat/outlook'):
            self.assertIn(k, BY_KEY)
        fields = UI().MC.reply_fields(self.w.canvas.doc.extra)
        dlg = UI().ReplyDialog(self.w, fields, [], eml_path=str(self.dir / 'r.eml'))
        try:
            for kind, label in (('thunderbird', 'Thunderbird'), ('outlook', 'Outlook')):
                dlg.target.setCurrentIndex(dlg.target.findData(kind))
                self.assertEqual(dlg.values()['cible'], kind)
                self.assertEqual(dlg.ok.text(), f'Ouvrir dans {label}')
            dlg.target.setCurrentIndex(dlg.target.findData('eml'))
            self.assertEqual(dlg.ok.text(), 'Créer le mail')
        finally:
            dlg.deleteLater()

    def test_thunderbird_same_mail_as_the_eml(self):
        bat, quote = self._with_request()
        self.w.settings.setValue('bat/thunderbird', self.exe['thunderbird'])
        got = self.w.mail_reply(target='thunderbird', exec_dialog=False)
        self.assertEqual((got['cible'], got['programme']), ('thunderbird', self.exe['thunderbird']))
        self.assertIn('Message ouvert dans Thunderbird (2 pièce(s) jointe(s))', self.w.statusBar().currentMessage())
        f = self.fake.got()
        m = self._eml()
        self.assertEqual((f['champs']['to'], f['champs']['subject']), (m['To'], m['Subject']))
        text = m.get_body(('plain',)).get_content().replace('\r\n', '\n')
        self.assertEqual(f['texte'].rstrip('\n'), text.rstrip('\n'))
        self.assertIn('Devis n° : D-17', f['texte'])                              # le texte standard du formulaire
        self.assertEqual({pathlib.Path(p).name: bytes.fromhex(v) for p, v in f['pieces'].items()},
                         {p.get_filename(): p.get_content() for p in m.iter_attachments()})

    def test_outlook_same_mail_as_the_eml(self):
        self._with_request()
        self.w.settings.setValue('bat/outlook', self.exe['outlook'])
        got = self.w.mail_reply(target='outlook', exec_dialog=False)
        self.assertEqual(got['voie'], 'eml')
        o = eml_of(self.fake.got()['eml'])
        m = self._eml()
        for h in ('To', 'Subject', 'In-Reply-To', 'X-Unsent'):
            self.assertEqual(o[h], m[h], h)
        self.assertEqual(o.get_body(('plain',)).get_content(), m.get_body(('plain',)).get_content())
        self.assertEqual({p.get_filename(): p.get_content() for p in o.iter_attachments()},
                         {p.get_filename(): p.get_content() for p in m.iter_attachments()})
        self.w.settings.setValue('bat/outlook_mode', 'ligne')                     # deux pièces : le .eml quand même
        self.assertEqual(self.w.mail_reply(target='outlook', exec_dialog=False)['voie'], 'eml')

    def test_not_found_falls_back_to_eml(self):
        self._with_request()
        self.assertIsNone(self.w.mail_reply(target='outlook', exec_dialog=False))
        self.assertIn('Outlook introuvable', self.w.statusBar().currentMessage())
        got = self.w.mail_reply(target='thunderbird', params={'repli': 'eml', 'fichier': str(self.dir / 'r.eml')},
                                exec_dialog=False)
        self.assertEqual(got['cible'], 'eml')
        self.assertTrue(pathlib.Path(got['chemin']).is_file())
        self.assertEqual(self.fake.calls, [])                                     # rien lancé

    def test_thunderbird_request_and_journal_origin(self):
        appdata = self.dir / 'AppData'
        boxes = make_profile(appdata)
        before = snapshot(appdata)
        mc = UI().MC.MailCraft('mailcraft-cli-faux')
        dlg = UI().inbox_dialog(self.w, mc, '', 'thunderbird', appdata=appdata)
        try:
            self.assertEqual(dlg.windowTitle(), 'Demande depuis Thunderbird')
            self.assertEqual(dlg.box.text(), str(boxes['inbox']))                 # Inbox d'office
            self.assertEqual(dlg.list.topLevelItemCount(), 2)
            dlg.choose(dlg.choices.findData(str(boxes['sub'])))
            self.assertEqual((dlg.box.text(), dlg.list.topLevelItemCount()), (str(boxes['sub']), 0))
            self.assertEqual(dlg.state.text(), '0 message(s)')   # dossier vide : lu comme .mbox, jamais par MailCraft
        finally:
            dlg.deleteLater()
        seen = {}

        def fake_import(win, name, raw, *, origin='', params=None, exec_dialog=True):
            seen.update(name=name, raw=raw, origin=origin)
            return None
        with mock.patch.object(UI(), 'import_request', fake_import):
            self.w.mailcraft_import(params={'source': 'thunderbird', 'boite': str(boxes['inbox']), 'message': 0},
                                    exec_dialog=False)
        self.assertEqual(seen['origin'], 'Thunderbird : dossier « Inbox », message 0')
        self.assertIn(b'Subject: Plaques laiton', seen['raw'])
        # le dernier dossier de Thunderbird gardé à part : « Demande depuis MailCraft… » garde sa boîte
        self.assertEqual(self.w.settings.value(UI().TB_BOX_KEY), str(boxes['inbox']))
        self.assertIn(self.w.settings.value(UI().BOX_KEY), (None, ''))
        self.assertEqual(snapshot(appdata), before)

    def test_outlook_store_dropped_says_how(self):
        pst = self.dir / 'Outlook.pst'
        pst.write_bytes(b'!BDN' + secrets.token_bytes(64))
        n = sum(len(L.items) for L in self.w.canvas.doc.layers)
        with mock.patch('PySide6.QtWidgets.QMessageBox.exec', side_effect=AssertionError('fenêtre')):
            self.w._file_dropped(str(pst), 0.0, 0.0)
        self.assertIn('Boîte d’Outlook', self.w.statusBar().currentMessage())
        self.assertEqual(sum(len(L.items) for L in self.w.canvas.doc.layers), n)


if __name__ == '__main__':
    unittest.main()
