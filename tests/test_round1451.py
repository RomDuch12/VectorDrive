"""Page du devis : une option par ligne, avec sa case à cocher et son prix (réponse du 23/12)."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import unittest  # noqa: E402

import tests  # noqa: E402,F401
from vectordrive.io import quote_page as QP  # noqa: E402


def quote(n=3, option=True, name='Pièce supplémentaire', total=45.0):
    out = {'titre': 'Devis', 'devise': '€', 'delais': [{'cle': 'standard'}], 'lignes': [
        {'designation': f'Ligne {i}', 'quantite': 1, 'prix_unitaire': 60.0, 'total': 60.0} for i in range(1, n + 1)]}
    if option:
        for i, x in enumerate(out['lignes'], 1):
            x['option'] = {'cle': str(i), 'libelle': name, 'total': total}
    return out


class OptionParLigne(unittest.TestCase):
    def options(self, page):
        return [f for f in page.fields if f['nom'].startswith('option_')]

    def test_une_case_et_un_prix_par_ligne(self):
        self.assertTrue(QP.LINE_OPTIONS)
        page = QP.build(quote(), QP.QuoteLayout())
        got = self.options(page)
        self.assertEqual([f['nom'] for f in got], ['option_1', 'option_2', 'option_3'])
        self.assertEqual(sum(t.startswith('Pièce supplémentaire : 45,00') for t in page.texts), 3)
        tops = [f['rect'][3] for f in got]
        self.assertEqual(tops, sorted(tops, reverse=True))                     # chacune sous sa ligne
        self.assertEqual(QP.totals(QP.normalized(quote()), QP.QuoteLayout()),  # jamais dans les totaux
                         QP.totals(QP.normalized(quote(option=False)), QP.QuoteLayout()))

    def test_non_remplissable_la_case_reste(self):
        page = QP.build(quote(), QP.QuoteLayout(fillable=False))
        self.assertEqual(page.fields, [])
        self.assertEqual(sum(t.startswith('Pièce supplémentaire') for t in page.texts), 3)

    def test_rien_ne_sort_de_la_colonne(self):
        """Encre de chaque option entre les deux traits de sa colonne et ceux de sa ligne ; le prix entier."""
        from vectordrive import i18n
        self.addCleanup(i18n.set_language, i18n.language())
        for lang, name in (('fr', 'Outil de marquage supplémentaire'), ('en', 'Additional marking tool'),
                           ('fr', 'Une option au nom vraiment très long ' * 4)):
            i18n.set_language(lang)
            for fmt in ('A4', 'A5'):
                for cols in (['designation', 'quantite', 'prix_unitaire', 'total'], ['quantite', 'total'],
                             ['reference', 'designation', 'matiere', 'quantite', 'temps', 'prix_unitaire', 'total']):
                    for n in (3, 30):
                        with self.subTest(lang, nom=name[:12], format=fmt, colonnes=len(cols), n=n):
                            self.check(quote(n, name=name, total=1234.56), QP.QuoteLayout(page=fmt, columns=cols), cols)

    def check(self, data, L, cols):
        first = QP.build(data, L)
        seen = 0
        for page in [first, *getattr(first, 'suite', [])]:
            boxes = [p.path.bbox() for p in page.prims]
            i = cols.index('designation') if 'designation' in cols else 0
            tall = sorted({round(b[0], 3) for b in boxes if b[2] - b[0] < 1e-6 and b[3] - b[1] > 5})
            self.assertEqual(len(tall), len(cols) + 1)
            left, right = tall[i], tall[i + 1]
            flat = sorted({round(b[1], 3) for b in boxes if b[3] - b[1] < 1e-6 and b[2] - b[0] > tall[-1] - tall[0] - 0.01})
            for f in self.options(page):
                x0, y0, x1, y1 = f['rect']
                low, top = max(v for v in flat if v < y0), min(v for v in flat if v > y1)
                # tout ce qui commence dans cette colonne, dans cette rangée : l'option et la désignation
                ink = [b for b in boxes if left < b[0] < right and low < (b[1] + b[3]) / 2 < top and b[2] > b[0] + 1e-6]
                self.assertGreater(len(ink), 1)
                for b in ink:
                    self.assertLess(b[2], right)
                    self.assertGreater(b[1], low)
                    self.assertLess(b[3], top)
                price = QP.money(1234.56, L, '€')
                self.assertIn(price, f['libelle'])
                self.assertTrue(any(price in t for t in page.texts))
                seen += 1
        self.assertEqual(seen + first.hidden, len(data['lignes']))

    def test_pages_de_suite(self):
        page = QP.build(quote(40), QP.QuoteLayout())
        if not hasattr(page, 'suite'):
            self.skipTest('pages de suite absentes')
        names = [f['nom'] for p in [page, *page.suite] for f in self.options(p)]
        self.assertEqual(names, [f'option_{i}' for i in range(1, 41)])         # chacune une fois, sur sa page

    def test_option_incomplete_ignoree(self):
        data = quote()
        data['lignes'][0]['option'] = {'cle': '1', 'libelle': '', 'total': 3.0}
        data['lignes'][1]['option'] = {'cle': '2', 'libelle': 'x'}
        data['lignes'][2]['option'] = 'x'
        self.assertEqual(self.options(QP.build(data, QP.QuoteLayout())), [])


if __name__ == '__main__':
    unittest.main()
