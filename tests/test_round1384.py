"""Round roffre (demande du 16/12 : « Devis_offre (cochable pour etre la page 2 du bat) ») : un plugin de devis donne sa
propre page 2 du BAT (`Api.add_quote_page`), à la place de la page du devis. Données inventées."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import os
import pathlib
import shutil
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from pypdf import PdfReader  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import proof, quote_page as Q  # noqa: E402
from vectordrive.plugins import REGISTRY, Api, PluginInfo  # noqa: E402

app = QApplication.instance() or QApplication([])
DATA = {'numero': 'D-42', 'client': 'Client du plugin',
        'lignes': [{'designation': 'Plaque gravée', 'quantite': 2, 'prix_unitaire': 10.0}]}


def drawing():
    d = Document()
    d.plate = None
    d.add(Shape(path=geom.Path([geom.rect(0, 0, 20, 20)])))
    d.add(Shape(path=geom.Path([geom.rect(40, 0, 20, 20)])))
    return d


def landscape_page():
    """Une page de plugin : A4 paysage, un carré, une case à cocher."""
    fields = [{'nom': 'ma_case', 'libelle': 'Ma case', 'rect': (30.0, 30.0, 45.0, 45.0)}]
    return types.SimpleNamespace(prims=[proof.Prim(geom.Path([geom.rect(20, 20, 50, 50)]), (1.0, 0.0, 0.0), 0, True)],
                                 width=297.0, height=210.0, fields=fields, pdf_fields=lambda: fields)


class Registered(unittest.TestCase):
    """Les modules déclarés, remis à la fin."""

    def setUp(self):
        self.assertTrue(hasattr(Api, 'add_quote_page'), 'avant : un plugin ne pouvait pas donner sa page 2 du BAT')
        old = [(x, list(x)) for x in (REGISTRY.quotes, REGISTRY.quote_pages, REGISTRY.bat_pages)]
        known = dict(REGISTRY.quote_page_choices)

        def restore():
            for x, was in old:
                x[:] = was
            REGISTRY.quote_page_choices.clear()
            REGISTRY.quote_page_choices.update(known)
        self.addCleanup(restore)
        for x, _was in old:
            x.clear()
        REGISTRY.quote_page_choices.clear()
        self.api = Api(REGISTRY, PluginInfo('essai'))
        self.api.add_quote(lambda doc, eng, info: dict(DATA))
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.calls = []


class Page2(Registered):

    def write(self, fn, **kw):
        if fn is not None:
            self.api.add_quote_page(fn)
        info = proof.ProofInfo(client='Client du cartouche', **dict({'quote_page': True}, **kw))
        got = proof.write(drawing(), self.dir / 'bat.pdf', info)
        return got, PdfReader(str(self.dir / 'bat.pdf'), strict=True)

    def test_page_of_the_plugin_at_its_size_with_its_form(self):
        def mine(doc, eng, info, data):
            self.calls.append((len(eng), info.client, data['numero'], data['client']))
            return landscape_page()
        got, pdf = self.write(mine)
        self.assertEqual(self.calls, [(2, 'Client du cartouche', 'D-42', 'Client du cartouche')])   # devis complété
        self.assertEqual(pdf.get_fields()['ma_case'].get('/V'), '/Off')
        self.assertEqual((got['pages'], got['devis'], got.get('erreur')), (2, True, None))
        box = pdf.pages[1].mediabox
        self.assertAlmostEqual(float(box.width), 297 / proof.PT_MM, places=1)
        self.assertIn('ma_case', pdf.get_fields())

    def test_none_gives_the_page_of_the_quote(self):
        got, pdf = self.write(lambda *_a: self.calls.append(1))            # rend None
        self.assertEqual((self.calls, got['pages']), ([1], 2))
        self.assertAlmostEqual(float(pdf.pages[1].mediabox.width), 210 / proof.PT_MM, places=1)
        page = Q.bat_page(drawing(), proof.ProofInfo(quote_page=True))
        self.assertIsInstance(page, Q.QuotePage)

    def test_not_asked_when_unticked_or_without_quote(self):
        def mine(*_a):
            self.calls.append(1)
            return landscape_page()
        got, _pdf = self.write(mine, quote_page=False)
        self.assertEqual((self.calls, got['pages']), ([], 1))
        REGISTRY.quotes[:] = []
        got, _pdf = self.write(None)
        self.assertEqual((self.calls, got['pages']), ([], 1))

    def test_failing_page_is_said_never_replaced(self):
        def broken(*_a):
            raise ValueError('réglage absent')
        got, _pdf = self.write(broken)
        self.assertEqual((got['pages'], got['devis']), (1, False))
        self.assertIn('réglage absent', got['erreur'])
        from vectordrive.io.blackbox import BlackBoxError

        def refused(*_a):
            raise BlackBoxError('boîte introuvable')
        REGISTRY.quote_pages[:] = []
        got, _pdf = self.write(refused)
        self.assertEqual(got['erreur'], 'boîte introuvable')

    def test_refused_page_said_as_it_is_and_no_other_price(self):
        self.api.add_bat_page(lambda doc, eng, info: ('Prix', ['Gravure 1 : 12 €']))

        def refused(*_a):
            raise Q.PageRefused('Recalculer les parcours.')
        got, _pdf = self.write(refused, prices=True, price_page=True)
        self.assertEqual((got['pages'], got['devis'], got['erreur']), (1, False, 'Recalculer les parcours.'))
        from PySide6.QtPrintSupport import QPrinter
        from vectordrive.ui import printing
        info = proof.ProofInfo(quote_page=True, prices=True, price_page=True)
        for name, pages, kw in (('a', 1, {}), ('b', 1, {'quote': None, 'refused': True}), ('c', 2, {'quote': None})):
            pr = QPrinter()
            pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            pr.setOutputFileName(str(self.dir / f'{name}.pdf'))
            printing.print_proof(drawing(), info, pr, **kw)
            self.assertEqual(len(PdfReader(str(self.dir / f'{name}.pdf')).pages), pages, name)

    def test_box_ticked_by_itself_and_still_free(self):
        page = landscape_page()
        page.fields = [dict(page.fields[0], coche=True), {'nom': 'libre', 'libelle': 'Libre', 'rect': (60, 30, 75, 45)}]
        page.pdf_fields = lambda: page.fields
        got, pdf = self.write(lambda *_a: page)
        fields = pdf.get_fields()
        self.assertEqual((fields['ma_case'].get('/V'), fields['libre'].get('/V')), ('/Oui', '/Off'))
        widget = [a.get_object() for a in pdf.pages[1]['/Annots'] if a.get_object()['/T'] == 'ma_case'][0]
        self.assertEqual((widget['/AS'], sorted(widget['/AP']['/N'])), ('/Oui', ['/Off', '/Oui']))   # décochable
        tick = proof.checked_prims(page.fields)                            # sur papier : la coche dessinée
        self.assertEqual(len(tick), 1)
        box = tick[0].path.bbox()
        self.assertTrue(30 < box[0] < box[2] < 45 and 30 < box[1] < box[3] < 45, box)

    def test_what_the_page_signals(self):
        page = landscape_page()
        page.rappels = ['Numéro vide.']
        got, _pdf = self.write(lambda *_a: page)
        self.assertEqual(got['rappels'], ['Numéro vide.'])

    def test_prepared_around_the_writing(self):
        seen = []
        self.api.add_quote_page(lambda *_a: None, prepare=lambda win: seen.append(win) or (lambda: seen.append('fini')))
        self.api.add_quote_page(lambda *_a: 1, prepare=lambda win: 1 / 0)                 # en défaut : sans effet
        with self.assertRaises(KeyError):
            with Q.prepared('fenêtre'):
                self.assertEqual(seen, ['fenêtre'])
                raise KeyError
        self.assertEqual(seen, ['fenêtre', 'fini'])


class Win(QWidget):
    """Ce que la fenêtre du BAT demande à la fenêtre principale."""

    def __init__(self, ini):
        super().__init__()
        self.settings = QSettings(ini, QSettings.Format.IniFormat)


class Choice(Registered):
    """« Page 2 : aucune / devis détaillé / … » dans la fenêtre du BAT."""

    def setUp(self):
        super().setUp()
        self.win = Win(str(self.dir / 'r.ini'))
        self.addCleanup(self.win.deleteLater)
        self.on, self.opened, self.said = [False], [], {}

    def offer(self, **kw):
        def layout(win, dlg, eng, exec_dialog):
            self.opened.append((win, dlg, len(eng), exec_dialog))
        self.api.add_quote_page(lambda *_a: landscape_page() if self.on[0] else None, **dict({
            'name': 'Offres', 'chosen': lambda: self.on[0], 'choose': lambda on: self.on.__setitem__(0, on),
            'layout': layout, 'note': lambda win, doc, eng: dict(self.said, vues=self.seen.append(len(eng)))}, **kw))

    seen: list = []

    def dialog(self, items=None, **kw):
        from vectordrive.ui.batdialog import BatDialog
        doc = drawing()
        d = BatDialog(self.win, doc, proof.ProofInfo(**kw), items=list(doc.iter_items())[:items] if items else None)
        self.addCleanup(d.deleteLater)
        return d

    def test_without_plugin_the_tick_box_stays(self):
        self.api.add_quote_page(lambda *_a: None)                          # sans nom : rien à choisir
        d = self.dialog(quote_page=True)
        self.assertIsNone(d.page2.combo)
        self.assertFalse(d.checks['quote_page'].isHidden())
        self.assertEqual(d.quote_btn.text(), 'Mise en page du devis…')
        with mock.patch('vectordrive.ui.quote_page_dialog.open_quote_page', return_value='fenêtre') as window:
            self.assertEqual(d.quote_layout(exec_dialog=False), 'fenêtre')
        window.assert_called_once()

    def test_none_quote_or_plugin(self):
        self.offer()
        d = self.dialog(quote_page=False)
        box = d.page2.combo
        self.assertEqual([box.itemText(i) for i in range(box.count())], ['Aucune', 'Devis détaillé', 'Offres'])
        self.assertEqual(box.currentText(), 'Aucune')

        def pick(text):
            box.setCurrentText(text)
            box.activated.emit(box.currentIndex())
            kept = self.win.settings.value('bat/quote_page') in (True, 'true')
            return d.result_info().quote_page, kept, self.on[0], box.currentText()
        self.assertEqual(pick('Offres'), (True, True, True, 'Offres'))
        self.assertIn('« Offres » sera la page 2 du PDF si elle peut encore être établie', d.quote_note.text())
        self.assertEqual(d.quote_btn.text(), 'Mise en page : Offres…')
        self.assertEqual(pick('Devis détaillé'), (True, True, False, 'Devis détaillé'))
        self.assertEqual(d.quote_btn.text(), 'Mise en page du devis…')
        self.assertEqual(pick('Aucune'), (False, False, False, 'Aucune'))
        self.on[0] = True                                                  # choisie ailleurs (fenêtre du plugin)
        self.win.settings.setValue('bat/quote_page', True)
        d.page2.reload()
        self.assertEqual((box.currentText(), d.result_info().quote_page), ('Offres', True))

    def test_button_opens_the_page_to_print(self):
        self.offer()
        self.on[0] = True
        d = self.dialog(quote_page=True)
        with mock.patch('vectordrive.ui.quote_page_dialog.open_quote_page', return_value='fenêtre') as window:
            d.quote_btn.click()
            self.assertEqual(self.opened, [(self.win, d, 2, True)])
            window.assert_not_called()
            self.on[0] = False
            d.page2.sync()
            self.assertEqual(d.quote_layout(exec_dialog=False), 'fenêtre')
        self.assertEqual(len(self.opened), 1)

    def test_what_is_missing_said_before_writing(self):
        self.seen = []
        self.offer()
        self.on[0] = True
        d = self.dialog(items=1, quote_page=True)
        self.said = {'rappels': ['Numéro vide.']}
        d.check_quote()
        self.assertTrue(d.quote_note.text().endswith('• Numéro vide.'))
        self.assertEqual(d.quote_note.styleSheet(), '')
        self.said = {'refus': 'Recalculer les parcours.'}
        d.check_quote()
        self.assertIn('Le BAT sera écrit sans cette page : Recalculer les parcours.', d.quote_note.text())
        self.assertIn('#c92a2a', d.quote_note.styleSheet())
        self.assertEqual(self.seen[-1], 1)                                 # la sélection…
        d.content.setCurrentIndex(d.content.findData('tout'))
        self.assertEqual(self.seen[-1], 2)                                 # … ou tout : redemandé

    def test_failing_plugin_never_stops_the_window(self):
        def broken(*_a):
            raise ValueError('cassé')
        self.offer(chosen=broken, choose=broken)
        d = self.dialog(quote_page=True)
        self.assertEqual(d.page2.combo.currentText(), 'Devis détaillé')
        d.page2.picked()
        REGISTRY.quote_pages.clear()
        self.offer(note=broken)
        self.on[0] = True
        d = self.dialog(quote_page=True)
        d.check_quote()
        self.assertIn('cassé', d.quote_note.text())


class Templates(unittest.TestCase):
    """Un modèle de dessin ne porte pas le devis du dessin dont il vient."""

    def test_saved_without_the_quote(self):
        from vectordrive.io import doc_templates as DT, registry
        doc = drawing()
        doc.extra.update({'devis': {'numero': 'D-42'}, 'devis_module': {'prix': [1.0]}, 'autre': {'a': 1}})
        path = DT.save(doc, 'Essai sans devis')
        self.addCleanup(lambda: pathlib.Path(path).unlink(missing_ok=True))
        self.assertEqual(doc.extra['devis'], {'numero': 'D-42'})           # le dessin lui-même garde le sien
        got = registry.open_document(str(path)).extra
        self.assertEqual((got.get('autre'), [k for k in got if k.startswith('devis')]), ({'a': 1}, []))
        old = DT.without_quote(types.SimpleNamespace(extra=dict(doc.extra)))                 # un modèle d'avant
        self.assertEqual(old.extra, {'autre': {'a': 1}})


if __name__ == '__main__':
    unittest.main()
