"""Round ddev : page du devis — totaux au centime, montants jamais coupés, textes longs, ce qui manque est dit."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import unittest  # noqa: E402

import tests  # noqa: E402,F401
from vectordrive.io import quote_page as QP  # noqa: E402

LONG = 'Établissements Exemple et Associés de la Maroquinerie Fine du Grand Ouest'


def devis(total=100.0, n=1, qty=1, **kw):
    lines = [{'designation': f'Gravure {i + 1}', 'quantite': qty, 'prix_unitaire': total / qty, 'total': total}
             for i in range(n)]
    return dict({'client': 'Client', 'numero': '1', 'date': '22/12/2026', 'lignes': lines}, **kw)


class Boxes:
    """Relève la place de chaque texte écrit sur la page."""

    def __enter__(self):
        self.old, self.found, self.on = QP._Page.text, [], []      # 23/12 : `on`, la page de chaque texte
        old, found, on = self.old, self.found, self.on

        def text(page, s, *a, **k):
            n = len(page.prims)
            out = old(page, s, *a, **k)
            if len(page.prims) > n:
                found.append((str(s), page.prims[-1].path.bbox()))
                on.append(page)
            return out
        QP._Page.text = text
        return self

    def __exit__(self, *_):
        QP._Page.text = self.old

    def clashes(self):
        out = []
        for i, (s, a) in enumerate(self.found):
            for j, (t, b) in enumerate(self.found[i + 1:], i + 1):
                if self.on[i] is self.on[j] and min(a[2], b[2]) - max(a[0], b[0]) > 0.2 \
                        and min(a[3], b[3]) - max(a[1], b[1]) > 0.7:
                    out.append((s, t))
        return out


class DevisPage(unittest.TestCase):
    def test_le_delai_choisi_est_le_total_ht(self):
        for total, rate in ((1107.0, 7.5), (115.0, 33.3), (100.1, 5.0), (3352.87, 5.0)):
            L = QP.QuoteLayout(discount=rate)
            d = devis(total, delais=[{'cle': 'standard', 'total': total}])
            t, row = QP.totals(d, L), QP.delay_rows(d, L)[0]
            self.assertEqual((row['ht'], row['ttc']), (t['ht'], t['ttc']), (total, rate))

    def test_prix_unitaire_tout_petit(self):
        L = QP.QuoteLayout()
        self.assertEqual(QP.cell(devis(470.0, qty=10000)['lignes'][0], 'prix_unitaire', L), '0,047 €')
        self.assertEqual(QP.cell(devis(100.0, qty=7)['lignes'][0], 'prix_unitaire', L), '14,29 €')      # comme avant
        self.assertEqual(QP.cell(devis(0.0)['lignes'][0], 'prix_unitaire', L), '0,00 €')

    def test_un_montant_n_est_jamais_coupe(self):
        L = QP.QuoteLayout(columns=list(QP.COLUMNS), size_text=4.5)
        pg = QP.build(devis(1234567.89), L)
        self.assertEqual(pg.texts.count('1 234 567,89 €'), 3)       # prix unitaire, total de la ligne, total HT
        self.assertFalse([s for s in pg.texts if '…' in s and s[0].isdigit()])

    def test_textes_longs_sans_superposition(self):
        L = QP.QuoteLayout(title='Devis de fabrication et de gravure', company=LONG + ' et de la Région\nVille')
        d = devis(client=LONG, client_info=LONG, reference=LONG, numero=LONG)
        with Boxes() as b:
            pg = QP.build(d, L)
        self.assertEqual(b.clashes(), [])
        self.assertTrue(all(box[0] >= 14 and box[2] <= pg.width - 14 for _s, box in b.found))
        for word in LONG.split():                        # rien de coupé
            self.assertGreaterEqual(' '.join(pg.texts).count(word), 5, word)

    def test_conditions_trop_longues(self):
        with Boxes() as b:
            pg = QP.build(devis(n=2), QP.QuoteLayout(conditions=(LONG + '. ') * 400, footer='Pied'))
        self.assertTrue(pg.cut)
        self.assertGreaterEqual(pg.shown, 1)
        self.assertEqual(b.clashes(), [])
        self.assertTrue(all(box[1] >= 14 for _s, box in b.found))
        self.assertTrue(any('conditions' in s for s in pg.rappels))

    def test_page_trop_petite_dite(self):
        L = QP.QuoteLayout(page='A5', orientation='paysage', size_text=6.0, discount=5.0)
        pg = QP.build(devis(delais=[{'cle': k} for k in QP.DELAY_KEYS]), L)
        self.assertTrue(any('trop petite' in s for s in pg.rappels))

    def test_lignes_en_trop_sur_une_page_de_suite(self):    # 23/12 : écrites, plus seulement dites
        self.assertEqual(QP.build(devis(n=3), QP.QuoteLayout()).rappels, [])
        pg = QP.build(devis(n=60), QP.QuoteLayout())
        self.assertEqual((pg.hidden, pg.rappels), (0, []))
        self.assertEqual(sum(x.shown for x in [pg, *pg.suite]), 60)


if __name__ == '__main__':
    unittest.main()
