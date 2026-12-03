"""Round rform7 (suite du round 1278, les avis sur les dessins semblables, après relecture) :

- les avis en mémoire ne remplacent le fichier que s'il manque ou est abîmé ; un fichier momentanément illisible
  (antivirus, partage violé pendant l'enregistrement d'une autre fenêtre) : rien d'écrit, erreur dite, changements
  gardés pour le prochain enregistrement ;
- le journal des changements ne garde que le dernier par (recherche, fichier) après le dernier « tout oublié » ;
- les poids appris recalculés dès que les avis changent, même dans le même instant (compteur de version) ;
- l'essai de mémoire du round 1278 ne bâtit plus l'ancien tableau à trois dimensions sur 20 000 signatures.

Seulement des avis fabriqués, dans des dossiers temporaires ; aucune fenêtre."""
import os
import pathlib
import random
import shutil
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rform7.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

BEFORE = 'avant : ni journal réduit ni version des avis'


def mods():
    from vectordrive.core import shape_index as SI
    from vectordrive.core import shape_learn as SL
    if not hasattr(SL, '_compact'):
        raise AssertionError(BEFORE)
    return SI, SL


def tmp(case) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, d, True)
    return d


def shape(*contours):
    return Shape(path=geom.Path(list(contours)), tool=1)


def locked(path):
    """`Path.read_bytes` du fichier `path` en échec comme pendant le remplacement par une autre fenêtre (les autres
    fichiers lus normalement)."""
    real = pathlib.Path.read_bytes

    def read_bytes(self):
        if os.path.normcase(str(self)) == os.path.normcase(str(path)):
            raise PermissionError(13, 'Le processus ne peut pas accéder au fichier', str(path))
        return real(self)
    return mock.patch.object(pathlib.Path, 'read_bytes', read_bytes)


class Base(unittest.TestCase):

    def setUp(self):
        self.SI, self.SL = mods()
        self.path = tmp(self) / 'formes_retours.json'
        P = self.SI.Params()
        self.q = self.SI.signature([shape(geom.circle((0, 0), 10))], P)
        self.q2 = self.SI.signature([shape(geom.rect(0, 0, 80, 30, 3))], P)


class Unreadable(Base):
    """Fichier momentanément illisible : rien d'écrit."""

    def test_locked_file_not_overwritten(self):
        SL, q = self.SL, self.q
        a, b = SL.Learner(self.path), SL.Learner(self.path)
        a.add(q, 'C:/a/x.vdz', SL.GOOD, {'contour': 0.9})
        before = self.path.read_bytes()
        with locked(self.path):
            b.add(q, 'C:/a/y.vdz', SL.BAD, {'contour': 0.2})
            self.assertIn('PermissionError', b.error, 'dit')
            self.assertFalse(b.save())
        self.assertEqual(self.path.read_bytes(), before, 'rien d’écrit par-dessus l’avis de l’autre fenêtre')
        self.assertEqual(b.verdict(q, 'C:/a/y.vdz'), SL.BAD, 'gardé en mémoire')
        self.assertEqual(len(b._journal), 1, 'à rejouer')
        self.assertTrue(b.save(), 'de nouveau lisible : enregistré')
        self.assertEqual(b.error, '')
        fresh = SL.Learner(self.path)
        self.assertEqual(fresh.verdict(q, 'C:/a/x.vdz'), SL.GOOD, 'l’avis de l’autre fenêtre gardé')
        self.assertEqual(fresh.verdict(q, 'C:/a/y.vdz'), SL.BAD)

    def test_locked_at_start_then_merged(self):
        SL, q = self.SL, self.q
        SL.Learner(self.path).add(q, 'C:/a/x.vdz', SL.GOOD, {})
        with locked(self.path):
            c = SL.Learner(self.path)
        self.assertIn('PermissionError', c.error, 'illisible au départ : dit, sans exception')
        self.assertEqual(c.counts()['good'], 0)
        c.add(q, 'C:/a/y.vdz', SL.BAD, {})
        self.assertEqual(c.error, '')
        self.assertEqual(c.verdict(q, 'C:/a/x.vdz'), SL.GOOD, 'relu à l’enregistrement')
        self.assertEqual(SL.Learner(self.path).counts(), {'good': 1, 'bad': 1, 'this': 0, 'queries': 1})

    def test_missing_or_damaged_file_gets_the_verdicts_in_memory(self):
        SL, q = self.SL, self.q
        a = SL.Learner(self.path)
        a.add(q, 'C:/a/x.vdz', SL.GOOD, {})
        self.path.unlink()
        a.add(q, 'C:/a/y.vdz', SL.BAD, {})
        self.assertEqual(SL.Learner(self.path).counts()['good'], 1, 'fichier effacé : les avis en mémoire')
        for damaged in (b'{pas du json', b'\xff\xfe\x00', b'{"version": 99, "items": []}', b'[1, 2]'):
            self.path.write_bytes(damaged)
            a.add(self.q2, 'C:/a/z.vdz', SL.THIS if a.verdict(self.q2, 'C:/a/z.vdz') != SL.THIS else SL.GOOD, {})
            self.assertEqual(a.error, '', damaged)
            self.assertEqual(SL.Learner(self.path).counts()['queries'], 2, damaged)


class Journal(Base):
    """Le journal réduit au dernier changement par (recherche, fichier)."""

    def test_journal_stays_small_while_writing_fails(self):
        SL, q = self.SL, self.q
        L = SL.Learner(self.path)
        L.add(q, 'C:/a/x.vdz', SL.GOOD, {})
        with locked(self.path):
            for i in range(60):
                L.add(q, f'C:/a/{"xyz"[i % 3]}.vdz', (SL.GOOD, SL.BAD, 0, SL.THIS)[i % 4], {'contour': i / 100})
            self.assertEqual(len(L._journal), 3, 'un changement par fichier jugé')
            L.forget()
            L.add(self.q2, 'C:/a/u.vdz', SL.GOOD, {})
            L.add(self.q2, 'C:/a/u.vdz', SL.BAD, {})
            L.add(self.q2, 'C:/a/v.vdz', SL.GOOD, {})
            self.assertEqual([op[0] for op in L._journal], ['clear', 'set', 'set'], 'après le dernier oubli')
        want = sorted((it['key'], it['v']) for it in L.items)
        self.assertTrue(L.save())
        self.assertEqual(sorted((it['key'], it['v']) for it in SL.Learner(self.path).items), want)
        self.assertEqual(L.verdict(self.q2, 'C:/a/u.vdz'), SL.BAD)
        self.assertEqual(L.counts(), {'good': 1, 'bad': 1, 'this': 0, 'queries': 1})

    def test_compacted_journal_replays_the_same(self):
        SL = self.SL
        rnd = random.Random(1207)
        L = SL.Learner(False)
        queries = {'q1': self.q, 'q2': self.q2}
        base = [{'q': 'q1', 'key': f'k{i}', 'file': f'k{i}', 'v': SL.GOOD, 'sims': {}, 'above': [], 'at': i}
                for i in range(5)]
        for _ in range(30):
            journal = []
            for j in range(rnd.randint(1, 25)):
                r = rnd.random()
                q, key = rnd.choice(['q1', 'q2']), f'k{rnd.randint(0, 6)}'
                if r < 0.05:
                    journal.append(('clear',))
                elif r < 0.3:
                    journal.append(('del', q, key))
                else:
                    it = {'q': q, 'key': key, 'file': key, 'v': rnd.choice([SL.GOOD, SL.BAD, SL.THIS]), 'sims': {},
                          'above': [], 'at': 100 + j}
                    journal.append(('set', q, key, it, queries[q]))
            L._journal = journal
            full = L._replay(base, {'q1': self.q})
            L._journal = SL._compact(journal)
            self.assertEqual(L._replay(base, {'q1': self.q}), full, journal)
            self.assertLessEqual(sum(op[0] == 'clear' for op in L._journal), 1)


class Version(Base):
    """Les poids appris recalculés dès que les avis changent."""

    def test_same_instant_change_recomputes(self):
        SL, q = self.SL, self.q
        L = SL.Learner(self.path)
        with mock.patch.object(SL, 'time', types.SimpleNamespace(time=lambda: 1000.0)):   # (même instant)
            L.add(q, 'C:/a/x.vdz', SL.GOOD, {'contour': 0.9, 'moments': 0.2})
            L.add(q, 'C:/a/y.vdz', SL.BAD, {'contour': 0.3, 'moments': 0.8})
            with mock.patch.object(L, 'pairs', wraps=L.pairs) as pairs:
                first = L.multipliers()
                L.add(q, 'C:/a/y.vdz', SL.BAD, {'contour': 0.95, 'moments': 0.1})    # même avis, autres critères
                second = L.multipliers()
                self.assertEqual(pairs.call_count, 2, 'recalculés')
                L.multipliers()
                L.add(q, 'C:/a/absent.vdz', 0)
                L.multipliers()
                self.assertEqual(pairs.call_count, 2, 'rien changé : pas recalculés')
        self.assertNotEqual(first, second)

    def test_verdicts_of_another_window_recompute(self):
        SL, q = self.SL, self.q
        a, b = SL.Learner(self.path), SL.Learner(self.path)
        a.add(q, 'C:/a/x.vdz', SL.GOOD, {'contour': 0.9, 'moments': 0.2})
        with mock.patch.object(a, 'pairs', wraps=a.pairs) as pairs:
            a.multipliers()
            a.save()
            a.multipliers()
            self.assertEqual(pairs.call_count, 1, 'enregistré sans changement : pas recalculés')
            b.add(q, 'C:/a/y.vdz', SL.BAD, {'contour': 0.3, 'moments': 0.8})
            a.save()
            a.multipliers()
            self.assertEqual(pairs.call_count, 2, 'l’avis de l’autre fenêtre repris : recalculés')
        self.assertEqual(a.verdict(q, 'C:/a/y.vdz'), SL.BAD)


class MemoryTest(unittest.TestCase):

    def test_round1278_compares_the_old_formula_on_a_slice(self):
        src = pathlib.Path(__file__).with_name('test_round1278.py')
        if not src.exists():
            self.skipTest('test_round1278 absent')
        text = src.read_text(encoding='utf-8')
        self.assertFalse('old_strokes(SI, ha, H, True)' in text, 'plus sur les 20 000 signatures')
        self.assertTrue('H[:cut]' in text, 'sur une tranche')


if __name__ == '__main__':
    unittest.main()
