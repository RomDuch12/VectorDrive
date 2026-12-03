"""Round rform5 (demande du 03/12) : « Recherche dessin : possibilité d'ameliorer l'indexage de facon itérative car
non concluant en précision pour l'instant (naviguer dans les fichiers TE); »

- descripteurs de version 2 (distances entre traits, répartition autour du centre, directions des traits, tailles
  des contours, mots des textes), invariants par échelle, rotation et miroir ; les pièces d'un dessin (une plaque
  d'une planche) ; les fiches plus anciennes cherchables puis relues à la mise à jour suivante ;
- les avis de l'utilisateur (bon, mauvais, c'est celui-là) gardés, et ce qui en est appris (poids, exemples) ;
- le banc de mesure fabriqué : meilleur qu'avec les seuls critères d'avant ;
- naviguer dans les résultats : précédent, suivant, Entrée, aperçu du fichier, Explorateur, dessins du même dossier,
  la pièce trouvée encadrée.

Seulement des dessins fabriqués ; aucune fenêtre ni menu ouvert (`exec`) : les menus sont construits
(`exec_menu=False`), leurs actions déclenchées ; la confirmation d'oubli est passée (`confirm=False`)."""
import dataclasses
import json
import os
import pathlib
import shutil
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rform5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape, Text  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : ni descripteurs de version 2, ni pièces, ni avis appris, ni banc'
NARROW_CHARS = 30


def pump(n=3):
    for _ in range(n):
        app.processEvents()


def mods():
    try:
        from vectordrive.core import shape_bench as B
        from vectordrive.core import shape_index as SI
        from vectordrive.core import shape_learn as SL
    except ImportError as ex:
        raise AssertionError(BEFORE) from ex
    if not hasattr(SI, 'SIG_VERSION'):
        raise AssertionError(BEFORE)
    return SI, SL, B


def tmp(case) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, d, True)
    return d


def shape(*contours):
    return Shape(path=geom.Path(list(contours)), tool=1)


def write_doc(path, items):
    from vectordrive.io import registry
    doc = Document()
    for it in items:
        doc.add(it)
    registry.save_document(doc, str(path))
    return pathlib.Path(path)


def doc_of(items):
    doc = Document()
    for it in items:
        doc.add(it)
    return doc


class Descriptors(unittest.TestCase):
    """Les descripteurs de version 2 et les pièces."""

    def setUp(self):
        self.SI, self.SL, self.B = mods()
        self.P = self.SI.Params()

    def test_overall_descriptors_invariant(self):
        SI, B = self.SI, self.B
        items = B.bases()['plaque_a']
        ref = SI.signature(items, self.P)
        self.assertEqual(ref['v'], SI.SIG_VERSION)
        for k, n in (('d2', SI.D2_BINS), ('rad', SI.RADIAL_BINS), ('ori', SI.STROKE_BINS), ('det', SI.DETAIL_BINS)):
            self.assertEqual(len(ref[k]), n, k)
            self.assertAlmostEqual(sum(ref[k]), 1.0, places=2)
        self.assertEqual(ref['words'], ['atelier', 'nord', 'sortie', '12'], 'mots sans casse, dans l’ordre')
        for m in (Affine.rotation(37), Affine.scaling(3.0), Affine.mirror_y(0),
                  Affine.translation(500, -200) @ Affine.rotation(120) @ Affine.scaling(0.4)):
            other = SI.signature(B.transformed(items, m), self.P)
            _s, sims = SI.score(ref, other, SI.Match())
            for c in ('spread', 'radial', 'strokes', 'detail', 'words'):
                self.assertGreaterEqual(sims[c], 0.9, (c, m))
        _s, sims = SI.score(ref, SI.signature(B.transformed(items, Affine.rotation(37)), self.P),
                            SI.Match(rotation=False))
        self.assertLess(sims['strokes'], 0.9, 'l’orientation compte : les directions des traits aussi')

    def test_words_tell_plates_apart(self):
        SI, B = self.SI, self.B
        b = B.bases()
        a = SI.signature(b['plaque_a'], self.P)
        same = SI.score(a, SI.signature(B.transformed(b['plaque_a'], Affine.rotation(90)), self.P))[0]
        other = SI.score(a, SI.signature(b['plaque_e'], self.P))     # même plaque, d’autres mots
        self.assertIn('words', other[1])
        self.assertAlmostEqual(other[1]['words'], 0.5, places=3, msg='2 mots sur 4 retrouvés')
        self.assertGreater(same - other[0], 5, 'les mots départagent deux plaques au même contour')
        bare = SI.signature([shape(geom.rect(0, 0, 80, 30, 3))], self.P)
        self.assertNotIn('words', SI.score(a, bare)[1], 'un dessin sans texte : critère non compté')
        self.assertEqual(SI.words_of(['Été 2025 — n°7 a', 'été']), ['ete', '2025'], 'deux signes au moins, un seul')

    def test_plate_found_in_a_sheet_by_its_part(self):
        SI, B = self.SI, self.B
        import random
        plate = B.bases()['plaque_b']
        sheet = B.sheet(plate, random.Random(5))
        rec = SI.describe(doc_of(sheet), self.P)
        self.assertTrue(rec['parts'], 'une planche : ses pièces')
        self.assertLessEqual(len(rec['parts']), SI.MAX_PARTS)
        q = SI.signature(plate, self.P)
        s, sims, part = SI.best_score(q, rec, SI.Match())
        self.assertIsNotNone(part, 'trouvée par une pièce')
        self.assertGreaterEqual(s, 90)
        box = rec['parts'][part]['box']
        self.assertTrue(all(0 <= v <= 255 for v in box) and box[0] < box[2] and box[1] < box[3], box)
        whole = SI.score(q, rec['sig'], SI.Match())[0]
        self.assertLess(whole, SI.Match().threshold, 'la planche entière ne lui ressemble pas')
        self.assertEqual(SI.best_score(q, rec, SI.Match(parts=False))[2], None, 'sans les pièces : le dessin entier')
        one = SI.describe(doc_of([shape(geom.circle((0, 0), 10))]), self.P)
        self.assertNotIn('parts', one, 'un seul contour : pas de pièce')
        twins = SI.describe(doc_of(B.transformed(plate, Affine.translation(0, 0))
                                   + B.transformed(plate, Affine.translation(200, 0))), self.P)
        keys = [(p['n'], p['holes'], round(p['size'], 1)) for p in twins['parts']]
        self.assertEqual(len(keys), len(set(keys)), 'deux plaques identiques : une seule pièce')

    def test_whole_index_at_once_same_as_one_by_one(self):
        """`Batch` (toutes les fiches d'un coup, pour la vitesse) donne les scores de `best_score` (une à une)."""
        SI, B = self.SI, self.B
        queries, idx, _d = B.prepare(SI, self.P)
        recs = list(idx.files.values())
        b = SI.Batch(recs)
        for m in (SI.Match(), SI.Match(rotation=False, mirror=False), SI.Match(scale=False, position=False,
                                                                               parts=False)):
            m = m.clean()
            for name in ('plaque_c', 'fleche'):
                q = SI.signature(queries[name], self.P)
                for (s1, sims1, p1), r in zip(b.scores(q, m), recs):
                    s2, sims2, p2 = SI.best_score(q, r, m)
                    self.assertAlmostEqual(s1, s2, delta=0.02, msg=(name, r['path']))
                    if abs(s1 - s2) < 1e-9:
                        self.assertEqual(p1, p2)
                        self.assertEqual(set(sims1), set(sims2))
        t = time.monotonic()
        idx.search(SI.signature(queries['fleche'], self.P), SI.Match(), self.P)
        self.assertIs(idx.batch(self.P), idx.batch(self.P), 'gardé tant que les fiches ne changent pas')
        self.assertLess(time.monotonic() - t, 30)

    def test_bad_parts_rejected_on_reload(self):
        SI = self.SI
        rec = {'path': 'x.vdz', 'p': 'a', 'size': 1, 'mtime': 0.0, 'sig': SI.signature([shape(geom.rect(0, 0, 9, 9))],
                                                                                    self.P)}
        self.assertTrue(SI._valid(rec))
        self.assertFalse(SI._valid(dict(rec, parts='non')))
        self.assertFalse(SI._valid(dict(rec, parts=[{'n': 1}])))
        self.assertFalse(SI._valid(dict(rec, sig=dict(rec['sig'], d2=[1, 2]))), 'histogramme de travers')
        self.assertFalse(SI._valid(dict(rec, sig=dict(rec['sig'], words=[3]))))
        self.assertFalse(SI._valid(dict(rec, sig=None, parts=[])))


class Reindex(unittest.TestCase):
    """Une fiche aux descripteurs plus anciens : cherchable, puis relue à la mise à jour suivante (et seulement
    elle)."""

    def test_old_records_searchable_then_read_again(self):
        SI, _SL, B = mods()
        root = tmp(self)
        b = B.bases()
        write_doc(root / 'etoile.vdz', b['etoile'])
        write_doc(root / 'coeur.vdz', b['coeur'])
        idx = SI.ShapeIndex(tmp(self) / 'formes_index.json')
        reads = []

        def reader(path):
            reads.append(os.path.basename(path))
            return SI.read_drawing(path)
        P = SI.Params()
        st = idx.update([root], SI.DEFAULT_EXTS, P, reader=reader)
        self.assertEqual(st['lus'], 2)
        k = SI.key_of(root / 'etoile.vdz')
        old = dict(idx.files[k])                         # une fiche de version 1 : sans ses descripteurs neufs
        old['sig'] = {c: v for c, v in old['sig'].items() if c not in ('v', 'd2', 'rad', 'ori', 'det', 'words')}
        old.pop('parts', None)
        idx.files[k] = old
        self.assertEqual(idx.outdated(P), 1)
        q = SI.signature(B.transformed(b['etoile'], Affine.rotation(30)), P)
        found = idx.search(q, SI.Match(), P)
        self.assertEqual([os.path.basename(r['path']) for _s, r, _c in found], ['etoile.vdz'], 'cherchable')
        self.assertNotIn('spread', found[0][2], 'sans les critères qu’elle n’a pas')
        reads.clear()
        st = idx.update([root], SI.DEFAULT_EXTS, P, reader=reader)
        self.assertEqual((st['lus'], st['gardes'], reads), (1, 1, ['etoile.vdz']), 'seulement elle, relue')
        self.assertEqual(idx.files[k]['sig']['v'], SI.SIG_VERSION)
        self.assertEqual(idx.outdated(P), 0)
        again = SI.ShapeIndex(idx.path)
        self.assertEqual(again.files[k]['sig']['v'], SI.SIG_VERSION, 'enregistrée (pièces comprises) et relue')


class Bench(unittest.TestCase):
    """Le banc fabriqué : les réglages d'office font mieux que les seuls critères d'avant (le même calcul, les
    descripteurs neufs, les mots et les pièces écartés)."""

    def test_better_than_before(self):
        SI, _SL, B = mods()
        data = B.prepare(SI)
        now = B.evaluate(SI, data=data)
        old = {('w_' + c): 0.0 for c in ('spread', 'radial', 'strokes', 'detail', 'words')}
        before = B.evaluate(SI, dataclasses.replace(SI.Match(), parts=False, severity=2.0, **old), data=data)
        for k in ('map', 'rprec', 'pseuil', 'rseuil', 'planche'):
            self.assertGreater(now[k], before[k], (k, now, before))
        self.assertGreaterEqual(now['p1'], before['p1'])
        self.assertGreaterEqual(now['map'], 0.9, now)
        self.assertEqual(before['planche'], 0.0, 'avant : jamais une plaque posée sur une planche')
        self.assertEqual(len(data[1].files), len(B.bases()) * len(B.VARIANTS) + B.FILLERS)


class Learning(unittest.TestCase):
    """Les avis gardés, et ce qui en est appris."""

    def setUp(self):
        self.SI, self.SL, self.B = mods()
        self.path = tmp(self) / 'formes_retours.json'

    def test_verdicts_kept_replaced_forgotten(self):
        SI, SL = self.SI, self.SL
        L = SL.Learner(self.path)
        q = SI.signature([shape(geom.circle((0, 0), 10))], SI.Params())
        L.add(q, 'C:/a/x.vdz', SL.GOOD, {'contour': 0.9, 'inconnu': 3})
        L.add(q, 'C:/a/y.vdz', SL.BAD, {'contour': 0.2})
        self.assertEqual(SL.Learner(self.path).counts(), {'good': 1, 'bad': 1, 'this': 0, 'queries': 1}, 'relus')
        self.assertEqual(SL.Learner(self.path).items[0]['sims'], {'contour': 0.9}, 'critères inconnus écartés')
        L.add(q, 'C:/a/x.vdz', SL.THIS, {'contour': 0.9}, above=[{'contour': 0.95}])
        self.assertEqual(L.verdict(q, 'C:/a/x.vdz'), SL.THIS, 'le nouvel avis remplace l’ancien')
        self.assertEqual(L.counts()['good'], 0)
        L.add(q, 'C:/a/y.vdz', 0)
        self.assertEqual(L.verdict(q, 'C:/a/y.vdz'), 0, 'avis retiré')
        L.forget()
        self.assertEqual(SL.Learner(self.path).counts(), {'good': 0, 'bad': 0, 'this': 0, 'queries': 0})
        self.path.write_text('{pas du json', encoding='utf-8')
        self.assertEqual(SL.Learner(self.path).counts()['queries'], 0, 'fichier abîmé : ignoré')
        self.path.write_text(json.dumps({'version': 1, 'queries': {'q': q}, 'items': [{'q': 'q', 'key': 'k', 'v': 7,
                                                                                         'sims': {}}]}), 'utf-8')
        self.assertEqual(SL.Learner(self.path).items, [], 'avis de travers : écarté')

    def test_this_one_goes_first_bad_goes_down(self):
        SI, SL, B = self.SI, self.SL, self.B
        queries, idx, drawings = B.prepare(SI)
        P, m = SI.Params(), SI.Match(threshold=0, limit=200)
        L = SL.Learner(False)
        q = SI.signature(queries['plaque_a'], P)
        first = idx.search(q, m, P, learn=L)
        wrong = next(r['path'] for _s, r, _c in first if '/plaque_e/' in r['path'])
        good = first[0][1]['path']
        before = first[0][0]
        L.add(q, wrong, SL.THIS, {}, save=False)
        L.add(q, good, SL.BAD, {}, save=False)
        again = idx.search(q, m, P, learn=L)
        self.assertEqual(again[0][1]['path'], wrong, '« c’est celui-là » : en tête de la même recherche')
        self.assertEqual(again[0][0], 100.0)
        cut = next(s for s, r, _c in again if r['path'] == good)
        self.assertAlmostEqual(cut, round(before * (1 - SL.BAD_CUT), 2), places=1, msg='mauvais : descendu, '
                                                                                      'pas effacé')
        near = SI.signature(B.transformed(queries['plaque_a'], Affine.rotation(45) @ Affine.scaling(1.5)), P)
        plain = {r['path']: s for s, r, _c in idx.search(near, m, P)}
        taught = {r['path']: s for s, r, _c in idx.search(near, m, P, learn=L)}
        self.assertGreater(taught[wrong], plain[wrong] + 1, 'une recherche semblable : remonté aussi')
        self.assertLess(taught[good], plain[good], 'et le mauvais descendu')
        far = SI.signature(queries['coeur'], P)
        self.assertNotIn(SI.key_of(wrong), L.bonuses(far, SI.Match()), 'pas une recherche sans rapport')

    def test_learned_weights_improve_iteratively(self):
        SI, SL, B = self.SI, self.SL, self.B
        L = SL.Learner(False)
        rounds = B.learning(SI, L, SI.Match(), rounds=2)
        (_t0, j0, o0, w0), (_t1, j1, o1, w1), (_t2, j2, o2, _w2) = rounds
        self.assertTrue(all(v == 1.0 for v in w0.values()), 'rien appris avant le premier avis')
        self.assertNotEqual(w1, w0, 'des poids appris')
        self.assertGreater(w1['words'], 1.0, 'les mots départagent les plaques jugées : leur poids monte')
        self.assertEqual(w1['size'], 1.0, 'un critère non compté (la taille ne compte pas) : rien appris')
        self.assertGreater(j1['pseuil'], j0['pseuil'], 'les dessins jugés, cherchés autrement : moins de mauvais')
        self.assertGreaterEqual(j1['map'], j0['map'])
        self.assertGreaterEqual(j2['pseuil'], j1['pseuil'] - 0.01, 'le tour suivant ne défait pas le précédent')
        self.assertGreaterEqual(o1['map'], o0['map'] - 0.01, 'les autres dessins : pas plus mal')
        self.assertGreaterEqual(o2['map'], o0['map'] - 0.01)


class Panel(unittest.TestCase):
    """Le panneau : avis, navigation dans les résultats, apprentissage."""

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
        self.idx = self.SI.ShapeIndex(tmp(self) / 'formes_index.json')
        self.L = self.SL.Learner(tmp(self) / 'formes_retours.json')
        for name, val in (('index', lambda: self.idx), ('learner', lambda: self.L)):
            p = mock.patch.object(SS, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.forget)
        b = self.B.bases()
        self.root = tmp(self)
        (self.root / 'sous').mkdir()
        write_doc(self.root / 'a_plaque.vdz', b['plaque_a'])
        write_doc(self.root / 'b_plaque_tournee.vdz', self.B.transformed(b['plaque_a'], Affine.rotation(70)))
        write_doc(self.root / 'c_autre_plaque.vdz', b['plaque_e'])
        import random
        write_doc(self.root / 'sous' / 'planche.vdz', self.B.sheet(b['plaque_a'], random.Random(3)))
        write_doc(self.root / 'sous' / 'etoile.vdz', b['etoile'])
        self.query = write_doc(tmp(self) / 'cherche.vdz', self.B.transformed(b['plaque_a'], Affine.scaling(2)))
        self.idx.update([self.root], self.SI.DEFAULT_EXTS, self.SI.Params(), reader=self.SI.read_drawing)

    def forget(self):
        w = self.w
        dock = getattr(w, 'dock_shapes', None)
        if dock is not None and not dock.isHidden():
            w.columns.close(dock)
        pump()
        st = w.settings
        for k in list(st.allKeys()):
            if k.startswith('formes/'):
                st.remove(k)
        p = getattr(w, '_shape_panel', None)
        if p is not None:
            p._dirty_keys.clear()
            p._load()
        pump()

    def panel(self):
        p = self.w.shape_search_dialog('recherche')
        pump()
        p.add_folder(str(self.root))
        p.source.setCurrentIndex(p.source.findData('fichier'))
        p.file.setText(str(self.query))
        return p

    def names(self, p):
        return [p.results.topLevelItem(i).text(1) for i in range(p.results.topLevelItemCount())]

    def test_verdicts_change_the_next_search(self):
        p = self.panel()
        p.threshold.setValue(0)
        rows = p.search()
        names = self.names(p)
        self.assertIn('planche.vdz', names, 'la plaque trouvée sur la planche')
        self.assertLess(names.index('planche.vdz'), names.index('etoile.vdz') if 'etoile.vdz' in names else 99)
        self.assertGreaterEqual(rows[names.index('planche.vdz')][0], 85)
        planche = p.results.topLevelItem(names.index('planche.vdz'))
        self.assertIsNotNone(self.SS.part_box(planche.data(1, Qt.ItemDataRole.UserRole)), 'sa pièce encadrée')
        p.results.setCurrentItem(planche)
        self.assertIn('pièces', p.details.text())
        other = p.results.topLevelItem(names.index('c_autre_plaque.vdz'))
        p.results.setCurrentItem(other)
        self.assertTrue(p.verdict_buttons[self.SL.THIS][0].isEnabled())
        self.assertTrue(p.judge(self.SL.THIS))
        self.assertTrue(other.text(0).startswith('★'), other.text(0))
        self.assertTrue(p.verdict_buttons[self.SL.THIS][0].isChecked())
        self.assertEqual(self.L.counts()['this'], 1)
        above = self.L.items[-1]['above']
        self.assertEqual(len(above), names.index('c_autre_plaque.vdz'), 'les résultats au-dessus : mauvais')
        p.search()
        self.assertEqual(self.names(p)[0], 'c_autre_plaque.vdz', 'en tête de la recherche suivante')
        self.assertTrue(p.results.topLevelItem(0).text(0).startswith('★'))
        p.learn_b.setChecked(False)
        p.search()
        self.assertNotEqual(self.names(p)[0], 'c_autre_plaque.vdz', 'apprentissage coupé : comme avant')
        p.learn_b.setChecked(True)
        p.results.setCurrentItem(p.results.topLevelItem(0))
        top = p.results.currentItem().text(1)
        p.judge(self.SL.BAD)
        self.assertTrue(p.results.currentItem().text(0).startswith('✗'))
        p.judge(self.SL.BAD)                             # le même avis redonné : retiré
        self.assertFalse(p.results.currentItem().text(0).startswith('✗'))
        self.assertEqual(p.verdict_of(p.results.currentItem()), 0, top)
        self.assertIn('1 « c’est celui-là »', p.learn_status.text())
        p.save()
        self.assertEqual(str(self.w.settings.value(self.SS.KEY_LEARN)), 'true')
        self.assertTrue(p.forget_verdicts(confirm=False))
        self.assertEqual(self.L.counts()['this'], 0)
        self.assertIn('Aucun avis', p.learn_status.text())
        self.assertTrue(rows)

    def test_criteria_rows_take_no_verdict(self):
        p = self.panel()
        p.source.setCurrentIndex(p.source.findData('criteres'))
        p.c_name.setText('plaque')
        p.search()
        self.assertTrue(p.results.topLevelItemCount())
        p.results.setCurrentItem(p.results.topLevelItem(0))
        self.assertFalse(p.verdict_buttons[self.SL.GOOD][0].isEnabled())
        self.assertFalse(p.judge(self.SL.GOOD), 'pas de recherche par ressemblance : pas d’avis')
        self.assertEqual(self.L.counts()['good'], 0)

    def test_navigate_results(self):
        from PySide6.QtTest import QTest
        p = self.panel()
        p.threshold.setValue(0)
        p.search()
        n = p.results.topLevelItemCount()
        self.assertGreaterEqual(n, 3)
        self.assertEqual(p.results.indexOfTopLevelItem(p.results.currentItem()), 0)
        self.assertFalse(p.step(-1), 'au début')
        self.assertTrue(p.step(1))
        p.next_b.click()
        self.assertEqual(p.results.indexOfTopLevelItem(p.results.currentItem()), 2)
        p.prev_b.click()
        self.assertEqual(p.results.indexOfTopLevelItem(p.results.currentItem()), 1)
        cur = p.results.currentItem()
        at = p.results.visualItemRect(cur).center()
        m = p.results_menu(at, exec_menu=False)
        self.addCleanup(m.deleteLater)
        texts = [a.text() for a in m.actions()]
        for t in ('Ouvrir', 'Aperçu du fichier', 'Montrer dans l’Explorateur', 'Dessins du même dossier',
                  '✓ Bon', '✗ Mauvais', '★ C’est celui-là'):
            self.assertIn(t, texts)
        self.assertIsNotNone(m.findChild(QMenu, 'disposition'))
        path = cur.data(0, Qt.ItemDataRole.UserRole)
        with mock.patch.object(self.w, 'reveal_file', return_value=True) as rv:
            next(a for a in m.actions() if a.text() == 'Montrer dans l’Explorateur').trigger()
        rv.assert_called_once_with(path)
        next(a for a in m.actions() if a.text() == '✓ Bon').trigger()
        self.assertEqual(p.verdict_of(cur), self.SL.GOOD)
        m2 = p.results_menu(at, exec_menu=False)
        self.addCleanup(m2.deleteLater)
        self.assertIn('Retirer mon avis', [a.text() for a in m2.actions()])
        self.assertTrue(next(a for a in m2.actions() if a.text() == '✓ Bon').isChecked())
        p.preview.clear()
        self.assertTrue(p.preview_file(cur), 'le fichier lu, son aperçu')
        self.assertFalse(p.preview.pixmap().isNull())
        p.results.setFocus()
        with mock.patch.object(self.w, 'open_path', return_value=True) as op:
            QTest.keyClick(p.results, Qt.Key.Key_Return)
        op.assert_called_once_with(path)
        it = next(p.results.topLevelItem(i) for i in range(n) if p.results.topLevelItem(i).text(1) == 'planche.vdz')
        recs = p.same_folder(it)
        self.assertEqual(sorted(os.path.basename(r['path']) for r in recs), ['etoile.vdz', 'planche.vdz'],
                         'les dessins de son dossier, pas d’ailleurs')
        self.assertEqual(p.results.currentItem().text(1), 'planche.vdz', 'le fichier d’où l’on vient, choisi')
        self.assertTrue(all(p.results.topLevelItem(i).text(0) == '' for i in range(p.results.topLevelItemCount())))
        self.assertIn('2', p.status.text())
        gone = p.results.currentItem()
        os.remove(gone.data(0, Qt.ItemDataRole.UserRole))
        self.assertFalse(p.preview_file(gone), 'disparu : dit')

    def test_narrow_signs_only_and_never_wider(self):
        p = self.SS.ShapeSearchPanel(self.w)
        self.addCleanup(p.deleteLater)
        limit = NARROW_CHARS * p.fontMetrics().averageCharWidth()
        self.assertTrue(p.narrow)
        self.assertEqual([b.text() for b, _s, _l in p.verdict_buttons.values()], ['✓', '✗', '★'])
        self.assertLessEqual(p.minimumSizeHint().width(), limit)
        p.setParent(None)
        p.resize(3 * self.SS.FOLD_PX, 700)
        p.show()
        pump()
        self.assertFalse(p.narrow)
        self.assertEqual([b.text() for b, _s, _l in p.verdict_buttons.values()],
                         ['✓ Bon', '✗ Mauvais', '★ C’est celui-là'])
        p.hide()
        self.assertEqual(len(p.weights), len(self.SI.CRITERIA), 'un poids par critère, les neufs compris')
        p.parts_b.setChecked(False)
        self.assertFalse(p.current_match().parts)

    def test_part_box_drawn_on_the_sketch(self):
        from PySide6.QtGui import QColor
        pm = self.SS.sketch_pixmap([[0, 0, 255, 255]], 100, box=[100, 100, 200, 200])
        img = pm.toImage()
        red = QColor(self.SS.PART_COLOR)
        hits = sum(1 for x in range(100) for y in range(100)
                   if abs(img.pixelColor(x, y).red() - red.red()) < 40 and img.pixelColor(x, y).green() < 90)
        self.assertGreater(hits, 50, 'la pièce encadrée en rouge')
        self.assertIsNone(self.SS.part_box({'part': 3, 'parts': []}))
        self.assertIsNone(self.SS.part_box({'path': 'x'}))


if __name__ == '__main__':
    unittest.main()
