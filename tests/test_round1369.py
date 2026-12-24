"""Round « rgel » (demande du 15/12 : « en ciblant les lags de certaines fonctions qui donnent l'impression que vd ne
répond pas et windows propose de kill or wait ») : la sonde des gels (`ui/freeze_probe`), son journal, F10 ›
Performances, et `outils/chasse_gels.py`."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgel.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : aucune sonde des gels (ui/freeze_probe absent)'


def _slow_function(seconds, during=None):
    """Bloque le fil de l'interface (boucle Python : le fil de garde garde la main) ; `during()` appelé à mi-course."""
    t = time.perf_counter()
    done = during is None
    while time.perf_counter() - t < seconds:
        if not done and time.perf_counter() - t > seconds * 0.7:
            done = True
            during()


def fp():
    try:
        from vectordrive.ui import freeze_probe
    except ImportError:
        raise AssertionError(BEFORE)
    return freeze_probe


class ProbeCase(unittest.TestCase):
    def setUp(self):
        self.FP = fp()
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.path = self.dir / 'journaux' / 'gels.jsonl'

    def probe(self, **kw):
        kw = {'sample_s': 0.05, 'beat_ms': 20, 'poll_s': 0.02, 'path': self.path, **kw}
        p = self.FP.Probe(kw.pop('threshold', 0.3), **kw).start()
        self.addCleanup(p.stop)
        p.settle(2.0)
        return p


class TestProbe(ProbeCase):
    def test_freeze_seen_with_stack_and_command(self):
        FP = self.FP
        p = self.probe()
        FP.note_command('Essai lent')
        _slow_function(1.0)
        FP.command_done()
        self.assertTrue(p.settle(5.0))
        self.assertEqual(len(p.freezes), 1)
        rec = p.freezes[-1]
        self.assertGreaterEqual(rec['duree'], 0.8)
        self.assertLess(rec['duree'], 5.0)
        self.assertTrue(rec['fini'])
        self.assertEqual(rec['commande'], 'Essai lent')
        self.assertTrue(rec['commande_en_cours'])
        self.assertEqual(rec['en_cause'][2], '_slow_function')               # la fonction qui bloque
        self.assertEqual(rec['en_cause'][0], 'tests/test_round1369.py')      # sans le chemin du poste
        self.assertGreater(rec['piles_en_cause'], 3)                         # piles relevées pendant le gel
        self.assertNotIn('Users', json.dumps(rec))
        got = FP.read_journal(self.path)                                     # au journal, la dernière version
        self.assertEqual([r['id'] for r in got], [rec['id']])
        self.assertTrue(got[0]['fini'])
        self.assertLessEqual(len(got[0]['piles']), FP.JOURNAL_PILES)          # taille bornée au journal
        self.assertEqual(got[0]['nb_piles'], len(rec['piles']))
        # présent dans toutes les piles prises pendant le gel : la part dite est exactement la leur. Sur un poste
        # chargé, une pile peut encore être prise après le retour de la fonction, avant le battement qui clôt le gel :
        # à la fin seulement, jamais au milieu
        inside = [any(f[2] == '_slow_function' for f in s['pile']) for s in rec['piles']]
        n_in = sum(inside)
        self.assertGreater(n_in, 3)
        self.assertEqual(inside, [True] * n_in + [False] * (len(inside) - n_in))
        share = {f[2]: k for k, f in got[0]['profil']}
        self.assertEqual(share['_slow_function'], n_in / len(inside))
        text = FP.describe(got[0])
        self.assertIn('Essai lent', text)
        self.assertIn('_slow_function', text)
        self.assertIn('Appels les plus présents', text)
        self.assertEqual(FP.spread(list(range(10)), 4), [0, 3, 6, 9])
        self.assertEqual(FP.spread([1, 2], 6), [1, 2])

    def test_written_while_frozen(self):
        """Un programme fermé de force pendant le gel (« Fermer le programme ») : le gel est déjà au journal."""
        FP = self.FP
        self.probe()
        seen = []
        _slow_function(1.2, during=lambda: seen.append(FP.read_journal(self.path)))
        self.assertEqual(len(seen[0]), 1)
        self.assertFalse(seen[0][0]['fini'])                                  # en cours, écrit dès qu'il est vu
        self.assertGreaterEqual(seen[0][0]['duree'], 0.3)

    def test_freeze_seen_by_beat_only(self):
        """La garde arrêtée elle aussi (code natif qui garde le GIL) : le battement voit l'écart, le gel est écrit
        sans pile."""
        FP = self.FP
        p = FP.Probe(0.3, path=self.path)                                      # sans fil : pas à pas
        FP.note_command('Natif')
        self.addCleanup(FP.command_done)
        now = time.monotonic()
        p._last = now - 1.0
        p._cpu_beat = p._prev_cpu = time.process_time() - 1.0                 # le processus calculait
        p._beat()
        p._check(now - 1.0)                                                    # la garde arrêtée elle aussi
        rec = p.freezes[-1]
        self.assertAlmostEqual(rec['duree'], 1.0, delta=0.2)
        self.assertEqual((rec['piles'], rec['en_cause'], rec['commande']), ([], None, 'Natif'))
        self.assertAlmostEqual(rec['gil'], 1.0, delta=0.2)
        text = FP.describe(rec)
        self.assertIn('Aucune pile relevée', text)
        self.assertIn('Calcul natif', text)
        self.assertEqual(FP.read_journal(self.path)[-1]['id'], rec['id'])
        p._beat()                                                              # battement suivant : rien de plus
        p._check(time.monotonic())
        self.assertEqual(len(p.freezes), 1)

    def test_freeze_at_threshold_not_native(self):
        """Relecture : un gel juste au-delà du seuil, fini entre deux passages de la garde (qui tournait), était dit
        « calcul natif »."""
        FP = self.FP
        p = FP.Probe(0.3, path=self.path)
        p._last = time.monotonic() - 0.4
        p._beat()
        p._check(time.monotonic() - p.poll_s)                                  # la garde à l'heure
        rec = p.freezes[-1]
        self.assertEqual(rec['gil'], 0.0)
        self.assertNotIn('Calcul natif', FP.describe(rec))

    def test_suspension_is_not_a_freeze(self):
        """Relecture : poste en veille ou processus suspendu 6 s (la garde arrêtée tout ce temps, aucun calcul du
        processus) : pas un gel, quel que soit l'ordre du battement et de la garde au réveil."""
        FP = self.FP
        for beat_first in (False, True):
            p = FP.Probe(2.0, path=self.path)
            now = time.monotonic()
            p._last = now - 6.0
            p._cpu_beat = p._prev_cpu = time.process_time()                    # rien calculé pendant
            if beat_first:
                p._beat()
            p._check(now - 6.0)
            p._beat()
            p._check(time.monotonic())
            p._check(time.monotonic())
            self.assertEqual(list(p.freezes), [], beat_first)
            self.assertIsNone(p.current)
            self.assertEqual(p.suspensions, 1)
        self.assertFalse(self.path.exists())
        p = FP.Probe(2.0, path=self.path)                                      # même écart, mais le processus
        now = time.monotonic()                                                 # calculait : un vrai gel (natif)
        p._last = now - 6.0
        p._cpu_beat = p._prev_cpu = time.process_time() - 6.0
        p._beat()
        p._check(now - 6.0)
        self.assertEqual(len(p.freezes), 1)
        self.assertGreater(p.freezes[-1]['gil'], 5.0)

    def test_stops_on_about_to_quit(self):
        """Relecture : la fermeture lente hors de la boucle d'événements était notée comme un gel ; la sonde s'arrête
        à `aboutToQuit`."""
        from PySide6.QtCore import SIGNAL
        FP = self.FP
        n0 = app.receivers(SIGNAL('aboutToQuit()'))
        p = FP.Probe(0.3, path=self.path).start()
        self.addCleanup(p.stop)
        self.assertEqual(app.receivers(SIGNAL('aboutToQuit()')), n0 + 1)
        p._quit()                                                              # ce que fait aboutToQuit
        self.assertFalse(p.running())
        self.assertEqual(app.receivers(SIGNAL('aboutToQuit()')), n0)
        _slow_function(0.6)                                                    # « nettoyage » après : rien
        app.processEvents()
        self.assertEqual(list(p.freezes), [])

    def test_long_freeze_rewrites_spaced(self):
        """Un long gel est réécrit à 5 s, 15 s, 35 s… (avant : toutes les 5 s, le journal se remplissait)."""
        FP = self.FP
        p = FP.Probe(0.3, path=self.path)
        now = time.monotonic()
        p._last = now - 1.0
        p._check(now - p.poll_s)                                               # vu : écrit une fois
        cur = p.current
        lines = lambda: len(self.path.read_text(encoding='utf-8').splitlines())   # noqa: E731
        self.assertEqual(lines(), 1)
        for back, wait, n in ((5.1, 10.0, 2), (1.0, 10.0, 2), (10.1, 20.0, 3)):
            cur['_written'] = time.monotonic() - back
            p._check(time.monotonic() - p.poll_s)
            self.assertEqual((cur['_wait'], lines()), (wait, n))

    def test_stack_without_linecache(self):
        """Relecture : `StackSummary.extract` appelait `linecache.checkcache` (des os.stat) ; la pile se lit dans les
        cadres."""
        import threading
        FP = self.FP
        with mock.patch('linecache.checkcache') as cc, mock.patch('linecache.getline') as gl, \
                mock.patch('os.stat', side_effect=AssertionError('os.stat')):
            st = FP.stack_of(threading.get_ident())
        cc.assert_not_called()
        gl.assert_not_called()
        self.assertEqual(st[-1][2], 'stack_of')
        self.assertEqual(st[-2][:1] + st[-2][2:], ['tests/test_round1369.py', 'test_stack_without_linecache'])

    def test_ui_alive_is_not_a_freeze(self):
        """Un calcul dans un fil de travail (`progress.run`) et une attente ordinaire : aucun gel."""
        from vectordrive.ui import progress
        p = self.probe()
        self.assertEqual(progress.run(None, 'essai', time.sleep, 0.9), None)
        t = time.monotonic()
        while time.monotonic() - t < 0.5:
            app.processEvents()
            time.sleep(0.01)
        p.settle(2.0)
        self.assertEqual(list(p.freezes), [])
        self.assertFalse(self.path.exists())

    def test_rotation_bounded_and_clear(self):
        FP = self.FP
        with mock.patch.object(FP, 'MAX_BYTES', 2000):
            for k in range(100):
                self.assertTrue(FP.append({'id': f'g{k}', 'duree': 3.0, 'piles': [], 'quand': '2026-12-15T10:00:00'},
                                          self.path))
        old = self.path.with_name('gels.1.jsonl')
        self.assertTrue(old.exists())
        self.assertLess(self.path.stat().st_size + old.stat().st_size, 2 * 2000 + 400)
        got = FP.read_journal(self.path)
        self.assertEqual(got[-1]['id'], 'g99')                                # le plus récent en dernier
        self.assertNotIn('g0', [r['id'] for r in got])                        # les plus anciens oubliés
        self.path.write_text(self.path.read_text(encoding='utf-8') + 'abîmé\n', encoding='utf-8')
        self.assertEqual(FP.read_journal(self.path)[-1]['id'], 'g99')         # ligne illisible ignorée
        FP.clear_journal(self.path)
        self.assertFalse(self.path.exists() or old.exists())
        self.assertEqual(FP.read_journal(self.path), [])

    def test_culprit_bottleneck_worker(self):
        FP = self.FP
        a = ['vectordrive/ui/mainwin/commands.py', 10, '_run_command']
        b = ['vectordrive/ui/window.py', 20, 'set_theme']
        c1 = ['vectordrive/ui/fullclose.py', 30, 'eventFilter']
        c2 = ['vectordrive/ui/canvas.py', 40, 'paintEvent']
        q = ['shapely/set_operations.py', 50, 'union']
        samples = [{'pile': [a, b, c1]}, {'pile': [a, b, c2, q]}, {'pile': [a, b, c1]}]
        self.assertEqual(FP.culprit([a, b, c2, q]), c2)                       # le plus profond de VectorDrive
        self.assertEqual(FP.culprit([q]), q)
        self.assertEqual(FP.entry([q, a, b]), a)
        w, n, th = FP.worst(samples)
        self.assertEqual((w, n, th), (c1, 2, ''))
        self.assertEqual(FP.bottleneck(samples), b)                           # présent dans toutes les piles
        prof = FP.profile(samples)
        self.assertEqual(sorted(prof[:2]), [(1.0, a), (1.0, b)])               # temps inclusif
        self.assertIn((2 / 3, c1), prof)
        self.assertNotIn(q, [f for _s, f in prof])                             # VectorDrive seulement
        wait = ['vectordrive/ui/progress.py', 175, 'run']
        work = ['vectordrive/core/pathops.py', 162, '_to_shapely']
        s = {'pile': [a, wait], 'fils': {'vd-calcul-Décaler': [['threading.py', 1, 'run'], work]}}
        self.assertEqual(FP.sample_culprit(s), (work, 'vd-calcul-Décaler'))   # l'interface attend : le calcul
        self.assertEqual(FP.worst([s, s])[2], 'vd-calcul-Décaler')
        self.assertEqual(FP.worst([]), (None, 0, ''))
        self.assertIsNone(FP.bottleneck([]))

    def test_short_file(self):
        FP = self.FP
        self.assertEqual(FP.short_file(r'C:\Users\x\VD\vectordrive\ui\canvas.py'), 'vectordrive/ui/canvas.py')
        self.assertEqual(FP.short_file(r'C:\Users\x\Python\Lib\site-packages\shapely\ops.py'), 'shapely/ops.py')
        self.assertEqual(FP.short_file(r'C:\Users\x\Python\Lib\threading.py'), 'threading.py')

    def test_env_keeps_it_off(self):
        FP = self.FP
        self.addCleanup(FP.stop)
        with mock.patch.dict(os.environ, {FP.ENV: '0'}):
            self.assertFalse(FP.apply(True))
            self.assertIsNone(FP.active())
        with mock.patch.dict(os.environ, {FP.ENV: '1'}):
            self.assertTrue(FP.apply(True))
            first = FP.active()
            self.assertTrue(FP.apply(True))
            self.assertIs(FP.active(), first)                                  # une seule, gardée
            self.assertFalse(FP.apply(False))
            self.assertFalse(first.running())


class TestWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.FP = fp()
        from vectordrive.ui.main_window import MainWindow
        with mock.patch.dict(os.environ, {cls.FP.ENV: '1'}):
            cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.FP.stop()
        cls.w.close()
        cls.w.deleteLater()

    def test_option_on_by_default_and_applied(self):
        from vectordrive.ui import options
        FP = self.FP
        self.assertTrue(options.BY_KEY['perf/sonde_gels'].default)
        self.assertIn('perf/sonde_gels', [o.key for o in dict(options.SPEC)['Performances']])
        w = self.w
        with mock.patch.dict(os.environ, {FP.ENV: '1'}):
            w.apply_options()
            self.assertIsNotNone(FP.active())                                  # active d'office
            try:
                w.settings.setValue('perf/sonde_gels', False)
                w.apply_options()
                self.assertIsNone(FP.active())
            finally:
                w.settings.remove('perf/sonde_gels')
            w.apply_options()
            self.assertIsNotNone(FP.active())

    def test_no_command_left_running_at_startup(self):
        """Relecture : les bascules cochées au démarrage (« Origine »…) restaient « en cours » ; chaque gel suivant
        leur était attribué."""
        self.assertEqual(self.FP._running, [])
        self.assertFalse(self.FP.current_command()[2])

    def _action(self, key, slot, checkable):
        w = self.w
        a = w._act(key, key, slot, checkable=checkable)

        def drop():
            w.removeAction(a)
            w.A.pop(key, None)
        self.addCleanup(drop)
        return a

    def test_command_noted(self):
        FP = self.FP
        w = self.w
        w.A['select_all'].trigger()
        self.assertEqual(FP.current_command()[:1], (w._last_cmd[0],))
        self.assertFalse(FP.current_command()[2])                              # finie
        seen = []
        a = self._action('essai_gel', lambda: seen.append(FP.current_command()), False)
        inner = self._action('essai_gel_dedans', lambda: seen.append(FP.current_command()), False)
        outer = self._action('essai_gel_dehors', lambda: (inner.trigger(), seen.append(FP.current_command())), False)
        a.trigger()
        self.assertEqual(seen[-1], ('essai_gel', seen[-1][1], True))           # en cours pendant la commande
        self.assertEqual(FP._running, [])
        outer.trigger()                                                        # imbriquées : la plus intérieure,
        self.assertEqual([s[0] for s in seen[-2:]], ['essai_gel_dedans', 'essai_gel_dehors'])   # puis celle d'avant
        self.assertTrue(seen[-1][2])
        self.assertEqual(FP._running, [])

    def test_toggled_command_finished(self):
        """Une bascule (toggled → `_toggled_command`) finit aussi : jamais « en cours » après."""
        FP = self.FP
        seen = []
        t = self._action('essai_gel_bascule', lambda on: seen.append((on, FP.current_command())), True)
        t.setChecked(True)
        t.setChecked(False)
        self.assertEqual([(on, c[0], c[2]) for on, c in seen],
                         [(True, 'essai_gel_bascule', True), (False, 'essai_gel_bascule', True)])
        self.assertEqual(FP._running, [])
        self.assertEqual(FP.current_command()[:1] + FP.current_command()[2:], ('essai_gel_bascule', False))

    def test_refused_command_finished(self):
        """Refusée (onglet tenu par l'assistant) : finie quand même."""
        FP = self.FP
        w = self.w
        ran = []
        a = self._action('essai_gel_refus', lambda: ran.append(1), False)
        with mock.patch.object(type(w), 'agent_tab_locked', lambda self: True), \
                mock.patch.object(type(w), '_lock_free', lambda self, act: False), \
                mock.patch.object(type(w), '_agent_refused', lambda self: None):
            a.trigger()
        self.assertEqual(ran, [])
        self.assertEqual(FP._running, [])
        self.assertFalse(FP.current_command()[2])

    def test_f10_button_and_journal_window(self):
        FP = self.FP
        w = self.w
        path = FP.journal_path()
        self.assertTrue(str(path).startswith(os.environ['LOCALAPPDATA']))     # dossier des données (essais : isolé)
        self.addCleanup(FP.clear_journal)
        FP.stop()                                                              # rien d'autre au journal que l'essai
        dlg = w.options_dialog(exec_dialog=False, page='Performances')
        self.assertTrue(hasattr(dlg, 'freeze_button'))
        with mock.patch.object(type(w), 'freeze_journal_dialog') as opened:
            dlg.freeze_button.click()
        opened.assert_called_once_with()
        dlg.deleteLater()
        FP.clear_journal()
        j = w.freeze_journal_dialog(exec_dialog=False)
        self.assertIn('Aucun gel', j.text.toPlainText())
        FP.append({'id': 'x1', 'quand': '2026-12-15T10:00:00', 'duree': 3.4, 'fini': True, 'commande': 'Combiner',
                   'commande_en_cours': True, 'en_cause': ['vectordrive/core/combine.py', 12, 'combine'],
                   'entree': ['vectordrive/ui/mainwin/shapes.py', 3, 'combine_items'], 'gil': 0.0,
                   'piles': [{'t': 2.0, 'pile': [['vectordrive/ui/mainwin/shapes.py', 3, 'combine_items'],
                                                 ['vectordrive/core/combine.py', 12, 'combine']]}]})
        j.deleteLater()
        j = w.freeze_journal_dialog(exec_dialog=False)
        text = j.text.toPlainText()
        for part in ('3,4 s', 'Combiner', 'vectordrive/core/combine.py', 'combine_items'):
            self.assertIn(part, text)
        j.copy_button.click()
        self.assertEqual(QApplication.clipboard().text(), text)               # Copier : pour un rapport
        j.clear_button.click()
        self.assertFalse(path.exists())
        self.assertIn('Aucun gel', j.text.toPlainText())
        j.deleteLater()


class TestHunt(unittest.TestCase):
    def test_report_ranking(self):
        fp()
        sys.path.insert(0, str(ROOT / 'outils'))
        self.addCleanup(sys.path.remove, str(ROOT / 'outils'))
        import chasse_gels as CG
        top = ['vectordrive/ui/mainwin/contours.py', 513, 'select_all']
        paint = ['vectordrive/ui/canvas.py', 885, '_paint_scene']
        slow = {'duree': 2.5, 'en_cause': paint, 'fil_en_cause': '', 'goulot': None, 'entree': top,
                'piles': [{'pile': [top, paint]}, {'pile': [top]}]}
        work = {'duree': 0.4, 'en_cause': ['vectordrive/core/pathops.py', 162, '_to_shapely'],
                'fil_en_cause': 'vd-calcul-Décaler', 'goulot': None, 'entree': None}
        res = [{'scenario': 'decaler', 'blocage': 0.4, 'total': 9.0, 'erreur': '', 'gels': [work]},
               {'scenario': 'tout', 'blocage': 2.5, 'total': 2.5, 'erreur': '', 'gels': [slow]},
               {'scenario': 'rien', 'blocage': 0.0, 'total': 0.1, 'erreur': '', 'gels': []}]
        rk = CG.ranking(res)
        self.assertEqual([d['fonction'] for d in rk], ['_paint_scene', '_to_shapely'])
        self.assertTrue(rk[1]['fil'])
        args = mock.Mock(seuil=0.25, battement=25, echelle=1.0, objets=100, fois=1, profil=1.0)
        text = CG.report(res, args)
        rows = [line for line in text.splitlines() if line.startswith('| ')]
        self.assertTrue(rows[1].startswith('| tout | 2.50'))                  # le pire d'abord
        self.assertIn('(fil vd-calcul-Décaler)', text)
        self.assertIn('- 100 % `vectordrive/ui/mainwin/contours.py:513` select_all()', text)   # profil (≥ 1 s)
        self.assertIn('-  50 % `vectordrive/ui/canvas.py:885` _paint_scene()', text)
        self.assertNotIn('« decaler »', text)                                  # 0,4 s : pas de profil

    def test_hunt_runs(self):
        """L'outil lui-même, hors écran, à petite échelle : il rend son classement (JSON et Markdown)."""
        fp()
        out = pathlib.Path(tempfile.mkdtemp())
        env = dict(os.environ, PYTHONIOENCODING='utf-8', QT_QPA_PLATFORM='offscreen')
        r = subprocess.run([sys.executable, str(ROOT / 'outils' / 'chasse_gels.py'), '--scenarios',
                            'tout_selectionner,combiner', '--objets', '400', '--sortie', str(out)],
                           cwd=str(ROOT), env=env, capture_output=True, timeout=150, encoding='utf-8',
                           errors='replace')
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        data = json.loads((out / 'chasse_gels.json').read_text(encoding='utf-8'))
        self.assertEqual([d['scenario'] for d in data], ['tout_selectionner', 'combiner'])
        self.assertTrue(all(d['erreur'] == '' for d in data), data)
        self.assertIn('| Fonction en cause |', (out / 'chasse_gels.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
