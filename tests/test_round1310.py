"""Round « rbatmail2 » (réponse du 09/12 : « Mails boite propre à chaque technicien (roundcube) avec utilisation de
outlook ou thunderbird ») : BAT depuis un mail, étape 2.
Des .msg FABRIQUÉS ici par un petit générateur de fichiers composés (MS-CFB, version 3 — jamais un vrai message,
aucune messagerie, aucun réseau) lus par io/cfb.py et io/msg_file.py ; des fichiers composés malformés (boucles,
tailles absurdes, secteurs hors du fichier, répertoire rebouclé) refusés proprement ; le glisser d'Outlook ou de
Thunderbird simulé par un QMimeData (FileGroupDescriptorW / FileContents, adresse imap://) ; un .eml qui arrive dans
un dossier suivi temporaire proposé sans rien créer."""
import datetime
import os
import pathlib
import struct
import tempfile
import unittest
from email.message import EmailMessage
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rbatmail2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = 'avant : aucun lecteur .msg, aucun glisser depuis la messagerie, aucun suivi des téléchargements'
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm" viewBox="0 0 40 20">'
       b'<rect x="0" y="0" width="40" height="20" fill="none" stroke="black"/></svg>')
BIG_SVG = SVG[:-6] + b'<!--' + b' ' * 6000 + b'-->' + SVG[-6:]       # plus de 4096 octets : secteurs normaux
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64
BODY = ('Bonjour,\r\n\r\nMerci de chiffrer 12 plaques en laiton de 80 x 40 mm, épaisseur 1,5 mm, pour le 22/12.\r\n'
        'Réf. : CMD-2026-204\r\n\r\nCordialement,\r\nJeanne')
WHEN = datetime.datetime(2026, 12, 8, 9, 15, tzinfo=datetime.timezone.utc)
ENDOFCHAIN, FREESECT, FATSECT, NOSTREAM = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD, 0xFFFFFFFF


def need(name):
    """Le module neuf `name` du round, ou l'échec qui dit qu'il manque (arbre d'avant)."""
    import importlib
    try:
        return importlib.import_module(name)
    except ImportError:
        raise AssertionError(BEFORE) from None


# --- générateur de fichiers composés (MS-CFB versions 3 et 4) ------------------------------------------------------
def cfb_bytes(tree: dict, bad: str = '', version: int = 3, filler: int = 0) -> bytes:
    """Un fichier composé : `tree` {nom : octets (flux) ou dict (stockage)}. Frères chaînés par la droite ; petits
    flux (< 4096 octets) dans le flux miniature ; `version` 3 (secteurs de 512) ou 4 (4096). `bad` : un défaut voulu
    (essais des fichiers malformés) ; 'share' : tous les stockages « __attach… » partagent les enfants du premier, dont
    le flux des propriétés est suivi de `filler` mini-secteurs chaînés (pire cas en temps) ; 'share_inner' : tous les
    messages joints (« __substg1.0_3701000D ») partagent les enfants du premier."""
    ss = 512 if version == 3 else 4096
    per = ss // 4
    entries = [{'name': 'Root Entry', 'type': 5, 'left': NOSTREAM, 'right': NOSTREAM, 'child': NOSTREAM,
                'start': ENDOFCHAIN, 'size': 0, 'data': None}]

    def add(sid, d):
        prev = None
        for name in sorted(d):
            v = d[name]
            e = {'name': name, 'type': 1 if isinstance(v, dict) else 2, 'left': NOSTREAM, 'right': NOSTREAM,
                 'child': NOSTREAM, 'start': ENDOFCHAIN, 'size': 0, 'data': None if isinstance(v, dict) else v}
            entries.append(e)
            me = len(entries) - 1
            if prev is None:
                entries[sid]['child'] = me
            else:
                entries[prev]['right'] = me
            prev = me
            if isinstance(v, dict):
                add(me, v)
    add(0, tree)
    mini, minifat, big, linked = bytearray(), [], [], False
    for e in entries:
        data = e['data']
        if data is None:
            continue
        e['size'] = len(data)
        if not data:
            continue
        if len(data) < 4096:
            first = len(mini) // 64
            n = -(-len(data) // 64)
            mini += data + b'\x00' * (n * 64 - len(data))
            minifat += [first + i + 1 for i in range(n - 1)] + [ENDOFCHAIN]
            e['start'] = first
            if bad == 'share' and filler and not linked and e['name'] == '__properties_version1.0':
                linked = True                            # sa chaîne continue sur `filler` mini-secteurs
                start = len(mini) // 64
                minifat[-1] = start
                mini += b'\x00' * (64 * filler)
                minifat += [start + i + 1 for i in range(filler - 1)] + [ENDOFCHAIN]
        else:
            big.append(e)
    if bad == 'mini_loop':                               # le 1er petit flux reboucle sur son premier mini-secteur
        minifat[0] = 0
    if bad == 'share':
        att = [e for e in entries if e['type'] == 1 and e['name'].startswith('__attach')]
        for e in att[1:]:
            e['child'] = att[0]['child']
    if bad == 'share_inner':                             # tous les messages joints partagent les enfants du premier
        inner = [e for e in entries if e['type'] == 1 and e['name'] == '__substg1.0_3701000D']
        for e in inner[1:]:
            e['child'] = inner[0]['child']
    regions = []                                         # (entrée ou nom, octets)
    for e in big:
        regions.append((e, e['data']))
    if mini:
        regions.append(('mini', bytes(mini)))
        entries[0]['size'] = len(mini)
    if minifat:
        regions.append(('minifat', struct.pack(f'<{len(minifat)}I', *minifat)))
    while len(entries) % (ss // 128):
        entries.append(None)
    dirraw = []
    starts, fat, n = {}, [], 0
    for key, data in regions + [('dir', b'\x00' * (len(entries) * 128))]:
        k = -(-len(data) // ss)
        starts[id(key) if isinstance(key, dict) else key] = (n, k)
        fat += [n + i + 1 for i in range(k - 1)] + [ENDOFCHAIN]
        n += k
    for e in big:
        e['start'] = starts[id(e)][0]
    if mini:
        entries[0]['start'] = starts['mini'][0]
    n_fat = 1
    while n_fat * per < n + n_fat:
        n_fat += 1
    fat_secs = list(range(n, n + n_fat))
    fat += [FATSECT] * n_fat
    fat += [FREESECT] * (n_fat * per - len(fat))
    dir_start = starts['dir'][0]
    if bad == 'fat_loop':                                # la chaîne du répertoire revient sur elle-même
        fat[dir_start] = dir_start
    if bad == 'fat_out':                                 # la chaîne du répertoire sort du fichier
        fat[dir_start] = 10 ** 6
    for i, e in enumerate(entries):
        if e is None:
            dirraw.append(b'\x00' * 64 + struct.pack('<HBBIII', 0, 0, 0, NOSTREAM, NOSTREAM, NOSTREAM) + b'\x00' * 48)
            continue
        name = e['name'].encode('utf-16-le')
        size = e['size']
        if bad == 'huge32' and e['type'] == 2:
            size = 0xFFFFFF00                            # taille absurde : plus grande que le fichier
        right = e['right']
        if bad == 'dir_loop' and i == 1:
            right = 1                                    # un frère qui pointe sur lui-même
        if bad == 'dir_out' and i == 1:
            right = 99999                                # un frère hors du répertoire
        dirraw.append(name + b'\x00' * (64 - len(name)) + struct.pack('<HBB', len(name) + 2, e['type'], 1)
                   + struct.pack('<III', e['left'], right, e['child']) + b'\x00' * 36
                   + struct.pack('<IQ', e['start'], size))
    regions.append(('dir', b''.join(dirraw)))
    body = b''
    for key, data in regions:
        body += data + b'\x00' * (-len(data) % ss)
    body += struct.pack(f'<{len(fat)}I', *fat)
    difat = fat_secs + [FREESECT] * (109 - len(fat_secs))
    n_fat_head, difat_start, n_difat = n_fat, ENDOFCHAIN, 0
    if bad == 'nfat':
        n_fat_head = 10 ** 6
    if bad == 'nfat_file':                               # permis avant (≤ secteurs du fichier), plus maintenant
        n_fat_head = (len(body) // ss) - 1
    if bad == 'difat_dup':                               # le même secteur de FAT cité deux fois
        n_fat_head, difat[1] = 2, difat[0]
    if bad == 'difat_loop':                              # un secteur de DIFAT dont le suivant est lui-même
        difat_start, n_difat = n + n_fat, 2
        body += struct.pack(f'<{per}I', *([FREESECT] * (per - 1) + [n + n_fat]))
    minifat_start = starts['minifat'][0] if minifat else ENDOFCHAIN
    head = struct.pack('<8s16sHHHHH6sIIIIIIIII', b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1', b'\x00' * 16, 0x3E, version,
                       0xFFFE, 9 if version == 3 else 12, 6, b'\x00' * 6, 0 if version == 3 else starts['dir'][1],
                       n_fat_head, dir_start, 0, 4096, minifat_start, -(-len(minifat) * 4 // ss), difat_start,
                       n_difat) + struct.pack('<109I', *difat)
    head += b'\x00' * (ss - len(head))                   # version 4 : l'en-tête occupe un secteur de 4096
    out = head + body
    if bad == 'truncated':
        out = out[:len(out) // 2]
    return out


# --- messages .msg fabriqués (MS-OXMSG) ---------------------------------------------------------------------------
def u(s: str) -> bytes:
    return s.encode('utf-16-le')


def props(header: int, items) -> bytes:
    """Le flux des propriétés fixes : `header` octets d'en-tête puis (identifiant, type, valeur 8 octets)."""
    return b'\x00' * header + b''.join(struct.pack('<HHI8s', t, pid, 6, v) for pid, t, v in items)


def filetime(dt) -> bytes:
    delta = dt - datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
    return struct.pack('<Q', (delta.days * 86400 + delta.seconds) * 10 ** 7)


def long8(v: int) -> bytes:
    return struct.pack('<i', v) + b'\x00' * 4


def attach(name, data, mime='application/octet-stream', hidden=False, cid=''):
    d = {'__properties_version1.0': props(8, [(0x3705, 0x0003, long8(1))] +
                                         ([(0x7FFE, 0x000B, long8(1))] if hidden else [])),
         '__substg1.0_3707001F': u(name), '__substg1.0_370E001F': u(mime), '__substg1.0_37010102': data}
    if cid:
        d['__substg1.0_3712001F'] = u(cid)
    return d


def message(subject='TR: Demande de prix plaques', name='Jeanne Essai', smtp='contact@durand-gravure.example',
            body=BODY, attachments=(), embedded=None, top=True, extra=None) -> dict:
    d = {'__properties_version1.0': props(32 if top else 24, [(0x0E06, 0x0040, filetime(WHEN)),
                                                             (0x3FFD, 0x0003, long8(1252))]),
         '__substg1.0_0037001F': u(subject), '__substg1.0_0C1A001F': u(name)}
    if smtp:
        d['__substg1.0_5D01001F'] = u(smtp)
    if body is not None:
        d['__substg1.0_1000001F'] = u(body)
    for i, a in enumerate(attachments):
        d[f'__attach_version1.0_#{i:08X}'] = a
    if embedded is not None:
        d[f'__attach_version1.0_#{len(attachments):08X}'] = {
            '__properties_version1.0': props(8, [(0x3705, 0x0003, long8(5))]), '__substg1.0_3701000D': embedded}
    d.update(extra or {})
    if top:
        d['__nameid_version1.0'] = {}
    return d


def make_msg(folder, name='demande.msg', **kw) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    p.write_bytes(cfb_bytes(message(**kw)))
    return p


ATTS = (attach('logo client.svg', BIG_SVG, 'image/svg+xml'), attach('plan.pdf', b'MZ pas un PDF', 'application/pdf'),
        attach('outil.exe', b'MZ\x90\x00'), attach('image001.png', PNG, 'image/png', hidden=True, cid='i1'))


def make_eml_bytes() -> bytes:
    m = EmailMessage()
    m['From'] = 'Paul Essai <contact@durand-gravure.example>'
    m['Subject'] = 'Demande badges'
    m['Date'] = 'Tue, 08 Dec 2026 10:30:00 +0100'
    m.set_content('Bonjour, 30 badges inox 60 x 20 mm. Merci')
    m.add_attachment(SVG, maintype='image', subtype='svg+xml', filename='badge.svg')
    return bytes(m)


def descriptor(names, wide=True) -> bytes:
    """Un FileGroupDescriptor(W) de Windows : un compte puis un FILEDESCRIPTOR par fichier."""
    size, enc, width = (592, 'utf-16-le', 520) if wide else (332, 'cp1252', 260)
    out = struct.pack('<I', len(names))
    for n in names:
        raw = n.encode(enc)
        out += struct.pack('<I', 0x40) + b'\x00' * 68 + raw + b'\x00' * (width - len(raw))
        assert len(out) % size == 4
    return out


def virtual(name, data, wide=True) -> QMimeData:
    md = QMimeData()
    fmt = 'FileGroupDescriptorW' if wide else 'FileGroupDescriptor'
    md.setData(f'application/x-qt-windows-mime;value="{fmt}"', descriptor([name] if isinstance(name, str) else name,
                                                                          wide))
    md.setData('application/x-qt-windows-mime;value="FileContents"', data)
    return md


class Cfb(unittest.TestCase):
    def test_read_small_and_big_streams(self):
        cfb = need('vectordrive.io.cfb')
        for version in (3, 4):                                                # secteurs de 512 et de 4096
            with self.subTest(version=version):
                big = BIG_SVG * (3 if version == 4 else 1)
                cf = cfb.CompoundFile(cfb_bytes({'petit': b'abc' * 10, 'dossier': {'grand': big, 'vide': b''}},
                                                version=version))
                self.assertEqual(cf.ssize, 512 if version == 3 else 4096)
                self.assertEqual(sorted(cf.children(cf.root)), ['dossier', 'petit'])
                self.assertEqual(cf.read(cf.find('petit')), b'abc' * 10)
                self.assertEqual(cf.read(cf.find('DOSSIER/Grand')), big)       # noms sans casse
                self.assertEqual(cf.read(cf.find('dossier/grand'), 10), big[:10])
                self.assertEqual(cf.read(cf.find('dossier/vide')), b'')
                self.assertIsNone(cf.find('dossier/absent'))
                from array import array
                self.assertIsInstance(cf.fat, array)                           # 4 octets par entrée
                self.assertIsInstance(cf.minifat, array)

    def test_malformed_refused(self):
        cfb = need('vectordrive.io.cfb')
        tree = {'petit': b'abc' * 10, 'grand': BIG_SVG}
        for bad in ('fat_loop', 'fat_out', 'dir_loop', 'dir_out', 'nfat', 'truncated', 'difat_loop', 'difat_dup',
                    'nfat_file'):
            with self.subTest(bad=bad), self.assertRaises(cfb.CfbError):
                cf = cfb.CompoundFile(cfb_bytes(tree, bad))
                for e in cf.children(cf.root).values():
                    cf.read(e)
        with mock.patch.object(cfb, 'MAX_ENTRIES', 2), self.assertRaises(cfb.CfbError):     # répertoire borné
            cfb.CompoundFile(cfb_bytes(tree))
        cf = cfb.CompoundFile(cfb_bytes({'a': b'z' * 200, 'grand': BIG_SVG}, 'mini_loop'))   # mini-FAT en boucle
        with self.assertRaises(cfb.CfbError):
            cf.read(cf.find('a'))
        cf = cfb.CompoundFile(cfb_bytes(tree, 'huge32'))                      # taille absurde : refusée, pas lue
        with self.assertRaises(cfb.CfbError):
            cf.read(cf.find('petit'))
        for raw in (b'', b'pas un fichier', b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 600):
            with self.assertRaises(cfb.CfbError):
                cfb.CompoundFile(raw)
        with mock.patch.object(cfb, 'MAX_FILE', 1000), self.assertRaises(cfb.CfbError):
            cfb.CompoundFile(cfb_bytes(tree))
        cf = cfb.CompoundFile(cfb_bytes({'d': {f's{i}': b'x' for i in range(20)}, 'grand': BIG_SVG}))
        cf.walk_budget, cf.budget = 5, 100               # sous-arbre ou flux partagés par mille stockages : bornés
        with self.assertRaises(cfb.CfbError):
            cf.children(cf.find('d'))
        with self.assertRaises(cfb.CfbError):
            cf.read(cf.find('grand'))
        self.assertTrue(issubclass(cfb.CfbError, ValueError))


class Msg(unittest.TestCase):
    def setUp(self):
        need('vectordrive.io.msg_file')
        from vectordrive.io import mail_request
        self.mr = mail_request
        self.dir = pathlib.Path(tempfile.mkdtemp())

    def test_msg_read_like_eml(self):
        inner = message(subject='Demande initiale', body='Il faut aussi 3 plaques inox 30 x 10 mm.',
                        attachments=(attach('detail.dxf', b'0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n'),),
                        top=False)
        req = self.mr.read_eml(make_msg(self.dir, attachments=ATTS, embedded=inner))
        self.assertEqual(req.subject, 'TR: Demande de prix plaques')
        self.assertEqual((req.sender_name, req.sender), ('Jeanne Essai', 'contact@durand-gravure.example'))
        self.assertEqual(req.date, WHEN.astimezone().strftime('%d/%m/%Y %H:%M'))
        self.assertIn('12 plaques en laiton', req.text)
        self.assertIn('3 plaques inox', req.text)                            # le message joint lu aussi
        self.assertEqual(req.name, 'demande.msg')
        by = {a.name: a for a in req.attachments}
        self.assertEqual(sorted(by), ['detail.dxf', 'image001.png', 'logo client.svg', 'outil.exe', 'plan.pdf'])
        self.assertTrue(by['logo client.svg'].ok)
        self.assertEqual(by['logo client.svg'].data, BIG_SVG)
        self.assertTrue(by['detail.dxf'].ok)                                 # pièce du message joint
        self.assertFalse(by['outil.exe'].ok)                                 # jamais écrite
        self.assertFalse(by['plan.pdf'].ok)                                  # signature qui contredit l'extension
        self.assertTrue(by['image001.png'].inline)                           # masquée : pas cochée d'office
        h = self.mr.hints(req.subject + '\n' + req.text)
        self.assertEqual((h.quantity, h.dims[0], h.thickness, h.material, h.reference),
                         (12, (80.0, 40.0), 1.5, 'Laiton', 'CMD-2026-204'))
        written, errors = self.mr.extract(req, self.dir / 'pj')
        self.assertEqual(sorted(written), ['detail.dxf', 'image001.png', 'logo client.svg'])
        self.assertEqual(errors, [])

    def test_renamed_html_exchange_and_bounds(self):
        heads = 'From: "Jeanne" <jeanne@lambda.example>\r\nDate: Tue, 08 Dec 2026 11:00:00 +0100\r\n'
        p = make_msg(self.dir, name='renomme.eml', smtp='', body=None, extra={
            '__substg1.0_0C1F001F': u('/O=EXCHANGE/OU=GROUPE/CN=RECIPIENTS/CN=JEANNE'),
            '__substg1.0_007D001F': u(heads),
            '__substg1.0_10130102': b'<html><body><p>Il faut <b>8 badges</b></p><script>x()</script></body></html>'})
        req = self.mr.read_eml(p)                                            # reconnu à son contenu
        self.assertEqual(req.sender, 'jeanne@lambda.example')                # jamais l'adresse interne Exchange
        self.assertIn('8 badges', req.text)
        self.assertNotIn('x()', req.text)
        big = make_msg(self.dir, name='gros.msg', attachments=(attach('gros.svg', BIG_SVG),))
        with mock.patch.object(self.mr, 'MAX_PART', 100):
            a = self.mr.read_eml(big).attachments[0]
        self.assertFalse(a.ok)
        self.assertEqual((a.size, a.data), (0, b''))                         # refusée avant lecture
        self.assertIn('trop grosse', a.reason)
        many = make_msg(self.dir, name='nombreuses.msg', attachments=[attach(f'p{i}.svg', SVG) for i in range(5)])
        with mock.patch.object(self.mr, 'MAX_PARTS', 3):
            req = self.mr.read_eml(many)
        self.assertEqual((len(req.attachments), req.skipped), (3, 2))

    def test_malformed_msg_said(self):
        good = cfb_bytes(message(attachments=ATTS))
        for i, raw in enumerate((good[:len(good) // 2], cfb_bytes(message(), 'fat_loop'),
                                 cfb_bytes(message(), 'dir_loop'), cfb_bytes({'WordDocument': b'x' * 100}))):
            p = self.dir / f'abime{i}.msg'
            p.write_bytes(raw)
            with self.subTest(i=i), self.assertRaises(self.mr.MsgNotRead) as cm:
                self.mr.read_eml(p)
            self.assertIn('.eml', str(cm.exception))
        p = self.dir / 'texte.msg'
        p.write_bytes(b'Pas un fichier compose')
        with self.assertRaises(self.mr.MsgNotRead):
            self.mr.read_eml(p)
        self.assertEqual(self.mr.read_data('x.eml', make_eml_bytes()).path, '')   # en mémoire : sans chemin

    def test_worst_case_time_and_rare_cases(self):
        """Relecture : des milliers de pièces qui partagent un flux au bout d'une longue chaîne : lu (ou refusé) en
        moins de 2 s ; objet OLE incorporé, message joint trop imbriqué, page de code des textes 8 bits."""
        import time
        msg_file = need('vectordrive.io.msg_file')
        forged = cfb_bytes(message(attachments=[attach('p0.svg', SVG)] + [{} for _ in range(2999)]), 'share',
                           filler=60000)
        t0 = time.perf_counter()
        try:
            req = self.mr.read_data('forge.msg', forged)
            self.assertEqual(len(req.attachments), self.mr.MAX_PARTS)
            self.assertGreater(req.skipped, 2900)                            # comptées, jamais lues
        except self.mr.MsgNotRead:
            pass
        self.assertLess(time.perf_counter() - t0, 2.0)
        ole = {'__properties_version1.0': props(8, [(0x3705, 0x0003, long8(6))]),
               '__substg1.0_3707001F': u('objet.bin'), '__substg1.0_3701000D': {'contenu': b'MZ'}}
        cp = {'__properties_version1.0': props(32, [(0x3FFD, 0x0003, long8(1252)), (0x3FDE, 0x0003, long8(65001))]),
              '__substg1.0_0042001E': 'Café Dupont'.encode('cp1252')}
        inner = message(subject='Profond', body='texte profond', top=False)
        raw = cfb_bytes(message(name='', attachments=(ole,), embedded=inner, extra=cp))
        with mock.patch.object(msg_file, 'MAX_NEST', 0):
            req = self.mr.read_data('rares.msg', raw)
        self.assertIn('objet incorporé', req.attachments[0].reason)          # jamais écrit
        self.assertFalse(req.attachments[0].ok)
        self.assertIn('trop imbriqué', req.text)                             # dit, pas ignoré en silence
        self.assertNotIn('texte profond', req.text)
        self.assertEqual(req.sender_name, 'Café Dupont')                     # 3FFD, pas 3FDE, pour PT_STRING8

    def test_shared_html_body_and_total_bounded(self):
        """2e relecture : 60 messages joints sur un même corps HTML de 800 Ko : analysé une fois (plafond total),
        lu en moins de 2 s ; le total des pièces est contrôlé avant la lecture ; idem pour les parties HTML d'un
        .eml."""
        import time
        html = b'<p>Commande 60 badges</p>' + b'<b>' * 266700                  # 800 Ko de balises (le plafond)
        inner = {'__properties_version1.0': props(24, []), '__substg1.0_10130102': html}   # 2 enfants : sous le
        #                                                   budget de parcours du répertoire, donc lu (pas refusé)
        emb = [{'__properties_version1.0': props(8, [(0x3705, 0x0003, long8(5))]),
                '__substg1.0_3701000D': inner if i == 0 else {}} for i in range(60)]
        forged = cfb_bytes(message(attachments=emb), 'share_inner')
        self.assertLess(len(forged), 2 * 1024 * 1024)
        t0 = time.perf_counter()
        req = self.mr.read_data('joints.msg', forged)                        # avant : budget épuisé → illisible
        self.assertLess(time.perf_counter() - t0, 2.0)
        self.assertIn('Commande 60 badges', req.text)
        self.assertEqual(req.text.count('Commande 60 badges'), 1)
        two = make_msg(self.dir, name='deux.msg', attachments=(attach('a.svg', BIG_SVG), attach('b.svg', BIG_SVG)))
        with mock.patch.object(self.mr, 'MAX_TOTAL', len(BIG_SVG) + 10):
            a, b = self.mr.read_eml(two).attachments
        self.assertTrue(a.ok)
        self.assertFalse(b.ok)
        self.assertIn('au-delà', b.reason)
        self.assertEqual((b.size, b.data), (0, b''))                         # refusée avant lecture
        self.assertEqual(self.mr.cap_total(['abcd', 'efgh', 'ij'], 6), ['abcd', 'ef'])
        m = EmailMessage()
        m['Subject'] = 'html'
        m.set_content('<p>debut</p>', subtype='html')
        for i in range(3):
            m.add_alternative(f'<p>partie{i}</p>' + 'x' * 100, subtype='html')
        with mock.patch.object(self.mr, 'MAX_TEXT', 30):                      # 120 caractères de HTML en tout
            text = self.mr.read_data('h.eml', bytes(m)).text
        self.assertIn('debut', text)
        self.assertNotIn('partie1', text)


class Drop(unittest.TestCase):
    def setUp(self):
        self.md = need('vectordrive.ui.mail_drop')

    def test_outlook_and_thunderbird_virtual_files(self):
        raw = cfb_bytes(message())
        got = self.md.read_drop(virtual('Demande de prix.msg', raw))
        self.assertEqual((got.name, got.data, got.count, got.url), ('Demande de prix.msg', raw, 1, ''))
        got = self.md.read_drop(virtual(['Un.eml', 'Deux.eml'], make_eml_bytes(), wide=False))
        self.assertEqual((got.name, got.count), ('Un.eml', 2))
        self.assertEqual(self.md.read_drop(virtual('Demande.msg', b'')).data, b'')   # contenu non remis
        self.assertIsNone(self.md.read_drop(virtual('plan.pdf', b'%PDF')))     # une pièce seule : comme avant
        md = virtual('Demande.msg', raw)
        md.setUrls([QUrl.fromLocalFile(str(pathlib.Path(tempfile.mkdtemp()) / 'a.eml'))])
        self.assertIsNone(self.md.read_drop(md))                              # un vrai fichier : chemin d'avant
        md = QMimeData()
        md.setUrls([QUrl('imap://technicien@mail.example:993/fetch%3EUID%3E/INBOX%3E42')])
        self.assertTrue(self.md.read_drop(md).url.startswith('imap://'))
        md = QMimeData()
        md.setData('text/x-moz-message', 'mailbox-message://local/Inbox#12'.encode('utf-16-le'))
        self.assertTrue(self.md.read_drop(md).url.startswith('mailbox-message:'))
        md = QMimeData()
        md.setText('du texte')
        self.assertIsNone(self.md.read_drop(md))
        self.assertEqual(self.md.descriptor_names(b'\xff\xff\xff\xff' + b'\x00' * 10), [])   # compte faux


class Window(unittest.TestCase):
    def setUp(self):
        need('vectordrive.ui.mail_drop')
        from vectordrive.io import clients as CL
        from vectordrive.ui.main_window import MainWindow
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.book = self.dir / 'carnet'                                     # carnet d'essai, jamais le vrai
        env = mock.patch.dict(os.environ, {CL.ENV: str(self.book)})
        env.start()
        self.addCleanup(env.stop)
        CL.add(self.book, 'Durand Gravure', '', courriel='contact@durand-gravure.example')
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        self.addCleanup(self.clean)

    def clean(self):
        for k in ('bat/mail_suivi', 'bat/mail_dossier', 'dossier/mail'):
            self.w.settings.remove(k)
        watch = getattr(self.w, '_mail_watch', None)
        if watch is not None:
            watch.stop()
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def test_msg_file_command_draft(self):
        from vectordrive.io import proof
        p = make_msg(self.dir, attachments=ATTS)
        n = len(self.w.docs)
        got = self.w.bat_from_mail(str(p), params={'dossier': str(self.dir / 'sortie'), 'ouvrir_bat': False},
                                   exec_dialog=False)
        self.assertGreaterEqual(len(self.w.docs), n)
        self.assertEqual(sorted(got['ecrits']), ['logo client.svg'])          # image masquée : pas cochée
        bat = proof.doc_fields(self.w.canvas.doc)
        self.assertEqual((bat['client'], bat['reference'], bat['material']),
                         ('Durand Gravure', 'CMD-2026-204', 'Laiton'))
        self.assertEqual(self.w.canvas.doc.extra['demande_mail']['fichier'], 'demande.msg')

    def test_canvas_drop_from_outlook(self):
        raw = cfb_bytes(message(attachments=ATTS))
        md = virtual('Demande de prix.msg', raw)
        enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier)
        self.w.canvas.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())                                   # le plan de travail l'accepte
        with mock.patch.object(self.w, '_mail_dropped') as f:
            ev = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, md,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier)
            self.w.canvas.dropEvent(ev)
            f.assert_not_called()                                             # le dépôt rend la main d'abord
            self.assertTrue(ev.isAccepted())
            self.assertEqual(ev.dropAction(), Qt.DropAction.CopyAction)       # Maj : copié, jamais déplacé
            QApplication.processEvents()
            f.assert_called_once()
            got = f.call_args[0][0]
        link = QMimeData()                                                    # lien web glissé de Firefox
        link.setData('text/x-moz-url', 'https://exemple.example/page'.encode('utf-16-le'))
        for md2 in (virtual('plan.pdf', b'%PDF'), link):                     # ce qui ne sera pas lu : refusé
            enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, md2, Qt.MouseButton.LeftButton,
                                    Qt.KeyboardModifier.NoModifier)
            enter.ignore()
            self.w.canvas.dragEnterEvent(enter)
            self.assertFalse(enter.isAccepted())
        self.assertEqual((got.name, got.data), ('Demande de prix.msg', raw))
        self.w.settings.setValue('dossier/mail', str(self.dir))             # dossier relatif : le dernier dossier
        from vectordrive.ui.mail_bat_dialog import bat_from_drop
        n = len(self.w.docs)
        out = bat_from_drop(self.w, got, params={'dossier': 'pj', 'ouvrir_bat': False}, exec_dialog=False)
        self.assertGreaterEqual(len(self.w.docs), n)
        self.assertEqual(pathlib.Path(out['ecrits']['logo client.svg']).parent, (self.dir / 'pj').resolve())
        self.assertEqual(self.w.canvas.doc.extra['demande_mail']['fichier'], 'Demande de prix.msg')

    def test_drop_without_content_or_address_only(self):
        from vectordrive.ui.mail_drop import Dropped, read_drop
        from vectordrive.ui.mail_bat_dialog import bat_from_drop
        self.assertIsNone(bat_from_drop(self.w, Dropped('Demande.msg', b'', 1), exec_dialog=False))
        self.assertIn('bureau', self.w.statusBar().currentMessage())        # Outlook : glisser d'abord sur le bureau
        md = QMimeData()
        md.setUrls([QUrl('imap://technicien@mail.example/INBOX/42')])
        self.assertIsNone(bat_from_drop(self.w, read_drop(md), exec_dialog=False))
        self.assertIn('.eml', self.w.statusBar().currentMessage())          # Thunderbird : l'enregistrer en .eml
        got = bat_from_drop(self.w, read_drop(virtual('Badges.eml', make_eml_bytes())),
                            params={'dossier': str(self.dir / 'tb'), 'ouvrir_bat': False}, exec_dialog=False)
        self.assertEqual(sorted(got['ecrits']), ['badge.svg'])               # Thunderbird : .eml virtuel lu
        self.assertEqual(self.w.canvas.doc.extra['demande_mail']['fichier'], 'Badges.eml')

    def test_downloads_watch(self):
        from vectordrive.ui import mail_watch as MW
        from vectordrive.ui.options import value
        self.assertFalse(value(self.w.settings, MW.OPT_ON))                 # éteint d'office
        self.w.apply_options()
        self.assertIsNone(self.w._mail_watch)
        folder = self.dir / 'Téléchargements'
        folder.mkdir()
        (folder / 'ancien.eml').write_bytes(make_eml_bytes())                # déjà là : jamais proposé
        self.w.settings.setValue(MW.OPT_ON, True)
        self.w.settings.setValue(MW.OPT_DIR, str(folder))
        self.w.apply_options()
        watch = self.w._mail_watch
        n = len(self.w.docs)
        self.assertEqual(watch.folder, str(folder))
        (folder / 'Demande badges.eml').write_bytes(make_eml_bytes())
        (folder / 'plan.pdf').write_bytes(b'%PDF-1.4')
        self.assertEqual(watch.check(), [])                                  # taille relevée : attend la suivante
        self.assertIsNone(watch.bar)
        new = watch.check()
        self.assertEqual(new, [str(folder / 'Demande badges.eml')])
        self.assertIn('Demande badges.eml', watch.bar.findChildren(QLabel)
                      [0].text())
        self.assertEqual(watch.check(), [])                                  # proposé une fois
        self.assertNotIn('demande_mail', self.w.canvas.doc.extra)
        self.assertEqual(len(self.w.docs), n)                                # rien créé d'office
        self.assertEqual(sorted(x.name for x in folder.iterdir()), ['Demande badges.eml', 'ancien.eml', 'plan.pdf'])
        with mock.patch.object(self.w, 'bat_from_mail') as f:
            watch.go_button.click()
            f.assert_called_once_with(str(folder / 'Demande badges.eml'))
        self.assertIsNone(watch.bar)
        (folder / 'autre.eml').write_bytes(make_eml_bytes())
        watch.check()
        watch.check()
        watch.close_button.click()                                           # ignoré
        self.assertIsNone(watch.bar)
        now = [1000.0]                                                       # horloge d'essai
        watch.clock = lambda: now[0]
        slow = folder / 'Long.eml'                                           # Firefox : .eml vide, puis rempli
        slow.write_bytes(b'')
        self.assertEqual(watch.check(), [])
        now[0] += MW.MAX_WAIT + 1
        self.assertEqual(watch.check(), [])                                  # mis de côté au bout de 10 min
        self.assertIn('Long.eml', watch.dropped)
        self.assertEqual(watch.check(), [])                                  # inchangé : pas regardé
        slow.write_bytes(make_eml_bytes())                                   # le téléchargement finit
        self.assertEqual(watch.check(), [])                                  # taille changée : regardé à nouveau
        self.assertEqual(watch.check(), [str(slow)])                         # stable : proposé, pas perdu
        watch.dismiss()
        (folder / 'Demande badges.eml').unlink()                             # effacé puis téléchargé à nouveau
        watch.check()
        self.assertNotIn('Demande badges.eml', watch.known)                  # oublié
        (folder / 'Demande badges.eml').write_bytes(make_eml_bytes())
        watch.check()
        self.assertEqual(watch.check(), [str(folder / 'Demande badges.eml')])    # reproposé
        watch.dismiss()
        self.w.settings.setValue(MW.OPT_ON, False)
        self.w.apply_options()
        self.assertIsNone(self.w._mail_watch)


if __name__ == '__main__':
    unittest.main()
