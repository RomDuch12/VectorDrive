"""Round rgeldem2 (demande du 15/12 : « invest debug improve en autonomy jusqu'à 18h, en ciblant les lags de certaines
fonctions qui donnent l'impression que vd ne répond pas et windows propose de kill or wait ») : la session rouverte au
lancement, fenêtre montrée, ne fige plus la fenêtre — l'onglet actif d'abord, puis les autres un par un, chaque dessin
lu dans un fil de travail, la boucle d'événements tournant entre deux ; rien de perdu ni de réordonné. Dessins
fabriqués ici, sessions dans des dossiers temporaires."""
import gc
import json
import os
import pathlib
import shutil
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgeldem2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ.setdefault('VECTORDRIVE_CLOSED_TABS', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QElapsedTimer, QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import geom, memory  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : la session rouverte d’un seul tenant, fenêtre montrée et figée (8 onglets de 20 000 objets : 6,8 s)'


def squares(n, x0=0.0):
    return [Shape(path=geom.Path([geom.rect(x0 + (i % 50) * 12.0, (i // 50) * 12.0, 8, 6)]), tool=1 + i % 3)
            for i in range(n)]


def calm() -> bool:
    """Pas de calcul suivi en cours (`progress.run` : l'utilisateur n'a pas la main pendant ce temps)."""
    from vectordrive.ui import progress
    return not progress.busy()


def window():
    from vectordrive.ui.main_window import MainWindow
    return MainWindow()


def dispose(w):
    """Fermée sans rien écrire ni rien demander."""
    for t in w.docs:
        t.modified = False
    w.modified = False
    w.session_dir = None
    w._keeps_closed = lambda: False                                     # ni garder ses onglets « à rouvrir » (1483)
    w.close()
    w.deleteLater()
    app.processEvents()


def fill(w, n, x0=0.0):
    w.push_undo('essai')
    for s in squares(n, x0):
        w.canvas.doc.add(s)
    w.canvas.invalidate()
    w._on_doc_changed()


def build(tmp: pathlib.Path, per_tab: int = 30, tabs: int = 6, extras: bool = True) -> pathlib.Path:
    """Une session : `tabs` onglets dessinés (gardés dans la session) ; avec `extras` : un fichier intact du disque
    (rouvert par `open_path`), un fichier effacé depuis (introuvable), un onglet nommé, un épinglé, des parcours sur
    un onglet de derrière et sur l'onglet actif (l'avant-dernier), des vues différentes."""
    from vectordrive.cam.model import Move, Toolpath
    from vectordrive.io import registry
    from vectordrive.ui import session
    folder = tmp / 'session'
    w = window()
    assert w.start_session(folder)
    disk, gone = tmp / 'disque.vdz', tmp / 'efface.vdz'
    if extras:
        for p, n in ((disk, 7), (gone, 3)):
            registry.save_document(Document(layers=[Layer(name='pièce', items=squares(n))]), str(p))
    for k in range(tabs):
        if extras and k == 1:
            assert w.open_path(str(disk))                                   # intact : rouvert de son fichier
            continue
        if extras and k == 3:
            assert w.open_path(str(gone))
            continue
        if k:
            w.new_document()
        fill(w, per_tab + k, x0=k * 5.0)
        w.canvas.scale, w.canvas.ox, w.canvas.oy = 1.0 + k / 4, 10.0 * k, -3.0 * k
        if extras and k in (2, tabs - 2):
            tp = Toolpath('op', 'outil', [Move('rapid', 0, 0, 5), Move('feed', 10 + k, 0, -0.1)], name=f'essai {k}')
            w.cam_panel.display([tp])
    if extras:
        w.switch_tab(0)
        w.rename_tab(name='Nommé')
        w.switch_tab(4)
        w.pin_tab()                                                         # passe à gauche
        k = next(i for i, t in enumerate(w.docs) if t.toolpaths and not t.pinned)
        w.switch_tab(k)                                                     # l'onglet actif, pas le premier
    session.save(w, folder)
    dispose(w)
    if extras:
        gone.unlink()
    return folder


def copy(folder: pathlib.Path) -> pathlib.Path:
    """Chaque reprise sur sa copie : aucune n'écrit dans celle d'une autre."""
    dst = pathlib.Path(tempfile.mkdtemp()) / 'session'
    shutil.copytree(folder, dst, ignore=shutil.ignore_patterns('*.lock'))
    return dst


def describe(w) -> tuple:
    """Tout ce que la reprise rend : onglets dans l'ordre (nom, épingle, fichier, modifié, vue, parcours, ce qu'on
    savait de leur calcul, objets), onglet affiché, ruban, titre, message."""
    w._store_current()
    tabs = []
    for t in w.docs:
        tabs.append((t.title, t.pinned, t.path and pathlib.Path(t.path).name, bool(t.modified),
                     t.view and tuple(round(v, 6) for v in t.view), [tp.name for tp in t.toolpaths],
                     json.dumps(w.cam_panel.memo_of(t.doc), sort_keys=True, default=str),
                     sum(1 for _ in t.doc.iter_leaves()),
                     pathlib.Path(getattr(t.doc, 'source_path', '') or '').name))
    r = w.ribbon
    return tabs, w.doc_index, r.tabText(r.currentIndex()), w.windowTitle(), w.statusBar().currentMessage()


class Beat:
    """Minuteur de 15 ms : ses retards (le plus long blocage du fil de l'interface) ; `on` appelé à chaque coup."""

    def __init__(self, on=None):
        self.on, self.n, self.gaps = on, 0, []
        self.clock = QElapsedTimer()
        self.timer = QTimer()
        self.timer.setInterval(15)
        self.timer.timeout.connect(self.tick)

    def tick(self):
        self.gaps.append(self.clock.restart() / 1000)
        self.n += 1
        if self.on is not None:
            self.on()

    def __enter__(self):
        self.clock.start()
        self.timer.start()
        return self

    def __exit__(self, *exc):
        self.timer.stop()
        self.gaps.append(self.clock.elapsed() / 1000)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.folder = build(cls.tmp)
        w = window()                                                        # la référence : d'un tenant, fenêtre
        assert w.start_session(copy(cls.folder))                            # cachée (essais, mise à jour : comme
        cls.count = w.restore_session()                                     # avant)
        cls.ref = describe(w)
        dispose(w)

    def shown(self, folder=None):
        """Une fenêtre montrée (le lanceur), sur une copie de la session."""
        w = window()
        self.addCleanup(lambda: dispose(w) if not getattr(w, '_disposed', False) else None)
        self.assertTrue(w.start_session(copy(folder or self.folder)))
        w.show()
        app.processEvents()
        return w


class Reopened(Base):
    def test_same_tabs_active_first_loop_turning(self):
        """Fenêtre montrée : mêmes onglets que d'un tenant (ordre, actif, épinglé, noms, fichiers, vues, parcours et
        leur calcul, introuvable dit), l'onglet actif lu le premier, la boucle d'événements tournant entre deux."""
        from vectordrive.io import registry
        self.assertEqual(self.count, 5)                                     # 6 onglets, un fichier effacé
        self.assertIn('efface.vdz', self.ref[4])
        w = self.shown()
        index = json.loads((w.session_dir / 'session.json').read_text(encoding='utf-8'))
        active = next(e['file'] for e in index['docs'] if e.get('current'))
        self.assertNotEqual(active, index['docs'][0]['file'])               # pas le premier : l'ordre se voit
        reads, real = [], registry.open_document

        def spy(path, *a, **k):
            reads.append(pathlib.Path(path).name)
            return real(path, *a, **k)
        with mock.patch.object(registry, 'open_document', spy), Beat() as beat:
            got = w.restore_session()
        self.assertEqual(got, self.count)
        self.assertEqual(reads[0], active, BEFORE)                          # l'onglet actif d'abord
        self.assertGreaterEqual(beat.n, 5, BEFORE)                          # la boucle a tourné entre les onglets
        self.assertEqual(describe(w), self.ref)

    def test_user_work_kept_while_reopening(self):
        """Pendant la reprise, l'utilisateur travaille dans l'onglet actif (sélection) puis prend un autre onglet
        rouvert : sa sélection a tenu tant qu'il y était, l'onglet qu'il a pris reste devant à la fin."""
        w = self.shown()
        inside, seen = [True], {}

        def on():
            if not inside[0] or not calm():
                return
            mine = [t for t in w.docs if not t.pristine()]
            if 'sel' not in seen and mine:
                items = list(w.canvas.doc.iter_leaves())[:3]
                w.canvas.select(items)
                seen['sel'], seen['tab'] = [id(x) for x in items], w.docs[w.doc_index]
            elif 'sel' in seen and 'kept' not in seen and len(mine) >= 4:
                seen['kept'] = [id(x) for x in w.canvas.selection]          # après le fichier rouvert par open_path
                k = next(i for i, t in enumerate(w.docs) if t is not seen['tab'] and not t.pristine())
                w.switch_tab(k)
                seen['picked'] = w.docs[k]
        with Beat(on):
            n = w.restore_session()
            inside[0] = False
        self.assertIn('picked', seen, BEFORE)                               # avant : rien entre deux onglets
        self.assertEqual(seen['kept'], seen['sel'])
        self.assertEqual(n, self.count)
        self.assertIs(w.docs[w.doc_index], seen['picked'])                  # pas ramené de force sur l'actif
        self.assertEqual(describe(w)[0], self.ref[0])                       # même ordre, mêmes onglets

    def test_session_not_written_half_way(self):
        """Sauvegarde de fond pendant la reprise : sautée ; la session enregistrée pendant la reprise (mise à jour…) :
        la reprise finie d'abord — jamais les dessins d'onglets pas encore rouverts effacés du dossier."""
        from vectordrive.ui import session
        w = self.shown()
        files = sorted(p.name for p in w.session_dir.glob('dessin_*.vdz'))
        inside, seen = [True], {}

        def on():
            if inside[0] and calm() and 'saved' not in seen and any(not t.pristine() for t in w.docs):
                seen['before'] = sum(not t.pristine() for t in w.docs)
                w._autosave_session(wait=True)
                seen['after_autosave'] = sorted(p.name for p in w.session_dir.glob('dessin_*.vdz'))
                w.save_session()
                seen['saved'] = sum(not t.pristine() for t in w.docs)
        with Beat(on):
            n = w.restore_session()
            inside[0] = False
        self.assertIn('saved', seen, BEFORE)
        self.assertLess(seen['before'], self.count)                         # en pleine reprise
        self.assertEqual(seen['after_autosave'], files)                     # rien d'effacé
        self.assertEqual(seen['saved'], self.count)                         # finie avant d'écrire
        self.assertEqual(n, self.count)
        self.assertEqual(len(session.load_index(w.session_dir)['docs']), self.count)
        self.assertEqual(describe(w)[0], self.ref[0])

    def test_closed_while_reopening_closes_after(self):
        """La fenêtre fermée pendant la reprise : fermée juste après, la session entière gardée."""
        from vectordrive.ui import session
        w = self.shown()
        folder = w.session_dir
        inside, seen = [True], {}

        def on():
            if inside[0] and calm() and 'closed' not in seen and any(not t.pristine() for t in w.docs):
                seen['closed'] = w.close()
                seen['visible'] = w.isVisible()
        with Beat(on):
            n = w.restore_session()
            inside[0] = False
        self.assertIn('closed', seen, BEFORE)
        self.assertTrue(seen['visible'])                                    # pas pendant la reprise
        self.assertEqual(n, self.count)
        end = time.monotonic() + 5
        while w.isVisible() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        self.assertFalse(w.isVisible())                                     # … juste après
        index = session.load_index(folder)
        self.assertEqual([e.get('title') or '' for e in index['docs']], [t[0] for t in self.ref[0]])
        w._disposed = True


def guard(w, seconds=30):
    """Une reprise qui ne finirait pas : sa boucle arrêtée au bout de `seconds` (l'essai échoue au lieu de pendre)."""
    def stop():
        job = getattr(w, '_reopening', None)
        loop = getattr(job, 'loop', None)
        if loop is not None:
            stuck.append(True)
            loop.quit()
    stuck = []
    QTimer.singleShot(seconds * 1000, w, stop)
    return stuck


class Damaged(Base):
    def test_damaged_toolpaths_file(self):
        """Le fichier des parcours d'un onglet de derrière abîmé (gzip/zlib) : l'onglet revient sans ses parcours, la
        reprise finit, rien d'autre ne change (avant : le fil de lecture mourait, la reprise ne finissait jamais)."""
        import gzip
        f = copy(self.folder)
        index = json.loads((f / 'session.json').read_text(encoding='utf-8'))
        k, e = next((k, e) for k, e in enumerate(index['docs']) if e.get('paths') and not e.get('current'))
        good = gzip.compress(os.urandom(64) + b'x' * 4000)
        (f / e['paths']).write_bytes(good[:10] + b'\x07' + good[11:])     # zlib.error, pas une OSError
        w = self.shown(f)
        stuck = guard(w)
        n = w.restore_session()
        self.assertFalse(stuck, BEFORE)
        self.assertEqual(n, self.count)
        got = describe(w)[0]
        self.assertEqual(got[k][5], [])                                     # sans ses parcours
        self.assertEqual([t[:5] for t in got], [t[:5] for t in self.ref[0]])
        self.assertTrue(memory.collecting())

    def test_unexpected_error_in_reading_thread(self):
        """Une erreur imprévue dans le fil de lecture : le dessin est dit introuvable, les autres reviennent, la reprise
        finit."""
        from vectordrive.ui import session
        import threading
        index = json.loads((self.folder / 'session.json').read_text(encoding='utf-8'))
        bad = next(e['file'] for e in index['docs'] if e.get('file') and not e.get('current'))
        real = session.Reopen.read

        def read(job, e):
            if e.get('file') == bad and threading.current_thread().name == 'session':
                raise MemoryError('essai')                                  # pas une Exception ordinaire
            return real(job, e)
        w = self.shown()
        stuck = guard(w)
        with mock.patch.object(session.Reopen, 'read', read):
            n = w.restore_session()
        self.assertFalse(stuck, BEFORE)
        self.assertEqual(n, self.count - 1)
        self.assertIn(bad, w.statusBar().currentMessage())
        self.assertIsNone(getattr(w, '_reopening', None))

    def test_tab_closed_with_a_question_during_reopening(self):
        """Un onglet fermé pendant la reprise, avec sa question (boucle d'événements de la fenêtre de question) : c'est
        bien lui qui se ferme — les onglets ne bougent pas pendant la question (avant : un autre onglet, épinglé ou
        modifié, supprimé sans question)."""
        w = self.shown()
        w.settings.setValue('options/garder_onglets', False)
        self.addCleanup(lambda: w.settings.remove('options/garder_onglets'))
        seen = {}

        def ask(tab, answer=None):
            loop = QEventLoop()                                             # comme QMessageBox.exec
            QTimer.singleShot(700, loop.quit)
            loop.exec()
            seen['asked'] = tab
            return 'discard'
        w._ask_save = ask

        def on():
            if 'target' in seen or not calm() or not any(not t.pristine() for t in w.docs):
                return
            if getattr(w, '_reopening', None) is None:
                return
            seen['target'] = w.docs[w.doc_index]
            seen['ok'] = w.close_tab()
        with Beat(on):
            n = w.restore_session()
        self.assertIn('target', seen)
        self.assertTrue(seen['ok'])
        self.assertIs(seen['asked'], seen['target'])
        self.assertFalse(any(t is seen['target'] for t in w.docs), BEFORE)  # celui-là, fermé
        self.assertEqual(n, self.count)
        names = [t[0] or t[2] for t in describe(w)[0]]
        ref = [t[0] or t[2] for t in self.ref[0]]
        self.assertEqual(len(names), len(ref) - 1)
        self.assertIn('Nommé', names)                                       # les autres sont tous là
        self.assertIn('disque.vdz', names)
        self.assertEqual(sum(t.pinned for t in w.docs), 1)

    def test_startup_timers_wait_for_the_end(self):
        """Ce que le démarrage lance de lui-même (nouveautés, recherche de mise à jour) attend la fin de la reprise."""
        w = self.shown()
        calls, inside = [], [True]

        def on():
            if inside[0] and 'asked' not in calls and getattr(w, '_reopening', None) is not None:
                calls.append('asked')
                w._after_reopening(lambda: calls.append(('ran', inside[0])))
        with Beat(on):
            w.restore_session()
            inside[0] = False
            end = time.monotonic() + 3
            while len(calls) < 2 and time.monotonic() < end:
                app.processEvents()
        self.assertEqual(calls, ['asked', ('ran', False)])


class Slow(Base):
    """Une lecture plus longue que le délai de garde : l'entrée n'est jamais perdue (avant : dite introuvable, retirée
    de la session à la sauvegarde suivante, son fichier écrasé par la renumérotation des dessins)."""

    def slow_reader(self, seconds=2.5):
        """Le premier dessin gardé (pas l'actif) lu lentement dans le fil de lecture ; rend son entrée."""
        import threading
        from vectordrive.io import registry
        index = json.loads((self.folder / 'session.json').read_text(encoding='utf-8'))
        e = next(e for e in index['docs'] if e.get('file') and not e.get('current'))
        real = registry.open_document

        def slow(path, *a, **k):
            if pathlib.Path(path).name == e['file'] and threading.current_thread().name == 'session':
                time.sleep(seconds)
            return real(path, *a, **k)
        self.enterContext(mock.patch.object(registry, 'open_document', slow))
        return index, e

    def entries(self, w):
        return json.loads((w.session_dir / 'session.json').read_text(encoding='utf-8'))['docs']

    def test_slow_read_kept_then_placed(self):
        from vectordrive.ui import session
        index, slow = self.slow_reader()
        self.enterContext(mock.patch.object(session.Reopen, 'GUARD_S', 0.5))
        w = self.shown()
        before = (w.session_dir / slow['file']).read_bytes()
        n = w.restore_session()
        self.assertEqual(n, self.count - 1)                                 # l'un attend encore
        self.assertIn('encore en lecture', w.statusBar().currentMessage(), BEFORE)
        w._autosave_session(wait=True)
        got = self.entries(w)
        kept = [e for e in got if e.get('file') == slow['file']]
        self.assertEqual(len(kept), 1, BEFORE)                              # son entrée gardée telle quelle
        self.assertEqual({k: v for k, v in kept[0].items() if k != 'current'},
                         {k: v for k, v in slow.items() if k != 'current'})
        self.assertEqual((w.session_dir / slow['file']).read_bytes(), before)   # son fichier intact
        self.assertEqual(len(got), len(index['docs']) - 1)                  # seul l'effacé manque, comme avant
        end = time.monotonic() + 8
        while len(w.docs) < self.count and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        self.assertEqual([t[:5] for t in describe(w)[0]], [t[:5] for t in self.ref[0]])   # posé à sa place
        self.assertNotIn('encore en lecture', w.statusBar().currentMessage())
        w._session_sig = None
        w._autosave_session(wait=True)
        self.assertEqual(len(self.entries(w)), len(index['docs']) - 1)

    def test_saved_during_blocked_read_keeps_entry(self):
        """Session enregistrée (fermeture) pendant une lecture bloquée : l'entrée d'origine reste intacte."""
        from vectordrive.ui import session
        index, slow = self.slow_reader(3.0)
        self.enterContext(mock.patch.object(session.Reopen, 'CLOSE_WAIT_S', 0.3))
        w = self.shown()
        before = (w.session_dir / slow['file']).read_bytes()
        rank = next(k for k, e in enumerate(index['docs']) if e is slow)
        seen = {}

        def on():
            job = getattr(w, '_reopening', None)
            if 'saved' in seen or job is None or job.box.get('k') != rank or 'got' in job.box:
                return
            seen['saved'] = w.save_session()                                # comme `closeEvent`
            seen['entries'] = self.entries(w)
            seen['bytes'] = (w.session_dir / slow['file']).read_bytes()
        with Beat(on):
            w.restore_session()
        self.assertIn('saved', seen)
        kept = [e for e in seen['entries'] if e.get('file') == slow['file']]
        self.assertEqual(len(kept), 1, BEFORE)
        self.assertEqual(kept[0].get('title'), slow.get('title'))
        self.assertEqual(seen['bytes'], before)
        self.assertEqual(len(seen['entries']), len(index['docs']) - 1)


class Measure(unittest.TestCase):
    def test_big_session_never_blocks_a_second(self):
        """5 onglets de 12 000 objets : d'un tenant, la fenêtre restait figée 2 à 3 s ; pas à pas, aucun blocage d'une
        seconde ; le ramasse-miettes remis en marche, les objets de la grosse session gelés (comme un gros dessin)."""
        tmp = pathlib.Path(tempfile.mkdtemp())
        folder = build(tmp, per_tab=12000, tabs=5, extras=False)
        w = window()
        self.addCleanup(lambda: dispose(w))
        self.addCleanup(gc.unfreeze)
        self.assertTrue(w.start_session(copy(folder)))
        w.show()
        app.processEvents()
        self.assertTrue(memory.collecting())
        frozen = gc.get_freeze_count()
        with Beat() as beat:
            n = w.restore_session()
            app.processEvents()
        self.assertEqual(n, 5)
        self.assertEqual([sum(1 for _ in t.doc.iter_leaves()) for t in w.docs], [12000 + k for k in range(5)])
        self.assertLess(max(beat.gaps), 0.6 * sum(beat.gaps), BEFORE)       # avant : presque toute la reprise d'un bloc
        self.assertTrue(memory.collecting())
        self.assertGreater(gc.get_freeze_count(), frozen)
        gc.unfreeze()
        self.assertLess(gc.collect(), 10000)                                # aucun déchet gelé (la fenêtre qui a
        #                                                                     fait la session, détruite pendant la
        #                                                                     reprise : 400 000 objets gelés sinon)


if __name__ == '__main__':
    unittest.main()
