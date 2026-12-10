"""Round « rbatmail » (demande du 08/12 soir) : « Explorer une automatisation des devis BaT depuis les mails reçus et
pjointes ».
Prototype « BAT depuis un mail… » : un .eml FABRIQUÉ ici (jamais un vrai message, aucune messagerie, aucun réseau) lu
sans rien exécuter, ses pièces jointes contrôlées et extraites dans un dossier temporaire, les indices relevés, le
client reconnu dans un carnet d'essai (temporaire), la fenêtre de relecture, le brouillon créé (onglet, plaque,
cartouche du BAT, devis, informations, demande gardée dans le .vdz), un .msg refusé, la commande et le
glisser-déposer."""
import datetime
import json
import os
import pathlib
import tempfile
import unittest
from email.message import EmailMessage
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rbatmail.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = 'avant : aucune lecture de mail (io/mail_request.py et « BAT depuis un mail… » absents)'
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm" viewBox="0 0 40 20">'
       b'<rect x="0" y="0" width="40" height="20" fill="none" stroke="black"/></svg>')
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64
BODY = ('Bonjour,\n\nPourriez-vous nous faire un devis pour 25 plaques en laiton de 100 x 50 mm, épaisseur 1,5 mm, '
        'pour le 18/12 ?\nRéf. : CMD-2026-118\n\nCordialement,\nPaul\n\nLe 01/12/2026 à 09:00, Atelier a écrit :\n'
        '> 3 plaques inox 30 x 10\n')
SENDER = 'Paul Essai <contact@durand-gravure.example>'


def MR():
    try:
        from vectordrive.io import mail_request
    except ImportError:
        raise AssertionError(BEFORE) from None
    return mail_request


def make_eml(folder, *, subject='RE: Demande de prix plaques laiton', sender=SENDER, body=BODY, html=None,
             attachments=(), name='demande.eml', inline=()):
    """Un message fabriqué (bibliothèque standard), écrit dans `folder`."""
    m = EmailMessage()
    m['From'] = sender
    m['To'] = 'atelier@example.test'
    m['Subject'] = subject
    m['Date'] = 'Mon, 07 Dec 2026 10:30:00 +0100'
    if body is not None:
        m.set_content(body)
    if html is not None:
        if body is None:
            m.set_content(html, subtype='html')
        else:
            m.add_alternative(html, subtype='html')
    for fname, data, maintype, subtype in attachments:
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=fname)
    for fname, data in inline:
        m.add_attachment(data, maintype='image', subtype='png', filename=fname, disposition='inline', cid='<s1>')
    p = pathlib.Path(folder) / name
    p.write_bytes(bytes(m))
    return p


ATTACHMENTS = (('../../dessin client.svg', SVG, 'image', 'svg+xml'),
               ('plan.pdf', b'MZ\x90\x00 pas un PDF', 'application', 'pdf'),
               ('outil.exe', b'MZ\x90\x00', 'application', 'octet-stream'),
               ('‮gpj.exe', b'MZ', 'application', 'octet-stream'),
               ('CON.svg', SVG, 'image', 'svg+xml'))


class Reading(unittest.TestCase):
    def setUp(self):
        self.mr = MR()
        self.dir = pathlib.Path(tempfile.mkdtemp())

    def test_header_text_and_hints(self):
        req = self.mr.read_eml(make_eml(self.dir))
        self.assertEqual(req.subject, 'RE: Demande de prix plaques laiton')
        self.assertEqual((req.sender_name, req.sender), ('Paul Essai', 'contact@durand-gravure.example'))
        local = datetime.datetime(2026, 12, 7, 9, 30, tzinfo=datetime.timezone.utc).astimezone()
        self.assertEqual(req.date, local.strftime('%d/%m/%Y %H:%M'))      # à l'heure du poste
        self.assertIn('25 plaques en laiton', req.text)
        h = self.mr.hints(req.subject + '\n' + req.text)
        self.assertEqual(h.quantity, 25)                                  # pas les 3 plaques de la citation
        self.assertEqual(h.dims[0], (100.0, 50.0))
        self.assertEqual(h.thickness, 1.5)
        self.assertEqual(h.material, 'Laiton')
        self.assertEqual(h.delay, 'pour le 18/12')
        self.assertEqual(h.reference, 'CMD-2026-118')
        self.assertEqual(self.mr.clean_subject('RE: TR: Fwd: Demande de prix'), 'Demande de prix')

    def test_hints_rules(self):
        h = self.mr.hints('Il nous faut 2 panneaux de 30 x 20 cm en plexiglas, sous 48 h')
        self.assertEqual((h.quantity, h.dims, h.material, h.delay), (2, [(300.0, 200.0)], 'PMMA', 'sous 48 h'))
        h = self.mr.hints('TR:\n\n-----Message d\'origine-----\nDe : client\nEnvoyé : lundi\n10 badges alu 60x20')
        self.assertEqual((h.quantity, h.material, h.dims), (10, 'Aluminium', [(60.0, 20.0)]))   # dans le transfert
        h = self.mr.hints('Votre commande 50 plaques acier inoxydable Ø 30 mm, urgent')
        self.assertEqual((h.reference, h.quantity, h.material, h.diameter, h.delay), ('', 50, 'Inox', 30.0, 'urgent'))
        self.assertEqual(self.mr.hints('Bonjour, merci pour la réception.').quantity, 0)

    def test_hints_plausible_traps(self):
        """Revue : indices faux mais plausibles."""
        h = self.mr.hints('Voir la pièce jointe et les 2 pièces jointes. Il nous faut 25 plaques.')
        self.assertEqual(h.quantity, 25)                                  # « pièce(s) jointe(s) » : pas une quantité
        self.assertEqual(self.mr.hints('Ci-joint une pièce jointe.').quantity, 0)
        self.assertEqual(self.mr.hints('Merci pour une plaque en laiton').quantity, 1)   # en lettres : à défaut
        h = self.mr.hints('Gravure 2 x 100 x 50 mm en laiton')
        self.assertEqual((h.quantity, h.dims, h.thickness, h.doubtful), (2, [(100.0, 50.0)], 0.0, True))
        h = self.mr.hints('Plaque 100 x 50 x 2 mm')                        # épaisseur en dernier : sûr
        self.assertEqual((h.dims, h.thickness, h.doubtful), ([(100.0, 50.0)], 2.0, False))
        self.assertEqual(self.mr.hints('Note : 5 sur 7, merci').dims, [])  # pas des dimensions
        self.assertEqual(self.mr.hints('100 mm sur 50 mm').dims, [(100.0, 50.0)])
        self.assertTrue(self.mr.hints('100 x 50 mm ou 120 x 60 mm').doubtful)   # deux tailles : à relire

    def test_deeply_nested_message(self):
        raw = ['From: a@b.example', 'Subject: imbrique']
        depth = 3000
        for i in range(depth):
            raw += [f'Content-Type: multipart/mixed; boundary="b{i}"', '', f'--b{i}']
        raw += ['Content-Type: text/plain', '', '10 plaques']
        for i in reversed(range(depth)):
            raw += [f'--b{i}--']
        p = self.dir / 'imbrique.eml'
        p.write_bytes('\r\n'.join(raw).encode('ascii'))
        try:
            req = self.mr.read_eml(p)                                     # lu, ou refusé proprement
        except ValueError as ex:
            self.assertIn('imbriqu', str(ex))
        else:
            self.assertIsInstance(req.text, str)

    def test_html_only_read_as_text(self):
        html = ('<html><head><style>p{color:red}</style></head><body><p>Il nous faut <b>12 étiquettes</b> inox</p>'
                '<script>alert(1)</script><img src="https://exemple.invalid/pixel.png"></body></html>')
        req = self.mr.read_eml(make_eml(self.dir, body=None, html=html))
        self.assertIn('12 étiquettes inox', req.text)
        self.assertNotIn('alert', req.text)
        self.assertNotIn('color', req.text)
        self.assertEqual(self.mr.hints(req.text).quantity, 12)

    def test_msg_and_size_refused(self):
        ole = self.mr.OLE_MAGIC + b'\x00' * 100
        for name in ('message.msg', 'renomme.eml'):
            p = self.dir / name
            p.write_bytes(ole)
            with self.assertRaises(self.mr.MsgNotRead):
                self.mr.read_eml(p)
        with mock.patch.object(self.mr, 'MAX_FILE', 10), self.assertRaises(ValueError):
            self.mr.read_eml(make_eml(self.dir))


class Attachments(unittest.TestCase):
    def setUp(self):
        self.mr = MR()
        self.dir = pathlib.Path(tempfile.mkdtemp())

    def test_names_kinds_and_refusals(self):
        req = self.mr.read_eml(make_eml(self.dir, attachments=ATTACHMENTS, inline=(('image001.png', PNG),)))
        by = {a.name: a for a in req.attachments}
        self.assertEqual(sorted(by), sorted(['dessin client.svg', 'plan.pdf', 'outil.exe', 'gpj.exe', '_CON.svg',
                                             'image001.png']))
        self.assertTrue(by['dessin client.svg'].ok and by['dessin client.svg'].importable)
        self.assertEqual(by['dessin client.svg'].kind, 'dessin')
        self.assertFalse(by['plan.pdf'].ok)                              # signature d'un exécutable, pas d'un PDF
        self.assertFalse(by['outil.exe'].ok)
        self.assertFalse(by['gpj.exe'].ok)                               # l'inversion de sens retirée : vu .exe
        self.assertTrue(by['_CON.svg'].ok)                               # nom réservé de Windows préfixé
        self.assertTrue(by['image001.png'].inline and by['image001.png'].ok)
        self.assertEqual(self.mr.clean_name('..\\..\\a<b>:c?.SVG'), 'a_b__c_.svg')
        self.assertEqual(self.mr.clean_name('  .cache.  '), 'cache')
        with mock.patch.object(self.mr, 'MAX_PART', 10):
            big = self.mr.read_eml(make_eml(self.dir, attachments=ATTACHMENTS[:1], name='gros.eml'))
            self.assertFalse(big.attachments[0].ok)
            self.assertFalse(big.attachments[0].data)

    def test_extract_never_overwrites_nor_writes_refused(self):
        req = self.mr.read_eml(make_eml(self.dir, attachments=ATTACHMENTS))
        out = self.dir / 'pieces'
        written, errors = self.mr.extract(req, out)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(written), ['_CON.svg', 'dessin client.svg'])
        self.assertEqual(sorted(p.name for p in out.iterdir()), ['_CON.svg', 'dessin client.svg'])
        self.assertEqual((out / 'dessin client.svg').read_bytes(), SVG)
        again, _ = self.mr.extract(req, out, ['dessin client.svg'])
        self.assertEqual(pathlib.Path(again['dessin client.svg']).name, 'dessin client (2).svg')
        self.assertEqual((out / 'dessin client.svg').read_bytes(), SVG)   # le premier, intact
        self.assertFalse(list(self.dir.glob('*.exe')) + list(out.glob('*.exe')))
        if os.name == 'nt':                                               # marque « venu d'Internet »
            with open(str(out / 'dessin client.svg') + ':Zone.Identifier', encoding='ascii') as f:
                self.assertIn('ZoneId=3', f.read())


class Clients(unittest.TestCase):
    def test_match(self):
        mr = MR()
        book = [{'nom': 'Durand Gravure', 'adresse': '1 rue des Essais\ncontact@durand-gravure.example'},
                {'nom': 'Atelier Martin', 'courriel': 'j.martin@martin-deco.example'},
                {'nom': 'Société Lambda'}]
        self.assertEqual(mr.match_client('contact@durand-gravure.example', '', book), 'Durand Gravure')
        self.assertEqual(mr.match_client('achats@martin-deco.example', '', book), 'Atelier Martin')   # domaine
        self.assertEqual(mr.client_guess('contact@durand-gravure.example', '', book), ('Durand Gravure', True))
        # nom dans le domaine, nom affiché : une suggestion, jamais choisie d'office
        self.assertEqual(mr.match_client('info@lambda.example', '', book), '')
        self.assertEqual(mr.client_guess('info@lambda.example', '', book), ('Société Lambda', False))
        self.assertEqual(mr.client_guess('paul@gmail.com', 'Paul', book), ('', False))   # messagerie publique
        self.assertEqual(mr.client_guess('paul@gmail.com', 'Durand Gravure (Paul)', book), ('Durand Gravure', False))
        # mots entiers, jamais une sous-chaîne
        self.assertEqual(mr.client_guess('m.dupont@gmail.com', 'Martine Dupont', [{'nom': 'Martin'}]), ('', False))
        self.assertEqual(mr.client_guess('x@lambdatech.example', '', book), ('', False))
        self.assertEqual(mr.client_guess('x@durandgravure.example', '', book), ('Durand Gravure', False))
        two = [{'nom': 'Durand Gravure'}, {'nom': 'Durand Industrie'}]
        self.assertEqual(mr.client_guess('x@durand.example', '', two), ('', False))     # deux possibles : aucun


class Window(unittest.TestCase):
    def setUp(self):
        MR()
        from vectordrive.io import clients as CL
        from vectordrive.ui.main_window import MainWindow
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.book = self.dir / 'carnet'                                    # carnet d'essai, jamais le vrai
        env = mock.patch.dict(os.environ, {CL.ENV: str(self.book)})
        env.start()
        self.addCleanup(env.stop)
        logo = self.dir / 'logo.svg'
        logo.write_bytes(SVG)
        CL.add(self.book, 'Durand Gravure', str(logo), courriel='contact@durand-gravure.example')
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        self.addCleanup(self.clean)

    def clean(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def test_draft_created(self):
        from vectordrive.io import proof, quote_page, registry
        eml = make_eml(self.dir, attachments=ATTACHMENTS)
        out = self.dir / 'sortie'
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        self.w.canvas.doc.add(Shape(path=geom.Path([geom.rect(0, 0, 10, 10)]), tool=1))   # onglet non vide
        n = len(self.w.docs)
        got = self.w.bat_from_mail(str(eml), params={'dossier': str(out), 'ouvrir_bat': False}, exec_dialog=False)
        self.assertIsNotNone(got)
        self.assertEqual(got['erreurs'], [])
        self.assertEqual(len(self.w.docs), n + 1)                          # un nouvel onglet
        self.assertEqual(sorted(got['ecrits']), ['_CON.svg', 'dessin client.svg'])
        self.assertTrue(got['importes'])                                   # les deux SVG importés
        doc = self.w.canvas.doc
        self.assertEqual((doc.plate.width, doc.plate.height, doc.plate.thickness, doc.plate.material),
                         (100.0, 50.0, 1.5, 'Laiton'))
        bat = proof.doc_fields(doc)
        self.assertEqual((bat['client'], bat['reference'], bat['designation']),
                         ('Durand Gravure', 'CMD-2026-118', 'Demande de prix plaques laiton'))
        self.assertTrue(bat['logo2'].startswith(str(self.book)))           # le logo du carnet, second logo du BAT
        self.assertEqual(quote_page.doc_fields(doc)['reference'], 'CMD-2026-118')
        info = doc.extra['info']
        self.assertEqual(info['client'], 'Durand Gravure')
        self.assertIn('Quantité : 25', info['comments'])
        self.assertNotIn('contact@durand-gravure.example', info['comments'])   # jamais l'adresse
        from vectordrive.ui.export_dialog import selection_document
        self.assertNotIn('demande_mail', selection_document(doc, got['importes']).extra)   # pas dans un export
        kept = doc.extra['demande_mail']
        self.assertEqual((kept['quantite'], kept['dimensions'], kept['delai']), (25, [[100.0, 50.0]], 'pour le 18/12'))
        self.assertNotIn('Cordialement', json.dumps(kept, ensure_ascii=False))   # jamais le texte du message
        self.assertTrue(self.w.modified)
        vdz = self.dir / 'brouillon.vdz'                                    # gardée dans le .vdz
        registry.save_document(doc, vdz)
        self.assertEqual(registry.open_document(vdz).extra['demande_mail'], kept)

    def test_current_tab_fields_merged_and_undone(self):
        """Revue : sans nouvel onglet, le BAT déjà édité est complété (n° de BAT, dos, logo gardés), en un pas
        d'annulation ; un dossier relatif part du dossier du message."""
        from vectordrive.io import proof, quote_page
        doc = self.w.canvas.doc
        dos = {'on': True, 'trous': '2h', 'filetage': 'M4'}
        before = {'client': 'Ancien Client', 'reference': 'R-1', 'designation': 'Plaque porte', 'bat_number': '3',
                  'logo2': 'ancien.svg', proof.BACK_KEY: dos}
        doc.extra[proof.DOC_KEY] = dict(before)
        doc.extra['info'] = {'comments': 'Note de l’atelier'}
        eml = make_eml(self.dir, sender='Inconnu <x@inconnu.example>', attachments=ATTACHMENTS[:1])
        n = len(self.w.docs)
        got = self.w.bat_from_mail(str(eml), params={'nouvel_onglet': False, 'dossier': 'rel', 'importer': [],
                                                     'plaque': False, 'ouvrir_bat': False}, exec_dialog=False)
        self.assertEqual(len(self.w.docs), n)
        self.assertEqual(pathlib.Path(got['ecrits']['dessin client.svg']).parent, (self.dir / 'rel').resolve())
        bat = doc.extra[proof.DOC_KEY]
        self.assertEqual((bat['client'], bat['bat_number'], bat['logo2'], bat[proof.BACK_KEY]),
                         ('Ancien Client', '3', 'ancien.svg', dos))       # aucun client sûr : l'ancien reste
        self.assertEqual((bat['reference'], bat['designation']), ('CMD-2026-118', 'Demande de prix plaques laiton'))
        self.assertTrue(doc.extra['info']['comments'].startswith('Note de l’atelier\n\n'))
        self.w.user_undo()
        doc = self.w.canvas.doc
        self.assertEqual(doc.extra[proof.DOC_KEY], before)                 # défait d'un coup
        self.assertEqual(doc.extra['info'], {'comments': 'Note de l’atelier'})
        self.assertNotIn('demande_mail', doc.extra)
        self.assertNotIn(quote_page.DOC_KEY, doc.extra)

    def test_review_dialog(self):
        from vectordrive.io import clients as CL
        from vectordrive.ui.mail_bat_dialog import COL_IMPORT, COL_NAME, MailBatDialog
        mr = MR()
        req = mr.read_eml(make_eml(self.dir, subject='<b>Demande</b> 25 plaques', attachments=ATTACHMENTS,
                                   inline=(('image001.png', PNG),)))
        h = mr.hints(req.subject + '\n' + req.text)
        book = CL.load(self.book)
        dlg = MailBatDialog(self.w, req, h, book, mr.match_client(req.sender, req.sender_name, book), str(self.dir))
        try:
            v = dlg.values()
            self.assertEqual((v['client'], v['quantite'], v['largeur'], v['hauteur'], v['matiere']),
                             ('Durand Gravure', 25, 100.0, 50.0, 'Laiton'))
            self.assertEqual(sorted(v['extraire']), ['_CON.svg', 'dessin client.svg'])    # signature non cochée
            self.assertEqual(sorted(v['importer']), ['_CON.svg', 'dessin client.svg'])
            self.assertTrue(v['nouvel_onglet'] and v['plaque'] and v['ouvrir_bat'])
            items = [dlg.pieces.topLevelItem(i) for i in range(dlg.pieces.topLevelItemCount())]
            exe = next(it for it in items if it.text(COL_NAME) == 'outil.exe')
            self.assertTrue(exe.isDisabled())
            png = next(it for it in items if it.text(COL_NAME) == 'image001.png')
            self.assertEqual(png.checkState(COL_NAME), Qt.CheckState.Unchecked)
            png.setCheckState(COL_NAME, Qt.CheckState.Checked)
            png.setCheckState(COL_IMPORT, Qt.CheckState.Checked)
            self.assertIn('image001.png', dlg.values()['importer'])
            from PySide6.QtWidgets import QLabel
            subj = next(q for q in dlg.findChildren(QLabel) if q.text() == '<b>Demande</b> 25 plaques')
            self.assertEqual(subj.textFormat(), Qt.TextFormat.PlainText)      # jamais lu comme du HTML
        finally:
            dlg.deleteLater()

    def test_suggestion_not_chosen_and_doubtful_plate(self):
        """Revue : une piste (nom dans le domaine) proposée, jamais choisie ; dimensions douteuses : plaque décochée."""
        from vectordrive.io import clients as CL
        from vectordrive.ui.mail_bat_dialog import MailBatDialog
        mr = MR()
        req = mr.read_eml(make_eml(self.dir, sender='info@durandgravure.example', body='2 x 100 x 50 mm'))
        h = mr.hints(req.text)
        book = CL.load(self.book)
        name, sure = mr.client_guess(req.sender, req.sender_name, book)
        self.assertEqual((name, sure), ('Durand Gravure', False))
        dlg = MailBatDialog(self.w, req, h, book, '', str(self.dir), suggestion=name)
        try:
            v = dlg.values()
            self.assertEqual((v['client'], v['quantite'], v['largeur'], v['hauteur']), ('', 2, 100.0, 50.0))
            self.assertFalse(v['plaque'])                                  # proposée, pas cochée
            dlg.take.click()
            self.assertEqual(dlg.values()['client'], 'Durand Gravure')
        finally:
            dlg.deleteLater()

    def test_cancel_writes_nothing_and_msg_refused(self):
        from vectordrive.ui import mail_bat_dialog as MB
        eml = make_eml(self.dir, attachments=ATTACHMENTS)
        n = len(self.w.docs)
        with mock.patch.object(MB.MailBatDialog, 'exec', return_value=0):
            self.assertIsNone(self.w.bat_from_mail(str(eml)))
        self.assertEqual(len(self.w.docs), n)
        self.assertFalse([p for p in self.dir.iterdir() if p.is_dir() and p.name != 'carnet'])   # rien d'extrait
        msg = self.dir / 'message.msg'
        msg.write_bytes(MR().OLE_MAGIC + b'\x00' * 64)
        self.assertIsNone(self.w.bat_from_mail(str(msg), exec_dialog=False))
        self.assertIn('.eml', self.w.statusBar().currentMessage())
        self.assertEqual(len(self.w.docs), n)

    def test_command_and_drop(self):
        self.assertIn('bat_mail', self.w.A)
        with mock.patch.object(self.w, 'bat_from_mail') as f:
            self.w.A['bat_mail'].trigger()
            f.assert_called_once_with()
        eml = make_eml(self.dir)
        with mock.patch.object(self.w, 'bat_from_mail') as f, \
                mock.patch('vectordrive.io.registry.open_document') as rd:
            self.w._file_dropped(str(eml), 0.0, 0.0)
            f.assert_called_once_with(str(eml))
            rd.assert_not_called()


if __name__ == '__main__':
    unittest.main()
