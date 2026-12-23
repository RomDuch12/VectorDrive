"""Page du devis (demande du 22/12) : délais en « jours ouvrés* » avec renvoi au pied de page, jamais en semaines ;
ligne « Frais de port » avec le logo du transporteur. Données inventées, dossiers temporaires."""
import pathlib
import shutil
import tempfile
import unittest

import tests  # noqa: F401  (réglages isolés)

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.io import quote_page as Q  # noqa: E402

app = QApplication.instance() or QApplication([])
LINE = {'designation': 'Plaque', 'quantite': 2, 'prix_unitaire': 50.0}


def quote(**kw):
    return dict({'titre': 'Devis', 'numero': '1', 'date': '22/12/2026', 'client': 'Client Exemple',
                 'lignes': [LINE]}, **kw)


ALL = [{'cle': k} for k in Q.DELAY_KEYS]


class Delays(unittest.TestCase):
    def test_working_days_and_their_note(self):
        self.assertFalse([v for v in Q.DELAY_DURATIONS.values() if 'semaine' in v])
        page = Q.build(quote(delais=ALL))
        self.assertIn('Éco (5 à 10 jours ouvrés*)', page.texts)
        self.assertEqual(page.texts.count('* Délai en jours ouvrés.'), 1)
        own = [{'cle': k, 'duree': '3 jours'} for k in Q.DELAY_KEYS]           # durées réglées : telles quelles
        page = Q.build(quote(delais=own))
        self.assertIn('Éco (3 jours)', page.texts)
        self.assertNotIn('* Délai en jours ouvrés.', page.texts)
        self.assertNotIn('* Délai en jours ouvrés.', Q.build(quote()).texts)   # sans délai : pas de renvoi
        L = Q.QuoteLayout(footer='* Jours ouvrés, hors congés.')               # le pied de page l'explique déjà
        self.assertNotIn('* Délai en jours ouvrés.', Q.build(quote(delais=ALL), L).texts)


class Port(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_nothing_changes_without_it(self):
        want = {'brut': 100.0, 'remise': 0.0, 'ht': 100.0, 'tva': 20.0, 'ttc': 120.0}
        for port in (None, {}, {'montant': 0}, {'montant': 'x'}, {'montant': -5}, 'texte'):
            d = quote(port=port)
            self.assertEqual(Q.totals(d, Q.QuoteLayout()), want)
            self.assertNotIn('port', Q.normalized(d))
            self.assertEqual(Q.build(d).texts, Q.build(quote()).texts)

    def test_after_the_discount_and_in_the_vat(self):
        L = Q.QuoteLayout(discount=10.0)
        d = quote(port={'montant': 12.5},
                  delais=[{'cle': 'standard', 'total': 100.0}, {'cle': 'eco', 'majoration': -10}])
        self.assertEqual(Q.totals(d, L), {'brut': 100.0, 'remise': 10.0, 'ht': 90.0, 'port': 12.5, 'tva': 20.5,
                                          'ttc': 123.0})
        self.assertEqual([(r['ht'], r['ttc']) for r in Q.delay_rows(d, L)], [(102.5, 123.0), (93.5, 112.2)])
        page = Q.build(d, L)
        at = [page.texts.index(t) for t in ('Total HT après remise', 'Frais de port', '12,50 €',
                                            'Total HT, port compris', '102,50 €', 'TVA (20 %)', 'Total TTC')]
        self.assertEqual(at, sorted(at))
        self.assertIn('Livraison', Q.build(quote(port={'montant': 3, 'libelle': 'Livraison'})).texts)

    def test_logo_of_the_carrier_on_its_line(self):
        img = QImage(60, 20, QImage.Format.Format_RGB32)
        img.fill(QColor('#cc0000'))
        logo = str(self.dir / 'camion.png')
        self.assertTrue(img.save(logo))
        for kw in ({}, {'show_ht': False}, {'show_tva': False, 'show_ttc': False}, {'discount': 5.0}):
            page = Q.write(self.dir / 'devis.pdf', quote(port={'montant': 9, 'logo': logo}), Q.QuoteLayout(**kw))
            self.assertEqual(len([p for p in page.prims if p.image is not None]), 1, kw)
        absent = Q.build(quote(port={'montant': 9, 'logo': str(self.dir / 'absent.png')}))
        self.assertIn('Frais de port', absent.texts)                           # sans image : la ligne reste
        self.assertEqual(Q.with_client(quote(port={'montant': 9}))['port']['montant'], 9.0)


if __name__ == '__main__':
    unittest.main()
