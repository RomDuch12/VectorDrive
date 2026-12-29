"""Round « raipop » (demande du 19/12 : « popup import si plusieurs choix possible, option import plusieurs versions »).
AI et PDF FABRIQUÉS ici : traits épais, aplats, plusieurs pages, filets. La fenêtre n'est jamais ouverte pour de vrai :
son `exec` est remplacé, les cases cochées comme le ferait l'utilisateur."""
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'raipop.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core.document import Document  # noqa: E402
from vectordrive.io import import_choice as IC  # noqa: E402
from vectordrive.io import pdf_stroke, registry  # noqa: E402
from vectordrive.ui.import_choice_dialog import STROKE_COLOR, ImportChoiceDialog  # noqa: E402

PT = 25.4 / 72
FILLED = b'0 0 0 rg 20 20 60 60 re f\n'
STROKED = b'0 0 0 RG 4 w 100 20 60 60 re S\n10 w 200 20 m 300 20 l S\n'
HAIR = b'0 0 0 RG 0.01 w 100 20 60 60 re S\n'


def pdf(*pages: bytes, fonts: bytes = b'') -> bytes:
    """Un PDF (ou un .ai) d'une page de 400 × 400 pt par contenu donné."""
    n = len(pages)
    kids = b' '.join(b'%d 0 R' % (3 + 2 * i) for i in range(n))
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [' + kids + b'] /Count %d >>' % n]
    for i, c in enumerate(pages):
        objs.append(b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] /Contents %d 0 R /Resources << %s >> >>'
                    % (4 + 2 * i, fonts))
        objs.append(b'<< /Length %d >>\nstream\n' % len(c) + c + b'\nendstream')
    out, at = b'%PDF-1.6\n%\xe2\xe3\xcf\xd3\n', []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b'%d 0 obj\n' % i + o + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1) + b''.join(b'%010d 00000 n \n' % a for a in at)
    return out + b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, xref)


def text(*words: bytes) -> bytes:
    """Des textes vivants (Helvetica, `pdf_text`)."""
    return b''.join(b'BT /F1 20 Tf 50 %d Td (%s) Tj ET\n' % (300 - 40 * i, w) for i, w in enumerate(words))


def pdf_text(*pages: bytes) -> bytes:
    """`pdf`, avec une police dans chaque page."""
    return pdf(*pages, fonts=b'/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>')


def wait(done, limit: float = 5.0) -> None:
    end = time.monotonic() + limit
    while not done() and time.monotonic() < end:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.005)


def shape_of(doc) -> list:
    """Ce qu'un dessin contient, sans ses identifiants."""
    return [(L.name, L.visible, [(type(it).__name__, it.tool, getattr(it, 'filled', None), sorted(it.extra),
                                  repr(getattr(it, 'path', None))) for it in L.items]) for L in doc.layers]


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='raipop_'))
        self.addCleanup(setattr, pdf_stroke, 'MODE', pdf_stroke.MODE)
        pdf_stroke.MODE = 'filaire'

    def file(self, *pages: bytes, name='logo.ai') -> str:
        p = self.dir / name
        p.write_bytes(pdf(*pages))
        return str(p)

    def probe(self, path):
        pr = IC.Probe()
        with IC.reading(probe=pr):
            doc = registry.open_document(path)
        return pr, doc


class Releve(Files):
    """Le relevé de la lecture : ce que le fichier offre, sans rien changer au dessin lu."""

    def test_traits_epais(self):
        path = self.file(FILLED + STROKED)
        pr, doc = self.probe(path)
        self.assertTrue(pr.several())
        self.assertEqual((pr.count, len(pr.pages)), (2, 1))
        self.assertAlmostEqual(pr.thin, 4 * PT, places=6)
        self.assertAlmostEqual(pr.thick, 10 * PT, places=6)
        self.assertEqual(shape_of(doc), shape_of(registry.open_document(path)))      # la lecture d'avant, à l'identique
        self.assertEqual(doc.report, registry.open_document(path).report)

    def test_epaisseur_agrandie_par_la_matrice(self):
        pr, _doc = self.probe(self.file(b'q 3 0 0 3 0 0 cm 2 w 10 10 m 50 10 l S Q\n'))
        self.assertAlmostEqual(pr.thick, 6 * PT, places=6)

    def test_un_seul_choix(self):
        """Aplats seuls, filets sans épaisseur, page blanche à côté : rien à demander."""
        for pages in ((FILLED,), (FILLED + HAIR,), (FILLED, b'')):
            pr, _doc = self.probe(self.file(*pages))
            self.assertFalse(pr.several(), pages)

    def test_plusieurs_pages(self):
        pr, _doc = self.probe(self.file(FILLED, b'', FILLED))
        self.assertTrue(pr.several())
        self.assertEqual([(p.number, len(p.items)) for p in pr.pages], [(1, 1), (3, 1)])

    def test_pages_avec_des_textes(self):
        """Relecture : le nombre de textes d'une page écrasait son numéro — page 2 décochée, une autre partait."""
        path = self.dir / 'textes.pdf'
        path.write_bytes(pdf_text(FILLED + text(b'un', b'deux', b'trois'), FILLED + text(b'a'), FILLED,
                                  text(b'b', b'c')))
        pr, _doc = self.probe(str(path))
        self.assertEqual([(p.number, len(p.items)) for p in pr.pages], [(1, 4), (2, 2), (3, 1), (4, 2)])
        for pages in ((1, 3), (2,), (4,)):
            with IC.reading(IC.Choice('filaire', pages)):
                doc = registry.open_document(str(path))
            self.assertEqual([L.name for L in doc.layers], [f'Page {n}' for n in pages])

    def test_choix_d_une_lecture(self):
        """Le choix vaut pour la lecture faite dedans, pas pour les autres ; il passe devant le réglage."""
        path = self.file(STROKED, FILLED, FILLED)
        with IC.reading(IC.Choice('les_deux', (1, 3))):
            doc = registry.open_document(path)
        self.assertEqual([L.name for L in doc.layers], ['Page 1', 'Page 1 · contours des traits', 'Page 3'])
        self.assertEqual([len(L.items) for L in registry.open_document(path).layers], [2, 1, 1])
        pdf_stroke.MODE = 'contours'
        with IC.reading(IC.Choice('filaire')):
            self.assertFalse(any(it.filled for it in registry.open_document(path).layers[0].items))
        self.assertTrue(all(it.filled for it in registry.open_document(path).layers[0].items))

    def test_meme_place(self):
        with IC.reading(IC.Choice('les_deux')):
            wire, out = registry.open_document(self.file(b'4 w 100 20 60 60 re S\n')).layers
        a, b = wire.items[0].bbox(), out.items[0].bbox()
        self.assertTrue(all(abs(x - y) < 0.002 for x, y in zip((a[0] - 2 * PT, a[1] - 2 * PT, a[2] + 2 * PT,
                                                                a[3] + 2 * PT), b)), (a, b))

    def test_lot_en_processus_suit_le_reglage(self):
        """Un processus de calcul ne connaît pas le réglage : il lui est donné avec le fichier."""
        doc = registry.read_for_open(self.file(STROKED), 'les_deux')
        self.assertEqual(len(doc.layers), 2)
        self.assertEqual(len(registry.read_for_open(self.file(STROKED)).layers), 1)


class Fenetre(Files):
    def dialog(self, *pages, **kw):
        pr, doc = self.probe(self.file(*pages))
        d = ImportChoiceDialog(None, 'logo.ai', pr, doc, **kw)
        self.addCleanup(d.deleteLater)
        return d

    def test_cases_des_versions(self):
        d = self.dialog(STROKED)
        self.assertIsNone(d.w_pages)
        self.assertEqual(d.choice(), IC.Choice())        # d'office : le filaire, comme avant
        d.w_strokes.setChecked(True)
        self.assertEqual(d.choice(), IC.Choice('les_deux'))
        d.w_wire.setChecked(False)
        self.assertEqual(d.choice(), IC.Choice('contours'))
        self.assertTrue(d.b_ok.isEnabled())
        d.w_strokes.setChecked(False)
        self.assertIsNone(d.choice())
        self.assertFalse(d.b_ok.isEnabled())             # rien de coché : rien à importer

    def test_cases_des_pages(self):
        d = self.dialog(FILLED, FILLED, FILLED)
        self.assertIsNone(d.w_strokes)                   # pas de trait épais : seulement les pages
        self.assertEqual(d.choice(), IC.Choice())
        d.w_pages.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(d.choice(), IC.Choice('filaire', (1, 3)))
        d.check_pages(False)
        self.assertFalse(d.b_ok.isEnabled())
        d.check_pages(True)
        self.assertEqual(d.choice(), IC.Choice())

    def test_apercu_suit_les_cases(self):
        """L'épaisseur du trait ne paraît dans l'aperçu que si ses contours sont cochés."""
        from PySide6.QtGui import QColor
        d = self.dialog(STROKED)
        want = QColor(STROKE_COLOR).hue()

        def orange() -> int:
            d.preview.resize(340, 260)
            im = d.preview.grab().toImage()
            return sum(1 for x in range(0, im.width(), 2) for y in range(0, im.height(), 2)
                       if im.pixelColor(x, y).saturation() > 60 and abs(im.pixelColor(x, y).hue() - want) < 12)
        self.assertEqual(orange(), 0)
        d.w_strokes.setChecked(True)
        both = orange()
        self.assertGreater(both, 50)
        d.w_wire.setChecked(False)
        self.assertGreaterEqual(orange(), both)          # le filaire n'est plus par-dessus
        self.assertEqual(d.preview.state, ('contours', None))


    def test_gros_dessin_la_fenetre_reste_vive(self):
        """Relecture : l'aperçu d'un gros dessin tenait la fenêtre des secondes ; jamais plus d'une demi-seconde, et un
        redimensionnement étire l'image déjà faite."""
        from vectordrive.ui.mainwin.files import paint_entries
        wave = b' '.join(b'%d %d %d %d %d %d c' % (20 + i % 300, 20 + i * 7 % 300, 60 + i * 3 % 300, 40 + i % 200,
                                                   30 + i * 5 % 300, 30 + i * 11 % 300) for i in range(20000))
        pr, doc = self.probe(self.file(b'0 0 0 RG 2 w 20 20 m ' + wave + b' S\n' + b'3 w 200 20 m ' + wave + b' S\n'))
        shown = paint_entries(doc)                       # fait dans le fil de calcul, comme à l'ouverture
        spent = []

        def step(fn):                                    # le calcul du fil de l'interface, pas son attente d'un cœur
            t = time.thread_time()
            fn()
            app.processEvents()
            spent.append(time.thread_time() - t)
        d = ImportChoiceDialog(None, 'logo.ai', pr, doc, shown)
        self.addCleanup(d.deleteLater)
        step(d.show)
        step(lambda: (d.w_strokes.setChecked(True), d.preview.repaint()))
        drawn = []
        real = type(d.preview)._draw
        with mock.patch.object(type(d.preview), '_draw', lambda *a: drawn.append(1) or real(*a)):
            for i in range(10):
                step(lambda i=i: d.resize(800 + 10 * i, 500))
            self.assertLess(len(drawn), 3)
            wait(lambda: d.preview._pix is not None and d.preview._pix[1][0] == d.preview.width())
            self.assertEqual(d.preview._pix[1][0], d.preview.width())    # net quand elle ne bouge plus
        d.close()
        self.assertLess(max(spent), 0.5)


class Window(Files):
    def setUp(self):
        super().setUp()
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close)
        self.asked = []
        from vectordrive.io import received
        kept = mock.patch.object(received, 'keep_root', lambda: self.dir / 'recues')
        kept.start()
        self.addCleanup(kept.stop)

    def close(self):
        self.w.settings.remove('import/traits')
        self.w.settings.remove('import/traits_demander')
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()

    def answering(self, strokes=False, wire=True, never=False, ok=True, during=None, seconds=0.0):
        """`exec` remplacé : les cases cochées, OK ou Annuler ; `during` : ce qui arrive pendant qu'elle est ouverte,
        `seconds` secondes."""
        def fake(dlg):
            self.asked.append(dlg.windowTitle())
            if during is not None:
                during()
            if seconds:
                loop = QEventLoop()
                QTimer.singleShot(int(seconds * 1000), loop.quit)
                loop.exec()
            if dlg.w_strokes is not None:
                dlg.w_strokes.setChecked(strokes)
                dlg.w_wire.setChecked(wire)
            dlg.w_never.setChecked(never)
            return int(ok)
        return mock.patch.object(ImportChoiceDialog, 'exec', fake)

    def pick(self, path):
        """Importer (Ctrl+I), ce fichier choisi dans la boîte."""
        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(path, '')):
            self.w.import_dialog()

    def layers(self):
        return [(L.name, len(L.items)) for L in self.w.canvas.doc.layers if L.items]


class Importer(Window):
    def test_plusieurs_versions_chacune_son_calque(self):
        with self.answering(strokes=True):
            self.pick(self.file(STROKED))
        self.assertEqual(len(self.asked), 1)
        self.assertEqual([n for n, _k in self.layers()], ['Page 1', 'Page 1 · contours des traits'])
        self.w.undo()                                    # un seul pas d'annulation
        self.assertEqual(self.layers(), [])

    def test_filaire_seul_pas_relu(self):
        with self.answering(), mock.patch.object(registry, 'open_document', wraps=registry.open_document) as read:
            self.pick(self.file(STROKED))
        self.assertEqual((len(self.asked), read.call_count), (1, 1))
        self.assertEqual([n for n, _k in self.layers()], ['Page 1'])

    def test_annuler_n_importe_rien(self):
        with self.answering(ok=False):
            self.pick(self.file(STROKED))
        self.assertEqual((len(self.asked), self.layers(), len(self.w._undo)), (1, [], 0))

    def test_pas_de_fenetre_sans_choix(self):
        with self.answering():
            self.pick(self.file(FILLED))
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.layers()), 1)

    def test_ne_plus_demander_garde_le_choix(self):
        from vectordrive.ui.options import value
        with self.answering(strokes=True, wire=False, never=True):
            self.pick(self.file(STROKED))
            self.assertEqual(value(self.w.settings, 'import/traits'), 'contours')
            self.assertEqual(pdf_stroke.MODE, 'contours')
            self.w.canvas.set_document(Document())
            self.pick(self.file(STROKED))
        self.assertEqual(len(self.asked), 1)             # la deuxième fois : rien n'est demandé
        self.assertTrue(all(it.filled for it in self.w.canvas.doc.iter_leaves()))

    def test_reglage_choisi_jamais_de_fenetre(self):
        for mode, n in (('filaire', 1), ('les_deux', 2), ('contours', 1)):
            self.w.settings.setValue('import/traits', mode)
            self.w.settings.setValue('import/traits_demander', '1')
            self.w.apply_options()
            self.w.canvas.set_document(Document())
            with self.answering():
                self.pick(self.file(STROKED))
            self.assertEqual((self.asked, len(self.layers())), ([], n), mode)

    def test_sans_l_utilisateur_le_filaire(self):
        """Scripts, assistant, mails, lots : jamais de fenêtre ; « Demander » y vaut le filaire."""
        a, b = self.file(STROKED), self.file(STROKED, name='autre.ai')
        with self.answering(strokes=True):
            self.w._import_file(a)
            self.w._import_files([a, b])
            self.w._files_dropped([a, b], 0.0, 0.0, ask=True)
            self.assertTrue(self.w.open_path(a))
            self.assertEqual(self.w.open_paths([a, b], ask=True), 2)
        self.assertEqual(self.asked, [])
        self.assertFalse(any('contours des traits' in L.name for t in self.w.docs for L in t.doc.layers))

    def test_lache_sur_le_plan_apres_le_depot(self):
        """La fenêtre attend la fin du dépôt : l'explorateur qui glisse n'est pas tenu."""
        path = self.file(STROKED)
        with self.answering(strokes=True):
            self.w.canvas.fileDropped.emit(path, 0.0, 0.0)
            self.assertEqual(self.asked, [])
            for _ in range(20):
                app.processEvents()
        self.assertEqual((len(self.asked), len(self.layers())), (1, 2))

    def test_colle_de_l_explorateur(self):
        with self.answering(strokes=True):
            self.w._files_dropped([self.file(STROKED)], 0.0, 0.0, ask=True)
        self.assertEqual((len(self.asked), len(self.layers())), (1, 2))


class Ouvrir(Window):
    def test_ouvrir_un_fichier_le_demande(self):
        for go in (lambda p: self.w.open_paths([p], ask=True), self.w.open_chosen):
            self.asked.clear()
            with self.answering(strokes=True):
                self.assertTrue(go(self.file(STROKED)))
            self.assertEqual(len(self.asked), 1)
            self.assertEqual(len(self.layers()), 2)

    def test_annuler_n_ouvre_rien(self):
        n = len(self.w.docs)
        with self.answering(ok=False):
            self.assertFalse(self.w.open_chosen(self.file(STROKED)))
        self.assertEqual((len(self.asked), len(self.w.docs)), (1, n))


class Arrivees(Window):
    """Fichiers passés par d'autres lancements, lâchés, reçus d'un mail ; un autre dessin ouvert pendant l'import."""

    def receive(self, *files):
        """Un lancement qui passe ces fichiers : rend les accusés déjà partis quand la main est rendue."""
        from vectordrive.ui import instance

        class Sock:
            acks, data, buf = 0, b''.join(os.fsencode(f) + b'\n' for f in files), b''

            def readAll(self):                           # noqa: N802 (API Qt)
                out, self.data = self.data, b''
                return out

            def property(self, _k):
                return self.buf

            def setProperty(self, _k, v):                # noqa: N802 (API Qt)
                self.buf = v

            def write(self, _b):
                self.acks += 1

            def flush(self):
                pass
        s = Sock()
        instance._read(self.w, s)
        return s.acks

    def opened(self):
        return sorted(pathlib.Path(t.doc.source_path).stem for t in self.w.docs if t.doc.source_path)

    def test_accuse_avant_la_question(self):
        """Le lanceur n'attend pas l'utilisateur ; la pièce jointe est déjà copiée quand il part."""
        from vectordrive.io import received
        a = self.file(STROKED, name='recu.ai')
        with self.answering(), mock.patch.object(received, 'is_transient', lambda p: True):
            self.assertEqual(self.receive(a), 1)
            self.assertEqual(self.asked, [])
            os.unlink(a)                                 # la messagerie efface sa pièce jointe
            wait(lambda: self.opened())
        self.assertEqual((len(self.asked), self.opened()), (1, ['recu']))

    def test_ouvrir_avec_plusieurs_fichiers_un_lancement_chacun(self):
        names = [self.file(STROKED, name=f'f{i}.ai') for i in range(3)]
        with self.answering():
            for f in names:
                self.assertEqual(self.receive(f), 1)
            wait(lambda: len(self.opened()) == 3)
        self.assertEqual((self.asked, self.opened()), ([], ['f0', 'f1', 'f2']))

    def test_un_fichier_arrive_sous_la_fenetre(self):
        """Il attend qu'elle se ferme : jamais deux fenêtres l'une sur l'autre."""
        a, b = self.file(STROKED, name='a.ai'), self.file(STROKED, name='b.ai')
        seen = []

        def during():
            if len(self.asked) == 1:
                self.receive(b)
            seen.append(self.opened())
        with self.answering(during=during, seconds=0.7):
            self.receive(a)
            wait(lambda: len(self.opened()) == 2, 8)
        self.assertEqual((len(self.asked), seen[1]), (2, ['a']))
        self.assertEqual(self.opened(), ['a', 'b'])

    def test_recu_pendant_un_calcul(self):
        """Un calcul tient les clics (`ui.progress`) : la question des versions attend sa fin, sinon sans réponse."""
        from vectordrive.ui import progress
        a = self.file(STROKED, name='a.ai')
        running = []
        QTimer.singleShot(50, lambda: self.receive(a))
        with self.answering(during=lambda: running.append(progress.RUNNING)):
            progress.run(self.w, 'calcul', time.sleep, 0.9)
            self.assertEqual(self.asked, [])
            wait(lambda: self.opened())
        self.assertEqual((running, self.opened()), ([0], ['a']))

    def test_la_meme_piece_deux_fois(self):
        """Double clic répété sur une pièce jointe, la première question annulée : la copie attendue reste."""
        from PySide6.QtWidgets import QMessageBox
        from vectordrive.io import received
        root, errors, answers = self.dir / 'copies', [], iter([0, 1])
        a = self.file(STROKED, name='jointe.ai')
        with mock.patch.object(received, 'keep_root', lambda: root), \
                mock.patch.object(received, 'is_transient', lambda p: 'copies' not in str(p)), \
                mock.patch.object(QMessageBox, 'critical', lambda *x: errors.append(x[2:])), \
                self.answering(during=lambda: len(self.asked) == 1 and self.receive(a)):
            first = ImportChoiceDialog.exec
            with mock.patch.object(ImportChoiceDialog, 'exec', lambda d: first(d) and next(answers)):
                self.receive(a)
                wait(lambda: self.opened() or errors)
        self.assertEqual((len(self.asked), errors, len(self.opened())), (2, [], 1))

    def test_fermer_juste_apres_un_double_clic(self):
        """L'accusé est parti : le fichier ouvert sans question avant la session ; ensuite le canal est
        fermé."""
        from vectordrive.ui import instance
        a, b = self.file(STROKED, name='a.ai'), self.file(STROKED, name='b.ai')
        self.w.start_session(tempfile.mkdtemp())
        kept = []
        real = self.w.save_session
        with mock.patch.dict(os.environ, {'VECTORDRIVE_INSTANCE': f'essai-raipop-{os.getpid()}'}):
            server = self.w._instance_server = instance.serve(self.w)
            self.assertTrue(server.isListening())
            with self.answering(), mock.patch.object(
                    self.w, 'save_session', lambda *x, **k: (kept.append(self.opened()), real(*x, **k))[1]):
                self.assertEqual(self.receive(a), 1)
                self.w.close()
        self.assertTrue(self.w._closing)
        self.assertEqual((self.asked, kept[0]), ([], ['a']))
        self.assertFalse(server.isListening())
        self.assertEqual(self.receive(b), 0)             # fermée : pas d'accusé pour un fichier qu'elle n'ouvrira pas

    def unreadable(self) -> list:
        """Un fichier illisible, un DWG (sans convertisseur : `closing`), une fiche de Mac et son vrai voisin."""
        bad, dwg, real = self.dir / 'casse.vdz', self.dir / 'plan.dwg', self.dir / 'logo.dxf'
        bad.write_bytes(b'pas un dessin')
        dwg.write_bytes(b'AC1032' + bytes(200))
        real.write_bytes(b'0\nEOF\n')
        mac = self.dir / '._logo.dxf'
        mac.write_bytes(bytes.fromhex('00051607') + bytes(4092))
        return [str(bad), str(dwg), str(mac)]

    def closing(self, shown: list):
        """Toute boîte de message comptée, au lieu de retenir la fenêtre ; journal et convertisseur à part."""
        from contextlib import ExitStack
        from PySide6.QtWidgets import QMessageBox
        from vectordrive import journal
        from vectordrive.io import dwg
        no = QMessageBox.StandardButton.No

        def missing(*_a, **_k):
            raise dwg.ConverterMissing('ODA File Converter absent')
        stack = ExitStack()
        for name in ('critical', 'question', 'warning', 'information'):
            stack.enter_context(mock.patch.object(QMessageBox, name, lambda *a, **k: shown.append(a[2]) or no))
        stack.enter_context(mock.patch.object(QMessageBox, 'exec', lambda b: shown.append(b.text()) or 0))
        stack.enter_context(mock.patch.object(journal, 'path', lambda: self.dir / 'erreurs.txt'))
        stack.enter_context(mock.patch.object(dwg, 'read', missing))
        return stack

    def close_with(self, *files) -> None:
        """Fichiers reçus juste avant la fermeture : aucun message ne retient la fenêtre, la session est enregistrée, les
        refus sont dans le journal, ce qui se lit est gardé."""
        shown, kept = [], []
        self.w.start_session(tempfile.mkdtemp())
        with self.closing(shown), self.answering(), \
                mock.patch.object(self.w, 'save_session', lambda: kept.append(len(self.w.docs))):
            self.w.receive_files(files)
            self.w.close()
        self.assertEqual((shown, self.asked, len(kept), self.w._closing), ([], [], 1, True))
        self.said = (self.dir / 'erreurs.txt').read_text(encoding='utf-8')
        self.read = any(L.items for t in self.w.docs for L in t.doc.layers)

    def test_fermer_avec_un_fichier_illisible(self):
        self.close_with(self.unreadable()[0])
        self.assertIn('casse.vdz', self.said)

    def test_fermer_avec_un_dwg_sans_convertisseur(self):
        self.close_with(self.unreadable()[1])
        self.assertIn('plan.dwg', self.said)

    def test_fermer_avec_une_fiche_de_mac(self):
        self.close_with(self.unreadable()[2])
        self.assertIn('._logo.dxf', self.said)

    def test_fermer_avec_rien_que_des_fiches_de_mac(self):
        mac = self.unreadable()[2]
        self.close_with(mac, mac)
        self.assertIn('._logo.dxf', self.said)

    def test_fermer_avec_un_lot_dont_un_bon(self):
        bad = self.unreadable()
        self.close_with(*bad, self.file(STROKED, name='bon.ai'))
        self.assertIn('casse.vdz', self.said)
        self.assertIn('plan.dwg', self.said)
        self.assertTrue(self.read)

    def test_fermeture_annulee_tout_redevient_comme_avant(self):
        """La fenêtre reste : les refus sont dits, et les fichiers suivants posent de nouveau leurs questions."""
        bad, dwg, mac = self.unreadable()
        self.w.session_dir = None
        shown = []
        with self.closing(shown):
            with mock.patch.object(self.w, '_confirm_discard', lambda: shown.append('fermer ?') or False):
                self.w.receive_files([bad])
                self.assertFalse(self.w.close())
            self.assertEqual((len(shown), shown[0]), (2, 'fermer ?'))
            self.assertIn('casse.vdz', shown[1])
            self.assertIsNone(self.w._refused)
            self.assertFalse(getattr(self.w, '_closing', False))
            for f in (bad, dwg, mac):
                shown.clear()
                self.w.open_path(f)
                self.assertEqual(len(shown), 1, f)

    LAUNCH = ('import pathlib, sys; sys.path.insert(0, sys.argv[1]); from vectordrive.ui import instance; '
              'real = instance.forward; '
              'instance.forward = lambda *a, **k: (pathlib.Path(sys.argv[2]).write_text("x"), real(*a, **k))[1]; ')

    def launch(self, code: str, *args, **env):
        """Un vrai second lancement (processus à part, sans écran) ; rendu quand il appelle `forward`."""
        import subprocess
        import sys
        mark = self.dir / f'parti{len(list(self.dir.iterdir()))}'
        root = str(pathlib.Path(registry.__file__).resolve().parents[2])
        p = subprocess.Popen([sys.executable, '-c', self.LAUNCH + code, root, str(mark), *args], encoding='utf-8',
                             stdout=subprocess.PIPE, env={**os.environ, 'PYTHONIOENCODING': 'utf-8', **env})
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        end = time.monotonic() + 30
        while not mark.exists() and p.poll() is None and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(mark.exists())
        time.sleep(1.0)                                  # connecté, son fichier envoyé
        return p

    def test_envoye_pendant_l_enregistrement_de_la_session(self):
        """La fenêtre se ferme sans l'avoir pris : le lancement ouvre la sienne, avec la session et son fichier."""
        from vectordrive.ui import instance
        a, b = self.file(STROKED, name='gardé.ai'), self.file(FILLED, name='envoyé.ai')
        session = tempfile.mkdtemp()
        code = ('import time, VectorDrive; from PySide6.QtWidgets import QApplication; '
                'from vectordrive.ui.main_window import MainWindow as M; '
                'made = []; init = M.__init__; '
                'M.__init__ = lambda w, *a, **k: (made.append(w), init(w, *a, **k))[1]\n'
                'def run(*_a):\n'
                '    end = time.monotonic() + 3\n'
                '    while time.monotonic() < end: QApplication.processEvents()\n'
                '    print("onglets", sorted(L.name for w in made for t in w.docs for L in t.doc.layers if L.items), '
                'len(made), flush=True)\n'
                '    return 0\n'
                'QApplication.exec = run\n'
                'VectorDrive.main(sys.argv[3:])')
        self.w.open_path(a)
        self.w.canvas.doc.layers[0].name = 'déjà là'
        self.w.start_session(session)
        got = []
        real = self.w.save_session

        def slow():
            got.append(self.launch(code, b, VECTORDRIVE_SESSION=session))
            return real()
        with mock.patch.dict(os.environ, {'VECTORDRIVE_INSTANCE': f'essai-raipop-{os.getpid()}'}):
            self.w._instance_server = instance.serve(self.w)
            with mock.patch.object(self.w, 'save_session', slow):
                self.w.close()
            out = got[0].communicate(timeout=60)[0]
        self.assertIn("onglets ['Page 1', 'déjà là'] 1", out)

    def test_accuse_seulement_lent(self):
        """La fenêtre occupée répond tard : le fichier est à elle, le lancement n'en ouvre pas une autre."""
        from vectordrive.ui import instance
        a = self.file(FILLED, name='lent.ai')
        code = ('from PySide6.QtCore import QCoreApplication; app = QCoreApplication([]); '
                'print("rendu", instance.forward(sys.argv[3]), flush=True)')
        for late in (2.0, 7.0):                          # avant, puis après la fin de l'attente du lanceur (5 s)
            with self.subTest(late=late), self.answering(), \
                    mock.patch.dict(os.environ, {'VECTORDRIVE_INSTANCE': f'essai-raipop-{os.getpid()}-{int(late)}'}):
                server = self.w._instance_server = instance.serve(self.w)
                n = len([t for t in self.w.docs if any(L.items for L in t.doc.layers)])
                p = self.launch(code, a)
                time.sleep(late - 1.0)
                wait(lambda: p.poll() is not None, 10)
                wait(lambda: False, 1.0)
                self.assertIn('rendu True', p.communicate(timeout=20)[0])
                self.assertEqual(len([t for t in self.w.docs if any(L.items for L in t.doc.layers)]), n + (n == 0))
                server.close()

    def test_script_jamais_de_fenetre(self):
        a = self.file(STROKED)
        with self.answering():
            self.assertEqual(self.w.open_received([a], ask=False), 1)
            self.w.hold_received(True)
            self.w.open_received([a])
            self.assertEqual(self.w.hold_received(False), 1)
        self.assertEqual(self.asked, [])
        main = (pathlib.Path(registry.__file__).resolve().parents[2] / 'VectorDrive.py').read_text(encoding='utf-8')
        self.assertIn('someone = not args.script', main)
        self.assertIn('*args.autres], ask=someone', main)

    def test_annuler_efface_la_copie_recue(self):
        from vectordrive.io import received
        root = self.dir / 'copies'
        a = self.file(STROKED, name='jointe.ai')

        def copies():
            return [p.name for p in root.rglob('*') if p.is_file()]
        with mock.patch.object(received, 'keep_root', lambda: root), \
                mock.patch.object(received, 'is_transient', lambda p: 'copies' not in str(p)):
            with self.answering(ok=False):
                self.assertEqual(self.w.open_received([a]), 0)
            self.assertEqual((len(self.asked), copies()), (1, []))
            with self.answering():
                self.assertEqual(self.w.open_received([a]), 1)
            self.assertEqual(copies(), ['jointe.ai'])
            with self.answering(ok=False):               # la même pièce rouverte : la copie ouverte n'est pas effacée
                self.w.open_received([a])
            self.assertEqual(copies(), ['jointe.ai'])

    def test_import_dans_le_dessin_vise(self):
        """Un autre fichier s'ouvre pendant la question : l'import va dans le dessin d'où il a été demandé, vide ou
        non ; ce dessin fermé entre-temps : rien n'est importé ailleurs."""
        a, b = self.file(STROKED, name='a.ai'), self.file(FILLED, name='b.pdf')
        home = self.w.docs[self.w.doc_index]
        with self.answering(strokes=True, during=lambda: self.w.open_paths([b])):
            self.pick(a)
        self.assertIs(self.w.docs[self.w.doc_index], home)
        self.assertEqual(len(self.layers()), 2)
        self.assertEqual([len(L.items) for t in self.w.docs if t is not home for L in t.doc.layers], [1])

        def closed():
            self.w.open_paths([b])
            home.modified = False
            self.w.modified = False
            self.w.close_tab(next(i for i, t in enumerate(self.w.docs) if t is home), answer='non')
        before = len(self.asked)
        with self.answering(during=closed):
            self.pick(a)
        self.assertEqual(len(self.asked), before + 1)
        self.assertFalse(any(t is home for t in self.w.docs))
        self.assertTrue(all(sum(len(L.items) for L in t.doc.layers) == 1 for t in self.w.docs))

    def test_lache_avec_un_autre_fichier(self):
        from PySide6.QtWidgets import QMessageBox
        a, note = self.file(STROKED), self.dir / 'note.txt'
        note.write_text('x', encoding='utf-8')
        with self.answering(), mock.patch.object(QMessageBox, 'critical', return_value=None):
            self.w._open_dropped([a, str(note)])
            self.assertEqual(self.asked, [])
            self.w._open_dropped([a])
        self.assertEqual(len(self.asked), 1)


class Reglage(Window):
    def test_demander_d_office(self):
        from vectordrive.ui.options import option_of, value
        self.assertEqual(option_of('import/traits').default, IC.ASK)
        self.assertEqual({c[0] for c in option_of('import/traits').choices}, {IC.ASK, *pdf_stroke.MODES})
        self.assertEqual(value(self.w.settings, 'import/traits'), IC.ASK)
        self.assertEqual(pdf_stroke.MODE, 'filaire')

    def test_ancien_defaut_ecrit_par_f10_oublie_une_fois(self):
        """OK dans F10 écrivait « filaire » sans qu'il ait été choisi ; un choix fait depuis est gardé."""
        from vectordrive.ui.options import value
        st = self.w.settings
        for old, want in (('filaire', IC.ASK), ('les_deux', 'les_deux')):
            st.remove('import/traits_demander')
            st.setValue('import/traits', old)
            self.w.apply_options()
            self.assertEqual(value(st, 'import/traits'), want)
        st.setValue('import/traits', 'filaire')
        self.w.apply_options()
        self.assertEqual(value(st, 'import/traits'), 'filaire')


if __name__ == '__main__':
    unittest.main()
