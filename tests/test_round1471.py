"""Round dcent (24/12 : « invest debug improve ») — devis : montants au centime comme en comptabilité (comparés à un calcul
à part en Decimal), nombres écrits avec leur unité, nombres illisibles dits à l'écran."""
import os
import pathlib
import random
import tempfile
import unittest
from decimal import ROUND_HALF_UP, Decimal as D
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dcent.ini'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import proof, quote_page as QP  # noqa: E402
from vectordrive.plugins import REGISTRY  # noqa: E402


def c(x: D) -> D:
    return x.quantize(D('0.01'), ROUND_HALF_UP)


def written(x: D) -> str:
    """« 1 234,50 », sans passer par le code essayé."""
    s = f'{abs(c(x))}'
    whole, dec = s.split('.')
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return ('-' if c(x) < 0 else '') + ' '.join(groups) + ',' + dec


def draw(rnd) -> tuple:
    """Un devis tiré au sort et ses montants justes : (devis, réglages, {nom : Decimal})."""
    lines, brut = [], D(0)
    for i in range(rnd.randint(1, 6)):
        q, pu = rnd.randint(1, 60), D(rnd.randint(-20000 if rnd.random() < .15 else 1, 200000)) / 1000
        r = D(rnd.choice((0, 0, 5, 10, 12.5, 33)))
        brut += c(q * pu * (1 - r / 100))
        lines.append({'designation': f'L{i}', 'quantite': q, 'prix_unitaire': float(pu), 'remise': float(r)})
    disc, vat = D(rnd.choice(('0', '2.5', '5', '7'))), D(rnd.choice(('20', '10', '5.5')))
    port, total = D(rnd.randint(0, 3000)) / 100, D(rnd.randint(1, 900000)) / 1000
    rebate = c(brut * disc / 100)
    ht = brut - rebate
    t = {'brut': brut, 'remise': rebate, 'ht': ht, 'tva': c((ht + port) * vat / 100)}
    t['ttc'] = ht + port + t['tva']
    late = c(total) - c(c(total) * disc / 100) + port                       # un délai qui a son prix
    more = c(ht * D('1.15')) + port                                         # un délai majoré de 15 %
    delays = [(late, late + c(late * vat / 100)), (more, more + c(more * vat / 100))]
    data = {'lignes': lines, 'port': {'montant': float(port), 'libelle': 'Port'},
            'delais': [{'cle': 'a', 'libelle': 'A', 'total': float(total)}, {'cle': 'b', 'libelle': 'B', 'majoration': 15}]}
    return data, QP.QuoteLayout(discount=float(disc), tva=float(vat), show_delays=True), t, delays


class Cents(unittest.TestCase):
    def test_half_goes_up(self):
        for v, want in ((498.705, 498.71), (27.275, 27.28), (3.195, 3.2), (0.125, 0.13), (-0.125, -0.13), (1.005, 1.01),
                        (0.1 + 0.2, 0.3), (1234567.895, 1234567.9), (10000000.005, 10000000.01), (2.675 * 3, 8.03)):
            self.assertEqual(QP.cents(v), want, v)
        self.assertEqual((QP.cents(2.5, 0), QP.cents(0.12345, 4)), (3.0, 0.1235))

    def test_never_minus_zero(self):
        L = QP.QuoteLayout(currency='€')
        for v in (-0.0, -0.001, -0.0049):
            self.assertEqual(str(QP.cents(v)), '0.0')
            self.assertFalse(QP.money(v, L).startswith('-'))
        self.assertTrue(QP.money(-0.005, L).startswith('-'))

    def test_draws_equal_a_decimal_calculation(self):
        from vectordrive.ui.quote_page_dialog import open_quote_page
        rnd = random.Random(2412)
        for n in range(3000):
            data, L, want, delays = draw(rnd)
            t = QP.totals(data, L)
            self.assertEqual({k: D(repr(t[k])) for k in want}, want, data)
            self.assertEqual([(D(repr(r['ht'])), D(repr(r['ttc']))) for r in QP.delay_rows(data, L)], delays, data)
            if n % 100:
                continue
            page = QP.write(pathlib.Path(tempfile.mkdtemp()) / 'd.pdf', data, L)       # le PDF, puis la fenêtre
            dlg = open_quote_page(None, data, exec_dialog=False, params={'discount': L.discount, 'tva': L.tva})
            shown = dlg.page_now()
            dlg.deleteLater()
            for pg in (page, shown):
                texts = '\n'.join(str(x) for x in pg.texts).replace('\u00a0', ' ').replace('\u202f', ' ').replace('.', ',')
                for v in [want['ht'], want['tva'], want['ttc'], *(x for pair in delays for x in pair)]:
                    self.assertIn(written(v), texts)


class Numbers(unittest.TestCase):
    def test_read(self):
        for text, want in (('25,00 €', 25.0), ('25 € HT', 25.0), ('12,50 euros', 12.5), ('1.234,50', 1234.5),
                           ('1,234.50 €', 1234.5), ('1 234,50', 1234.5), ('1\u202f234,50\u00a0€', 1234.5),
                           ('1.234.567', 1234567.0), ('1.234.567,8', 1234567.8), ('-3,5', -3.5), ('0.047', 0.047),
                           ('1.234', 1.234), (7, 7.0), (1e-05, 1e-05)):
            self.assertEqual(QP.line_total({'total': text}), want, text)
        for text in ('2 pcs', '2 pièces', '2 pc', '2 u.', '2 ex', '2'):
            self.assertEqual(QP.line_total({'quantite': text, 'prix_unitaire': '25,00 €', 'remise': '10 %'}), 45.0, text)

    def test_never_read_wrong(self):
        for text in ('25 € TTC', '2 k€', '25 $', '12.34.5', '1.23,4', '10-12', 'sur devis', '50 %', '3 pcs', 'nan', '€'):
            self.assertEqual(len(QP.unreadable({'lignes': [{'designation': 'x', 'total': text}]})), 1, text)

    def test_empty_keeps_its_meaning(self):
        for line in ({}, {'total': ''}, {'total': None, 'quantite': ' '}, {'quantite': '', 'remise': ''}):
            data = {'lignes': [dict({'designation': 'x', 'prix_unitaire': 4}, **line)]}
            self.assertEqual((QP.line_total(data['lignes'][0]), QP.unreadable(data)), (4.0, []))
        self.assertEqual(QP.unreadable({'lignes': [{'designation': 'x', 'total': 0}]}), [])        # une ligne à 0 : permise
        self.assertEqual(QP.unreadable({'lignes': [{'total': 5, 'prix_unitaire': 'selon plan'}]}), [])   # sans effet

    BAD = {'lignes': [{'designation': 'a', 'quantite': 1, 'total': 10},
                      {'designation': 'b', 'quantite': 'deux', 'prix_unitaire': 'sur devis'},
                      {'designation': 'c', 'total': 5, 'option': {'cle': 'o', 'libelle': 'Vernis', 'total': '?'}}],
           'port': {'montant': '12 à 15 €', 'libelle': 'Port'}}

    def test_said_on_the_page_and_in_the_window(self):
        from vectordrive.ui.quote_page_dialog import open_quote_page
        dlg = open_quote_page(None, self.BAD, exec_dialog=False)
        dlg.refresh()
        said = dlg.missing.text()
        self.assertFalse(dlg.missing.isHidden())
        for word in ('deux', 'sur devis', 'Vernis', '12 à 15 €'):
            self.assertIn(word, said)
        dlg.deleteLater()
        many = {'lignes': [{'designation': 'x', 'total': 'non'} for _ in range(60)]}
        self.assertEqual(len([x for x in QP.build(many).rappels if 'illisible' in x or 'unreadable' in x.lower()]), 5)

    def test_said_by_the_proof(self):
        doc = Document()
        doc.active_layer.items.append(Shape(path=G.Path([G.rect(0, 0, 40, 20)])))
        with mock.patch.object(REGISTRY, 'quotes', [lambda d, e, i: self.BAD]):
            page = QP.bat_page(doc, proof.ProofInfo(quote_page=True))
        self.assertEqual(len(page.rappels), 4)
        self.assertIn('12 à 15 €', ' '.join(page.rappels))


if __name__ == '__main__':
    unittest.main()
