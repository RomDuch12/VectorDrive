"""Round rform6 (corrections du round 1276, recherche de dessins, après relecture) :

- la recherche sur tout l'index (`Batch`) ne bâtit plus de tableau à trois dimensions (signatures × rotations ×
  cases : ≈ 1,7 Go pour 90 000 signatures) : mêmes ressemblances qu'avant, mémoire bornée (tranches) ;
- deux fenêtres du programme n'effacent plus les avis l'une de l'autre (le fichier relu et fusionné à
  l'enregistrement) ; fichier illisible ou dossier impossible : pas d'exception ;
- « C'est celui-là » ne compte comme mauvais que les résultats au-dessus sans avis ;
- `Match.clean()` : une exigence illisible revient à la valeur d'office ;
- les poids appris ne sont recalculés que si les avis changent.

Seulement des dessins et des histogrammes fabriqués, dans des dossiers temporaires ; aucune fenêtre ni menu ouvert
(`exec`)."""
import os
import pathlib
import shutil
import tempfile
import tracemalloc
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rform6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QTreeWidgetItem  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : la recherche sur tout l’index sans tranches (tableau signatures × rotations × cases)'
#: mémoire de travail permise à `Batch.similarities` pour MANY signatures (avant : ≈ 370 Mo pour les seules
#: directions des traits)
MANY = 20000
PEAK_MB = 80


def pump(n=3):
    for _ in range(n):
        app.processEvents()


def mods():
    from vectordrive.core import shape_bench as B
    from vectordrive.core import shape_index as SI
    from vectordrive.core import shape_learn as SL
    if not hasattr(SI, 'CHUNK'):
        raise AssertionError(BEFORE)
    return SI, SL, B


def tmp(case) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, d, True)
    return d


def shape(*contours):
    return Shape(path=geom.Path(list(contours)), tool=1)


def old_strokes(SI, ha, H, mirror):
    """Les directions des traits comme au round 1276 (le tableau à trois dimensions), pour comparer."""
    sa = float(ha.sum())
    turned = SI._turns(ha / sa)
    bc = np.zeros(len(H))
    for C in ([H, H[:, ::-1]] if mirror else [H]):
        sb = C.sum(axis=1)
        Cn = C / np.where(sb > 0, sb, 1.0)[:, None]
        bc = np.maximum(bc, np.where(sb > 0, np.sqrt(turned[None, :, :] * Cn[:, None, :]).sum(axis=2).max(axis=1),
                                     0.0))
    return np.maximum(0.0, 1.0 - np.sqrt(np.maximum(0.0, 1.0 - np.minimum(1.0, bc))))


def fabricated(SI, n, seed=1206):
    """`n` fiches fabriquées : directions des traits au hasard (des vides parmi elles), silhouettes au hasard
    (ouvertes et fermées, deux nombres de points)."""
    rng = np.random.default_rng(seed)
    H = rng.random((n, SI.STROKE_BINS)) ** 3
    H[rng.random(n) < 0.05] = 0.0                       # (quelques fiches sans traits)
    recs = []
    for i in range(n):
        k = 64 if i % 3 else 32
        z = rng.normal(size=k) + 1j * rng.normal(size=k)
        z = z / np.sqrt((np.abs(z) ** 2).sum())
        recs.append({'path': f'C:/fabrique/{i}.vdz',
                     'sig': {'ori': [float(v) for v in H[i]], 'closed': bool(i % 2),
                             'main': [float(v) for v in np.column_stack([z.real, z.imag]).ravel()]}})
    z = rng.normal(size=64) + 1j * rng.normal(size=64)
    z = z / np.sqrt((np.abs(z) ** 2).sum())
    query = {'ori': [float(v) for v in rng.random(SI.STROKE_BINS)], 'closed': True,
             'main': [float(v) for v in np.column_stack([z.real, z.imag]).ravel()]}
    return recs, query


def only(SI, *crit, **kw):
    """Un `Match` qui ne compte que les critères `crit`."""
    w = {'w_' + c: (1.0 if c in crit else 0.0) for c in SI.CRITERIA}
    return SI.Match(**w, **kw).clean()


class Batch2D(unittest.TestCase):
    """La recherche sur tout l'index : mêmes ressemblances, plus de tableau à trois dimensions."""

    def setUp(self):
        self.SI, self.SL, self.B = mods()

    def test_same_as_before_on_the_bench(self):
        SI, B = self.SI, self.B
        P = SI.Params()
        queries, idx, _d = B.prepare(SI, P)
        b = SI.Batch(list(idx.files.values()))
        H, ok = b.hists['strokes']
        for name in ('plaque_a', 'fleche', 'etoile'):
            q = SI.signature(queries[name], P)
            ha = SI._hist(q, 'ori', SI.STROKE_BINS)
            for mirror in (True, False):
                v, ok2 = b.similarities(q, only(SI, 'strokes', mirror=mirror))['strokes']
                # (deux histogrammes égaux : coefficient ≈ 1 ; 1 - √(1 - bc) change l'arrondi de 1e-16 en 1e-8)
                np.testing.assert_allclose(v, old_strokes(SI, ha, H, mirror), rtol=0, atol=1e-7,
                                           err_msg=f'{name} miroir={mirror}')
                self.assertTrue((ok2 == ok).all())
            for m in (SI.Match(), SI.Match(mirror=False), SI.Match(rotation=False)):
                m = m.clean()
                got = b.scores(q, m)
                for (s, _sims, _part), rec in zip(got, b.recs):
                    self.assertAlmostEqual(s, SI.best_score(q, rec, m)[0], delta=0.02, msg=(name, rec['path']))

    def test_many_signatures_bounded_memory_no_3d_array(self):
        SI = self.SI
        recs, q = fabricated(SI, MANY)
        b = SI.Batch(recs)
        self.assertEqual(b.size, MANY)
        m = only(SI, 'strokes', 'contour')
        real = np.sqrt
        seen = []

        def sqrt(x, *a, **k):
            seen.append(np.ndim(x))
            return real(x, *a, **k)
        class Proxy(types.SimpleNamespace):              # numpy, sa racine carrée surveillée
            def __getattr__(self, name):
                return getattr(np, name)
        with mock.patch.object(SI, 'np', Proxy(sqrt=sqrt)):
            b.similarities(q, m)
        self.assertTrue(seen, 'racines prises')
        self.assertLessEqual(max(seen), 2, 'aucun tableau à trois dimensions')
        tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            sims = b.similarities(q, m)
            peak = tracemalloc.get_traced_memory()[1] / 1e6
        finally:
            tracemalloc.stop()
        self.assertLess(peak, PEAK_MB, f'mémoire de travail bornée : {peak:.0f} Mo pour {MANY} signatures')
        H, _ok = b.hists['strokes']
        ha = SI._hist(q, 'ori', SI.STROKE_BINS)
        cut = 2000                                       # (l'ancienne formule : ≈ 370 Mo par miroir sur toutes)
        np.testing.assert_allclose(sims['strokes'][0][:cut], old_strokes(SI, ha, H[:cut], True), rtol=0, atol=1e-9)
        self.assertTrue((sims['strokes'][0][H.sum(axis=1) == 0] == 0).all(), 'fiche sans traits : 0')
        with mock.patch.object(SI, 'CHUNK', 10 ** 9):
            whole = b.similarities(q, m)
        for c in ('strokes', 'contour'):
            np.testing.assert_allclose(sims[c][0], whole[c][0], rtol=0, atol=1e-12, err_msg=c)
        with mock.patch.object(SI, 'CHUNK', 7):          # (des tranches qui ne tombent pas juste)
            small = b.similarities(q, only(SI, 'strokes', 'contour', mirror=False))
        ref = b.similarities(q, only(SI, 'strokes', 'contour', mirror=False))
        for c in ('strokes', 'contour'):
            np.testing.assert_allclose(small[c][0], ref[c][0], rtol=0, atol=1e-12, err_msg=c)


class Defaults(unittest.TestCase):

    def test_clean_falls_back_to_the_default_severity(self):
        SI, _SL, _B = mods()
        self.assertEqual(SI.Match.severity, 3.0)
        for bad in ('x', None, float('nan')):
            self.assertEqual(SI.Match(severity=bad).clean().severity, SI.Match().severity, repr(bad))
        self.assertEqual(SI.Match(severity=99).clean().severity, 10.0, 'toujours bornée')
        self.assertEqual(SI.Match(severity=1.5).clean().severity, 1.5)


class Verdicts(unittest.TestCase):
    """Les avis de deux fenêtres du programme sur le même fichier."""

    def setUp(self):
        self.SI, self.SL, self.B = mods()
        self.path = tmp(self) / 'formes_retours.json'
        P = self.SI.Params()
        self.q = self.SI.signature([shape(geom.circle((0, 0), 10))], P)
        self.q2 = self.SI.signature([shape(geom.rect(0, 0, 80, 30, 3))], P)

    def test_two_instances_merge(self):
        SL, q = self.SL, self.q
        a, b = SL.Learner(self.path), SL.Learner(self.path)    # (lus tous deux avant le premier avis)
        a.add(q, 'C:/a/x.vdz', SL.GOOD, {'contour': 0.9})
        b.add(q, 'C:/a/y.vdz', SL.BAD, {'contour': 0.2})
        b.add(self.q2, 'C:/a/z.vdz', SL.THIS, {'contour': 0.8})
        self.assertEqual(SL.Learner(self.path).counts(), {'good': 1, 'bad': 1, 'this': 1, 'queries': 2},
                         'l’avis de la première fenêtre gardé')
        self.assertEqual(b.verdict(q, 'C:/a/x.vdz'), SL.GOOD, 'repris par la deuxième en enregistrant')
        a.add(q, 'C:/a/w.vdz', SL.GOOD, {'contour': 0.7})
        fresh = SL.Learner(self.path)
        self.assertEqual(fresh.verdict(q, 'C:/a/y.vdz'), SL.BAD, 'ceux de la deuxième : pas effacés par la première')
        self.assertEqual(fresh.verdict(self.q2, 'C:/a/z.vdz'), SL.THIS)
        self.assertEqual(fresh.counts()['good'], 2)
        b.add(q, 'C:/a/x.vdz', 0)                        # retiré dans une fenêtre
        a.add(q, 'C:/a/v.vdz', SL.BAD, {})               # l'autre enregistre : il ne revient pas
        self.assertEqual(SL.Learner(self.path).verdict(q, 'C:/a/x.vdz'), 0, 'un avis retiré ne revient pas')
        self.assertEqual(a.verdict(q, 'C:/a/x.vdz'), 0)
        a.add(q, 'C:/a/y.vdz', SL.GOOD, {})              # remplacé dans l'une
        self.assertEqual(SL.Learner(self.path).verdict(q, 'C:/a/y.vdz'), SL.GOOD, 'le dernier avis donné')
        b.forget()
        a.add(self.q2, 'C:/a/u.vdz', SL.GOOD, {})
        after = SL.Learner(self.path)
        self.assertEqual(after.counts(), {'good': 1, 'bad': 0, 'this': 0, 'queries': 1},
                         'oubliés dans une fenêtre : l’autre ne les fait pas revenir')
        self.assertEqual(after.verdict(self.q2, 'C:/a/u.vdz'), SL.GOOD)

    def test_unreadable_file_and_impossible_folder(self):
        SL, q = self.SL, self.q
        a = SL.Learner(self.path)
        a.add(q, 'C:/a/x.vdz', SL.GOOD, {})
        self.path.write_text('{pas du json', encoding='utf-8')
        a.add(q, 'C:/a/y.vdz', SL.BAD, {})
        self.assertEqual(a.error, '')
        self.assertEqual(SL.Learner(self.path).counts()['good'], 1, 'fichier abîmé : les avis en mémoire écrits')
        self.assertEqual(SL.Learner(self.path).counts()['bad'], 1)
        blocked = self.path.parent / 'un_fichier'
        blocked.write_text('x', encoding='utf-8')
        c = SL.Learner(blocked / 'formes_retours.json')  # (son dossier est un fichier)
        c.add(q, 'C:/a/x.vdz', SL.GOOD, {})
        self.assertTrue(c.error, 'écriture impossible : dit, sans exception')
        self.assertEqual(c.verdict(q, 'C:/a/x.vdz'), SL.GOOD, 'gardé en mémoire')
        self.assertFalse(c.save())
        self.assertEqual(len(c._journal), 1, 'à rejouer au prochain enregistrement')

    def test_learned_weights_kept_while_verdicts_unchanged(self):
        SL, q = self.SL, self.q
        L = SL.Learner(self.path)
        L.add(q, 'C:/a/x.vdz', SL.GOOD, {'contour': 0.9, 'moments': 0.2})
        L.add(q, 'C:/a/y.vdz', SL.BAD, {'contour': 0.3, 'moments': 0.8})
        with mock.patch.object(L, 'pairs', wraps=L.pairs) as pairs:
            first = L.multipliers()
            self.assertEqual(L.multipliers(), first)
            self.assertEqual(pairs.call_count, 1, 'rien n’a changé : pas recalculés')
            L.add(q, 'C:/a/inconnu.vdz', 0)              # (aucun avis à retirer)
            L.multipliers()
            self.assertEqual(pairs.call_count, 1, 'retirer un avis absent ne change rien')
            L.add(q, 'C:/a/z.vdz', SL.BAD, {'contour': 0.4, 'moments': 0.9})
            L.multipliers()
            self.assertEqual(pairs.call_count, 2, 'un avis de plus : recalculés')
            L.add(q, 'C:/a/z.vdz', SL.GOOD, {'contour': 0.4, 'moments': 0.9})
            L.multipliers()
            self.assertEqual(pairs.call_count, 3, 'un avis changé : recalculés')
        self.assertGreater(first['contour'], 1.0, 'appris')


class Panel(unittest.TestCase):
    """« C'est celui-là » : seuls les résultats au-dessus sans avis comptent comme mauvais."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        cls.w.resize(1400, 900)
        cls.w.show()
        pump()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        for t in cls.w.docs:
            t.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.SI, self.SL, self.B = mods()
        from vectordrive.ui import shape_search as SS
        self.SS = SS
        self.L = self.SL.Learner(tmp(self) / 'formes_retours.json')
        p = mock.patch.object(SS, 'learner', lambda: self.L)
        p.start()
        self.addCleanup(p.stop)

    def panel_with(self, n):
        p = self.SS.ShapeSearchPanel(self.w)
        self.addCleanup(p.deleteLater)
        p._query = self.SI.signature([shape(geom.circle((0, 0), 10))], self.SI.Params())
        p.results.clear()
        items = []
        for i in range(n):
            it = QTreeWidgetItem(p.results)
            it.setText(1, f'r{i}.vdz')
            it.setData(0, Qt.ItemDataRole.UserRole, f'C:/fabrique/r{i}.vdz')
            it.setData(2, Qt.ItemDataRole.UserRole, {'contour': round(0.9 - i / 10, 2)})
            it.setData(3, Qt.ItemDataRole.UserRole, 90.0 - i)
            items.append(it)
        return p, items

    def test_this_one_counts_only_unjudged_results_above(self):
        SL = self.SL
        p, it = self.panel_with(5)
        self.assertTrue(p.judge(SL.BAD, it[0]))
        self.assertTrue(p.judge(SL.GOOD, it[2]))
        self.assertTrue(p.judge(SL.THIS, it[4]))
        self.assertEqual(self.L.verdict(p._query, 'C:/fabrique/r4.vdz'), SL.THIS)
        above = self.L.items[-1]['above']
        self.assertEqual(above, [{'contour': 0.8}, {'contour': 0.6}],
                         'r1 et r3 (sans avis) ; ni r0 (déjà mauvais, pas compté deux fois) ni r2 (bon)')

    def test_unwritable_feedback_said_in_the_panel(self):
        SL = self.SL
        root = tmp(self)
        (root / 'un_fichier').write_text('x', encoding='utf-8')
        self.L = SL.Learner(root / 'un_fichier' / 'formes_retours.json')
        p, it = self.panel_with(2)
        self.assertTrue(p.judge(SL.GOOD, it[1]))
        self.assertIn('Avis non enregistré', p.status.text())


if __name__ == '__main__':
    unittest.main()
