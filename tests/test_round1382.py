"""Round « rmailui » (demande du 15/12 : « demande depuis mail : agrandir fenetre voire plein écran, disposition full
réglable + mémoire. Outils pour faciliter la vue d'ensemble »). Des .eml FABRIQUÉS ici (jamais un vrai message, aucune
messagerie, aucun réseau) : fenêtre grande, agrandie, en plein écran (Échap en sort sans fermer) ; blocs déplacés,
repliés, masqués, agrandis et retenus ; disposition abîmée remplacée par celle d'office ; passage du mail de chaque
champ, autres valeurs citées, recherche, passage mis dans un champ ; aperçu des pièces.

Relecture du 15/12 : nombres du mail lus juste ou dits douteux, jamais « trouvé » sur une valeur fausse ; aucun fichier
cité par une pièce n'est lu (témoin rouge) ; aperçu dans un processus à part, arrêtable, qui ne fige pas la fenêtre."""
import json
import os
import pathlib
import struct
import tempfile
import threading
import time
import unittest
import zlib
from email.message import EmailMessage
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmailui.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QFocusEvent, QImage, QKeyEvent, QMouseEvent, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = ('avant : fenêtre étroite de 1035 px de haut, figée, sans mémoire ni plein écran ; corps du mail sur 120 px ; '
          'ni passage des champs, ni recherche, ni aperçu des pièces')
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm" viewBox="0 0 40 20">'
       b'<rect x="0" y="0" width="40" height="20" fill="none" stroke="black"/></svg>')
BODY = ('Bonjour \U0001F600,\n\nMerci de nous chiffrer 25 plaques en laiton de 100 x 50 mm, finition brossée.\n'
        'Références produit : PL-1001 et PL-1002\nCommande n° CDE-7781, livraison sous 10 jours.\n'
        'Plus tard, 50 plaques en inox.\nTél. 01 23 45 67 89\n\n'
        'Le 10/12/2026 à 09:12, Atelier a écrit :\n> voici 3 badges en cuivre, réf. X-99')
SENDER = 'Camille Essai <contact@exemple-essai.test>'


def need(mod: str):
    """Le module neuf du round, ou l'échec qui dit qu'il manque (arbre d'avant)."""
    import importlib
    try:
        return importlib.import_module(mod)
    except ImportError:
        raise AssertionError(BEFORE) from None


def png(w=60, h=40) -> bytes:
    q = QImage(w, h, QImage.Format.Format_RGB32)
    q.fill(0xff336699)
    b = QBuffer()
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    q.save(b, 'PNG')
    return bytes(b.data())


def pdf(pages=1) -> bytes:
    """Un PDF fabriqué (QtGui) de `pages` pages A5."""
    from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
    b = QBuffer()
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    w = QPdfWriter(b)
    w.setPageSize(QPageSize(QPageSize.PageSizeId.A5))
    p = QPainter(w)
    for i in range(pages):
        if i:
            w.newPage()
        p.drawRect(500, 500, 2000, 1000 + 500 * i)
    p.end()
    return bytes(b.data())


def big_png(w, h) -> bytes:
    """Un petit fichier PNG qui annonce `w` × `h` pixels."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 1, 0, 0, 0, 0)) \
        + chunk(b'IDAT', zlib.compress(b'\0' * 4000)) + chunk(b'IEND', b'')


def slow_pdf(n) -> bytes:
    """Un PDF valide, long à dessiner : `n` courbes."""
    ks = (7, 13, 17, 23, 31, 41, 53, 61)
    s = b'0.1 w ' + b' '.join(b'%d %d m %d %d %d %d %d %d c S' % tuple(i * k % 599 for k in ks)
                              for i in range(1, n + 1))
    z, out, off = zlib.compress(s), b'%PDF-1.4\n', []
    for i, b in enumerate((b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
                           b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<<>> >>',
                           b'<</Length %d/Filter/FlateDecode>>stream\n' % len(z) + z + b'\nendstream'), 1):
        off.append(len(out))
        out += b'%d 0 obj' % i + b + b'endobj\n'
    return out + b'xref\n0 5\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % a for a in off) \
        + b'trailer<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % len(out)


def folders() -> set:
    return {p.name for p in pathlib.Path(tempfile.gettempdir()).glob('vd_apercu_*')}


def gone(test, p, seconds=20):
    """Le processus `p` a fini."""
    end = time.monotonic() + seconds
    while p.is_alive() and time.monotonic() < end:
        time.sleep(0.05)
    test.assertFalse(p.is_alive())


ATTACHMENTS = (('plaque.svg', SVG), ('photo.png', png()), ('notice.pdf', pdf(2)),
               ('liste.txt', 'été <b>gras</b>'.encode()), ('outil.exe', b'MZ' + b'\0' * 60))


def make_req(body=BODY, subject='Demande de prix gravures', attachments=ATTACHMENTS, sender=SENDER):
    from vectordrive.io import mail_request as MR
    m = EmailMessage()
    m['From'], m['To'], m['Subject'] = sender, 'atelier@exemple.test', subject
    m['Date'] = 'Fri, 11 Dec 2026 10:30:00 +0100'
    m['Message-ID'] = '<essai-1@exemple-essai.test>'
    m.set_content(body)
    for name, data in attachments:
        m.add_attachment(data, maintype='application', subtype='octet-stream', filename=name)
    return MR.read_data('demande.eml', bytes(m))


def hints(req):
    from vectordrive.io import mail_request as MR
    return MR.hints(req.subject + '\n' + req.text)


class Spans(unittest.TestCase):
    """D'où vient chaque champ (sans interface)."""

    def setUp(self):
        self.ms = need('vectordrive.io.mail_spans')

    def texts(self, req, key, same=True):
        got = self.ms.locate(req.subject, req.text, hints(req))[key]
        return [(s.where, (req.subject if s.where == 'objet' else req.text)[s.start:s.end])
                for s in got if s.same == same]

    def test_each_field_has_its_passage(self):
        req = make_req()
        for key, want in (('quantity', ['25 plaques']), ('material', ['laiton']), ('dims', ['100 x 50 mm']),
                          ('reference', ['CDE-7781']), ('products', ['PL-1001', 'PL-1002']),
                          ('delay', ['sous 10 jours']), ('thickness', [])):
            self.assertEqual([t for _w, t in self.texts(req, key)], want, key)
        self.assertIn(('texte', 'brossée'), self.texts(req, 'others'))
        self.assertIn(('texte', '01 23 45 67 89'), self.texts(req, 'others'))
        self.assertEqual(self.texts(req, 'quantity', False), [('texte', '50 plaques')])    # autres valeurs citées…
        self.assertEqual(self.texts(req, 'material', False), [('texte', 'inox')])          # … jamais la citation « > »

    def test_states(self):
        ms = self.ms
        req = make_req()
        h = hints(req)
        spans = ms.locate(req.subject, req.text, h)
        st = {k: ms.state_of(k, h, v) for k, v in spans.items()}
        self.assertEqual((st['quantity'], st['material'], st['dims'], st['thickness'], st['products']),
                         (ms.DOUBTFUL, ms.DOUBTFUL, ms.FOUND, ms.MISSING, ms.FOUND))
        self.assertEqual(ms.others_of(spans['quantity']), ['50'])

        def state(body, key):
            r = make_req(body)
            hh = hints(r)
            return ms.state_of(key, hh, ms.locate(r.subject, r.text, hh)[key])
        self.assertEqual(state('Une plaque en laiton', 'quantity'), ms.DOUBTFUL)           # en lettres : à relire
        self.assertEqual(state('2 x 100 x 50 mm', 'quantity'), ms.DOUBTFUL)
        self.assertEqual(state('2 x 100 x 50 mm', 'dims'), ms.DOUBTFUL)
        self.assertEqual(state('plaque ronde diamètre 80 mm', 'dims'), ms.FOUND)
        self.assertEqual(state('acier inoxydable', 'material'), ms.FOUND)                  # inox, pas aussi acier
        self.assertEqual(state('plaque 100 x 50 x 2 mm', 'thickness'), ms.FOUND)

    def test_subject_forward_and_reply(self):
        req = make_req('Bonjour', subject='30 plaques en bronze')
        self.assertEqual(self.texts(req, 'quantity'), [('objet', '30 plaques')])
        fwd = make_req('Vu ?\n\n---- Message transféré ----\nBonjour, 12 plaques en PVC', subject='TR: demande')
        self.assertEqual(self.texts(fwd, 'quantity'), [('texte', '12 plaques')])
        self.assertEqual(self.texts(fwd, 'material'), [('texte', 'PVC')])

    def test_search(self):
        ms = self.ms
        text = 'Épaisseur : 2 mm\nl’épaisseur\tdes plaques'
        self.assertEqual([text[a:b] for a, b in ms.find_all(text, 'EPAISSEUR')], ['Épaisseur', 'épaisseur'])
        self.assertEqual([text[a:b] for a, b in ms.find_all(text, "l'epaisseur des")], ['l’épaisseur\tdes'])
        self.assertEqual(ms.find_all(text, '  '), [])
        self.assertEqual(ms.find_all(text, '.*'), [])                                      # du texte, pas un motif
        u = ms.Utf16('a\U0001F600b')
        self.assertEqual([u.qt(i) for i in range(4)], [0, 1, 3, 4])
        self.assertEqual([u.py(i) for i in (0, 1, 3, 4)], [0, 1, 2, 3])

    def test_huge_text_is_bounded(self):
        from vectordrive.io import mail_request as MR
        line = '25 plaques laiton 100 x 50 mm réf. PL-1001, sous 10 jours, épaisseur 2 mm, inox\n'
        req = MR.MailRequest(subject='Demande', text=(line * 3000)[:MR.MAX_TEXT])
        got = self.ms.locate(req.subject, req.text, hints(req))
        self.assertLessEqual(max(len(v) for v in got.values()), 3 * self.ms.MAX_MATCHES)


class Numbers(unittest.TestCase):
    """Une valeur fausse ne sort jamais « trouvée » : lue juste, ou à relire."""

    def check(self, body, key, value, state):
        ms = need('vectordrive.io.mail_spans')
        req = make_req(body, subject='Demande')
        h = hints(req)
        got = (h.dims[0] if h.dims else h.diameter) if key == 'dims' else getattr(h, key)
        st = ms.state_of(key, h, ms.locate(req.subject, req.text, h)[key])
        self.assertEqual((got, st), (value, state), body)

    def test_thousands(self):
        found = need('vectordrive.io.mail_spans').FOUND
        for s in ' \u00a0\u202f\u2009':                                                     # espace, insécables, fine
            self.check(f'Une plaque de 1{s}200 x 800 mm', 'dims', (1200.0, 800.0), found)
            self.check(f'Une plaque de 800 x 1{s}200 mm', 'dims', (800.0, 1200.0), found)
            self.check(f'Quantité : 1{s}000', 'quantity', 1000, found)
            self.check(f'Merci de chiffrer 1{s}200 plaques', 'quantity', 1200, found)
        self.check('Quantité : 12 500 ex.', 'quantity', 12500, found)
        self.check('25 plaques, 100 x 50 mm', 'quantity', 25, found)

    def test_units(self):
        found = need('vectordrive.io.mail_spans').FOUND
        self.check('épaisseur 1,5 cm', 'thickness', 15.0, found)
        self.check('Plaque 10 x 5 cm', 'dims', (100.0, 50.0), found)
        self.check('Plaque 1,2 m x 0,8 m', 'dims', (1200.0, 800.0), found)
        self.check('Plaque de 100 mm x 50 cm', 'dims', (100.0, 500.0), found)
        self.check('Plaque ronde, diamètre 3 cm', 'dims', 30.0, found)
        self.check('Plaque 1200 x 800 mm ép. 2 mm', 'thickness', 2.0, found)

    def test_ambiguous(self):
        ms = need('vectordrive.io.mail_spans')
        for body, key, value in (
                ('Format 1.200 x 800 mm', 'dims', (1200.0, 800.0)), ('Format 1,200 x 800 mm', 'dims', (1.2, 800.0)),
                ('1.200 plaques', 'quantity', 1200), ('Quantité : 1.000', 'quantity', 1000),
                ('Quantité : 2,5', 'quantity', 2), ('10 à 20 pièces', 'quantity', 20),
                ('10-20 pièces', 'quantity', 20), ('Quantité : 10 à 20', 'quantity', 10),
                ('environ 25 plaques', 'quantity', 25), ('25 plaques minimum', 'quantity', 25),
                ('25 plaques ou 50', 'quantity', 25), ('épaisseur 2 ou 3 mm', 'thickness', 2.0),
                ('Épaisseur : 1.500', 'thickness', 1.5), ('100 x 2 500 ex.', 'quantity', 2500),
                ('100 x 2 500 ex.', 'dims', (100.0, 2.0)), ('Plaque 5 x 7 pouces', 'dims', (5.0, 7.0)),
                ('25 100 x 50 mm', 'dims', (100.0, 50.0)), ('pas en inox', 'material', ''),
                ('sans plexi', 'material', ''), ('non-inox', 'material', ''),
                ('l’inox ne convient pas, du laiton', 'material', 'Laiton'), ('Ce n’est pas urgent', 'delay', '')):
            self.check(body, key, value, ms.DOUBTFUL)

    def test_what_the_sentence_says(self):
        """Contre-vérification du 16/12 : lot, fréquence, demande passée ou annulée, code, adresse, imitation, deux
        quantités : à relire. La règle est générale : phrases de la contre-vérification, puis voisines."""
        ms = need('vectordrive.io.mail_spans')
        for body, keys in (
                ('Réf. 100x50-A, 12 pièces', 'dims'), ('plaque 3 200 x 100 mm', 'dims'), ('page 2 100 x 50', 'dims'),
                ('2 x 25 plaques', 'quantity dims'), ('3 lots de 50 pièces', 'quantity'),
                ('lot de 10 plaques, 4 lots', 'quantity'),
                ('Nous avions commandé 50 plaques, il en faut 20', 'quantity'),
                ('je n’ai pas besoin de 50 plaques mais de 20', 'quantity'), ('Annulez les 50 plaques', 'quantity'),
                ('100 pièces par an, commande de 10', 'quantity'), ('12 rue des 4 pièces', 'quantity'),
                ('imitation laiton', 'material'), ('Modèle 80x40/B, 6 plaques', 'dims'), ('Plan 12 300 x 200', 'dims'),
                ('repère 4 150 x 60 mm', 'dims'), ('étiquette 2 500 x 300 mm', 'dims'),
                ('4 boîtes de 25 badges', 'quantity'), ('3 x 12 étiquettes', 'quantity dims'),
                ('20 badges par personne', 'quantity'), ('50 pièces/mois', 'quantity'),
                ('Besoin annuel : 600 plaques', 'quantity'), ('600 plaques dont 100 tout de suite', 'quantity'),
                ('25 plaques + 5 de secours', 'quantity'),
                ('La dernière fois nous avions pris 40 plaques en inox 100 x 50 mm', 'quantity dims material'),
                ('Dernière commande :\n50 plaques en laiton', 'quantity material'),
                ('Vous nous aviez fait 30 plaques. Il en faudrait 60', 'quantity'),
                ('L’an dernier, 80 badges', 'quantity'),
                ('Il nous reste 15 plaques', 'quantity'), ('Merci de supprimer les 10 plaques', 'quantity'),
                ('remplacez les 50 plaques par 30', 'quantity'), ('Finalement 18 plaques suffiront', 'quantity'),
                ('Nous ne voulons plus les 12 plaques', 'quantity'), ('Les 5 plaques ne conviennent pas', 'quantity'),
                ('tarif dès 100 pièces', 'quantity'), ('à partir de 50 plaques, quel prix ?', 'quantity'),
                ('25 plaques de chaque', 'quantity'), ('5 avenue des 3 plaques', 'quantity'),
                ('12 trous, 4 plaques ou 6 plaques', 'quantity'), ('aspect inox brossé', 'material'),
                ('vis en inox fournies', 'material'), ('PVC façon laiton', 'material'),
                ('laiton ou équivalent', 'material'),
                ('Comme la plaque en bronze du hall', 'material'), ('Ce n’est plus 100 x 50 mm', 'dims'),
                ('La plaque actuelle était en 120 x 80 mm', 'dims'), ('30 plaques peut-être, à confirmer', 'quantity')):
            req = make_req(body, subject='Demande')
            h = hints(req)
            spans = ms.locate(req.subject, req.text, h)
            for key in keys.split():
                self.assertEqual(ms.state_of(key, h, spans[key]), ms.DOUBTFUL, (body, key))

    def test_simple_requests_stay_found(self):
        found = need('vectordrive.io.mail_spans').FOUND
        for body, want in (
                ('12 plaques laiton 100 x 50 mm', {'quantity': 12, 'material': 'Laiton', 'dims': (100.0, 50.0)}),
                ('Bonjour, merci de nous chiffrer 25 plaques en inox de 1 200 x 800 mm, épaisseur 2 mm, sous 10 jours.',
                 {'quantity': 25, 'material': 'Inox', 'dims': (1200.0, 800.0), 'thickness': 2.0,
                  'delay': 'sous 10 jours'}),
                ('Quantité : 1 000\nFormat : 1 200 x 800 mm\nMatière : laiton\nÉpaisseur : 1,5 mm',
                 {'quantity': 1000, 'dims': (1200.0, 800.0), 'material': 'Laiton', 'thickness': 1.5}),
                ('Suite à notre échange, pouvez-vous graver 6 plaques aluminium 10 x 5 cm ?',
                 {'quantity': 6, 'material': 'Aluminium', 'dims': (100.0, 50.0)}),
                ('N’hésitez pas à m’appeler. 8 plaques laiton, percées de 4 trous.',
                 {'quantity': 8, 'material': 'Laiton'}),
                ('Commande n° CDE-77 : 15 plaques gravées 100 x 50 x 1,5 mm',
                 {'quantity': 15, 'dims': (100.0, 50.0), 'thickness': 1.5}),
                ('Il nous faut 40 pièces pour le 12/01/2027', {'quantity': 40}),
                ('Merci de prévoir 10 plaques avec vis de fixation, 100 x 40 mm',
                 {'quantity': 10, 'dims': (100.0, 40.0)}),
                ('Plaque ronde en laiton, diamètre 8 cm, 4 exemplaires', {'quantity': 4, 'dims': 80.0}),
                ('75011 Paris, 3 badges', {'quantity': 3})):
            for key, value in want.items():
                self.check(body, key, value, found)

    def test_long_runs_of_spaces(self):
        """37 s dans le fil de l'interface avant : espaces d'un motif bornés, texte très long limité."""
        ms = need('vectordrive.io.mail_spans')
        from vectordrive.io import mail_request as MR
        for text in (('1' + ' ' * 4000 + '.\n') * 30, 'réf' + ' ' * 60000 + '!', 'couleur' + '\t' * 60000, '1 ' * 60000,
                     '1x' * 60000, 'qté ' * 60000):
            t0 = time.perf_counter()
            h = MR.hints('Demande\n' + text)
            ms.locate('Demande', text, h)
            self.assertLess(time.perf_counter() - t0, 3, text[:8])
        late = 'a' * MR.MAX_SCAN + ' 25 plaques'
        self.assertEqual(MR.hints(late).quantity, 0)                                       # au-delà : pas lu (et dit)


class Images(unittest.TestCase):
    """Aucun fichier cité par une pièce n'est lu. Le témoin : une image rouge de ce poste (jamais un partage)."""

    def setUp(self):
        self.safe = need('vectordrive.core.safe_image')
        self.dir = pathlib.Path(tempfile.mkdtemp())
        q = QImage(50, 50, QImage.Format.Format_RGB32)
        q.fill(0xffff0000)
        self.red = self.dir / 'temoin.png'
        q.save(str(self.red))
        self.svg = [(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="50" '
                     f'height="50"><rect width="50" height="50" fill="none" stroke="black"/><image xlink:href="{ref}" '
                     f'width="50" height="50"/></svg>').encode()
                    for ref in (self.red.as_posix(), self.red.as_uri())]

    def reds(self, img) -> int:
        if img is None or img.isNull():
            return 0
        n = 0
        for x in range(0, img.width(), max(1, img.width() // 25)):
            for y in range(0, img.height(), max(1, img.height() // 25)):
                c = img.pixelColor(x, y)
                n += c.red() > 200 and c.green() < 60 and c.blue() < 60
        return n

    def test_witness_works(self):
        """Laissé à lui-même, Qt ouvre bien le fichier cité : le témoin prouve quelque chose."""
        if not any(self.reds(QImage.fromData(s)) for s in self.svg):
            self.skipTest('module SVG de Qt absent : rien à prouver ici')

    def test_renamed_svg_piece(self):
        MR_ = need('vectordrive.ui.mail_render')
        for svg in self.svg:
            for ext in ('tif', 'tiff', 'bmp', 'webp', 'png', 'jpg', 'gif'):
                name = 'photo.' + ext
                self.assertFalse(make_req(attachments=((name, svg),)).attachments[0].ok, ext)        # refusée déjà
                got = MR_.render_piece(name, svg)
                self.assertEqual((self.reds(got.image), bool(got.error)), (0, True), ext)
            got = MR_.render_piece('plaque.svg', svg)                                      # un vrai dessin, qui cite
            self.assertEqual(self.reds(got.image), 0)

    def test_image_of_a_document(self):
        MR_ = need('vectordrive.ui.mail_render')
        from vectordrive.core.document import Document, Image, Layer
        from vectordrive.core.geom import Affine
        from vectordrive.io import native
        from vectordrive.ui.canvas import dib_to_qimage
        p = self.dir / 'x.vdz'
        for svg in self.svg:
            for fmt in ('png', 'jpeg', 'svg'):
                native.write(Document(layers=[Layer(name='a', items=[
                    Image(data=svg, fmt=fmt, matrix=Affine(100, 0, 0, 100, 0, 0))])]), str(p))
                self.assertEqual(self.reds(MR_.render_piece('x.vdz', p.read_bytes()).image), 0, fmt)
            self.assertTrue(self.safe.decode(svg).isNull())
            self.assertIsNone(dib_to_qimage(struct.pack('<I', 40) + svg))
        native.write(Document(layers=[Layer(name='a', items=[
            Image(data=self.red.read_bytes(), fmt='png', matrix=Affine(100, 0, 0, 100, 0, 0))])]), str(p))
        self.assertGreater(self.reds(MR_.render_piece('x.vdz', p.read_bytes()).image), 100)   # une vraie, oui

    def test_opened_by_the_user(self):
        from vectordrive.io import raster
        for svg in self.svg:
            for ext in ('tif', 'bmp', 'png'):
                p = self.dir / ('renomme.' + ext)
                p.write_bytes(svg)
                with self.assertRaises(ValueError):
                    raster.load_image(p)
                self.assertIsNone(raster.pixel_size(p))
        self.assertEqual(raster.pixel_size(self.red), (50, 50))
        self.assertEqual(raster.load_image(self.red)[0].width(), 50)

    def test_every_kind_still_reads(self):
        from PySide6.QtGui import QImageWriter
        can = {bytes(f).decode() for f in QImageWriter.supportedImageFormats()}
        q = QImage(str(self.red))
        for fmt in ('png', 'jpg', 'bmp', 'tiff', 'webp'):
            if fmt not in can:
                continue
            b = QBuffer()
            b.open(QIODevice.OpenModeFlag.WriteOnly)
            q.save(b, fmt.upper())
            data = bytes(b.data())
            self.assertEqual(self.safe.kind(data), fmt)
            self.assertGreater(self.reds(self.safe.decode(data)), 100, fmt)
            name = 'photo.' + {'tiff': 'tif'}.get(fmt, fmt)
            self.assertTrue(make_req(attachments=((name, data),)).attachments[0].ok, fmt)

    def test_image_bomb(self):
        MR_ = need('vectordrive.ui.mail_render')
        data = big_png(60000, 60000)
        self.assertLess(len(data), 5000)
        t0 = time.perf_counter()
        self.assertTrue(self.safe.decode(data).isNull())
        self.assertIn('60000', MR_.render_piece('x.png', data).error)
        self.assertLess(time.perf_counter() - t0, 2)
        from vectordrive.io import raster
        p = self.dir / 'bombe.png'
        p.write_bytes(data)
        with self.assertRaises(ValueError) as e:
            raster.load_image(p)
        self.assertIn('trop grande', str(e.exception))                                     # dit, avec ses cotes
        self.assertIn('60000 × 60000', str(e.exception))

    def test_large_image_of_a_document_is_reduced(self):
        """Plus de 64 millions de pixels (scan A0, photo de 108 Mpx) : réduite à l'affichage, jamais disparue ; ses
        octets restent dans le document. Au-delà de 500 : dit à l'ouverture."""
        from vectordrive.core.document import Document, Image, Layer
        from vectordrive.core.geom import Affine
        from vectordrive.io import native, raster
        from vectordrive.ui.canvas import dib_to_qimage
        from vectordrive.ui.mainwin.files import read_ready
        q = QImage(10400, 8000, QImage.Format.Format_Mono)                                 # 83 Mpx, 10 Mo décodés
        q.fill(1)
        b = QBuffer()
        b.open(QIODevice.OpenModeFlag.WriteOnly)
        q.save(b, 'PNG')
        data = bytes(b.data())

        def opened(items):
            p = self.dir / 'grand.vdz'
            native.write(Document(layers=[Layer(name='a', items=items)]), str(p))
            return read_ready(str(p), None)

        def image(d, fmt='png'):
            return Image(data=d, fmt=fmt, matrix=Affine(100, 0, 0, -80, 0, 80))
        doc = opened([image(data)])
        im = next(doc.iter_leaves())
        self.assertEqual((im.data, doc.report), (data, []))
        self.assertIn(id(im.data), self.safe._READY)                                       # dans le fil de calcul
        for got in (raster.qimage_of(im), raster.qimage_of(im)):                           # d'avance, puis relue
            self.assertFalse(got is None or got.isNull())
            self.assertLessEqual(got.width() * got.height(), self.safe.MAX_PIXELS)
            self.assertAlmostEqual(got.width() / got.height(), 1.3, delta=0.001)
        self.assertEqual(self.safe._READY, {})
        self.assertEqual(self.safe.decode(data, self.safe.MAX_SOURCE).width(), 10400)      # l'éditeur : entière
        b = QBuffer()
        b.open(QIODevice.OpenModeFlag.WriteOnly)
        q.save(b, 'BMP')
        self.assertGreater(dib_to_qimage(bytes(b.data())[14:]).width(), 8000)              # DIB d'un VND : de même
        bmp = struct.pack('<IiiHHIIiiII', 40, 60000, -60000, 1, 24, 0, 0, 0, 0, 0, 0) + b'\0' * 64
        svg = self.svg[0]
        doc = opened([image(big_png(60000, 60000)), image(bmp, 'dib'), image(svg), image(data)])
        self.assertEqual([x for x in doc.report if '60000 × 60000' in x], doc.report[:1])
        self.assertIn('trop grande', doc.report[0])
        self.assertIn('non montrée', doc.report[1])
        self.assertEqual(len(doc.report), 2)
        self.safe._READY.clear()

    def test_no_other_decoder(self):
        """Les décodages d'images du cœur passent tous par la fonction sûre (ou sont dits ici)."""
        import re

        import vectordrive
        root = pathlib.Path(vectordrive.__file__).parent
        seen = set()
        for p in root.rglob('*.py'):
            for line in p.read_text(encoding='utf-8').splitlines():
                code = line.partition('  #')[0]
                if re.search(r'fromData\(|loadFromData\(|QImageReader\(|QSvgRenderer\(|QMovie\(', code) \
                        and not code.lstrip().startswith(('#', '"', '*')):
                    seen.add(p.relative_to(root).as_posix())
        # symbols : le PNG fait par notre propre processus de vignettes
        self.assertEqual(seen, {'core/safe_image.py', 'ui/symbols.py'})


class Process(unittest.TestCase):
    """Le processus de l'aperçu : de vrais lecteurs, arrêtés pour de bon, jamais la fenêtre figée."""

    def setUp(self):
        self.MP = need('vectordrive.ui.mail_preview')
        self.before = folders()
        self.pane = self.MP.PreviewPane()
        self.addCleanup(self.pane.deleteLater)
        self.pane.show()

    def closed(self):
        self.pane.stop()
        for t in self.pane._threads:
            t.join(30)
        self.assertIsNone(self.pane._guard.process)
        self.assertEqual(folders() - self.before, set())                                   # dossier effacé

    def test_slow_reader_never_freezes(self):
        from PySide6.QtCore import QTimer
        pane, gaps, last = self.pane, [0.0], [time.perf_counter()]

        def tick():
            now = time.perf_counter()
            gaps[0] = max(gaps[0], now - last[0])
            last[0] = now
        timer = QTimer()
        timer.timeout.connect(lambda: tick())
        timer.start(5)
        slow = slow_pdf(60000)
        pane.show_piece('petit.svg', SVG)                                                  # (le processus se lance)
        self.assertTrue(pane.wait(90000))
        self.assertEqual(tuple(round(v, 3) for v in pane.shown.size), (40, 20), pane.message.text())
        with mock.patch.object(self.MP, 'LIMIT_S', 1.0):
            p = pane._guard.process
            pane.show_piece('courbes.pdf', slow)                                           # délai dépassé : dit, arrêté
            self.assertTrue(pane.wait(60000))
            self.assertIn('trop long', pane.message.text())
            self.assertTrue(pane.force.isVisibleTo(pane))
            gone(self, p)
        pane.show_piece('courbes2.pdf', slow)                                              # annulé
        end = time.monotonic() + 60
        while (pane._guard.started < 2 or pane._guard.process is None) and time.monotonic() < end:
            self.MP.time.sleep(0.02)
            app.processEvents()
        pane.halt.click()
        self.assertIn('annulé', pane.message.text())
        pane.show_piece('courbes3.pdf', slow)                                              # une autre pièce choisie
        app.processEvents()
        pane.show_piece('photo.png', png())
        self.assertTrue(pane.wait(90000))
        self.assertIn('60 × 40 px', pane.info.text(), pane.message.text())
        pane.show_piece('courbes4.pdf', slow)                                              # et la fenêtre fermée
        app.processEvents()
        tick()
        timer.stop()
        self.closed()
        self.assertLess(gaps[0], 1.0)                                                      # l'interface reste vive

    def test_lost_process_is_said(self):
        from vectordrive.core import guarded_process as GP
        g = GP.Guarded('vectordrive.ui.mail_render:work')
        self.addCleanup(g.close)
        head, _body = g.call('liste.txt', b'abc', limit=30)
        self.assertEqual(head['text'], 'abc')
        head, _body = g.call('x.vdz', b'abime', limit=30)                                  # abîmée : dite
        self.assertTrue(head.get('error') or head.get('failed'))
        threading.Timer(0.5, g.kill).start()
        with self.assertRaises((GP.Lost, GP.Stopped)):
            g.call('courbes.pdf', slow_pdf(60000), limit=60)
        head, _body = g.call('liste.txt', b'abc', limit=30)                                # relancé
        self.assertEqual((head['text'], g.started), ('abc', 2))

    def test_process_that_cannot_start_is_said(self):
        """Dit tel quel, et l'aperçu se redemande : la pièce n'y est pour rien ; le texte, lui, se voit toujours."""
        from vectordrive.core import guarded_process as GP
        with mock.patch.object(GP.tempfile, 'mkdtemp', side_effect=OSError('disque plein')):
            self.pane.show_piece('plaque.svg', SVG)
            self.assertTrue(self.pane.wait(20000))
            self.assertIn('lancé', self.pane.message.text())
            self.assertTrue(self.pane.force.isVisibleTo(self.pane))
            self.pane.show_piece('liste.txt', b'abc')
            self.assertTrue(self.pane.wait(20000))
            self.assertEqual(self.pane.text.toPlainText(), 'abc')
        self.closed()

    def test_old_folders(self):
        from vectordrive.core import guarded_process as GP
        base = pathlib.Path(tempfile.mkdtemp())
        for name in ('vd_apercu_vieux', 'vd_apercu_neuf', 'autre_vieux'):
            (base / name).mkdir()
            (base / name / 'piece.svg').write_bytes(b'x')
        for name in ('vd_apercu_vieux', 'autre_vieux'):
            os.utime(base / name, (time.time() - 100000,) * 2)
        self.assertEqual(GP.clear_old_folders(base), 1)
        self.assertEqual(sorted(p.name for p in base.iterdir()), ['autre_vieux', 'vd_apercu_neuf'])


class Area(unittest.TestCase):
    """Les blocs, seuls."""

    def setUp(self):
        BA = need('vectordrive.ui.block_area')
        from PySide6.QtWidgets import QTextEdit
        self.BA = BA
        self.area = BA.BlockArea()
        self.addCleanup(self.area.deleteLater)
        for k in 'abcd':
            self.area.add_block(k, k.upper(), QTextEdit())
        self.area.set_default([(300, [('a', 200), ('b', 100)]), (600, [('c', 250), ('d', 50)])])
        self.area.resize(906, 600)
        self.area.show()
        self.pump()

    def pump(self):
        for _ in range(6):
            app.processEvents()

    def test_default_sizes_scaled(self):
        a, b, c = (self.area.blocks[k] for k in 'abc')
        self.assertAlmostEqual(a.width() / c.width(), 0.5, delta=0.03)
        self.assertAlmostEqual(a.height() / b.height(), 2.0, delta=0.1)
        self.area.resize(1506, 900)
        self.pump()
        self.assertAlmostEqual(a.width() / c.width(), 0.5, delta=0.03)                     # à l'échelle

    def test_move_fold_hide_show(self):
        area, seen = self.area, []
        area.changed.connect(lambda: seen.append(1))
        self.assertTrue(area.move_block('a', 1, 1))
        self.assertEqual(area.columns(), [['b'], ['c', 'a', 'd']])
        self.assertTrue(area.move_block('d', 0))                                           # une colonne neuve
        self.assertEqual(area.columns(), [['d'], ['b'], ['c', 'a']])
        self.assertTrue(area.move_block('d', 1, 0))                                        # sa colonne vide disparaît
        self.assertEqual(area.columns(), [['d', 'b'], ['c', 'a']])
        self.assertFalse(area.move_block('d', 0, 0))                                       # rien ne change
        self.assertTrue(area.move_block('d', 0, 2))
        self.assertEqual(area.columns(), [['b', 'd'], ['c', 'a']])
        area.set_folded('b', True)
        self.pump()
        self.assertLess(area.blocks['b'].height(), 40)
        self.assertFalse(area.blocks['b'].widget.isVisible())
        area.set_folded('d', True)                                                         # toute la colonne repliée
        self.pump()
        self.assertLess(area.blocks['d'].height(), 40)
        area.hide_block('b')
        area.hide_block('d')
        self.assertEqual((area.columns(), area.hidden()), ([['c', 'a']], ['b', 'd']))
        area.hide_block('a')
        self.assertFalse(area.hide_block('c'))                                             # le dernier reste
        area.show_block('d')
        self.assertEqual(area.columns(), [['d'], ['c']])                                   # sa colonne revient
        self.assertFalse(area.blocks['d'].folded)
        self.assertTrue(seen)

    def test_last_column_moves_right(self):
        area = self.area
        area.move_block('a', 0)
        self.assertEqual(area.columns(), [['a'], ['b'], ['c', 'd']])
        self.assertTrue(area.move_block('a', 1, 0))                                        # seul, une colonne plus loin
        self.assertEqual(area.columns(), [['a', 'b'], ['c', 'd']])

    def test_state_round_trip_and_bad_states(self):
        area = self.area
        area.move_block('a', 2)
        area.set_folded('c', True)
        area.hide_block('d')
        self.pump()
        area.split.setSizes([200, 300, 400])
        st = json.loads(json.dumps(area.state()))
        area.reset()
        self.assertEqual(area.columns(), [['a', 'b'], ['c', 'd']])
        self.assertTrue(area.restore(st))
        self.pump()
        self.assertEqual((area.columns(), area.hidden()), ([['b'], ['c'], ['a']], ['d']))
        self.assertTrue(area.blocks['c'].folded)
        w = area.split.sizes()
        self.assertAlmostEqual(w[0] / w[2], 0.5, delta=0.05)
        before = area.state()
        for bad in (None, [], 'x', {}, {'v': 99}, {'v': 1, 'colonnes': []}, {'v': 1, 'colonnes': 3, 'masques': []},
                    {'v': 1, 'colonnes': [{'l': 'x', 'blocs': [['a', 1, False]]}], 'masques': []},
                    {'v': 1, 'colonnes': [{'l': 9, 'blocs': [['a']]}], 'masques': []},
                    {'v': 1, 'colonnes': [{'l': 9, 'blocs': [[['a'], 1, False]]}], 'masques': []},
                    {'v': 1, 'colonnes': [{'l': float('inf'), 'blocs': [['a', 1, False]]}], 'masques': []}):
            self.assertFalse(area.restore(bad), bad)
        self.assertEqual(area.state(), before)
        # bloc inconnu sauté, bloc absent (neuf) remis à sa place d'office, doublon pris une fois
        self.assertTrue(area.restore({'v': 1, 'colonnes': [{'l': 300, 'blocs': [['b', 80, False], ['zz', 9, False],
                                                                                ['b', 80, False]]}], 'masques': []}))
        self.assertEqual(sorted(sum(area.columns(), [])), ['a', 'b', 'c', 'd'])

    def test_solo_is_not_kept(self):
        area = self.area
        area.set_folded('b', True)
        before = area.state()
        area.solo('c')
        self.pump()
        self.assertFalse(area.blocks['a'].isVisible())
        self.assertGreater(area.blocks['c'].width(), 850)
        self.assertEqual(area.state(), before)
        area.solo('')
        self.pump()
        self.assertTrue(area.blocks['a'].isVisible())
        self.assertTrue(area.blocks['b'].folded)

    def test_drag_title(self):
        """Le titre glissé à la souris : sur un bloc, au bord d'une colonne, puis abandonné."""
        area = self.area

        def drag(key, pos, release=True):
            bar = area.blocks[key].bar
            start, g = bar.mapToGlobal(QPoint(40, 8)), area.host.mapToGlobal(pos)
            left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
            for t, p, b in ((QEvent.Type.MouseButtonPress, start, left), (QEvent.Type.MouseMove, g, left),
                            *(((QEvent.Type.MouseButtonRelease, g, left),) if release else ())):
                app.sendEvent(bar, QMouseEvent(t, QPointF(bar.mapFromGlobal(p)), QPointF(p), b, b, none))
        c = area.blocks['c']
        top = c.mapTo(area.host, QPoint(0, 0))
        drag('a', top + QPoint(c.width() // 2, 4))
        self.pump()
        self.assertEqual(area.columns(), [['b'], ['a', 'c', 'd']])
        drag('d', QPoint(area.host.width() - 5, 200))
        self.pump()
        self.assertEqual(area.columns(), [['b'], ['a', 'c'], ['d']])
        drag('b', QPoint(area.host.width() // 2, 300), release=False)
        self.assertIsNotNone(area.dragging)
        self.assertTrue(area._marker.isVisible())
        self.assertTrue(area.cancel_drag())
        self.assertFalse(area.drop())
        self.assertEqual(area.columns(), [['b'], ['a', 'c'], ['d']])

    def test_menus(self):
        from PySide6.QtWidgets import QMenu
        area = self.area
        m = area.block_menu('a')
        self.addCleanup(m.deleteLater)
        acts = {a.text(): a for a in m.actions() if a.text()}
        self.assertFalse(acts['Monter'].isEnabled())
        acts['Dans la colonne de droite'].trigger()
        self.assertEqual(area.columns(), [['b'], ['c', 'd', 'a']])
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        area.blocks_menu(menu)
        self.assertEqual([a.isChecked() for a in menu.actions()], [True] * 4)
        menu.actions()[2].trigger()
        self.assertEqual(area.hidden(), ['c'])


class Window(unittest.TestCase):
    """La fenêtre entière, montrée hors écran."""

    @classmethod
    def setUpClass(cls):
        cls.review = need('vectordrive.ui.mail_review')
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(self.w.settings.remove, self.review.KEY)

    def dialog(self, req=None, show=True, **kw):
        req = req or make_req()
        dlg = self.review.MailBatDialog(self.w, req, hints(req), [{'nom': 'Société Exemple'}], kw.pop('client', ''),
                                        str(self.dir), **kw)
        self.addCleanup(dlg.deleteLater)
        if show:
            dlg.show()
            self.pump()
        return dlg

    def pump(self, n=8):
        for _ in range(n):
            app.processEvents()

    def key(self, dlg, k, mod=Qt.KeyboardModifier.NoModifier):
        target = dlg.focusWidget() or dlg
        app.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, k, mod))

    def test_first_size(self):
        for w, h in ((1366, 728), (1920, 1040), (3840, 2080), (1280, 680)):
            r = self.review.first_rect(QRect(0, 0, w, h))
            self.assertGreaterEqual(r.width(), min(2300, 0.9 * w), BEFORE)
            self.assertGreaterEqual(r.height(), min(1400, 0.88 * h))
            self.assertTrue(QRect(0, 0, w, h).contains(r.adjusted(-8, -32, 8, 8)))         # barre de titre dedans
            cols = self.review.default_columns(r.height())
            self.assertEqual(sorted(k for _w, rows in cols for k, _h in rows),
                             ['apercu', 'article', 'client', 'creation', 'mail', 'notes', 'pieces', 'resume'])
            for _w, rows in cols:
                self.assertLessEqual(sum(x for _k, x in rows), max(480, r.height() - 92))

    def test_small_window_cuts_nothing(self):
        dlg = self.dialog()
        self.assertLessEqual(dlg.minimumSize().width(), 1000)
        self.assertLessEqual(dlg.minimumSizeHint().height(), 600)
        dlg.resize(1284, 655)
        self.pump()
        self.assertEqual((dlg.size().width(), dlg.size().height()), (1284, 655))
        self.assertGreater(dlg.body.height(), 150, BEFORE)

    def test_full_screen_and_escape(self):
        dlg = self.dialog()
        app.sendEvent(dlg, QEvent(QEvent.Type.WindowActivate))
        dlg.toggle_full_screen()
        self.pump()
        self.assertTrue(dlg.is_full_screen())
        self.key(dlg, Qt.Key.Key_Escape)
        self.pump()
        self.assertFalse(dlg.is_full_screen())
        self.assertTrue(dlg.isVisible())                                                   # pas fermée
        dlg.toggle_maximized()
        self.assertTrue(dlg.isMaximized())
        dlg.set_full_screen(True)
        dlg.set_full_screen(False)
        self.assertTrue(dlg.isMaximized())                                                 # agrandie comme avant
        dlg.area.solo('mail')
        self.key(dlg, Qt.Key.Key_Escape)
        self.assertEqual(dlg.area.solo_key, '')
        self.key(dlg, Qt.Key.Key_Escape)
        self.assertFalse(dlg.isVisible())                                                  # ensuite seulement

    def test_layout_kept_between_windows(self):
        a = self.dialog()
        a.setGeometry(40, 40, 700, 600)                                                    # (écran d'essais : 800 px)
        a.area.move_block('resume', 2, 0)
        a.area.set_folded('client', True)
        a.area.hide_block('creation')
        a.pieces.header().resizeSection(0, 333)
        self.pump()
        a.reject()
        b = self.dialog()
        self.assertEqual(b.area.columns(), a.area.columns())
        self.assertEqual(b.area.hidden(), ['creation'])
        self.assertTrue(b.area.blocks['client'].folded)
        self.assertEqual((b.size().width(), b.size().height()), (700, 600))
        self.assertEqual(b.pieces.header().sectionSize(0), 333)
        self.assertTrue(b.values()['ouvrir_bat'])        # bloc masqué : valeurs gardées
        b.set_full_screen(True)
        b.reject()
        c = self.dialog()
        self.assertTrue(c.is_full_screen())                                                # rouverte en plein écran
        c.office.click()
        self.pump()
        self.assertFalse(c.is_full_screen())
        self.assertEqual(c.area.columns(), [[k for k, _h in rows] for _w, rows in self.review.default_columns(700)])
        self.assertEqual(c.area.hidden(), [])

    def test_bad_kept_layout_is_replaced(self):
        normal = self.dialog(show=False).area.columns()
        for bad in ('{', '[]', '{"v": 99}', '{"v": 1}', '{"v": 1, "blocs": {"v": 1, "colonnes": [], "masques": []}}',
                    '[' * 5000, 'null', json.dumps({'v': 1, 'blocs': None, 'geometrie': 5})):
            self.w.settings.setValue(self.review.KEY, bad)
            self.assertEqual(self.dialog(show=False).area.columns(), normal, bad[:40])

    def test_never_shown_keeps_nothing(self):
        dlg = self.dialog(show=False)
        dlg.reject()
        self.assertFalse(self.w.settings.contains(self.review.KEY))
        self.assertEqual(dlg.preview._threads, [])                                         # aucun aperçu calculé

    def test_overview_and_passages(self):
        dlg = self.dialog(suggestion='Société Exemple')
        st = dlg.states()
        self.assertEqual((st['client'], st['quantity'], st['dims'], st['thickness'], st['designation']),
                         ('douteux', 'douteux', 'trouve', 'manquant', 'trouve'))
        self.assertIn('Quantité', dlg.counts.text())
        self.assertTrue(dlg.show_source('quantity'))
        cur = dlg.body.textCursor().position()
        self.assertEqual(dlg.body.toPlainText().encode('utf-16-le')[2 * cur:2 * cur + 20].decode('utf-16-le'),
                         '25 plaques')                                                     # l'emoji d'avant compte deux
        dlg.show_source('quantity')                                                        # de nouveau : l'autre valeur
        self.assertIn('50', dlg.hint.text())
        marked = [s.cursor.selectedText() for s in dlg.body.extraSelections()]
        for t in ('25 plaques', 'laiton', '100 x 50 mm', 'PL-1001', 'CDE-7781', 'brossée'):
            self.assertIn(t, marked)
        self.assertNotIn('cuivre', marked)
        self.assertFalse(dlg.show_source('thickness'))
        self.assertIn('rien trouvé', dlg.hint.text())
        dlg.show_source('client')
        self.assertIn('contact@', dlg.sender_label.selectedText())
        dlg.show_source('designation')
        self.assertEqual(dlg.subject_label.selectedText(), 'Demande de prix gravures')
        app.sendEvent(dlg.material, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason))
        self.assertIn('Laiton', dlg.hint.text())                                           # le champ cliqué y mène
        self.assertEqual(dlg.resume.currentItem().text(0), 'Matière')
        dlg._body_clicked(dlg._u16.qt(dlg.req.text.index('PL-1002') + 2))                  # et le passage, au champ
        self.assertEqual(dlg.resume.currentItem().text(0), 'Références produit')
        dlg.quantity.setValue(50)
        self.assertEqual(dlg.state_of('quantity'), 'corrige')
        self.assertIn('corrigé', dlg.rows['quantity'].text(1))
        dlg.quantity.setValue(25)
        self.assertEqual(dlg.state_of('quantity'), 'douteux')
        dlg.delay.clear()
        self.assertEqual(dlg.state_of('delay'), 'manquant')

    def select(self, dlg, text):
        i = dlg.req.text.index(text)
        c = dlg.body.textCursor()
        c.setPosition(dlg._u16.qt(i))
        c.setPosition(dlg._u16.qt(i + len(text)), QTextCursor.MoveMode.KeepAnchor)
        dlg.body.setTextCursor(c)

    def test_selection_put_in_a_field(self):
        dlg = self.dialog(make_req(BODY + '\n').__class__(
            subject='Demande',
            text='Cotes \U0001F600 : 12 cm sur 8 cm en tôle de 1,5 mm, vingt pièces pour Durand, réf Z-9'))
        for text, key, get, want in (
                ('12 cm sur 8 cm', 'dims', lambda v: (v['largeur'], v['hauteur']), (120.0, 80.0)),
                ('1,5 mm', 'thickness', lambda v: v['epaisseur'], 1.5),
                ('vingt pièces', 'quantity', lambda v: v['quantite'], 20),
                ('tôle', 'material', lambda v: v['matiere'], 'tôle'),
                ('Durand', 'client', lambda v: v['client'], 'Durand'),
                ('Z-9', 'products', lambda v: v['references'][-1], 'Z-9'),
                ('pour Durand', 'comments', lambda v: v['commentaires'].splitlines()[-1], 'pour Durand')):
            self.select(dlg, text)
            self.assertTrue(dlg.take_selection(key), key)
            self.assertEqual(get(dlg.values()), want)
        self.assertEqual(dlg.req.text[dlg.spans['thickness'][0].start:dlg.spans['thickness'][0].end], '1,5 mm')
        self.select(dlg, 'tôle')
        self.assertFalse(dlg.take_selection('quantity'))                                   # aucun nombre : dit
        self.assertEqual(dlg.values()['quantite'], 20)
        menu = dlg.body_menu()
        self.addCleanup(menu.deleteLater)
        self.assertIn('Mettre dans', [a.text() for a in menu.actions()])
        next(a for a in menu.put.actions()if a.text() == 'Désignation').trigger()
        self.assertEqual(dlg.values()['designation'], 'tôle')

    def test_search_and_enter_creates_nothing(self):
        dlg = self.dialog()
        dlg.find.setText('PLAQUES')
        self.assertEqual((len(dlg._hits), dlg.found.text()), (2, '1 / 2'))
        dlg.find.setFocus()
        with mock.patch.object(type(dlg.find), 'hasFocus', return_value=True):
            self.key(dlg, Qt.Key.Key_Return)
            self.assertEqual(dlg.found.text(), '2 / 2')
            self.assertTrue(dlg.isVisible())                                               # « Créer » pas pris
            self.key(dlg, Qt.Key.Key_Escape)                                               # efface d'abord le mot
        self.assertEqual((dlg.find.text(), dlg.isVisible()), ('', True))
        dlg.find.setText('introuvable ici')
        self.assertEqual(dlg.found.text(), 'introuvable')

    def test_preview_of_attachments(self):
        dlg = self.dialog()
        self.assertTrue(dlg.preview.wait(20000))
        pane = dlg.preview
        self.assertEqual(dlg.pieces.currentItem().text(0), 'plaque.svg')                   # le dessin d'office
        self.assertEqual(tuple(round(v, 3) for v in pane.shown.size), (40, 20))
        self.assertIn('≠ 100 × 50 mm', pane.info.text())
        self.assertGreater(pane.shown.image.width(), 1.5 * pane.shown.image.height())      # sans bandes blanches
        pane.use.click()
        v = dlg.values()
        self.assertEqual((v['largeur'], v['hauteur']), (40.0, 20.0))
        self.assertIn('comme l’article', pane.info.text())
        before = pane.view.scale_now()
        pane.more.click()
        self.assertGreater(pane.view.scale_now(), before)
        pane.fit.click()
        self.assertAlmostEqual(pane.view.scale_now(), before, delta=1e-6)
        pane.next.click()
        self.assertTrue(pane.wait(20000))
        self.assertIn('60 × 40 px', pane.info.text())
        self.assertFalse(pane.use.isVisible())
        pane.next.click()
        self.assertTrue(pane.wait(20000))
        self.assertEqual(pane.page.text(), '1 / 2')
        pane.page_next.click()
        self.assertTrue(pane.wait(20000))
        self.assertEqual(pane.page.text(), '2 / 2')
        pane.next.click()
        self.assertTrue(pane.wait(20000))
        self.assertEqual(pane.text.toPlainText(), 'été <b>gras</b>')                       # du texte, jamais du HTML
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [])                   # rien d'écrit

    def test_preview_runs_off_the_ui_thread(self):
        MP = need('vectordrive.ui.mail_preview')
        names, threads, go = [], [], threading.Event()

        def slow(guard, name, data, page=0, limit=20.0, stopped=lambda: False):
            names.append(name)
            threads.append(threading.current_thread())
            while not go.wait(0.01):
                if stopped():
                    raise MP.Stopped
            return {'error': name}, b''
        with mock.patch.object(MP.Guarded, 'call', slow):
            t0 = time.perf_counter()
            dlg = self.dialog()
            first = dlg.preview._task
            dlg.pieces.setCurrentItem(dlg.pieces.topLevelItem(1))                          # une autre pièce choisie
            self.assertLess(time.perf_counter() - t0, 10)
            self.assertTrue(first.cancelled.is_set())
            for i in (2, 3, 2, 1):                                                         # clics pressés
                dlg.pieces.setCurrentItem(dlg.pieces.topLevelItem(i))
            go.set()
            self.assertTrue(dlg.preview.wait(20000))
            self.assertEqual(dlg.preview.message.text(), 'photo.png')                      # la dernière choisie
            go.clear()
            dlg.pieces.setCurrentItem(dlg.pieces.topLevelItem(2))                          # et fermée en plein calcul
            task, ts = dlg.preview._task, dlg.preview._threads
            dlg.reject()
            self.assertTrue(task.cancelled.is_set())
            for t in ts:
                t.join(20)
                self.assertFalse(t.is_alive())
            self.pump()
        self.assertTrue(threads and all(t is not threading.main_thread() for t in threads))
        self.assertTrue(dlg.preview._guard.closed)
        self.assertIsNone(dlg.preview.shown)

    def test_pieces_bad_heavy_and_refused(self):
        MP = need('vectordrive.ui.mail_preview')
        R = need('vectordrive.ui.mail_render')
        self.assertTrue(R.render_piece('x.pdf', b'%PDF-1.4 abime').error)
        self.assertTrue(R.render_piece('x.png', b'\x89PNG abime').error)
        self.assertTrue(R.render_piece('x.svg', b'<svg xmlns="http://www.w3.org/2000/svg"/>').error)
        self.assertTrue(R.render_piece('x.xlsx', b'PK').error)
        import io
        import zipfile
        z = io.BytesIO()
        with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as f:
            f.writestr('document.json', b' ' * 100_000)
        with mock.patch.object(R, 'MAX_ZIP', 50_000):
            self.assertIn('décompressé', R.render_piece('x.vdz', z.getvalue()).error)      # jamais décompressé
        text = 'é' * 10
        with mock.patch.object(R, 'MAX_TEXT', 7):                                          # coupé au milieu d'un « é »
            self.assertEqual(R.text_of(text.encode()), 'ééé')
        self.assertEqual(R.text_of('été'.encode('cp1252')), 'été')
        for head in ({'w': 4, 'h': 4, 'bpl': 16}, {'w': 99999, 'h': 99999, 'bpl': 4}):     # un résultat falsifié
            self.assertTrue(R.received(head, b'123').error)
        dlg = self.dialog()
        dlg.preview.wait(60000)
        with mock.patch.object(MP, 'HEAVY', 10):
            dlg.preview.show_piece('grosse.svg', SVG)
            self.assertIsNone(dlg.preview._task)                                           # sur demande seulement
            self.assertTrue(dlg.preview.force.isVisible())
            dlg.preview.force.click()
            self.assertTrue(dlg.preview.wait(60000))
            self.assertIsNotNone(dlg.preview.shown)
        dlg._show_item(dlg.pieces.topLevelItem(4))                                         # outil.exe : refusé, dit
        self.assertIsNone(dlg.preview._task)
        self.assertIn('.exe', dlg.preview.message.text())

    def test_drawing_preview_follows_no_link(self):
        """Un dessin qui cite une image distante : jamais demandée ; le fichier de passage est effacé."""
        R = need('vectordrive.ui.mail_render')
        svg = SVG.replace(b'</svg>', b'<image href="http://exemple.test/x.png" width="5" height="5"/></svg>')
        import socket
        before = folders()
        with mock.patch.object(socket, 'socket', side_effect=AssertionError('connexion')):
            got = R.render_piece('plaque.svg', svg)
        self.assertEqual(tuple(round(v, 3) for v in got.size), (40, 20), got.error)
        self.assertEqual(folders() - before, set())

    def test_first_piece_that_can_be_shown(self):
        dlg = self.dialog(make_req(attachments=(('contrat.docx', b'PK\3\4' + b'\0' * 40), ('liste.txt', b'abc'))))
        self.assertEqual(dlg.pieces.currentItem().text(0), 'liste.txt')

    def test_comments_follow_the_correction(self):
        """Les lignes du relevé suivent ; celles de l'utilisateur, jamais."""
        dlg = self.dialog()

        def lines():
            return dlg.comments.toPlainText().splitlines()
        self.assertIn('Quantité : 25', lines())
        dlg.comments.appendPlainText('Quantité : 25 à confirmer au téléphone')
        n = len(lines())
        dlg.quantity.setValue(30)
        self.assertIn('Quantité : 30', lines())
        self.assertNotIn('Quantité : 25', lines())
        self.assertEqual((lines()[-1], len(lines())), ('Quantité : 25 à confirmer au téléphone', n))
        dlg.mm_w.setValue(120)
        self.assertIn('Dimensions : 120 × 50 mm', lines())
        dlg.material.setText('Cuivre')
        self.assertIn('Matière : Cuivre', lines())
        dlg.material.clear()                                                               # vidé : sa ligne aussi
        self.assertFalse([x for x in lines() if x.startswith('Matière')])
        dlg.material.setText('Bronze')
        self.assertIn('Matière : Bronze', lines())
        text = dlg.comments.toPlainText().replace('Quantité : 30', 'Quantité : 30 (ou 40)')
        dlg.comments.setPlainText(text)                                                    # retouchée par l'utilisateur
        dlg.quantity.setValue(35)
        self.assertEqual(dlg.comments.toPlainText(), text)
        self.assertEqual(dlg.values()['commentaires'], text)

    def test_to_check_lists_hidden_missing(self):
        dlg = self.dialog()
        self.assertNotIn('Épaisseur', dlg.counts.text())                                   # visible, vide : rien à dire
        dlg.area.hide_block('article')
        self.pump()
        self.assertIn('Épaisseur', dlg.counts.text())
        dlg.area.show_block('article')
        self.pump()
        self.assertNotIn('Épaisseur', dlg.counts.text())

    def test_leaving_asks_when_something_was_typed(self):
        dlg = self.dialog()
        dlg.quantity.setValue(30)
        self.assertTrue(dlg.typed())
        with mock.patch.object(type(dlg), '_ask_leave', return_value=False) as ask:
            self.key(dlg, Qt.Key.Key_Escape)
            self.assertTrue(dlg.isVisible())
            dlg.close()
            self.assertTrue(dlg.isVisible())
            self.assertEqual(ask.call_count, 2)
        with mock.patch.object(type(dlg), '_ask_leave', return_value=True):
            self.key(dlg, Qt.Key.Key_Escape)
        self.assertFalse(dlg.isVisible())
        dlg = self.dialog()
        with mock.patch.object(type(dlg), '_ask_leave', side_effect=AssertionError('rien de saisi')):
            self.assertFalse(dlg.typed())
            self.key(dlg, Qt.Key.Key_Escape)
        self.assertFalse(dlg.isVisible())

    def test_very_long_message_is_said(self):
        from vectordrive.io import mail_request as MR
        dlg = self.dialog(MR.MailRequest(subject='Demande', text='mot ' * 30000))
        self.assertIn('100000', dlg.hint.text().replace(' ', ''))

    def test_message_text_is_never_html(self):
        dlg = self.dialog(make_req('<img src="http://exemple.test/x.png"> 5 plaques', subject='<b>Devis</b>'))
        self.assertIn('<img src=', dlg.body.toPlainText())
        tips = [it.toolTip(c) for tree in (dlg.resume, dlg.pieces) for i in range(tree.topLevelItemCount())
                for it in [tree.topLevelItem(i)] for c in range(tree.columnCount())]
        tips += [w.toolTip() for w in dlg.findChildren(QWidget)]
        self.assertFalse([x for x in tips if '<img' in x])                                 # une infobulle : du texte
        for q in (dlg.sender_label, dlg.subject_label, dlg.hint, dlg.preview.name, dlg.preview.info,
                  dlg.preview.message):
            self.assertEqual(q.textFormat(), Qt.TextFormat.PlainText)

    def test_values_unchanged(self):
        """Ce que la fenêtre rend au brouillon : les mêmes clés et valeurs qu'avant."""
        v = self.dialog(show=False, client='Société Exemple').values()
        self.assertEqual(set(v), {'client', 'reference', 'designation', 'matiere', 'quantite', 'largeur', 'hauteur',
                                  'epaisseur', 'delai', 'commentaires', 'dossier', 'extraire', 'importer',
                                  'nouvel_onglet', 'plaque', 'ouvrir_bat', 'references', 'autres', 'articles',
                                  'journal'})
        self.assertEqual((v['client'], v['quantite'], v['largeur'], v['importer'], v['reference']),
                         ('Société Exemple', 25, 100.0, ['plaque.svg'], 'CDE-7781'))
        self.assertEqual(v['extraire'], ['plaque.svg', 'photo.png', 'notice.pdf', 'liste.txt'])


if __name__ == '__main__':
    unittest.main()
