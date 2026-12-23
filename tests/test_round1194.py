"""Round 1194 (demande du 28/11) : « Devis propose aussi sa page PDF totalement paramétrable, BaT peut l'imprimer en
page 2; ». Données synthétiques (deux carrés, trois lignes de devis inventées)."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdevis.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pypdf import PdfReader  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import proof  # noqa: E402
from vectordrive.plugins import REGISTRY, Api, PluginInfo  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : le devis n’avait pas de page PDF et le BAT ne savait pas la joindre'
#: deux lignes : 2 × 10 € (30 min) + 1 × 30 € (1 h 15) → 50 € HT
DATA = {'numero': 'D-42', 'date': '28/11/2026', 'client': 'Client essai', 'reference': 'R7',
        'lignes': [{'designation': 'Plaque gravée', 'quantite': 2, 'prix_unitaire': 10.0, 'temps': 30,
                    'matiere': 'Laiton', 'reference': 'P1'},
                   {'designation': 'Préparation', 'quantite': 1, 'prix_unitaire': 30.0, 'temps': 75}]}
BLUE = '0.1216 0.3059 0.6118 rg'                         # #1f4e9c en remplissage


def qp():
    try:
        from vectordrive.io import quote_page
    except ImportError:
        raise AssertionError(BEFORE)
    return quote_page


def two_squares():
    d = Document()
    d.plate = None
    d.add(Shape(path=geom.Path([geom.rect(0, 0, 20, 20)])))
    d.add(Shape(path=geom.Path([geom.rect(40, 0, 20, 20)])))
    return d


def bat_info(**kw):
    kw.setdefault('title_block', False)
    kw.setdefault('legend', False)
    kw.setdefault('orientation', 'portrait')
    try:
        return proof.ProofInfo(**kw)
    except TypeError:
        raise AssertionError(BEFORE)


def read(path):
    return PdfReader(str(path), strict=True).pages


def box(page):
    mb = page.mediabox
    return float(mb.width), float(mb.height)


def contents(page) -> str:
    return page.get_contents().get_data().decode('latin-1')


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.settings = QSettings(str(self.folder / 'reglages.ini'), QSettings.Format.IniFormat)
        self.old = (list(REGISTRY.bat_pages), list(getattr(REGISTRY, 'quotes', [])))

    def tearDown(self):
        REGISTRY.bat_pages[:] = self.old[0]
        if hasattr(REGISTRY, 'quotes'):
            REGISTRY.quotes[:] = self.old[1]


class QuotePdf(Base):

    def test_one_page_pdf_with_its_settings_applied(self):
        Q = qp()
        L = Q.QuoteLayout(orientation='paysage', color_accent='#1f4e9c', tva=20.0, discount=10.0,
                          columns=['reference', 'designation', 'temps', 'total'], labels={'reference': 'Code'},
                          conditions='Devis valable un mois.', footer='Pied de page libre')
        p = self.folder / 'devis.pdf'
        page = Q.write(p, DATA, L)
        pages = read(p)
        self.assertEqual(len(pages), 1)                                     # une seule page
        w, h = box(pages[0])
        self.assertGreater(w, h)                                            # paysage (A4 : 842 × 595)
        self.assertAlmostEqual(w, 297 / proof.PT_MM, places=1)
        self.assertIn(BLUE, contents(pages[0]))                             # la couleur du titre et des intitulés
        self.assertEqual(page.columns, ['reference', 'designation', 'temps', 'total'])
        t = page.texts
        heads = [t.index(x) for x in ('Code', 'Désignation', 'Temps', 'Total HT')]
        self.assertEqual(heads, sorted(heads))                              # dans l'ordre choisi
        self.assertNotIn('Qté', t)                                          # colonne non choisie
        self.assertNotIn('Réf.', t)                                         # intitulé renommé
        for s in ('Devis', 'N° D-42', 'Date : 28/11/2026', 'Client essai', 'Plaque gravée', '30 min', '1 h 15',
                  'Total HT', '50,00 €', 'Remise (10 %)', '-5,00 €', '45,00 €', 'TVA (20 %)', '9,00 €',
                  'Total TTC', '54,00 €', 'Devis valable un mois.', 'Pied de page libre'):
            self.assertIn(s, t)
        self.assertEqual((page.shown, page.hidden), (2, 0))

    def test_neutral_defaults_and_bounded_settings(self):
        Q = qp()
        L = Q.QuoteLayout()
        self.assertEqual((L.company, L.logo, L.conditions, L.footer), ('', '', '', ''))   # aucune donnée en dur
        self.assertEqual((L.color_text, L.color_accent, L.page, L.orientation), ('#000000', '#000000', 'A4',
                                                                                  'portrait'))
        self.assertEqual(L.columns, ['designation', 'quantite', 'prix_unitaire', 'total'])
        back = Q.QuoteLayout.from_dict(dict(L.to_dict(), tva='5.5', margin_top=500,
                                            columns=['total', 'inconnue', 'designation'], page='B9'))
        self.assertEqual(back.tva, 5.5)
        self.assertEqual(back.margin_top, Q.MARGIN[1])                     # borné
        self.assertEqual(back.columns, ['total', 'designation'])            # ordre gardé, inconnue écartée
        self.assertEqual(back.page, 'A4')
        page = Q.build(Q.sample())
        self.assertEqual(len(page.prims) > 0, True)
        self.assertEqual(Q.QuoteLayout.from_dict(L.to_dict()), L)
        bad = Q.QuoteLayout.from_dict({'color_accent': 'bleu', 'color_header': '', 'color_lines': '#12345',
                                       'decimals': float('inf'), 'tva': 'nan', 'logo_h': '1e999'})
        self.assertEqual((bad.color_accent, bad.color_header, bad.color_lines), ('#000000', '', '#808080'))
        self.assertEqual((bad.decimals, bad.tva, bad.logo_h), (2, 20.0, 18.0))   # illisibles : valeurs d'office

    def test_totals_rounded_vat_unticked_currency_and_long_cells(self):
        Q = qp()
        data = {'devise': 'CHF', 'lignes': [{'designation': 'a', 'quantite': 1, 'prix_unitaire': 0.004},
                                             {'designation': 'b', 'quantite': 1, 'prix_unitaire': 0.004}]}
        t = Q.totals(data, Q.QuoteLayout())
        self.assertEqual(t['brut'], 0.0)                                    # chaque ligne arrondie, puis la somme
        t = Q.totals(DATA, Q.QuoteLayout(show_tva=False))
        self.assertEqual((t['tva'], t['ttc']), (0.0, 50.0))                 # TVA décochée : TTC = HT
        page = Q.build(DATA, Q.QuoteLayout(show_tva=False))
        self.assertIn('Total TTC', page.texts)
        self.assertNotIn('TVA (20 %)', page.texts)
        self.assertEqual(page.texts[page.texts.index('Total TTC') + 1], '50,00 €')
        self.assertIn('50,00 €', Q.build(dict(DATA, devise='CHF')).texts)  # la devise de la mise en page prime
        self.assertIn('50,00 CHF', Q.build(dict(DATA, devise='CHF'), Q.QuoteLayout(currency='')).texts)
        long = dict(DATA, lignes=[{'designation': ' '.join(['mot'] * 200), 'quantite': 1, 'prix_unitaire': 1.0}])
        rows = [s for s in Q.build(long).texts if s.startswith('mot')]
        self.assertEqual(len(rows), Q.CELL_LINES)                          # coupé à trois lignes…
        self.assertTrue(rows[-1].endswith('…'))                             # … et dit

    def test_long_quote_goes_on_totals_complete(self):       # 23/12 : pages de suite, plus de lignes tues
        Q = qp()
        data = dict(DATA, lignes=[{'designation': f'Ligne {k}', 'quantite': 1, 'prix_unitaire': 1.0}
                                  for k in range(200)])
        p = self.folder / 'long.pdf'
        page = Q.write(p, data, Q.QuoteLayout(show_tva=False, show_ttc=False))
        pages = [page, *page.suite]
        self.assertEqual(len(read(p)), len(pages))
        self.assertEqual((sum(x.shown for x in pages), sum(x.hidden for x in pages)), (200, 0))
        self.assertIn('200,00 €', pages[-1].texts)                          # toutes les lignes comptées
        for pr in [pr for x in pages for pr in x.prims]:                    # rien sous la marge du bas
            b = pr.path.bbox() if pr.path is not None and pr.path.contours else None
            if b:
                self.assertGreaterEqual(b[1], 15.0 - 1.0)


class QuoteDialog(Base):

    def dialog(self, data=DATA, doc=None, **params):
        Q = qp()
        try:
            from vectordrive.ui.quote_page_dialog import open_quote_page
        except ImportError:
            raise AssertionError(BEFORE)
        dlg = open_quote_page(None, data, self.settings, exec_dialog=False, params=params or None, doc=doc)
        self.addCleanup(dlg.deleteLater)
        return Q, dlg

    def test_dialog_settings_kept_and_pdf_written(self):
        Q, dlg = self.dialog(orientation='paysage', tva=10.0, color_accent='#1f4e9c')
        dlg.company.setPlainText('Mon entreprise\n1 rue de l’Essai')
        dlg.number.setText('D-43')
        p = dlg.write_pdf(str(self.folder / 'fenetre.pdf'))
        self.assertTrue(p)
        pages = read(p)
        self.assertEqual(len(pages), 1)
        w, h = box(pages[0])
        self.assertGreater(w, h)
        self.assertIn(BLUE, contents(pages[0]))
        dlg.refresh()
        kept = Q.saved_layout(self.settings)                               # gardée : celle du BAT et des suivants
        self.assertEqual((kept.orientation, kept.tva), ('paysage', 10.0))
        self.assertEqual(kept.company, 'Mon entreprise\n1 rue de l’Essai')
        texts = dlg.page_now().texts
        for s in ('Mon entreprise', '1 rue de l’Essai', 'N° D-43', 'TVA (10 %)', '5,00 €', '55,00 €'):
            self.assertIn(s, texts)

    def test_columns_order_and_templates(self):
        Q, dlg = self.dialog()
        rows = {dlg.cols.item(i).data(0x0100): i for i in range(dlg.cols.count())}
        from PySide6.QtCore import Qt
        dlg.cols.item(rows['matiere']).setCheckState(Qt.CheckState.Checked)        # matière cochée…
        dlg.cols.setCurrentRow(rows['matiere'])
        for _ in range(rows['matiere']):
            dlg.move_column(-1)                                                    # … et mise en tête
        L = dlg.layout_values()
        self.assertEqual(L.columns[0], 'matiere')
        self.assertIn('Laiton', dlg.page_now().texts)
        dlg.tva.setValue(8.5)
        self.assertEqual(dlg.save_template('Atelier'), 'Atelier')
        self.assertIn('Atelier', Q.templates(self.settings))
        self.assertNotIn('numero', Q.templates(self.settings)['Atelier'])   # la mise en page, sans les données
        dlg.tva.setValue(20.0)
        dlg.cols.item(0).setCheckState(Qt.CheckState.Unchecked)
        self.assertTrue(dlg.load_template('Atelier'))                      # repris
        self.assertEqual(dlg.layout_values().tva, 8.5)
        self.assertEqual(dlg.layout_values().columns[0], 'matiere')
        asked = []
        self.assertFalse(dlg.delete_template('Atelier', ask=lambda q: asked.append(q) or False))   # refusé
        self.assertIn('Atelier', Q.templates(self.settings))
        self.assertIn('Atelier', asked[0])
        self.assertTrue(dlg.delete_template('Atelier', ask=lambda q: True))
        self.assertNotIn('Atelier', Q.templates(self.settings))

    def test_client_from_the_book(self):
        from vectordrive.io import clients as CL
        book = self.folder / 'carnet'
        with mock.patch.dict(os.environ, {'VECTORDRIVE_CLIENTS': str(book)}):
            CL.add(book, 'Société Essai', adresse='2 place du Test\n75000 Ville')
            Q, dlg = self.dialog(dict(DATA, client=''))
            self.assertEqual(dlg.client.findText('Société Essai') >= 0, True)
            dlg.client.setCurrentIndex(dlg.client.findText('Société Essai'))
            dlg._client_chosen()
            self.assertIn('2 place du Test', dlg.client_info.toPlainText())
            texts = dlg.page_now().texts
            self.assertIn('Société Essai', texts)
            self.assertIn('75000 Ville', texts)
            dlg.client.setEditText('Autre client')                         # absent du carnet : l'adresse vidée
            self.assertEqual(dlg.client_info.toPlainText(), '')
            dlg.client.setEditText('Société Essai')
            self.assertIn('75000 Ville', dlg.client_info.toPlainText())
            dlg.client_info.setPlainText('3 quai Nouveau')
            self.assertEqual(dlg.keep_client(), 'Société Essai')
            self.assertEqual(CL.find(book, 'Société Essai')['adresse'], '3 quai Nouveau')

    def test_number_date_reference_kept_in_the_drawing(self):
        d = two_squares()
        Q, dlg = self.dialog(DATA, doc=d)
        self.assertFalse(dlg.doc_changed)                                   # rien changé : rien gardé
        self.assertNotIn(Q.DOC_KEY, d.extra)
        dlg.number.setText('D-77')
        dlg.reference.setText('REF-9')
        dlg.refresh()
        self.assertTrue(dlg.doc_changed)
        self.assertEqual(Q.doc_fields(d)['numero'], 'D-77')
        self.assertEqual(Q.doc_fields(d), {'numero': 'D-77', 'date': '', 'reference': 'REF-9', 'client': ''})
        _Q, again = self.dialog(dict(DATA, numero=''), doc=d)
        self.assertEqual((again.number.text(), again.reference.text()), ('D-77', 'REF-9'))   # relus du dessin
        again.date.setText('02/12/2026')                                   # un seul champ changé : les autres restent
        self.assertEqual(Q.doc_fields(d), {'numero': 'D-77', 'date': '02/12/2026', 'reference': 'REF-9',
                                           'client': ''})

    def test_example_hints_and_only_typed_fields_kept(self):
        d = two_squares()
        Q, dlg = self.dialog(None, doc=d)
        self.assertTrue(dlg.example)
        self.assertEqual(dlg.number.text(), '')                            # l'exemple : textes d'aide, pas valeurs
        self.assertEqual(dlg.number.placeholderText(), '0001')
        self.assertEqual(dlg.client.currentText(), '')
        self.assertTrue(dlg.client.lineEdit().placeholderText())
        self.assertIn('N° 0001', dlg.page_now().texts)                     # l'aperçu les montre
        dlg.tva.setValue(5.5)
        dlg.refresh()
        self.assertNotIn(Q.DOC_KEY, d.extra)                               # ouvrir, régler la page : dessin intact
        self.assertFalse(dlg.doc_changed)
        dlg.reference.setText('REF-X')
        self.assertTrue(dlg.doc_changed)
        self.assertEqual(Q.doc_fields(d), {'numero': '', 'date': '', 'reference': 'REF-X', 'client': ''})
        plugin = {'lignes': DATA['lignes'], 'client': 'Client du plugin'}  # sans numéro
        REGISTRY.quotes[:] = [lambda doc, e, i: dict(plugin)]              # remis par Base.tearDown
        page = Q.bat_page(d, bat_info(quote_page=True, client='X', reference='R-BAT'))
        self.assertIn('X', page.texts)                                     # le client du cartouche…
        self.assertNotIn('Client du plugin', page.texts)
        self.assertIn('Référence : REF-X', page.texts)                     # … la référence tapée avant tout
        self.assertFalse([t for t in page.texts if '0001' in t or t.startswith('N°')])   # aucun numéro d'exemple

    def test_without_quote_an_example(self):
        Q, dlg = self.dialog(None)
        self.assertTrue(dlg.example)
        self.assertTrue(dlg.note.text())
        self.assertTrue(dlg.page_now().shown >= 1)

    def test_at_least_one_column(self):
        Q, dlg = self.dialog()
        from PySide6.QtCore import Qt
        for i in range(dlg.cols.count()):
            dlg.cols.item(i).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(len(dlg.layout_values().columns), 1)              # la dernière reste cochée…
        self.assertIn('au moins une colonne', dlg.note.text())             # … et c'est dit


class BatPage2(Base):

    def setUp(self):
        super().setUp()
        self.calls = []

        def source(doc, eng, inf):
            self.calls.append(len(eng))
            return {k: v for k, v in DATA.items() if k not in ('client', 'reference', 'date')}
        self.source = source

        self.old_ready = dict(getattr(REGISTRY, 'quote_ready', {}))

    def tearDown(self):
        super().tearDown()
        if hasattr(REGISTRY, 'quote_ready'):
            REGISTRY.quote_ready.clear()
            REGISTRY.quote_ready.update(self.old_ready)

    def add_source(self):
        if not hasattr(REGISTRY, 'quotes'):
            raise AssertionError(BEFORE)
        REGISTRY.quotes.append(self.source)

    def test_api(self):
        api = Api(REGISTRY, PluginInfo('essaidevis', name='Essai'))
        if not hasattr(api, 'add_quote'):
            self.fail(BEFORE)
        api.add_quote(self.source, ready=lambda: True)
        self.assertIn(self.source, REGISTRY.quotes)
        self.assertTrue(REGISTRY.quote_ready[self.source]())
        self.assertIn('quote_page', proof.LAYOUT_FIELDS)                   # retenue avec la mise en page du BAT
        self.assertFalse(proof.ProofInfo().quote_page)                     # d'office : décochée

    def test_bat_two_pages_with_the_quote(self):
        self.add_source()
        Q = qp()
        from vectordrive import portable
        s = portable.settings()
        Q.save_layout(Q.QuoteLayout(orientation='paysage', color_accent='#1f4e9c'), s)
        self.addCleanup(s.remove, Q.LAYOUT_KEY)
        REGISTRY.bat_pages.append(lambda d, e, i: ('Devis', ['ancienne page des prix']))
        p = self.folder / 'bat.pdf'
        got = proof.write(two_squares(), p, bat_info(quote_page=True, client='Client du BAT', reference='R9'))
        self.assertEqual(got, {'pages': 2, 'devis': True})
        pages = read(p)
        self.assertEqual(len(pages), 2)                                     # la page des prix remplacée
        w1, h1 = box(pages[0])
        w2, h2 = box(pages[1])
        self.assertLess(w1, h1)                                             # le BAT en portrait…
        self.assertGreater(w2, h2)                                          # … le devis à son format (paysage)
        self.assertIn(BLUE, contents(pages[1]))
        self.assertEqual(self.calls[-1], 2)                                 # les deux gravures données au plugin
        page = proof.quote_page_of(two_squares(), bat_info(quote_page=True, client='Client du BAT', reference='R9'))
        self.assertIn('Client du BAT', page.texts)                          # le client du cartouche
        self.assertIn('Référence : R9', page.texts)
        d = two_squares()
        Q.keep_doc_fields(d, {'numero': 'D-88', 'date': '01/12/2026', 'reference': 'REF-D', 'client': ''})
        page = proof.quote_page_of(d, bat_info(quote_page=True, client='Client du BAT', reference='R9'))
        for s in ('N° D-88', 'Date : 01/12/2026', 'Référence : REF-D', 'Client du BAT'):    # gardés dans le dessin
            self.assertIn(s, page.texts)

    def test_malformed_plugin_quote_never_blocks(self):
        Q = qp()
        self.add_source()
        REGISTRY.quotes[:] = [lambda d, e, i: {'lignes': 5}]               # lignes mal formées
        errors = []
        self.assertIsNone(Q.quote_for(two_squares(), bat_info(quote_page=True), errors=errors))
        self.assertTrue(errors and 'Devis illisible' in errors[0])
        p = self.folder / 'mal.pdf'
        self.assertEqual(proof.write(two_squares(), p, bat_info(quote_page=True)), {'pages': 1, 'devis': False})

    def test_unticked_or_no_quote_one_page(self):
        self.add_source()
        p = self.folder / 'bat1.pdf'
        self.assertEqual(proof.write(two_squares(), p, bat_info()), {'pages': 1, 'devis': False})
        self.assertEqual(self.calls, [])                                    # case décochée : le devis pas demandé
        REGISTRY.quotes[:] = [lambda d, e, i: None]                         # pas de devis réglé
        got = proof.write(two_squares(), p, bat_info(quote_page=True))
        self.assertEqual(got, {'pages': 1, 'devis': False})
        self.assertEqual(len(read(p)), 1)

        def broken(d, e, i):
            raise RuntimeError('devis en défaut')
        REGISTRY.quotes[:] = [broken]
        self.assertEqual(proof.write(two_squares(), p, bat_info(quote_page=True))['pages'], 1)

    def test_bat_dialog_box_and_message(self):
        try:
            from vectordrive.ui.batdialog import BatDialog
        except ImportError:
            raise AssertionError(BEFORE)
        if hasattr(REGISTRY, 'quotes'):
            REGISTRY.quotes[:] = []
        from vectordrive import portable
        s = portable.settings()                         # la fenêtre du devis garde sa mise en page : retirée après
        self.addCleanup(s.remove, 'devis_page/mise_en_page')
        dlg = BatDialog(None, two_squares(), bat_info(quote_page=True))
        self.addCleanup(dlg.deleteLater)
        if 'quote_page' not in dlg.checks:
            self.fail(BEFORE)
        self.assertEqual(dlg.checks['quote_page'].text(), 'Joindre le devis en page 2')
        self.assertTrue(dlg.checks['quote_page'].isChecked())
        self.assertFalse(dlg.check_quote())                                 # aucun devis : dit, sans bloquer
        self.assertIn('Aucun devis disponible', dlg.quote_note.text())
        self.assertTrue(dlg.result_info().quote_page)
        self.assertTrue(proof.preset_of(dlg.result_info())['quote_page'])
        ready = [False]
        REGISTRY.quotes.append(self.source)
        REGISTRY.quote_ready[self.source] = lambda: ready[0]               # la sonde du plugin
        self.assertFalse(dlg.check_quote())
        ready[0] = True
        self.assertTrue(dlg.check_quote())
        self.assertIn('page 2', dlg.quote_note.text())
        self.assertEqual(self.calls, [])                                    # la note : le devis jamais calculé
        lay = dlg.quote_layout(exec_dialog=False)                           # la mise en page, sur ce devis
        self.addCleanup(lay.deleteLater)
        self.assertFalse(lay.example)
        self.assertIn('Plaque gravée', lay.page_now().texts)
        again = dlg.quote_layout(exec_dialog=False)
        self.addCleanup(again.deleteLater)
        self.assertEqual(len(self.calls), 1)                                # calculé une seule fois
        dlg.checks['quote_page'].setChecked(False)
        self.assertTrue(dlg.quote_note.isHidden())
        self.assertFalse(dlg.result_info().quote_page)

    def test_quote_kept_marks_the_drawing_modified(self):
        try:
            from vectordrive.ui.batdialog import BatDialog
        except ImportError:
            raise AssertionError(BEFORE)
        self.add_source()
        from PySide6.QtWidgets import QWidget
        from vectordrive import portable
        s = portable.settings()
        self.addCleanup(s.remove, 'devis_page/mise_en_page')

        class Win(QWidget):
            modified, titled = False, 0

            def _title(self):
                self.titled += 1
        win = Win()
        self.addCleanup(win.deleteLater)
        d = two_squares()
        dlg = BatDialog(win, d, bat_info(quote_page=True))
        if not hasattr(dlg, 'quote_kept'):
            self.fail(BEFORE)
        lay = dlg.quote_layout(exec_dialog=False)
        self.addCleanup(lay.deleteLater)
        dlg.quote_kept(lay)                                                 # rien tapé : dessin intact
        self.assertEqual((win.modified, win.titled), (False, 0))
        lay.reference.setText('R-NEW')
        dlg.quote_kept(lay)
        self.assertEqual((win.modified, win.titled), (True, 1))            # modifié, titre de la fenêtre refait
        self.assertEqual(dlg.quote_data['reference'], 'R-NEW')             # le devis gardé suit

    def test_printed_bat_has_the_quote_page(self):
        self.add_source()
        from PySide6.QtPrintSupport import QPrinter
        from vectordrive.ui import printing
        printer = QPrinter()
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        p = self.folder / 'imprime.pdf'
        printer.setOutputFileName(str(p))
        Q = qp()
        from vectordrive import portable
        s = portable.settings()
        Q.save_layout(Q.QuoteLayout(page='A3'), s)                          # un devis A3 avec un BAT A4
        self.addCleanup(s.remove, Q.LAYOUT_KEY)
        printing.print_proof(two_squares(), bat_info(quote_page=True), printer)
        pages = read(p)
        self.assertEqual(len(pages), 2)
        self.assertAlmostEqual(box(pages[0])[1], 297 / proof.PT_MM, delta=2)
        self.assertAlmostEqual(box(pages[1])[1], 420 / proof.PT_MM, delta=2)   # la page 2 au format A3
        quote = proof.quote_page_of(two_squares(), bat_info(quote_page=True))  # calculé une fois par l'appelant…
        n = len(self.calls)
        for name, given, count in (('donne.pdf', quote, 2), ('sans.pdf', None, 1)):
            printer = QPrinter()
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(self.folder / name))
            printing.print_proof(two_squares(), bat_info(quote_page=True), printer, quote=given)
            self.assertEqual(len(read(self.folder / name)), count)
        self.assertEqual(len(self.calls), n)                                # … jamais recalculé à l'impression


class WindowMessage(unittest.TestCase):

    def test_bat_written_without_quote_is_said(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.close)
        old_dir = w.settings.value('dossier/bat')                          # write_proof retient le dossier du BAT
        self.addCleanup(lambda: w.settings.remove('dossier/bat') if old_dir is None
                        else w.settings.setValue('dossier/bat', old_dir))
        if not w.docs:
            w.new_document()
        old = list(getattr(REGISTRY, 'quotes', []))
        if hasattr(REGISTRY, 'quotes'):
            REGISTRY.quotes[:] = []
            self.addCleanup(lambda: REGISTRY.quotes.__setitem__(slice(None), old))
        w.canvas.doc.add(Shape(path=geom.Path([geom.rect(0, 0, 10, 10)]), tool=1))
        p = pathlib.Path(tempfile.mkdtemp()) / 'bat.pdf'
        self.assertEqual(w.write_proof(str(p), bat_info(quote_page=True)), str(p))
        self.assertIn('sans la page du devis', w.statusBar().currentMessage())
        w.modified = False
        for t in w.docs:
            t.modified = False


if __name__ == '__main__':
    unittest.main()
