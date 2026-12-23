"""Round dbat3 (réponses du 23/12) : un devis trop long continue sur des pages de suite ; bouton « Devis… » dans le BAT."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import tests  # noqa: E402,F401
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

app = QApplication.instance() or QApplication([])

from pypdf import PdfReader  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402
from vectordrive.io import proof, quote_page as QP  # noqa: E402
from vectordrive.plugins import REGISTRY, Api, PluginInfo  # noqa: E402

DELAYS = [{'cle': k, 'total': 100.0} for k in QP.DELAY_KEYS]


def devis(n, **kw):
    return dict({'client': 'Client Essai', 'numero': 'D-7', 'date': '23/12/2026', 'notes': 'Bon pour accord :',
                 'lignes': [{'designation': f'Gravure {i + 1}', 'quantite': 1, 'prix_unitaire': 10.0} for i in range(n)]},
                **kw)


def pages(pg):
    return [pg, *pg.suite]


def rows(pg):
    return [s for s in pg.texts if s.startswith('Gravure ')]


class LongQuote(unittest.TestCase):
    L = QP.QuoteLayout(company='Atelier Essai', footer='Pied de page', conditions='Conditions.')

    def test_toutes_les_lignes_une_fois(self):
        for n in (18, 25, 40, 41, 60, 137):
            for data in (devis(n), devis(n, delais=DELAYS)):
                got = pages(QP.build(data, self.L))
                self.assertEqual([s for p in got for s in rows(p)], [f'Gravure {i + 1}' for i in range(n)], n)
                self.assertEqual(sum(p.hidden for p in got), 0)
                self.assertEqual(got[0].rappels, [])

    def test_en_tete_repris_fin_a_la_fin(self):
        got = pages(QP.build(devis(60, delais=DELAYS), self.L))
        self.assertGreater(len(got), 1)
        for i, p in enumerate(got, 1):
            for s in ('Atelier Essai', 'N° D-7', 'Client Essai', 'Désignation', 'Pied de page', f'Page {i} / {len(got)}'):
                self.assertIn(s, p.texts)
            for s in ('Total TTC', 'Bon pour accord :', 'Conditions.', 'Délai : cochez votre choix'):
                self.assertEqual(s in p.texts, i == len(got), (i, s))
            self.assertEqual(len(p.fields), len(DELAYS) if i == len(got) else 0)
        self.assertIn('600,00 €', got[-1].texts)

    def test_rien_sous_la_marge(self):
        for n in range(15, 60, 4):
            for p in pages(QP.build(devis(n, delais=DELAYS), self.L)):
                low = min(b[1] for b in (x.path.bbox() for x in p.prims) if b)
                self.assertGreater(low, self.L.margin_bottom - 1.5, n)

    def test_longues_conditions_sur_leur_page(self):
        L = QP.QuoteLayout(conditions='\n'.join(f'Condition {k}' for k in range(75)))
        first = QP.build(devis(3), L)
        got = pages(first)
        self.assertEqual([len(rows(p)) for p in got], [3, 0])
        self.assertEqual((first.cut, first.rappels), (False, []))
        self.assertIn('Condition 74', got[-1].texts)
        self.assertNotIn('Désignation', got[-1].texts)                      # pas de tableau vide

    def test_devis_court_une_page_sans_numero(self):
        pg = QP.build(devis(5, delais=DELAYS), self.L)
        self.assertEqual(pg.suite, [])
        self.assertFalse([s for s in pg.texts if s.startswith('Page ')])

    def test_page_minuscule_sans_fin(self):
        pg = QP.build(devis(50), QP.QuoteLayout(page='A5', orientation='paysage', size_text=12.0, size_title=30.0))
        self.assertTrue(pg.suite or pg.rappels)

    def test_pdf_du_devis(self):
        p = pathlib.Path(tempfile.mkdtemp()) / 'devis.pdf'
        got = pages(QP.write(p, devis(60, delais=DELAYS), self.L))
        read = PdfReader(str(p), strict=True)
        self.assertEqual(len(read.pages), len(got))
        self.assertEqual([len(x.get('/Annots') or []) for x in read.pages], [0] * (len(got) - 1) + [len(DELAYS)])

    def test_bat_ecrit_et_imprime(self):
        doc = Document(layers=[Layer(items=[Shape(path=geom.Path([geom.rect(0, 0, 40, 20)]))])])
        page = QP.build(devis(60, delais=DELAYS), self.L)
        n = 1 + len(pages(page))
        folder = pathlib.Path(tempfile.mkdtemp())
        info = proof.ProofInfo(quote_page=True)
        with mock.patch.object(proof, 'quote_page_of', lambda *_a: page):
            got = proof.write(doc, folder / 'bat.pdf', info)
        read = PdfReader(str(folder / 'bat.pdf'), strict=True)
        self.assertEqual((got['pages'], len(read.pages)), (n, n))
        self.assertEqual(len(read.pages[-1]['/Annots']), len(DELAYS))
        from PySide6.QtPrintSupport import QPrinter
        from vectordrive.ui.printing import print_proof
        pr = QPrinter()
        pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        pr.setOutputFileName(str(folder / 'imprime.pdf'))
        print_proof(doc, info, pr, quote=page)
        self.assertEqual(len(PdfReader(str(folder / 'imprime.pdf')).pages), n)

    def test_apercu_page_par_page(self):
        from vectordrive.ui.quote_page_dialog import open_quote_page
        dlg = open_quote_page(None, devis(60), exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        dlg.refresh()
        n = len(pages(dlg.page_now()))
        self.assertFalse(dlg.turn.isHidden())
        self.assertEqual(dlg.page_label.text(), f'Page 1 / {n}')
        self.assertFalse(dlg.page_prev.isEnabled())
        first = dlg.preview.pixmap().toImage()
        dlg.page_next.click()
        self.assertEqual(dlg.page_label.text(), f'Page 2 / {n}')
        self.assertNotEqual(dlg.preview.pixmap().toImage(), first)
        short = open_quote_page(None, devis(2), exec_dialog=False)
        self.addCleanup(short.deleteLater)
        short.refresh()
        self.assertTrue(short.turn.isHidden())


class QuoteButton(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.price, self.seen = [10.0], []
        kept = {k: v.copy() for k, v in vars(REGISTRY).items() if k in ('quotes', 'quote_ready', 'quote_windows',
                                                                       'quote_pages', 'bat_prices')}

        def back():
            for k, v in kept.items():
                setattr(REGISTRY, k, v)
        self.addCleanup(back)
        for k, v in kept.items():
            setattr(REGISTRY, k, type(v)())

        def window(win, bat, engravings, exec_dialog):
            self.seen.append((win, bat, engravings, win.bat_tab_locked()))
            self.price[0] = 25.0
            win.canvas.doc.extra['essai_devis'] = 25.0
            return QDialog(bat)
        Api(REGISTRY, PluginInfo(module='essai', name='Essai')).add_quote(
            lambda *_a: devis(1), ready=lambda: True, window=window)
        REGISTRY.bat_prices.append(lambda _o: f'{self.price[0]:.0f} EUR')
        self.w = w = MainWindow()
        self.addCleanup(self.shut)
        self.item = Shape(path=geom.Path([geom.rect(0, 0, 40, 20)]))
        w.canvas.doc.add(self.item)
        w.modified = False
        w.export_proof()
        self.bat = w.docs[w.doc_index].bat

    def shut(self):
        w = self.w
        for t in w.docs:
            w._bat_drop(t)
            t.modified = False
        w.modified = False
        w.close()

    def test_devis_par_dessus_le_bat(self):
        bat, w = self.bat, self.w
        self.assertFalse(bat.quote_open_btn.isHidden())
        bat.checks['prices'].setChecked(True)
        bat.refresh()
        before = bat.preview.pixmap().toImage()
        bat._quote_done, bat.quote_data = True, {'vieux': 1}
        bat.quote_open_btn.click()
        self.assertEqual(len(self.seen), 1)
        win, over, eng, locked = self.seen[0]
        self.assertIs(win, w)
        self.assertIs(over, bat)
        self.assertEqual([it.id for it in eng], [self.item.id])
        self.assertTrue(locked)
        self.assertTrue(w.bat_tab_locked())                                 # le dessin toujours protégé
        self.assertTrue(w.modified)                                         # … ce qu'il garde du devis, à enregistrer
        self.assertFalse(bat._quote_done)                                   # la page du devis sera refaite
        self.assertTrue(bat._timer.isActive())
        bat.refresh()
        self.assertNotEqual(bat.preview.pixmap().toImage(), before)         # le nouveau prix

    def test_sans_fenetre_de_plugin_pas_de_bouton(self):
        from vectordrive.ui.batdialog import BatDialog
        REGISTRY.quote_windows.clear()
        dlg = BatDialog(self.w, self.w.canvas.doc, proof.ProofInfo(), [])
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.quote_open_btn.isHidden())
        self.assertIsNone(dlg.open_quote())


if __name__ == '__main__':
    unittest.main()
