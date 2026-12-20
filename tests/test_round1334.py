"""Round « reml » (demande du 12/12 : « import eml présente le corps du mail, importe le dessin, prérempli client et
réf(s) produit et autres infos (vide si non trouvé), un import ai a donné une gravure par contour fermé, prendre par
défaut l'import comme un article et technicien dégroupe/regroupe selon son jugement de la demande […] fichier partagé
de journalisation et indexage de toutes les demandes traitees »).
Des .eml FABRIQUÉS ici (jamais un vrai message, aucune messagerie, aucun réseau) et un .ai FABRIQUÉ (PDF de quatre
contours fermés, comme un Illustrator ≥ 9) : le corps montré, les réf(s) produit et autres infos préremplies (vides si
rien n'est trouvé), l'import pris comme un article (avant : une gravure par contour), dégroupé puis regroupé, le
journal partagé (écriture sous verrou, lignes abîmées sautées, plusieurs écrivains, « déjà traitée », consultation)."""
import json
import os
import pathlib
import tempfile
import threading
import time
import unittest
from email.message import EmailMessage
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'reml.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = ('avant : ni corps du message montré, ni réf(s) produit ni autres infos, un objet (une gravure) par contour '
          'importé, aucun journal des demandes traitées')
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm" viewBox="0 0 40 20">'
       b'<rect x="0" y="0" width="40" height="20" fill="none" stroke="black"/></svg>')
BODY = ('Bonjour,\n\nMerci de nous chiffrer 3 plaques en laiton de 100 x 50 mm, finition brossée.\n'
        'Références produit : PL-1001, PL-1002 et PL-1003\n'
        'Couleur : noir. Fixation par adhésif double face. Police Arial gras.\n'
        'Commande n° CDE-7781\nTél. 01 23 45 67 89\n\nCordialement,\nCamille')
SENDER = 'Camille Essai <contact@exemple-essai.test>'
CLIENT = 'Société Exemple'                                 # fabriquée


def need(mod: str, attr: str = ''):
    """Le module (ou son attribut) neuf du round, ou l'échec qui dit qu'il manque (arbre d'avant)."""
    import importlib
    try:
        m = importlib.import_module(mod)
        return getattr(m, attr) if attr else m
    except (ImportError, AttributeError):
        raise AssertionError(BEFORE) from None


def MR():
    from vectordrive.io import mail_request
    return mail_request


def ai_bytes(n: int = 4) -> bytes:
    """Un .ai fabriqué : PDF (Illustrator ≥ 9) de `n` contours fermés séparés, comme des lettres vectorisées."""
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape
    from vectordrive.io import pdf
    d = Document()
    for i in range(n):
        d.add(Shape(path=geom.Path([geom.rect(10 * i, 0, 8, 12)]), tool=0))
    p = pathlib.Path(tempfile.mkdtemp()) / 'logo.pdf'
    pdf.write(d, p)
    return p.read_bytes()


def make_eml(folder, *, body=BODY, subject='Demande de prix plaques', sender=SENDER, attachments=(),
             name='demande.eml', message_id='<essai-1@exemple-essai.test>') -> pathlib.Path:
    m = EmailMessage()
    m['From'] = sender
    m['To'] = 'atelier@exemple.test'
    m['Subject'] = subject
    m['Date'] = 'Fri, 11 Dec 2026 10:30:00 +0100'
    if message_id:
        m['Message-ID'] = message_id
    m.set_content(body)
    for fname, data, maintype, subtype in attachments:
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=fname)
    p = pathlib.Path(folder) / name
    p.write_bytes(bytes(m))
    return p


class Prefill(unittest.TestCase):
    def test_products_and_other_infos(self):
        h = MR().hints(BODY)
        self.assertEqual(getattr(h, 'products', None), ['PL-1001', 'PL-1002', 'PL-1003'], BEFORE)
        lines = h.others.splitlines()
        self.assertIn('Téléphone : 01 23 45 67 89', lines)
        self.assertIn('Couleur : noir', lines)
        self.assertIn('Finition : brossée', lines)
        self.assertIn('Fixation : adhésif, double face', lines)
        self.assertIn('Police : Arial gras', lines)
        self.assertEqual(h.reference, 'CDE-7781')                          # déjà la référence : pas répétée
        self.assertFalse([x for x in lines if x.startswith('N° de commande')])
        self.assertIn('N° de commande : CDE-7781', MR().other_infos('Commande n° CDE-7781', 'PL-1001'))
        self.assertEqual(MR().products('article 3 plaques ; réf. 100x50 ; modèle de lettre ; le 12/12'), [])
        self.assertEqual(MR().products('Réf. : CMD-2026-118\nRéf A-12 ; B-34 + C-56'), ['CMD-2026-118', 'A-12',
                                                                                         'B-34', 'C-56'])
        empty = MR().hints('Bonjour, pouvez-vous me rappeler ? Merci')
        self.assertEqual((empty.products, empty.others), ([], ''))          # vide si rien n'est trouvé

    def test_identity_and_prefill(self):
        mr = MR()
        d = pathlib.Path(tempfile.mkdtemp())
        need('vectordrive.io.mail_request', 'prefill')
        req = mr.read_eml(make_eml(d))
        self.assertEqual(mr.identity(req), 'mid:essai-1@exemple-essai.test')
        raw = make_eml(d, message_id='', name='b.eml').read_bytes()
        a, b = mr.read_data('b.eml', raw), mr.read_data('copie.eml', raw)
        self.assertTrue(mr.identity(a).startswith('sha:'))
        self.assertEqual(mr.identity(a), mr.identity(b))                    # même contenu : même demande
        book = [{'nom': CLIENT, 'courriel': 'contact@exemple-essai.test'}]
        f = mr.prefill(req, book)
        self.assertEqual((f['client'], f['references'], f['quantite'], f['largeur'], f['hauteur'], f['matiere']),
                         (CLIENT, ['PL-1001', 'PL-1002', 'PL-1003'], 3, 100.0, 50.0, 'Laiton'))
        self.assertIn('Merci de nous chiffrer', f['corps'])
        self.assertEqual(f['empreinte'], mr.identity(req))
        blank = mr.prefill(mr.read_eml(make_eml(d, body='Bonjour', subject='', sender='x@inconnu.test',
                                                name='c.eml')), book)
        for k in ('client', 'suggestion', 'references', 'reference', 'designation', 'matiere', 'quantite',
                  'largeur', 'epaisseur', 'delai', 'autres'):
            self.assertFalse(blank[k], k)


class Review(unittest.TestCase):
    """Relecture du 12/12 : un essai par défaut corrigé."""

    def test_legal_mentions_are_not_products(self):
        mr = MR()
        for text in ('Pénalités de retard : article L.441-10 du Code de commerce.',
                     'Conformément à l\'art. 1234-5 du code civil', 'Réf. 2026', 'Modèle 2026 ; un modèle 3D',
                     'Bonjour\n--\nSociété Fictive SAS\nSIRET 123 456 789 00012\nNos produits : voir catalogue 2026',
                     'Une plaque svp.\n--\nIBAN FR76 3000 6000 0112 3456 7890 189'):
            h = mr.hints(text)
            self.assertEqual((h.products, h.reference), ([], ''), text)
        self.assertEqual(mr.hints('Article n° 4521-B et 4522-B').products, ['4521-B', '4522-B'])
        self.assertEqual(mr.hints('Réf. client : 4521-B\nRéf. commande : CMD-77').products, ['4521-B'])

    def test_reply_quote_and_workshop_never_read(self):
        mr = MR()
        reply = ('RE: Votre BAT\nOK pour le BAT, merci.\n\nLe 10/12/2026 à 09:00, Atelier Essai a écrit :\n'
                 '> Réf. PL-9999 en laiton brossé\n> Atelier Essai - Tél. 05 99 88 77 66\n> Fixation par vis')
        h = mr.hints(reply)
        self.assertEqual((h.products, h.reference, h.others, h.material), ([], '', '', ''))
        h = mr.hints('Bonjour, en finition brossée.\n\nDe : X\nEnvoyé : lundi\nRéf. PL-9999\nTél. 05 99 88 77 66')
        self.assertEqual((h.products, h.others), ([], 'Finition : brossée'))
        fwd = mr.hints('TR: plaques\n\n---- Message transféré ----\nRéf. PL-1234\n> Réf. ZZ-999')
        self.assertEqual(fwd.products, ['PL-1234'])                          # un transfert : sa demande, sans « > »
        mine = ['Atelier Essai\nTél. +33 5 99 88 77 66']                     # coordonnées de l'atelier (F10)
        h = mr.hints('Bonjour\nVotre numéro : 05 99 88 77 66\nMoi : 01 23 45 67 89', ignore=mine)
        self.assertEqual(h.others, 'Téléphone : 01 23 45 67 89')

    def test_other_infos_need_a_label_or_a_known_value(self):
        mr = MR()
        self.assertEqual(mr.hints('couleurs vives et durables ; je suis mat. ; vis à vis de la porte ; '
                                  'vis-à-vis ; police d\'assurance').others, '')
        lines = mr.hints('Couleur : bleu nuit\nFinition : mate\nFixation : 4 vis inox\nPolice : Futura').others
        self.assertEqual(lines.splitlines(), ['Couleur : bleu nuit', 'Finition : mate', 'Fixation : 4 vis inox',
                                              'Police : Futura'])
        self.assertIn('Couleur : rouge', mr.hints('texte en couleur rouge').others)

    def test_identity_ignores_line_endings(self):
        mr = MR()
        a = b'From: x@essai.test\r\nSubject: s\r\n\r\nBonjour\r\n'
        self.assertEqual(mr.identity(mr.read_data('a.eml', a)),
                         mr.identity(mr.read_data('b.eml', a.replace(b'\r\n', b'\n'))))

    def test_journal_bom_and_queue(self):
        mlg = need('vectordrive.io.mail_log')
        d = pathlib.Path(tempfile.mkdtemp())
        path, spool = str(d / mlg.FILE), str(d / 'attente.jsonl')
        pathlib.Path(path).write_bytes(b'\xef\xbb\xbf{"id": "bom"}\n')
        self.assertEqual([e['id'] for e in mlg.read(path)], ['bom'])        # première ligne gardée
        self.assertLessEqual(mlg.WAIT, 0.5)                                 # le fil de l'interface n'attend pas
        lock = pathlib.Path(path + mlg.LOCK)
        lock.write_text('autre poste')
        self.assertTrue(mlg.queue(path, {'id': 'q1'}, spool))
        self.assertTrue(mlg.queue(path, {'id': 'q2'}, spool))
        self.assertEqual(mlg.retry(spool, wait=0.1), 0)                     # toujours occupé : rien de perdu
        self.assertEqual([e['entree']['id'] for e in mlg.pending(spool)], ['q1', 'q2'])
        lock.unlink()
        self.assertEqual(mlg.retry(spool, wait=0.1), 2)
        self.assertEqual([e['id'] for e in mlg.read(path)], ['bom', 'q1', 'q2'])   # dans l'ordre
        self.assertEqual(mlg.pending(spool), [])


def ids(mlg, path):
    return [e['id'] for e in mlg.read(path)]


class Recheck(unittest.TestCase):
    """Contre-relecture du 12/12 (file locale) : un essai par défaut corrigé."""

    def setUp(self):
        self.mlg = need('vectordrive.io.mail_log')
        self.d = pathlib.Path(tempfile.mkdtemp())
        self.sp = str(self.d / 'poste' / self.mlg.SPOOL)

    def test_refused_rewrite_makes_no_duplicate(self):
        """Mineur 1 : réécriture de la file refusée (antivirus) → les lignes écrites ne sont pas réécrites."""
        mlg, sp = self.mlg, self.sp
        j = str(self.d / 'j' / mlg.FILE)
        mlg.queue(j, {'id': 'a'}, sp)
        mlg.queue(j + '.autre', {'id': 'b'}, sp)                            # pas encore écrite (autre journal tenu)
        pathlib.Path(j + '.autre').parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(j + '.autre' + mlg.LOCK).write_text('autre poste')
        with mock.patch.object(pathlib.Path, 'replace', side_effect=PermissionError('tenu')):
            self.assertEqual(mlg.retry(sp, wait=0.1), 1)
        self.assertEqual([e['entree']['id'] for e in mlg.pending(sp)], ['b'])   # « a » écrite : plus en attente
        self.assertEqual(mlg.retry(sp, wait=0.1), 0)
        self.assertEqual(ids(mlg, j), ['a'], 'avant : a écrite deux fois')
        j2 = str(self.d / 'j2' / mlg.FILE)
        sp2 = str(self.d / 'poste2' / mlg.SPOOL)
        mlg.queue(j2, {'id': 'c'}, sp2)
        with mock.patch.object(pathlib.Path, 'unlink', side_effect=PermissionError('tenu')):
            self.assertEqual(mlg.retry(sp2), 1)
        self.assertEqual((mlg.retry(sp2), mlg.pending(sp2)), (0, []))
        self.assertEqual(ids(mlg, j2), ['c'], 'avant : c écrite deux fois')
        self.assertFalse(os.path.exists(sp2))                               # file vidée au passage suivant
        self.assertFalse(os.path.exists(sp2 + mlg.DONE))

    def test_queue_during_retry_is_kept(self):
        """Mineur 2 : deux fenêtres du poste → une ligne mise en file pendant la réécriture n'est pas perdue."""
        mlg, sp = self.mlg, self.sp
        j = str(self.d / 'j' / mlg.FILE)
        mlg.queue(j, {'id': 'x1'}, sp)
        real = mlg.append

        def append_and_other(p, e, **kw):                                   # l'autre fenêtre met sa ligne en file
            ok = real(p, e, **kw)
            if e['id'] == 'x1':
                self.assertTrue(mlg.queue(j, {'id': 'x2'}, sp))
            return ok
        with mock.patch.object(mlg, 'append', side_effect=append_and_other):
            self.assertEqual(mlg.retry(sp), 1)
        self.assertEqual([e['entree']['id'] for e in mlg.pending(sp)], ['x2'], 'avant : x2 perdue')
        lock = pathlib.Path(sp + mlg.LOCK)                                  # la file sous verrou (autre fenêtre)
        lock.write_text('autre fenêtre')
        t = time.monotonic()
        self.assertFalse(mlg.queue(j, {'id': 'x3'}, sp))                    # attend, puis le dit : jamais à moitié
        self.assertLess(time.monotonic() - t, mlg.SPOOL_WAIT + 2)
        self.assertEqual(mlg.retry(sp), 1)                                  # x2 écrite, file pas réécrite…
        self.assertTrue(os.path.exists(sp))
        lock.unlink()
        self.assertEqual(mlg.retry(sp), 0)                                  # … ni réécrite deux fois après
        self.assertEqual(ids(mlg, j), ['x1', 'x2'])
        self.assertFalse(os.path.exists(sp))
        mlg.queue(j, {'id': 'x4'}, sp)
        turn = pathlib.Path(sp + mlg.RETRY + mlg.LOCK)                      # un passage déjà en cours : pas deux
        turn.write_text('autre fenêtre')
        self.assertEqual(mlg.retry(sp), 0)
        turn.unlink()
        self.assertEqual(mlg.retry(sp), 1)
        self.assertEqual(ids(mlg, j), ['x1', 'x2', 'x4'])


class Journal(unittest.TestCase):
    def setUp(self):
        self.mlg = need('vectordrive.io.mail_log')
        self.path = str(pathlib.Path(tempfile.mkdtemp()) / 'partage' / self.mlg.FILE)

    def test_append_read_find_search(self):
        mlg = self.mlg
        self.assertEqual(mlg.read(self.path), [])                           # absent : vide
        self.assertTrue(mlg.append(self.path, {'id': 'mid:a', 'client': 'Échantillon', 'references': ['X-1']}))
        with open(self.path, 'ab') as f:                                    # une ligne abîmée, puis une coupée
            f.write(b'{pas du json}\n{"id": "mid:coup')
        self.assertTrue(mlg.append(self.path, {'id': 'mid:b', 'client': 'Autre'}))
        got = mlg.read(self.path)
        self.assertEqual([e['id'] for e in got], ['mid:a', 'mid:b'])        # abîmées sautées, la suivante entière
        self.assertEqual(len(mlg.find(got, 'mid:a')), 1)
        self.assertEqual(mlg.find(got, ''), [])
        self.assertEqual([e['id'] for e in mlg.search(got, 'echantillon x-1')], ['mid:a'])
        self.assertEqual(len(mlg.search(got, '')), 2)
        self.assertFalse(os.path.exists(self.path + mlg.LOCK))              # verrou rendu

    def test_lock_wait_and_stale(self):
        mlg = self.mlg
        os.makedirs(os.path.dirname(self.path))
        lock = self.path + mlg.LOCK
        pathlib.Path(lock).write_text('autre poste')
        t = time.monotonic()
        self.assertFalse(mlg.append(self.path, {'id': 'x'}, wait=0.2))     # pris par un autre : non inscrite
        self.assertLess(time.monotonic() - t, 5.0)                          # jamais de blocage
        self.assertEqual(mlg.read(self.path), [])
        with mock.patch.object(mlg, 'STALE', 0.6):                          # poste arrêté en pleine écriture : repris
            self.assertTrue(mlg.append(self.path, {'id': 'y'}, wait=5))     # une fois resté le même assez longtemps
        self.assertEqual([e['id'] for e in mlg.read(self.path)], ['y'])

    def test_many_writers(self):
        mlg = self.mlg

        def writer(k):
            for i in range(20):
                self.assertTrue(mlg.append(self.path, {'id': f'{k}-{i}', 'texte': 'é' * 300}, wait=30))
        threads = [threading.Thread(target=writer, args=(k,)) for k in range(6)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        got = mlg.read(self.path)
        self.assertEqual(len(got), 120)
        self.assertEqual(len({e['id'] for e in got}), 120)
        self.assertEqual(len(pathlib.Path(self.path).read_bytes().splitlines()), 120)   # ni ligne mêlée ni perdue


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.io import clients as CL
        from vectordrive.ui.main_window import MainWindow
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.book = self.dir / 'carnet'                                    # carnet d'essai, jamais le vrai
        env = mock.patch.dict(os.environ, {CL.ENV: str(self.book)})
        env.start()
        self.addCleanup(env.stop)
        CL.add(self.book, CLIENT, '', courriel='contact@exemple-essai.test')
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

    def engravings(self):
        from vectordrive.io import proof
        return proof.engravings(self.w.canvas.doc, proof.ProofInfo())

    def run_mail(self, eml, **params):
        p = {'dossier': str(self.dir / 'pj'), 'ouvrir_bat': False}
        p.update(params)
        return self.w.bat_from_mail(str(eml), params=p, exec_dialog=False)

    def test_ai_is_one_article_then_ungroup_regroup(self):
        """Reproduction : un .ai de quatre contours fermés donnait quatre gravures au BAT et au devis."""
        from vectordrive.core.document import Group
        eml = make_eml(self.dir, attachments=(('logo.ai', ai_bytes(4), 'application', 'postscript'),))
        got = self.run_mail(eml)
        self.assertEqual(len(got['importes']), 4)
        eng = self.engravings()
        self.assertEqual(len(eng), 1, BEFORE)                               # avant : 4
        self.assertIsInstance(eng[0], Group)
        self.assertIs(got.get('article'), eng[0])
        self.assertEqual(len(eng[0].children), 4)
        self.assertEqual(self.w.canvas.selection, [eng[0]])
        self.assertIn('Dégrouper', self.w.statusBar().currentMessage())
        self.w.ungroup()                                                    # le technicien sépare…
        self.assertEqual(len(self.engravings()), 4)
        self.w.canvas.select(self.engravings()[:2])                         # … puis regroupe à son jugement
        self.w.group()
        self.assertEqual(len(self.engravings()), 3)
        self.w.user_undo()
        self.w.user_undo()
        self.assertEqual(len(self.engravings()), 1)                         # défait : l'article d'office

    def test_article_modes(self):
        att = (('logo.ai', ai_bytes(4), 'application', 'postscript'), ('cadre.svg', SVG, 'image', 'svg+xml'))
        self.run_mail(make_eml(self.dir, attachments=att, name='a.eml'), articles='fichier')
        self.assertEqual(sorted(len(g.children) if hasattr(g, 'children') else 1 for g in self.engravings()),
                         [1, 4], BEFORE)                                    # un article par pièce jointe
        self.assertFalse([L for L in self.w.canvas.doc.layers[1:] if not L.items])   # aucun calque importé vide
        self.run_mail(make_eml(self.dir, attachments=att, name='b.eml'), articles='objet')
        self.assertEqual(len(self.engravings()), 5)                         # comme avant, au choix
        self.run_mail(make_eml(self.dir, attachments=att, name='c.eml'))
        self.assertEqual(len(self.engravings()), 1)                         # d'office : tout l'import = un article

    def test_dialog_shows_body_and_prefilled_form(self):
        from vectordrive.io import clients as CL
        from vectordrive.ui.mail_bat_dialog import MailBatDialog
        mr = MR()
        req = mr.read_eml(make_eml(self.dir, body=BODY + '\n<b>pas du HTML</b>'))
        h = mr.hints(req.subject + '\n' + req.text)
        dlg = MailBatDialog(self.w, req, h, CL.load(self.book), CLIENT, str(self.dir))
        try:
            body = getattr(dlg, 'body', None)
            self.assertIsNotNone(body, BEFORE)
            self.assertTrue(body.isReadOnly())
            self.assertIn('<b>pas du HTML</b>', body.toPlainText())         # du texte, jamais lu comme du HTML
            v = dlg.values()
            self.assertEqual((v['client'], v['references'], v['articles'], v['journal']),
                             (CLIENT, ['PL-1001', 'PL-1002', 'PL-1003'], 'un', True))
            self.assertIn('Couleur : noir', v['autres'])
            dlg.products.setText('A-100 ; B-200, A-100')                    # corrigé par le technicien
            dlg.others.setPlainText('')
            dlg.articles.setCurrentIndex(dlg.articles.findData('objet'))
            v = dlg.values()
            self.assertEqual((v['references'], v['autres'], v['articles']), (['A-100', 'B-200'], '', 'objet'))
            self.assertIsNone(dlg.seen)
        finally:
            dlg.deleteLater()

    def test_journal_written_seen_and_consulted(self):
        from vectordrive.io import proof
        from vectordrive.ui import mail_bat_dialog as MB
        eml = make_eml(self.dir, attachments=(('cadre.svg', SVG, 'image', 'svg+xml'),))
        got = self.run_mail(eml, reference='')
        path = got.get('journal')
        self.assertTrue(path, BEFORE)
        self.assertTrue(path.startswith(str(self.book)))                    # d'office : dossier du carnet de clients
        mlg = need('vectordrive.io.mail_log')
        (e,) = mlg.read(path)
        self.assertEqual((e['id'], e['client'], e['references'], e['origine'], e['quantite'], e['pieces']),
                         ('mid:essai-1@exemple-essai.test', CLIENT, ['PL-1001', 'PL-1002', 'PL-1003'], 'Fichier', 3,
                          ['cadre.svg']))
        self.assertNotIn('Cordialement', json.dumps(e, ensure_ascii=False))   # jamais le texte du message
        doc = self.w.canvas.doc
        self.assertEqual(proof.doc_fields(doc)['reference'], 'PL-1001, PL-1002, PL-1003')   # sans référence : les réfs
        self.assertEqual(doc.extra['demande_mail']['references'], ['PL-1001', 'PL-1002', 'PL-1003'])
        self.assertIn('Téléphone : 01 23 45 67 89', doc.extra['info']['comments'])
        seen = []

        def fake_exec(dlg):
            seen.append(dlg.seen.text() if dlg.seen is not None else '')
            return 0
        with mock.patch.object(MB.MailBatDialog, 'exec', new=fake_exec):
            self.assertIsNone(self.w.bat_from_mail(str(eml)))               # le même message, à nouveau
        self.assertEqual(len(seen), 1)
        self.assertIn('Déjà traitée le ' + e['traite'], seen[0])
        self.assertEqual(len(mlg.read(path)), 1)                            # annulé : rien de plus au journal
        self.run_mail(make_eml(self.dir, name='autre.eml', message_id='<essai-2@exemple-essai.test>',
                               body='Bonjour, 2 badges'), journal=False)
        self.assertEqual(len(mlg.read(path)), 1)                            # décoché : pas inscrite
        from vectordrive.ui.mail_import import show_journal
        dlg = show_journal(self.w, self.w.settings, exec_dialog=False)
        try:
            self.assertEqual(dlg.table.rowCount(), 1)
            self.assertEqual(dlg.table.item(0, 2).text(), CLIENT)
            dlg.filter.setText('introuvable')
            self.assertEqual(dlg.table.rowCount(), 0)
            dlg.filter.setText('pl-1002')
            self.assertEqual(dlg.table.rowCount(), 1)
        finally:
            dlg.deleteLater()

    def test_busy_journal_queued_without_blocking(self):
        """Relecture : journal occupé — attente courte, ligne mise en attente puis réécrite, un seul compte rendu."""
        mlg = need('vectordrive.io.mail_log')
        spool = pathlib.Path(mlg.spool_path())
        self.addCleanup(lambda: spool.unlink(missing_ok=True))
        path = pathlib.Path(mlg.path_for(self.w.settings))
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = pathlib.Path(str(path) + mlg.LOCK)
        lock.write_text('autre poste')
        t = time.monotonic()
        got = self.run_mail(make_eml(self.dir))
        self.assertLess(time.monotonic() - t, 4.0)
        self.assertEqual((got['journal'], got['journal_attente']), ('', True))
        msg = self.w.statusBar().currentMessage()
        self.assertIn('Brouillon créé', msg)                                # le compte rendu gardé…
        self.assertIn('mise en attente', msg)                               # … et l'avis du journal
        self.assertEqual(len(mlg.pending()), 1)
        lock.unlink()
        self.assertEqual(mlg.retry(), 1)
        (e,) = mlg.read(str(path))
        self.assertEqual(e['id'], 'mid:essai-1@exemple-essai.test')
        self.assertEqual(mlg.pending(), [])

    def test_dead_journal_set_aside_and_shown(self):
        """Contre-relecture, moyen : une ligne en file pour un journal mort (dossier changé dans F10) ne retient plus
        les demandes neuves ; elle est mise de côté, comme une ligne de plus de 7 jours, et la fenêtre le dit."""
        mlg = need('vectordrive.io.mail_log')
        from vectordrive.ui.mail_import import show_journal
        spool = mlg.spool_path()
        for f in (spool, spool + mlg.DONE, mlg.dropped_path()):
            self.addCleanup(pathlib.Path(f).unlink, missing_ok=True)
        path = mlg.path_for(self.w.settings)
        self.assertTrue(mlg.queue(str(self.dir / 'ancien_partage_disparu' / mlg.FILE), {'id': 'mort'}))
        self.assertTrue(mlg.queue(path, {'id': 'vieille'}))
        lines = pathlib.Path(spool).read_text('utf-8').splitlines()
        old = json.loads(lines[1])
        old['quand'] -= (mlg.KEEP_DAYS + 1) * 86400
        pathlib.Path(spool).write_text(lines[0] + '\n' + json.dumps(old) + '\n', 'utf-8')
        got = self.run_mail(make_eml(self.dir))
        self.assertEqual((got['journal'], bool(got.get('journal_attente'))), (path, False), 'avant : mise en file')
        self.assertEqual(ids(mlg, path), ['mid:essai-1@exemple-essai.test'])   # tout de suite : vu des autres postes
        self.assertEqual(mlg.pending(), [])
        self.assertEqual([e['entree']['id'] for e in mlg.dropped()], ['mort', 'vieille'])
        dlg = show_journal(self.w, self.w.settings, exec_dialog=False)
        try:
            self.assertIsNotNone(dlg.dropped)
            self.assertIn('2 demande(s)', dlg.dropped.text())
            self.assertIn(mlg.dropped_path(), dlg.dropped.text())
        finally:
            dlg.deleteLater()
        self.assertTrue(mlg.queue(str(self.dir / 'autre' / mlg.FILE), {'id': 'm2'}))
        self.assertTrue(mlg.queue(path, {'id': 'occupe'}))
        lock = pathlib.Path(path + mlg.LOCK)
        lock.write_text('autre poste')
        self.assertEqual(mlg.retry(current=path, wait=0.1), 0)
        self.assertEqual([e['entree']['id'] for e in mlg.pending(journal=path)], ['occupe'])  # file du journal courant
        self.assertEqual([e['entree']['id'] for e in mlg.pending()], ['occupe'])
        lock.unlink()
        self.assertEqual(mlg.retry(current=path), 1)
        self.assertEqual(len(mlg.dropped()), 3)

    def test_journal_command(self):
        self.assertIn('bat_mail_log', self.w.A, BEFORE)
        act = self.w.A['bat_mail_log']
        r = self.w.ribbon
        placed = [b for t in range(r.count()) if r.page(t) is not None for g in r.page(t).groups()
                  for b in g.buttons() if b.defaultAction() is act]
        self.assertEqual(len(placed), 1)                                    # dans le ruban, à côté du BAT par mail
        with mock.patch.object(self.w, 'mail_journal') as f:
            act.trigger()
            f.assert_called_once_with()
        dlg = self.w.mail_journal(exec_dialog=False)
        try:
            self.assertEqual(dlg.table.rowCount(), 0)                       # journal encore vide
        finally:
            dlg.deleteLater()

    def test_import_mail_entry_point_and_setting(self):
        import_mail = need('vectordrive.ui.mail_import', 'import_mail')
        from vectordrive.ui import options
        mlg = need('vectordrive.io.mail_log')
        self.assertEqual(options.BY_KEY[mlg.SETTING].kind if mlg.SETTING in options.BY_KEY else '', 'folder')   # F10
        shared = self.dir / 'partage'
        self.w.settings.setValue(mlg.SETTING, str(shared))
        self.addCleanup(self.w.settings.remove, mlg.SETTING)
        raw = make_eml(self.dir, attachments=(('logo.ai', ai_bytes(3), 'application', 'postscript'),)).read_bytes()
        got = import_mail(self.w, data=('message.eml', raw), origin='MailCraft : boîte « Essai », message 7',
                          params={'dossier': str(self.dir / 'pj2'), 'ouvrir_bat': False}, exec_dialog=False)
        self.assertEqual(got['journal'], str(shared / mlg.FILE))
        (e,) = mlg.read(got['journal'])
        self.assertEqual(e['origine'], 'MailCraft : boîte « Essai », message 7')
        self.assertEqual(len(self.engravings()), 1)                         # même chemin : un article
        self.assertIsNone(import_mail(self.w, exec_dialog=False))           # rien à lire : rien


if __name__ == '__main__':
    unittest.main()
